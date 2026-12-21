#!/usr/bin/env python3
"""Offline audit. Distinguish direct decode reuse from contamination inherited through a prompt."""
import argparse
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'llm'))
import common


def read(p):
    return json.loads(p.read_text())


def check(cond, why):
    if not cond:
        raise ValueError(why)


def identity(row):
    usage = row.get('usage', row)
    ids = usage.get('kv_token_ids', usage.get('token_ids'))
    last = usage.get('kv_last_sample', usage.get('last_sample'))
    check(isinstance(ids, list) and len(ids) == usage['completion_tokens'] and
          all(type(i) is int and i >= 0 for i in ids+[last]), 'missing or inconsistent token evidence')
    return (row['text'], ids, last, usage['prompt_tokens'])


def lineage(old, cut, direct_start):
    # First potentially decode-derived index, zero based. Truncating at it removes the exposure.
    if not cut:
        return 'cold', None
    inherited = direct_start is not None and cut > direct_start
    if cut > old:
        return 'direct', direct_start if inherited else old
    if inherited:
        return 'inherited', direct_start
    return 'prefill_only', None


def trace(records, prompt_only):
    previous, origin, data = None, None, []
    for name, a, b in records:
        u = b.get('usage', b)
        cut, n = u['kv_cached_tokens'], u['prompt_tokens']
        check(0 <= cut < n and bool(cut) is u['kv_hit'], name+' invalid hit')
        check((not cut or previous is not None) and identity(a)[3] == n, name+' missing predecessor or unequal prompt')
        strategy, origin = lineage(previous, cut, origin)
        check(not prompt_only or origin is None, name+' prompt-only invariant broken')
        data.append(dict(case=name, source=strategy, old_prompt=previous, cached=cut,
                         prompt=n, tail=n-cut, exact=identity(a)==identity(b),
                         origin=origin, direct_rows=max(cut-(previous or 0),0)))
        previous = n
    return data


def describe(rows):
    def part(items):
        return dict(n=len(items), matched=sum(x['exact'] for x in items),
                    different=[x['case'] for x in items if not x['exact']])
    return {k:part([x for x in rows if x['source']==k]) for k in ['cold','prefill_only','direct','inherited']}


def config(p):
    env = read(p/'env.json')
    sha = read(p/'sha.json')[env['LLM_BIN']]
    check(env['APXINF_LLM_KV_DEBUG']=='1' and env['APXINF_MINICPM5_PREFILL_LIVE_BUCKETS']=='1', 'wrong debug or live setting')
    return env, sha


def fixed(p):
    doc = read(p/'common.json')
    rows = doc['rows']
    check(doc['complete'] and [r['request_sha256'] for r in rows] ==
          [r['request_sha256'] for r,_ in common.requests_for_test()], 'incomplete or changed fixed history')
    return rows


def potential(rows):
    hits = [r for r in rows if r['cached']]
    tails = [t['prompt']-min(t['old_prompt'],t['cached']) for t in hits]
    return dict(observed_reused=sum(t['cached'] for t in hits),
                capped_reused=sum(t['prompt'] for t in hits)-sum(tails),
                observed_tail_range=[min(t['tail'] for t in hits),max(t['tail'] for t in hits)],
                capped_tail_range=[min(tails),max(tails)], capped_tail_le64=sum(t<=64 for t in tails))


def audit(cold, run):
    ec, sc = config(cold)
    er, sr = config(run)
    check(sc==sr and ec['LLM_MODEL_DIR']==er['LLM_MODEL_DIR'] and ec['APXINF_LLM_KV_REUSE']=='0' and
          er['APXINF_LLM_KV_REUSE']=='1', 'need same binary/model with reuse off/on')
    po = er.get('APXINF_LLM_KV_PROMPT_ONLY')=='1'
    out = dict(run=run.name, sha=sr, prompt_only=po)
    if (run/'common.json').exists():
        a, b = fixed(cold), fixed(run)
        for x,y in zip(a,b):
            check(x['kv_hit'] is False and x['kv_cached_tokens']==0 and
                  (y['kv_reason'],y['kv_hit']) == (('reset',False) if y['turn']==1 else ('hit',True)), 'unexpected fixed cache status')
        rows = trace([(x['topic']+'-'+str(x['turn']),x,y) for x,y in zip(a,b)],po)
        pairs = [(x,y) for x,y in zip(a,b) if y['kv_hit']]
        out['fixed'] = dict(summary=describe(rows), rows=rows,
            median_paired_ttft_saved_ms=round(statistics.median(x['ttft_ms']-y['ttft_ms'] for x,y in pairs),2),
            prompt_only_projection=potential(rows),
            factual_regressions=[t['case'] for t,x,y in zip(rows,a,b) if x['correct'] and not y['correct']])
    if (run/'kv.json').exists():
        raw=read(run/'kv.json')['rows']
        data=[]
        for x in raw:
            if x['name']=='cancel':
                continue
            ua,ub=x['a']['usage'], x['b']['usage']
            check(not ua['kv_hit'] and not ua['kv_cached_tokens'] and ub['kv_reason']==x['expected'] and
                  ub['kv_hit'] is (x['expected']=='hit'),x['name']+' control mismatch')
            data.append((x['name'],x['a'],x['b']))
        check(len(data)==25 and len({x[0] for x in data})==25 and sum(x[2]['usage']['kv_hit'] for x in data)==9,
              'expected full three-repeat suite')
        rows=trace(data,po)
        out['differential']=dict(summary=describe(rows),rows=rows,prompt_only_projection=potential(rows))
    check('fixed' in out or 'differential' in out,'no measurements')
    return out


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('runs',nargs='*',type=Path,default=[ROOT/'runs/llmKU'])
    ap.add_argument('--cold',type=Path,default=ROOT/'runs/llmU0')
    ap.add_argument('--rows',action='store_true')
    args=ap.parse_args()
    for run in args.runs:
        report=audit(args.cold,run)
        if not args.rows:
            for key in ['fixed','differential']:
                if key in report:
                    del report[key]['rows']
        print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
