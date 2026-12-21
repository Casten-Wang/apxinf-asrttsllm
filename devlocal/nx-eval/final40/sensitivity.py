# coding: utf-8
"""Separate audible faults from conservative history rejection, retaining original scoring."""
import sys, json, csv, hashlib, math, statistics as st
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from review31 import joint
from integration32.startup import load, check
from readback.score import norm

def stats(v):
    if not v:return '—'
    return f'{st.median(v):.0f} / {sorted(v)[math.ceil(.95*len(v))-1]:.0f}'

def analyze(root,out):
    assert __debug__ and not out.exists()
    proof=root/'proof.json';files={proof,P(__file__),P(joint.__file__),P('readback/score.py')}
    for f,h in load(proof).items():check(P(f),h)
    data=[];md=[];hist=[];detail=[];delays=[]
    for scene in load(root/'joint/rows.json'):
        d=root/scene;groups=joint.read(d); audio=load(d/'listening.json')
        with (d/'rows.csv').open(encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
        assert len(rows)==len(audio)
        for arm,g in groups.items():
            view=[]
            for x,r in zip(rows,audio):
                if r['arm']!=arm or x['warmup']=='True':continue
                z=g[r['id'],r['sha256'],r['eos']]; exclusions=set(r['exclusions'])
                assert z['strict']==(not exclusions)
                clean=r['observed'] and joint.measured(z,'ms') and joint.measured(z,'max_gap')
                present=clean and z['max_gap']<=300
                safe=present and not r['tail'] and '�' not in r['reply'] and bool(norm(r['reply']))
                ignore=bool(safe and exclusions<={'unverified_history'} and r['fault']=='none' and not r['failed'])
                punct=bool(safe and r['fault']=='punctuation' and r['failed'] and not any(map(norm,r['failed'])) and exclusions<={'unverified_history','failed_clause'})
                assert not z['ok'] or ignore
                local=ignore or punct
                gw=float(x['ttfa_ms']) if x['ttfa_ms'] else None
                item=dict(scene=scene,arm=arm,**z,gw=gw,clean=clean,flow=present,ignore_history=ignore,local=local,punctuation=punct,exact=r['edits']==0,exclusions=sorted(exclusions))
                view.append(item);data.append(item)
                if local and not z['ok']:
                    why='仅标点' if punct else '历史未核实'
                    heard='未知' if r['heard'] is None else r['heard'].replace('|','／').replace('\n',' ')
                    detail.append(f"|{scene}|{arm}|[{z['id']}]({z['source']})|{why}|{z['ms']:.0f}|{z['max_gap']:.0f}|{r['reply'].replace('|','／').strip().replace(chr(10),' ')}|{heard}|")
            assert len(view)==len(g)
            def cnt(k):return sum(z[k] for z in view)
            values=[z for z in view if z['clean'] and joint.measured(z,'gw')]
            md.append(f"|{scene}|{arm}|{len(view)}|{cnt('clean')}|{cnt('flow')}|{cnt('ok')}|{cnt('ignore_history')}|{cnt('local')}|{sum(z['local'] and z['ms']<=1000 for z in view)}|{sum(z['local'] and z['exact'] for z in view)}|")
            early=[z for z in values if z['gw']<=350]
            delays.append(f"|{scene}|{arm}|{len(values)}|{stats([z['gw'] for z in values])}|{stats([z['ms'] for z in values])}|{len(early)}|{sum(z['ms']<=350 for z in early)}|{sum(z['within'][1] for z in early)}|")
    report=['# 首包与用户等待，以及历史校验的影响','', '两项计时都可测且非负的同一批输入。网关列为终答携带的 TTFA，用户列从源语音末音计到持续出声。均为 P50 / P95 毫秒。最后两列的分母仅为网关 ≤350 ms 的轮次，最后一列按原播放条件判定。', '', '|场景|版本|可配对|网关|用户|网关 ≤350|其中用户也 ≤350|其中用户 ≤1 s 且播放合格|','|---|---|---|---|---|---|---|---|',*delays,'', '## 播放条件敏感性','','所有计分轮都在计划内。可测要求有声、末音和最长断流计时非负。波形列只加最长单次断流 ≤300 ms，不检查端点、文本、历史和截尾。严格列保留原定义。在严格条件上先仅忽略历史未核实，再允许纯标点分句失败。两次放宽均保留其余技术和内容完整性标记。最后两列分别从放宽后的结果检查首响和回读，未回读不能算一致。放宽后的结果不能用于证明历史正确。','','|场景|版本|计划|可测|波形|严格|忽略历史|再允许标点|其中 ≤1 s|其中回读一致|','|---|---|---|---|---|---|---|---|---|---|',*md,'','## 放宽后新增的轮次','','|场景|版本|轮次|原因|首声 ms|断流 ms|回复|回读|','|---|---|---|---|---|---|---|---|',*detail]
    out.mkdir();(out/'report.md').write_text('\n'.join(report)+'\n');(out/'rows.json').write_text(json.dumps(data,indent=1,ensure_ascii=False,allow_nan=False));files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(files)},indent=1));print(*delays,*md,sep='\n')
if __name__=='__main__':analyze(*map(P,sys.argv[1:]))
