"""Build one audited report per scenario. Read only completed runs, never submit work."""
import argparse, hashlib, json, re
from pathlib import Path as P
import listening14, matched, stages, voice_report as vr
from meeting10.meeting_probe import cases
from meeting10.run import ensure
from paced14.run import verify

CAT=P('reports/evidence/meeting10.json')
TAIL=P('inputs15/tails.json')
LOAD=lambda f:json.loads(f.read_text())
ROOT=P('runs')

def resources(label, arm, sig):
    d=ROOT/label
    inv=LOAD(d/'invocation.json')
    assert (inv['arm'],inv['parts'])==(arm,'all'), label
    assert matched.identity(d,arm)==sig, label
    s=matched.summarize(d)
    assert s['exit_ok'] and not s['safety_stop'] and s['extra_swap_MiB']<32 and s['min_available_MiB']>2400 and s['peak_C']<84, label
    assert "reaped ['llm', 'tts', 'asr', 'gw', 'probe']" in P(label+'.log').read_text(), label
    return s

def source(arm,fit,part,prefix,plan,catalog):
    assert all(re.fullmatch(r'[A-Za-z0-9_-]+',k) for k in (arm,fit,part,prefix))
    matched.admit(arm,fit,['w00_weather','w03_fruits','n02_short_command'])
    sig=matched.identity(ROOT/fit,arm)
    if part=='meeting':
        ensure(arm,fit,prefix,False)
        return ROOT/prefix,[resources(prefix,arm,sig)]
    kind=part if part in ('recovery','wire') else 'voice'
    label=prefix+'-'+part
    plain=ROOT/label
    if plain.exists():
        cmd,=LOAD(plain/'invocation.json')['commands']
        if cmd.startswith('paced14/'):
            assert kind=='voice'
            verify(arm,prefix,fit,part,False)
        else:
            assert [(n,c) for _,n,c,_ in matched.batches([part])]==[(part,cmd)]
            rows=list(map(json.loads,(plain/(kind+'.jsonl')).read_text().splitlines()))
            assert matched.validate_rows(cmd,rows,catalog)==len(plan)
        return plain,[resources(label,arm,sig)]
    assert part in vr.SHARDED, label
    merged=P('reports/shards')/label
    matched.verify_merge(prefix,part)
    health=[]
    for _,suffix,cmd,n in matched.batches([part]):
        src=prefix+'-'+suffix
        health.append(resources(src,arm,sig))
        assert LOAD(ROOT/src/'invocation.json')['commands']==[cmd]
        rows=list(map(json.loads,(ROOT/src/'voice.jsonl').read_text().splitlines()))
        assert matched.validate_rows(cmd,rows,catalog)==n
    return merged,health

def aggregate(health):
    p=[v['power'] for s in health for k,v in s['phases'].items() if k.endswith('.py') and v.get('power')]
    sec=sum(v['seconds'] for v in p)
    return dict(min_MiB=min(s['min_available_MiB'] for s in health),max_C=max(s['peak_C'] for s in health),extra_swap_MiB=max(s['extra_swap_MiB'] for s in health),power_seconds=sec,mean_W=sum(v['joules'] for v in p)/sec if sec else None,peak_W=max((v['peak_sample_W'] for v in p),default=None))

def make(part,entries,out,reads=(),draws=2000):
    if not __debug__:raise RuntimeError('assertions required')
    items=LOAD(CAT);assert items==LOAD(P('catalog.json'))+cases()
    catalog={x['id']:x for x in items};plans,_=vr.selections(catalog)
    plans['meeting']=[r['id'] for r in cases()]
    plan=plans[part];paths=[];health={}
    for spec in entries:
        arm,fit,prefix=spec.split(':');d,h=source(arm,fit,part,prefix,plan,catalog)
        paths.append((arm,d));health[arm]=h
    res,tables=vr.collect(paths,CAT,TAIL,draws,vr.assess.DEFAULT_SEED)
    for name,batches in res['runs'].items():
        batch,=batches.values()
        assert batch['state']=='已覆盖' and len(plan)==batch['planned']==batch['received'],(name,batch['state'])
    if part not in ('wire','recovery','barge'):
        tables.update(stages.build(tables));res['method']=dict(res['method'],stages=stages.METHOD)
        for k in ('stage_change','stage_scopes'):res[k]=tables[k]
    for f in (P(__file__),P(stages.__file__),P(listening14.__file__)):
        res['sha256'][str(f.resolve())]=hashlib.sha256(f.read_bytes()).hexdigest()
    out.mkdir(parents=True,exist_ok=False)
    vr.write(out,res,tables)
    info=dict(scenario=part,entries=entries,planned=len(plan),resources=health,summary={})
    groups={}
    if part not in ('wire','recovery','barge'):
        rows,groups=listening14.collect(out/'rows.csv',reads)
        (out/'listening.json').write_text(json.dumps(rows,ensure_ascii=False,indent=1,allow_nan=False))
    for arm,batches in res['runs'].items():
        key,=batches;d=batches[key];s=info['summary'][arm]=dict(planned=len(plan),valid=d['valid'],passed=d['passed'],**aggregate(health[arm]))
        if groups:
            group=groups[arm,key];s['all']=listening14.describe(group)
            measured=[r for r in group if not (part=='turns' and r['id'].endswith(('_t01','_t02')))]
            s['main']=listening14.describe(measured);s['strict_times']=listening14.describe([r for r in measured if r['strict']])
        print(arm,part,s['valid'],s['passed'],s.get('main',{}).get('web_sustained_ms'),s.get('main',{}).get('gaps'),round(s['min_MiB']),round(s['max_C'],2))
    (out/'evidence.json').write_text(json.dumps(info,ensure_ascii=False,indent=1,allow_nan=False))
    return info

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('part');p.add_argument('arms',nargs='+',help='ARM:fit:prefix or ARM:fit:meetingLabel');p.add_argument('--out',required=True,type=P);p.add_argument('--read',action='append',type=P,default=[]);a=p.parse_args()
    make(a.part,a.arms,a.out,a.read)
