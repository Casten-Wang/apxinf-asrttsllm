"""Offline M regression. Run python3 -B tts/extra/check_completion.py.

Apply completion.patch to a disposable copy, replace socket endpoints and the
model runner, execute worker main() and the real robust ordinary / adopted
consumers. No listeners, device, signals, services or GPU.
"""
import ast
import asyncio
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
import uuid

import numpy as np
from check_flow import FakeStream, Splitter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = ROOT / 'apps/M'
GW = 'gateway/session_orchestrator.py'
WORKER = 'workers/qwen3_tts_server.py'
ENV = {**json.loads((ROOT / 'runs/devB/env.json').read_text()), **json.loads((ROOT / 'M.json').read_text())}
FLAG = 'TTS_COMPLETION_V1'
ZERO = b'\0' * 4
A = np.full(65 * 24, .32, np.float32)
B = np.full(140 * 24, -.22, np.float32)
PFX = (A * 32767).astype('<i2').tobytes()
ALL = PFX + (B * 32767).astype('<i2').tobytes()
TAIL = PFX + bytes(180 * 48)


class KVStream(FakeStream):
    async def aiter_lines(self):
        async for line in super().aiter_lines():
            if line == 'data: [DONE]':
                yield 'data: {"usage":{"completion_tokens":1}}'
            yield line


class End(Exception): pass


class WorkerSocket:
    AF_INET = SOCK_STREAM = SOL_SOCKET = SO_REUSEADDR = IPPROTO_TCP = TCP_NODELAY = 0

    def __init__(self, req):
        self.req = req
        self.parts = []
        self.closed = False

    def socket(self, *a): return self
    def bind(self, *a): pass
    def listen(self, *a): pass
    def setsockopt(self, *a): pass
    def settimeout(self, *a): pass
    def close(self): self.closed = True
    def sendall(self, data): self.parts.append(bytes(data))

    def accept(self):
        if self.closed: raise End
        return self, None

    def recv(self, size):
        chunk, self.req = self.req[:9], self.req[9:]
        return chunk


class Runner:
    def __init__(self, case): self.case = case

    def speak_stream(self, text, sink, max_seconds):
        if self.case == 'exception0': raise RuntimeError('before PCM')
        if self.case == 'empty': return {'complete': False}
        if self.case == 'silent':
            sink(np.zeros(700 * 24, np.float32))
            raise AssertionError('worker should stop at 640ms')
        sink(A)
        if self.case == 'exception': raise RuntimeError('after onset')
        if self.case == 'incomplete': return {'complete': False}
        if self.case == 'stall':
            sink(np.zeros(1300 * 24, np.float32))
            raise AssertionError('worker should stop at 1200ms')
        sink(B)
        return {'complete': True}


def worker(src):
    ns = dict(__name__='offline', print=lambda *a, **k: None)
    exec(compile(src, WORKER, 'exec'), ns)

    def synthesize(request, case, enabled, reuse):
        sock = WorkerSocket(request)
        ns.update(socket=sock, load=lambda: Runner(case))
        with patch.dict(os.environ, {FLAG: str(int(enabled)), 'QWEN3_TTS_REUSE_PCM': str(int(reuse))}):
            try: ns['main']()
            except End: pass
        assert sock.closed
        return sock.parts
    return synthesize


class Wire:
    AF_INET = SOCK_STREAM = IPPROTO_TCP = TCP_NODELAY = SHUT_RDWR = 0

    def reset(self, synthesize, cases, enabled, reuse):
        self.synthesize = synthesize
        self.cases = list(cases)
        self.enabled, self.reuse = enabled, reuse
        self.closed = self.inflight = 0
        self.requests, self.responses = [], []

    def socket(self, *a): return self
    def setblocking(self, *a): pass
    def setsockopt(self, *a): pass
    def shutdown(self, *a): pass
    def close(self): self.closed += 1
    def inc(self): self.inflight += 1
    def dec(self): self.inflight -= 1
    async def sock_connect(self, *a): pass

    async def sock_sendall(self, sock, req):
        self.requests.append(json.loads(req))
        self.case = case = self.cases.pop(0)
        parts = self.synthesize(req, case, self.enabled, self.reuse)
        self.responses.append(parts)
        prefix = parts[0]
        self.data = {
            'eof': prefix, 'eof0': b'', 'reset': prefix, 'reset0': b'',
            'short_header': prefix + b'\x12\0', 'short_body': prefix + parts[1][:17] if len(parts)>1 else b'',
            'odd': prefix + struct.pack('<I', 11), 'huge': prefix + struct.pack('<I', 0xfffffff0),
            'short_status': prefix + ZERO + b'Q1', 'bad_status': prefix + ZERO + b'bad!',
            'timeout': prefix + ZERO,
        }.get(case, b''.join(parts))

    async def sock_recv(self, sock, n):
        if not self.data:
            if self.case in ('reset', 'reset0'): raise ConnectionResetError('injected')
            if self.case == 'timeout': raise TimeoutError('injected')
        # Force status and partial headers across reads, including at packet boundaries.
        size = min(n, 1 if len(self.data) <= 12 else min(1631, len(self.data)-8))
        chunk, self.data = self.data[:size], self.data[size:]
        return chunk


def gateway(src, wire):
    tree = ast.parse(src)
    compile(tree, GW, 'exec')
    classes = {n.name:n for n in tree.body if isinstance(n, ast.ClassDef)}
    cls = classes['VoiceSession']
    methods = {'_run_llm_and_tts', '_spec_tts_loop', '_run_adopted_spec', '_edge_prebuffer_pcm',
               '_tts_stream_clause', '_tts_stream_clause_robust', '_tts_pcm_active_ms',
               '_trim_history_copy', '_abort_kv_request', '_kv_request'}
    cls.body = [n for n in cls.body if getattr(n, 'name', None) in methods]
    assert len(cls.body) == len(methods)
    tree.body = ast.parse('from __future__ import annotations').body + [classes['SpecTurn'], cls]
    loop = SimpleNamespace(**vars(asyncio))
    loop.get_running_loop = lambda: wire
    ns = dict(globals(), socket=wire, asyncio=loop, print=lambda *a, **k: None,
              AdaptiveClauseSplitter=Splitter, _norm_text=str, _norm_hash=str,
              SPEC_S1_RUNNING=1, SPEC_S2_READY=2, SPEC_S3_ADOPTED=3)
    exec(compile(tree, GW, 'exec'), ns)
    return ns['VoiceSession'], ns['SpecTurn']


async def turn(classes, wire, mode, count=1):
    Session, Spec = classes
    v = Session()
    clauses = [f'测试{i}。' for i in range(count)]
    original = [{'role':'system', 'content':'初始'}, {'role':'user','content':'问'}, {'role':'assistant','content':'答'}]
    shadow = original + [{'role':'user', 'content':'问题'}]
    audio, events = [], []
    t0 = time.perf_counter()
    async def noop(*a): pass
    def ignore(*a): pass
    async def send_json(p): events.append(p)
    async def send_audio(pcm, sr, epoch, idx):
        assert (sr, epoch) == (24000, 1)
        audio.append((idx, bytes(pcm)))
    def pause():
        v._llm_paused = True
        return True
    def resume(): v._llm_paused = False
    vars(v).update(epoch=1, history=list(original), _llm_paused=False, _llm_stop_only_first=False,
                   _llm_stop_hold_clause=True, llm_stop_path=True, _resume_audio_ms=0,
                   _edge_tts_prebuffer_ms=100, tts_stream_addr=True, tts_stream_sr=24000,
                   _spec_max_clauses=1, _spec_pcm_max_bytes=96000, _spec_turns_adopted=0,
                   _spec_turn=None, _trace=False, _clause_before_delta=True, _client=KVStream(clauses),
                   _gw_llm_temperature=0, _gw_llm_top_k=0, _gw_llm_top_p=1,
                   _gw_llm_repetition_penalty=1, _use_kv=True, _kv_id='test', _kv_turn=3, llm_url='offline',
                   _next_metrics_seq=lambda: 1, _wait_tts_idle=noop, _llm_watchdog_keepalive=noop,
                   _refresh_llm_watchdog=ignore, _pause_llm=pause, _resume_llm=resume,
                   _set_state=noop, _set_state_nowait=ignore, _spec_alive=lambda spec: True,
                   _spec_metric_fields=lambda *a:{}, _tts_inc=wire.inc, _tts_dec=wire.dec,
                   _tts_robust_candidates=lambda c:[c, c[:-1]+'！'], _tts_stream_host='offline', _tts_stream_port=0,
                   send_json=send_json, send_audio=send_audio, _emit_metrics_jsonl=lambda m:setattr(v,'final',m))
    if mode == 'ordinary':
        await v._run_llm_and_tts('问题', 1, t0, 0)
    else:
        spec = Spec(1, '问题', 1, shadow, None, t0)
        spec.kv_request = v._kv_request()
        for c in clauses+[None]: spec.clause_q.put_nowait(c)
        async def adopt(): await v._run_adopted_spec(spec, '问题', 1, t0, 0, 0)
        if mode == 'buffered':
            task = asyncio.create_task(v._spec_tts_loop(spec))
            while not spec.clause_dones:
                if task.done(): raise AssertionError(spec.tts_error_pre)
                await asyncio.sleep(0)
            consumer = asyncio.create_task(adopt())
        else:
            consumer = asyncio.create_task(adopt())
            await spec.adopt_event.wait()
            task = asyncio.create_task(v._spec_tts_loop(spec))
        await task
        assert spec.tts_error_pre is None
        spec.out_q.put_nowait(('llm_done', ''.join(clauses)))
        await consumer
    assert not v._llm_paused and not wire.inflight and wire.closed == len(wire.requests) and not wire.cases
    done = [p for p in events if p['type']=='tts_clause']
    final, = [p for p in events if p['type']=='llm_final']
    assert final['text'] == ''.join(clauses) and final['metrics'] == v.final
    assert v.final['clauses'] == len(done) == count
    assert [p['text'] for p in done] == clauses
    for key, marker in [('tts_tail_cuts_clauses','tail_cut'),('tts_failed_clauses','failed')]:
        assert v.final.get(key,0) == sum(p[marker] for p in done)
    lost = os.environ.get(FLAG)=='1' and any(p['failed'] or p['tail_cut'] for p in done)
    assert bool(v.final.get('history_uncommitted')) == lost
    if lost:
        assert v.history == original and v._kv_id != 'test' and v._kv_turn == 0
    else:
        assert v.history == shadow + [{'role':'assistant','content':final['text']}]
        assert v._kv_id == 'test' and v._kv_turn == 4
    return audio, done


async def run(before, after):
    wire = Wire()
    old, new = (gateway(src[GW], wire) for src in (before, after))
    w0, w1 = (worker(src[WORKER]) for src in (before, after))
    calls, reproduced = 0, 0
    for reuse in (0, 1):
        for case, status in [('ok', b'Q1OK'), ('incomplete', b'Q1NO'), ('exception', b'Q1ER'),
                             ('exception0', b'Q1ER'), ('stall', b'Q1ST'), ('silent', b'Q1ST')]:
            for flag in (0,1):
                for option in (None, False, 'true', 1, True):
                    req = {'text':'测试。','stop_silence_v1':[.01,640,1200]}
                    if option is not None: req['completion_v1'] = option
                    raw = (json.dumps(req)+'\n').encode()
                    ref = w0(raw,case,flag,reuse)
                    parts = w1(raw,case,flag,reuse)
                    assert parts[:-1] == ref[:-1] and ref[-1] == ZERO
                    assert parts[-1] == ZERO + (status if flag and option is True else b'')
        for mode in ('ordinary','live','buffered'):
            async def test(cases, classes=new, synth=w1, client=1, server=1, count=1):
                nonlocal calls
                wire.reset(synth, cases, server, reuse)
                with patch.dict(os.environ, {FLAG:str(client)}):
                    result = await turn(classes, wire, mode, count)
                calls += 1
                assert all(r.get('completion_v1') is (True if client else None) for r in wire.requests)
                return result

            ref, _ = await test(['ok'], old, w0, 0, 0)
            assert b''.join(p for _,p in ref) == ALL
            for cases in (['ok'], ['exception0','ok'], ['empty','ok'], ['eof0','ok'], ['silent','ok']):
                audio, (p,) = await test(cases)
                assert audio == ref and not p['tail_cut'] and not p['failed'] and 'error' not in p
                assert p['attempts']==len(cases) and p['speech_ms']==205
            for case, reason in [('incomplete','worker_incomplete'), ('exception','worker_error'),
                                 ('eof','stream_eof'), ('reset','transport_ConnectionResetError'),
                                 ('short_header','short_header'), ('short_body','short_body'),
                                 ('odd','invalid_frame_length'), ('huge','invalid_frame_length'),
                                 ('short_status','short_status'), ('bad_status','invalid_status'),
                                 ('timeout','transport_TimeoutError'), ('stall','silence_stall')]:
                if case in ('incomplete','exception','eof','reset','short_header','short_body'):
                    old_audio, (orig,) = await test([case],old,w0,0,0)
                    assert not orig['tail_cut'] and not orig['failed'] and old_audio == [(0,PFX)]
                    reproduced += 1
                audio, (p,) = await test([case])
                assert b''.join(pcm for _,pcm in audio) == (TAIL if case=='stall' else PFX), (case,p)
                assert p['attempts']==1 and p['tail_cut'] and not p['failed'] and p['error']==reason, (case,p)
            for case, reason in [('silent','no_speech_onset'), ('empty','worker_incomplete'),
                                 ('exception0','worker_error'), ('eof0','stream_eof'),
                                 ('reset0','transport_ConnectionResetError')]:
                audio, (p,) = await test([case,case])
                assert not audio and p['attempts']==2 and p['failed'] and not p['tail_cut'] and p['error']==reason, (case,p)
                assert len({r['text'] for r in wire.requests})==2
            for classes in (old,new):
                audio, (p,) = await test(['ok'],classes,w1,0,1)
                assert audio == ref and not p['tail_cut'] and wire.responses[-1][-1]==ZERO
            for synth in (w0,w1):
                audio, (p,) = await test(['ok'],new,synth,1,0)
                assert audio == ref and p['tail_cut'] and p['error']=='missing_status' and p['attempts']==1
            for case in ('incomplete','exception','stall','silent'):
                attempts = [case,case] if case=='silent' else [case]
                old_audio, (orig,) = await test(attempts,old,w0,0,0)
                audio, (p,) = await test(attempts,new,w1,0,0)
                assert old_audio==audio and {k:v for k,v in orig.items() if k!='tts_ms'} == {k:v for k,v in p.items() if k!='tts_ms'}
            audio, done = await test(['exception', 'empty','empty','ok'], count=3)
            assert [(p['failed'],p['tail_cut'],p['attempts']) for p in done] == [(False,True,1),(True,False,2),(False,False,1)]
            assert [(idx,len(pcm)) for idx,pcm in audio] == [(0,len(PFX)),(2,len(PFX)),(2,len(ALL)-len(PFX))]
            assert b''.join(pcm for idx,pcm in audio)==PFX+ALL
    print(f'Passed {calls} turns in ordinary/live/buffered with both PCM writers, {reproduced} original false successes reproduced.')
    print('Passed 120 worker protocol comparisons. Healthy PCM byte exact. No audible retries. History and KV verified.')


def main():
    before = {f:(BASE/f).read_text() for f in (GW,WORKER)}
    with tempfile.TemporaryDirectory(dir=HERE) as d:
        root=Path(d)
        for f,src in before.items():
            (root/f).parent.mkdir()
            (root/f).write_text(src)
        res=subprocess.run(['patch','-F','0','-p1','-i',str(HERE/'completion.patch')],cwd=root,capture_output=True,text=True,check=True)
        assert 'offset' not in res.stdout.lower() and 'fuzz' not in res.stdout.lower(), res.stdout
        after = {f:(root/f).read_text() for f in before}
    with patch.dict(os.environ,ENV,clear=True):
        async def check(): await asyncio.wait_for(run(before,after),timeout=30)
        asyncio.run(check())
    assert all((BASE/f).read_text()==src for f,src in before.items())


if __name__=='__main__': main()
