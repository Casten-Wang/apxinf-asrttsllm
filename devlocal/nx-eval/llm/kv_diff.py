#!/usr/bin/env python3
"""Serial greedy A/B replay against dedicated HTTP chat server(s). No third-party imports."""
import argparse
import http.client
import json
from pathlib import Path
import socket
import statistics
import struct
import time
import uuid


def send(args, body, cancel=False):
    conn = http.client.HTTPConnection(args.host, args.port, timeout=args.timeout)
    start = time.perf_counter()
    conn.request('POST', '/v1/chat/completions', json.dumps(body).encode(),
                 {'Content-Type': 'application/json'})
    # getresponse() detaches the socket when the server sends Connection: close.
    sock = conn.sock
    with conn.getresponse() as resp:
        if resp.status != 200:
            raise RuntimeError((resp.status, resp.read()[:512]))
        first = None
        if body['stream']:
            chunks, usage, done = [], None, False
            for line in resp:
                if not line.startswith(b'data:'):
                    continue
                raw = line[5:].strip()
                if raw == b'[DONE]':
                    done = True
                    break
                ev = json.loads(raw)
                if 'error' in ev:
                    raise RuntimeError(ev['error'])
                text = ev['choices'][0]['delta'].get('content')
                if text:
                    if cancel:
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                        return None
                    if first is None:
                        first = (time.perf_counter() - start) * 1000
                    chunks.append(text)
                if 'usage' in ev:
                    usage = ev['usage']
            if not done or not usage or cancel:
                raise RuntimeError('missing SSE usage / [DONE] or cancellation not exercised')
            text = ''.join(chunks)
        else:
            ev = json.load(resp)
            if 'error' in ev:
                raise RuntimeError(ev['error'])
            text, usage = ev['choices'][0]['message']['content'], ev['usage']
    conn.close()
    return dict(text=text, usage=usage, wall_ms=(time.perf_counter()-start)*1000,
                client_ttft_ms=first)


def msg(role, content):
    return dict(role=role, content=content)


def collect(args, call=send):
    rows = []
    prefix = uuid.uuid4().hex
    def add(name, sid, turn, messages, expected, stream=True, limit=None, reset=False):
        b = dict(messages=messages, temperature=0, seed=42, max_tokens=limit or args.tokens,
                 enable_thinking=False, stream=stream)
        if sid:
            b.update(kv_session_id=prefix+sid, kv_turn=turn, kv_reset=reset)
        # Replay exactly this body in B, even if the generated text diverges.
        ref = call(args, dict(b, kv_reset=True))
        if ref['usage'].get('kv_hit'):
            raise RuntimeError('a forced reset was counted as a baseline hit')
        rows.append(dict(name=name, body=b, expected=expected, a=ref))
        return messages + [msg('assistant', ref['text'])]

    for rep in range(args.repeats):
        sid = f'chat{rep}'
        # Exercise short and long histories, including a max_tokens=1 boundary.
        facts = '当天气温二十度，适合步行。' * (1, 9, 20)[rep % 3]
        history = [msg('system', '你是中文语音助手。请简短作答。' + facts)]
        for turn, query in enumerate(('早上好，推荐一种户外活动。', '需要带什么？', '用一句话总结。', '再用四个字回答。'), 1):
            history = add(f'chat-{rep}-{turn}', sid, turn, history+[msg('user', query)],
                          'reset' if turn == 1 else 'hit', stream=turn != 3,
                          reset=turn == 1, limit=1 if turn == 1 and rep == 0 else None)
    seed = [msg('system','用中文回答。'), msg('user','北京在哪个国家？')]
    def extend(h):
        return h+[msg('user','换一种说法。')]
    h = add('new', 'x', 1, seed, 'reset', reset=True)
    h = add('cross-session', 'y', 2, extend(h), 'session')
    h = add('duplicate', 'y', 2, extend(h), 'sequence')
    h = add('reseed', 'y', 3, seed, 'cold')
    h = add('gap', 'y', 5, extend(h), 'sequence')
    h = add('reseed-2', 'y', 6, seed, 'cold')
    h = add('rewind', 'y', 4, extend(h), 'sequence')
    h = add('reseed-3', 'z', 1, seed, 'cold')
    h = add('edited', 'z', 2, [msg('system','请简明作答。')]+extend(h)[1:], 'history')
    h = add('trimmed', 'z', 3, seed, 'history')
    h = add('explicit-reset', 'z', 4, extend(h), 'reset', reset=True)
    add('unkeyed', '', 0, extend(h), 'unkeyed', stream=False)
    if not args.skip_cancel:
        c = [msg('user', '请逐个列出从一到一百的所有数字。')]
        rows.append(dict(name='cancel', body=dict(messages=c, temperature=0, seed=42,
                    max_tokens=128, stream=True, kv_session_id=prefix+'abort', kv_turn=1, kv_reset=True)))
        add('after-cancel', 'abort', 2, extend(c+[msg('assistant', '一')]), 'cold')
    return rows


def compare(args, rows, call=send):
    failures, pairs, hits, seen, previous = [], [], 0, 0, None
    for row in rows:
        name = row['name']
        if name == 'cancel':
            call(args, row['body'], cancel=True)
            continue
        b = call(args, row['body'])
        row['b'] = b
        a, u = row['a'], b['usage']
        ua, expected = a['usage'], row['expected']
        errors = []
        hit = expected == 'hit'
        if b['text'] != a['text']:
            errors.append('text')
        for k in ('prompt_tokens', 'completion_tokens'):
            if ua[k] != u[k]:
                errors.append(k)
        if u.get('kv_reason') != expected or u.get('kv_hit') is not hit:
            errors.append('reason')
        cached = u.get('kv_cached_tokens', -1)
        if not (0 < cached < u['prompt_tokens'] if hit else cached == 0):
            errors.append('cached')
        total = u.get('kv_hits')
        if total is None or (previous is not None and total != previous + int(hit)):
            errors.append('counter')
        previous = total
        if all(x.get('kv_token_ids') is not None for x in (ua,u)):
            seen += 1
            for k in ('kv_token_ids','kv_last_sample'):
                if ua.get(k) != u.get(k) or u.get(k) is None:
                    errors.append(k)
            if len(u['kv_token_ids']) != u['completion_tokens']:
                errors.append('id_count')
        elif args.require_ids:
            errors.append('ids_unavailable')
        if errors:
            failures.append((name,errors))
        if u.get('kv_hit'):
            hits += 1
        if hit:
            pairs.append((a,b))
        print(f"{name:18} {str(u.get('kv_reason')):14} reused={cached}/{u['prompt_tokens']} "
              f"TTFT={ua['ttft_ms']:.2f}/{u['ttft_ms']:.2f} ms {','.join(errors)}", flush=True)
    def metrics(side):
        items = [p[side] for p in pairs]
        def median(values):
            values = [v for v in values if v is not None]
            return round(statistics.median(values), 3) if values else None
        return dict(server_ttft_ms_p50=median(x['usage']['ttft_ms'] for x in items),
                    stream_ttft_ms_p50=median(x['client_ttft_ms'] for x in items),
                    decode_tok_s_p50=median(x['usage']['tok_per_s'] for x in items
                                            if x['usage']['completion_tokens'] > 1),
                    wall_tok_s=round(1000*sum(x['usage']['completion_tokens'] for x in items)
                                     /sum(x['wall_ms'] for x in items), 3))
    if not pairs:
        raise RuntimeError('no continuation test cases')
    return dict(hits=hits, expected_hits=len(pairs), ids_checked=seen, failures=failures,
                a=metrics(0), b=metrics(1))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=18402)
    parser.add_argument('--timeout', type=float, default=90)
    parser.add_argument('--tokens', type=int, default=24)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--skip-cancel', action='store_true')
    parser.add_argument('--require-ids', action='store_true')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--record', type=Path, help='save forced-cold A only')
    source.add_argument('--compare', type=Path, help='replay a previously recorded A on B')
    parser.add_argument('--out', type=Path, help='save results including per-request A and B')
    args = parser.parse_args()
    if args.repeats < 1 or args.tokens < 1:
        parser.error('repeats and tokens must be positive')
    rows = json.loads(args.compare.read_text()) if args.compare else collect(args)
    if args.record:
        args.record.write_text(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    report = compare(args, rows)
    if args.out:
        args.out.write_text(json.dumps(dict(report=report,rows=rows), ensure_ascii=False, indent=2))
    print(json.dumps(report,ensure_ascii=False))
    if report['failures']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
