"""Offline Ack20 regression using real Python worker, session, prebuffer and Q1 framing."""
import asyncio
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch
import wave

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
APP = ROOT / 'apps/Ack20'
sys.path.insert(0, str(ROOT))
from dialogue.capability.test_capability import fixture, history, load, new

spec = importlib.util.spec_from_file_location('ack_worker', APP / fixture.WORKER)
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)
w.print = lambda *a, **kw: None
Session = load(APP)
Original = load(ROOT / 'apps/Interrupt')
ENV = json.loads((ROOT / 'runs/matchC13-recovery/env.json').read_text())
FLAG = 'TTS_BARGE_ACK_WARM'
TEXT = '好的。'
# The beginning of the second packet is needed to cross the 150 ms prebuffer.
TONE = (.23 * np.sin(np.linspace(0, 2*np.pi*90, 360*24))).astype(np.float32)
PCM = np.concatenate((np.zeros(55*24, np.float32), TONE, np.zeros(65*24, np.float32)))
FRAMES = np.split(PCM, [3840, 7680])


class Runner:
    sample_rate = 24000

    def __init__(self, frames=None, done=True):
        self.calls, self.frames, self.done = [], FRAMES if frames is None else frames, done

    def speak_stream(self, text, sink, max_seconds):
        self.calls.append((text, max_seconds))
        for frame in self.frames:
            if frame is None:
                raise RuntimeError('simulated synthesis failure')
            sink(frame)
        return {'complete': self.done}


def request(ack, **extra):
    return dict({'text': TEXT, 'completion_v1': True, 'stop_silence_v1': [.01, 640, 1200],
                 'barge_ack_v1': ack.identity[0]}, **extra)


def serve(runner, ack, req, writer=None):
    conn = fixture.WorkerSocket((json.dumps(req)+'\n').encode())
    trailer = w.serve_one(runner, conn, writer, ack)
    return trailer, conn.parts


class Wire(fixture.Wire):
    """Pass fragmented bytes to the real decoder, with no network or real synthesis."""
    def __init__(self, runner, ack):
        self.runner, self.ack, self.override = runner, ack, None
        self.enter, self.release = asyncio.Event(), asyncio.Event()
        self.delay = False
        self.reset(None, ['ok']*20, True, True)

    async def sock_sendall(self, sock, req):
        self.requests.append(json.loads(req))
        trailer, parts = serve(self.runner, self.ack, self.requests[-1], w.PcmWriter())
        self.responses.append((trailer, parts))
        self.data = b''.join(parts) + fixture.ZERO + trailer
        if self.override:
            self.data = self.override(self.data, parts, len(self.requests))
        self.case = 'ok'

    async def sock_recv(self, sock, n):
        if self.delay:
            self.enter.set()
            await self.release.wait()
        return await super().sock_recv(sock, n)


class UI(history.UI):
    def __init__(self):
        super().__init__()
        self.trace, self.headers = [], []
        self.clause = asyncio.Event()

    async def send_text(self, msg):
        await super().send_text(msg)
        event = self.events[-1]
        self.trace.append(event.get('state', event['type']))
        if event['type'] == 'tts_clause':
            self.clause.set()

    async def send_bytes(self, packet):
        self.headers.append(struct.unpack('<II', packet[:8]))
        self.trace.append('pcm')
        await super().send_bytes(packet)


def session(wire, cls=Session, **options):
    s = new(cls, **options)
    del s._tts_robust_candidates, s._set_state_nowait, s._set_state
    s.ws = UI()
    s._edge_tts_prebuffer_ms = 150
    s._tts_stream_host = '127.0.0.1'
    s._echo_guard = s._echo_playout = True
    f = cls._tts_stream_clause_robust
    proxy = types.SimpleNamespace(**{**vars(asyncio), 'get_running_loop': lambda: wire})
    rb = types.FunctionType(f.__code__, dict(f.__globals__, socket=wire, asyncio=proxy),
                            f.__name__, f.__defaults__, f.__closure__)
    s._tts_stream_clause_robust = rb.__get__(s)
    return s


async def turn(s, text='暂停。', barge=True):
    s.epoch += 1
    s._active_task = asyncio.current_task()
    await s._run_llm_and_tts(text, s.epoch, time.perf_counter(), 0,
                             barge_ack=s._barge_route(text) if barge else None)


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.voice = Path(tmp.name) / 'ref_ids.i32'
        for name in ('ref_ids.i32', 'codec_pad_bos.bf16', 'ref_codec.bf16', 'prefix.bf16', 'tts_pad.bf16'):
            (self.voice.parent / name).write_bytes(b'fixture')
        env = patch.dict(os.environ, {**ENV, FLAG: '1', 'APXINF_QWEN3TTS_VOICEPACK': tmp.name,
                                      'LLM_PID_FILE': '', 'RUN_DIR': 'offline'}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.runner = Runner()
        self.ack = w.warm_ack(self.runner, w.ack_identity())
        self.assertIsNotNone(self.ack)
        self.wire = Wire(self.runner, self.ack)

    def test_only_two_sources_changed(self):
        def tree(app):
            return {f.relative_to(app).as_posix(): f.read_bytes() for f in app.rglob('*')
                    if f.is_file() and '__pycache__' not in f.parts}
        orig, copy = tree(ROOT / 'apps/Interrupt'), tree(APP)
        self.assertEqual(orig.keys(), copy.keys())
        self.assertEqual({k for k in orig if orig[k] != copy[k]}, {fixture.GW, fixture.WORKER})

    def test_worker_startup_and_disabled(self):
        for flag in (None, '0', '1'):
            if flag is None:
                del os.environ[FLAG]
            else:
                os.environ[FLAG] = flag
            r = Runner()
            conn = fixture.WorkerSocket((json.dumps(request(self.ack))+'\n').encode())
            def bind(*args):
                self.assertEqual(len(r.calls), int(flag == '1'))
            conn.bind = bind
            with patch.object(w, 'socket', conn), patch.object(w, 'load', return_value=r):
                with self.assertRaises(fixture.End):
                    w.main()
            self.assertEqual(conn.parts[-1], fixture.ZERO + (b'Q1AC' if flag == '1' else b'Q1OK'))
            self.assertEqual(r.calls, [(TEXT, 2.8)])

    def test_reuse_immutable_packets_exact(self):
        for writer in (None, w.PcmWriter(1)):
            req = request(self.ack)
            regular = Runner()
            eos, parts = serve(regular, None, req, writer)
            self.assertEqual(eos, b'Q1OK')
            for _ in range(3):
                self.assertEqual(serve(self.runner, self.ack, req, writer), (b'Q1AC', parts))
        self.assertEqual(len(self.runner.calls), 1)
        self.assertTrue(all(type(p) is bytes for p in self.ack.packets))

    def test_refuse_unknown_fields_and_user_text(self):
        req = request(self.ack)
        for update in ({'text': TEXT+' '}, {'text': '用户输入。'}, {'voice': 'new'},
                       {'barge_ack_v1': 'other'}, {'stop_silence_v1': [.01, 900, 1200]},
                       {'completion_v1': False}, {'barge_ack_v1': None}):
            before = len(self.runner.calls)
            result, _ = serve(self.runner, self.ack, {**req, **update})
            self.assertNotEqual(result, b'Q1AC')
            self.assertEqual(len(self.runner.calls), before + 1)
        self.assertEqual(serve(self.runner, self.ack, req)[0], b'Q1AC')

    def test_lifetime_voice_and_settings(self):
        req = request(self.ack)
        for key in (FLAG, 'TTS_COMPLETION_V1', 'TTS_CONFIRM_ONSET', 'TTS_ROBUST_STREAM',
                    'GW_BARGE_REPLY', 'TTS_STOP_SILENCE', 'TTS_STREAM_SR', 'RUN_DIR',
                    'APXINF_QWEN3TTS_VOICEPACK', 'APXINF_TTS_MODEL_DIR', 'QWEN3_TTS_LIB_DIR'):
            with patch.dict(os.environ, {key: '0'}):
                self.assertNotEqual(serve(self.runner, self.ack, req)[0], b'Q1AC')
        self.assertEqual(serve(Runner(), self.ack, req)[0], b'Q1OK')
        with patch.object(self.runner, 'sample_rate', 16000):
            self.assertEqual(serve(self.runner, self.ack, req)[0], b'Q1OK')
        self.voice.write_bytes(b'replaced pack')
        self.assertEqual(serve(self.runner, self.ack, req)[0], b'Q1OK')
        self.assertIsNone(w.warm_ack(self.runner, self.ack.identity))
        self.voice.unlink()
        self.assertIsNone(w.ack_identity())

    def test_voice_pack_extra_eos_and_reload(self):
        eos = self.voice.parent / 'tts_eos.bf16'
        eos.write_bytes(b'newer pack')
        self.assertEqual(serve(self.runner, self.ack, request(self.ack))[0], b'Q1OK')
        replacement = Runner()
        fresh = w.warm_ack(replacement, w.ack_identity())
        self.assertEqual(serve(replacement, fresh, request(fresh))[0], b'Q1AC')
        eos.write_bytes(b'different eos')
        self.assertEqual(serve(replacement, fresh, request(fresh))[0], b'Q1OK')

    def test_invalid_warmup_entirely_bypassed(self):
        for r in (Runner([], True), Runner([None]), Runner([TONE, None]), Runner(done=False),
                  Runner(done=1), Runner([np.zeros(12000)]), Runner([TONE[:-1]]),
                  Runner([TONE, np.zeros(6000)]), Runner([np.zeros(6000), TONE]),
                  Runner([TONE, np.zeros(5000), TONE]), Runner([TONE[:240], np.zeros(8400)]),
                  Runner([TONE]*3), Runner([np.full(12000, np.nan)]), Runner([np.ones(12000)]),
                  Runner([TONE[:480]]*17)):
            ack = w.warm_ack(r, w.ack_identity())
            self.assertIsNone(ack)
            r.frames, r.done = FRAMES, True
            self.assertEqual(serve(r, ack, request(self.ack))[0], b'Q1OK')
            self.assertEqual(len(r.calls), 2)

    def test_write_failure_no_double_prefix(self):
        conn = fixture.WorkerSocket((json.dumps(request(self.ack))+'\n').encode())
        def fail(packet):
            if conn.parts:
                raise ConnectionResetError()
            conn.parts.append(packet)
        conn.sendall = fail
        self.assertEqual(w.serve_one(self.runner, conn, ack=self.ack), b'Q1ER')
        self.assertEqual(conn.parts, [self.ack.packets[0]])
        self.assertEqual(len(self.runner.calls), 1)

    async def test_real_session_repeated_and_ordered(self):
        s = session(self.wire)
        for i, text in enumerate(('暂停。', '不对，等一下。')):
            s.ws = UI()
            await turn(s, text)
            self.assertEqual(s.ws.trace, ['llm_delta', 'speaking', 'pcm', 'metrics', 'pcm',
                                          'tts_clause', 'llm_final', 'idle'])
            self.assertEqual(s.ws.headers, [(s.epoch, 24000)]*2)
            self.assertEqual(len(s.ws.audio[0])//48, 295)
            self.assertEqual(len(b''.join(s.ws.audio))//48, 455)
            self.assertEqual(len(s._echo_pending), 2*(i+1))
            self.assertTrue(s._tts_idle.is_set())
            self.assertEqual(s._tts_inflight, 0)
            self.assertFalse(s._client.calls)
            self.assertEqual(s._kv_turn, 0)
            self.assertEqual([m['content'] for m in s.history[-2:]], [text, TEXT])
            early, clause = [e for e in s.ws.events if e['type'] in ('metrics', 'tts_clause')]
            self.assertNotIn('barge_ack_replayed', early)
            self.assertTrue(clause['barge_ack_replayed'])
            self.assertEqual((clause['attempts'], clause['tail_cut'], clause['failed']), (1, False, False))
            m = s.ws.finals[0]['metrics']
            self.assertEqual(m, s.emitted[-1])
            self.assertTrue(m['barge_ack_replayed'])
            self.assertEqual(m['reply_source'], 'local_barge')
            self.assertFalse(m['llm_generated'])
            self.assertIsNone(m['llm_ttft_ms'])
            self.assertGreater(m['barge_ack_hold_ms'], 0)
            self.assertGreaterEqual(m['ttfa_ms'] + .02, m['tts_first_ms'] + m['tts_prebuffer_ms'])
        self.assertEqual(len(self.runner.calls), 1)

    async def test_disabled_matches_original(self):
        del os.environ[FLAG]
        results = []
        for cls in (Original, Session):
            wire = Wire(Runner(), None)
            s = session(wire, cls)
            await turn(s)
            m = s.ws.finals[0]['metrics']
            self.assertNotIn('barge_ack_replayed', m)
            results.append((wire.requests, wire.responses, s.ws.audio, s.ws.trace, s.history,
                            {k:v for k,v in m.items() if not k.endswith('_ms')}))
        self.assertEqual(*results)

    async def test_no_offer_on_model_or_other_route(self):
        with patch.object(history.tx, 'ANSWER', TEXT):
            for text in ('暂停。', TEXT, '开灯。'):
                s = session(self.wire)
                await turn(s, text, barge=False)
                self.assertIn('text', self.wire.requests[-1])
                self.assertNotIn('barge_ack_v1', self.wire.requests[-1])
                self.assertNotIn('barge_ack_replayed', s.ws.finals[0]['metrics'])
            s = session(self.wire, system_prompt='自定义')
            self.assertIsNone(s._barge_route)
            await turn(s, '暂停。', barge=False)
        self.assertEqual(len(self.runner.calls), 5)
        self.assertFalse(any('barge_ack_v1' in r for r in self.wire.requests))

    async def test_legacy_miss_and_fragmented_status(self):
        self.wire.ack = None
        s = session(self.wire)
        await turn(s)
        self.assertFalse(s.ws.finals[0]['metrics']['barge_ack_replayed'])
        self.assertNotIn('barge_ack_hold_ms', s.ws.finals[0]['metrics'])
        self.assertEqual(b''.join(s.ws.audio), (PCM[25*24:]*32767).astype('<i2').tobytes())
        self.wire.override = lambda data, parts, i: data[:-4]+b'Q1AC'
        await turn(s, '开灯。', barge=False)
        self.assertEqual(s.ws.finals[-1]['metrics']['tts_tail_cuts_clauses'], 1)

    async def test_transport_cuts_and_retry(self):
        for mode in ('before', 'after'):
            wire = Wire(self.runner, self.ack)
            wire.override = lambda data, parts, i: (b'' if mode == 'before' else parts[0]) if i == 1 else data
            s = session(wire)
            await turn(s)
            self.assertIn('barge_ack_v1', wire.requests[0])
            m = s.ws.finals[0]['metrics']
            self.assertFalse(m['barge_ack_replayed'])
            if mode == 'before':
                self.assertEqual(len(wire.requests), 2)
                self.assertNotIn('barge_ack_v1', wire.requests[1])
            else:
                self.assertEqual(len(wire.requests), 1)
                self.assertEqual(s.history[-1], history.NOTICE)
                self.assertEqual(m['tts_tail_cuts_clauses'], 1)
                self.assertEqual(len(s.ws.audio), 1)

    async def test_direct_stream_later_clause_or_unsafe_settings(self):
        s = session(self.wire)
        for idx, meta, host in ((0, {}, '127.0.0.1'), (1, {'_barge_ack': True}, '127.0.0.1'),
                                (0, {'_barge_ack': True}, 'untrusted')):
            s._tts_stream_host = host
            audio = [pcm async for pcm in s._tts_stream_clause(TEXT, s.epoch, idx, meta)]
            self.assertTrue(audio)
            self.assertNotIn('barge_ack_v1', self.wire.requests[-1])
            self.assertNotIn('barge_ack_replayed', meta)

    async def test_stale_during_first_write_no_echo_or_commit(self):
        s = session(self.wire)
        before = list(s.history)
        async def expire(_):
            s.epoch += 1
        s.ws.send_bytes = expire
        with self.assertRaises(ConnectionError):
            await turn(s)
        self.assertEqual(before, s.history)
        self.assertFalse(s._echo_pending or s.ws.finals or s.ws.clause.is_set())
        self.assertTrue(s._tts_idle.is_set())

    async def test_stale_epoch_no_audio(self):
        s = session(self.wire)
        old = list(s.history)
        self.wire.delay = True
        task = asyncio.create_task(turn(s))
        await asyncio.wait_for(self.wire.enter.wait(), 1)
        s.epoch += 1
        self.wire.release.set()
        await asyncio.wait_for(task, 1)
        self.assertFalse(s.ws.audio or s.ws.finals or s.ws.clause.is_set())
        self.assertEqual(s.history, old)
        self.assertTrue(s._tts_idle.is_set())

    async def test_reentrant_barge_during_receive_and_playout(self):
        for phase in ('recv', 'playout'):
            wire = Wire(self.runner, self.ack)
            s = session(wire)
            old = list(s.history)
            wire.delay = phase == 'recv'
            task = asyncio.create_task(turn(s))
            await asyncio.wait_for((wire.enter if wire.delay else s.ws.clause).wait(), 1)
            self.assertEqual(s.state, 'speaking')
            if phase == 'playout':
                self.assertEqual(s._tts_inflight, 0)
                self.assertTrue(s.ws.audio)
                s._is_assistant_echo = lambda f: False
                s.td.process_vad_frame = lambda f: (1.0, True)
                s._speech_frames = s._barge_min_frames - 1
                s._probe_barge = False
                await s._process_frame(np.ones(256, '<i2'))
                self.assertEqual(s._cut_epoch, s.epoch)
            else:
                await s.handle_control({'type':'barge_in'})
                self.assertFalse(s.ws.audio)
            await asyncio.gather(task, return_exceptions=True)
            self.assertTrue(task.cancelled())
            self.assertEqual(s.ws.trace[-2:], ['barge_in', 'listening'])
            self.assertFalse(s.ws.finals)
            self.assertEqual(s.history, old)
            self.assertEqual(s._tts_inflight, 0)
            self.assertTrue(s._tts_idle.is_set())
            wire.delay, s.ws = False, UI()
            await turn(s, '等一下。')
            self.assertTrue(s.ws.finals[0]['metrics']['barge_ack_replayed'])
            self.assertEqual([m['content'] for m in s.history[-2:]], ['等一下。', TEXT])
            self.assertEqual(wire.closed, 2)
        self.assertEqual(len(self.runner.calls), 1)

    async def test_failed_ws_never_commits(self):
        for phase in ('pcm', 'final'):
            s = session(self.wire)
            old = list(s.history)
            if phase == 'pcm':
                async def fail(_): raise RuntimeError('closed')
                s.ws.send_bytes = fail
            else:
                s.ws.fail = True
            with self.assertRaises(ConnectionError):
                await turn(s)
            self.assertEqual(s.history, old)
            self.assertFalse(s.ws.finals)
            self.assertEqual(s._tts_inflight, 0)
            self.assertTrue(s._tts_idle.is_set())

    def test_archive_is_post_gateway_only(self):
        digests = set()
        for name in ('stop', 'cancel', 'wrong_wait'):
            with wave.open(str(ROOT/'runs/matchC13-recovery'/f'recovery_p_{name}_epoch3.wav')) as source:
                self.assertEqual((source.getframerate(), source.getsampwidth(), source.getnchannels()), (24000,2,1))
                raw = source.readframes(source.getnframes())
            self.assertEqual(len(raw), 465*48)
            digests.add(hashlib.sha256(raw).hexdigest())
            audio = np.frombuffer(raw, '<i2')
            self.assertTrue(w.validate_ack(audio))
            act = np.flatnonzero(np.mean((audio.reshape(-1,120)/32768.)**2, axis=1) > .01**2)
            self.assertEqual((len(act)*5, act[0]*5, (92-act[-1])*5), (350,30,65))
        self.assertEqual(len(digests), 1)
        print('C11 post-gateway PCM SHA256', digests.pop())


if __name__ == '__main__':
    unittest.main(verbosity=2)
