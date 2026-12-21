"""Offline comparison of completed JS, JS23 and DS runs plus direct Mandarin and available holdouts."""
import asyncio
from bisect import bisect_left
from collections import Counter
import json
import math
from pathlib import Path
import re
from statistics import median
import sys
from unittest.mock import patch
import wave
import numpy as np
import latency as l
from tts.onset_audit import replay_za as z
sys.path.insert(0,str(l.ROOT/'tts'))
import heldout

ROOT=l.ROOT
OUT=l.HERE/'window'
sha,read,require=l.sha,l.read,l.require
BASE=ROOT/'runs'
WINDOW='APXINF_QWEN3TTS_'
ARMS=('devJS','devJS23','devDS')
HOLD=('hold03B','hold03T23')


def profile(name):
    p=BASE/name;env=read(p/'env.json');hashes=read(p/'sha.json');log=(p/'tts.log').read_text()
    captured=[(int(a),int(b),int(c)) for a,b,c in re.findall(r'codec graph (\d+) frames captured: \d+ nodes, workspace (\d+)/(\d+) bytes',log)]
    cap=int(env[WINDOW+'MAX_WINDOW']);init=int(env[WINDOW+'STREAM_FRAMES']);shared=int(env[WINDOW+'CODEC_SHARED_BUCKET'])
    require([x[0] for x in captured]==list(map(int,env[WINDOW+'CODEC_BUCKETS'].split(','))),'graph drift '+name)
    terminal=Counter(int(v) for v in re.findall(r' stream=(\d+)$',log,re.M))
    require(terminal and min(terminal)>=init and max(terminal)==cap,'stream configuration drift '+name)
    native,=[v for k,v in hashes.items() if k.endswith('/apxinf_py.so') and 'tts' in k]
    worker,=[v for k,v in hashes.items() if k.endswith('/workers/qwen3_tts_server.py')]
    return dict(window=cap,first_frames=init,terminal_windows=terminal,shared=shared,graphs=captured,tts_binary=native,worker=worker,
                files={f:sha(p/f) for f in ('env.json','sha.json','tts.log','invocation.json')})


def read_pcm(p,r):
    with wave.open(str(p/(r['tag']+'.wav')),'rb') as w:
        require((w.getnchannels(),w.getsampwidth(),w.getframerate())==(1,2,24000),'format')
        raw=w.readframes(w.getnframes())
    require(len(raw)==sum(row[2] for row in r['timeline']),'missing packet')
    return raw


def audio(raw,boundaries):
    x=np.frombuffer(raw,'<i2').astype(float)/32768
    bins=x[:len(x)//240*240].reshape(-1,240);power=np.mean(bins*bins,axis=1);hits=np.flatnonzero(power>.01**2)
    jumps=[abs(float(x[k]-x[k-1])) for k in boundaries if 0<k<len(x)]
    return dict(sha256=z.digest(raw),duration_ms=len(x)/24,active_ms=len(hits)*10,
        lead_ms=int(hits[0])*10 if len(hits) else None,quiet_ms=int((max(np.diff(hits))-1)*10) if len(hits)>1 else None,
        rms=float(np.sqrt(np.mean(x*x))),clip_samples=int(np.count_nonzero(np.abs(x)>=.999)),
        max_seam=max(jumps,default=None),boundaries=len(jumps))


def compare(raw,other):
    # Do not align, trim or exclude divergent lengths. An unequal pair has no sample-aligned score.
    if len(raw)!=len(other):return dict(equal_length=False,delta_ms=(len(other)-len(raw))/48,identical=False)
    a,b=[np.frombuffer(v,'<i2').astype(float)/32768 for v in (raw,other)];diff=a-b
    x,y=[t[:len(t)//240*240].reshape(-1,240) for t in (a,b)]
    ra,rb=[np.sqrt(np.mean(t*t,axis=1)) for t in (x,y)];active=np.maximum(ra,rb)>.01
    changed=np.flatnonzero(diff);p=float(np.sum(a*a));q=float(np.sum(diff*diff))
    result=dict(equal_length=True,delta_ms=0,identical=not len(changed),first_diff_ms=int(changed[0])/24 if len(changed) else None,
                different_samples=len(changed),max_abs=float(np.max(abs(diff))),
                snr_db=10*math.log10(p/q) if p and q else None,active_change_bins=int(np.sum((ra>.01)!=(rb>.01))))
    if active.any():
        scale=np.maximum(ra,rb)[active]
        d=np.sqrt(np.mean((x[active]-y[active])**2,axis=1))/scale
        levels=np.abs(20*np.log10(np.maximum(ra[active],1e-8)/np.maximum(rb[active],1e-8)))
        result.update(relative_rms_p95=float(np.quantile(d,.95)),worst_active_bin_ms=int(np.flatnonzero(active)[np.argmax(d)])*10,
                      relative_rms_max=float(max(d)),level_change_p95_db=float(np.quantile(levels,.95)),max_level_change_db=float(max(levels)))
    return result


def worker_stats(base,attempts):
    lines=(base/'tts.log').read_text().split('[q3tts] listening on ')[1].splitlines()
    trace=[];timing=None
    for line in lines:
        if ' prompt=' in line:timing=line
        if not line.startswith(('[q3tts] text=','[q3tts] gateway stop=')):continue
        rec=dict(worker_ms=float(re.search(r'total=([\d.]+)ms',line)[1]),key=re.sub(r' (first|total)=[\d.]+ms','',line))
        if ' text=' in line:
            require(timing and line.endswith('complete=True'),'missing timing')
            rec.update(codec_ms=float(re.search(r'codec=([\d.]+)ms',timing)[1]),frames=int(re.search(r'frames=(\d+)',timing)[1]))
        timing=None;trace.append(rec)
        if len(trace)==attempts:break
    require(len(trace)==attempts,'unmatched worker calls')
    return dict(attempts=len(trace),complete=sum('frames' in t for t in trace),
                total_worker_ms=sum(t['worker_ms'] for t in trace),codec_ms=sum(t.get('codec_ms',0) for t in trace),
                frames=sum(t.get('frames',0) for t in trace),trace=trace)


def voice(name):
    p=BASE/name;rows={};raw={};gaps=Counter();interrupt={};calls=0
    for r in map(json.loads,(p/'voice.jsonl').read_text().splitlines()):
        uid=r['id'];require(not r['error'] and not r['compromised'] and uid not in rows and uid not in interrupt,'corrupt row')
        if r['group']=='interrupt':
            interrupt[uid]={k:r[k] for k in ('sha256','barge','replies','multi_epoch','reply')};continue
        require(not interrupt,'interrupt interleaved')
        ev,ends=l.clause_bounds(r);calls+=sum(c['attempts'] for _,c in ev)
        m=l.playout.calculate(p,r);zero=l.playout.calculate(p,r,0)
        require(abs(zero['web_voice_ms']-r['voice_ms'])<.02 and abs(zero['web_all_stall_ms']-r['stall_ms'])<.02,'client parity')
        issues=list(l.gap_audit.locate(r))
        for g in issues:gaps[g['kind']]+=g['gap_ms']
        raw[uid]=read_pcm(p,r);sizes=[i[2]//2 for i in r['timeline']];a=audio(raw[uid],np.cumsum(sizes)[:-1])
        require(a['active_ms']==r['active_ms'] and a['sha256']==m['pcm_sha256'],'PCM activity drift')
        clauses=[{k:c.get(k) for k in ('text','attempts','tail_cut','failed','audio_ms')} for _,c in ev]
        rows[uid]=dict(input_sha=r['sha256'],asr=r['asr'],reply=r['reply'],clauses=clauses,sizes=sizes,metrics=m,audio=a,gaps=issues,
                       tts_ms=sum(c['tts_ms'] for _,c in ev),speech_ms=sum(c['speech_ms'] for _,c in ev))
    require(len(rows)==10 and len(interrupt)==(0 if name=='devDS' else 10),'unexpected sample set')
    metrics=[x['metrics'] for x in rows.values()];total=sum(x['audio']['duration_ms'] for x in rows.values())
    stats={k:dict(median=median(q[k] for q in metrics),maximum=max(q[k] for q in metrics),total=sum(q[k] for q in metrics))
           for k in ('web_voice_ms','web_sustained_ms','web_underrun_ms','web_max_stall_ms','web_quiet_ms')}
    stats.update(audio_ms=total,underrun_per_audio_second=stats['web_underrun_ms']['total']*1000/total,
                 tts_to_audio=sum(x['tts_ms'] for x in rows.values())/total,gap_ms=dict(gaps),
                 cut=[u for u,x in rows.items() if any(c['tail_cut'] for c in x['clauses'])],
                 over100=sum(q['web_max_stall_ms']>100 for q in metrics),over300=sum(q['web_max_stall_ms']>300 for q in metrics))
    return dict(rows=rows,summary=stats,interrupt=interrupt,worker=worker_stats(p,calls),input_log=sha(p/'voice.jsonl')),raw


def match_voice():
    a,b,d=ARMS;values={};audio_bank={}
    for name in ARMS:values[name],audio_bank[name]=voice(name)
    env=[read(BASE/k/'env.json') for k in ARMS];hashes=[read(BASE/k/'sha.json') for k in ARMS]
    def settings(x,y):return {k:[x.get(k),y.get(k)] for k in sorted(x.keys()|y.keys()) if x.get(k)!=y.get(k) and k not in ('RUN_DIR','LLM_PID_FILE')}
    require(set(settings(*env[:2]))=={WINDOW+'CODEC_BUCKETS',WINDOW+'CODEC_SHARED_BUCKET'},'extra settings changed')
    require(all(hashes[0][k]==hashes[1][k] for k in hashes[0].keys()&hashes[1].keys()),'shared file changed')
    require(values[a]['interrupt']==values[b]['interrupt'],'interrupt mismatch')
    require([v['key'] for v in values[a]['worker']['trace']]==[v['key'] for v in values[b]['worker']['trace']],'worker mismatch')
    pairs={}
    for k,x in values[a]['rows'].items():
        y=values[b]['rows'][k];other=values[d]['rows'][k]
        require(all(x[f]==y[f] for f in ('input_sha','asr','reply','clauses','sizes')),'unmatched JS '+k)
        require(x['input_sha']==other['input_sha'] and x['asr']==other['asr'],'DS input mismatch')
        pairs[k]=dict(ds_same_reply=x['reply']==other['reply'],ds_same_clauses=x['clauses']==other['clauses'],
            delta={f:y['metrics'][f]-x['metrics'][f] for f in ('web_voice_ms','web_sustained_ms','web_underrun_ms','web_max_stall_ms','web_quiet_ms')},
            pcm=compare(audio_bank[a][k],audio_bank[b][k]),speech_change_ms=y['speech_ms']-x['speech_ms'])
    return dict(arms=values,pairs=pairs,JS_to_JS23=settings(*env[:2]),DS_to_JS=settings(env[2],env[0]))


def hold_state(p):
    if not (p/'results.json').is_file():return 'unavailable'
    result=read(p/'results.json');attempts=result.get('attempts',[])
    if len(attempts)<48 or any(t['status']=='started' for t in attempts):return 'unfinished'
    meta=read(p/'heldout.json');plan=heldout.frozen()
    require(sha(p/'plan.json')==meta['plan_sha256']==result['plan_sha256']==heldout.PIN and
            list(result['texts'].items())==list(heldout.mapping(plan,'text').items()) and
            read(p/'references.json')==heldout.mapping(plan,'spoken') and result['rounds']==1 and
            [r['key'] for r in attempts]==list(result['texts']) and
            [(r['key'],r['sha256']) for r in attempts if r['status']=='captured']==[(r['key'],r['sha256']) for r in result['rows']],
            'holdout changed')
    if len(result['rows'])!=48:return 'missing captures'
    if not all((p/f).is_file() for f in ('tts.log','sha.json','env.json','invocation.json')):return 'missing evidence'
    return 'available'


async def direct(name,n):
    data={};raw={};totals=[]
    with patch.dict(z.SOURCES,{name:n}):
        for info,attempt in z.recordings(name):
            packets,times,total,status=attempt;uid=info['key'];raw[uid]=b''.join(packets);sizes=[len(x)//2 for x in packets]
            require(max(sizes)<=1920*int(read(BASE/name/'env.json')[WINDOW+'MAX_WINDOW']),'window exceeded')
            a=audio(raw[uid],np.cumsum(sizes)[:-1]);r=z.play(list(zip(times,packets)));web=await z.replay('Z',info['text'],[attempt])
            valid=info['source_complete'] and a['active_ms']>=100
            data[uid]=dict(text=info['text'],complete=info['source_complete'],sizes=sizes,audio=a,first_ms=times[0],total_ms=total,
                raw_stall_ms=r['stall_ms'],z_voice_ms=web['voice_ms'],z_stall_ms=web['stall_ms'],z_failed=web['meta']['failed'],z_cut=web['meta']['tail_cut'])
            totals.append((total,a['duration_ms'],valid))
    def rtf(mask):return sum(t for t,_,ok in totals if ok or not mask)/sum(d for _,d,ok in totals if ok or not mask)
    return dict(rows=data,log=sha(BASE/name/'results.json'),summary=dict(n=n,all_rtf=rtf(False),complete_active_rtf=rtf(True),
        complete_active=sum(ok for _,_,ok in totals),incomplete=[k for k,v in data.items() if not v['complete']],
        low_activity=[k for k,v in data.items() if v['audio']['active_ms']<100],
        late=[k for k,v in data.items() if (v['audio']['lead_ms'] or 0)>=900],
        z_failure=[k for k,v in data.items() if v['z_failed']],z_tail=[k for k,v in data.items() if v['z_cut']],
        z_stall_ms=sum(r['z_stall_ms'] or 0 for r in data.values()),raw_stall_ms=sum(r['raw_stall_ms'] or 0 for r in data.values()),
        first_median_ms=median(r['first_ms'] for r in data.values()),max_packet_ms=max(max(r['sizes']) for r in data.values())/24)),raw


def repacket(raw,actual,times,target):
    # Only defer and split recorded PCM. Never invent an earlier availability time.
    require(len(times)==len(actual) and len(raw)==2*sum(target)==2*sum(actual) and
            all(n>0 for n in [*actual,*target]) and times==sorted(times),'repacketization input')
    marked=np.cumsum(actual).tolist();parts=[];pos=0
    for n in target:
        end=pos+n;parts.append((times[bisect_left(marked,end)],raw[2*pos:2*end]));pos=end
    require(b''.join(x for _,x in parts)==raw,'payload changed')
    return z.play(parts)


def cadence(data,bank):
    # Hold the decoder, actual packet availability, and PCM fixed. Only change browser delivery.
    result={}
    for k in ('langB','langT23'):
        after={};stats=read(BASE/k/'results.json')['rows']
        for sample in stats:
            uid=sample['key']+'_'+str(sample['round']);row=data[k]['rows'][uid]
            clock=sample['arrivals_ms'];raw=bank[k][uid];old=data['langA']['rows'][uid]['sizes']
            a=repacket(raw,row['sizes'],clock,row['sizes']);b=repacket(raw,row['sizes'],clock,old)
            require(a['pcm_sha256']==b['pcm_sha256']==row['audio']['sha256'] and a['stall_ms']==row['raw_stall_ms'],'replay parity')
            after[uid]=dict(original=a['stall_ms'],regrouped=b['stall_ms'],first=a['voice_ms'],regrouped_first=b['voice_ms'])
        result[k]=dict(rows=after,active=sum(x['original'] is not None for x in after.values()),
                changed=sum(x['regrouped']!=x['original'] for x in after.values()),
                total_ms=sum(x['regrouped'] or 0 for x in after.values()))
    return result


def pair_direct(x,y,rx,ry):
    require(list(rx)==list(ry),'key change');pairs={}
    for k in rx:
        a=x['rows'][k];b=y['rows'][k];require(a['text']==b['text'],'request changed')
        pairs[k]=dict(pcm=compare(rx[k],ry[k]),same_sizes=a['sizes']==b['sizes'],
            changed={f:[a[f],b[f]] for f in ('complete','z_failed','z_cut') if a[f]!=b[f]},
            audio_changes={f:[a['audio'][f],b['audio'][f]] for f in ('duration_ms','active_ms','lead_ms','quiet_ms','clip_samples') if a['audio'][f]!=b['audio'][f]})
    return pairs


async def evaluate():
    state={k:hold_state(BASE/k) for k in HOLD};names=['langA','langB','langT23']+[k for k,v in state.items() if v=='available']
    result=dict(hold=state,hold_plan_sha=heldout.PIN,profiles={k:profile(k) for k in (*ARMS,*names)},voice=match_voice(),direct={},pairs={},
        scripts={p.name:sha(p) for p in (Path(__file__),l.HERE/'latency.py',ROOT/'playout.py',ROOT/'gap_audit.py',ROOT/'tts/onset_audit/replay_za.py',ROOT/'tts/heldout.py')})
    bank={}
    for k in names:result['direct'][k],bank[k]=await direct(k,48 if k in HOLD else 24)
    for x,y in [('langA','langB'),('langB','langT23'),HOLD]:
        if x in bank and y in bank:result['pairs'][x+'-'+y]=pair_direct(result['direct'][x],result['direct'][y],bank[x],bank[y])
    result['cadence']=cadence(result['direct'],bank)
    return result


if __name__=='__main__':
    r=asyncio.run(evaluate());OUT.mkdir(exist_ok=True)
    (OUT/'comparison.json').write_text(json.dumps(r,ensure_ascii=False,allow_nan=False,indent=2)+'\n')
    print('holdout',r['hold'])
    for name,arm in r['voice']['arms'].items():print(name,arm['summary'],{k:v for k,v in arm['worker'].items() if k!='trace'})
    for name,arm in r['direct'].items():print(name,arm['summary'])
    for name,group in [('J',r['voice']['pairs']),*r['pairs'].items()]:
        print(name,[(k,v['pcm']['snr_db'],v['pcm'].get('max_level_change_db')) for k,v in group.items() if v['pcm'].get('snr_db') is not None][:12]);print('changed',[(k,v.get('changed'),v.get('audio_changes')) for k,v in group.items() if v.get('changed') or v.get('audio_changes')][:5])
