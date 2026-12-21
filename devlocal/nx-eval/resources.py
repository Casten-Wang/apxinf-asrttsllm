"""Summarize the guard's sampled whole-board input rail, memory and temperature."""
import csv, re, sys, json, hashlib
from collections import defaultdict
from pathlib import Path
from readback.score import stats

def read(path):
    with path.open() as f:return list(csv.DictReader(f,delimiter='\t'))

def telemetry(samples):
    segments=defaultdict(list)
    for a,b in zip(samples,samples[1:]):
        dt=float(b['sec'])-float(a['sec']); assert dt>0
        if a['phase']!=b['phase'] or dt>1.5: continue
        watts=[float(x['vdd_in_mW'])/1000 for x in (a,b)]
        assert min(watts)>=0
        segments[a['phase']].append((dt,sum(watts)*.5*dt))
    out={}
    for phase,items in segments.items():
        times,energies=zip(*items); p=[r for r in samples if r['phase']==phase]
        out[phase]=dict(seconds=sum(times),joules=sum(energies),mean_W=sum(energies)/sum(times),
          peak_sample_W=max(float(r['vdd_in_mW'])/1e3 for r in p),samples=len(p),gpu_MHz=stats(float(r['gpu_Hz'])/1e6 for r in p))
    return out

def summarize(run):
    rows=read(run/'memory.tsv'); assert rows
    power=telemetry(read(run/'power.tsv')) if (run/'power.tsv').exists() else {}
    log=run.parent.parent/(run.name+'.log');txt=log.read_text(errors='replace') if log.is_file() else ''
    stages={k:float(v) for k,v in re.findall(r'^(llm|tts|asr|gw) ready ([\d.]+) MiB',txt,re.M)}
    phases={}
    for phase in dict.fromkeys(r['phase'] for r in rows):
        group=[r for r in rows if r['phase']==phase]; duration=float(group[-1]['sec'])-float(group[0]['sec'])
        phases[phase]=dict(span_s=duration,min_available_MiB=min(int(r['avail_kib']) for r in group)/1024,peak_C=max(int(r['temp_mC']) for r in group)/1000,power=power.get(phase))
    files=[run/p for p in ('memory.tsv','power.tsv','invocation.json','sha.json','env.json')]+[log]
    return dict(label=run.name,exit_ok='[EXIT] exit_code=0 ' in txt,safety_stop='RuntimeError: (\'safety stop\'' in txt,ready=stages,
        before_MiB=int(rows[0]['avail_kib'])/1024, min_available_MiB=min(r['min_available_MiB'] for r in phases.values()),
        extra_swap_MiB=(int(rows[0]['swap_free_kib'])-min(int(r['swap_free_kib']) for r in rows))/1024,
        peak_C=max(r['peak_C'] for r in phases.values()),phases=phases,sha256={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()})
if __name__=='__main__':
    out,*runs=map(Path,sys.argv[1:]);assert runs
    results=[summarize(run) for run in runs];out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('x') as f:json.dump(results,f,indent=2,allow_nan=False)
    for r in results:print(r['label'],r['exit_ok'],r['safety_stop'],int(r['min_available_MiB']),r['extra_swap_MiB'],r['peak_C'],[(k,round(v['power']['mean_W'],2)) for k,v in r['phases'].items() if v['power'] and '.py' in k])
