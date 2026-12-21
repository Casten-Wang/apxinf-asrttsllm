#!/usr/bin/env python3
"""Offline accounting for serial voice.py archives. Never reconstruct an unobserved call as a final."""
import argparse
import array
from collections import Counter
import json
import math
from pathlib import Path
import re
import shlex
from statistics import median
import sys
import wave

sys.dont_write_bytecode=True
from long09_review import ROOT,RUN,load,rows,require,hashfile,inventory,number,cache

SESSIONS=('s1','s2')
DEFAULT=['fitZP04','devMK','devP','fitCap06','fitB03']


def plan(label,inv,catalog,data):
    require(inv['parts']=='all' and len(inv['commands'])==1,'need one serial voice command')
    cmd,*args=shlex.split(inv['commands'][0])
    require(cmd=='voice.py' and args,'voice command')
    expected=[]
    for arg in args:
        key=arg.split(':')[-1]
        batch=[catalog[key]] if key in catalog else [x for x in catalog.values() if x['group']==key]
        require(batch,'unknown case '+arg)
        expected.extend((x,arg.startswith('eos:')) for x in batch)
    require(len(expected)==len(data) and len({r['tag'] for r in data})==len(data),'count/duplicate tag')
    for (x,eos),r in zip(expected,data):
        require(all(r.get(k)==x.get(k) for k in ('group','sha256','ref','id','path','expect','exclude','keywords')) and
                r['eos'] is eos and Path(r['tag']).name==r['tag'],'catalog/order mismatch '+r['id'])
    if label.startswith('match') and '-turns-' in label:
        part=label.rsplit('-turns-',1)[1]
        require(part in ('01','02'),'unknown shard')
        ids=[x['id'] for x in catalog.values() if x['group']==SESSIONS[int(part)-1]]
        require([r['id'] for r in data]==ids and not any(r['eos'] for r in data),'wrong or incomplete shard')


def gateway(log):
    # Snapshot *visible* stages. llm_start is also logged before adopting an already active shadow stream.
    stages=[]
    audio=[]
    sessions=0
    for i,line in enumerate(log.splitlines(),1):
        if 'WebSocket /ws/voice' in line and '[accepted]' in line:sessions+=1
        m=re.search(r'^\[gw\] (llm_start|local_reply) at=',line)
        if m:stages.append((i,m[1],sessions))
        if line.startswith('[gw] ttfa='):
            vals=dict(re.findall(r'\b(\w+)=(local|-?[0-9.]+)',line))
            audio.append((i,vals,sessions))
    return stages,audio,sessions


def audio_check(path,r,epoch):
    """Reconstruct the first active 10 ms frame on the client's packet clock, including packet stalls."""
    packets=r.get('timeline',[])
    if not packets or not number(r.get('voice_ms')):return False
    f=path/(r['tag']+'.wav')
    with wave.open(str(f),'rb') as w:
        require((w.getframerate(),w.getsampwidth(),w.getnchannels())==(24000,2,1),'wav format')
        raw=w.readframes(w.getnframes())
        require(len(raw)==2*w.getnframes()==sum(b for _,_,b in packets),'wav length')
    if any(e!=epoch for _,e,_ in packets):return False
    onset=None
    for i in range(0,len(raw)-479,480):
        v=array.array('h',raw[i:i+480])
        if sys.byteorder!='little':v.byteswap()
        if sum(x*x for x in v)>240*(32768*.01)**2:
            onset=i//48
            break
    if onset is None:return False
    begin=pos=end=0
    require(r['pcm_ms']==packets[0][0] and r['lead_ms']==onset,'client onset')
    for t,_,b in packets:
        start=max(t,end) if pos else t
        if pos<=onset<pos+b/48:begin=start+onset-pos
        end=start+b/48
        pos+=b/48
    require(abs(pos-r['audio_ms'])<.01 and abs(begin-r['voice_ms'])<.01 and abs(end-r['play_end_ms'])<.01,'client playback')
    return True


def decoded(r):
    events=r['events']
    finals=[(t,e) for t,e in events if e['type']=='llm_final']
    asr=[e['text'] for _,e in events if e['type']=='asr_final']
    require(len(finals)==r['replies'] and asr==r['asr'],'event count/asr')
    last=finals[-1] if finals else (None,{'text':'','metrics':{}})
    require((r['final_ms'],r['reply'],r['metrics'])==(last[0],last[1]['text'],last[1].get('metrics') or {}),'final mirror mismatch')
    return [e for _,e in finals]


def classify(e,enabled):
    m=e['metrics']
    u=m.get('llm_usage') or {}
    source=e.get('reply_source',m.get('reply_source'))
    local=source=='local_no_tool'
    if local:
        require(not u and m.get('llm_ttft_ms') is None and all(x.get('llm_generated') is False and
                x.get('tool_executed') is False and x.get('reply_source')==source for x in (e,m)),'inconsistent local route')
        return 'local',None
    if not u:return 'unknown',None
    require(source in (None,'model','llm') and m.get('llm_generated') is not False and e.get('llm_generated') is not False,'bad model route')
    require(all(type(u[k]) is int and u[k]>0 for k in ('prompt_tokens','completion_tokens')) and
            all(number(u[k]) for k in ('ttft_ms','total_ms')) and 0<u['ttft_ms']<=u['total_ms'] and
            abs(m['llm_ttft_ms']-u['ttft_ms'])<=.011,'invalid LLM usage/timing')
    hit=cache(u)
    if enabled=='1':require(hit is not None and u['kv_reason']!='disabled','missing KV evidence')
    if enabled=='0' and hit is not None:require(u['kv_reason']=='disabled' and u['kv_hits']==0,'disabled KV')
    return 'model',hit


def unique_attempts(adopts,rate):
    # Session counter follows round(adopts / attempts, 4). No guess for zero or nonunique inverse.
    if rate is None:return None
    require(number(rate) and 0<=rate<=1,'bad adoption rate')
    if not rate:return None
    require(adopts>0 and rate>=.0001,'impossible adoption rate')
    lo=max(adopts,math.floor(adopts/(rate+.00005))-1)
    hi=math.ceil(adopts/(rate-.00005))+1
    if hi-lo>8:return None
    valid=[n for n in range(lo,hi+1) if round(adopts/n,4)==rate]
    require(valid,'inconsistent speculation totals')
    return valid[0] if len(valid)==1 else None


def trim(history,limit,paired):
    h=history[-2*limit:]
    while len(h)>1 and sum(len(text) for _,text in h)>1500:h=h[1:]
    if paired and h and h[0][0]=='assistant':h=h[1:]
    return h


def same_log(m,stage,audio,local):
    i,s,a=stage
    j,vals,b=audio
    require(i<j and a==b and s==('local_reply' if local else 'llm_start') and
            (vals['llm_ttft']=='local')==local,'gateway stage mismatch')
    for key in ('ttfa','llm_ttft','asr_ms','asr_wait','tts_first','spec_lead_ms','spec_waste_ms','spec_adopt'):
        if key=='llm_ttft' and local:continue
        k=key if key.endswith('_ms') or key=='spec_adopt' else key+'_ms'
        if k in m and m[k] is not None:
            require(key in vals and abs(float(vals[key])-m[k])<=.061,'gateway log mismatch '+key)
    return j


def summarize(records):
    known=[x for x in records if x['hit'] is not None]
    active=[x for x in known if x['reason']!='disabled']
    hits=[x for x in active if x['hit']]
    def timing(items,key):
        v=sorted(x[key] for x in items if number(x[key]))
        return None if not v else dict(n=len(v),p50=round(median(v),2),p95=round(v[math.ceil(len(v)*.95)-1],2))
    keys=('ttft_ms','total_ms','ttfa_ms','voice_ms')
    return dict(finals=len(records),sources=dict(Counter(x['source'] for x in records)),reported=len(known),active=len(active),
                reasons=dict(Counter(x['reason'] for x in records)),hits=len(hits),cached=sum(x['cached'] for x in hits),
                prompt=sum(x['prompt'] for x in active),hit_prompt=sum(x['prompt'] for x in hits),
                gap_hits=sum(x['gap_hits'] for x in records),adopt=sum(x['adopt'] for x in records),discard=sum(x['discard'] for x in records),
                prefix_checked=sum(x['prior_prompt'] is not None for x in hits),
                full_prefix=sum(x['prior_prompt'] is not None and x['cached']>=x['prior_prompt'] for x in hits),
                beyond_prompt=sum(max(0,x['cached']-x['prior_prompt']) for x in hits if x['prior_prompt'] is not None),
                shadow_extra=sum(x['shadow_extra'] or 0 for x in records),shadow_known=sum(x['shadow_extra'] is not None for x in records),
                clean=sum(x['clean'] for x in records),audio_ok=sum(x['audio_ok'] for x in records),
                history_checked=sum(x['history_messages'] is not None for x in records),
                orphan=sum(x['orphan'] for x in records),append=sum(x['append'] is True for x in records),
                lexical_checked=sum(x['lexical'] is not None for x in records),lexical_pass=sum(x['lexical'] is True for x in records),
                past_user_present=sum(x['past_user_present'] is True for x in records),
                past_user_pass=sum(x['past_user_present'] is True and x['lexical'] is True for x in records),
                timing={label:{k:timing(items,k) for k in keys} for label,items in [('all',records),('hits',hits),('active_misses',[x for x in active if not x['hit']])]})


def analyze(path):
    inv=load(path/'invocation.json')
    src=Path('apps')/Path(inv['app']).name/'gateway/session_orchestrator.py'
    env,inv,binary=inventory(path,['voice.py','catalog.json',src])
    code=(ROOT/src).read_text()
    enabled=env.get('APXINF_LLM_KV_REUSE')
    po=env.get('APXINF_LLM_KV_PROMPT_ONLY')=='1'
    limit=min(32,max(1,int(env.get('GW_HISTORY_TURNS','10')))) if 'GW_HISTORY_TURNS' in code else 10
    paired='while rest and rest[0].get("role") == "assistant"' in code
    catalog={x['id']:x for x in load(ROOT/'catalog.json')}
    data=rows(path/'voice.jsonl')
    plan(path.name,inv,catalog,data)
    stages,audio,connections=gateway((path/'gw.log').read_text())
    final_lists=[decoded(r) for r in data]
    aligned=len(stages)==len(audio)==len(data) and all(len(f)==1 for f in final_lists)
    records=[]
    issues=[]
    prior=None
    current_group=None
    ws=counter=0
    for i,(r,finals) in enumerate(zip(data,final_lists),1):
        group=r['group']
        continuous=group in SESSIONS
        if not continuous or current_group!=group:
            current_group=group
            ws+=1
            history=[]
            previous=[]
            prior=None
            adopted=last_attempts=seq=0
            healthy=serial=context=not r.get('compromised')
        seq+=1
        bad_session=bool(r['error'] or r['multi_epoch'] or len(r['asr'])!=1 or len(finals)!=1)
        if bad_session or r.get('compromised') or r.get('barge') or r.get('early'):
            healthy=serial=context=False
            issues.append([i,'session_or_turn'])
        if not finals:issues.append([i,'missing_final'])
        for idx,e in enumerate(finals,1):
            m=e['metrics']
            u=m.get('llm_usage') or {}
            mode,hit=classify(e,enabled)
            epoch=e['epoch']
            require(m['epoch']==epoch,'epoch mismatch')
            events=[v for _,v in r['events'] if v.get('epoch')==epoch]
            clauses=[v for v in events if v['type']=='tts_clause']
            transcript=[v['text'] for v in events if v['type']=='asr_final']
            delta=''.join(v['delta'] for v in events if v['type']=='llm_delta')
            if not bad_session:
                require(delta==e['text'] and transcript==r['asr'],'stream/final mismatch')
                require(m['seq']==seq and len(clauses)==m['clauses'],'sequence/clauses')
            # A TTS failure need not prevent a full text commit on older gateways. It never
            # invalidates a complete sequence of speculation metrics by itself.
            current_text=bool(mode!='unknown' and e['text'] and transcript and transcript[0].strip())
            context=context and current_text
            text_commit=current_text and not (m.get('history_uncommitted') or m.get('history_status'))
            failed=[c.get('clause_idx') for c in clauses if c['failed']]
            cut=[c.get('clause_idx') for c in clauses if c.get('tail_cut')]
            audio_ok=bool(not bad_session and audio_check(path,r,epoch) and clauses and not failed and not cut and
                          not m.get('tts_failed_clauses') and not m.get('tts_tail_cuts_clauses'))
            if not text_commit or not audio_ok:
                healthy=False
                issues.append([i,'audio_or_history',m.get('history_status'),dict(failed=failed,tail_cut=cut)])
            log_line=same_log(m,stages[i-1],audio[i-1],mode=='local') if aligned else None
            if aligned:
                require(stages[i-1][2]==ws and (i==1 or audio[i-2][0]<stages[i-1][0]),'websocket/order mismatch')
            adopt=m.get('spec_adopt',0)
            discard=m.get('spec_discard',0)
            require(adopt in (0,1) and discard in (0,1) and adopt+discard==m.get('spec_attempted',0)<=1 and
                    not (adopt and mode=='local'),'spec disposition')
            adopted+=adopt
            attempts=unique_attempts(adopted,m.get('spec_adopt_rate')) if serial else None
            extra=None
            if attempts is not None and last_attempts is not None:
                extra=attempts-last_attempts-adopt-discard
                require(extra>=0,'regressing speculation total')
            last_attempts=attempts
            gap=0
            if hit is not None:
                gap=u['kv_hits']-counter-int(hit)
                require(gap>=0,'counter regression')
                counter=u['kv_hits']
            text=transcript[0] if transcript else ''
            pending=trim(history+[('user',text)],limit,paired)
            append=bool(previous and pending[:-2]==previous) if context and seq>1 else None
            if context and hit:
                require(prior and prior['source']=='model' and append,'hit without compatible prior history')
                cap=prior['prompt']+(0 if po else prior['completion'])
                require(u['kv_cached_tokens']<=cap,'cached beyond predecessor')
            history=trim(pending+[('assistant',e['text'])],limit,paired)
            previous=pending
            expect=r.get('expect') or []
            def present(s):return all(any(word in s for word in alt) for alt in expect)
            lexical=(present(e['text']) and not any(z in e['text'] for z in (r.get('exclude') or []))) if expect else None
            past_user='\n'.join(t for role,t in pending[:-1] if role=='user')
            past_only=(present(past_user) and not any(word in text for alt in expect for word in alt)) if context and expect else None
            reason=u.get('kv_reason','unreported' if mode=='model' else mode)
            rec=dict(line=i,final=idx,id=r['id'],group=group,seq=m['seq'],epoch=epoch,gw_line=log_line,source=mode,
                     reason=reason,hit=hit,cached=u.get('kv_cached_tokens'),counter=u.get('kv_hits'),gap_hits=gap,
                     prompt=u.get('prompt_tokens'),completion=u.get('completion_tokens'),ttft_ms=u.get('ttft_ms'),
                     total_ms=u.get('total_ms'),ttfa_ms=m.get('ttfa_ms'),voice_ms=r.get('voice_ms') if len(finals)==1 else None,
                     adopt=adopt,discard=discard,shadow_attempts=attempts,shadow_extra=extra,
                     clean=healthy,audio_ok=audio_ok,failed=failed,tail_cut=cut,append=append,
                     history_messages=len(pending) if context else None,
                     prior_prompt=prior['prompt'] if context and prior and prior['source']=='model' else None,
                     past_user_present=past_only,history_status=m.get('history_status'),
                     orphan=context and pending[0][0]=='assistant',lexical=lexical,current_supplies=present(text) if expect else None,
                     asr_matches_ref=re.sub(r'\W','',text)==re.sub(r'\W','',r['ref']),asr=text,reply=e['text'])
            records.append(rec)
            prior=rec
            context=context and text_commit
        if bad_session:current_group=None
    if not aligned or connections!=ws:issues.append([0,'gateway_alignment',len(stages),len(audio),connections,ws])
    turns=[x for x in records if x['group'] in SESSIONS]
    follows=[x for x in turns if x['seq']>1]
    return dict(label=path.name,arm=inv['arm'],binary=binary,voice_sha256=hashfile(path/'voice.jsonl'),
                gw_sha256=hashfile(path/'gw.log'),llm_sha256=hashfile(path/'llm.log'),
                policy='prompt-only' if enabled=='1' and po else 'full' if enabled=='1' else 'disabled' if enabled=='0' else 'unreported',
                inputs=len(data),aligned=aligned,connections=connections,gw_stages=len(stages),gateway_ttfa=len(audio),
                model_stage=sum(s=='llm_start' for _,s,_ in stages),local_stage=sum(s=='local_reply' for _,s,_ in stages),
                issues=issues,last_counter=counter if any(x['counter'] is not None for x in records) else None,
                min_model_calls=sum(x['source']=='model' for x in records)+sum(x['gap_hits'] for x in records),
                missing_finals=[i for i,x in enumerate(final_lists,1) if not x],
                multiple_finals=[i for i,x in enumerate(final_lists,1) if len(x)>1],
                all=summarize(records),turns=summarize(turns),followups=summarize(follows),
                clean_followups=summarize([x for x in follows if x['clean']]),records=records)


def select(labels,matches):
    selected=[RUN/x for x in labels]
    if matches:
        discovered=sorted(p for p in RUN.glob('match*-turns-*') if p.is_dir())
        require(discovered,'no local match*-turns-* archives')
        selected.extend(discovered)
    return list(dict.fromkeys(selected or [RUN/x for x in DEFAULT]))


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('labels',nargs='*',help='archive basenames under runs/')
    ap.add_argument('--matches',action='store_true',help='include all match*-turns-* shards')
    ap.add_argument('--summary',action='store_true',help='omit per-final details')
    ap.add_argument('--strict',action='store_true',help='also fail on recorded session/audio issues')
    args=ap.parse_args()
    output=[]
    for p in select(args.labels,args.matches):
        try:
            result=analyze(p)
            if args.summary:del result['records']
            output.append(result)
        except (KeyError,ValueError,OSError,TypeError,wave.Error) as err:
            output.append(dict(label=p.name,error=str(err)))
    print(json.dumps(output,indent=2,ensure_ascii=False))
    raise SystemExit(int(any('error' in x or not x.get('aligned') or (args.strict and x.get('issues')) for x in output)))
