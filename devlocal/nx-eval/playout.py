"""Reconstruct the web client's queue from measured arrivals. No sound device latency."""
import json, wave, sys, math, hashlib
from collections import Counter
from pathlib import Path
import numpy as np
from readback.score import stats

def schedule(timeline, delay=20):
    head=None; position=0; gaps=[]; spans=[]
    for arrival,epoch,size in timeline:
        assert size>0 and size%2==0
        start=head if head is not None and head>=arrival else arrival+delay
        if head is not None and head<arrival:gaps.append((position,start-head))
        spans.append((position,position+size//2,start));position+=size//2;head=start+size/48
    return spans,gaps,head

def calculate(root,r,delay=20):
    with wave.open(str(root/(r['tag']+'.wav')),'rb') as w:
        assert (w.getsampwidth(),w.getnchannels(),w.getframerate())==(2,1,24000)
        data=w.readframes(w.getnframes())
    x=np.frombuffer(data,'<i2').astype(float)/32768
    timeline=r['timeline'];assert len(data)==sum(e[2] for e in timeline)
    assert len(set(p[1] for p in timeline))==1
    spans,gaps,head=schedule(timeline,delay)
    def played(pos):return next(t+(pos-a)/24 for a,b,t in spans if a<=pos<b)
    def active(th):return np.flatnonzero(np.mean(x[:len(x)//240*240].reshape(-1,240)**2,axis=1)>th**2)
    hits=active(.01);assert len(hits)>0
    first,last=int(hits[0])*240,int(hits[-1])*240
    # Time until at least 3 active 10 ms bins in a 50 ms window. Require no underrun in that interval.
    sustained=next((i for i in range(len(hits)-2) if hits[i+2]-hits[i]<=4 and played(240*hits[i+2])-played(240*hits[i])<=40.001),None)
    strong=active(.025); weak=active(.005)
    holes=[gap for pos,gap in gaps if first<pos<=last]; onsets=np.array([played(h*240) for h in hits]);quiet=np.maximum(0,np.diff(onsets)-10)
    return dict(web_voice_ms=played(first),web_strong_ms=played(strong[0]*240) if len(strong) else None,web_weak_ms=played(weak[0]*240),
       web_sustained_ms=played(hits[sustained]*240) if sustained is not None else None,web_end_ms=head,web_last_ms=played(last)+10,
       web_underrun_ms=sum(holes),web_all_stall_ms=sum(g for _,g in gaps),web_max_stall_ms=max(holes,default=0),
       web_quiet_ms=float(max(quiet,default=0)),web_stalls_100=sum(g>100 for g in holes),web_stalls_300=sum(g>300 for g in holes),
       pcm_sha256=hashlib.sha256(data).hexdigest())

def audit(root):
    for r in map(json.loads,(root/'voice.jsonl').read_text().splitlines()):
        if r['group']=='interrupt' or r.get('multi_epoch') or r.get('voice_ms') is None:continue
        zero=calculate(root,r,0);assert abs(zero['web_voice_ms']-r['voice_ms'])<.02 and abs(zero['web_all_stall_ms']-r['stall_ms'])<.02
        yield dict(run=root.name,tag=r['tag'],id=r['id'],**calculate(root,r))

def test():
    assert schedule([[10,1,480],[38,1,480],[52,1,480]])==([(0,240,30),(240,480,40),(480,720,72)],[(480,22)],82)
    assert schedule([[10,1,480],[20,1,480]],0)[1]==[]
    assert schedule([[10,1,480],[41,1,480],[50,1,480]])[1]==[(240,21)]
if __name__=='__main__':
    test()
    for folder in sys.argv[1:]:
        rows=list(audit(Path(folder))); print(folder,len(rows))
        for key in ('web_voice_ms','web_sustained_ms','web_underrun_ms','web_quiet_ms'):
            print(key,{k:round(v,2) for k,v in stats(r[key] for r in rows).items()})
