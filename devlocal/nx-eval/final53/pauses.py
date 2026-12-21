"""Distinguish waveform low energy, playout starvation and coincident short gaps."""
import sys,wave,json,math
from pathlib import Path as P
from urllib.parse import urlsplit,unquote
import numpy as np
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final47.clock import Evidence,active,sha,close
from final47.degraded import NEG
from final50.heard import pinned
from playout import schedule

def split(bins,gaps):
    rows=[]
    for a,b in zip(bins,bins[1:]):
        low=10*(b-a-1);late=sum(t for p,t in gaps if 240*a<p<=240*b)
        if low or late:rows.append(dict(sample=240*a,quiet=low,late=round(late,4),total=round(low+late,4)))
    assert close(sum(x['late'] for x in rows),sum(t for p,t in gaps if 240*bins[0]<p<=240*bins[-1]))
    return rows

def replay(ev,t):
    url=urlsplit(t['source']);p=P(unquote(url.path));ev.add(p,t['source_voice_sha256']);v=ev.lines(p)[int(url.fragment[1:])-1]
    assert (t['id'],t['sha256'])==(v['id'],v['sha256'])
    wav=p.parent/(v['tag']+'.wav');ev.add(wav)
    with wave.open(str(wav),'rb') as w:
        assert w.getparams()[:3]==(1,2,24000);pcm=w.readframes(w.getnframes())
    assert sha(pcm)==t['pcm_sha256'] and len(pcm)==sum(r[2] for r in v['timeline'])
    _,gaps,_=schedule(v['timeline']);assert len(gaps)==len(t['gaps_sample_ms']) and all(p==q and close(a,b) for (p,a),(q,b) in zip(gaps,t['gaps_sample_ms']))
    values=np.frombuffer(pcm,'<i2');metrics=[]
    for threshold in [.005,.01,.015]:
        bins=active(values,240,threshold)
        if len(bins)<2:metrics.append(None);continue
        segments=split(bins,gaps);peak=max(segments,key=lambda x:x['total'],default=dict(total=0,quiet=0,late=0,sample=None))
        supply=max([round(dt,4) for p,dt in gaps if 240*bins[0]<p<=240*bins[-1]],default=0)
        if threshold==.01:assert close(supply,t['max_stall_ms'])
        metrics.append(dict(peak=peak,raw=max([s['quiet'] for s in segments],default=0),supply=supply,over300=[s for s in segments if s['total']>300]))
    return dict(clip=wav.resolve().as_uri(),metrics=metrics)

def main(out):
    assert __debug__ and not out.exists();ev=Evidence();ev.add(__file__);ev.add('playout.py');ev.add('final47/clock.py');ev.add('final50/heard.py');ev.add('final47/degraded.py')
    rows=[]
    for root in ['heard52PilotClock','extra49Clock']:
        for t in pinned(ev,P('reports',root,'rows.json')):
            if t['warmup'] or t['id']==NEG:continue
            r={k:t[k] for k in ('scene','arm','id','source','sha256')};r.update(play=t['reference']['playback'],fast=t['reference']['joint1000'],clip=None,metrics=[None]*3)
            if t['observed']:r.update(replay(ev,t))
            rows.append(r)
    md=['# 连续低能量与供音中断','','从相邻两个活动窗的起点间隔中扣去一个 10 ms 窗，剩余时间拆成音频自带的低能量窗和同一段内的排播断流。活动阈值为满幅 RMS 的 1%。首尾留白不计，句间自然换气也会计入低能量，不能直接解释为故障。供音列以单次断流计，整体列允许紧邻的断流与低能量相加。每列按轮去重，三项可能重叠。','', '最后一列在原来一秒内出声且播放合格的基础上，再筛去任何一次间隔大于 300 ms 的轮次。只作敏感性分析，未改主指标。附加组排除了单独的助手回放样本。','','|场景|版本|可测 / 计划|供音 >300|原音 >300|整体 >300|整体 >500|整体 >1000|整体 >300，阈值 0.5% / 1.5%|原限时 → 加严|','|---|---|---|---|---|---|---|---|---|---|'];details=[]
    for group,n in [('common',25),('turns',24),('hard',44),('extra',86)]:
        arms=[[r for r in rows if r['scene']==group and r['arm']==a] for a in ('B','F32')];assert [(r['id'],r['sha256']) for r in arms[0]]==[(r['id'],r['sha256']) for r in arms[1]]
        for g in arms:
            assert len(g)==n; measured=[r for r in g if r['metrics'][1]];m=[r['metrics'][1] for r in measured]
            def count(th=300,idx=1):return sum(v['peak']['total']>th for r in g if (v:=r['metrics'][idx]))
            md.append(f"|{group}|{g[0]['arm']}|{len(m)} / {n}|{sum(x['supply']>300 for x in m)}|{sum(x['raw']>300 for x in m)}|{count()}|{count(500)}|{count(1000)}|{count(idx=0)} / {count(idx=2)}|{sum(r['fast'] for r in g)} → {sum(r['fast'] and r['metrics'][1]['peak']['total']<=300 for r in measured)}|")
            for r in measured:
                x=r['metrics'][1];pk=x['peak']
                if pk['total']>300 and x['supply']<=300:
                    details.append(f"|{group}|{r['arm']}|[{r['id']}]({r['source']})|{pk['sample']/24:.0f}|{pk['quiet']}|{pk['late']:.1f}|{pk['total']:.1f}|{'是' if r['fast'] else '否'}|[原音]({r['clip']})|")
    assert len(rows)==358
    print(*md[-8:],sep='\n');md+=['','## 单次断流未超限、合起来超过 300 ms 的轮次','','每轮只列最长间隔。起点为前一个活动窗在原音的位置，单位 ms。原音不含排播断流。','','|场景|版本|原始记录|起点|低能量|断流|合计|原限时通过|录音|','|---|---|---|---|---|---|---|---|---|',*details]
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(rows,ensure_ascii=False,indent=1,allow_nan=False))
    for p in out.iterdir():ev.add(p)
    for f,h in ev.hashes.items():assert sha(P(f).read_bytes())==h
    (out/'checksums.json').write_text(json.dumps(ev.hashes,indent=1));print(len(ev.hashes),'verified')
if __name__=='__main__':
    assert split([0,1,4],[(0,50),(240,40),(700,100),(960,220),(980,120)])[1]==dict(sample=240,quiet=20,late=320,total=340)
    main(P(sys.argv[1]))
