#!/usr/bin/env python3
"""Offline batch appendix for nx-eval. No network or subprocesses.

python3 -B voice_report.py --out reports/pilot B=runs/devB D=runs/devD
python3 -B voice_report.py --out reports/suite --tails runs/semProbe/tails.json B=runs/refB F=runs/refF
A run directory with a probe JSONL is a single batch. Otherwise use PREFIX-common,
PREFIX-turns, etc. A runs/PREFIX or reports/shards/PREFIX input discovers both trees.
Verified merged batches take precedence over ordinary batches with the same name.
The first label is the baseline. A rerun updates this tool's files.
"""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import shlex
import wave

import numpy as np
import assess
import gap_audit
import playout
import recovery
import wire
from readback import score

ROOT=Path(__file__).resolve().parent
SCHEMA='nx-voice-appendix-v1'
MIX='''noise_white_s10_w00 noise_babble_s00_w03_fruits noise_tv_s05_w00 noise_music_s00_n01_short_statement
reverb_rt80_w00_weather echo_delay80ms_09db_w03_fruits gain_m30db_w03_fruits clip_hard20db_w00_weather
band_telephone_q_f09 drop_w03_fruits_150ms gap_900ms_at450ms_w00_weather hum_60hz_m18db_q_f09'''.split()
CONTROLS='w00_weather w03_fruits n02_short_command n04_q_pause350 n05_s_pause600 n06_open_pause1000 n07_open_trailing p01_qf09_pause660'.split()
REPEAT='w00_weather w01_greet n02_short_command w03_fruits w04_story'.split()
REPS=['repeat-'+str(i) for i in range(1,4)]
PARTS=['common','turns','barge','controls','hard','recovery','wire']+REPS
SHARDED=('common','turns','hard','extra')
SOURCE_FIELDS=('source_path','source_line','source_voice_sha256','shard')
TIMES=('voice_ms','web_voice_ms','web_sustained_ms','speech_to_web_ms','web_underrun_ms','web_max_stall_ms','web_quiet_ms')


def selections(catalog):
    group=defaultdict(list)
    first={}
    for k,c in catalog.items():
        group[c['group']].append(k)
        if c['group']=='holdout':
            first.setdefault(c['speaker'],k.split('_')[0])
    group['real']=[k for k in group['holdout'] if k.split('_')[0] in first.values() and catalog[k]['condition'] in ('clean','lp800','noise0','mixed')]
    group['mix']=MIX
    def expand(args):
        result=[]
        for arg in args:
            k=arg.split(':')[-1]
            ids=group.get(k,[k] if k in catalog else None)
            if not ids:
                return None
            result.extend(('eos:' if arg.startswith('eos:') else '')+x for x in ids)
        return result or None
    plans=dict(common=expand(['base']),turns=expand(['s1','s2']),barge=expand(['interrupt']),
               controls=['eos:'+x for x in CONTROLS],hard=expand(['mix','real']),degraded=expand(['degraded']),
               recovery=list(recovery.DEFAULT),wire=list(wire.CASES))
    plans['extra']=[i for i in group['degraded'] if i not in MIX]
    plans.update({p:REPEAT for p in REPS})
    return plans,expand


def single_plan(commands,kind,expand):
    plan=[]
    for command in commands:
        fields=shlex.split(command)
        meeting = kind=='voice' and fields[:1]==['meeting10/meeting_probe.py']
        if not fields or (not meeting and Path(fields[0]).name!=kind+'.py'):
            continue
        ids=(expand(fields[1:]) if kind=='voice' else list(wire.CASES) if kind=='wire'
             else fields[1:] or list(recovery.DEFAULT))
        if not ids:
            return None
        plan+=ids
    return plan or None


def coverage(ids,expected):
    actual=Counter(ids)
    base=dict(received=len(ids),planned=len(expected) if expected else None,
              duplicates={k:v for k,v in actual.items() if v>1},covered=None,missing=None,extra=None)
    if expected:
        want=Counter(expected)
        base.update(covered=sum((want&actual).values()),missing=list((want-actual).elements()),
                    extra=list((actual-want).elements()))
    return base


def endpoint(raw,r):
    """Keep the requested mode distinct from what actually finalized ASR."""
    triggers=r['triggers']
    if not r['eos']:
        if 'explicit_eos' in triggers:
            r['failures'].append('unexpected_explicit_eos')
        return
    # Older probes may have only the original ASR event. A summary flag alone
    # cannot establish execution when the trigger is missing or ambiguous.
    trigger=triggers[0] if len(triggers)==1 and isinstance(triggers[0],str) and triggers[0] else None
    observed=trigger=='explicit_eos' if trigger else None
    recorded=raw.get('eos_accepted')
    sent=raw.get('eos_sent_ms')
    conflict=(('eos_accepted' in raw and (type(recorded) is not bool or
                (observed is not None and recorded!=observed))) or
              (observed is True and 'eos_sent_ms' in raw and not score.numeric(sent)))
    status=('conflict' if conflict else 'unverified' if observed is None else
            'accepted' if observed else 'not_accepted')
    r.update(eos_sent_ms=sent,eos_accepted_raw=recorded,eos_trigger=trigger,eos_status=status,
             eos_accepted=status=='accepted',eos_intent_performance=r['performance'] and not r['failures'])
    if status!='accepted':
        r['failures'].append('eos_'+status)


def endpoint_stats(controls):
    intent=[r for r in controls if r['eos_intent_performance']]
    return dict(requested=len(controls),sent_timestamp=sum(score.numeric(r['eos_sent_ms']) for r in controls),
                accepted=sum(r['eos_accepted'] for r in controls),valid=sum(r['performance'] for r in controls),
                status=dict(Counter(r['eos_status'] for r in controls)),
                triggers=dict(Counter(r['eos_trigger'] or 'unresolved' for r in controls)),
                intent_valid=len(intent),intent_web_sustained_ms=score.stats(r.get('web_sustained_ms') for r in intent),
                accepted_web_sustained_ms=score.stats(r.get('web_sustained_ms') for r in controls if r['performance']))


def diagnose(raw,r):
    # A cancelled epoch can enter thinking without ever producing an ASR final.
    trace=[]
    notes=[]
    early_thinking=[]
    for at,e in raw.get('events',[]):
        kind=e['type']
        state=e.get('state') if kind=='state' else kind
        if state in ('thinking','barge_in','asr_final'):
            trace.append(dict(at_ms=at,event=state,epoch=e.get('epoch'),reason=e.get('trigger') or e.get('reason')))
        if state=='thinking' and at < -80:
            early_thinking.append(at)
            reason=e.get('trigger')
            notes.append(f'{at:g} ms 提前 thinking ({reason})')
            if reason in ('edge_max_buffer','max_speech_len'):
                r['failures'].append('pre_end_buffer_limit')
            elif r.get('tail_status')=='ok' and at+r['tail_ms'] < -80:
                r['failures'].append('thinking_before_last_active_input')
        if kind=='barge_in':
            notes.append(f"{at:g} ms 打断 ({e.get('reason')})")
            if 'unexpected_barge' not in r['failures']:
                r['failures'].append('unexpected_barge')
        if kind in ('llm_delta','tts_clause') and '�' in (e.get('delta') or e.get('text') or ''):
            notes.append(f'{at:g} ms {kind} 出现 U+FFFD')
    if early_thinking:
        notes.append(f"原 early={r['early']}")
    if r.get('asr_edits'):
        n=len(score.norm(''.join(r['asr'])))
        notes.append(f"转写 {n} 字，编辑 {r['asr_edits']}/{r['asr_chars']}")
    if r.get('retries'):
        notes.append(f"TTS 重试 {r['retries']} 次")
    if r.get('tail_cuts'):
        notes.append(f"尾裁分句 {r['tail_cuts']}")
    if r.get('web_max_stall_ms',0)>1000:
        notes.append(f"最大断流 {r['web_max_stall_ms']:.2f} ms")
    if r.get('web_voice_ms',0)>1500:
        notes.append(f"网页首响 {r['web_voice_ms']:.2f} ms")
    endpoint(raw,r)
    r.update(state_trace=trace,diagnostics=notes)
    if r['failures']:
        r.update(failed=True,performance=False)
        if 'context_pass' in r:
            r['context_pass']=False


def continuity(root,raw,r):
    # Use precisely the bins and gap boundary convention from playout.calculate.
    with wave.open(str(root/(r['tag']+'.wav')),'rb') as f:
        data=f.readframes(f.getnframes())
    if assess.sha(data)!=r['pcm_sha256']:
        raise ValueError('PCM changed during audit')
    x=np.frombuffer(data,'<i2').astype(float)/32768
    hits=np.flatnonzero((x[:len(x)//240*240].reshape(-1,240)**2).mean(axis=1)>.0001)*240
    spans,_,_=playout.schedule(raw['timeline'])
    starts,_,clock=np.asarray(spans).T
    index=np.searchsorted(starts,hits,side='right')-1
    times=clock[index]+(hits-starts[index])/24
    quiet=np.maximum(0,np.diff(times)-10)
    gaps=list(gap_audit.locate(raw))
    for gap in gaps:
        gap['in_speech']=bool(hits[0]<round(gap['pcm_offset_ms']*24)<=hits[-1])
    active=[g for g in gaps if g['in_speech']]
    if (abs(sum(g['gap_ms'] for g in active)-r['web_underrun_ms'])>.02 or
            abs(max(quiet,default=0)-r['web_quiet_ms'])>.02):
        raise ValueError('playout and gap audit disagree')
    r.update(gap_count=len(active),quiet_over_300_count=int((quiet>300).sum()),
             quiet_over_1000_count=int((quiet>1000).sum()),gap_kinds=dict(Counter(g['kind'] for g in active)))
    return gaps


def audio_stats(rows):
    good=[r for r in rows if r['performance']]
    out=assess.summary(rows)
    for key in ('gap_count','web_stalls_100','web_stalls_300','quiet_over_300_count','quiet_over_1000_count'):
        out[key]=sum(r[key] for r in good) if good else None
    out['source_errors']=sum(bool(r.get('error')) for r in rows)
    out['gap_kinds']=dict(sum((Counter(r['gap_kinds']) for r in good),Counter()))
    return out


def voice_groups(rows):
    ordinary=[r for r in rows if not r['interrupt']]
    measured=[r for r in ordinary if not r['warmup']]
    groups={'measured':measured,'setup':[r for r in ordinary if r['warmup']]}
    if any(r['eos'] for r in measured) and any(not r['eos'] for r in measured):
        groups['measured_explicit_eos']=[r for r in measured if r['eos']]
        groups['measured_auto']=[r for r in measured if not r['eos']]
    for g in ('s1','s2','degraded','holdout'):
        subset=[r for r in measured if r['group']==g]
        if len(subset)<len(measured) or g=='holdout':
            groups[g]=subset
    for c in sorted({r['condition'] for r in measured if r.get('condition')}):
        groups['condition/'+c]=[r for r in measured if r.get('condition')==c]
    return {k:v for k,v in groups.items() if v}


def interruptions(rows,recover=False):
    valid=[r for r in rows if r['evaluable' if recover else 'interrupt_valid']]
    def positive(r):
        return r['id'].startswith('p_')
    pos=[r for r in valid if positive(r)]
    neg=[r for r in valid if not positive(r)]
    cuts=[r for r in pos if r.get('cut_ms') is not None]
    stale_key='stale_packets' if recover else 'stale'
    known=[r[stale_key] for r in valid if score.numeric(r.get(stale_key)) and r.get('cut_ms') is not None]
    return dict(received=len(rows),valid=len(valid),positive=len(pos),negative=len(neg),
                positive_all=sum(positive(r) for r in rows),negative_all=sum(not positive(r) for r in rows),
                missed=len(pos)-len(cuts) if pos else None,
                false=sum(r.get('cut_ms') is not None for r in neg) if neg else None,
                cut_ms=score.stats(r['cut_ms'] for r in cuts),stale_packets=sum(known) if known else None,
                stale_n=len(known),protocols=dict(Counter(r.get('injection_protocol','recovery') for r in valid)))


def probes(kind,raw,catalog):
    records=[]
    ids=Counter(r['case' if kind=='wire' else 'id'] for r in raw)
    for r in raw:
        x={k:v for k,v in r.items() if k not in ('events','timeline','tx')}
        key=x['id']=r['case' if kind=='wire' else 'id']
        problems=list(r.get('errors' if kind=='wire' else 'issues',[]))
        if kind=='wire':
            source=wire.STORY if key=='reset_active' else wire.SHORT
            want=assess.sha(bytes(512*80)) if key=='silence' else catalog[source]['sha256']
            ok=key in wire.CASES and r.get('input_sha256')==want
        else:
            h=r.get('input_hashes') or {}
            want=[recovery.STORY,recovery.FOLLOW]+([] if key=='echo' else [key])
            injection=h.get('injection')
            # Echo is generated from live playout. Validate the recorded PCM
            # digest against the injection manifest, never a static catalog clip.
            saved=(r.get('files') or {}).get(f'recovery_{key}_inject.wav')
            ok=(key in catalog and catalog[key]['group']=='interrupt' and all(h.get(k)==catalog[k]['sha256'] for k in want)
                and isinstance(injection,str) and len(injection)==64 and all(c in '0123456789abcdef' for c in injection)
                and (key=='echo' or injection==h[key])
                and saved==injection)
        if not ok:
            problems.append('input_hash_unverified')
        if ids[key]!=1:
            problems.append('duplicate_case')
        valid=ok and ids[key]==1 and type(r.get('passed')) is bool
        if kind=='recovery':
            invalid=[]
            if type(r.get('passed')) is not bool:
                invalid.append('invalid_result')
            if r.get('active_at_inject') is not True or 'no_injection' in problems:
                invalid.append('inactive_injection')
            if r.get('error') or 'session_error' in problems:
                invalid.append('recovery_error')
            cut=r.get('cut_ms')
            if 'cut_ms' not in r or (cut is not None and (not score.numeric(cut) or cut<0)):
                invalid.append('invalid_cut_observation')
            problems.extend(invalid)
            valid=valid and not invalid
        x.update(problems=problems,evaluable=valid,success=valid and r['passed'] and not problems)
        records.append(x)
    good=[r for r in records if r['evaluable']]
    out=dict(valid=len(good),passed=sum(r['success'] for r in records),
             failures=dict(Counter(k for r in records for k in r['problems'])))
    if kind=='recovery':
        all_attempts=[r for r in records if r.get('follow_attempted') is True]
        attempted=[r for r in all_attempts if r['evaluable']]
        success=[r for r in attempted if r.get('follow_ok') is True]
        out.update(interrupt=interruptions(records,True),follow_attempted_all=len(all_attempts),
                   follow_ok_all=sum(r.get('follow_ok') is True for r in all_attempts) if all_attempts else None,
                   follow_attempted=len(attempted),follow_ok=len(success) if attempted else None,
                   response_ok=sum((r.get('response') or {}).get('ok') is True for r in good) if good else None,
                   follow_onset_ms=score.stats((r.get('follow') or {}).get('onset_ms') for r in success))
    else:
        out.update(cases={r['id']:r['success'] for r in records if ids[r['id']]==1},
                   leak_cases=[r['id'] for r in records if r.get('leak_observed')],
                   leaks=sum(r.get('leak_packets',0) for r in records) if any('leak_packets' in r for r in records) else None)
    return out,records


def probe_pairs(baseline,candidate,kind,left,right):
    indexes=[]
    for records in (left,right):
        index=defaultdict(list)
        for r in records:
            index[r['id']].append(r)
        indexes.append(index)
    for key in sorted(set(indexes[0])|set(indexes[1])):
        a,b=[index[key] for index in indexes]
        issues=[]
        p=dict(baseline=baseline,candidate=candidate,batch=kind,id=key)
        if len(a)!=1 or len(b)!=1:
            issues.append('missing_or_duplicate')
        else:
            x,y=a[0],b[0]
            if not x['evaluable'] or not y['evaluable']:
                issues.append('unevaluable')
            if not x['probe_sha256'] or x['probe_sha256']!=y['probe_sha256']:
                issues.append('unverified_protocol')
            field='input_hashes' if kind=='recovery' else 'input_sha256'
            if not x.get(field) or x.get(field)!=y.get(field):
                issues.append('input_mismatch')
            if key=='echo':
                issues.append('dynamic_echo')
            if not issues:
                p.update(baseline_passed=x['success'],candidate_passed=y['success'])
                if kind=='recovery' and x.get('follow_attempted') and y.get('follow_attempted'):
                    p.update(baseline_follow=x.get('follow_ok'),candidate_follow=y.get('follow_ok'))
        yield dict(**p,excluded=issues,eligible=not issues)


def discover(prefix):
    """Return one location per batch. Numbered shards alone are never a batch."""
    in_shards=prefix.parent.name=='shards' and prefix.parent.parent.name=='reports'
    runs=prefix.parent.parent.parent/'runs' if in_shards else prefix.parent
    shards=runs.parent/'reports'/'shards' if in_shards or runs.name=='runs' else None
    exact=[k for k in ('voice','recovery','wire') if (prefix/(k+'.jsonl')).is_file()]
    if exact:
        for kind in exact:
            split=prefix.name.rsplit('-',1)[-1] if in_shards else None
            yield 'single' if kind=='voice' else kind,prefix,kind,True,split,runs,[]
        return
    for part in PARTS+['extra','degraded']:
        key=prefix.name+'-'+part
        plain=runs/key
        merged=shards/key if shards and part in SHARDED else None
        split=bool(merged and (merged/'voice.jsonl').is_file() and (merged/'sources.json').is_file())
        ignored=[]
        if split:
            if plain.is_dir():
                ignored.append(str(plain))
        elif merged:
            if merged.is_dir():
                ignored.append(str(merged))
            ignored.extend(str(q) for q in sorted(runs.glob(key+'-[0-9][0-9]')) if q.is_dir())
        if part not in PARTS and not (split or plain.is_dir() or ignored):
            continue
        kind=part if part in ('wire','recovery') else 'voice'
        yield part,merged if split else plain,kind,False,part if split else None,runs,ignored


def layout(part,expected,catalog):
    # Match shards.plan while respecting --catalog and a caller outside nx-eval.
    if part=='turns':
        return [[i for i in expected if catalog[i]['group']==g] for g in ('s1','s2')]
    bounds=[0,5,8,12,16,22] if part=='common' else list(range(0,len(expected),6))
    return [expected[a:b] for a,b in zip(bounds,bounds[1:]+[len(expected)])]


def read_voice(name,root,split,runs,raw,expected,catalog,tails,remember,item):
    # A merged WAV is a symlink outside the merge directory. Read the original
    # run so assess can enforce its path restrictions and rebuild each history.
    if split:
        manifest=root/'sources.json'
        remember(manifest)
        sources=json.loads(manifest.read_text())
        groups=layout(split,expected,catalog)
        if len(sources)!=len(groups) or len(set(expected))!=len(expected):
            raise ValueError(f'{root}: invalid shard count or duplicate planned IDs')
    else:
        sources=[{}]
        groups=[None]
    rows=[]
    item['sources']=[]
    for n,(entry,ids) in enumerate(zip(sources,groups),1):
        label=f'{root.name}-{n:02d}' if split else None
        src=runs/label if split else root
        path=src/'voice.jsonl'
        digest=remember(path)
        offset=len(rows)
        if split:
            if entry.get('label')!=label or entry.get('voice_sha256')!=digest:
                raise ValueError(f'{src}: source label or SHA-256 mismatch')
            records=[json.loads(line) for line in path.read_text().splitlines()]
            if [r['id'] for r in records]!=ids or any(r.get('eos') is not False for r in records):
                raise ValueError(f'{src}: unexpected shard IDs, order or EOS')
            if raw[offset:offset+len(ids)]!=[dict(r,shard=label) for r in records]:
                raise ValueError(f'{src}: merged rows differ from source')
        for filename in ('invocation.json','env.json','sha.json'):
            if (src/filename).is_file():
                remember(src/filename)
        batch=assess.read_run(name,src,catalog,tails)
        item['sources'].append(dict(path=str(src),shard=label,voice_sha256=digest,rows=len(batch),first_line=offset+1))
        for r in batch:
            r.update(source_path=str(src),source_line=r['line'],source_voice_sha256=digest,shard=label)
            if split:
                r['line']=len(rows)+1
            rows.append(r)
    if len(rows)!=len(raw):
        raise ValueError(f'{root}: source row count mismatch')
    return rows


def collect(paths,catalog_path,tails_path,draws,seed):
    if not __debug__:
        raise ValueError('Enable assertions for playout.audit')
    if len({label for label,_ in paths})!=len(paths) or any(not name for name,_ in paths):
        raise ValueError('Use unique nonempty labels')
    if len({p.resolve() for _,p in paths})!=len(paths):
        raise ValueError('Duplicate input directory or prefix')
    hashes={}
    def remember(p):
        digest=assess.sha(p.read_bytes())
        if hashes.setdefault(str(p),digest)!=digest:
            raise ValueError(f'Input changed during reporting: {p}')
        return digest
    for p in [Path(__file__),Path(assess.__file__),Path(score.__file__),Path(playout.__file__),
              Path(gap_audit.__file__),Path(recovery.__file__),Path(wire.__file__),ROOT/'suite.sh',ROOT/'shards.py',ROOT/'voice.py',catalog_path]:
        remember(p)
    if tails_path:
        remember(tails_path)
    tails=json.loads(tails_path.read_text()) if tails_path else {}
    cases=json.loads(catalog_path.read_text())
    catalog={c['id']:c for c in cases}
    if len(cases)!=len(catalog):
        raise ValueError('Duplicate catalog ID')
    plans,expand=selections(catalog)
    baseline=paths[0][0]
    result=dict(schema=SCHEMA,sha256=hashes,baseline=baseline,bootstrap_draws=draws,seed=seed,
                method=assess.METHOD,runs={},pairs={},repeats={},plans=plans)
    tables={name:[] for name in ('coverage','groups','rows','gaps','probes','pairs','paired_groups','probe_pairs','repeats','diagnostics')}
    cached={}
    seen=set()
    for name,prefix in paths:
        result['runs'][name]=batches={}
        for part,root,kind,exact,split,runs,ignored in discover(prefix):
            if split and (split not in SHARDED or kind!='voice'):
                raise ValueError(f'{root}: unsupported shard batch')
            meta=dict(label=name,batch=part)
            manifest=root/'invocation.json'
            commands=[]
            if manifest.is_file():
                remember(manifest)
                commands=json.loads(manifest.read_text()).get('commands',[])
            expected=plans[split] if split else single_plan(commands,kind,expand) if exact else plans[part]
            path=root/(kind+'.jsonl')
            item=batches[part]=dict(kind=kind,path=str(root),commands=commands,planned=len(expected) if expected else None,
                                    source_type='merged' if split else 'direct' if path.is_file() else None,ignored=ignored,
                                    received=None,valid=None,passed=None,covered=None,missing=None,extra=None,state='未见批次')
            if not path.is_file():
                if ignored:
                    item['state']='分片未合并'
                elif root.is_dir():
                    item['state']='缺采集文件'
                continue
            if path.resolve() in seen:
                raise ValueError(f'Duplicate source: {path}')
            seen.add(path.resolve())
            remember(path)
            raw=[json.loads(s) for s in path.read_text().splitlines() if s.strip()]
            if not raw:
                if split:
                    raise ValueError(f'{root}: empty merged batch')
                item['state']='空采集文件'
                continue
            ids=[r['case'] if kind=='wire' else ('eos:' if r.get('eos') else '')+r['id'] for r in raw]
            item.update(coverage(ids,expected))
            item['state']=('计划未知' if not expected else '覆盖不全或有额外项' if item['missing'] or item['extra'] else '已覆盖')
            if kind!='voice':
                summary,records=probes(kind,raw,catalog)
                item.update(summary)
                summary_file=root/(kind+'_summary.json')
                digest=None
                if summary_file.is_file():
                    remember(summary_file)
                    digest=json.loads(summary_file.read_text()).get('script_sha256')
                for rec in records:
                    rec['probe_sha256']=digest
                cached[name,part]=records
                tables['probes'].extend(dict(**meta,**r) for r in records)
                continue
            rows=read_voice(name,root,split,runs,raw,expected,catalog,tails,remember,item)
            if split:
                for src in item['sources']:
                    source=(Path(src['path'])/'voice.jsonl').resolve()
                    if source in seen:
                        raise ValueError(f'Duplicate source: {source}')
                    seen.add(source)
            cached[name,part]=rows
            bad_history=False
            item['diagnostics']=[]
            for r,v in zip(rows,raw):
                if not r['prior']:
                    bad_history=False
                if not r['interrupt']:
                    if bad_history and 'unverified_history' not in r['failures']:
                        r['failures'].append('unverified_history')
                    diagnose(v,r)
                    bad_history=r['context'] and not r['performance']
                    if r['diagnostics'] or r['failed'] or r['flags']:
                        d={k:r.get(k) for k in (*SOURCE_FIELDS,'id','tag','eos','line','performance','failed','failures','identity_problems',
                            'flags','early','state_trace','diagnostics','ref','asr','asr_edits','asr_chars','web_max_stall_ms','web_quiet_ms')}
                        tables['diagnostics'].append(dict(**meta,**d))
                        item['diagnostics'].append(d)
                if r['performance']:
                    for g in continuity(Path(r['source_path']),v,r):
                        g.update({k:r[k] for k in SOURCE_FIELDS})
                        tables['gaps'].append(dict(**meta,**g,warmup=r['warmup'],eos=r['eos']))
                tables['rows'].append(dict(**meta,**r))
            normal=[r for r in rows if not r['interrupt']]
            intr=[r for r in rows if r['interrupt']]
            item.update(valid=sum(r['performance'] for r in normal)+sum(r['interrupt_valid'] for r in intr),
                        passed=sum(not r['failed'] for r in rows),
                        failures=dict(Counter(k for r in rows for k in r['identity_problems']+r['failures']+
                                              (['context_miss'] if r.get('alias_pass') is False else []))),groups={})
            controls=[r for r in normal if r['eos']]
            if controls:
                item['endpoint']=endpoint_stats(controls)
            if intr:
                item['interrupt']=interruptions(intr)
            for key,subset in voice_groups(rows).items():
                s=item['groups'][key]=audio_stats(subset)
                out=dict(**meta,scope=key,**{k:v for k,v in s.items() if k!='metrics'})
                for k,m in s['metrics'].items():
                    for stat in ('n','p50','p95','max'):
                        out[k+'_'+stat]=m.get(stat)
                tables['groups'].append(out)
        if any((name,part) in cached for part in REPS):
            repeats=[]
            for key in REPEAT:
                selected=[r for part in REPS for r in cached.get((name,part),[]) if r['id']==key and not r['eos']]
                good=[r for r in selected if r['performance']]
                stats={k:score.stats(r.get(k) for r in good) for k in TIMES}
                repeat=dict(label=name,id=key,planned=len(REPS),received=len(selected) or None,valid=len(good) if selected else None,
                            distinct_replies=len({r['reply'] for r in good}) if good else None,**stats)
                repeats.append(repeat)
                tables['repeats'].append(repeat)
            result['repeats'][name]=repeats
    for name,_ in paths[1:]:
        result['pairs'][name]=comp={}
        for part in dict.fromkeys([*result['runs'][baseline],*result['runs'][name]]):
            left,right=cached.get((baseline,part)),cached.get((name,part))
            if not left or not right:
                comp[part]=None
                continue
            if part in ('wire','recovery'):
                pairs=list(probe_pairs(baseline,name,part,left,right))
                tables['probe_pairs'].extend(pairs)
                good=[p for p in pairs if p['eligible']]
                comp[part]=dict(probe=dict(union=len(pairs),valid=len(good),
                    transitions=dict(Counter(f"{p['baseline_passed']}→{p['candidate_passed']}" for p in good))))
                continue
            pairs=list(assess.pairs(left,right))
            comp[part]={}
            for p in pairs:
                if p['interrupt']:
                    p['cut_pair']=p['matched'] and p.get('baseline_interrupt') is not None and p.get('candidate_interrupt') is not None
                tables['pairs'].append(dict(batch=part,**p))
            for group,subset in voice_groups(pairs).items():
                s=comp[part][group]=assess.comparison(subset,draws,seed)
                for k,m in s['metrics'].items():
                    tables['paired_groups'].append(dict(baseline=baseline,candidate=name,batch=part,scope=group,metric=k,
                          n=m['delta']['n'],union=s['union'],baseline_p50=m['baseline']['p50'],candidate_p50=m['candidate']['p50'],
                          p50_diff=m['p50_diff'],delta_p50=m['delta']['p50'],lower=m['lower'],higher=m['higher'],**m['bootstrap']))
            intr=[p for p in pairs if p['interrupt']]
            if intr:
                kept=[p for p in intr if p['cut_pair']]
                comp[part]['interrupt']=dict(union=len(intr),valid=len(kept),
                    transitions=dict(Counter(f"{p['baseline_interrupt']}→{p['candidate_interrupt']}" for p in kept)))
    for name,batches in result['runs'].items():
        for part,s in batches.items():
            tables['coverage'].append(dict(label=name,batch=part,**{k:v for k,v in s.items() if k not in ('groups','diagnostics')}))
    if any(assess.sha(Path(k).read_bytes())!=v for k,v in hashes.items()):
        raise ValueError('Input changed during reporting')
    return result,tables


def fmt(v):
    if v is None:
        return '—'
    if type(v) is bool:
        return '通过' if v else '失败'
    if isinstance(v,float):
        return f'{v:.2f}'
    return str(v).replace('|','\\|').replace('\n',' ')


def ratio(n,d):
    return f'{n}/{d}' if d and n is not None else '—'


def distribution(m):
    return f"{m['p50']:.2f} / {m['p95']:.2f} ({m['n']})" if m.get('n') else '—'


def markdown(result):
    lines=['# 语音批次测量附表','',
           '单位为毫秒。横线表示没有可用观测，计划列为套件规定的样本数。单批仅按调用记录核对计划，缺失时不推断其他批次。',
           '网页时序以真实输出 PCM 和到包时间重建，每次队列耗尽后预留 20 ms。未测量声卡、扬声器和听者的硬件延迟。','']
    def table(title,heads,rows):
        lines.extend(['## '+title,''])
        if not rows:
            lines.extend(['未见可报告记录。',''])
            return
        lines.extend(['| '+' | '.join(heads)+' |','| '+' | '.join('---' for _ in heads)+' |'])
        for row in rows:
            assert len(row)==len(heads),(title,row)
            lines.append('| '+' | '.join(map(fmt,row))+' |')
        lines.append('')
    coverage_rows=[]
    origins=[]
    timing=[]
    stalls=[]
    accuracy=[]
    intr=[]
    recover=[]
    endpoints=[]
    wire_rows=[]
    failures=[]
    diagnostics=[]
    for name,batches in result['runs'].items():
        for batch,b in batches.items():
            ident=f'{name} · {batch}'
            if b['source_type'] or b['ignored']:
                origins.append([ident,b['path'] if b['source_type'] else None,
                                len(b.get('sources',[])) if b['source_type']=='merged' else None,
                                '、'.join(b['ignored']) or None])
            coverage_rows.append([ident,b['state'],b['planned'],b['received'],b['covered'],b['valid'],b['passed'],
                                  b['received']-b['passed'] if b['received'] is not None else None])
            if b['received'] is None:
                continue
            for d in b.get('diagnostics',[]):
                if d['diagnostics'] or d['failed']:
                    evidence=d['failures']+d['identity_problems']+d['diagnostics']
                    diagnostics.append([ident,d['id'],'纳入' if d['performance'] else '排除','。'.join(evidence or d['flags'])])
            if b.get('failures'):
                failures.append([ident,'、'.join(f'{k} × {n}' for k,n in b['failures'].items())])
            if b.get('missing') or b.get('extra'):
                failures.append([ident,'缺 '+(', '.join(b['missing']) or '无')+'。额外 '+(', '.join(b['extra']) or '无')])
            for group,g in b.get('groups',{}).items():
                label=ident+' · '+group
                m=g['metrics']
                timing.append([label,ratio(g['performance_n'],g['n']),*[distribution(m[k]) for k in TIMES[:4]]])
                stalls.append([label,g['performance_n'],g['gap_count'],g['web_stalls_100'],g['web_stalls_300'],
                               g['quiet_over_300_count'],g['quiet_over_1000_count'],
                               distribution(m['web_underrun_ms']),m['web_max_stall_ms'].get('max'),m['web_quiet_ms'].get('max')])
                asr,ctx=g['asr_all'],g['context']
                accuracy.append([label,ratio(g['failure_rows'],g['n']),g['source_errors'],ratio(asr['exact'],asr['n']),
                                 ratio(asr['edits'],asr['chars']),ratio(ctx['e2e_pass'],ctx['n'])])
            if 'interrupt' in b:
                i=b['interrupt']
                intr.append([ident,','.join(i['protocols']) or None,ratio(i['valid'],i['received']),
                             ratio(i['positive'],i['positive_all']),ratio(i['missed'],i['positive']),
                             ratio(i['negative'],i['negative_all']),ratio(i['false'],i['negative']),
                             distribution(i['cut_ms']),i['stale_packets'],i['stale_n'] or None])
            if 'endpoint' in b:
                ep=b['endpoint']
                endpoints.append([ident,ep['requested'],ep['sent_timestamp'],ep['accepted'],ep['valid'],ep['intent_valid'],
                                  distribution(ep['intent_web_sustained_ms']),distribution(ep['accepted_web_sustained_ms']),
                                  '、'.join(f'{k} × {n}' for k,n in ep['triggers'].items())])
            if b['kind']=='recovery':
                recover.append([ident,ratio(b['passed'],b['received']),ratio(b['response_ok'],b['valid']),
                                ratio(b['follow_attempted_all'],b['received']),ratio(b['follow_ok_all'],b['follow_attempted_all']),
                                ratio(b['follow_attempted'],b['valid']),ratio(b['follow_ok'],b['follow_attempted']),
                                distribution(b['follow_onset_ms'])])
            if b['kind']=='wire':
                for key in wire.CASES:
                    wire_rows.append([ident,key,b['cases'].get(key),'观察到泄漏' if key in b['leak_cases'] else None])
    table('覆盖与结果',['批次','状态','计划','实收','匹配计划','有效','通过','未通过'],coverage_rows)
    lines.extend(['实收包括失败与准备轮。有效指普通轮达到性能统计条件、插话满足注入条件或探针身份可验证。通过还需上下文规则或探针断言成立。ASR 精确率单列。未收集项不作为失败或成功。',''])
    table('批次来源',['批次','采用目录','分片数','未纳入目录'],origins)
    lines.extend(['同名合并批次优先。逐条来源、原始行号及哈希见 rows.csv，合并前各分片顺序见 summary.json。未合并分片不计入批次。',''])
    table('首响分布',['批次与子集','性能有效/实收','原始 p50 / p95 (n)','网页 p50 / p95 (n)','持续 p50 / p95 (n)','语音末至网页 p50 / p95 (n)'],timing)
    lines.extend(['measured 排除插话和前两轮上下文准备，setup 单列。子集有重叠，不能相加。原始、网页和持续首响从输入文件末尾计时。持续首响要求 50 ms 内至少 3 个有效的 10 ms 窗。语音末指标只在输入哈希匹配时加回尾静音。',''])
    table('有效发声区间内的断流与静音',['批次与子集','有效','断流次数','>100','>300','静音 >300 次','静音 >1000 次','每轮累计断流 p50 / p95 (n)','最大断流','最长静音'],stalls)
    lines.extend(['断流按网页队列耗尽计次，只统计第一和最后一个有效发声窗之间的缺口。静音按相邻有效窗间隔扣除 10 ms，包含自然停顿与断流。分句定位仅表示时间关联。',''])
    table('识别与上下文',['批次与子集','失败/实收','采集错误','精确/可评分句','编辑数/参考字','上下文通过/有规则'],accuracy)
    lines.extend(['识别按有效身份的全部参考句统计，缺失转写计删除。上下文通过要求命中全部必需别名组且无禁用词，并满足性能条件。此处未评价合成语音字准率。',''])
    table('插话判定',['批次','协议','有效/实收','真插话有效/实收','漏切/有效','负例有效/实收','误切/有效','真切通知 p50 / p95 (n)','旧包数','有旧包计数的切断数'],intr)
    lines.extend(['切断时间指注入到网关通知。旧包只计算切断后仍到达的旧 epoch 音频。不同注入协议和动态回声不作严格输入配对。',''])
    if endpoints:
        table('显式结束语音控制',['批次','请求','有发送时间','实际接受','接受且有效','请求中技术有效','按请求持续首响 p50 / p95 (n)','按接受持续首响 p50 / p95 (n)','实际触发'],endpoints)
        lines.extend(['请求按客户端配置计。接受要求唯一 ASR 终稿触发为 explicit_eos，且现有发送或接受记录无冲突。旧记录可缺发送时间字段。按请求统计保留其他触发方式的技术有效响应。严格性能配对排除未接受、无法确认和记录冲突的显式请求。',''])
    table('同连接恢复',['批次','全程通过/实收','回复完整/有效','全部追问/实收','原始成功/全部追问','有效追问/有效','有效追问成功/有效追问','有效成功追问首响 p50 / p95 (n)'],recover)
    if recover:
        lines.extend(['原始追问列包括无法核验的采集。有效追问要求注入摘要与保存清单一致、注入时正在发声、切断观测有效且无会话错误。静态注入另与目录摘要核对。动态回声排除在严格配对之外。',''])
    table('传输边界',['批次','用例','断言','异常'],wire_rows)
    repeats=[]
    for name,records in result['repeats'].items():
        for x in records:
            w=x['web_voice_ms']
            repeats.append([name,x['id'],x['planned'],x['received'],x['valid'],w.get('min'),w.get('p50'),w.get('max'),x['distinct_replies']])
    table('重复观测',['标签','输入','计划轮数','实收','有效','网页最小值','网页中位数','网页最大值','不同回复数'],repeats)
    paired=[]
    cut_pairs=[]
    for name,batches in result['pairs'].items():
        for part,groups in batches.items():
            label=f"{name} − {result['baseline']} · {part}"
            if groups is None:
                continue
            for scope,s in groups.items():
                if scope in ('interrupt','probe'):
                    cut_pairs.append([label,ratio(s['valid'],s['union']),str(s['transitions']) if s['valid'] else None])
                    continue
                m=s['metrics']
                w=m.get('web_voice_ms',{})
                ci=w.get('bootstrap',{}).get('p50_diff_ci95')
                paired.append([label+' · '+scope,ratio(s['performance_n'],s['union']),w.get('p50_diff'),
                               w.get('delta',{}).get('p50'),w.get('lower'),
                               f'{ci[0]:.2f} ~ {ci[1]:.2f}' if ci else None,
                               m.get('web_sustained_ms',{}).get('p50_diff'),m.get('web_underrun_ms',{}).get('p50_diff')])
    table('同输入性能配对',['候选减基线','有效/并集','网页 p50 差','逐对差中位数','首响更快数','p50 差 95% 区间','持续 p50 差','累计断流 p50 差'],paired)
    lines.extend(['限同批同轮、唯一 ID 与 EOS、相同输入哈希、相同历史且两侧均有效。只有全部带说话人标签且有至少两位说话人时才按说话人聚类重采样，多轮不作推断。逐项缺值时只在双方可用的子集计算。',''])
    table('插话和探针配对',['候选减基线','可配对/并集','基线通过→候选通过'],cut_pairs)
    lines.extend(['恢复和传输探针只比较脚本哈希与输入哈希均一致的独立用例通过状态。后续追问的对话内容可能不同，未作追问时延配对。',''])
    table('重点诊断',['批次','输入','性能统计','证据'],diagnostics)
    lines.extend(['检查输入文件结束前超过 80 ms 的 thinking，特别标记缓冲上限和普通轮意外打断。early 仅根据 ASR 最终事件判断，可能漏掉已被取消的早期轮次。重试、尾裁和首响超过 1500 ms 等提示仅供核查，未据此剔除性能样本。',''])
    table('失败和覆盖异常',['批次','异常明细（同条可能有多项）'],failures)
    return '\n'.join(lines)+'\n'


def write(out,result,tables):
    summary=out/'summary.json'
    md=out/'voice_report.md'
    paths=[summary,md]+[out/(key+'.csv') for key in tables]
    if any(p.is_symlink() for p in paths):
        raise ValueError('Refusing symlink output')
    if any(p.exists() for p in paths) and (not summary.is_file() or json.loads(summary.read_text()).get('schema')!=SCHEMA):
        raise ValueError('Use a fresh directory or a prior voice_report output')
    payload=json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    rendered=markdown(result)
    out.mkdir(exist_ok=True,parents=True)
    for key,records in tables.items():
        path=out/(key+'.csv')
        tmp=path.with_suffix('.csv.new')
        fields=list(dict.fromkeys(k for r in records for k in r)) or ['label','batch','id']
        score.save_csv(tmp,records,fields)
        tmp.replace(path)
    md.write_text(rendered)
    summary.write_text(payload)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs',type=assess.named_run,nargs='+',metavar='[LABEL=]PREFIX')
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--catalog',type=Path,default=ROOT/'catalog.json')
    parser.add_argument('--tails',type=Path)
    parser.add_argument('--bootstrap',type=int,default=2000)
    parser.add_argument('--seed',type=int,default=assess.DEFAULT_SEED)
    args=parser.parse_args()
    if args.bootstrap<0 or args.seed<0:
        parser.error('bootstrap and seed must be nonnegative')
    result,tables=collect(args.runs,args.catalog,args.tails,args.bootstrap,args.seed)
    write(args.out,result,tables)
    for name,batches in result['runs'].items():
        for part,s in batches.items():
            print(name,part,s['state'],'实收',fmt(s['received']),'有效',fmt(s['valid']),'通过',fmt(s['passed']))


if __name__=='__main__':
    main()
