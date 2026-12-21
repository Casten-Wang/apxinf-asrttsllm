"""Offline only. Real generated worker and gateway consumers, in-memory model and wire."""
import ast
import asyncio
from contextlib import redirect_stdout
import io
import inspect
import json
import os
from pathlib import Path
import secrets
import struct
import sys
import unittest
from unittest.mock import patch, AsyncMock, Mock

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / 'apps/Memo41'
EDGE = ROOT / 'apps/Edge28'
sys.path[:0] = [str(APP / 'workers'), str(ROOT / 'tts/extra')]
import check_completion as cc
import memo41 as m
import qwen3_tts_server as worker

ENV = {**cc.ENV, **json.loads((ROOT / 'M41.json').read_text())}
ZERO = bytes(4)
SCOPE = secrets.token_hex(16)


def request(text='复核。', scope=SCOPE, attempt=0, **attrs):
    return dict(text=text, completion_v1=True, stop_silence_v1=[.01, 640., 1200.],
                memo41=dict(scope=scope, attempt=attempt), **attrs)


def samples(ms, level=.22):
    return np.full(ms * 24, level, np.float32)


def gateway(src, wire):
    classes = cc.gateway(src, wire)
    cls = classes[0]
    ns = cls._tts_stream_clause_robust.__globals__
    tree = ast.parse(src)
    body = next(node.body for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'VoiceSession')
    tree.body = [node for node in body if getattr(node, 'name', '') in {'_audio_history_current', '_record_audio_notice', 'close', 'handle_control'}]
    import __future__
    exec(compile(tree, cc.GW, 'exec', flags=__future__.annotations.compiler_flag), ns)
    for node in tree.body:
        setattr(cls, node.name, ns[node.name])
    return classes


def edge_turn():
    # Adapt the older M test driver only. F32 retains a notice on audio failure.
    src = inspect.getsource(cc.turn)
    src = src.replace('await v._run_llm_and_tts', 'v._active_task = asyncio.current_task()\n        await v._run_llm_and_tts')
    src = src.replace('async def adopt(): await', 'async def adopt(): v._active_task = asyncio.current_task(); await')
    src = src.replace("assert bool(v.final.get('history_uncommitted')) == lost",
                      "assert (v.final.get('history_status') == 'user_with_audio_notice') == lost")
    src = src.replace('v.history == original and',
                      "v.history == shadow + [{'role':'assistant', 'content':'【系统状态】语音回复未播全或未确认播完。'}] and")
    ns = dict(vars(cc))
    exec(compile(src, 'offline-turn', 'exec'), ns)
    return ns['turn']


turn = edge_turn()


class Model:
    sample_rate = 24000
    packets = (cc.A, cc.B)
    complete = True
    calls = 0
    case = None

    def speak_stream(self, text, sink, max_seconds):
        self.calls += 1
        if self.case == 'error':
            raise RuntimeError(text + SCOPE)
        if self.case is not None:
            return cc.Runner(self.case).speak_stream(text, sink, max_seconds)
        for packet in self.packets:
            sink(packet)
        return {'complete': self.complete}


class Tests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(__debug__)
        self.assertEqual(Path(m.__file__).resolve(), APP / 'workers/memo41.py')
        self.model = Model()
        self.memo = m.Memo(self.model)
        self.writer = worker.PcmWriter()
        self.log = io.StringIO()
        for ctx in (patch.dict(os.environ, ENV), redirect_stdout(self.log)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)

    def call(self, req=None, fail=None):
        raw = req if isinstance(req, bytes) else (json.dumps(req or request()) + '\n').encode()
        conn = cc.WorkerSocket(raw)
        send = conn.sendall
        def broken(data):
            if len(conn.parts) == fail:
                raise BrokenPipeError
            send(data)
        conn.sendall = broken
        worker.handle(self.model, conn, self.writer, self.memo)
        return conn.parts

    def test_exact_frames_both_writers(self):
        for writer in (self.writer, None):
            self.memo.clear()
            self.writer = writer
            self.model.packets = (cc.A[:137], cc.A[137:], cc.B)
            expected = [struct.pack('<I', 2 * len(a)) + (a * 32767).astype('<i2').tobytes()
                        for a in self.model.packets]
            calls = self.model.calls
            self.assertEqual(self.call(), expected + [ZERO + b'Q1OKM'])
            self.assertEqual(self.call(), expected + [ZERO + b'Q1OKH'])
            self.assertEqual(self.model.calls, calls + 1)
            self.assertEqual(self.memo.size, sum(map(len, expected)))

    def test_exact_request_budget_runner_and_session(self):
        other = secrets.token_hex(16)
        for req, tag in [(request(), 'M'), (request(), 'H'), (request(attempt=1), 'B'),
                         (request(extra=1), 'B'), (request('复核！'), 'M'),
                         (request('复核!'), 'M'), (request('复核。 '), 'B'),
                         (dict(request(), stop_silence_v1=[.011,640.,1200.]), 'M'),
                         (dict(request(), stop_silence_v1=[.01,640,1200]), 'M'),
                         (request(), 'H'), (request(scope=other), 'M'), (request(), 'M')]:
            self.assertEqual(self.call(req)[-1], ZERO + b'Q1OK' + tag.encode())
        with patch.object(worker, 'budget_seconds', return_value=3.21):
            self.assertEqual(self.call()[-1][-1:], b'M')
        self.memo.deadline = 0
        self.assertEqual(self.call()[-1][-1:], b'M')
        self.model = Model()
        self.assertEqual(self.call()[-1][-1:], b'B')
        self.memo = m.Memo(self.model)
        self.assertEqual(self.call()[-1][-1:], b'M')
        self.model.sample_rate = 16000
        self.assertEqual(self.call()[-1][-1:], b'B')

    def test_protocol_and_disable(self):
        self.call()
        self.assertEqual(self.call({'text':'复核。'})[-1], ZERO)
        self.assertFalse(self.memo.items)
        for req in [request(scope='bad'), request(attempt=True), request(attempt=-1),
                    {'text':'复核。','completion_v1':True}]:
            self.assertEqual(self.call(req)[-1], ZERO + b'Q1OK')
            self.assertFalse(self.memo.items)
        for flag in ('TTS_STOP_SILENCE','TTS_CONFIRM_ONSET','TTS_COMPLETION_V1'):
            with patch.dict(os.environ, {flag:'0'}):
                expected = b'' if flag == 'TTS_COMPLETION_V1' else b'Q1OKB'
                self.assertEqual(self.call()[-1], ZERO + expected)
        self.memo = None
        self.assertEqual(self.call()[-1], ZERO + b'Q1OK')

    def test_short_sentence_only(self):
        for text in ['a'*25, '甲。乙。', 'abc!abc', 'hi;hello', 'a\nb', '，。', ' abc']:
            self.assertEqual(self.call(request(text))[-1], ZERO + b'Q1OKB')
        self.assertFalse(self.memo.items)
        for text in ['a'*24, 'a', '测试。']:
            self.assertEqual(self.call(request(text))[-1], ZERO + b'Q1OKM')
            self.assertEqual(self.call(request(text))[-1], ZERO + b'Q1OKH')

    def test_no_anomalies(self):
        for packets, text, accepted in [
            ([], 'a', False), ([samples(250,0)], 'a', False), ([samples(95)], 'a', False),
            ([samples(100)], 'a', True), ([samples(275)], '四个汉字', False),
            ([samples(280)], '四个汉字', True), ([samples(120,1)], 'a', False),
            ([samples(120,-1)], 'a', False), ([samples(120,np.nan),cc.B], 'a', False),
            ([samples(120,np.inf),cc.B], 'a', False), ([samples(6000)], 'a', True),
            ([samples(6005)], 'a', False), ([samples(5)]*129, 'a', False),
            ([samples(5)]*128, 'a', True), ([cc.B[:-1]], 'a', False),
            ([cc.A,samples(300,0),cc.B], 'a', True), ([cc.A,samples(305,0),cc.B], 'a', False),
            ([cc.A,cc.B,samples(600,0)], 'a', False),
            ([samples(5),samples(55,0)]*20, 'a', False)]:
            self.memo.clear()
            self.model.packets = packets
            with np.errstate(invalid='ignore'):
                self.call(request(text))
                self.assertEqual(bool(self.memo.items), accepted)
                self.assertEqual(self.call(request(text))[-1][-1:], b'H' if accepted else b'M')

    def test_no_eos_errors_or_leaked_identifiers(self):
        for case, status in [('incomplete',b'Q1NO'), ('error',b'Q1ER'), ('exception',b'Q1ER'),
                             ('silent',b'Q1ST'), ('stall',b'Q1ST')]:
            self.model.case = case
            self.assertEqual(self.call()[-1], ZERO + status + b'M')
            self.assertFalse(self.memo.items)
        self.model.case = None
        self.model.complete = 'true'
        self.call()
        self.assertFalse(self.memo.items)
        self.model.complete = True
        self.call()
        self.call()
        log = self.log.getvalue()
        self.assertIn('source=hit', log)
        self.assertNotIn('复核', log)
        self.assertNotIn(SCOPE, log)
        self.assertEqual(log.count('source=hit'), 1)
        self.assertTrue(all(isinstance(k, bytes) and len(k)==32 for k in self.memo.items))

    def test_broken_pipe_and_hit_rechecks(self):
        for fail in range(3):
            self.assertEqual(len(self.call(fail=fail)), fail)
            self.assertFalse(self.memo.items)
        base = self.call()
        calls = self.model.calls
        self.assertEqual(self.call(fail=1), base[:1])
        with patch.object(worker.SilenceLimit, 'observe', side_effect=worker.GatewayCut('stall')):
            self.assertEqual(self.call(), base[:1] + [ZERO + b'Q1STH'])
        self.assertEqual(self.model.calls, calls)

    def test_lru_including_staging(self):
        self.model.packets = [samples(200)] * 30
        original = self.memo.reserve
        def reserve(pending):
            original(pending)
            self.assertLessEqual(self.memo.size + pending, 1 << 20)
        self.memo.reserve = reserve
        for text, tag in zip('ABCADAB', b'MMMHMHM'):
            self.assertEqual(self.call(request(text))[-1][-1], tag)
            self.assertEqual(self.memo.size, sum(len(h)+len(p) for _,frames in self.memo.items.values() for h,p in frames))
        self.assertEqual(len(self.memo.items), 3)

    def setup_wire(self):
        self.wire = wire = cc.Wire()
        src = (APP / cc.GW).read_text()
        self.classes = gateway(src, wire)
        cls = self.classes[0]
        ns = cls._tts_stream_clause_robust.__globals__
        ns.update(secrets=secrets)
        tree = ast.parse(src)
        tree.body = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name.startswith('_memo41')]
        exec(compile(tree, cc.GW, 'exec'), ns)
        self.scope = ns['_memo41_scope']
        cls._memo41 = self.scope()
        self.assertRegex(cls._memo41, '^[a-f0-9]{32}$')
        self.assertNotEqual(cls._memo41, self.scope())
        with patch.dict(os.environ, {'TTS_MEMO41':'0'}):
            self.assertIsNone(self.scope())

    def respond(self, req, case, enabled, reuse):
        self.model.case = case
        result = self.call(req)
        if case == 'missing': result[-1] = result[-1][:-1]
        if case == 'invalid': result[-1] = result[-1][:-1] + b'!'
        return result

    def test_gateway_parity_miss_and_hit(self):
        self.setup_wire()
        wire = self.wire
        baseline = gateway((EDGE / cc.GW).read_text(), wire)
        native = cc.worker((EDGE / cc.WORKER).read_text())
        async def run():
            for mode in ('ordinary', 'live', 'buffered'):
                self.memo.clear()
                wire.reset(native, ['ok'], 1, 1)
                pcm, (event,) = await turn(baseline, wire, mode)
                for source in ('miss', 'hit'):
                    wire.reset(self.respond, ['ok'], 1, 1)
                    audio, (done,) = await turn(self.classes, wire, mode)
                    self.assertEqual(audio, pcm)
                    self.assertEqual(done.pop('memo41_sources'), [source])
                    self.assertEqual(done.pop('inference_attempts'), int(source=='miss'))
                    for row in event,done: row.pop('tts_ms',None)
                    self.assertEqual(done,event)
        asyncio.run(run())
        self.assertEqual(self.model.calls, 3)

    def test_gateway_retry_unknown_cut(self):
        self.setup_wire()
        async def run():
            for mode in ('ordinary', 'live', 'buffered'):
                for cases, source, count, error in [
                    (['exception0','ok'], ['miss','bypass'], 2, None),
                    (['incomplete'], ['miss'], 1, 'worker_incomplete'),
                    (['bad_status'], ['unknown'], None, 'invalid_status'),
                    (['missing'], ['unknown'], None, None),
                    (['invalid'], ['unknown'], None, None),
                    (['stall'], ['unknown'], None, 'silence_stall')]:
                    self.memo.clear()
                    self.wire.reset(self.respond, cases, 1, 1)
                    _, (done,) = await turn(self.classes, self.wire, mode)
                    self.assertEqual(done['memo41_sources'], source)
                    self.assertEqual(done['inference_attempts'], count)
                    self.assertEqual(done.get('error'), error)
                    self.assertEqual([r['memo41']['attempt'] for r in self.wire.requests], list(range(len(cases))))
                    if len(cases) > 1: self.assertFalse(self.memo.items)
        asyncio.run(run())

    def test_real_reset_and_close(self):
        self.setup_wire()
        v = self.classes[0]()
        observed = []
        async def cancel(reason):
            observed.append((reason, v._memo41))
        vars(v).update(epoch=0, _cancel_active=cancel, _drop_spec=AsyncMock(), system_prompt='',
                       _reset_vad_buffers=Mock(), _set_state=AsyncMock(), _resume_llm=Mock(),
                       _bg_tasks=set(), _client=AsyncMock())
        old = v._memo41
        self.assertEqual(self.call(request(scope=old))[-1], ZERO+b'Q1OKM')
        asyncio.run(v.handle_control({'type':'reset'}))
        new = v._memo41
        self.assertNotEqual(new,old)
        self.assertEqual(self.call(request(scope=new))[-1], ZERO+b'Q1OKM')
        asyncio.run(v.close())
        self.assertEqual(observed, [('reset',new),('close',None)])
        self.assertIsNone(v._memo41)

    def test_interrupted_hit_does_not_commit_answer(self):
        self.setup_wire()
        async def run():
            for mode in ('ordinary','live','buffered'):
                self.memo.clear()
                self.wire.reset(self.respond, ['ok'], 1, 1)
                await turn(self.classes, self.wire, mode)
                self.wire.reset(self.respond, ['eof'], 1, 1)
                audio, (event,) = await turn(self.classes, self.wire, mode)
                self.assertEqual(self.wire.responses[0][-1], ZERO+b'Q1OKH')
                self.assertEqual(audio, [(0,cc.PFX)])
                self.assertEqual(event['error'], 'stream_eof')
                self.assertTrue(event['tail_cut'])
                self.assertEqual(event['memo41_sources'], ['unknown'])
                self.assertIsNone(event['inference_attempts'])
        asyncio.run(run())

    def test_coalesced_hit_cancel(self):
        self.setup_wire()
        wire = self.wire
        async def full(sock,n):
            result, wire.data = wire.data[:n], wire.data[n:]
            return result
        wire.sock_recv = full
        async def run():
            for action in ('close','reset','cancel'):
                v = self.classes[0]()
                vars(v).update(_tts_stream_host='offline', _tts_stream_port=0, _tts_inc=wire.inc,
                               _tts_dec=wire.dec, _trace=False, _tts_robust_candidates=lambda c:[c])
                self.call(request(scope=v._memo41))
                wire.reset(self.respond, ['ok'], 1, 1)
                meta = {'memo41_sources':['old']}
                stream = v._tts_stream_clause_robust('复核。',1,0,meta)
                self.assertEqual(await stream.__anext__(), cc.PFX)
                self.assertEqual(wire.responses[0][-1], ZERO+b'Q1OKH')
                self.assertFalse(wire.data)
                if action == 'reset':
                    v._memo41 = self.scope()
                    with self.assertRaises(asyncio.CancelledError): await stream.__anext__()
                if action == 'cancel':
                    task = asyncio.create_task(stream.__anext__())
                    asyncio.get_running_loop().call_soon(task.cancel)
                    with self.assertRaises(asyncio.CancelledError): await task
                await stream.aclose()
                self.assertEqual((wire.closed,wire.inflight), (1,0))
                self.assertEqual(meta['memo41_sources'], ['unknown'])
        asyncio.run(run())


if __name__ == '__main__':
    unittest.main(verbosity=2)
