#!/usr/bin/env python3
"""Read-only greedy drift and generated-KV provenance check. No model or network.

python3 -B llm/kv_audit.py runs/llmKU
python3 -B llm/kv_audit.py runs/llmKUP --cold runs/llmU0

Exit 1 if measured outputs differ, provenance is unsafe or metadata is invalid.
Without --cold the fixed-history comparison is explicitly untested. Reset-vs-hit
pairs in kv.json are always compared using the recorded requests and token IDs.
"""
import argparse
import json
from itertools import zip_longest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def fixed(folder):
    d = load(folder/'common.json')
    if not d['complete'] or [r['request_sha256'] for r in d['rows']] != [r['request_sha256'] for r,_ in common.requests_for_test()]:
        raise ValueError(f'{folder} incomplete or mismatched fixed history')
    return d['rows']


def response(obj):
    u = obj.get('usage', obj)
    ids = u.get('kv_token_ids',u.get('token_ids'))
    last = u.get('kv_last_sample',u.get('last_sample'))
    if not isinstance(ids,list) or len(ids)!=u['completion_tokens'] or any(type(i) is not int for i in ids+[last]):
        raise ValueError('need complete debug IDs including last sample')
    return obj['text'], ids, last, u['prompt_tokens']


def analyze(pairs):
    # Earliest retained row produced by decode. Rows of later prefills can depend
    # on that row, and discarding the immediate prior completion cannot undo it.
    previous = first_decode = None
    hits, checked, changes, issues = [], 0, [], []
    for name, expected, a, b in pairs:
        u = b.get('usage',b)
        cache, prompt = u['kv_cached_tokens'], u['prompt_tokens']
        hit = expected=='hit'
        if (type(cache) is not int or not 0<=cache<prompt or (cache>0)!=hit
                or u['kv_hit'] is not hit or u['kv_reason']!=expected):
            raise ValueError(f'{name} bad hit or cache bounds')
        now = response(b)
        mismatch = None
        if a is not None:
            ref = response(a)
            if a.get('usage',a)['kv_hit'] is not False:
                raise ValueError(f'{name} reference was not cold')
            checked += 1
            mismatch = ref != now
            if mismatch:
                token = next((i for i,(x,y) in enumerate(zip_longest(ref[1],now[1]),1) if x!=y),None)
                changes.append(dict(name=name, first_different_id_1based=token, last_changed=ref[2]!=now[2],
                                    prompt_changed=ref[3]!=now[3], reference=ref[0], observed=now[0]))
        if hit:
            if previous is None or cache>previous[3]+len(previous[1]):
                raise ValueError(f'{name} cannot account for retained rows')
            prior_prompt = previous[3]
            direct = max(cache-prior_prompt,0)
            if first_decode is not None and cache<=first_decode:
                first_decode = None
            inherited = first_decode is not None
            if direct and not inherited:
                first_decode = prior_prompt
            if direct:
                issues.append(name)
            hits.append(dict(name=name, cached=cache, prior_prompt=prior_prompt, generated_rows=direct,
                             inherited_decode=inherited, changed=mismatch))
        else:
            first_decode = None
        previous = now
    return dict(checked=checked, exact=checked-len(changes) if checked else None, changes=changes,
                hits=hits, generated_row_reuse=issues)


def audit(folder,cold=None):
    rows = fixed(folder)
    refs = fixed(cold) if cold else [None]*len(rows)
    if cold:
        def identity(path):
            env = load(path/'env.json')
            binary = load(path/'sha.json')[env['LLM_BIN']]
            return binary,env['LLM_MODEL_DIR'],env['APXINF_MINICPM5_PREFILL_LIVE_BUCKETS']
        if identity(folder)!=identity(cold):
            raise ValueError('binary, model directory or live-bucket setting differs')
    fixed_result = analyze((f"{b['topic']}/{b['turn']}", 'reset' if b['turn']==1 else 'hit',a,b)
                           for a,b in zip(refs,rows))
    test = load(folder/'kv.json')
    pairs = [r for r in test['rows'] if r['name']!='cancel']
    diff = analyze((r['name'],r['expected'],r['a'],r['b']) for r in pairs)
    report = test['report']
    if (not pairs or not diff['hits'] or len(pairs)!=report['ids_checked'] or
            len(diff['hits'])!=report['expected_hits'] or len(diff['hits'])!=report['hits']):
        raise ValueError('inconsistent differential coverage')
    failed = any(s['changes'] or s['generated_row_reuse'] for s in (fixed_result,diff)) or bool(report['failures'])
    return dict(run=folder.name, cold=cold.name if cold else None, fixed=fixed_result, differential=diff,
                original_failures=report['failures'], verdict='fail' if failed else 'pass' if cold else 'partial')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('run',type=Path)
    parser.add_argument('--cold',type=Path)
    args=parser.parse_args()
    try:
        result=audit(args.run,args.cold)
    except (OSError,KeyError,ValueError,TypeError) as err:
        parser.error(str(err))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    sys.exit(int(result['verdict']=='fail'))
