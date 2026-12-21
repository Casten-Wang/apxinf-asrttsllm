#!/usr/bin/env python3
"""Inspect KU witnesses offline by default. --send runs the separate diagnostic binary."""
import argparse
import json
import re
import sys
import uuid
from itertools import zip_longest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kv_diff

ARMS = ('full', 'live', 'decode', 'split', 'refill', 'prompt')
# One negative control and the first mixed hit of each conversation. Each
# predecessor is reset so older split/reused state cannot contaminate a trial.
CASES = ('chat-0-2', 'chat-0-3', 'chat-1-2', 'chat-2-2')
PAIRS = (('full', 'refill'), ('full', 'split'), ('split', 'decode'),
         ('live', 'decode'), ('full', 'live'), ('full', 'prompt'))


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def result(row):
    u = row['usage']
    ids = u['kv_token_ids']
    require(isinstance(ids, list) and len(ids) == u['completion_tokens'] and
            all(type(i) is int and i >= 0 for i in ids + [u['kv_last_sample']]), 'missing IDs')
    return ids, u['kv_last_sample'], row['text'], u['prompt_tokens']


def first_diff(a, b):
    return next((n for n, (x, y) in enumerate(zip_longest(a, b), 1) if x != y), None)


def witnesses(src):
    rows = {r['name']: r for r in src['rows']}
    for case in CASES:
        name, turn = case.rsplit('-', 1)
        prev, cur = rows[f'{name}-{int(turn)-1}'], rows[case]
        old, now = prev['body'], cur['body']
        require(old['temperature'] == now['temperature'] == 0 and
                old['kv_session_id'] == now['kv_session_id'] and
                old['kv_turn'] + 1 == now['kv_turn'] and
                old['messages'] == now['messages'][:-2] and
                now['messages'][-2] == {'role': 'assistant', 'content': prev['a']['text']} and
                result(prev['a']) == result(prev['b']), case + ' predecessor mismatch')
        prompt = result(prev['a'])[3]
        cut = cur['b']['usage']['kv_cached_tokens']
        count = result(cur['a'])[3]
        require(prompt <= cut < count == result(cur['b'])[3] and cur['b']['usage']['kv_hit'],
                case + ' invalid cut')
        facts = dict(case=case, previous_prompt=prompt, cut=cut, suffix=count-cut,
                     decode_rows=cut-prompt, prompt=count,
                     historical_first_id_diff=first_diff(result(cur['a'])[0], result(cur['b'])[0]))
        yield facts, prev, cur


def evaluate(facts, arms):
    outputs, layers, corrupt = {}, {}, []
    for arm in ARMS:
        value = arms[arm]
        u = value['usage']
        tag, cut, old, hashes, intact = u['kv_probe']
        hit = arm in ('live', 'prompt')
        expected_cut = facts['previous_prompt'] if arm == 'prompt' else facts['cut']
        require(tag == arm and cut == expected_cut and old == facts['previous_prompt']
                and u['prompt_tokens'] == facts['prompt'] and u['kv_hit'] is hit
                and u['kv_cached_tokens'] == (cut if hit else 0)
                and type(intact) is bool and len(hashes) == 42
                and all(re.fullmatch('[0-9a-f]{16}', h) for h in hashes), arm + ' probe invalid')
        if arm != 'full' and not intact:
            corrupt.append(arm)
        layers[arm] = hashes
        outputs[arm] = result(value)
    pairs = {}
    for a, b in PAIRS:
        pair = dict(exact=outputs[a] == outputs[b],
                    first_id_diff=first_diff(outputs[a][0], outputs[b][0]),
                    last_sample_equal=outputs[a][1] == outputs[b][1])
        if b != 'prompt' or facts['previous_prompt'] == facts['cut']:
            pair['first_layer_diff_1based'] = first_diff(layers[a], layers[b])
        pairs[a + '/' + b] = pair
    return dict(**facts, overwritten_prefix=corrupt, comparisons=pairs)


def run(src, args, send=kv_diff.send):
    for facts, prev, cur in witnesses(src):
        arms = {}
        for arm in ARMS:
            sid = uuid.uuid4().hex
            seed = send(args, dict(prev['body'], kv_session_id=sid, kv_reset=True))
            require(seed['usage']['kv_hit'] is False and result(seed) == result(prev['a']),
                    facts['case'] + ' cold predecessor drift')
            value = send(args, dict(cur['body'], kv_session_id=sid, kv_reset=False, kv_probe=arm))
            require(value['usage'].get('kv_probe'), 'diagnostic binary or debug flags missing')
            if arm == 'full':
                require(result(value) == result(cur['a']), facts['case'] + ' cold baseline drift')
            arms[arm] = value
        yield dict(summary=evaluate(facts, arms), arms=arms)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='original KU kv.json')
    parser.add_argument('--port', type=int, default=18402)
    parser.add_argument('--timeout', type=float, default=90)
    parser.add_argument('--send', type=Path, metavar='NEW_FILE', help='send to local diagnostic server and save raw results')
    args = parser.parse_args()
    args.host = '127.0.0.1'
    src = json.loads(args.source.read_text())
    if args.send is None:
        print(json.dumps([facts for facts, _, _ in witnesses(src)], indent=2))
        return
    if args.send.exists():
        parser.error('choose a new output path')
    data = list(run(src, args))
    with args.send.open('x') as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
    print(json.dumps([x['summary'] for x in data], indent=2))
    if any(x['summary']['overwritten_prefix'] or
           not all(p['exact'] for p in x['summary']['comparisons'].values()) for x in data):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
