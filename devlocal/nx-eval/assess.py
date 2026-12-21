#!/usr/bin/env python3
"""Offline comparison of named voice runs. The first run is the baseline.

python3 -B assess.py --out reports/comparison --tails runs/semProbe/tails.json A=runs/armA B=runs/armB
python3 -B assess.py --out reports/devB runs/devB
Use a new output directory. No network, models or audio devices are used.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import wave

import numpy as np
import playout
from readback import score

ROOT=Path(__file__).resolve().parent
WEB=('web_voice_ms','web_sustained_ms','web_weak_ms','web_strong_ms','web_end_ms','web_last_ms',
     'web_underrun_ms','web_max_stall_ms','web_all_stall_ms','web_stalls_100','web_stalls_300','web_quiet_ms')
DERIVED=('tail_ms','speech_to_voice_ms','speech_to_web_ms','speech_to_sustained_ms',
         'asr_to_delta_ms','delta_to_pcm_ms','pcm_to_web_ms','web_audible_span_ms','web_underrun_fraction')
METRICS=score.METRICS+WEB+DERIVED
DEFAULT_SEED=20261218
METHOD={
    'scope':'score.read_run eligibility plus valid web audit and valid identity/history. All contains setup. '
            'Measured excludes setup turns t01/t02 and interruptions. Failures remain in counts. '
            'Technical success, ASR exactness and context alias checks are distinct.',
    'clock':'All client arrivals are ms from WAV end. voice_ms assumes no restart delay. web_voice_ms '
            'uses 20 ms initial/restart delay. No physical audio latency. speech_to_* adds SHA-verified '
            'tail_ms after the last input 10 ms RMS > 0.01 bin. Noise may extend the detected speech. '
            'Absent tail values are omitted per metric. *_to_* stage differences are client event gaps. '
            'Server timings may overlap under speculation and must not be summed.',
    'continuity':'web_underrun_ms sums playback gaps between first and last active bin. web_max_stall_ms '
                 'is the largest such gap. web_quiet_ms includes natural pauses and underruns. '
                 'The >300 ms screens are descriptive. web_all_stall_ms includes gaps outside speech.',
    'accuracy':'ASR is pooled edit distance / reference characters after score normalization. Missing ASR '
               'counts as deletions. Exact rate is utterance-level. Context is literal alias coverage. '
               'Neither measures spoken output correctness or general answer quality.',
    'pairs':'Unique id+eos, identity, group, input SHA, equal prior input sequence, prior raw ASR and '
            'replies, recorded commit outcomes and recorded history if present. Context requires a complete '
            'valid catalog prefix. Unknown or contradictory commit outcomes invalidate subsequent turns. '
            'Both rows must be performance eligible. No interruptions. Missing pairs and reasons retained. '
            'Candidate minus baseline. delta.p50 is median of individual differences. p50_diff is '
            'candidate median minus baseline median. A metric requires two finite values.',
    'bootstrap':'Percentile 95% intervals. Sample observed speakers with replacement, keeping every paired '
                'row per draw. Medians are turn-weighted. No inference for context, missing speaker labels '
                'or fewer than two speakers. Small speaker counts limit precision. Descriptive intervals '
                'conditional on retained pairs. No multiple-comparison adjustment.'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(obj):
    return sha(json.dumps(obj,sort_keys=True,ensure_ascii=False,allow_nan=False).encode())


def rate(n,d):
    return n/d if d else None


def web_rows(root,rows,raw):
    """Use the shared auditor. Isolate unreadable WAVs without losing other rows."""
    tags=Counter(r['tag'] for r in rows)
    eligible=[(r,v) for r,v in zip(rows,raw) if not r['interrupt'] and not r['multi_epoch']
              and r['voice_ms'] is not None]
    def safe(tag):
        return (isinstance(tag,str) and bool(tag) and Path(tag).name==tag and tags[tag]==1
                and (root/(tag+'.wav')).resolve().parent==root.resolve())
    errors=(AssertionError,ValueError,TypeError,IndexError,KeyError,OSError,EOFError,wave.Error,RuntimeError)
    fast=all(safe(r['tag']) for r in rows) and all(r['multi_epoch']==bool(v.get('multi_epoch'))
             and r['group']==v.get('group') for r,v in zip(rows,raw))
    if fast:
        try:
            audit=list(playout.audit(root))
            if [(w['tag'],w['id']) for w in audit]==[(r['tag'],r['id']) for r,_ in eligible]:
                for (r,_),w in zip(eligible,audit):
                    r.update({k:w[k] for k in WEB+('pcm_sha256',)})
                return
        except errors:
            pass
    for r,v in eligible:
        try:
            if not safe(r['tag']):
                raise ValueError('unsafe, missing or duplicate tag')
            zero=playout.calculate(root,v,0)
            if abs(zero['web_voice_ms']-r['voice_ms'])>=.02 or abs(zero['web_all_stall_ms']-r['stall_ms'])>=.02:
                raise ValueError('arrival timeline mismatch')
            r.update(playout.calculate(root,v))
        except errors as exc:
            r['web_error']=repr(exc)[:300]


def enrich(r,tails):
    # NumPy comparisons can otherwise promote aggregate counts to int64.
    for k in WEB:
        if isinstance(r.get(k),np.generic):
            r[k]=r[k].item()
    if r['interrupt']:
        return
    data=tails.get(r['id'])
    if not data:
        r['tail_status']='missing'
    elif not r['sha256'] or data.get('sha')!=r['sha256']:
        r['tail_status']='hash_mismatch'
    elif not score.numeric(data.get('tail_ms')) or data['tail_ms']<0:
        r['tail_status']='unavailable'
    else:
        r.update(tail_status='ok',tail_ms=data['tail_ms'])
        for key,out in [('voice_ms','speech_to_voice_ms'),('web_voice_ms','speech_to_web_ms'),
                        ('web_sustained_ms','speech_to_sustained_ms')]:
            if score.numeric(r.get(key)):
                r[out]=r[key]+r['tail_ms']
    for left,right,out in [('asr_final_ms','delta_ms','asr_to_delta_ms'),('delta_ms','pcm_ms','delta_to_pcm_ms'),
                           ('pcm_ms','web_voice_ms','pcm_to_web_ms'),('web_voice_ms','web_last_ms','web_audible_span_ms')]:
        if score.numeric(r.get(left)) and score.numeric(r.get(right)):
            r[out]=r[right]-r[left]
    if r.get('web_audible_span_ms'):
        r['web_underrun_fraction']=r['web_underrun_ms']/r['web_audible_span_ms']


def history_commit(raw):
    """Read the outcome of this turn. Its first effect is on the next input."""
    sources=[raw.get('metrics') or {}]
    sources.extend(e.get('metrics') or {} for _,e in raw.get('events',[]) if e['type']=='llm_final')
    flags=[m['history_uncommitted'] for m in sources if 'history_uncommitted' in m]
    states=[m['history_status'] for m in sources if 'history_status' in m]
    if (any(type(f) is not bool for f in flags) or len(set(flags))>1 or
            any(s!='user_with_audio_notice' for s in states) or (any(flags) and states)):
        return 'unverified'
    if any(flags):
        return 'uncommitted'
    return 'user_with_audio_notice' if states else None


def read_run(name,root,catalog,tails):
    rows=score.read_run(root,catalog)
    raw=[json.loads(s) for s in (root/'voice.jsonl').read_text().splitlines() if s.strip()]
    if len(raw)!=len(rows):
        raise ValueError('run changed while reading')
    web_rows(root,rows,raw)
    history=[]
    expected={g:[k for k,c in catalog.items() if c['group']==g] for g in score.CONTEXT}
    for r,v in zip(rows,raw):
        r['run']=name
        enrich(r,tails)
        if not isinstance(v.get('eos'),bool):
            r['identity_problems'].append('missing_or_invalid_eos')
        if not r['prior']:
            history=[]
        if r['context']:
            ids=[p[0] for p in r['prior']]+[r['id']]
            if ids!=expected[r['group']][:len(ids)] or not all(h['eligible'] for h in history):
                r['failures'].append('unverified_history')
        r['history_sha256']=digest([r['prior'],history,{k:v[k] for k in ('history','history_sha256') if k in v}])
        if r['performance'] and not score.numeric(r.get('web_voice_ms')):
            r['failures'].append('invalid_playout')
        if r['identity_problems'] or r['failures']:
            r.update(performance=False,failed=True)
            if 'context_pass' in r:
                r['context_pass']=False
        if r['interrupt'] and r['identity_problems']:
            r.update(interrupt_valid=False,interrupt_pass=None)
        if r['context']:
            # Preserve the existing transcript and legacy hashes for ordinary commits.
            # The displayed reply alone cannot tell whether it entered the next prompt.
            prior=dict(asr=r['asr'],reply=r['reply'],eligible=r['performance'])
            commit=history_commit(v)
            if commit:
                prior['commit']=r['history_commit']=commit
                if commit=='unverified':
                    prior['eligible']=False
            history.append(prior)
    return rows


def groups(rows):
    result=score.groups(rows)
    for r in rows:
        if not r['interrupt'] and not r['warmup']:
            result['measured_explicit_eos' if r['eos'] else 'measured_auto'].append(r)
        if r.get('category'):
            result[r['group']+'/category/'+r['category']].append(r)
    return result


def summary(rows):
    out=score.summarize(rows)
    good=[r for r in rows if r['performance']]
    out['metrics'].update({k:score.stats(r.get(k) for r in good) for k in WEB+DERIVED})
    for rec in (out['asr_all'],out['asr_performance']):
        rec['exact_rate']=rate(rec['exact'],rec['n'])
    ctx=out['context']
    ctx['e2e_rate']=rate(ctx['e2e_pass'],ctx['n'])
    intr=out['interrupt']
    intr['accuracy']=rate(sum(r.get('interrupt_pass') is True for r in rows),intr['evaluable'])
    out.update(success_rows=len(rows)-out['failure_rows'],success_rate=rate(len(rows)-out['failure_rows'],len(rows)),
               ordinary_n=sum(not r['interrupt'] for r in rows),
               tails=dict(Counter(r['tail_status'] for r in good)),
               any_underrun_n=sum(r['web_underrun_ms']>0 for r in good),
               stall_over_300_n=sum(r['web_max_stall_ms']>300 for r in good),
               quiet_over_300_n=sum(r['web_quiet_ms']>300 for r in good))
    return out


def pairs(left,right):
    indexes=[{r['line']:r for r in run} for run in (left,right)]
    for p in score.pair_rows(left,right):
        selected=[]
        for side,index in zip(('baseline','candidate'),indexes):
            lines=p[side+'_lines']
            if len(lines)==1:
                r=index[lines[0]]
                selected.append(r)
                for k in ('sha256','history_sha256','pcm_sha256','tag','performance','failed'):
                    p[side+'_'+k]=r.get(k)
        r=(indexes[0][p['baseline_lines'][0]] if p['baseline_lines'] else indexes[1][p['candidate_lines'][0]])
        p.update(category=r['category'],speaker=r['speaker'])
        if p['interrupt']:
            p['excluded'].append('interrupt')
        if len(selected)==2:
            a,b=selected
            if a['history_sha256']!=b['history_sha256']:
                p['excluded'].append('history_mismatch')
            if a['speaker']!=b['speaker']:
                p['excluded'].append('speaker_mismatch')
            if 'history_mismatch' in p['excluded'] or 'speaker_mismatch' in p['excluded']:
                p['matched']=False
        p['eligible']=not p['excluded']
        if p['eligible']:
            for k in WEB+DERIVED:
                if score.numeric(a.get(k)) and score.numeric(b.get(k)):
                    p['a_'+k],p['b_'+k],p['delta_'+k]=a[k],b[k],b[k]-a[k]
        else:
            for k in list(p):
                if k.startswith(('delta_','a_','b_')):
                    del p[k]
        yield p


def bootstrap(rows,key,draws,seed):
    """Resample speakers, sharing sampled indices between arms and conditions."""
    by_speaker=defaultdict(list)
    for r in rows:
        by_speaker[r['speaker']].append([r['a_'+key],r['b_'+key]])
    if not draws:
        return dict(skip='disabled')
    if any(r['context'] for r in rows):
        return dict(skip='context')
    if any(not s for s in by_speaker):
        return dict(skip='no_speaker_labels')
    n=len(by_speaker)
    if n<2:
        return dict(skip='too_few_speakers',speakers=n)
    data=np.full((n,max(map(len,by_speaker.values())),2),np.nan)
    for i,s in enumerate(sorted(by_speaker)):
        values=by_speaker[s]
        data[i,:len(values)]=values
    rng=np.random.default_rng(seed)
    medians=[]
    for start in range(0,draws,128):
        batch=min(128,draws-start)
        sample=data[rng.integers(n,size=(batch,n))].reshape(batch,-1,2)
        a,b=sample[:,:,0],sample[:,:,1]
        medians.append(np.column_stack((np.nanmedian(b,1)-np.nanmedian(a,1),np.nanmedian(b-a,1))))
    lo,hi=np.percentile(np.concatenate(medians),[2.5,97.5],axis=0)
    return dict(speakers=n,p50_diff_ci95=[float(lo[0]),float(hi[0])],delta_p50_ci95=[float(lo[1]),float(hi[1])])


def comparison(rows,draws,seed):
    kept=[p for p in rows if p['eligible']]
    out=dict(union=len(rows),performance_n=len(kept),exclusions=dict(Counter(s for p in rows for s in p['excluded'])),
             same_reply_n=sum(p['same_reply'] for p in kept),same_asr_n=sum(p['same_asr'] for p in kept),metrics={})
    for key in METRICS:
        selected=[p for p in kept if 'delta_'+key in p]
        if not selected:
            continue
        a,b,d=(score.stats(r[prefix+key] for r in selected) for prefix in ('a_','b_','delta_'))
        out['metrics'][key]=dict(baseline=a,candidate=b,delta=d,p50_diff=b['p50']-a['p50'],
                                 lower=sum(p['delta_'+key]<0 for p in selected),
                                 higher=sum(p['delta_'+key]>0 for p in selected),
                                 bootstrap=bootstrap(selected,key,draws,seed))
    return out


def analyze(paths,catalog_path,tails_path=None,draws=2000,seed=DEFAULT_SEED):
    if not __debug__:
        raise RuntimeError('playout.audit requires Python assertions enabled')
    paths=list(paths)
    if not paths or len(set(n for n,_ in paths))!=len(paths) or any(not n for n,_ in paths):
        raise ValueError('Use distinct nonempty run labels')
    if len({p.resolve() for _,p in paths})!=len(paths):
        raise ValueError('Use distinct run directories')
    if draws<0 or seed<0:
        raise ValueError('draws and seed must be nonnegative')
    sources=[Path(__file__),Path(playout.__file__),Path(score.__file__),catalog_path]+[p/'voice.jsonl' for _,p in paths]
    if tails_path:
        sources.append(tails_path)
    hashes={str(p):sha(p.read_bytes()) for p in sources}
    cases=json.loads(catalog_path.read_text())
    catalog={c['id']:c for c in cases}
    if len(catalog)!=len(cases):
        raise ValueError('Duplicate catalog ID')
    tails=json.loads(tails_path.read_text()) if tails_path else {}
    baseline=paths[0][0]
    result=dict(method=METHOD,sha256=hashes,paths={name:str(root) for name,root in paths},baseline=baseline,
                bootstrap_draws=draws,seed=seed,numpy_version=np.__version__,runs={},pairs={})
    all_rows=[]
    all_pairs=[]
    for name,root in paths:
        rows=read_run(name,root,catalog,tails)
        all_rows.extend(rows)
        result['runs'][name]={g:summary(items) for g,items in groups(rows).items()}
        if name==baseline:
            base_rows=rows
        else:
            paired=list(pairs(base_rows,rows))
            all_pairs.extend(paired)
            result['pairs'][name]={g:comparison(items,draws,seed) for g,items in groups(paired).items()}
    if any(hashes[str(p)]!=sha(p.read_bytes()) for p in sources):
        raise ValueError('input changed while reading')
    return result,all_rows,all_pairs


def tables(result,rows,paired):
    yield 'rows',rows
    yield 'pairs',paired
    summaries=[]
    for name,groups_ in result['runs'].items():
        for group,s in groups_.items():
            compact={k:v for k,v in s.items() if k!='metrics'}
            for family in ('asr_all','asr_performance','context','interrupt'):
                for field,value in compact.pop(family).items():
                    compact[family+'_'+field]=value
            for key,values in s['metrics'].items():
                for stat in ('n','p50','p90','p95'):
                    compact[key+'_'+stat]=values.get(stat)
            summaries.append(dict(run=name,group=group,**compact))
    yield 'groups',summaries
    comparisons=[]
    for name,groups_ in result['pairs'].items():
        for group,s in groups_.items():
            shared=dict(baseline=result['baseline'],candidate=name,group=group,union=s['union'],
                        performance_n=s['performance_n'],exclusions=s['exclusions'])
            if not s['metrics']:
                comparisons.append(shared)
            for key,m in s['metrics'].items():
                comparisons.append(dict(**shared,metric=key,n=m['delta']['n'],baseline_p50=m['baseline']['p50'],
                                        candidate_p50=m['candidate']['p50'],p50_diff=m['p50_diff'],
                                        delta_p50=m['delta']['p50'],lower=m['lower'],higher=m['higher'],**m['bootstrap']))
    yield 'comparisons',comparisons


def named_run(arg):
    if '=' in arg:
        name,path=arg.split('=',1)
        return name,Path(path)
    root=Path(arg)
    return root.name,root


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs',nargs='+',type=named_run,metavar='[LABEL=]DIR')
    parser.add_argument('--catalog',type=Path,default=ROOT/'catalog.json')
    parser.add_argument('--tails',type=Path)
    parser.add_argument('--bootstrap',type=int,default=2000,help='speaker bootstrap draws, 0 disables')
    parser.add_argument('--seed',type=int,default=DEFAULT_SEED)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    result,rows,paired=analyze(args.runs,args.catalog,args.tails,args.bootstrap,args.seed)
    payload=json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    args.out.mkdir(parents=True,exist_ok=False)
    (args.out/'summary.json').write_text(payload)
    for key,data in tables(result,rows,paired):
        fields=list(dict.fromkeys(k for r in data for k in r)) or ['baseline','candidate','group','id','eos']
        score.save_csv(args.out/(key+'.csv'),data,fields)
    for name,groups_ in result['runs'].items():
        s=groups_.get('measured',groups_['all'])
        print(name,'measured',s['performance_n'],'of',s['ordinary_n'],'web p50',s['metrics']['web_voice_ms'].get('p50'),
              'verified tails',s['tails'].get('ok',0))


if __name__=='__main__':
    main()
