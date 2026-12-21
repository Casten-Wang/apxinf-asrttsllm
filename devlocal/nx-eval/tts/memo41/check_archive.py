"""Offline F32 archive cross-check. Read original PCM, print only aggregate counts."""
import asyncio
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
import struct
from unittest.mock import patch

import numpy as np
from test_memo41 import ROOT, EDGE, ZERO, cc, m, worker, Model, request


def checked(condition):
    if not condition:
        raise ValueError('archive integrity or matching failure')


def read(arm):
    folder = ROOT / 'runs' / arm
    result, hashes, env = [json.loads((folder / (f + '.json')).read_text()) for f in ('results', 'sha', 'env')]
    data = {}
    for row in result['rows']:
        key = row['key']
        checked(row['round'] == 0 and key not in data and key in result['texts'])
        pcm = (folder / 'pcm' / (key + '_0.pcm')).read_bytes()
        checked(hashlib.sha256(pcm).hexdigest() == row['sha256'])
        checked(len(pcm) == 2 * row['samples'] == 2 * sum(row['packet_samples']))
        data[key] = row, pcm
    checked(data.keys() == result['texts'].keys())
    return data, result, hashes, env


def packets(row, pcm):
    offset = 0
    for n in row['packet_samples']:
        checked(n > 0)
        yield struct.pack('<I', 2*n) + pcm[offset:offset + 2*n]
        offset += 2*n


def passes_pcm_screen(text, frames):
    # Archives lack raw model floats and the direct worker's positive EOS receipt.
    # Compute a necessary audio/text filter only. Never treat this as a cache fill.
    model = Model()
    txn = m.Attempt(m.Memo(model))
    limit = worker.SilenceLimit(.01,640.,1200.)
    txn.begin(request(text), model, limit, True, worker.budget_seconds(text))
    try:
        for packet in frames:
            sent = np.frombuffer(packet[4:], dtype='<i2')
            limit.observe(sent)
            txn.observe(sent, sent)
    except worker.GatewayCut:
        return False
    return txn.key is not None and txn.voiced(limit)


async def main():
    raw, a, sha, env = read('hold33F32')
    trimmed, b, sha2, env2 = read('clause33F32')
    checked(sha == sha2 and a['texts'] == b['texts'])
    checked({k for k in env.keys() | env2.keys() if env.get(k) != env2.get(k)} <= {'RUN_DIR','LLM_PID_FILE'})
    for file in (cc.GW, cc.WORKER):
        checked([v for k,v in sha.items() if k.endswith('Edge28/' + file)] == [hashlib.sha256((EDGE/file).read_bytes()).hexdigest()])
    wire = cc.Wire()
    cls, _ = cc.gateway((EDGE / cc.GW).read_text(), wire)
    passed = pairs = same = both = 0
    with patch.dict(os.environ, env, clear=True), redirect_stdout(io.StringIO()):
        for key, (row, pcm) in raw.items():
            ref, expected = trimmed[key]
            meta = ref['gateway']
            text = a['texts'][key]
            if meta['attempts'] != 1 or meta['failed'] or meta['tail_cut'] or meta['tts_text'] != text:
                continue
            pairs += 1
            frames = list(packets(row, pcm))
            screened = passes_pcm_screen(text, frames)
            passed += int(screened)
            # Synthetic Q1OK for stimulating gateway trimming only, never EOS evidence.
            wire.reset(lambda *args: frames + [ZERO + b'Q1OK'], ['ok'], 1, 1)
            v = cls()
            vars(v).update(_tts_stream_host='offline', _tts_stream_port=0, _tts_inc=wire.inc,
                           _tts_dec=wire.dec, _trace=False, _tts_robust_candidates=lambda c:[c])
            info = {}
            audio = [p async for p in v._tts_stream_clause_robust(text, 1, 0, info)]
            checked(wire.closed == 1 and not wire.inflight and wire.requests[0]['text'] == text)
            match = (not info['failed'] and not info['tail_cut'] and b''.join(audio) == expected
                     and [len(p)//2 for p in audio] == ref['packet_samples'])
            same += int(match)
            both += int(match and screened)
    print(json.dumps(dict(rows_each=len(raw), raw_issues=len(a['issues']), gateway_issues=len(b['issues']),
                          same_input_first_attempt=pairs, identical_gateway_pcm_and_packet_sizes=same,
                          text_pcm_screen=passed, identical_after_screen=both), sort_keys=True))


if __name__ == '__main__':
    asyncio.run(main())
