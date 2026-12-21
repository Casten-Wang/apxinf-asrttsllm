#!/usr/bin/env python3
"""MiniCPM5 W23 paired prompt development probe. Offline unless --run is supplied."""
import argparse
import ast
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
import common
import rules

GW = ROOT / 'apps/W/gateway/session_orchestrator.py'
CONFIG = ROOT / 'W23.json'
PARAMS = dict(max_tokens=256, temperature=0.0, top_k=20, top_p=0.8,
              repetition_penalty=1.05, enable_thinking=False, stream=True)
EXPECTED = dict(APP_VARIANT='W', GW_SPEECH_STYLE='1', GW_VOICE_BRIEF='0', GW_HISTORY_TURNS='16',
                APXINF_LLM_KV_REUSE='0', APXINF_MINICPM5_PREFILL_LIVE_BUCKETS='1')


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)


def digest(data):
    return hashlib.sha256(encode(data).encode()).hexdigest()


def baseline(source):
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.If) or not any(isinstance(n, ast.Constant) and n.value == 'GW_SPEECH_STYLE'
                                                  for n in ast.walk(node.test)):
            continue
        for stmt in node.body:
            if (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and
                    getattr(stmt.targets[0], 'id', None) == 'system_prompt'):
                found.append(ast.literal_eval(stmt.value))
    if found != [rules.W]:
        raise ValueError('GW_SPEECH_STYLE literal changed, review W baseline')
    return found[0]


def manifest():
    baseline(GW.read_text())
    cfg = json.loads(CONFIG.read_text())
    if any(cfg.get(k) != v for k, v in EXPECTED.items()):
        raise ValueError('W23 settings changed')
    files = [GW, CONFIG, HERE/'probe.py', HERE/'rules.py', HERE.parent/'common.py']
    return dict(schema=1, prompts=rules.PROMPTS, params=PARAMS, cases=rules.CASES,
                source_sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
                protocol='W23 text only, fixed histories, WS/SW, first pair included, no warmup',
                stream_contract='common.chat accepts [DONE] or finish_reason. Token cap treated as incomplete.')


def schedule():
    for i, c in enumerate(rules.CASES):
        history = [dict(role=('user', 'assistant')[j % 2], content=t) for j, t in enumerate(c['history'])]
        tail = history + [dict(role='user', content=c['user'])]
        if len(history) % 2 or len(history) > 32 or sum(len(t['content']) for t in tail) > 1500:
            raise ValueError('bad fixed history ' + c['id'])
        for j, arm in enumerate('WS' if i % 2 == 0 else 'SW'):
            body = dict(messages=[dict(role='system', content=rules.PROMPTS[arm])] + tail, **PARAMS)
            info = dict(seq=2*i+j+1, arm=arm, id=c['id'], group=c['group'], control=c['control'],
                        request_sha256=digest(body), pair_sha256=digest(dict(messages=tail, **PARAMS)))
            yield c, info, body


def inspect_response(r):
    if 'error' in r:
        return ['request_error']
    issues = []
    t = r.get('text')
    if not isinstance(t, str) or not t.strip() or '\ufffd' in t or len(t) != r.get('chars'):
        issues.append('text')
    for k in ['prompt_tokens', 'completion_tokens', 'chunks']:
        if type(r.get(k)) is not int or r[k] <= 0:
            issues.append(k)
    n = r.get('completion_tokens')
    if type(n) is int:
        if n >= PARAMS['max_tokens']:
            issues.append('possibly_truncated')
        if r.get('token_ids') is not None and (not isinstance(r['token_ids'], list) or len(r['token_ids']) != n):
            issues.append('token_ids')
        lower = r.get('indexed_tokens_lower_bound')
        if lower is not None and (type(lower) is not int or not 1 <= lower <= n):
            issues.append('token_index')
    times = [r.get(k) for k in ['ttft_ms', 'last_delta_ms', 'total_ms']]
    if not all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in times) or times != sorted(times):
        issues.append('clock')
    if r.get('kv_hit') or r.get('kv_cached_tokens'):
        issues.append('unexpected_kv')
    return issues


def quant(values):
    a = sorted(x for x in values if x is not None)
    return dict(n=len(a), p50=statistics.median(a), p95=a[math.ceil(.95*len(a))-1], mean=statistics.mean(a)) if a else None


def summarize(rows):
    out = dict(expected_pairs=len(rules.CASES), requests=len(rows), bad=[x['seq'] for x in rows if x['issues']])
    valid = {(r['arm'], r['id']): r for r in rows if not r['issues']}
    pairs = [c['id'] for c in rules.CASES if all((a, c['id']) in valid for a in 'WS')]
    out['pairs'] = len(pairs)
    out['complete'] = len(rows) == len(pairs)*2 == len(rules.CASES)*2
    out['wins'], out['losses'] = [], []
    for key in pairs:
        w, s = [valid[a, key]['grade']['passed'] for a in 'WS']
        if w != s:
            out['wins' if s else 'losses'].append(key)
    for arm in 'WS':
        data = [valid[arm, key] for key in pairs]
        def score(subset):
            return dict(passed=sum(x['grade']['passed'] for x in subset), n=len(subset))
        groups = sorted({x['group'] for x in data})
        stats = {k: quant(x['response'].get(k) for x in data) for k in
                 ['ttft_ms','total_ms','server_ttft_ms','decode_tok_s','prompt_tokens','completion_tokens','chars']}
        total = sum(x['response']['total_ms'] for x in data)
        nt = sum(x['response']['completion_tokens'] for x in data)
        out[arm] = dict(all=score(data), controls=score([x for x in data if x['control']]),
                        groups={g: score([x for x in data if x['group'] == g]) for g in groups},
                        stats=stats, completion_tokens=nt, wall_tok_s=nt*1000/total if total else None)
    return out


def evaluate(c, info, response):
    issues = inspect_response(response)
    grade = None if issues else rules.grade(c, response['text'])
    return dict(**info, response=response, issues=issues, grade=grade)


def verify(doc):
    if doc['manifest'] != manifest():
        raise ValueError('source, fixture, or prompt drift')
    rows = doc['rows']
    if digest(rows) != doc['rows_sha256'] or len(rows) != 2*len(rules.CASES):
        raise ValueError('incomplete rows or checksum mismatch')
    for (c, info, _), row in zip(schedule(), rows):
        if row != evaluate(c, info, row['response']):
            raise ValueError('order, hash, or grade mismatch at request %d' % info['seq'])
    if doc['summary'] != summarize(rows):
        raise ValueError('summary drift')
    return doc['summary']['complete']


def run(output, url, chat=common.chat):
    doc = dict(manifest=manifest(), rows=[])
    output.touch(exist_ok=False)
    temp = output.with_suffix('.partial')
    for c, info, body in schedule():
        try:
            r = chat(url, body)
        except Exception as exc:
            r = {'error': '%s: %s' % (type(exc).__name__, exc)}
        row = evaluate(c, info, r)
        doc['rows'].append(row)
        doc['rows_sha256'] = digest(doc['rows'])
        doc['summary'] = summarize(doc['rows'])
        temp.write_text(encode(doc) + '\n')
        temp.replace(output)
        print(info['seq'], info['arm'], info['id'], row['issues'] or row['grade']['failed'] or 'ok', flush=True)
    return doc


def check_env():
    cfg = json.loads(CONFIG.read_text())
    for k, v in dict(EXPECTED, LLM_BIN=cfg['LLM_BIN'], GW_LLM_TEMPERATURE='0').items():
        if os.environ.get(k) != v:
            raise ValueError('expected W23 setting ' + k)
    for key in ['top_k', 'top_p', 'repetition_penalty']:
        if float(os.environ.get('GW_LLM_' + key.upper(), PARAMS[key])) != PARAMS[key]:
            raise ValueError('unexpected W sampling ' + key)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--run', action='store_true')
    mode.add_argument('--report', type=Path)
    args = ap.parse_args()
    if args.run:
        check_env()
        doc = run(Path(os.environ['RUN_DIR']) / 'style.json', os.environ['LLM_URL'])
    elif args.report:
        doc = json.loads(args.report.read_text())
    else:
        m = manifest()
        print(encode(dict(cases=len(m['cases']), requests=len(list(schedule())), prompts=m['prompts'], params=PARAMS)))
        return 0
    ok = verify(doc)
    print(json.dumps(doc['summary'], ensure_ascii=False, indent=2))
    for r in doc['rows']:
        print(r['id'], r['arm'], r['issues'] or r['grade']['failed'] or 'ok', repr(r['response'].get('text', r['response'].get('error'))))
    return 0 if ok else 2


if __name__ == '__main__':
    sys.exit(main())
