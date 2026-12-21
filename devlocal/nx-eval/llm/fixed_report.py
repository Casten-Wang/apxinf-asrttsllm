#!/usr/bin/env python3
"""离线固定历史对照。首组作答案基准，所有组两两比较。
python3 -B llm/fixed_report.py runs/llmA runs/llmB runs/llmKU --out reports/llmPilot
加入同二进制、关复用的 U0 目录后，自动核验固定历史的 token ID 及末次采样。
"""
import argparse
import csv
from itertools import combinations
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import kv_audit
import report


def ident(row):
    return f"{row['topic']}/{row['turn']}"


def metrics(rows):
    s = common.summarize(rows)
    s['output_tokens'] = sum(r['completion_tokens'] for r in rows) if s['wall_tok_s'] is not None else None
    s['exact_reference'] = sum(r['exact_reference'] for r in rows)
    s['misses'] = [ident(r) for r in rows if not r['correct']]
    s['replacements'] = sum('\ufffd' in r['text'] for r in rows)
    s['kv'] = report.kv([i for n,r in enumerate(rows) for i in kv_audit_items(n,r)])
    for key in ('kv_hits','kv_reported','kv_cached_tokens'):
        del s[key]
    return s


def kv_audit_items(n,r):
    usage = {k:r[k] for k in ('kv_hit','kv_cached_tokens','kv_reason','prompt_tokens') if r.get(k) is not None}
    usage['ttft_ms'] = r['server_ttft_ms']
    return report.kv_voice.extract({'llm_usage':usage},n)


def run(path):
    info,rows = report.text_run(path)
    path = Path(info['source']).parent
    env = kv_audit.load(path/'env.json')
    sha = kv_audit.load(path/'sha.json')[env['LLM_BIN']]
    groups = {}
    for low,high in [(1,64),(65,128),(129,256),(257,512),(513,10**9)]:
        part = [r for r in rows if r['prompt_tokens'] is not None and low<=r['prompt_tokens']<=high]
        if part:
            key = f'{low}–{high}' if low<513 else '≥513'
            lengths = [r['prompt_tokens'] for r in part]
            groups[key] = dict(metrics(part), turns=[ident(r) for r in part], prompt_min=min(lengths), prompt_max=max(lengths))
    stream = path/'stream_check.json'
    d = dict(run=info['run'], source=str(path), sha256=sha, model=env['LLM_MODEL_DIR'],
             warm=env.get('APXINF_LLM_WARM_BUCKETS'), reuse=env.get('APXINF_LLM_KV_REUSE'),
             prompt_only=env.get('APXINF_LLM_KV_PROMPT_ONLY'), live=env.get('APXINF_MINICPM5_PREFILL_LIVE_BUCKETS'),
             all=metrics(rows), first=metrics([r for r in rows if r['turn']==1]),
             continuation=metrics([r for r in rows if r['turn']>1]), by_length=groups,
             stream_check=kv_audit.load(stream)['report'] if stream.exists() else None)
    return d,rows


def compare(a,b):
    p = report.pair(a,b)
    pairs = list(zip(a[1],b[1]))
    p['regressions'] = [ident(x) for x,y in pairs if x['correct'] and not y['correct']]
    p['recoveries'] = [ident(x) for x,y in pairs if not x['correct'] and y['correct']]
    p['same_binary'] = a[0]['sha256']==b[0]['sha256']
    p['prompt_length_changes'] = [ident(x) for x,y in pairs if x['prompt_tokens']!=y['prompt_tokens']]
    same = [(x,y) for x,y in pairs if x['text']==y['text'] and x['completion_tokens'] is not None
            and x['completion_tokens']==y['completion_tokens']]
    p['same_output'] = dict(n=len(same), wall_tok_s=[common.summarize(side)['wall_tok_s'] for side in zip(*same)])
    return p


def fmt(x):
    return '—' if x is None else f'{x:.2f}'


def rate(a,b):
    return f'{a}/{b}' if b else '—'


def table(out,heads,rows):
    def line(row):
        return '| '+' | '.join(str(c).replace('|','\\|').replace('\n',' ') for c in row)+' |'
    out.extend(['',line(heads.split()),line(['---']*len(heads.split()))])
    for row in rows:
        if len(row)!=len(heads.split()):
            raise ValueError(f'unexpected column count {row}')
        out.append(line(row))
    out.append('')


def quant(s,key,q='p50'):
    return fmt((s.get(key) or {}).get(q))


def markdown(data,runs):
    ds = data['runs']
    pairs = data['pairs']
    base = ds[0]['run']
    out = ['# 中文固定历史多轮对照', '',
           '两段对话各 12 轮，每轮请求独立使用固定参考历史。各组请求摘要和评分规则已逐轮校验。HTTP SSE 串行，温度 0，种子 42，最多生成 16 个 token。每组每题仅测一次。', '',
           *[f"- 与 {base} 相比，{p['b']} 的首字 P50 从 {quant(ds[0]['all'],'ttft_ms')} 变为 {quant(d['all'],'ttft_ms')} ms，文本相同 {p['text_equal']}/{p['n']} 轮，新增事实未命中 {len(p['regressions'])} 轮。"
             for p,d in zip([p for p in pairs if p['a']==base],ds[1:])],
           *[f"- **{d['run']} 的独立重置对照未通过。** 详见下方 KV 证据。" for d in ds
             if d.get('audit',{}).get('original_failures')], '',
           '## 首个可见字', '',
           '客户端从发起请求计到首个非空白增量，服务端 TTFT 从服务内部计时。续轮排除两段首轮。时间单位为 ms，P95 取排序后第 ⌈0.95n⌉ 项。']
    table(out,'运行 轮数 首字P50 首字P95 服务端P50 两段首轮P50 续轮P50 续轮P95',
          [(d['run'],s['n'],quant(s,'ttft_ms'),quant(s,'ttft_ms','p95'),quant(s,'server_ttft_ms'),
            quant(d['first'],'ttft_ms'),quant(d['continuation'],'ttft_ms'),quant(d['continuation'],'ttft_ms','p95'))
           for d in ds for s in [d['all']]])
    out += ['## 吞吐与用时', '', '解码取服务端逐轮速率中位数。整程吞吐以累计输出量除以客户端累计耗时，包含预填充。输出不同会影响吞吐。']
    table(out,'运行 输出token 解码tok/s 解码有效轮数 整程tok/s 整程字符/s 总用时P50(ms) 总用时P95(ms)',
          [(d['run'],s['output_tokens'] if s['output_tokens'] is not None else '—',quant(s,'decode_tok_s'),
            rate((s['decode_tok_s'] or {}).get('n',0),s['n']),fmt(s['wall_tok_s']),fmt(s['chars_s']),
            quant(s,'total_ms'),quant(s,'total_ms','p95')) for d in ds for s in [d['all']]])
    out += ['相同输出子集要求两组文本与输出 token 数相等。首字差为每个续轮的后组减前组，再取中位数。']
    table(out,'前组→后组 续轮数 续轮首字差(ms) 相同输出轮数 相同输出整程tok/s',
          [(p['a']+' → '+p['b'],p['continuation_delta_ms']['n'],fmt(p['continuation_delta_ms']['p50']),
            p['same_output']['n'],' → '.join(map(fmt,p['same_output']['wall_tok_s'])) or '—') for p in pairs])
    out += ['## 输入长度', '', '按服务端完整提示 token 数分段，包含系统提示、固定历史、当前问题和模板。轮次列表示此前已有几轮问答。每格依次给出首字 P50（ms）、整程吞吐（tok/s）、事实通过数。']
    def length_rows():
        for k in dict.fromkeys(k for d in ds for k in d['by_length']):
            cells, prior, lengths = [],set(),[]
            for d in ds:
                s = d['by_length'].get(k)
                if s:
                    prior.update(int(t.split('/')[-1])-1 for t in s['turns'])
                    lengths.extend([s['prompt_min'],s['prompt_max']])
                    cells.append(f"{quant(s,'ttft_ms')} · {fmt(s['wall_tok_s'])} · {s['correct']}/{s['n']}")
                else:
                    cells.append('—')
            yield [k,f'{min(lengths)}–{max(lengths)}',','.join(map(str,sorted(prior))),*cells]
    table(out,'提示token 实测范围 历史轮次 '+' '.join(d['run'] for d in ds),length_rows())
    out += ['## 回答质量与输出差异', '', '事实通过要求命中该题的全部正则表达式，只能反映指定事实召回。参考 exact 要求逐字匹配固定答案。跨组文本 exact 逐字比较两组输出，ID exact 还要求完整 token 序列和末次采样相同。— 表示缺少可核验的数据。']
    table(out,'运行 事实通过 续轮通过 参考exact 含替换字符轮数 未通过题目',
          [(d['run'],rate(s['correct'],s['n']), rate(c['correct'],c['n']),rate(s['exact_reference'],s['n']),
            s['replacements'],', '.join(s['misses']) or '无') for d in ds for s,c in [(d['all'],d['continuation'])]])
    table(out,'前组→后组 文本exact ID-exact 事实退步 事实恢复 提示长度不同',
          [(p['a']+' → '+p['b'],rate(p['text_equal'],p['n']),rate(p['ids_equal'],p['ids_checked']),
            len(p['regressions']), len(p['recoveries']),len(p['prompt_length_changes'])) for p in pairs])
    out += [f'以下列出相对 {base} 有文本变化或任一组未通过的题目。✓ 和 ✗ 仅表示事实规则是否通过。']
    def changed():
        for group in zip(*(rows for _,rows in runs)):
            a = group[0]
            if len({r['text'] for r in group})>1 or not all(r['correct'] for r in group):
                yield [ident(a),a['question'],a['expected'],*[('✓ ' if r['correct'] else '✗ ')+r['text'] for r in group]]
    table(out,'题目 问题 参考答案 '+' '.join(d['run'] for d in ds),changed())
    out += ['## KV 证据', '', '按请求校验命中标记、原因与缓存长度，分母只含有效上报。各组使用的二进制若不同，整组速度差不能单独归因于 KV。']
    table(out,'运行 SHA256前12位 预热桶 KV开关 仅提示词 命中/已知 续轮命中/已知 续轮复用/提示token',
          [(d['run'],d['sha256'][:12],d['warm'] or '—',d['reuse'] or '—',d['prompt_only'] or '—',
            rate(k['hits'],k['known']),rate(c['hits'],c['known']),rate(c['cached_tokens'],c['prompt_tokens']))
           for d in ds for k,c in [(d['all']['kv'],d['continuation']['kv'])]])
    for d in ds:
        if 'audit' not in d:
            continue
        a = d['audit']
        diff = a['differential']
        hits = diff['hits']
        drift = [r for r in hits if r['changed']]
        cold_n = diff['checked']-len(hits)
        out += [f"### {d['run']} 独立强制重置对照", '',
                f"每对使用同一请求。排除中途取消本身，保留取消后的验证请求。文本、完整 ID、末次采样及提示长度全部一致的有 {diff['exact']}/{diff['checked']} 对，其中未命中 {diff['exact']-len(hits)+len(drift)}/{cold_n}，命中 {len(hits)-len(drift)}/{len(hits)}。原差分检查共 {len(a['original_failures'])} 对失败。", '']
        if drift:
            out += ['**命中后出现输出漂移，不能按无损复用验收。** 生成行数按本轮复用长度超出前轮提示长度的部分计算，继承表示更早复用的生成行仍在前缀内。']
            details = {r['name']:r for r in diff['changes']}
            table(out,'案例 当轮复用生成行 继承生成行 首个不同ID序号 末次采样变化',
                  [(h['name'],h['generated_rows'],'是' if h['inherited_decode'] else '否',
                    details[h['name']]['first_different_id_1based'] or '—','是' if details[h['name']]['last_changed'] else '否') for h in drift])
        if a['cold']:
            out += [f"同二进制关闭复用的 {a['cold']} 与本组固定历史输出一致 {a['fixed']['exact']}/{a['fixed']['checked']} 轮。"]
        else:
            out += ['缺少同二进制关闭复用的固定历史对照，暂不能单独判定 KV 对 24 轮答案的影响。']
        stream = d['stream_check']
        out += [f"独立流式核对覆盖 {stream['cases']} 例，失败项 {len(stream['failures'])}。" if stream else '未取得独立流式核对结果。','']
    return '\n'.join(out)+'\n'


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('runs',type=Path,nargs='+')
    p.add_argument('--out',type=Path,required=True)
    args = p.parse_args()
    runs = [run(path) for path in args.runs]
    ds = [d for d,_ in runs]
    if len(ds)<2 or len({d['run'] for d in ds})!=len(ds):
        p.error('至少两组不同运行')
    for d in ds:
        folder = Path(d['source'])
        if (folder/'kv.json').is_file():
            cold = next((Path(x['source']) for x in ds if x['reuse']=='0' and
                         all(d[k]==x[k] for k in ('sha256','model','live'))), None)
            d['audit'] = kv_audit.audit(folder,cold)
    data = dict(protocol='HTTP SSE', history='fixed', runs=ds, pairs=[compare(a,b) for a,b in combinations(runs,2)])
    md = markdown(data,runs)
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/'summary.json').write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
    (args.out/'report.md').write_text(md,encoding='utf-8')
    with (args.out/'rows.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer = csv.writer(f)
        keys = 'topic turn request_sha256 question expected text correct exact_reference prompt_tokens completion_tokens ttft_ms server_ttft_ms total_ms decode_tok_s kv_hit kv_reason kv_cached_tokens'.split()
        writer.writerow(['run','prior_turns',*keys])
        for d,rows in runs:
            for r in rows:
                writer.writerow([d['run'],r['turn']-1,*[r.get(k) for k in keys]])
    print(args.out/'report.md')


if __name__=='__main__':
    main()
