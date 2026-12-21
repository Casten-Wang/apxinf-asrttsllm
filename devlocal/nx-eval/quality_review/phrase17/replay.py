"""Paired, ordered playback of single-response archived deltas. No model or speech simulation."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from math import isfinite
from statistics import median
import ast
import json
import os
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build as b

LABELS = ('fitZP04','devMK','devZ23','devP','devJS23','devJ','devB','fitB03','fitC11v13')
LOCK = '1d6bbb47f543b6acd28a0ed914e56989e64c0a25df6361b2ea76beeecb30aa77'
ENV = dict(x.split('=', 1) for x in (b.ROOT / 'B.env').read_text().splitlines() if x)
ENV.update(json.loads((b.ROOT / 'C11.json').read_text()))
REVIEW = b.HERE / 'review.json'


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def session(app):
    ns = {}
    exec(compile((app/b.FILE).read_bytes(), str(b.FILE), 'exec'), ns)
    tree = ast.parse((app/'gateway/session_orchestrator.py').read_text())
    node, = [c for c in tree.body if isinstance(c, ast.ClassDef) and c.name == 'VoiceSession']
    node.body = [f for f in node.body if getattr(f, 'name', '') == '_make_clause_splitter']
    exec(compile(ast.Module(body=[node], type_ignores=[]), 'C11', 'exec'), ns)
    return ns['VoiceSession']()


def run(s, seq):
    splitter = s._make_clause_splitter()
    out = []
    for n, (_, delta) in enumerate(seq, 1):
        for c in splitter.feed(delta):
            out.append(dict(text=str(c), step=n, flush=False, continuation=c.needs_continuation))
    t = splitter.flush()
    if t:
        out.append(dict(text=str(t), step=len(seq), flush=True, continuation=False))
    if not out:
        raise ValueError('empty clause sequence')
    return out


def reason(r):
    if r.get('group') == 'interrupt': return '打断场景'
    if r.get('error'): return '采集报错'
    events = r.get('events', [])
    finals = [e for _,e in events if e['type']=='llm_final']
    ds = [(t,e) for t,e in events if e['type']=='llm_delta']
    if not ds: return '缺少增量'
    if len(finals)!=1 or r.get('replies',1)!=1: return '非单一终稿'
    if any(e.get('llm_generated') is False or str(e.get('reply_source','')).startswith('local_')
           for e in [r.get('metrics') or {}, finals[0], *[e for _,e in ds]]): return '本地直接入队'
    epochs = {e.get('epoch') for _,e in ds} | {finals[0].get('epoch')} | {x[1] for x in r.get('timeline',[])}
    if r.get('multi_epoch') or len(epochs)!=1 or None in epochs: return '轮次不唯一'
    reply = r.get('reply')
    if not reply or reply!=finals[0].get('text') or ''.join(e['delta'] for _,e in ds)!=reply: return '增量与终稿不符'
    if '�' in reply: return '替换字符'
    times = [t for t,_ in ds]
    if not all(isinstance(t,(int,float)) and isfinite(t) for t in times) or sorted(times)!=times: return '时序异常'
    return ''


def row(r, base, cand):
    missing = reason(r)
    if missing: return {'excluded': missing}
    seq = [(t,e['delta']) for t,e in r['events'] if e['type']=='llm_delta' and e['delta']]
    a, z = run(base,seq), run(cand,seq)
    with patch.dict(os.environ,{b.FLAG:'0'}):
        if run(cand, seq)!=a: raise AssertionError('disabled arm changed')
    def content(lines): return re.sub(r'[\W_]', '', ''.join(x['text'] for x in lines))
    if content(a)!=content(z): raise AssertionError('spoken characters differ')
    first, other = a[0], z[0]
    wait = other['step']-first['step']
    lag = None if first['flush'] or other['flush'] else round(seq[other['step']-1][0]-seq[first['step']-1][0],2)
    key = sha256(json.dumps([r['reply'],first['text'],other['text']],ensure_ascii=False).encode()).hexdigest()
    original = [e['text'] for _,e in r['events'] if e['type']=='tts_clause']
    return dict(reply=r['reply'],stream=seq,base=a,candidate=z,added=wait,raw_delta_ms=lag,
                changed=first!=other,clause_delta=len(z)-len(a),archive_clauses=original,review_key=key)


def compare():
    if digest(b.PATCH)!=LOCK: raise ValueError('fixed candidate changed')
    rows, hashes = [], {}
    with b.candidate() as app, patch.dict(os.environ,{**ENV,b.FLAG:'1'},clear=True):
        base,cand = session(b.BASE),session(app)
        for label in LABELS:
            src = b.ROOT / 'runs' / label / 'voice.jsonl'
            hashes[label] = digest(src)
            for i,line in enumerate(src.read_text().splitlines(),1):
                r = json.loads(line)
                rows.append(dict(label=label, line=i, id=r['id'], **row(r,base,cand)))
    return hashes,rows


def stats(rs):
    count = Counter(r['verdict'] for r in rs)
    changed = [r for r in rs if r['changed']]
    delays = [r['raw_delta_ms'] for r in rs if r['added']>0 and r['raw_delta_ms'] is not None]
    def arm(k):
        return dict(total=sum(len(r[k]) for r in rs),hard=sum(r[k][0]['continuation'] and len(r[k])>1 for r in rs),
                    small=sum(len(r[k][0]['text'])<=4 and len(r[k])>1 for r in rs),
                    chars=sum(len(r[k][0]['text']) for r in rs),flush=sum(r[k][0]['flush'] for r in rs))
    return dict(n=len(rs), changed=len(changed),base=arm('base'),candidate=arm('candidate'),
                wait=dict(Counter(r['added'] for r in rs)),forms=dict(count),
                raw_added_clock_n=len(delays),raw_added_clock_median=median(delays) if delays else None,
                raw_added_clock_max=max(delays,default=None),clause_diff=dict(Counter(r['clause_delta'] for r in rs)))


def format_row(r):
    name = f"{r['label']} #{r['line']} {r['id']}"
    path = b.ROOT / 'runs' / r['label'] / 'voice.jsonl'
    link = f"[{name}]({path.as_uri()}#L{r['line']})"
    if 'excluded' in r:
        return f"| {link} | — | — | — | — | — | 剔除，{r['excluded']} |"
    def boundary(k):
        c = r[k][0]
        tail = ''.join(x['text'] for x in r[k][1:])
        return c['text'] + ('／' + tail[:6] if tail else '') + ('〔流尾〕' if c['flush'] else '')
    delta = '—' if r['raw_delta_ms'] is None else f"{r['raw_delta_ms']:+.2f}"
    cells = [link,boundary('base'),boundary('candidate'),f"{r['added']:+}",delta,f"{r['clause_delta']:+}",r['verdict']+' '+r.get('note','')]
    return '| '+' | '.join(x.replace('|','\\|').replace('\n',' ') for x in cells)+' |'


def annotate(rows):
    reviews = json.loads(REVIEW.read_text())
    seen = set()
    valid = [r for r in rows if 'excluded' not in r]
    for r in valid:
        if r['changed']:
            seen.add(r['review_key'])
            r['verdict'],r['note'] = reviews[r['review_key']]
        else:
            r['verdict'] = '未变'
    if set(reviews)!=seen: raise ValueError('review coverage mismatch')
    return valid


def main():
    hashes,rows = compare()
    valid = annotate(rows)
    unique = list({r['reply']:r for r in reversed(valid)}.values())
    actual = [r for r in valid if r['label']=='fitC11v13']
    matched = sum([x['text'] for x in r['base']]==r['archive_clauses'] for r in actual)
    summary = dict(exclusions=Counter(r['excluded'] for r in rows if 'excluded' in r), all=stats(valid),
                   unique_reply=stats(unique), actual_c11=stats(actual), actual_c11_exact=matched)
    report = dict(patch=LOCK,baseline=b.BASE_SHA,inputs=hashes,review=digest(REVIEW),summary=summary,rows=rows)
    (b.HERE/'pairs.json').write_text(json.dumps(report,ensure_ascii=False,indent=1,allow_nan=False)+'\n')
    lines = ['# C11 与 Phrase17 的首段回放','',
             f"开发与适配存档共 {len(rows)} 条，可配对 {len(valid)} 条，按完整回复去重后 {len(unique)} 条。排除项仍在逐条表中。原始 C11 可用 {len(actual)} 条，C11 重放分句文本与实档完全一致 {matched} 条。其余批次只借用增量及到达次序。",'',
             '同一条增量分别送入原始 C11 和启用补丁的切分器。没有重新采样或推理。助手只对首段变化做文本判断，按完整回复与两边首段散列关联，未做人工听审。未变不代表正确。去重采用固定输入顺序中的第一条完整同文回复。','',
             '| 口径 | 总数 | 首段变动 | 多等增量 | 两侧总分句 | 两侧首段≤4字且有后文 | 两侧硬切且有后文 |',
             '|---|---:|---:|---:|---:|---:|---:|']
    for title,key in [('全部','all'),('同文去重','unique_reply'),('原始 C11','actual_c11')]:
        x=summary[key]
        nums=[f"{x['base'][k]} → {x['candidate'][k]}" for k in ('total','small','hard')]
        lines.append(f"| {title} | {x['n']} | {x['changed']} | {sum(n for v,n in x['wait'].items() if v>0)} | "+' | '.join(nums)+' |')
    for title,key in [('全部','all'),('同文去重','unique_reply')]:
        lines+=['',title+'，'+'，'.join(f'{k} {v}' for k,v in summary[key]['forms'].items())+'。']
    x = summary['all']
    lines+=['',f"额外等待的 {x['raw_added_clock_n']} 条原轨迹时间差中位 {x['raw_added_clock_median']} ms，最大 {x['raw_added_clock_max']} ms。",'', '表中“／”标出首段边界，后面只显示六字。增量、时差与分句数均为候选减 C11。流尾输出不掌握生成结束时刻，时间留空。原轨迹时间差取自客户端收到的增量，包含旧策略暂停模型、TTS 调度和传输，不得当作候选实际延迟或首响。','',
            '| 存档与行号 | C11 | Phrase17 | 增量 | 原轨迹差 ms | 分句差 | 文本复核 |','|---|---|---|---:|---:|---:|---|']
    lines.extend(format_row(r) for r in rows)
    (b.HERE/'pairs.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps(summary,ensure_ascii=False,indent=1))


if __name__=='__main__': main()
