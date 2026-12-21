#!/usr/bin/env python3
"""离线汇总多组固定历史文本和可选的语音多轮结果。目录或文件均可。
python3 -B llm/report.py runs/llmA runs/llmB runs/llmKU --turns runs/devB runs/devD --out reports/llm
"""
import argparse
from itertools import combinations
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from llm import common, kv_voice
from readback import score


def kv(items):
    stats = kv_voice.summary(items)
    if not stats['known']:
        stats.update(hits=None, cached_tokens=None, prompt_tokens=None)
    return stats


def text_run(path):
    path = path / 'common.json' if path.is_dir() else path
    doc = json.loads(path.read_text(encoding='utf-8'))
    rows = doc['rows']
    refs = [r for r, _ in common.requests_for_test()]
    if not doc.get('complete') or len(rows) != len(refs) or any(
            r.get(k) != v for r, ref in zip(rows, refs) for k, v in ref.items()):
        raise ValueError(f'{path} 未完成或请求、历史、评分规则与当前基准不一致')
    for r in rows:
        r['correct'] = all(re.search(p, r['text']) for p in r['facts'])
        r['exact_reference'] = r['text'] == r['expected']

    def summarize(part):
        s = common.summarize(part)
        items = []
        for i,r in enumerate(part, 1):
            usage = {k:v for k,v in r.items() if v is not None and (k.startswith('kv_') or k=='prompt_tokens')}
            usage['ttft_ms'] = r['server_ttft_ms']
            items.extend(kv_voice.extract({'llm_usage':usage}, i))
        return dict(n=s['n'], first_visible_ms=s['ttft_ms'], server_ttft_ms=s['server_ttft_ms'],
                    decode_tok_s=s['decode_tok_s'], wall_tok_s=s['wall_tok_s'], chars_s=s['chars_s'],
                    kv=kv(items), correct=s['correct'], exact_reference=sum(r['exact_reference'] for r in part),
                    misses=[f"{r['topic']}/{r['turn']}" for r in part if not r['correct']])

    result = dict(run=doc['run'], source=str(path), protocol='HTTP SSE', history='fixed',
                  first_visible_origin='request_start', all=summarize(rows),
                  continuation=summarize([r for r in rows if r['turn'] > 1]))
    diff = path.with_name('kv.json')
    if diff.exists():
        test = json.loads(diff.read_text(encoding='utf-8'))
        pairs = [(r['a'],r['b']) for r in test['rows'] if r['name'] != 'cancel']
        result['kv_diff'] = dict(test['report'], n=len(pairs), text_equal=sum(a['text']==b['text'] for a,b in pairs))
    return result, rows


def pair(a, b):
    def ids(r):
        return (isinstance(r.get('token_ids'), list) and len(r['token_ids']) == r['completion_tokens']
                and type(r.get('last_sample')) is int and all(type(i) is int for i in r['token_ids']))
    pairs = list(zip(a[1], b[1]))
    checked = [(x,y) for x,y in pairs if ids(x) and ids(y)]
    changed = [f"{x['topic']}/{x['turn']}" for x,y in pairs if x['text'] != y['text']]
    drift = [f"{x['topic']}/{x['turn']}" for x,y in checked
             if (x['token_ids'],x['last_sample']) != (y['token_ids'],y['last_sample'])]
    delta = score.stats(y['ttft_ms'] - x['ttft_ms'] for x,y in pairs if x['turn'] > 1)
    return dict(a=a[0]['run'], b=b[0]['run'], n=len(pairs), text_equal=len(pairs)-len(changed),
                text_changed=changed, ids_checked=len(checked), ids_equal=len(checked)-len(drift) if checked else None,
                ids_changed=drift, continuation_delta_ms=delta)


def turns(path, catalog):
    path = path / 'voice.jsonl' if path.is_dir() else path
    if path.name != 'voice.jsonl':
        raise ValueError(f'{path} 应为语音运行目录或 voice.jsonl')
    rows = [r for r in score.read_run(path.parent, catalog) if r['context']]
    if not rows:
        raise ValueError(f'{path} 无 s1/s2 记录')
    lines = path.read_text(encoding='utf-8').splitlines()

    def summarize(part):
        s = score.summarize(part)
        first, rates, items = [], [], []
        for r in part:
            if not r['performance']:
                continue
            raw = json.loads(lines[r['line']-1])
            events = raw.get('events', [])
            first.append(next((t for t,e in events if e['type']=='llm_delta' and (e.get('delta') or '').strip()), None))
            finals = list(kv_voice.extract(raw, r['line']))
            if len(finals) == 1:
                items.extend(finals)
                metrics = next((e.get('metrics') for _,e in events if e['type']=='llm_final'), None) or raw.get('metrics') or {}
                rates.append((metrics.get('llm_usage') or {}).get('tok_per_s'))
        return dict(n=s['n'], valid=s['performance_n'], first_visible_ms=score.stats(first),
                    decode_tok_s=score.stats(rates), kv=kv(items), answers=s['context'], failures=s['failures'])

    for eos in sorted({r['eos'] for r in rows}):
        group = [r for r in rows if r['eos']==eos]
        yield dict(run=path.parent.name, source=str(path), protocol='WebSocket', history='live',
                   first_visible_origin='wav_end', exact_reference=None, eos=eos, all=summarize(group),
                   measured=summarize([r for r in group if not r['warmup']]))


def markdown(data):
    def ratio(x,n):
        return f'{x}/{n}' if n else '—'
    def metric(s, tail=False):
        if not s or not s['n']:
            return '—'
        p95 = f" / {s['p95']:.2f}" if tail else ''
        return f"{s['p50']:.2f}{p95} ({s['n']})"
    def performance(s):
        k = s['kv']
        return (f"{metric(s['first_visible_ms'], True)} | {metric(s['decode_tok_s'])} | "
                f"{ratio(k['hits'], k['known'])} | {ratio(k['cached_tokens'], k['prompt_tokens'])}")
    out = ['# 中文多轮 LLM 对比', '', '首字取客户端收到的首个非空白文本片段。括号为有效样本数，— 表示无有效记录或不适用。KV 只统计上报且校验通过的请求。', '']
    if data['text']:
        out += ['## HTTP SSE · 固定历史', '', '首字从请求发出算起。两段各 12 轮，续轮排除每段首轮。事实通过要求命中全部正则，参考 exact 要求与参考答案逐字相同。', '',
                '| 运行 | 范围 | n | 首字 P50 / P95 ms | 服务端生成 P50 tok/s | KV 命中/已知 | 复用/提示 token | 整程 tok/s | 事实通过 | 参考 exact |',
                '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
        for run in data['text']:
            for key,label in [('all','全部'), ('continuation','续轮')]:
                s = run[key]
                wall = '—' if s['wall_tok_s'] is None else f"{s['wall_tok_s']:.2f}"
                out.append(f"| {run['run']} | {label} | {s['n']} | {performance(s)} | {wall} | {ratio(s['correct'],s['n'])} | {ratio(s['exact_reference'],s['n'])} |")
        out += ['', '整程速度为总输出 token 数除以客户端总请求用时。跨版本 exact 仅比较对齐请求，ID 比较包含末次采样。', '']
        if not data['pairs']:
            out.append('只有一组文本记录，未进行跨版本比较。')
        else:
            out += ['| 前 → 后 | 文本 exact | ID exact | 续轮首字差值 P50 ms（后减前） |', '|---|---:|---:|---:|']
            for p in data['pairs']:
                out.append(f"| {p['a']} → {p['b']} | {ratio(p['text_equal'],p['n'])} | {ratio(p['ids_equal'],p['ids_checked'])} | {metric(p['continuation_delta_ms'])} |")
        for run in data['text']:
            t = run.get('kv_diff')
            if t:
                out += ['', f"{run['run']} 独立冷启动与复用差分共 {t['n']} 对，文本 exact {ratio(t['text_equal'],t['n'])}，核对 ID {t['ids_checked']} 对，任一检查失败 {len(t['failures'])} 对。"]
    if data['voice']:
        out += ['', '## WebSocket · 语音真实历史', '', '首字从输入音频结束算起，含端点判断和识别等耗时。生成速度可能受语音合成暂停影响。耗时及 KV 仅计技术有效轮。考核轮排除每段前两轮。', '',
                '| 运行 | 端点 | 范围 | 有效/总轮 | 首字 P50 / P95 ms | 服务端生成 P50 tok/s | KV 命中/已知 | 复用/提示 token | 端到端通过/有规则 |',
                '|---|---|---|---:|---:|---:|---:|---:|---:|']
        for run in data['voice']:
            for key,label in [('all','全部'), ('measured','考核')]:
                s = run[key]
                ans = s['answers']
                out.append(f"| {run['run']} | {'显式 EOS' if run['eos'] else '自动'} | {label} | {s['valid']}/{s['n']} | {performance(s)} | {ratio(ans['e2e_pass'],ans['n'])} |")
        out += ['', '语音通过要求技术有效、每组必需别名至少命中一个且避开禁词。分母只含身份校验通过且有答案规则的轮次。没有逐字参考答案，未测 exact。']
    return '\n'.join(out)+'\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('runs', type=Path, nargs='*', help='文本运行目录或 common.json')
    parser.add_argument('--turns', nargs='+', type=Path, default=[], help='语音运行目录或 voice.jsonl')
    parser.add_argument('--out', type=Path, help='另存 report.md 和 report.json 的目录')
    args = parser.parse_args()
    if not args.runs and not args.turns:
        parser.error('至少提供一组记录')
    try:
        runs = [text_run(p) for p in args.runs]
        if len({r['run'] for r,_ in runs}) != len(runs):
            raise ValueError('文本运行名称重复')
        catalog = {r['id']:r for r in json.loads((ROOT/'catalog.json').read_text(encoding='utf-8'))} if args.turns else {}
        data = dict(text=[r for r,_ in runs], pairs=[pair(a,b) for a,b in combinations(runs,2)],
                    voice=[r for p in args.turns for r in turns(p,catalog)])
        md = markdown(data)
        if args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out/'report.json').write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')
            (args.out/'report.md').write_text(md, encoding='utf-8')
        print(md, end='')
    except (OSError, KeyError, ValueError) as e:
        parser.error(str(e))


if __name__ == '__main__':
    main()
