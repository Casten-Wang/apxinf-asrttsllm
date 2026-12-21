"""Audit serial client intervals separately from overlapping server metrics.

stage_change preserves one record per comparison and batch. stage_scopes shows
coverage and exclusions for overlapping slices. stage_deltas records per-metric
candidate minus baseline distributions for each slice and selection, including
empty strict selections. See summary.json method.stages for definitions.
"""
from collections import Counter,defaultdict
from pathlib import Path as P
import json,argparse,hashlib
from voice_report import collect,write,assess,score

CLIENT=('asr_final_ms','final_to_pcm_ms','pcm_to_sustained_ms','web_sustained_ms','speech_to_sustained_ms','pcm_ms','delta_ms','final_ms','web_end_ms','reply_chars','audio_ms','web_underrun_ms','web_max_stall_ms','web_quiet_ms','late_ms')
SERVER=('asr_ms','asr_wait_ms','llm_ttft_ms','first_clause_ready_ms','tts_first_ms','ttfa_ms','spec_lead_ms','first_audio_len_ms','first_tts_total_ms','tts_work_ms')

METHOD={
    'scope':'Only measured ordinary turns, excluding setup and interruptions. Pair union includes missing and invalid turns when both batches were collected. Scopes overlap. Trigger scopes are ordered baseline to candidate.',
    'strict':'Eligible input pair with identical recorded history digest, exact current ASR and final reply. strict_model additionally requires model evidence on both sides. Neither certifies equality of system prompts, clause splits, spoken output or answer correctness.',
    'paths':'Local if marked by source or llm_generated=false. Model if generated, model timing, usage or unmarked text delta is recorded. Unknown paths excluded from strict_model. Client delta_ms is UI text arrival, including local text.',
    'deltas':'Candidate minus baseline for each pair with finite values on both sides. n is metric specific. Only the first three client intervals add to sustained onset per row or in means. Medians need not add. Server metrics may overlap.',
    'clauses':'tail_cut and retry count measured rows with a recorded event. *_known_n counts measured rows with complete per-clause metadata. Legacy missing metadata does not establish a clean outcome. strict_model_same_clauses also requires identical recorded TTS clause text and segmentation.',
    'stall':'Counts refer to measured turns. Weighted stall ms per PCM second uses only turns with known positive PCM duration and measured active stalls in both sums.'}


def reply_path(raw):
    evidence=[raw,raw.get('metrics') or {}]
    for _,e in raw.get('events',[]):
        if e['type'] in ('llm_final','llm_delta'):
            evidence.extend([e,e.get('metrics') or {}])
    if any(m.get('llm_generated') is False or m.get('reply_source')=='local_no_tool' for m in evidence):
        return 'local'
    if any(m.get('llm_generated') is True or score.numeric(m.get('llm_ttft_ms')) or m.get('llm_usage')
           or (m.get('type')=='llm_delta' and m.get('delta')) for m in evidence):
        return 'model'
    return 'unknown'


def decompose(row,raw):
    assert row['id']==raw['id'] and raw['tag']==row['tag']
    m=raw.get('metrics') or {}
    path=reply_path(raw)
    finals=[(t,e) for t,e in raw.get('events',[]) if e['type']=='asr_final']
    cls=[e for t,e in raw.get('events',[]) if e['type']=='tts_clause']
    out={k:row.get(k) for k in ('label','batch','id','eos','line','source_path','source_line','sha256','history_sha256',
         'group','condition','category','warmup','performance','failed','context_pass','failures','identity_problems',
         'flags','tail_cuts','retries',*CLIENT,*SERVER)}
    if path=='local':out['llm_ttft_ms']=None
    if not score.numeric(out['audio_ms']) or out['audio_ms']<=0:
        out['audio_ms']=None
    trigger=finals[0][1].get('trigger') if len(finals)==1 else 'unresolved'
    out.update(trigger=trigger.split('(')[0] if isinstance(trigger,str) and trigger else 'unknown',
               local=path=='local',reply_path=path,spec_lead_ms=m.get('spec_lead_ms'),adopt=m.get('spec_adopt'),measured=False)
    a,p,s=out['asr_final_ms'],out['pcm_ms'],out['web_sustained_ms']
    if not row['performance']:
        out['stage_exclusion']='ineligible'
    elif len(finals)!=1:
        out['stage_exclusion']='asr_final_count'
    elif not all(map(score.numeric,(a,p,s))):
        out['stage_exclusion']='missing_clock'
    elif a!=finals[0][0] or not raw.get('timeline') or abs(raw['timeline'][0][0]-p)>=.03:
        out['stage_exclusion']='clock_mismatch'
    elif a>p or p>s:
        out['stage_exclusion']='clock_order'
    if 'stage_exclusion' in out:return out
    out.update(measured=True,final_to_pcm_ms=p-a,pcm_to_sustained_ms=s-p)
    if cls:
        out['clause_count']=len(cls)
        if cls[0].get('clause_idx')==0:
            out.update(first_audio_len_ms=cls[0].get('audio_ms'),first_tts_total_ms=cls[0].get('tts_ms'),first_text=cls[0].get('text'))
        complete=(m.get('clauses',len(cls))==len(cls) and all(c.get('clause_idx')==i for i,c in enumerate(cls)))
        out['clauses_complete']=complete
        if complete:
            out['tail_cut_known']=all(type(c.get('tail_cut')) is bool for c in cls)
            out['retry_known']=all(type(c.get('attempts')) is int and c['attempts']>0 for c in cls)
            if all(isinstance(c.get('text'),str) and c['text'] for c in cls):
                out['clause_text_sha256']=assess.digest([c['text'] for c in cls])
            if all(score.numeric(c.get('tts_ms')) for c in cls):
                out['tts_work_ms']=sum(c['tts_ms'] for c in cls)
    return out

def summarize(rows):
    valid=[r for r in rows if r['measured']];n=len(valid)
    d=dict(received=len(rows),usable=n,performance_n=sum(bool(r.get('performance')) for r in rows),
           exclusions=dict(Counter(r['stage_exclusion'] for r in rows if not r['measured'])),
           usable_failed=sum(bool(r.get('failed')) for r in valid),local=sum(r['local'] for r in valid),
           paths=dict(Counter(r.get('reply_path','unknown') for r in valid)),retry=sum(bool(r['retries']) for r in valid),
           retry_known_n=sum(bool(r.get('retry_known')) for r in valid),
           tail_cut_known_n=sum(bool(r.get('tail_cut_known')) for r in valid),
           tail_cut=sum(bool(r['tail_cuts']) for r in valid),
           any_stall=sum(r['web_underrun_ms']>0 for r in valid if score.numeric(r.get('web_underrun_ms'))),
           stall_over300=sum(r['web_max_stall_ms']>300 for r in valid if score.numeric(r.get('web_max_stall_ms'))))
    weighted=[r for r in valid if score.numeric(r.get('audio_ms')) and r['audio_ms']>0 and score.numeric(r.get('web_underrun_ms'))]
    duration=sum(r['audio_ms'] for r in weighted)
    stalls=sum(r['web_underrun_ms'] for r in weighted)
    d.update(stall_rate_n=len(weighted),stall_rate_pcm_ms=duration,stall_rate_underrun_ms=stalls,
             stall_ms_per_pcm_second=1000*stalls/duration if duration else None)
    for k in CLIENT+SERVER:
        f=score.stats(r.get(k) for r in valid)
        for stat in ('n','mean','p50','p95'):d[k+'_'+stat]=f.get(stat)
    if n:assert abs(sum(d[k+'_mean'] for k in CLIENT[:3])-d['web_sustained_ms_mean'])<1e-6
    return d

def compare(p,idx):
    row={k:p.get(k) for k in ('baseline','candidate','batch','id','eos','group','condition',
         'baseline_lines','candidate_lines','same_reply','same_asr','eligible')}
    row['excluded']=list(p['excluded'])
    sides=[]
    for name,suffix in (('baseline','a'),('candidate','b')):
        lines=p[name+'_lines']
        if len(lines)!=1:
            continue
        side=idx.get((p[name],p['batch'],lines[0]))
        if side is None:
            # A group/identity mismatch can put an interrupt on only one side.
            assert not p['eligible']
            continue
        sides.append(side)
        for field in ('trigger','local','reply_path','history_sha256','failed','tail_cuts','retries'):
            row[field+'_'+suffix]=side[field]
        if p['eligible'] and not side['measured']:
            row['excluded'].append(name+'_'+side['stage_exclusion'])
    if not p['eligible'] or row['excluded']:
        return row
    left,right=sides
    assert left['sha256']==right['sha256'] and left['eos']==right['eos'] and left['id']==right['id']
    if not left['history_sha256'] or left['history_sha256']!=right['history_sha256']:
        row['excluded'].append('unverified_stage_history')
        return row
    strict=p['same_reply'] and p['same_asr']
    model=left['reply_path']==right['reply_path']=='model'
    same_clauses=(left['clause_text_sha256']==right['clause_text_sha256']
                  if left.get('clause_text_sha256') and right.get('clause_text_sha256') else None)
    row.update(strict=strict,strict_model=strict and model,both_model=model,same_clauses=same_clauses,
               any_local=left['local'] or right['local'],path_changed=left['reply_path']!=right['reply_path'],
               same_trigger=left['trigger']==right['trigger'],
               same_first_text=(left['first_text']==right['first_text'] if left.get('first_text') and right.get('first_text') else None))
    for k in CLIENT+SERVER:
        if score.numeric(left.get(k)) and score.numeric(right.get(k)):
            row[k]=right[k]-left[k]
    return row


def scopes(row):
    yield 'all'
    yield 'group/'+row['group']
    if row['condition']:
        yield 'condition/'+row['condition']
    yield 'mode/'+('explicit_eos' if row['eos'] else 'auto')
    yield 'trigger/'+row.get('trigger_a','unavailable')+'→'+row.get('trigger_b','unavailable')


def summarize_pairs(key,rows,changes,counts,deltas):
    baseline,candidate,batch,scope=key
    meta=dict(baseline=baseline,candidate=candidate,batch=batch,scope=scope)
    valid=[r for r in rows if not r['excluded']]
    strict=[r for r in valid if r['strict']]
    model=[r for r in strict if r['strict_model']]
    same_clauses=[r for r in model if r['same_clauses'] is True]
    different=[r for r in valid if not r['same_reply']]
    local=[r for r in valid if r['any_local']]
    summary=dict(**meta,union=len(rows),eligible_n=sum(r['eligible'] for r in rows),n=len(valid),
                 excluded_n=len(rows)-len(valid),exclusions=dict(Counter(x for r in rows for x in r['excluded'])),
                 identical_asr=sum(r['same_asr'] for r in valid),identical_reply=len(valid)-len(different),
                 different_reply_n=len(different),strict_n=len(strict),strict_model_n=len(model),
                 strict_model_same_clauses_n=len(same_clauses),strict_model_clauses_known_n=sum(r['same_clauses'] is not None for r in model),
                 strict_local_n=sum(r['any_local'] for r in strict),strict_same_first_text_n=sum(r['same_first_text'] is True for r in strict),
                 strict_same_trigger_n=sum(r['same_trigger'] for r in strict),any_local_n=len(local),
                 path_changes=sum(r['path_changed'] for r in valid),
                 paths=dict(Counter(r['reply_path_a']+'→'+r['reply_path_b'] for r in valid)))
    counts.append(summary)
    change=summary.copy()
    for subset,chosen in [('all',valid),('strict',strict),('strict_model',model),
                          ('strict_model_same_clauses',same_clauses),('different_reply',different),('any_local',local)]:
        if not chosen and subset in ('different_reply','any_local'):
            continue
        for k in CLIENT+SERVER:
            values=[r[k] for r in chosen if score.numeric(r.get(k))]
            stats=score.stats(values)
            deltas.append(dict(**meta,subset=subset,subset_n=len(chosen),metric=k,**stats,
                               lower=sum(x<0 for x in values),higher=sum(x>0 for x in values)))
            if scope=='all' and subset in ('all','strict'):
                change[('' if subset=='all' else 'strict_')+k]=stats
    if scope=='all':changes.append(change)


def build(tables):
    seen={};idx={};groups=defaultdict(list);out=[];pairs=[];paired=defaultdict(list);excluded=[]
    for r in tables['rows']:
        if r['interrupt']:continue
        f=P(r['source_path'])/'voice.jsonl'
        if f not in seen:
            raw=f.read_bytes()
            assert hashlib.sha256(raw).hexdigest()==r['source_voice_sha256']
            seen[f]={i:json.loads(line) for i,line in enumerate(raw.splitlines(),1) if line.strip()}
        v=decompose(r,seen[f][r['source_line']]);out.append(v)
        key=(v['label'],v['batch'],v['line']);assert key not in idx;idx[key]=v
        for g in (['setup'] if v['warmup'] else ['all',v['trigger'],'group/'+v['group']]):
            groups[key[:2]+(g,)].append(v)
    for p in tables['pairs']:
        if p['interrupt'] or p['warmup']:continue
        row=compare(p,idx)
        (excluded if row['excluded'] else pairs).append(row)
        for scope in scopes(row):
            paired[row['baseline'],row['candidate'],row['batch'],scope].append(row)
    sums=[dict(label=k,batch=b,scope=g,**summarize(rs)) for (k,b,g),rs in groups.items()]
    changes=[];counts=[];deltas=[]
    for key,rows in paired.items():
        summarize_pairs(key,rows,changes,counts,deltas)
    return dict(stages=out,stage_groups=sums,stage_pairs=pairs,stage_change=changes,
                stage_exclusions=excluded,stage_scopes=counts,stage_deltas=deltas)

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=P,required=True)
    p.add_argument('--catalog',type=P,default=P('catalog.json'))
    p.add_argument('--tails',type=P,default=P('runs/semProbe/tails.json'))
    p.add_argument('runs',type=assess.named_run,nargs='+');a=p.parse_args()
    res,t=collect(a.runs,a.catalog,a.tails,2000,assess.DEFAULT_SEED)
    t.update(build(t))
    res['method']=dict(res['method'],stages=METHOD)
    res['stage_scopes']=t['stage_scopes']
    res['stage_change']=t['stage_change']
    res['sha256'][str(P(__file__).resolve())]=assess.sha(P(__file__).read_bytes())
    write(a.out,res,t)
    for c in t['stage_change']:
        print(c['baseline'],'→',c['candidate'],c['batch'],'paired',c['n'],'/',c['union'],
              'strict',c['strict_n'],'strict_model',c['strict_model_n'],'different_reply',c['different_reply_n'],'local',c['any_local_n'])
    for g in t['stage_groups']:
        if g['scope']=='all':print(g['label'],g['batch'],g['usable'],g['received'],[round(g[k+'_mean']) if g[k+'_mean'] is not None else None for k in CLIENT[:4]],'stall>300',g['stall_over300'])
if __name__=='__main__':main()
