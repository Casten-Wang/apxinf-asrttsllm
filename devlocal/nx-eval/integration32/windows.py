"""Offline reconstruction with isolated ASR. No echo guard or simultaneous decoding."""
import hashlib, json, os, time, sys
from pathlib import Path as P
import httpx, numpy as np
from ten_vad import TenVad
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from corpus import load

sha=lambda buf:hashlib.sha256(buf).hexdigest()
out=P(os.environ['RUN_DIR'])
assert json.loads((out/'invocation.json').read_text())['parts']=='asr'
cat={r['id']:r for r in json.loads(P('catalog.json').read_text())}
def audio(k):
    a=load(cat[k]['path']);assert sha(a.tobytes())==cat[k]['sha256'];return a
story=audio('w04_story'); memo={}
with httpx.Client(base_url=os.environ['ASR_URL'],timeout=10) as client, (out/'windows.jsonl').open('x') as f:
    for label in ('matchC13-recovery','short19-recovery'):
        src=P('runs',label,'recovery.jsonl')
        for r in map(json.loads,src.read_text().splitlines()):
            k=r['id']
            if k=='echo': continue
            a=audio(k); t=r['stages']; assert sha(a.tobytes())==r['input_hashes']['injection'] and sha(story.tobytes())==r['input_hashes']['w04_story']
            pre=np.concatenate((np.zeros(t['lead']['bytes']//2,np.int16),story,np.zeros(t['onset']['silence_frames']*256,np.int16)))
            x=np.concatenate((pre,a,np.zeros(8192,np.int16))); frames=x[:len(x)//256*256].reshape(-1,256)
            vad=TenVad(hop_size=256,threshold=.5); v=np.array([vad.process(b)[1] for b in frames],int)
            spans=[]
            for i,j in np.where(np.diff(np.r_[0,v,0]))[0].reshape(-1,2):
                start=(int(i)*256-len(pre))/16; n=int(j-i)
                if start < -32 or n<4: continue
                p={}
                for step in (11,16,20,24,29):
                    if n<step:continue
                    raw=frames[i-4:i+step].tobytes(); h=sha(raw)
                    if h not in memo:
                        begin=time.perf_counter(); resp=client.post('/transcribe_pcm',params=dict(sample_rate=16000,format='s16le'),content=raw,headers={'content-type':'application/octet-stream'});elapsed=(time.perf_counter()-begin)*1000
                        resp.raise_for_status();memo[h]=dict(text=resp.json()['text'],sha256=h,ms=round(elapsed,2))
                    p[step]=memo[h]
                spans.append(dict(start=start,n=n,probe=p))
            row=dict(label=label,id=k,sha256=sha(src.read_bytes()),silence=t['onset']['silence_frames'],spans=spans)
            print(json.dumps(row,ensure_ascii=False),file=f,flush=True)
