"""Audit matched automatic-EOS developer runs and replay hypothetical initial buffering."""
from pathlib import Path
from statistics import median
from playout import calculate
from gap_audit import locate
import json, hashlib, math, collections, sys

def load(p):
    def data(f):return json.loads((p/f).read_text())
    env=data('env.json');sha=data('sha.json')
    for k in ('RUN_DIR','LLM_PID_FILE'):env.pop(k)
    runtime={k:v for k,v in sha.items() if '/apps/' in k or k.endswith(('apxinf_py.so','server-r2f','catalog.json','/corpus.py'))}
    client,=[v for k,v in sha.items() if k.endswith('/voice.py')]
    client,=[q for q in map(Path,['voice.py','voice_v1.py']) if hashlib.sha256(q.read_bytes()).hexdigest()==client]
    rows=[r for r in map(json.loads,(p/'voice.jsonl').read_text().splitlines()) if r['group']!='interrupt']
    assert len({r['id'] for r in rows})==len(rows)
    assert all(not r.get('eos') and not r.get('error') and not r.get('multi_epoch') and r.get('voice_ms') is not None and r['replies']==1 for r in rows)
    return env,runtime,client.name,rows

def buffered(r,threshold):
    if not threshold:return r
    first=next((t for t,e in r['events'] if e['type']=='tts_clause' and e.get('audio_ms',0)>0),math.inf)
    total=0; clock=r['timeline'][-1][0]
    for t,epoch,size in r['timeline']:
        total+=size
        if total>=48*threshold:
            clock=t;break
    # Short utterances flush on completion. This is a replay, excluding feedback on server timing.
    clock=min(clock,first)
    return dict(r,timeline=[[max(t,clock),e,b] for t,e,b in r['timeline']])

def quant(data):
    a=sorted(data);return [round(median(a),2),round(a[math.ceil(len(a)*.95)-1],2)]

def summary(a,b):
    env,rt,client,left=load(a);env2,rt2,client2,right=load(b)
    assert rt==rt2 and env.pop('LLM_RESUME_AUDIO_MS')=='320' and env2.pop('LLM_RESUME_AUDIO_MS')=='0' and env==env2
    fields=('id','sha256','asr','eos','ref','reply')
    assert len(left)==len(right)==10
    rows=[];bykind={};replay={}
    for x,y in zip(left,right):
        assert all(x.get(k)==y.get(k) for k in fields)
        u,v=calculate(a,x),calculate(b,y)
        rows.append(dict(id=x['id'],input_sha=x['sha256'],pcm_equal=u['pcm_sha256']==v['pcm_sha256'],early=u,held=v))
    for p,rs in ((a,left),(b,right)):
        costs=collections.Counter()
        for r in rs:
            for g in locate(r):costs[g['kind']]+=g['gap_ms']
        bykind[p.name]={k:round(v,2) for k,v in costs.items()}
        for ms in (0,100,150,160,200,240,320,400):
            metrics=[calculate(p,buffered(r,ms)) for r in rs]
            replay.setdefault(p.name,{})[ms]={**{k:quant(m[k] for m in metrics) for k in ['web_voice_ms','web_sustained_ms','web_underrun_ms','web_max_stall_ms']},'total_ms':round(sum(m['web_underrun_ms'] for m in metrics),2),'any_gap_gt100':sum(m['web_max_stall_ms']>100 for m in metrics)}
    return dict(replayers=[client,client2],matched=len(rows),exact_pcm=sum(r['pcm_equal'] for r in rows),all_gaps=bykind,buffer_replay=replay,rows=rows)
if __name__=='__main__':
    s=summary(Path('runs/devD'),Path('runs/devDS'))
    print(s['matched'],s['exact_pcm'],s['all_gaps']);print('early',s['buffer_replay']['devD'][0]);
    for k,v in s['buffer_replay']['devDS'].items(): print(k,v)
    if len(sys.argv)>1:
        with Path(sys.argv[1]).open('x') as f:json.dump(s,f,ensure_ascii=False,allow_nan=False,indent=2)
