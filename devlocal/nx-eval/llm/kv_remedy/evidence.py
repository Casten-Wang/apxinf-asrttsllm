#!/usr/bin/env python3
"""Offline KV replay audit and small BF16 arithmetic witnesses. No network or CUDA."""
import argparse
from itertools import zip_longest
import json
import math
from pathlib import Path
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / 'kv_review'))
from audit import audit, check, fixed, identity, read


def f32(x):
    return struct.unpack('>f', struct.pack('>f', x))[0]


def bf16(x):
    """Round a finite FP32 to nearest BF16, ties to even."""
    word, = struct.unpack('>I', struct.pack('>f', x))
    check(math.isfinite(x), 'finite witness inputs required')
    high = (word + 0x7fff + ((word >> 16) & 1)) >> 16
    return struct.unpack('>f', struct.pack('>I', high << 16))[0]


def arithmetic():
    # Two visible keys, d=128, q=e_0, k=[0,-e_0], v=[0,e_0].
    # The only nonzero score is negative, so the maximum is exactly zero.
    scale = f32(f32(1 / f32(math.sqrt(128))) * f32(math.log2(math.e)))
    p = f32(2 ** -scale)
    inv = f32(1 / f32(1 + p))
    def attn(w):
        return bf16(f32(w * inv))
    # Repeat the two columns equally. With power-of-two width and these values
    # both square means are exactly representable. Difference precedes rsqrt.
    def rms(a):
        mean = f32((a * a + 0.25) / 2)
        inv_rms = f32(1 / math.sqrt(f32(mean + f32(1e-6))))
        return [bf16(f32(t * inv_rms)) for t in (a, 0.5)]
    x = f32(1 + 1 / 256)
    return dict(attention=dict(p_fp32=p, p_bf16=bf16(p), prefill=attn(bf16(p)), decode=attn(p)),
                residual_rms=dict(sum_fp32=x, sum_bf16=bf16(x), prefill=rms(bf16(x)), decode=rms(x)))


def verify_mask(keep, tail, q_rows, k_rows):
    """Model SM87 FA2 (M,N)=(128,64), no local attention or dropout.

    Only tests the schedule and causal limits, not the binary's launch arguments.
    """
    check(0 < tail <= q_rows <= k_rows and keep >= 0, 'illegal shape')
    masked_tiles = 2 if q_rows % 128 == 0 and k_rows % 64 == 0 else 3
    for row in range(tail):
        m_end = (row // 128 + 1) * 128
        blocks = (min(k_rows, m_end + k_rows - q_rows) + 63) // 64
        # Older blocks are entirely unmasked. Only the last 2/3 have a causal limit.
        limit = min(k_rows, row + 1 + k_rows - q_rows)
        end = max(0, blocks - masked_tiles) * 64
        for block in range(max(0, blocks - masked_tiles), blocks):
            end += max(0, min(limit, (block + 1) * 64) - block * 64)
        check(end == row + 1 + keep, f'wrong mask at row {row}')


def config(path, live, reuse, prompt_only=False):
    env = read(path / 'env.json')
    for key, expected in [('MINICPM5_PREFILL_LIVE_BUCKETS', live), ('LLM_KV_REUSE', reuse),
                          ('MINICPM5_PREFILL_PLAN_CACHE', 1), ('LLM_WARM_BUCKETS', 1),
                          ('LLM_KV_DEBUG', 1), ('LLM_KV_PROMPT_ONLY', int(prompt_only))]:
        default = '0' if key == 'LLM_KV_PROMPT_ONLY' else None
        check(env.get('APXINF_' + key, default) == str(expected), f'{path}: unexpected {key}')
    check('dtype=bf16, precision=W8A8' in (path / 'llm.log').read_text(), 'model precision')
    return (read(path / 'sha.json')[env['LLM_BIN']], env['LLM_MODEL_DIR'])


def paired(path):
    raw = read(path / 'kv.json')['rows']
    check(len(raw) == 26 and raw[-2]['name'] == 'cancel' and raw[-1]['name'] == 'after-cancel',
          'expected 25 pairs and one cancellation')
    prefix = raw[0]['body']['kv_session_id'][:32]
    check(re.fullmatch('[a-f0-9]{32}', prefix), 'suite lacks UUID prefix')
    bodies, pairs = [], []
    last_counter = None
    for r in raw:
        name = r['name']
        body = r['body'].copy()
        if 'kv_session_id' in body:
            check(body['kv_session_id'].startswith(prefix), name + ' inconsistent session prefix')
            body['kv_session_id'] = body['kv_session_id'][32:]
        check(body['temperature'] == 0 and body['seed'] == 42, name + ' sampler config')
        bodies.append((name, body, r.get('expected')))
        if name == 'cancel':
            continue
        a, b = r['a'], r['b']
        ua, ub = a['usage'], b['usage']
        check(ua['kv_hit'] is False and ua['kv_cached_tokens'] == 0, name + ' reset hit')
        check(r['expected'] == ub['kv_reason'] and ub['kv_hit'] is (r['expected'] == 'hit'),
              name + ' control mismatch')
        check(last_counter is None or ub['kv_hits'] == last_counter + int(ub['kv_hit']), name + ' counter')
        last_counter = ub['kv_hits']
        pairs.append((a, b))
    check(len(pairs) == 25, 'invalid pair count')
    return bodies, pairs


def equal_run(left, right, label):
    def signature(row):
        usage = row.get('usage', row)
        return identity(row), usage['kv_hit'], usage['kv_cached_tokens'], usage['kv_reason']
    check(len(left) == len(right), label + ' incomplete')
    check(all(signature(x) == signature(y) for x, y in zip(left, right)), label + ' mismatch')
    return len(left)


def classify(rows, pairs):
    check(len(rows) == len(pairs), 'case count mismatch')
    drift, cold, hits, reused = [], 0, 0, 0
    for r, (a,b) in zip(rows, pairs):
        if r['cached']:
            hits += 1
            reused += r['cached']
        else:
            cold += 1
        if r['exact']:
            continue
        first = next((i for i, (x, y) in enumerate(zip_longest(identity(a)[1], identity(b)[1]), 1)
                      if x != y), None)
        drift.append(dict(case=r['case'], source=r['source'], first_id_1based=first,
                          keep=r['cached'], prompt=r['prompt'], tail=r['tail']))
    return dict(n=len(rows), hits=hits, cold=cold, reused=reused,
                exact=len(rows)-len(drift), different=drift)


def report(runs, candidate=None):
    base, cold, reuse, old = [runs / ('llm'+s) for s in ('Ubase','U0','KU','K')]
    key = config(cold, 1, 0)
    check(key == config(base, 0, 0) == config(reuse, 1, 1), 'Ubase/U0/KU binary/model mismatch')
    oldkey = config(old, 1, 1)
    check(oldkey[1] == key[1] and oldkey[0] != key[0], 'K build/model mismatch')
    b, c, k, o = map(fixed, (base,cold,reuse,old))
    bodies, pairs = paired(reuse)
    orig_bodies, orig_pairs = paired(old)
    check(bodies == orig_bodies, 'K/KU differential body mismatch')
    out = dict(utf8_sha=key[0], original_sha=oldkey[0],
        Ubase_U0_fixed=equal_run(b,c,'Ubase vs U0'), K_KU_fixed=equal_run(o,k,'K vs KU'),
        K_KU_differential_arms=equal_run([r for p in orig_pairs for r in p],
                                         [r for p in pairs for r in p],'K vs KU both arms'))
    def inspect(path, fixed_rows, diff_pairs, po):
        checked = audit(cold,path)
        result = {}
        for label, groups, expected_hits in [('fixed',list(zip(c,fixed_rows)),22),('differential',diff_pairs,9)]:
            rows = checked[label]['rows']
            if po:
                for row in rows:
                    if row['cached']:
                        check(row['cached'] == row['old_prompt'], row['case'] + ' incomplete prompt reuse')
            data = classify(rows, groups)
            check(data['hits'] == expected_hits, label + ' missing hit')
            result[label] = data
        result['fact_regressions'] = checked['fixed']['factual_regressions']
        result['pass_exact'] = all(result[x]['exact'] == result[x]['n'] for x in ('fixed','differential'))
        return result
    out['KU'] = inspect(reuse, k, pairs, False)
    shapes = 0
    baseline = audit(cold, reuse)
    for suite in ('fixed','differential'):
        for r in baseline[suite]['rows']:
            if r['cached']:
                for keep in (r['cached'], min(r['cached'],r['old_prompt'])):
                    tail = r['prompt'] - keep
                    check(tail <= 64, 'change assumed bucket for longer suffix')
                    verify_mask(keep, tail, 64, keep + 64)
                    shapes += 1
    out['synthetic_mask_cases'] = shapes
    if candidate:
        check(config(candidate, 1, 1, True) == key, 'KUP needs same binary and model directory')
        cbodies, cpairs = paired(candidate)
        check(cbodies == bodies, 'KUP differential body mismatch')
        equal_run([r[0] for r in pairs], [r[0] for r in cpairs], 'KUP cold references')
        out['KUP'] = inspect(candidate, fixed(candidate), cpairs, True)
    out['synthetic_cpu'] = arithmetic()
    return out


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runs', type=Path, default=ROOT/'runs')
    parser.add_argument('--candidate', type=Path, help='same-binary KUP measurement to gate')
    args = parser.parse_args()
    result = report(args.runs, args.candidate)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.candidate and not result['KUP']['pass_exact']:
        sys.exit(1)
