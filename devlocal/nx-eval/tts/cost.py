"""Decompose actual worker time and compare equal-duration PCM with native reference."""
import json,hashlib,re,math,sys
from pathlib import Path
from statistics import median
import numpy as np

def detail(path,base):
    meta=json.loads((path/'results.json').read_text()); ref=json.loads((base/'results.json').read_text())
    assert meta['texts']==ref['texts']
    lines=(path/'tts.log').read_text(errors='replace').split('listening on 127.0.0.1:18404')[-1].splitlines()
    logs=[{k:float(v) for k,v in re.findall(r'(\w+)=([0-9.]+)',s)} for s in lines if s.startswith('[qwen3-tts] prompt=')]
    reference={r['key']:r for r in ref['rows'] if r['round']==0}
    rows=meta['rows'];timed=len(rows)==len(logs); hits=[]
    for i,row in enumerate(rows):
        k=row['key']; rp=base/'pcm'/(k+'_0.pcm'); cp=path/'pcm'/(k+'_'+str(row['round'])+'.pcm')
        for p,r in [(rp,reference[k]),(cp,row)]:assert hashlib.sha256(p.read_bytes()).hexdigest()==r['sha256']
        a,b=[np.fromfile(p,dtype='<i2').astype('f8') for p in (rp,cp)]
        diff=None
        if a.size==b.size and np.any(a!=b) and np.any(a):diff=10*math.log10(float(np.sum(a*a))/float(np.sum((a-b)**2)))
        hits.append(dict(key=k,round=row['round'],identical=bool(np.array_equal(a,b)),len_delta=int(b.size-a.size),wave_snr_db=diff,**(logs[i] if timed else {})))
    metrics={}
    if timed and logs and all('pred' in r for r in logs):
        total=lambda k:sum(r[k] for r in logs)
        metrics={k+'_ms_per_frame':total(k)/total('frames') for k in ('talker','pred','codec','decode')}
        metrics.update({k+'_ms_median':median(r[k] for r in logs) for k in ('first_frame','prefill','prompt')})
        metrics.update(frames=total('frames'),audio_ms=sum(r['audio_ms'] for r in rows))
    values=[h['wave_snr_db'] for h in hits if h['wave_snr_db'] is not None]
    return dict(run=path.name,reference=base.name,n=len(hits),identical=sum(h['identical'] for h in hits),length_changed=sum(h['len_delta']!=0 for h in hits),min_snr_db=min(values,default=None),**metrics,rows=hits)
if __name__=='__main__':
    out,base,*paths=map(Path,sys.argv[1:]);results=[detail(p,base) for p in [base,*paths]]
    with out.open('x') as f:json.dump(results,f,indent=2,allow_nan=False)
    for r in results:print(r['run'],*(round(v,3) if isinstance(v,float) else v for k,v in r.items() if k not in ('rows','run','reference')))
