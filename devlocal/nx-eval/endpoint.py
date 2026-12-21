"""Profile endpoint confidences on the actual board. Capture raw model output before any postprocessing."""
from pathlib import Path
import os,sys,json,time
import numpy as np
from corpus import load
sys.path.insert(0,'apps/H/gateway')
from turn_detector import TurnDetector
path=os.environ['SMART_TURN_ONNX'];out=Path(os.environ['RUN_DIR']); rows=[];tails={}
scope=('base','s1','s2','degraded','holdout','dev')
for c in json.load(open('catalog.json')):
 if c['group'] not in scope:continue
 x=load(c['path']);n=len(x)//160; y=np.mean((x[:n*160].reshape(-1,160)/32768.)**2,axis=1)
 active=np.flatnonzero(y>.0001);tails[c['id']]=dict(sha=c['sha256'],tail_ms=(len(x)/16-int(active[-1]+1)*10) if len(active) else None,active_ms=len(active)*10)
 if c['group'] not in ('base','s1','s2'):continue
 td=TurnDetector(path);p=np.r_[np.zeros(3200,'<i2'),x,np.zeros(25600,'<i2')];runs=[]
 for i in range(0,len(p)-255,256):
    prob,flag=td.process_vad_frame(p[i:i+256]);runs.append(int(flag))
 bounds=np.where(np.diff(np.r_[0,runs,0])!=0)[0].reshape(-1,2); end=(3200+len(x))/256
 for j,(a,b) in enumerate(bounds):
    next_on=bounds[j+1][0] if j+1<len(bounds) else len(runs);gap=int(next_on-b)
    if gap<10 or b<bounds[0][0]+10:continue
    t=time.monotonic();feat=td._compute_whisper_mel(p[max(0,bounds[0][0]-4)*256:(b+2)*256].astype('f')/32768);v=float(td.ort_sess.run(None,{td.input_name:feat})[0].squeeze());cost=1000*(time.monotonic()-t)
    rows.append(dict(id=c['id'],t_ms=round(float((b-end)*16),2),last=j==len(bounds)-1,gap_ms=gap*16,raw=v,cpu_ms=cost))
print('model',[(o.name,o.type,o.shape) for o in td.ort_sess.get_outputs()],flush=True)
for r in rows:print(r['id'],r['t_ms'],r['last'],r['gap_ms'],round(r['raw'],4),round(r['cpu_ms'],1))
(out/'endpoint.json').write_text(json.dumps(rows));(out/'tails.json').write_text(json.dumps(tails))
