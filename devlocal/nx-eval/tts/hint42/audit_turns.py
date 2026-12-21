"""Read-only paired F32/H42 continuous-turn audit. JSON to stdout, no text or PCM emitted."""
import argparse
from collections import Counter, OrderedDict, defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import sys
import wave
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT/'runs/cycle32-turns'
EXP = ROOT/'runs/hint42-turns'
sys.path.insert(0, str(ROOT/'apps/Hint42/gateway'))
with patch.dict(sys.modules,{k:Mock() for k in ('turn_detector','fastapi','httpx')}):
    import session_orchestrator as gw
    import hint42 as h


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    return json.loads(path.read_text())


def rows(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def summary(seq):
    a = sorted(seq)
    if not a:
        return {'n':0}
    return dict(n=len(a), total=round(sum(a),2), median=round(median(a),2),
                p95=round(a[math.ceil(.95*len(a))-1],2), min=round(min(a),2), max=round(max(a),2))


def metadata(path, arm, ids):
    cfg = load(ROOT/(arm+'.json'))
    env = load(path/'env.json')
    inv = load(path/'invocation.json')
    app = cfg['APP_VARIANT']
    need(inv['arm']==arm and inv['parts']=='all' and inv['app'].endswith('/apps/'+app), 'arm_or_app')
    need(inv['commands']==['paced14/voice.py '+' '.join(ids)], 'changed_client_or_order')
    need(all(env.get(k)==v for k,v in cfg.items()), 'arm_environment')
    need(env.get('TTS_ROBUST_STREAM')=='1' and env.get('TTS_MEMO41')!='1', 'wrong_stream_mode')
    hashes = load(path/'sha.json')
    prefix = inv['app'].rsplit('/apps/',1)[0]+'/'
    files = ['catalog.json','B.env','voice.py','paced14/voice.py','guard.py']
    files += [str(f.relative_to(ROOT)) for f in (ROOT/'apps'/app).rglob('*.py')]
    for f in files:
        need(hashes.get(prefix+f)==sha((ROOT/f).read_bytes()), 'source_hash:'+f)
    bins = {k:v for k,v in hashes.items() if k.endswith(('/apxinf_py.so','/apxinf-llm-server'))}
    need(len(bins)==3,'binary_manifest')
    return env, bins, inv['kernel']


def logs(path):
    # One final successful/silence-stall anchor per visible clause in the frozen run.
    # A broken pipe has no request ID. Never upgrade it to evidence of silence.
    lines = (path/'tts.log').read_text().splitlines()
    blocks, pending, totals, ready = [], [], Counter(), []
    for line in lines:
        if not line.startswith('[q3tts] '): continue
        s = line[8:]
        if s.startswith('ready in '): ready.append(float(s.split()[2][:-1])); continue
        if s.startswith('listening on '): continue
        if s.startswith('WARNING no EOS'): totals['warning_no_eos'] += 1; continue
        if s.startswith('text=') or s.startswith('gateway stop=stall'):
            state = ('stall' if s.startswith('gateway') else 'ok' if s.endswith('complete=True') else 'incomplete')
            totals[state] += 1
            blocks.append((pending, state, s))
            pending = []
        else:
            state = ('no_onset' if s.startswith('gateway stop=no-onset ') else
                     'broken_pipe' if 'BrokenPipeError' in s else 'unknown_worker')
            totals[state] += 1
            pending.append(state)
    gateway = (path/'gw.log').read_text().splitlines()
    retries = [s for s in gateway if s.startswith('[gw-tts] retry ')]
    tails = [s for s in gateway if s.startswith('[gw-tts] tail-cut ')]
    publications = defaultdict(list)
    sessions = 0
    observed = Counter()
    for line in gateway:
        if 'connection open' in line: sessions += 1
        group = 's'+str(sessions)
        if line.startswith('[gw] ttfa='): observed[group] += 1
        if line.startswith('[hint42] '):
            match = re.fullmatch(r'\[hint42\] learned=(\d+) resident=(\d+)',line)
            need(match and 0 < sessions <= 2,'malformed_publish')
            publications[group].append((observed[group],*map(int,match.groups())))
    return dict(blocks=blocks,retries=retries,tails=tails,published=publications,sessions=sessions,
                worker_counts=dict(totals),unanchored=len(pending),ready_s=ready,observed=observed)


def check_audio(path,row):
    ident = row['id']
    with wave.open(str(path/(row['tag']+'.wav')),'rb') as wav:
        need((wav.getnchannels(),wav.getframerate(),wav.getsampwidth())==(1,24000,2),ident+':wav_format')
        raw = wav.readframes(wav.getnframes())
        need(len(raw)==2*wav.getnframes(),ident+':truncated_wav')
    timeline = row['timeline']
    need(timeline and all(math.isfinite(t) and ep==row['metrics']['epoch'] and type(n) is int and n>0 and not n%2
                          for t,ep,n in timeline),ident+':timeline')
    need(all(a[0]<=b[0] for a,b in zip(timeline,timeline[1:])), ident+':packet_order')
    need(sum(n for _,_,n in timeline)==len(raw) and abs(row['audio_ms']-len(raw)/48)<.03, ident+':audio_bytes')
    samples=np.frombuffer(raw[:len(raw)//480*480],'<i2').astype(float).reshape(-1,240)/32768
    active=np.flatnonzero((samples*samples).mean(axis=1)>.01**2)
    need(len(active)>0 and row['lead_ms']==active[0]*10 and row['active_ms']==len(active)*10,
         ident+':voice_onset')
    end = timeline[0][0]
    stall = elapsed = 0
    first = None
    for t,_,n in timeline:
        stall += max(0,t-end)
        begin = max(end,t)
        if elapsed<=row['lead_ms']<elapsed+n/48:
            first=begin+row['lead_ms']-elapsed
        end = begin+n/48
        elapsed += n/48
    need(first is not None and abs(first-row['voice_ms'])<.03 and timeline[0][0]==row['pcm_ms']
         and abs(row['play_end_ms']-end)<.03 and abs(row['stall_ms']-stall)<.03,ident+':queue_clock')
    return raw


def verify_hint(c, hint, trial, table, turn, issues):
    key = c['key']
    if not isinstance(hint, dict):
        issues.append(key+':missing_hint'); return
    state, first, count, proposal = (hint.get(k) for k in ('state','first_index','silent','proposed'))
    if not (state in ('cold','promoted','bypass') and type(first) is int and type(count) is int
            and 0<=count<=c['attempts'] and type(proposal) is bool and 0<=first<len(c['seq'])):
        issues.append(key+':invalid_hint'); return
    c.update(state=state, first=first, silent=count, proposed=proposal)
    if ((trial is None)!=(state=='bypass') or (first>0)!=(state=='promoted')
            or (trial and first>=trial.variants)):
        issues.append(key+':invalid_order')
    if (count and (not trial or count>=trial.variants or (c['good'] and count>=c['attempts']))):
        issues.append(key+':invalid_silence_count')
    if proposal and not (state=='cold' and trial and 1<c['attempts']<=trial.variants
                         and count==c['attempts']-1 and c['good']):
        issues.append(key+':invalid_proposal')
    old = table.get(c['signature'])
    if old and state=='cold' and turn['next_start']-old['turn_start']<h.TTL:
        issues.append(key+':unexpected_cold')
    if first:
        if not old or old['attempts']-1!=first or old['turn']==c['turn']:
            issues.append(key+':no_prior_matching_commit')
        else:
            c['source'] = old['key']
            c['age_estimate_s'] = round(c['start_est']-old['start_est'],3)
            # Client-relative receive times include scheduling skew. A wider bound
            # uses the next paced turn's monotonic start, not the playout clock.
            upper = turn['next_start']-old['turn_start']
            c['age_upper_s'] = round(upper,3) if math.isfinite(upper) else None
            if not (0<c['age_estimate_s']<h.TTL and old['end_est']<c['start_est']):
                issues.append(key+':invalid_hint_time')
            elif upper>=h.TTL:
                issues.append(key+':ttl_bound_unknown')
            else:
                c['time_verified']=True
        if not c['good'] or c['attempts']>1:
            table.pop(c['signature'],None)


def inspect_run(path,arm):
    exp = arm=='H42'
    data, starts = rows(path/'voice.jsonl'), rows(path/'starts.jsonl')
    ids = [f's{g}_t{i:02d}' for g in (1,2) for i in range(1,15)]
    need([r['id'] for r in data]==ids==[r['id'] for r in starts],'missing_duplicate_or_reordered_turn')
    env,bins,kernel = metadata(path,arm,ids)
    catalog = {r['id']:r for r in load(ROOT/'catalog.json')}
    log = logs(path)
    issues, clauses, turns, retry_lines = [], [], [], []
    learned = defaultdict(list)
    tables = defaultdict(OrderedDict)
    v = gw.VoiceSession.__new__(gw.VoiceSession)
    with patch.dict(os.environ,env,clear=True):
        hints = h.Hints()
        for idx,(r,s) in enumerate(zip(data,starts)):
            ident,group,m = r['id'],r['group'],r['metrics']
            need(group==ident[:2] and r['tag']==s['tag']==ident+'_'+ident and not s['eos'] and not r['eos'],ident+':session')
            need(r['sha256']==catalog[ident]['sha256'] and r['sec']==catalog[ident]['sec'],ident+':input')
            need(m['epoch']==m['seq']==idx%14+1,ident+':epoch_or_sequence')
            start = s['start']
            next_start = starts[idx+1]['start'] if idx+1<len(starts) else math.inf
            need(math.isfinite(start) and next_start>start,ident+':start_clock')
            events = r['events']
            need(all(a[0]<=b[0] for a,b in zip(events,events[1:])),ident+':event_order')
            finals = [(t,e) for t,e in events if e['type']=='llm_final']
            need(len(finals)==1 and finals[0][1]['text']==r['reply'] and finals[0][1]['metrics']==m
                 and finals[0][0]==r['final_ms'],ident+':final')
            need([e['text'] for t,e in events if e['type']=='asr_final']==r['asr'] and len(r['asr'])==1,ident+':asr')
            ev = [(t,e) for t,e in events if e['type']=='tts_clause']
            need(len(ev)==m['clauses'] and ev,ident+':clause_count')
            raw = check_audio(path,r)
            clean = not (r['error'] or r['compromised'] or r['multi_epoch'] or r['early'] or r['barge']
                         or r['replies']!=1 or m.get('history_uncommitted') or m.get('history_status')
                         or any(e['type']=='error' for _,e in events))
            turn = dict(id=ident,group=group,asr=r['asr'],reply=r['reply'],sha=sha(raw),clauses=[],clean=clean,
                        next_start=next_start, temp_mC=s['temp_mC'], first=idx%14==0,
                        spec=m.get('spec_adopt'), **{key:r[key] for key in CLOCKS})
            table = tables[group]
            offset=0
            for j,(t,e) in enumerate(ev):
                key = ident+'#'+str(j)
                need(e['clause_idx']==j and e['epoch']==m['epoch'] and e['sample_rate']==24000 and t<=r['final_ms'],key+':index')
                text=e['text']; seq=tuple(v._tts_robust_candidates(text)); n=e.get('attempts')
                need(type(n) is int and 1<=n<=len(seq),key+':attempt_count')
                end=offset+round(e['audio_ms']*24)*2
                pcm=raw[offset:end];offset=end
                need(0<=end<=len(raw) and abs(len(pcm)/48-e['audio_ms'])<.03,key+':pcm_extent')
                samples=np.frombuffer(pcm[:len(pcm)//240*240],'<i2').astype(np.float32).reshape(-1,120)/32768
                active=int(np.count_nonzero(np.sqrt((samples*samples).mean(axis=1))>float(env.get('TTS_TRIM_THRESHOLD','.01'))))*5
                known=all(type(e.get(f)) is bool for f in ('tail_cut','failed')) and e.get('speech_ms')==active
                if not known: issues.append(key+':unknown_or_mismatched_status')
                good=known and not (e['failed'] or e['tail_cut'] or e.get('error')) and active>0
                if not good: turn['clean']=False
                need(math.isfinite(e['tts_ms']) and e['tts_ms']>0,key+':tts_time')
                c=dict(key=key,turn=ident,group=group,idx=j,seq=seq,signature=(text,seq),attempts=n,
                       tts_ms=e['tts_ms'],pcm=sha(pcm),good=good,failed=e.get('failed'),tail=e.get('tail_cut'),
                       error=e.get('error'),first=0,state='unknown' if exp else 'baseline',proposed=False,
                       turn_start=start,start_est=start+.2+r['sec']+(t-e['tts_ms'])/1000,
                       end_est=start+.2+r['sec']+t/1000,source=None,time_verified=False)
                if exp:
                    trial=hints.begin(text,seq,('offline',0,24000),{})
                    verify_hint(c,e.get('hint42'),trial,table,turn,issues)
                elif 'hint42' in e: issues.append(key+':unexpected_experiment')
                i=c['first'];ordered=[seq[i],*seq[:i],*seq[i+1:]]
                c['winner']=ordered[n-1]
                for k in range(n-1):
                    retry_lines.append(f'[gw-tts] retry clause={j} attempt={k+1}/{len(seq)} text={ordered[k]!r} (no speech onset)')
                turn['clauses'].append(c);clauses.append(c)
            need(offset==len(raw),ident+':unassigned_audio')
            for metric,flag in [('tts_tail_cuts_clauses','tail'),('tts_failed_clauses','failed')]:
                need(m.get(metric,0)==sum(bool(c[flag]) for c in turn['clauses']),ident+':failure_counter')
            proposals = [c for c in turn['clauses'] if c['proposed']]
            if turn['clean'] and proposals:
                for c in proposals:
                    table[c['signature']]=c
                    table.move_to_end(c['signature'])
                    if len(table)>h.LIMIT: table.popitem(last=False)
                learned[group].append((m['seq'],len(proposals)))
            turns.append(turn)
    if log['sessions']!=2 or log['observed']!={'s1':14,'s2':14}: issues.append('session_count')
    if log['unanchored']: issues.append('trailing_worker_events')
    if len(log['ready_s'])!=1: issues.append('worker_restart_or_no_ready')
    if retry_lines!=log['retries']: issues.append('retry_log_mismatch')
    tails=[f"[gw-tts] tail-cut clause={c['idx']} attempt={c['attempts']}/{len(c['seq'])} text={c['winner']!r}"
           for c in clauses if c['tail']]
    if tails!=log['tails']: issues.append('tail_log_mismatch')
    for group in ('s1','s2'):
        receipts=log['published'][group]
        if [(seq,n) for seq,n,_ in receipts]!=learned[group] or any(not 1<=size<=h.LIMIT for _,_,size in receipts):
            issues.append(group+':publication_log_mismatch')
    if len(log['blocks'])!=len(clauses): issues.append('worker_anchors_unaligned')
    extra=log['unanchored']
    for i,c in enumerate(clauses):
        c['worker_ok']=False;c['prior']=[]
        if len(log['blocks'])!=len(clauses):continue
        prior,status,line=log['blocks'][i];c['prior']=prior
        extra+=max(0,len(prior)+1-c['attempts'])
        if len(prior)!=c['attempts']-1:issues.append(c['key']+':unassigned_or_missing_attempt')
        if status=='ok':
            if not line.startswith('text='+repr(c['winner'][:24])+' chunks='):
                issues.append(c['key']+':worker_candidate_mismatch')
            elif len(c['winner'])>24: issues.append(c['key']+':truncated_worker_text')
            else:c['worker_ok']=True
        elif c['good'] or (status=='stall' and c['error']!='silence_stall'):
            issues.append(c['key']+':worker_status_mismatch')
        if c['proposed'] and prior!=['no_onset']*(c['attempts']-1):
            issues.append(c['key']+':unverified_silence')
    return dict(arm=arm,turns=turns,clauses=clauses,issues=issues,env=env,bins=bins,kernel=kernel,
                worker=log['worker_counts'],ready_s=log['ready_s'],extra=extra,learned=dict(log['published']))


CLOCKS = ('pcm_ms','voice_ms','final_ms','stall_ms','play_end_ms')


def anchored(c):
    return c['worker_ok'] and c['prior']==['no_onset']*(c['attempts']-1)


def describe(run):
    cs, ts = run['clauses'], run['turns']
    def keys(test): return [c['key'] for c in cs if test(c)]
    chains = defaultdict(list)
    for c in cs:
        if c['good'] and c['attempts']>1 and anchored(c):
            chains[c['group'],c['signature']].append(c['key'])
    return dict(
        turns=len(ts), clauses=len(cs), attempts=sum(c['attempts'] for c in cs),
        retries=sum(c['attempts']-1 for c in cs), retried=keys(lambda c:c['attempts']>1),
        repeated_confirmed_retry=[v for v in chains.values() if len(v)>1],
        unclean_turns=[t['id'] for t in ts if not t['clean']],
        tail=keys(lambda c:c['tail']), failures=keys(lambda c:c['failed']), errors=keys(lambda c:c['error']),
        unknown_worker_or_prior=keys(lambda c:not anchored(c) and not c['tail']),
        worker=run['worker'], unmatched_worker=run['extra'], issues=run['issues'],
        states=dict(Counter(c['state'] for c in cs)), proposed=keys(lambda c:c['proposed']),
        published_seq_count_resident=run['learned'],
        promoted_first_success=keys(lambda c:c['first'] and c['attempts']==1 and c['good']),
        promoted_fallback=keys(lambda c:c['first'] and c['attempts']>1),
        worker_ready_s=run['ready_s'], start_temperature_mC=summary(t['temp_mC'] for t in ts),
        first_turn_per_socket=[dict(id=t['id'],first_tts_ms=t['clauses'][0]['tts_ms'],
                                    **{k:t[k] for k in CLOCKS}) for t in ts if t['first']],
        clause_tts_ms=summary(c['tts_ms'] for c in cs),
        all_turns_ms={k:summary(t[k] for t in ts) for k in CLOCKS})


def environment(run):
    env = run['env'].copy()
    app = env.pop('APP_VARIANT')
    root = env.pop('RUN_DIR')
    need(env.pop('LLM_PID_FILE')==root+'/llm.pid','pid_path')
    need(env.pop('TTS_HINT42','0')==('1' if run['arm']=='H42' else '0'),'hint_switch')
    key = 'QWEN3_ASR_PY_ROOT'
    need(env[key].endswith('/apps/'+app+'/python'),'asr_app_path')
    env[key]=env[key][:-len(app+'/python')]
    return env


def compare(base, exp):
    need(base['arm']=='F32' and exp['arm']=='H42','wrong_pair')
    need(environment(base)==environment(exp),'environment_mismatch')
    need(base['bins']==exp['bins'] and base['kernel']==exp['kernel'],'binary_or_kernel_mismatch')
    left, right = [{c['key']:c for c in r['clauses']} for r in (base,exp)]
    turns = {t['id']:t for t in base['turns']}
    other = {t['id']:t for t in exp['turns']}
    need(list(turns)==list(other),'turn_order')
    paired = [key for key in left if key in right]
    drift, turn_reasons, prior_history = defaultdict(list), {}, set()
    for ident,t in turns.items():
        u = other[ident]
        reasons = [k for k in ('asr','reply','spec','sha','clean') if t[k]!=u[k]]
        if [c['signature'] for c in t['clauses']] != [c['signature'] for c in u['clauses']]:
            reasons.append('clause_sequence')
        for k in reasons: drift[k].append(ident)
        if t['group'] in prior_history: reasons.append('history_drift')
        if any(k in reasons for k in ('asr','reply','clean')): prior_history.add(t['group'])
        if not (t['clean'] and u['clean']): reasons.append('unclean')
        turn_reasons[ident]=reasons
    def blockers(key):
        if key not in paired: return ['missing_pair']
        b,e = left[key],right[key]
        reasons = list(turn_reasons[e['turn']])
        for run,c in ((base,b),(exp,e)):
            if not (c['good'] and anchored(c)): reasons.append(run['arm']+'_worker_or_status')
            for issue in run['issues']:
                if ':' not in issue or issue.split(':')[0] in (key,c['group'],c['turn']):
                    reasons.append(run['arm']+'_'+issue.split(':')[-1])
        for k in ('signature','winner','pcm'):
            if b[k]!=e[k]: reasons.append(k+'_changed')
        return reasons
    def example(key):
        e = right[key]
        result = dict(key=key,state=e['state'],source=e['source'],first_index=e['first'],
                      H42_attempts=e['attempts'],H42_ms=e['tts_ms'])
        if key in left:
            b=left[key]
            result.update(F32_attempts=b['attempts'],F32_ms=b['tts_ms'],
                          saved_ms=round(b['tts_ms']-e['tts_ms'],2),
                          winner_equal=b['winner']==e['winner'],pcm_equal=b['pcm']==e['pcm'])
        return result
    hits, accepted = [], []
    for key,e in right.items():
        if e['state']!='promoted': continue
        reasons=blockers(key)
        src=e['source']
        old=right.get(src)
        if not e['time_verified']: reasons.append('time_unverified')
        if not (old and old['group']==e['group'] and old['signature']==e['signature']
                and old['turn']<e['turn'] and old['proposed'] and old['state']=='cold'
                and old.get('silent')==old['attempts']-1==e['first']>0
                and old['winner']==e['winner'] and old['pcm']==e['pcm']):
            reasons.append('unverified_source_or_output')
        if old:
            reasons.extend('source_'+r for r in blockers(src))
            receipt=exp['learned'].get(old['group'],[])
            if not any(seq==int(old['turn'][-2:]) and n>0 for seq,n,_ in receipt):
                reasons.append('source_no_commit_receipt')
        if e['attempts']!=1 or key not in left or left[key]['attempts']!=1+e['first']:
            reasons.append('retry_delta_not_explained')
        if not reasons: accepted.append(key)
        hits.append(dict(**example(key),age_estimate_s=e.get('age_estimate_s'),
                         age_upper_s=e.get('age_upper_s'),excluded_by=reasons))
    matched = [k for k in paired if not blockers(k)]
    misses = [k for k in matched if right[k]['state'] in ('cold','bypass')
              and left[k]['attempts']==right[k]['attempts']]
    cohorts = dict(all_non_promoted=misses,
                   eligible_single=[k for k in misses if right[k]['state']=='cold' and right[k]['attempts']==1],
                   eligible_retry=[k for k in misses if right[k]['state']=='cold' and right[k]['attempts']>1],
                   learner=[k for k in misses if right[k]['proposed']],
                   bypass=[k for k in misses if right[k]['state']=='bypass'],
                   first_per_socket=[k for k in misses if turns[right[k]['turn']]['first'] and not right[k]['idx']])
    # Include otherwise matching misses with broken pipes separately. They may
    # capture H42's wait for a stop frame, but cannot prove what the worker did.
    uncertain_misses = [k for k in paired if k not in misses and right[k]['state'] in ('cold','bypass')
                        and left[k]['attempts']==right[k]['attempts']>1 and left[k]['good'] and right[k]['good']
                        and set(blockers(k)) <= {'F32_worker_or_status','H42_worker_or_status'}]
    def cost(k): return right[k]['tts_ms']-left[k]['tts_ms']
    def turn_savings(ids):
        return {m:summary(turns[i][m]-other[i][m] for i in ids) for m in CLOCKS}
    def retries(run):return sum(c['attempts']-1 for c in run['clauses'])
    changed = {k:[i for i in paired if left[i][k]!=right[i][k]] for k in
               ('signature','first','winner','attempts','pcm','tail','failed','error')}
    explained=sum(right[k]['first'] for k in accepted)
    examples={}
    if misses:
        center=median(cost(k) for k in misses)
        examples['typical_miss']=example(min(misses,key=lambda k:abs(cost(k)-center)))
        examples['largest_miss_cost']=example(max(misses,key=cost))
    examples['sources']=[example(k) for k in dict.fromkeys(hit['source'] for hit in hits) if k in right]
    examples['tail_either_arm']=[example(k) for k in paired if left[k]['tail'] or right[k]['tail']]
    examples['repeated_baseline_retries']=[[example(k) for k in chain if k in right]
                                             for chain in describe(base)['repeated_confirmed_retry']]
    return dict(paired_clauses=len(paired),strictly_matched=len(matched),
                missing_in_H42=sorted(left.keys()-right.keys()),new_in_H42=sorted(right.keys()-left.keys()),
                turn_differences=dict(drift),turn_pcm_equal=len(turns)-len(drift.get('sha',[])),
                clause_differences=changed,clause_pcm_equal=len(paired)-len(changed['pcm']),
                all_retry_reduction=retries(base)-retries(exp),verified_retries_saved=explained,
                other_retry_delta=retries(base)-retries(exp)-explained,
                promotions=hits,verified_promotions=accepted,
                verified_tts_saved_ms=summary(-cost(k) for k in accepted),
                paired_overhead_ms={name:summary(cost(k) for k in keys) for name,keys in cohorts.items()},
                unverified_retry_overhead_ms=summary(cost(k) for k in uncertain_misses),
                unverified_retry_pairs=uncertain_misses,
                ready_overhead_s=round(exp['ready_s'][0]-base['ready_s'][0],3)
                    if len(base['ready_s'])==len(exp['ready_s'])==1 else None,
                observed_all_turns_saved_ms=turn_savings(turns),
                observed_verified_turns_saved_ms=turn_savings(sorted({right[k]['turn'] for k in accepted})),
                examples=examples)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--baseline-only',action='store_true')
    mode.add_argument('--require-pair',action='store_true')
    args=parser.parse_args()
    if args.require_pair: need(EXP.is_dir(),'missing_H42_archive')
    base=inspect_run(BASE,'F32')
    result={'F32':describe(base),'status':'baseline_only' if args.baseline_only else 'awaiting_H42'}
    if not args.baseline_only and EXP.is_dir():
        exp=inspect_run(EXP,'H42')
        result.update(status='paired',H42=describe(exp),comparison=compare(base,exp))
    print(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))


if __name__=='__main__':
    try: main()
    except (ValueError,KeyError,IndexError,TypeError,OSError,wave.Error,EOFError) as err:
        detail=str(err) if type(err) is ValueError and re.fullmatch(r'[\w#.:/\-]+',str(err)) else type(err).__name__
        sys.exit('audit blocked: '+detail)
