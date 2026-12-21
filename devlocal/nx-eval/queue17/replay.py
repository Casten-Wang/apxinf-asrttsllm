"""Offline first-packet hold experiment. Same PCM, same 20 ms restart on underflow."""
import argparse, json, sys, wave, hashlib
from pathlib import Path as P
from collections import Counter, defaultdict
import numpy as np
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from experience16 import read,dist
from gap_audit import locate

def simulate(trace,hits,extra):
    if extra<0 or len(hits)<3 or len({e for _,e,_ in trace})!=1:raise ValueError('wrong trace')
    head=None;pos=0;gaps=[];starts=[];ends=[];need=0
    for t,_,n in trace:
        assert n>0 and n%2==0
        if head is None:first=head=t+20+extra
        need=max(need,t-first+extra-pos/24)
        if t>head:
            if hits[0]*240<pos<=hits[-1]*240:gaps.append((pos,t+20-head))
            head=t+20
        starts.append(head);pos+=n//2;ends.append(pos);head+=n/48
    idx=np.searchsorted(ends,hits*240,side='right')
    times=np.asarray(starts)[idx]+(hits*240-np.asarray([0]+ends[:-1])[idx])/24
    sustained=np.flatnonzero((np.diff(hits)[:-1]+np.diff(hits)[1:]<=4)&(times[2:]-times[:-2]<=40.001))
    lengths=[v for _,v in gaps]
    return dict(onset=float(times[sustained[0]]) if len(sustained) else None,total=sum(lengths),worst=max(lengths,default=0),quiet=float(max(np.diff(times))-10),end=head,required_extra=need,gaps=gaps)

def audit(folder):
    out={}
    for arm,rows in read(folder,[]).items():
        sims=defaultdict(list);by=Counter();gap_total=Counter();detail=[]
        for r in rows:
            if not r['observed'] or r['warmup']=='True':continue
            src=P(r['source_path']);v=json.loads((src/'voice.jsonl').read_text().splitlines()[int(r['line'])-1]);assert v['tag']==r['tag']
            with wave.open(str(src/(r['tag']+'.wav')),'rb') as f:data=f.readframes(f.getnframes())
            assert hashlib.sha256(data).hexdigest()==r['pcm_sha256'] and len(data)==sum(m for _,_,m in v['timeline'])
            x=np.frombuffer(data,dtype='<i2').astype(float)/32768;hits=np.flatnonzero((x[:len(x)//240*240].reshape(-1,240)**2).mean(axis=1)>.01**2)
            alternatives={d:simulate(v['timeline'],hits,d) for d in (0,40,80,120,180,240,400)};ref=alternatives[0]
            for k,j in [('onset','web_sustained_ms'),('total','web_underrun_ms'),('worst','web_max_stall_ms'),('quiet','web_quiet_ms'),('end','web_end_ms')]:assert abs(ref[k]-float(r[j]))<.02,(r['id'],k,ref[k],r[j])
            kinds={round(g['pcm_offset_ms']*24):g for g in locate(v)}
            for off,length in ref['gaps']:
                g=kinds[off];assert abs(g['gap_ms']-length)<.01
                by[g['kind']]+=1;gap_total[g['kind']]+=length
            for d,q in alternatives.items():sims[d].append(q)
            detail.append(dict(id=r['id'],pcm=r['pcm_sha256'],runs=alternatives))
        summary={}
        for d,rr in sims.items():
            summary[d]={k:dist(x[k] for x in rr) for k in ('onset','total','worst','quiet','end','required_extra')}
            summary[d].update(n=len(rr),any_gap=sum(x['worst']>0 for x in rr),over300=sum(x['worst']>300 for x in rr),over1000=sum(x['quiet']>1000 for x in rr),sum_gap_ms=round(sum(x['total'] for x in rr),2))
            print(arm,d,len(rr),summary[d]['onset']['median'],summary[d]['any_gap'],summary[d]['over300'],summary[d]['over1000'],summary[d]['sum_gap_ms'])
        print(arm,by,gap_total);out[arm]=dict(summary=summary,counts=by,durations_ms=gap_total,rows=detail)
    return out

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folder',type=P);p.add_argument('--out',type=P,required=True);a=p.parse_args();result=audit(a.folder)
    with a.out.open('x') as f:json.dump(result,f,indent=1,ensure_ascii=False,allow_nan=False)
