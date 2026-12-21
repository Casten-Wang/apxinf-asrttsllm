"""Offline, four unique span comparisons. No online conversation inference."""
import sys,json
from pathlib import Path as P
from unittest.mock import patch
sys.path[:0]=[str(P.cwd()),str(P('tts/clauses_audit').resolve())]
import audit
from matrix17 import FIT,matched,sha,save

def load(p):return json.loads(p.read_bytes())
def lines(p):return [json.loads(s) for s in p.read_bytes().splitlines()]

def verify(d,arm,part,command,fit):
    meta=load(d/'invocation.json')
    assert (meta['arm'],meta['parts'],meta['commands'])==(arm,part,[command])
    m=matched.summarize(d)
    assert m['exit_ok'] and not m['safety_stop'] and m['min_available_MiB']>(6500 if part=='tts' else 2400) and m['extra_swap_MiB']<32 and m['peak_C']<84
    assert f"reaped ['{part}', 'probe']" in P(d.name+'.log').read_text()
    cfg,files=matched.identity(d,arm);base,signature=matched.identity(P('runs',fit),arm)
    assert cfg==base and files==signature
    digests=load(d/'sha.json');root=P(meta['app']).parents[1]
    for f in (['strong29/probe.py','tts/thermal.py','tts/clause_eval.py','tts/tts_probe.py'] if part=='tts' else ['readback/readback.py']):
        assert digests[str(root/f)]==sha(P(f))
    return m

def aggregate(rows):
    text=''.join(r['text'] for r in rows)
    heard=None
    if all(r['literal_score'] is not None for r in rows):
        heard=''.join('' if r['silent'] else r['heard'] for r in rows)
    return dict(text=text,heard=heard,score=audit.decoder.score(text,heard) if heard is not None else None,
        first_ms=rows[0].get('web_sustained_ms'),**{k:sum(r[k] for r in rows) for k in ['retries','failed','tail_cut','total_ms','audio_ms','active10_ms']},
        no_sustained=sum(r.get('web_sustained_ms') is None for r in rows),keys=[r['key'] for r in rows])

def compare(plan,rows):
    assert [r['key'] for r in rows]==list(plan['texts']) and all(r['valid'] and r['meta_known'] and plan['texts'][r['key']]==r['text'] for r in rows)
    by={r['key']:r for r in rows};results={};used=[]
    for k,span in plan['pairs'].items():
        results[k]={}
        for side in 'ab':
            used.extend(span[side]);results[k][side]=aggregate([by[key] for key in span[side]])
        assert results[k]['a']['text']==results[k]['b']['text']
    assert sorted(used)==sorted(by)
    return results

def main():
    assert __debug__
    d=P('runs/strong29C');rb=P('runs/rbStrong29');plan=P('strong29/plan.json')
    assert plan.read_bytes()==(d/'plan.json').read_bytes()
    spec=load(plan);texts=spec['texts'];n=len(texts);assert n==14
    m=verify(d,'C11','tts','strong29/probe.py',FIT['C11']);q=verify(rb,'B','asr','readback/readback.py --tts runs/strong29C',FIT['B'])
    starts=lines(d/'thermal.jsonl');assert [s['index'] for s in starts]==list(range(1,n+1)) and all(10000<=s['start_mC']<=75800 for s in starts)
    summary=load(rb/'readback_summary.json');assert not summary['dry_run'] and summary['script_sha256']==sha(P('readback/readback.py'))
    assert [(r['run'],r['tag']) for r in lines(rb/'readback.jsonl')]==[(str(d),key+'_0') for key in texts]
    with patch.object(audit.clause_eval,'corpus',return_value=(texts,texts.copy())):
        data=audit.audit([d],'dev',[rb])
    results=compare(spec,data['rows']);data.update(coverage='4 unique development spans',spans=results,health=[m,q])
    for p in (plan,P(__file__),d/'thermal.jsonl',rb/'readback_summary.json'):data['sha256'][str(p)]=sha(p)
    report=['# 第二句在句号或感叹号处提前拆分','','四段均取自已有 C11 对话，重复回复仅计一次。使用 C11 网关逐句合成，计时不含温控等待。逐句耗时相加不能预测实际播放断流。回读由 ASR 生成，缺测记未知。','','|来源|分句|重试|失败/截尾/无持续声|首段持续出声 ms|合成总计 ms|活跃 ms|编辑数|回读|','|---|---|---|---|---|---|---|---|---|']
    for k,pair in results.items():
        for side,r in pair.items():
            vals=[k,' / '.join(texts[t] for t in r['keys']),r['retries'],'/'.join(str(r[x]) for x in ['failed','tail_cut','no_sustained']),round(r['first_ms'],1) if r['first_ms'] is not None else '—',round(r['total_ms'],1),r['active10_ms'],r['score']['edits'] if r['score'] else '—',r['heard'] if r['heard'] is not None else '未知']
            report.append('|'+'|'.join(map(str,vals))+'|')
    out=P('reports/strong29');out.mkdir();save(out/'audit.json',data);(out/'report.md').write_text('\n'.join(report)+'\n');print('\n'.join(report))
if __name__=='__main__':main()
