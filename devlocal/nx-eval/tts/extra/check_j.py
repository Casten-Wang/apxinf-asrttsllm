"""Offline J regression checks with real gateway methods and a fake worker transport."""
import ast
import asyncio
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
import check_flow as flow

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
J = ROOT / 'apps/J/gateway'
BASE_ENV = json.loads((ROOT / 'runs/devB/env.json').read_text())
J_ENV = {**BASE_ENV, **json.loads((ROOT / 'J.json').read_text())}


def split(source, deltas, verify=False):
    ns = {}
    exec(compile(source, 'clause_splitter', 'exec'), ns)
    splitter = ns['AdaptiveClauseSplitter'](first_min_chars=3, first_max_chars=7,
                                            next_min_chars=8, next_max_chars=48)
    chunks = []
    invalid = 0
    for delta in deltas:
        chunks.extend(splitter.feed(delta))
        if any(b > len(splitter.buf) for b in splitter.boundaries): invalid += 1
    tail = splitter.flush()
    if tail: chunks.append(tail)
    if verify:
        assert invalid == 0 and not splitter.boundaries
    return [(str(c), c.needs_continuation) for c in chunks], invalid


def boundaries(before, after):
    # 3 chars flushed. Then 46 chars and a 4-char token crossing the 48-char cap.
    deltas = ['好的，'] + ['春风'] * 23 + ['实时天气', '很好。']
    old, invalid = split(before, deltas)
    new, _ = split(after, deltas, True)
    assert invalid and len(old[1][0]) == 47 and new[1] == ('春风' * 23, True)
    assert ''.join(text for text, _ in new) == ''.join(deltas)
    for tail in ('。', '？”', '。。。', '！', '……'):
        deltas = ['请把客厅灯关掉', tail]
        assert len(split(before, deltas)[0]) == 2
        assert split(after, deltas, True)[0] == [('请把客厅灯关掉', True)]
    for tail in ('3.14。', 'A。', '好。', '室温 -3.5 度。', '🤔'):
        assert split(after, ['请把客厅灯关掉', tail], True)[0][-1][0] == tail
    count = skew = 0
    for line in (ROOT / 'runs/devB/voice.jsonl').read_text().splitlines():
        row = json.loads(line)
        for epoch in sorted(set(t[1] for t in row['timeline'])):
            deltas = [e['delta'] for _, e in row['events'] if e.get('epoch') == epoch and e['type'] == 'llm_delta']
            old, invalid = split(before, deltas)
            new, _ = split(after, deltas, True)
            assert old == new, (row['id'], old, new)
            skew += int(invalid > 0)
            count += 1
    print(f'J replay of devB deltas: offsets out of range in {skew}/{count} original epochs, 0 patched. Historical splits unchanged.')


class Clock:
    now = 100.0
    def perf_counter(self): return self.now


async def timing(source, mode, threshold):
    # Reuse the H fixture for J with deterministic worker arrival times.
    clock = Clock()
    with patch.object(flow, 'time', clock):
        spec, session = flow.methods(source)
        class Timed(session):
            @property
            def _tts_stream_clause(self):
                async def generate(*args, **kwargs):
                    async for pkt in vars(self)['_tts_stream_clause'](*args, **kwargs):
                        await asyncio.sleep(0)  # let the adopted consumer read each packet
                        clock.now += 0.165
                        yield pkt
                return generate
        _, metrics, _, _ = await flow.replay((spec, Timed), mode, [[65, 240]], threshold)
        return metrics[0]


async def compare_flow(before, after):
    old, new = flow.methods(before), flow.methods(after)
    total = 0
    for mode in ('ordinary', 'live', 'buffered'):
        for threshold in (0, 100):
            a = await timing(before, mode, threshold)
            b = await timing(after, mode, threshold)
            held = threshold and mode != 'buffered'
            assert a['tts_first_ms'] == (330 if threshold and mode == 'ordinary' else 165)
            assert b['tts_first_ms'] == 165 and b['tts_prebuffer_ms'] == (165 if held else 0), (mode, a, b)
            assert a['ttfa_ms'] == b['ttfa_ms'] == (330 if held or mode == 'buffered' else 165)
            for rows in ([[65]], [[65], [150]], [[], [65, 240], [65, 240]], [[], [], [65]],
                         [[], []], [[150, 240], [65, 240]], [[65, 35, 25], [65]]):
                ref = await flow.replay(old, mode, rows, threshold)
                result = await flow.replay(new, mode, rows, threshold)
                assert ref[0] == result[0] == flow.expected(rows, threshold)
                assert ref[2] == result[2]
                total += 1
    print(f'Passed {total} packet/resume cases + 6 clock checks. Ordinary 165+165ms and adopted 165+165ms. TTFA unchanged.')


class FakeWire:
    """Provide only in-memory framed reads, never create a socket."""
    AF_INET = SOCK_STREAM = IPPROTO_TCP = TCP_NODELAY = SHUT_RDWR = 0
    def __init__(self, attempts):
        self.attempts = iter(attempts)
        self.sent = []
        self.closed = 0
        self.inflight = 0
    def socket(self, *args):
        self.body = b''.join(struct.pack('<I', len(data)) + data for data in next(self.attempts)) + b'\0' * 4
        return self
    def setblocking(self, *args): pass
    def setsockopt(self, *args): pass
    def shutdown(self, *args): pass
    def close(self): self.closed += 1
    def inc(self): self.inflight += 1
    def dec(self): self.inflight -= 1
    async def sock_connect(self, *args): pass
    async def sock_sendall(self, sock, req): self.sent.append(json.loads(req))
    async def sock_recv(self, sock, n):
        chunk, self.body = self.body[:4001], self.body[4001:]
        return chunk


def session_type(source, wire):
    tree = ast.parse(source)
    session = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'VoiceSession')
    session.body = [n for n in session.body if getattr(n, 'name', '') in ('_tts_stream_clause', '_tts_stream_clause_robust')]
    tree.body = ast.parse('from __future__ import annotations').body + [session]
    loop = SimpleNamespace(get_running_loop=lambda: wire, wait_for=asyncio.wait_for, CancelledError=asyncio.CancelledError)
    env = dict(globals(), socket=wire, asyncio=loop, time=Clock(), print=lambda *args, **kw: None)
    exec(compile(tree, 'gateway', 'exec'), env)
    v = env['VoiceSession']()
    vars(v).update(_trace=False, _tts_stream_host='offline', _tts_stream_port=0, tts_stream_sr=24000,
                   _tts_inc=wire.inc, _tts_dec=wire.dec, _tts_robust_candidates=lambda text: ['甲。', '甲！'])
    return v


async def wire_check(source, attempts, close_early=False):
    wire = FakeWire(attempts)
    v = session_type(source, wire)
    meta = {}
    gen = v._tts_stream_clause('甲。', 1, 0, meta)
    packets = []
    async for packet in gen:
        packets.append(packet)
        if close_early: break
    await gen.aclose()
    return packets, meta, len(wire.sent), wire.closed, wire.inflight


async def transport(before, after):
    tone = b'\x00\x08' * (65*24)
    quiet = lambda ms: bytes(ms*48)
    args = [[tone, tone]]
    a = await wire_check(before, args, True)
    b = await wire_check(after, args, True)
    assert a[3:] == (0, 1) and b[3:] == (1, 0), (a[3:], b[3:])
    assert a[0] == b[0] == [tone]
    for code in ('B', 'D', 'J', 'patched'):
        src = after if code == 'patched' else (ROOT / 'apps' / code / 'gateway/session_orchestrator.py').read_text()
        env = dict(BASE_ENV)
        if code in ('D', 'J', 'patched'):
            env.update(json.loads((ROOT / ('D.json' if code == 'D' else 'J.json')).read_text()))
        with patch.dict(os.environ, env, clear=True):
            ok = await wire_check(src, [[quiet(960)], [tone]])
            assert ok[0] == [tone] and ok[2:] == (2, 2, 0) and not ok[1]['failed']
            fail = await wire_check(src, [[quiet(960)], [quiet(960)]])
            assert not fail[0] and fail[1]['failed'] and fail[2:] == (2, 2, 0)
            tail = await wire_check(src, [[tone, quiet(1200), tone], [tone]])
            assert tail[1]['tail_cut'] and tail[2:] == (1, 1, 0)
            assert b''.join(tail[0]) == tone + (b'' if code == 'B' else quiet(180))
    print('B/D/J/patched no-onset retry, exhaustion & post-onset stall passed. J inflight immediately after close 1 -> 0.')
    fixed = json.loads((ROOT / 'runs/ttsB/results.json').read_text())
    for row in fixed['rows']:
        pcm = (ROOT / 'runs/ttsB/pcm' / f"{row['key']}_{row['round']}.pcm").read_bytes()
        i = 0
        packets = []
        for n in row['packet_samples']:
            packets.append(pcm[i:i + 2*n]); i += 2*n
        assert i == len(pcm)
        a = await wire_check(before, [packets])
        b = await wire_check(after, [packets])
        assert a == b and a[2:] == (1, 1, 0) and not a[1]['tail_cut']
        if row['key'] == 'med':
            x = np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768
            hits = lambda samples: np.flatnonzero(np.sqrt((x.reshape(-1, samples)**2).mean(axis=1)) > .01) * (samples//24)
            assert list(hits(120)[:2]) == [115, 460] and hits(240)[0] == 460
    print(f"All {len(fixed['rows'])} ttsB packet replays byte-identical through J and patched gateway. med 5ms hits 115/460ms, 10ms first 460ms.")


async def main():
    gateway, splitter = 'session_orchestrator.py', 'clause_splitter.py'
    before = {f: (J / f).read_text() for f in (gateway, splitter)}
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        root = Path(tmp) / 'gateway'; root.mkdir()
        for f, source in before.items(): (root / f).write_text(source)
        for name in ('stream.patch', 'boundary.patch'):
            subprocess.run(['patch', '-F', '0', '-p1', '-i', str(HERE / name)], cwd=tmp, check=True)
        after = {f: (root / f).read_text() for f in before}
    with patch.dict(os.environ, J_ENV, clear=True):
        boundaries(before[splitter], after[splitter])
        await compare_flow(before[gateway], after[gateway])
        await transport(before[gateway], after[gateway])
    assert all((J / f).read_text() == src for f, src in before.items())


if __name__ == '__main__':
    asyncio.run(asyncio.wait_for(main(), timeout=20))
