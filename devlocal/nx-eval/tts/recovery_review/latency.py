"""Rebuild equal-PCM playout under explicit timing assumptions. No live client or service."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import math
import os
import re
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
import playout
import gap_audit
import schedule_audit

OUT=HERE/'latency'
RUNS={'devMK':('M',14,100),'fitZ23':('Z',4,150)}
FLOORS=(200,320)
COSTS=(1,1.25,1.5,2,2.5)


def require(ok,why):
    if not ok:raise ValueError(why)


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_text())


def clause_bounds(r):
    packets=r['timeline'];ev=[(t,v) for t,v in r['events'] if v['type']=='tts_clause']
    require(len(ev)==r['metrics']['clauses'] and ev and packets,'missing clause or packet')
    require(not r['error'] and not r['multi_epoch'] and not r['compromised'] and r['replies']==1,'unfinished turn')
    pos=0;ends={};clock=-math.inf;epoch=r['metrics']['epoch']
    for i,(t,e,b) in enumerate(packets):
        require(math.isfinite(t) and clock<=t and e==epoch and b>0 and b%2==0,'invalid timeline')
        pos+=b;ends[pos]=i;clock=t
    total=0;bounds=[]
    for i,(t,c) in enumerate(ev):
        require(c['epoch']==epoch and c['clause_idx']==i and c['sample_rate']==24000 and not c['failed'],'bad event')
        total+=round(c['audio_ms']*48)
        require(total in ends and (not bounds or ends[total]>bounds[-1]),'split clause boundary')
        j=ends[total];bounds.append(j)
        require(packets[j][0]<=t and (j+1==len(packets) or packets[j+1][0]>=t),'event order')
    require(total==pos,'missing bytes')
    return ev,bounds


def overlap(r,floor,slow):
    """A causal first-clause trigger. Predict useful overlap from recorded following token span.

    The first emitted packet that reaches the duration floor starts both tasks. No packet
    is released ahead of the trigger. After one task finishes the remaining task reverts
    to observed speed. All later packets move by the same time offset. This is a
    sensitivity model. Neither GPU cost nor the next token span is known at runtime.
    """
    require(slow>=1 and floor>0,'invalid sweep')
    ev,ends=clause_bounds(r);packets=r['timeline'];n=ends[0];acc=0
    if len(ev)<2:return r,None
    for i,(t,_,b) in enumerate(packets[:n+1]):
        acc+=b
        if acc>=48*floor:break
    else:return r,None
    done=ev[0][0];start=ev[1][0]-ev[1][1]['tts_ms']
    deltas=[u for u,v in r['events'] if v['type']=='llm_delta' and done<u<start]
    if len(deltas)<2:return r,None
    span=deltas[-1]-deltas[0];u=min(done-t,span);shift=(slow-2)*u
    moved=[]
    for j,(x,e,b) in enumerate(packets):
        delta=0 if j<=i else (slow-1)*min(x-t,u) if j<=n else shift
        moved.append([x+delta,e,b])
    require(all(a[0]<=b[0] for a,b in zip(moved,moved[1:])) and moved[n+1][0]>=done+(slow-1)*u,'impossible overlap')
    return dict(r,timeline=moved),dict(trigger_packet=i,trigger_ms=t,dispatch_est_ms=start-done,tokens=len(deltas),
        delta_span_ms=span,useful_overlap_ms=u,next_shift_ms=shift)


def metrics(base,r,ref=None):
    if ref is not None:
        require([p[1:] for p in r['timeline']]==[p[1:] for p in ref['timeline']],'packet identity')
    return playout.calculate(base,r)


def one(base,r,workers,notices):
    clauses,bounds=clause_bounds(r)
    zero=playout.calculate(base,r,0)
    require(abs(zero['web_voice_ms']-r['voice_ms'])<.02 and abs(zero['web_all_stall_ms']-r['stall_ms'])<.02,'clock mismatch')
    baseline=metrics(base,r);gaps=list(gap_audit.locate(r))
    require(abs(sum(g['gap_ms'] for g in gaps)-baseline['web_all_stall_ms'])<.02,'gap accounting')
    info=[]
    for i,(t,c) in enumerate(clauses):
        logs=[];lost=0
        for k in range(c['attempts']):
            line=next(workers);logs.append(line)
            stop='no-onset' if k+1<c['attempts'] else 'stall' if c['tail_cut'] else None
            if not stop:
                require('text=' in line and 'complete=True' in line,'worker mismatch')
                continue
            require('gateway stop='+stop+' ' in line,'worker stop mismatch')
            event=next(notices);logs.append(event)
            label='retry' if stop=='no-onset' else 'tail-cut'
            require(f'{label} clause={i} attempt={k+1}/' in event,'gateway retry mismatch')
            if stop=='no-onset':lost+=float(re.search(r'total=([0-9.]+)ms',line)[1])
        j=bounds[i-1]+1 if i else 0
        info.append(dict(event_ms=t,clause=c,worker=logs,no_onset_cost_ms=lost,first_arrival_ms=r['timeline'][j][0],
                         dispatch_est_ms=t-c['tts_ms']-clauses[i-1][0] if i else None))
    candidate={}
    def add(key,moved,model):
        m=metrics(base,moved,r)
        require(m['pcm_sha256']==baseline['pcm_sha256'],'PCM identity')
        candidate[key]=dict(model=model,metrics=m,delta={k:m[k]-baseline[k] for k in (
            'web_voice_ms','web_sustained_ms','web_end_ms','web_underrun_ms','web_max_stall_ms','web_quiet_ms')})
    for floor in FLOORS:
        for slow in COSTS:
            moved,model=overlap(r,floor,slow)
            add(f'overlap-{floor}-{slow}',moved,model)
    for wait in [40,80,160]:
        t0=r['timeline'][0][0]+wait
        add('delay-'+str(wait),dict(r,timeline=[[max(t,t0),e,b] for t,e,b in r['timeline']]),dict(wait_ms=wait))
    m=r['metrics']
    return dict(id=r['id'],input_sha=r['sha256'],reply=r['reply'],asr=r['asr'],wav_sha=sha(base/(r['tag']+'.wav')),
                asr_final_ms=next(t for t,a in r['events'] if a['type']=='asr_final'),tts_first_ms=m['tts_first_ms'],
                spec_adopt=m.get('spec_adopt',0),prebuffer_ms=m['tts_prebuffer_ms'],first_pcm_ms=r['timeline'][0][0],
                packet_ms=r['timeline'][0][2]/48,clauses=info,gaps=gaps,baseline=baseline,candidates=candidate)


def summarize(rows):
    gaps=Counter();rows=list(rows.values())
    for r in rows:
        for g in r['gaps']:gaps[g['kind']]+=g['gap_ms']
    models={}
    for key in rows[0]['candidates']:
        ms=[r['candidates'][key] for r in rows]
        models[key]=dict(total_ms=sum(p['metrics']['web_underrun_ms'] for p in ms),
            worst_ms=max(p['metrics']['web_max_stall_ms'] for p in ms),
            max_voice_cost_ms=max(p['delta']['web_voice_ms'] for p in ms),
            max_sustained_cost_ms=max(p['delta']['web_sustained_ms'] for p in ms),
            better=[r['id'] for r,p in zip(rows,ms) if p['delta']['web_underrun_ms']<-.01],
            worse=[r['id'] for r,p in zip(rows,ms) if p['delta']['web_underrun_ms']>.01])
    return dict(gaps=dict(gaps),total_ms=sum(r['baseline']['web_underrun_ms'] for r in rows),
                worst_ms=max(r['baseline']['web_max_stall_ms'] for r in rows),models=models)


def run(name,inputs):
    app,n,buffer=RUNS[name];base=ROOT/'runs'/name;env=read(base/'env.json');hashes=read(base/'sha.json')
    require(env['LLM_RESUME_AUDIO_MS']=='0' and env['LLM_STOP_HOLD_CLAUSE']=='1' and
        int(env['EDGE_TTS_PREBUFFER_MS'])==buffer and env['TTS_RETRY_ABORT_MS']=='640','env mismatch')
    files=[base/file for file in ('env.json','voice.jsonl','sha.json','gw.log','tts.log')]
    for path in ['gateway/session_orchestrator.py','workers/qwen3_tts_server.py','web/index.html']:
        relative=Path('apps')/app/path
        require([v for k,v in hashes.items() if k.endswith('/'+str(relative))]==[sha(ROOT/relative)],'source mismatch')
        files.append(ROOT/relative)
    inputs.update({str(p.relative_to(ROOT)):sha(p) for p in files})
    workers=iter(s for s in (base/'tts.log').read_text().splitlines() if s.startswith(('[q3tts] text=','[q3tts] gateway stop=')))
    notices=iter(s for s in (base/'gw.log').read_text().splitlines() if s.startswith('[gw-tts]'))
    rows={}
    for r in map(json.loads,(base/'voice.jsonl').read_text().splitlines()):
        require(r['id'] not in rows,'duplicate case')
        rows[r['id']]=one(base,r,workers,notices)
    require(len(rows)==n and next(workers,None) is None and next(notices,None) is None,'unmapped sample')
    return dict(rows=rows,summary=summarize(rows))


def evaluate():
    inputs={str(p.relative_to(ROOT)):sha(p) for p in [HERE/'latency.py',OUT/'quiet.json',ROOT/'playout.py',
            ROOT/'gap_audit.py',ROOT/'schedule_audit.py',ROOT/'reports/scheduleDS.json']}
    arms={k:run(k,inputs) for k in RUNS}
    left,right=[a['rows'] for a in arms.values()]
    paired={k:{f:left[k][f]==right[k][f] for f in ('input_sha','asr','reply','wav_sha')} for k in right if k in left}
    cwd=Path.cwd()
    try:
        os.chdir(ROOT)
        ds=schedule_audit.summary(Path('runs/devD'),Path('runs/devDS'))
    finally:os.chdir(cwd)
    require(json.loads(json.dumps(ds))==read(ROOT/'reports/scheduleDS.json'),'D/DS drift')
    return dict(inputs=inputs,arms=arms,paired=paired,control=ds)


if __name__=='__main__':
    data=evaluate()
    for k,a in data['arms'].items():
        s=a['summary'];print(k,s['gaps'],s['total_ms'])
        for u,c in s['models'].items():print(u,round(c['total_ms'],1),round(c['worst_ms'],1),c['better'],c['worse'])
    print(data['paired'])
    (OUT/'results.json').write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+'\n')
