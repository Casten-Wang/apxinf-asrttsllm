#!/usr/bin/env python3
"""Check MiniCPM5 SSE text against a matched batch replay or recorded token IDs.

Run with --self-test for offline tests. The default two passes use an exclusive
local chat server. --read consumes common.py / kv_diff.py reports offline.
"""
import argparse
import http.client
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
import uuid

import common
import kv_diff

BAD = '\ufffd'


def cases(include_common=False):
    # Fixed history gives both passes identical input even after a discrepancy.
    for topic, words in [('hanzi', ['维生素C；猕猴桃酸甜可口，', '小猫打盹。它偶尔醒来。', '猕猴桃、樱桃和苹果。']),
                         ('unicode', ['🍎苹果🍊橙子', '𠮷野家，東京，한글', 'café，e\u0301，🙂，你好！'])]:
        history = [kv_diff.msg('system', '请逐字重复用户输入的原文，只输出原文，保留标点符号和表情。')]
        sid = uuid.uuid4().hex
        for turn, word in enumerate(words, 1):
            history.append(kv_diff.msg('user', word))
            yield f'{topic}-{turn}', dict(messages=list(history), temperature=0, seed=42,
                max_tokens=32, stream=True, enable_thinking=False, kv_session_id=sid,
                kv_turn=turn, kv_reset=turn == 1)
            history.append(kv_diff.msg('assistant', word))
    for limit in (1, 2, 3):
        yield f'cut-{limit}', dict(messages=[kv_diff.msg('system', '只重复用户原文，不要解释。'),
            kv_diff.msg('user', '猕猴桃🍎')], temperature=0, seed=42, max_tokens=limit,
            stream=True, enable_thinking=False, kv_session_id=uuid.uuid4().hex, kv_turn=1, kv_reset=True)
    if include_common:
        for meta, body in common.requests_for_test():
            yield f"{meta['topic']}-{meta['turn']}", body


def read_stream(lines):
    chunks, usage, done = [], None, False
    for line in lines:
        if not line.startswith(b'data:'):
            continue
        raw = line[5:].strip()
        if raw == b'[DONE]':
            done = True
            break
        event = json.loads(raw)
        if 'error' in event:
            raise ValueError(event['error'])
        if usage is not None:
            raise ValueError('unexpected event after final usage')
        choices = event.get('choices') or [{}]
        delta = (choices[0].get('delta') or {}).get('content')
        if delta:
            delta.encode('utf-8', errors='strict')
            chunks.append(dict(index=event.get('token_index'), text=delta, ttft_ms=event.get('ttft_ms')))
        usage = event.get('usage')
    if not done or not usage:
        raise ValueError('incomplete SSE, expected final usage and [DONE]')
    return dict(text=''.join(c['text'] for c in chunks), chunks=chunks, usage=usage)


def send(args, body):
    if not body['stream']:
        return kv_diff.send(args, body)
    conn = http.client.HTTPConnection(args.host, args.port, timeout=args.timeout)
    try:
        conn.request('POST', '/v1/chat/completions', json.dumps(body).encode(), {'Content-Type': 'application/json'})
        with conn.getresponse() as resp:
            if resp.status != 200:
                raise RuntimeError((resp.status, resp.read(512)))
            return read_stream(resp)
    finally:
        conn.close()


def verify(name, sample, batch=None, decode=None, require_ids=False, cut=None):
    u, text = sample['usage'], sample['text']
    ids, count = u.get('kv_token_ids'), u.get('completion_tokens')
    chunks = sample.get('chunks')
    errors, splits = [], []
    ref = None
    if not text.strip():
        errors.append('empty_text')
    if type(count) is not int or count < 1:
        errors.append('empty_token_count')
    if batch is not None:
        b = batch['usage']
        ref = batch['text']
        for key in ('prompt_tokens', 'completion_tokens', 'kv_hit', 'kv_reason', 'kv_cached_tokens',
                    'kv_token_ids', 'kv_last_sample'):
            if b.get(key) != u.get(key):
                errors.append('batch_' + key)
        if text != ref:
            errors.append('batch_text')
        if require_ids and b.get('kv_token_ids') is None:
            errors.append('batch_missing_ids')
    if ids is None:
        if require_ids or decode or batch is None:
            errors.append('missing_ids')
    elif not isinstance(ids, list) or any(type(i) is not int or i < 0 for i in ids) or len(ids) != count:
        errors.append('invalid_ids')
    elif decode:
        ref = decode(ids)
        if text != ref:
            errors.append('decoded_text')
        # The production decoder must withhold every unstable trailing U+FFFD.
        # Token indices may skip events. A literal/truncated suffix is flushed
        # once at the final index, possibly following a delta at that same index.
        expected, emitted = [], ''
        for i in range(len(ids)):
            prefix = decode(ids[:i+1])
            stable = prefix.rstrip(BAD)
            if prefix != stable and not ref.startswith(prefix):
                splits.append(i)
            if not stable.startswith(emitted):
                errors.append('decoder_revised_prefix')
                break
            if stable != emitted:
                expected.append((i, stable[len(emitted):]))
                emitted = stable
        if ref != emitted:
            expected.append((len(ids)-1, ref[len(emitted):]))
        if chunks is not None and expected != [(c['index'], c['text']) for c in chunks]:
            errors.append('chunk_boundary')
    if chunks is not None:
        if not chunks or chunks[0]['ttft_ms'] is None:
            errors.append('first_visible_ttft')
        prev = -1
        for c in chunks:
            i = c['index']
            if type(count) is not int or type(i) is not int or not (0 <= i < count) or i < prev:
                errors.append('token_index')
                break
            prev = i
    # Allow a genuine incomplete final character only for the explicit short
    # boundary tests when the full decoder also yields the same trailing U+FFFD.
    truncated = (BAD in text and cut is not None and count == cut and text == ref
                 and BAD not in text.rstrip(BAD))
    if BAD in text and not truncated:
        errors.append('replacement_character')
    return dict(name=name, text=text, reference=ref, errors=errors, split_indices=splits,
                ids_checked=ids is not None and (decode is not None or batch is not None),
                truncated_suffix=truncated, kv_hit=u.get('kv_hit'), kv_reason=u.get('kv_reason'),
                kv_cached_tokens=u.get('kv_cached_tokens'), completion_tokens=count,
                chunks=chunks, token_ids=ids)


def live(args, decode, call=send):
    requests = list(cases(args.common))
    # Never interleave a batch call between two streamed turns. Both passes
    # must see the same cache history, including the initial reset.
    samples = [call(args, body) for _, body in requests]
    for (name, body), sample in zip(requests, samples):
        batch = call(args, dict(body, stream=False))
        row = verify(name, sample, batch, decode, args.require_ids,
                     body['max_tokens'] if name.startswith('cut-') else None)
        if args.require_kv:
            expected = body['kv_turn'] > 1
            u = sample['usage']
            cached, prompt = u.get('kv_cached_tokens'), u.get('prompt_tokens')
            if (u.get('kv_hit') is not expected or u.get('kv_reason') != ('hit' if expected else 'reset')
                    or type(cached) is not int or type(prompt) is not int
                    or not (0 < cached < prompt if expected else cached == 0)):
                row['errors'].append('kv_path')
        yield row


def recorded(path, decode):
    data = json.loads(path.read_text(encoding='utf-8'))
    if isinstance(data, dict) and data.get('complete') is False:
        raise ValueError(f'{path} is incomplete')
    rows = data if isinstance(data, list) else data['rows']
    for row in rows:
        if 'topic' in row:
            sample = dict(text=row['text'], usage=dict(row, kv_token_ids=row.get('token_ids')))
            yield verify(f"{path}:{row['topic']}-{row['turn']}", sample, decode=decode)
        elif 'body' in row:
            if row['name'] == 'cancel' or not row['body']['stream']:
                continue
            for side in ('a', 'b'):
                if side in row:
                    yield verify(f"{path}:{row['name']}-{side}", row[side], decode=decode)
        else:
            raise ValueError(f'unknown input format in {path}')


def self_test():
    # True MiniCPM5 ByteLevel prefix snapshots from an offline tokenizer replay.
    ids = [3967, 265, 32971, 16515]
    def decode(seq):
        assert seq == ids[:len(seq)]
        return ['', BAD, '猕', '猕猴', '猕猴桃'][len(seq)]
    def fake(req, body):
        n = min(4, body['max_tokens'])
        hit = body['kv_turn'] > 1
        usage = dict(kv_token_ids=ids[:n], completion_tokens=n, prompt_tokens=60,
                     kv_hit=hit, kv_reason='hit' if hit else 'reset', kv_cached_tokens=25 if hit else 0)
        if not body['stream']:
            return dict(text=decode(ids[:n]), usage=usage)
        def event(data):
            return b'data: ' + json.dumps(data, ensure_ascii=False).encode('utf-8') + b'\n'
        lines = [event(dict(choices=[dict(delta=dict(content=c))], token_index=i,
                            ttft_ms=10 if i < 2 else None)) for i, c in enumerate(decode(ids[:n]), int(n > 1))]
        lines += [event(dict(usage=usage)), b'data: [DONE]\n']
        return read_stream(lines)
    opts = argparse.Namespace(common=True, require_ids=True, require_kv=True)
    rows = list(live(opts, decode, fake))
    assert len(rows) == 33 and not any(r['errors'] for r in rows)
    assert rows[0]['split_indices'] == [0] and rows[6]['truncated_suffix']
    body = next(cases())[1]
    sample, batch = fake(None, body), fake(None, dict(body, stream=False))
    assert not verify('no-tokenizer', sample, batch)['errors']
    for bad in ('�桃', '猕桃', '猕猴猴桃', '猕猴桃 ', ''):
        result = verify('bad', dict(sample, text=bad), batch, decode)
        assert {'batch_text', 'decoded_text'} <= set(result['errors'])
        assert ('replacement_character' in result['errors']) == (BAD in bad)
    sample['chunks'][0].update(index=0, ttft_ms=None)
    assert {'chunk_boundary', 'first_visible_ttft'} <= set(verify('bad', sample, batch, decode)['errors'])
    assert 'missing_ids' in verify('bad', dict(sample, usage={}), decode=decode)['errors']
    for lines in ([b'data: {"usage":{"completion_tokens":2}}'], [b'data: [DONE]'], [b'data: {"error":"abort"}']):
        try:
            read_stream(lines)
        except ValueError:
            continue
        raise AssertionError('bad SSE accepted')
    from unittest.mock import Mock
    fixture = Mock()
    common_row = dict(topic='outing', turn=1, text='猕猴桃', completion_tokens=4, token_ids=ids)
    fixture.read_text.return_value = json.dumps(dict(complete=True, rows=[common_row]))
    assert not next(recorded(fixture, decode))['errors']
    pair = dict(name='chat', body=body, a=batch, b=dict(batch, text='�桃'))
    for document in ([pair], dict(rows=[pair, {'name': 'cancel', 'body': {}}])):
        fixture.read_text.return_value = json.dumps(document)
        a, b = list(recorded(fixture, decode))
        assert not a['errors'] and set(b['errors']) == {'decoded_text', 'replacement_character'}
    print('PASS 33 paired cases, truncation, missing/duplicated characters, U+FFFD, indices, TTFT, IDs, SSE termination and both report formats')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--self-test', action='store_true')
    mode.add_argument('--read', nargs='+', type=Path, help='offline common.json or kv_diff --out/--record files')
    p.add_argument('--common', action='store_true', help='also run 24 fixed common.py turns')
    p.add_argument('--tokenizer', help='tokenizer.json or model directory, or auto for LLM_MODEL_DIR')
    p.add_argument('--require-ids', action='store_true')
    p.add_argument('--require-split', action='store_true', help='require decoder evidence of an actual repaired UTF-8 split')
    p.add_argument('--require-kv', action='store_true', help='expect reset then hits during each dialogue')
    p.add_argument('--port', type=int)
    p.add_argument('--timeout', type=float, default=90)
    p.add_argument('--out', type=Path)
    args = p.parse_args()
    if args.self_test:
        return self_test()
    if args.read and (args.common or args.require_kv):
        p.error('--common and --require-kv are live-only')
    if (args.read or args.require_split) and not args.tokenizer:
        p.error('--read and --require-split require --tokenizer')
    decode = None
    if args.tokenizer:
        from tokenizers import Tokenizer
        path = Path(os.environ['LLM_MODEL_DIR'] if args.tokenizer == 'auto' else args.tokenizer)
        tokenizer = Tokenizer.from_file(str(path / 'tokenizer.json' if path.is_dir() else path))
        decode = lambda ids: tokenizer.decode(ids, skip_special_tokens=True)
        args.require_ids = True
    if args.read:
        rows = [r for path in args.read for r in recorded(path, decode)]
    else:
        endpoint = urlsplit(os.environ.get('LLM_URL', 'http://127.0.0.1:18402'))
        if endpoint.scheme != 'http' or endpoint.hostname not in ('127.0.0.1', 'localhost'):
            p.error('expected a loopback HTTP LLM_URL')
        args.host = endpoint.hostname
        args.port = args.port or endpoint.port or 18402
        rows = list(live(args, decode))
    failures = {r['name']: r['errors'] for r in rows if r['errors']}
    if not rows:
        failures['coverage'] = ['no_streamed_cases']
    elif not args.read and not any(any(ord(c) > 127 and c != BAD for c in r['text']) for r in rows):
        failures['coverage'] = ['no_non_ascii_output']
    splits = sum(len(r['split_indices']) for r in rows)
    if args.require_split and not splits:
        failures.setdefault('coverage', []).append('no_utf8_split_observed')
    report = dict(mode='recorded' if args.read else 'paired', cases=len(rows),
                  tokenizer=bool(decode), split_prefixes=splits if decode else None,
                  ids_checked=sum(r['ids_checked'] for r in rows), kv_hits=sum(r['kv_hit'] is True for r in rows),
                  replacements=sum(BAD in r['text'] for r in rows),
                  intentional_cut_suffixes=sum(r['truncated_suffix'] for r in rows), failures=failures)
    out = args.out
    if not out and not args.read and os.getenv('RUN_DIR'):
        out = Path(os.environ['RUN_DIR']) / 'stream_check.json'
    if out:
        out.write_text(json.dumps(dict(report=report, rows=rows), ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
