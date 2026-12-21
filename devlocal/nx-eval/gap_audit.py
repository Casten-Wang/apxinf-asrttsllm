"""Locate queue starvation in the actual PCM packet trace. Associations are not causality."""
import json,sys,csv
from pathlib import Path
from collections import Counter
from playout import schedule

def locate(row):
    if row.get('multi_epoch') or row.get('group')=='interrupt' or not row.get('timeline'):return
    clauses=[(t,v) for t,v in row['events'] if v['type']=='tts_clause']
    bounds=[];pos=0
    for t,c in clauses:
        pos+=round(c['audio_ms']*24);bounds.append(pos)
    timeline=row['timeline'];spans,gaps,finish=schedule(timeline)
    ok=bool(bounds and abs(pos-spans[-1][1])<=1)
    for start,duration in gaps:
        i=next((j for j,b in enumerate(bounds) if b>start),None) if ok else None
        curr=clauses[i][1] if i is not None else {};prev=clauses[i-1][1] if i else {}
        boundary=(i and bounds[i-1]==start)
        kind=('unmapped' if i is None else 'after_cut' if boundary and prev.get('tail_cut') else
              'retry' if boundary and curr.get('attempts',1)>1 else 'between' if boundary else 'within')
        yield dict(tag=row['tag'],id=row['id'],gap_ms=duration,pcm_offset_ms=start/24,kind=kind,clause=i,previous=prev.get('text',''),text=curr.get('text',''),attempts=curr.get('attempts'),prev_tail_cut=prev.get('tail_cut'))

def main(runs):
    for run in runs:
        rows=list(map(json.loads,(run/'voice.jsonl').read_text().splitlines()));groups=Counter();gaps=[]
        for r in rows:
            for g in locate(r):groups[g['kind']]+=g['gap_ms'];gaps.append(g)
        print(run,{k:round(v) for k,v in groups.items()})
        for g in sorted(gaps,key=lambda g:-g['gap_ms'])[:4]:print(g['id'],round(g['gap_ms']),g['kind'],g['clause'],g['text'][:30])
        if gaps:
            d=Path('reports/stalls');d.mkdir(exist_ok=True,parents=True)
            with (d/(run.name+'.csv')).open('w',newline='') as f:
                w=csv.DictWriter(f,fieldnames=list(gaps[0]));w.writeheader();w.writerows(gaps)
if __name__=='__main__':main(map(Path,sys.argv[1:]))
