#!/usr/bin/env python3
"""Offline --command or --verify. Only F32 under the existing guard may use --send."""
import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
import common
import steps

ENTRY = 'llm/update42/probe.py'
URL = 'http://127.0.0.1:18402'
FLAGS = dict(LLM_URL=URL, APXINF_LLM_KV_PROMPT_ONLY='1', APXINF_LLM_KV_REUSE='1',
             APXINF_LLM_KV_DEBUG='0', GW_LLM_TEMPERATURE='0', GW_HISTORY_TURNS='16',
             GW_VOICE_BRIEF='0', GW_SPEECH_STYLE='0')
PARAMS = dict(temperature=0., top_k=20, top_p=.8, repetition_penalty=1.05,
              max_tokens=256, enable_thinking=False, stream=True)


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def scenarios():
    # A pair always uses its frozen assistant reply, even after a correct model output.
    yield 's2', read(HERE/'s2.json'), [(['收集资料', '练习口语', '复习', '检查作业'], ['整理笔记']),
                                      (['练习口语', '检查作业'], ['整理笔记'])]
    for key, i, a, b in [('garden', '一', '修剪', '浇水'), ('reverse', '三', '浇水', '修剪')]:
        old = [a, '松土', '施肥'] if i == '一' else ['施肥', '松土', a]
        new = [b if label == a else label for label in old]
        start = '，'.join(f'第{n}步是{x}' for n, x in zip('一二三', old)) + '。'
        stale = '、'.join(old) + '。'
        yield key, [(start, stale), (f'请将第{i}步换成“{b}”。', '知道了。'),
                    (f'第{i}步最初叫什么？', a + '。'), ('概括目前的三个步骤。', stale),
                    (f'现在第{i}步是什么？', None)], [(new, [a]), ([b], [a])]
    base = [('第一步是排版，第二步是打样。', '好。'), ('第一步改为校对。', '好。')]
    for key, extra, q in [
        ('past', [], '第一步最早叫什么？'),
        ('unmodified', [], '现在第二步是什么？'),
        ('conditional', [('如果第一步改为装订会怎样？', '可以讨论。')], '现在第一步是什么？'),
        ('undo', [('撤销刚才的修改。', '好的。')], '现在第一步是什么？'),
        ('reset', None, '现在第一步是什么？'),
    ]:
        prefix = [] if extra is None else base + extra
        yield key, prefix + [(q, None)], [None]


def plan():
    for k, (key, history, checks) in enumerate(scenarios()):
        raw = [dict(role='system', content=steps.DEFAULT)]
        prompts = []
        for user, answer in history:
            raw.append(dict(role='user', content=user))
            prompts.append(list(raw))
            raw.append(dict(role='assistant', content=answer))
        prompts = prompts[-len(checks):]
        for a, arm in enumerate(('raw', 'view')[::1 if k % 2 == 0 else -1]):
            seq = [p if arm == 'raw' else steps.render(p) for p in prompts]
            require(all((p != q) == (arm == 'view' and c is not None)
                        for p, q, c in zip(prompts, seq, checks)), 'unexpected trigger ' + key)
            if len(seq) == 2:
                require(seq[1][:-2] == seq[0], 'lost prefix')
            # First request primes the exact prefix. Only the follow-up needs a cold twin.
            chain = [(j, 'chain') for j in range(len(seq))]
            if len(seq) == 2:
                chain.insert(0 if a else 2, (1, 'cold'))
            for j, mode in chain:
                turn = j + 1 if mode == 'chain' else 1
                body = dict(PARAMS, messages=seq[j], kv_session_id=digest([key, arm, mode])[:32],
                            kv_reset=turn == 1, kv_turn=turn)
                yield dict(case=key, arm=arm, mode=mode, index=j, body=body,
                           check=list(checks[j]) if checks[j] else None)


def manifest(rows):
    require(Path(common.__file__).resolve() == HERE.parent/'common.py' and
            Path(steps.__file__).resolve() == HERE/'steps.py', 'unexpected module')
    files = [ENTRY, 'llm/update42/steps.py', 'llm/update42/s2.json', 'llm/common.py',
             'guard.py', 'F32.json', 'apps/Edge28/gateway/session_orchestrator.py']
    return dict(sources={f: sha256((ROOT/f).read_bytes()).hexdigest() for f in files},
                count=len(rows), plan=digest(rows))


def command(meta):
    return f'{ENTRY} --send {digest(meta)}'


def guard(run, meta, live):
    inv, env, hashes = (read(run/(k+'.json')) for k in ('invocation', 'env', 'sha'))
    root = Path(env['RUN_DIR']).parents[1]
    require(inv['arm'] == 'F32' and inv['parts'] == 'llm' and inv['commands'] == [command(meta)]
            and Path(env['RUN_DIR']) == root/'runs'/run.name, 'expected sole F32 llm guard command')
    require(all(env[k] == v for k, v in FLAGS.items()) and not env.get('GW_DIALOGUE_PROMPT'), 'env')
    if live:
        require(run == ROOT/'runs'/run.name and root == ROOT == Path.cwd()
                and all(os.environ.get(k) == v for k, v in FLAGS.items()), 'live guard environment')
    for f, h in meta['sources'].items():
        if not f.startswith('llm/update42/'):
            require(hashes[str(root/f)] == h, 'source differs ' + f)
    binary = hashes[env['LLM_BIN']]
    require(env['LLM_BIN'] == read(ROOT/'F32.json')['LLM_BIN'] and
            binary == '3faa6808b9086fcd86841fcf222145ff6344f4f4478e59d90f845a8567753e51' and
            env['LLM_MODEL_DIR'] == '/home/wwxq/models/MiniCPM5-2B-int8', 'cycle32 binary/model path')
    return binary


def admit():
    sensor = Path('/sys/class/thermal/thermal_zone8/temp')
    start = time.monotonic()
    temp = initial = int(sensor.read_text())
    while 77000 < temp < 84000 and time.monotonic() - start < 90:
        time.sleep(.5)
        temp = int(sensor.read_text())
    wait = time.monotonic() - start
    require(10000 <= temp <= 77000 and wait < 90, 'thermal stop')
    return dict(initial=initial, admitted=temp, wait_s=wait)


def validate(row, responses, hit_count):
    u = row['out']
    hit = not row['request']['body']['kv_reset']
    require(all(type(u[k]) is int for k in ('kv_hits', 'kv_cached_tokens', 'prompt_tokens', 'completion_tokens'))
            and u['prompt_tokens'] > 0 and u['completion_tokens'] > 0 and u['text'].strip(), 'lengths')
    require(0 < u['ttft_ms'] <= u['total_ms'] and math.isfinite(u['total_ms']), 'timing')
    require(u['kv_hits'] == hit_count + hit and u['kv_hit'] is hit and
            u['kv_reason'] == ('hit' if hit else 'reset'), 'KV path')
    n = u['kv_cached_tokens']
    require((0 < n <= responses[-1]['out']['prompt_tokens'] and n < u['prompt_tokens']) if hit else n == 0,
            'KV token bound')
    t = row['thermal']
    require(10000 <= t['initial'] < 84000 and 10000 <= t['admitted'] <= 77000 and 0 <= t['wait_s'] < 90,
            'admission')
    return hit_count + hit


def record(run, meta, rows):
    with (run/'update_manifest.json').open('x') as f:
        json.dump(meta, f, indent=2)
    previous, hits = [], 0
    with (run/'update.jsonl').open('x', buffering=1) as f:
        for request in rows:
            item = dict(request=request, thermal=admit(), out=common.chat(URL, request['body']))
            print(json.dumps(item, ensure_ascii=False), file=f)
            hits = validate(item, previous, hits)
            previous = [item]


def proxy(text, check):
    if not check:
        return None
    want, avoid = check
    places = [text.find(x) for x in want]
    return min(places) >= 0 and places == sorted(places) and not any(x in text for x in avoid)


def review(rows, archive):
    require(len(rows) == len(archive), 'incomplete run')
    hits, seen, cases = 0, {}, {}
    for i, (request, item) in enumerate(zip(rows, archive)):
        require(digest(request) == digest(item['request']), 'request mismatch')
        hits = validate(item, archive[i-1:i], hits)
        key, arm, j = request['case'], request['arm'], request['index']
        u = item['out']
        seen[key, arm, j, request['mode']] = tuple(u[x] for x in ('text', 'prompt_tokens', 'completion_tokens'))
        if request['mode'] == 'chain':
            pair = cases.setdefault(f'{key}/{j+1}', {})
            pair[arm] = dict(text=u['text'], proxy=proxy(u['text'], request['check']),
                             tokens=u['prompt_tokens'], cached=u['kv_cached_tokens'], ttft_ms=round(u['ttft_ms'], 2))
    drift = [(k, arm) for (k, arm, j, m), value in seen.items()
             if m == 'cold' and seen[k, arm, j, 'chain'] != value]
    controls = [k for k, pair in cases.items() if pair['raw']['proxy'] is None and
                seen[k.split('/')[0], 'raw', 0, 'chain'] != seen[k.split('/')[0], 'view', 0, 'chain']]
    return dict(requests=len(rows), hits=hits, cold_warm_drift=drift, control_drift=controls, pairs=cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--command', action='store_true')
    group.add_argument('--send')
    group.add_argument('--verify', type=Path)
    args = parser.parse_args()
    rows = list(plan())
    meta = manifest(rows)
    if args.command:
        print(command(meta))
        return
    live = args.send is not None
    if live:
        require(args.send == digest(meta), 'source or plan mismatch')
    run = Path(os.environ['RUN_DIR']).resolve() if live else args.verify.resolve()
    binary = guard(run, meta, live)
    if live:
        record(run, meta, rows)
    require(read(run/'update_manifest.json') == meta, 'manifest mismatch')
    report = review(rows, [json.loads(s) for s in (run/'update.jsonl').read_text().splitlines()])
    result = json.dumps(dict(binary=binary, **report), ensure_ascii=False, indent=2)
    if live:
        with (run/'update_review.json').open('x') as f:
            print(result, file=f)
    print(result)
    if report['control_drift'] or report['cold_warm_drift']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
