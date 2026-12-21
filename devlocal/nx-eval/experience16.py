"""Standalone playback review. Reads a validated compare16 report. No board access."""
import argparse,csv,json,math,statistics as st
from collections import Counter,defaultdict
from pathlib import Path as P
from listening14 import collect
from readback.readback import norm,score

TIMES='asr_final_ms llm_ttft_ms first_clause_ready_ms tts_first_ms ttfa_ms pcm_ms web_voice_ms web_sustained_ms speech_to_sustained_ms web_underrun_ms web_max_stall_ms silence_ms web_quiet_ms web_last_ms web_end_ms final_ms audio_ms reply_chars'.split()

def dist(vals):
    x=sorted(float(v) for v in vals if v not in (None,''))
    if not x:return dict(n=0,median=None,p95=None,mean=None,max=None)
    assert all(math.isfinite(v) for v in x)
    return dict(n=len(x),median=round(st.median(x),2),p95=round(x[math.ceil(.95*len(x))-1],2),mean=round(st.mean(x),2),max=round(x[-1],2))

def time_stats(rows):
    values={k:dist(r[k] for r in rows) for k in TIMES}
    values['n']=len(rows)
    for k,limits in [('web_max_stall_ms',[0,100,300]),('silence_ms',[300,1000]),('web_quiet_ms',[300,1000]),('web_sustained_ms',[350,1000,2000]),('speech_to_sustained_ms',[350,1000,2000])]:
        for n in limits:values[f'{k}_gt_{n}']=sum(float(r[k])>n for r in rows if r[k] not in ('',None))
    return values

def describe(rr):
    main=[r for r in rr if r['warmup']=='False']
    observed=[r for r in main if r['observed']];strict=[r for r in main if r['strict']]
    heard=[r for r in main if r['heard'] is not None and norm(r['reply'])]; edits=chars=0
    for r in heard:
        assert score(r['reply'],r['heard'])['edits']==r['edits']
        edits+=r['edits'];chars+=len(norm(r['reply']))
    return dict(total=len(rr),main=len(main),observed=time_stats(observed),strict=time_stats(strict),
        local=time_stats([r for r in observed if r['path'].startswith('local')]),model=time_stats([r for r in observed if r['path']=='model']),
        failures=Counter(s for r in main for s in r['exclusions']),faults=Counter(r['fault'] for r in main),
        with_tail=sum(bool(r['tail']) for r in main),replacement=sum('�' in r['reply'] for r in main),
        history_damaged=sum(r['compromised']=='True' for r in main),early=sum(r['early']=='True' for r in main),multi_epoch=sum(r['multi_epoch']=='True' for r in main),
        paths=Counter(r['path'] for r in main),readback=dict(n=len(heard),edits=edits,chars=chars,cer_pct=round(edits*100/chars,2) if chars else None))

def table(path):
    with path.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))

def read(folder,reads):
    base=table(folder/'rows.csv'); reviewed,_=collect(folder/'rows.csv',reads)
    assert len(base)==len(reviewed) and base
    groups=defaultdict(list)
    for r,x in zip(base,reviewed):
        assert (r['label'],r['id'],r['sha256'])==(x['arm'],x['id'],x['sha256'])
        groups[r['label']].append({**r,**x})
    return groups

def pairs(folder):
    groups=defaultdict(list)
    for r in table(folder/'stage_pairs.csv'):
        if r['eligible']=='True':groups[r['candidate']].append(r)
    out={}
    for arm,rows in groups.items():
        out[arm]={}
        for scope in ('eligible','strict_model','any_local'):
            sel=[r for r in rows if r[scope]=='True']
            out[arm][scope]=dict(n=len(sel),same_asr=sum(r['same_asr']=='True' for r in sel),same_reply=sum(r['same_reply']=='True' for r in sel),
              **{k:dist(r[k] for r in sel) for k in ('pcm_ms','web_sustained_ms','web_underrun_ms','web_end_ms','reply_chars')})
    return out

def analyze(folder,reads=()):
    groups=read(folder,reads); arms={k:describe(v) for k,v in groups.items()}
    out=dict(arms=arms,pairs=pairs(folder))
    for arm,x in arms.items():
        o=x['observed'];print(arm,x['main'],x['strict']['n'],o['n'],o['web_sustained_ms'],o['web_max_stall_ms_gt_300'],o['silence_ms_gt_1000'],x['readback'])
    return out
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('folder',type=P);p.add_argument('--read',nargs='*',type=P,default=[]);p.add_argument('--out',type=P,required=True);a=p.parse_args()
    out=analyze(a.folder,a.read)
    with a.out.open('x') as f:json.dump(out,f,ensure_ascii=False,allow_nan=False,indent=1)
