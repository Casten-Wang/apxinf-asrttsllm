"""Read actual packets, sample digests and worker logs. Summarize failed as well as audible rows."""
import sys,json,hashlib,re,math,csv
from statistics import median
from pathlib import Path
from extra.pcm_compare import compare,silence,load,np

def summarize(run,ref):
 data=json.loads((run/'results.json').read_text()); baseline=json.loads((ref/'results.json').read_text())
 assert data['texts']==baseline['texts']
 log=(run/'tts.log').read_text(errors='replace'); status=re.findall(r' complete=(True|False)',log)
 rows=data['rows'];out=[]
 for i,r in enumerate(rows):
    k=r['key'];x=load(run/'pcm'/f"{k}_{r['round']}.pcm");y=load(ref/'pcm'/f'{k}_0.pcm')
    assert hashlib.sha256(x.tobytes()).hexdigest()==r['sha256'] and x.size==sum(r['packet_samples'])==r['samples']
    a=silence(x);b=compare(y,x);on=a['lead_ms'];active=None;stall=None
    if on is not None:
        j=int(np.searchsorted(np.cumsum(r['packet_samples']), (on+5)*24));active=r['arrivals_ms'][j]; start=max(0,on-30)
        prev=np.r_[0,np.cumsum(r['packet_samples'])[:-1]]/24
        stall=max(0.,max(r['arrivals_ms'][t]-active-max(0,prev[t]-start) for t in range(j,len(prev))))
    out.append(dict(run=run.name,**{n:r[n] for n in ('key','round','first_ms','total_ms','rtf','audio_ms','clip_fraction','max_gap_ms','trim_stall_ms')},**a,**b,first_active5=active,stall5=stall,complete=(status[i]=='True') if len(status)==len(rows) else None))
 def quant(k):
    v=sorted(o[k] for o in out if o[k]!=None);return [round(median(v),3),round(v[math.ceil(len(v)*.95)-1],3)] if v else [None,None]
 return dict(run=run.name,requested=len(data['texts'])*data['rounds'],n=len(rows),complete=status.count('True'),exact=sum(o['exact'] for o in out),silent=sum(o['active_ms']==0 for o in out),tail1200=sum(o['tail_ms']!=None and o['tail_ms']>=1200 for o in out),weighted_rtf=round(sum(r['total_ms'] for r in rows)/sum(r['audio_ms'] for r in rows),5),**{k:quant(k) for k in ('first_ms','first_active5','stall5','trim_stall_ms','rtf')},issues=data['issues']),out
if __name__=='__main__':
 target,ref,*runs=map(Path,sys.argv[1:]);target.mkdir(parents=True,exist_ok=True);summ=[];rows=[]
 for run in [ref,*runs]:
    s,r=summarize(run,ref);summ.append(s);rows+=r;print(*(s[k] for k in ('run','n','complete','exact','silent','tail1200','weighted_rtf','first_ms','first_active5','stall5')))
 (target/'tts.json').write_text(json.dumps(summ,indent=2,ensure_ascii=False))
 with (target/'tts.csv').open('w') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
