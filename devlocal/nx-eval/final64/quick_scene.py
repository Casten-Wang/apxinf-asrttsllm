#!/usr/bin/env python3
"""Quick canonical clock analysis for one run/scene, using frozen final47/clock + voice_report + listening14."""
import argparse, csv, json, math, statistics, sys
from pathlib import Path as P
from collections import Counter
sys.dont_write_bytecode = True
ROOT = P(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import voice_report, listening14
from readback import score
from final47.clock import Evidence, Inputs, analyze_row, check, sha
from integration32.recognition35 import norm

def run(scene, arm, run_name, rb_name, out):
    out.mkdir(parents=True, exist_ok=True)
    ev = Evidence(); inputs = Inputs(ev)
    root = P('runs') / run_name
    check((root/'voice.jsonl').is_file(), f'missing {root}')
    rb = [P('runs')/rb_name] if rb_name and (P('runs')/rb_name/'readback.jsonl').is_file() else []
    result, tables = voice_report.collect([(arm, root)], P('catalog.json'), P('inputs15/tails.json'), 100, 0)
    for src, digest in result['sha256'].items(): ev.add(src, digest)
    rows = tables['rows']
    csv_path = out / (arm + '.csv')
    score.save_csv(csv_path, rows, list(dict.fromkeys(k for row in rows for k in row)))
    listen, _ = listening14.collect(csv_path, rb)
    with csv_path.open(encoding='utf-8-sig') as f: records = list(csv.DictReader(f))
    raw = ev.lines(root/'voice.jsonl')
    check(len(rows)==len(records)==len(listen)==len(raw), f'rows {len(rows)}/{len(records)}/{len(listen)}/{len(raw)}')
    notices, checks = set(), []
    for r, c, l, v in zip(rows, records, listen, raw):
        a = analyze_row(ev, inputs, scene, c, l, notices)
        check(a['id']==v['id'], a['id'])
        a.update(asr=v['asr'], reply=v['reply'], ref=v['ref'], heard=l['heard'], edits=l['edits'],
                 readback=l['readback'], audio=l['audio'], input_exact=(len(v['asr'])==1 and norm(v['asr'][0])==norm(v['ref'])),
                 pcm_ms=(v.get('metrics') or {}).get('pcm_ms'), metrics=v.get('metrics') or {})
        checks.append(a)
    main = [r for r in checks if not r['warmup']]
    times = sorted(r['actual']['ms'] for r in main if r['actual']['ms'] is not None)
    def q(t): return (statistics.median(t) if t else None, t[math.ceil(.95*len(t))-1] if t else None)
    p50, p95 = q(times)
    scored = [r for r in main if r['readback']=='ok']
    summary = dict(scene=scene, arm=arm, n=len(main), measured=len(times), missing=len(main)-len(times),
        p50=p50, p95=p95,
        le350=sum(r['actual']['le350'] for r in main), le1000=sum(r['actual']['le1000'] for r in main),
        play=sum(r['actual']['playback'] for r in main), joint350=sum(r['actual']['joint350'] for r in main),
        joint1000=sum(r['actual']['joint1000'] for r in main),
        long=sum((r['max_stall_ms'] or 0)>300 for r in main),
        max_stall=max([r['max_stall_ms'] for r in main if r['max_stall_ms'] is not None], default=None),
        total_stall=sum(r['max_stall_ms'] or 0 for r in main),
        input_exact=sum(r['input_exact'] for r in main),
        readback_scored=len(scored), readback_exact=sum(r['edits']==0 for r in scored),
        readback_edits=sum(r['edits'] or 0 for r in scored),
        played_ids=[r['id'] for r in main if r['actual']['playback']],
        long_ids=[r['id'] for r in main if (r['max_stall_ms'] or 0)>300],
        missing_ids=[r['id'] for r in main if r['actual']['ms'] is None],
        read_fail_ids=[r['id'] for r in scored if r['edits']],
        excluded=dict(Counter(x for r in main for x in r['playback_exclusions'])),
        rows=[{k:r[k] for k in ('id','warmup','source','actual','file','max_stall_ms','playback_exclusions','readback','edits','asr','reply','ref','input_exact','metrics')} for r in checks])
    (out/'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1)+'\n')
    print(json.dumps({k:v for k,v in summary.items() if k!='rows'}, ensure_ascii=False))

if __name__ == '__main__':
    p=argparse.ArgumentParser(); p.add_argument('scene'); p.add_argument('arm'); p.add_argument('run'); p.add_argument('out',type=P); p.add_argument('--readback')
    a=p.parse_args(); run(a.scene,a.arm,a.run,a.readback,a.out)
