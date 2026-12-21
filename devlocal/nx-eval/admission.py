"""Admit only finished, reaped, sufficiently safe full-stack smoke runs to formal testing."""
import argparse, json, re
from pathlib import Path
from resources import summarize

def admit(arm, name, need):
    p=Path('runs')/name
    invoke=json.loads((p/'invocation.json').read_text())
    metrics=summarize(p)
    if (invoke['arm'],invoke['parts'])!=(arm,'all') or not metrics['exit_ok'] or metrics['safety_stop']:
        raise ValueError('incomplete or safety-stopped stack '+name)
    if metrics['min_available_MiB']<=2400 or metrics['extra_swap_MiB']>=32 or metrics['peak_C']>=84:
        raise ValueError(f"inadequate reserve in {name}, {metrics['min_available_MiB']:.0f} MiB, {metrics['extra_swap_MiB']:.1f} MiB extra swap, {metrics['peak_C']:.1f} C")
    text=Path(name+'.log').read_text()
    if "reaped ['llm', 'tts', 'asr', 'gw', 'probe']" not in text:raise ValueError('missing teardown proof')
    rows=list(map(json.loads,(p/'voice.jsonl').read_text().splitlines()))
    if not rows or len({r['id'] for r in rows})!=len(rows):raise ValueError('missing or duplicate observations')
    for key in need:
        row,=[r for r in rows if r['id']==key]
        if len(row['asr'])!=1 or row['replies']!=1 or row['error'] or not row.get('voice_ms') or row.get('multi_epoch'):raise ValueError('invalid smoke row '+key)
    print(name,len(rows),'observed',round(metrics['min_available_MiB']),'MiB min',metrics['peak_C'],'C peak')
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('arm');parser.add_argument('name');parser.add_argument('need',nargs='*');a=parser.parse_args();admit(a.arm,a.name,a.need)
