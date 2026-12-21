"""Offline checks for Joint58. Run: python3 -B final58/test_compose.py.
No listeners, devices or model calls."""
import asyncio
import ast
import copy
import hashlib
import importlib.util
import itertools
import json
import os
from pathlib import Path
import runpy
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import numpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import compose as c

ROOT, APP = c.ROOT, c.APP
ARCHIVE = ROOT / 'runs/cycle32-turns'
ENV = {**json.loads((ARCHIVE / 'env.json').read_bytes()), **json.loads(c.CFG.read_bytes())}
FLAGS = ('TTS_HINT42', 'GW_UPDATED_STEPS', 'CLAUSE_QUOTE_FIRST')
EXTRA = ('CLAUSE_SECOND_BANG', 'TTS_LATE_ONSET_RETRY')
TREE = '7b5f596deacb63032d302f9aabe59d75e84c236b81c39ce591f4eb0963dcd051'
if not __debug__:
    raise RuntimeError('The original regression suites require assertions')


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hint = load('hint42', APP / c.HINT)
steps = load('user_steps', APP / c.STEPS)
splitter = load('clause_splitter', APP / c.SPLIT)
base_splitter = load('base_splitter', ROOT / 'apps/Edge28' / c.SPLIT)
with patch.object(sys, 'path', [str(ROOT), str(ROOT / 'llm/update42'), *sys.path]), \
        patch.dict(sys.modules, hint42=hint):
    ht = load('hint_suite', ROOT / 'tts/hint42/test_hint42.py')
    ut = load('update_suite', ROOT / 'llm/update42/test_update.py')
    from edge28 import test_second

ut.steps = steps
cc = ht.cc
ht.APP = APP
ht.ENV = ENV
old_gateway = ht.gateway


def gateway(app, wire):
    deps = dict(httpx=Mock(), fastapi=SimpleNamespace(WebSocket=object),
                turn_detector=SimpleNamespace(TurnDetector=object), user_steps=steps,
                hint42=hint, clause_splitter=splitter if app == APP else base_splitter)
    with patch.dict(sys.modules, deps):
        mod = load('offline_session', app / c.GW)
    mod.socket = wire
    mod.asyncio = SimpleNamespace(**vars(asyncio))
    mod.asyncio.get_running_loop = lambda: wire
    mod.print = lambda *args, **kwargs: None
    return mod


joint = gateway(APP, cc.Wire())


def hint_gateway(src, wire):
    classes = old_gateway(src, wire)
    classes[0]._run_llm_and_tts.__globals__['_request_view'] = joint._request_view
    return classes


ht.gateway = hint_gateway


class Replay(cc.KVStream):
    def stream(self, *args, **kwargs):
        self.body = copy.deepcopy(kwargs['json'])
        return self


def session(mod, wire):
    v = mod.VoiceSession(None, SimpleNamespace(hop_size=512), 'offline', 'offline', 'offline')
    v._tts_inc, v._tts_dec = wire.inc, wire.dec
    v._spec_alive = lambda spec: True
    v._active_task = asyncio.current_task()
    v._wait_tts_idle = v._set_state = v.send_audio = AsyncMock()
    v._set_state_nowait = v._resume_llm = v._emit_metrics_jsonl = Mock()
    v._pause_llm = lambda: False
    v.llm_stop_path = ''
    v._kv_id = 'offline'
    return v


class JointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ctx = patch.dict(os.environ, ENV, clear=True)
        ctx.start()
        self.addCleanup(ctx.stop)
        self.wire = cc.Wire()
        self.synth = cc.worker((APP / cc.WORKER).read_text())
        self.mod = gateway(APP, self.wire)

    def test_provenance_and_refusal(self):
        files, config = c.compose()
        c.write_once(APP, c.CFG, files, config)
        self.assertEqual(c.tree_hash(files), TREE)
        with self.assertRaises(ValueError):
            c.write_once(APP, c.CFG, files, config + b' ')
        with self.assertRaises(ValueError):
            c.write_once(APP, c.CFG, {**files, c.GW: b''}, config)
        self.assertIs(ht.h, hint)
        self.assertIs(ut.steps, steps)
        self.assertEqual(Path(ut.probe.steps.__file__).read_bytes(), files[c.STEPS])
        self.assertEqual(self.mod.DEFAULT_SYSTEM_PROMPT, steps.DEFAULT)

    def test_quote_suite(self):
        self.assertEqual(Path.cwd(), ROOT)
        original = test_second.load
        with patch.object(test_second, 'load', lambda name: original('Joint58' if name == 'Quote45' else name)):
            runpy.run_path(str(ROOT / 'tts/quote45/test_quote.py'))

    def test_bang_union(self):
        bang = test_second.load('Bang47')
        quote = test_second.load('Quote45')
        base = test_second.load('Edge28')
        # Park reply from the recorded archive stream.
        text = '听起来是个，不错的主意！如果天气晴朗，公园散步确实很惬意。'
        with patch.dict(os.environ, CLAUSE_QUOTE_FIRST='1', CLAUSE_SECOND_BANG='1'):
            got = test_second.stream(splitter.AdaptiveClauseSplitter, [text], 6)
        with patch.dict(os.environ, CLAUSE_QUOTE_FIRST='1', CLAUSE_SECOND_BANG='0'):
            ref = test_second.stream(quote, [text], 6)
        self.assertEqual([x[1] for x in got],
                         ['听起来是个，', '不错的主意！', '如果天气晴朗，公园散步确实很惬意。'])
        self.assertEqual(''.join(x[1] for x in got), ''.join(x[1] for x in ref))
        # Both off equals F32; each single flag matches its standalone arm.
        for ds, val in [([text], 6), (list(text), 6), (['好的，', '继续学习吧！有什么需要我帮忙的吗？'], 6)]:
            with patch.dict(os.environ, CLAUSE_QUOTE_FIRST='0', CLAUSE_SECOND_BANG='0'):
                self.assertEqual(test_second.stream(splitter.AdaptiveClauseSplitter, ds, val),
                                 test_second.stream(base, ds, val))
            with patch.dict(os.environ, CLAUSE_QUOTE_FIRST='1', CLAUSE_SECOND_BANG='0'):
                self.assertEqual(test_second.stream(splitter.AdaptiveClauseSplitter, ds, val),
                                 test_second.stream(quote, ds, val))
            with patch.dict(os.environ, CLAUSE_QUOTE_FIRST='0', CLAUSE_SECOND_BANG='1'):
                self.assertEqual(test_second.stream(splitter.AdaptiveClauseSplitter, ds, val),
                                 test_second.stream(bang, ds, val))
        # Replay archived generations: only the two expected bang splits move.
        changed = []
        for name in ['fitF32', 'cycle32-turns', 'warm17C-common', 'warm17C-hard', 'warm17C-turns']:
            p = ROOT / 'runs' / name / 'voice.jsonl'
            for v in map(json.loads, p.read_text().splitlines()):
                ds = [e['delta'] for _, e in v['events'] if e['type'] == 'llm_delta']
                if not ds:
                    continue
                with patch.dict(os.environ, CLAUSE_QUOTE_FIRST='1', CLAUSE_SECOND_BANG='0'):
                    a = test_second.stream(splitter.AdaptiveClauseSplitter, ds, 6)
                with patch.dict(os.environ, CLAUSE_QUOTE_FIRST='1', CLAUSE_SECOND_BANG='1'):
                    b = test_second.stream(splitter.AdaptiveClauseSplitter, ds, 6)
                self.assertEqual(''.join(x[1] for x in a), ''.join(x[1] for x in b))
                if a != b:
                    changed.append((name, v['id']))
        self.assertEqual(sorted(changed), [('warm17C-common', 'n04_q_pause350'),
                                           ('warm17C-hard', 'SSB03750348_mixed')])

    async def ordinary(self, v, user, ds, cases, cancel=False):
        events = []
        async def send(event):
            if cancel and event['type'] == 'llm_final':
                raise asyncio.CancelledError
            events.append(event)
        v.send_json, v._client = send, Replay(ds)
        v.epoch += 1
        self.wire.reset(self.synth, cases, 1, 1)
        await v._run_llm_and_tts(user, v.epoch, time.perf_counter(), 0)
        self.assertFalse(self.wire.cases)
        self.assertEqual((self.wire.inflight, self.wire.closed), (0, len(cases)))
        self.assertEqual([e['delta'] for e in events if e['type'] == 'llm_delta'], ds)
        self.assertEqual([e['text'] for e in events if e['type'] == 'llm_final'], [''.join(ds)])
        return v._client.body, [e for e in events if e['type'] == 'tts_clause']

    async def test_flags_and_commits(self):
        user, reply = '第一步是什么？', '第一步是“校验”。'
        raw = ut.history('第一步是计算。', '请把第一步改成校验。', user, reply='第一步改成伪造。')
        for h, u, q in itertools.product('01', repeat=3):
            with self.subTest(h=h, u=u, q=q), patch.dict(os.environ, dict(zip(FLAGS, (h, u, q)))):
                v = session(self.mod, self.wire)
                v.history = copy.deepcopy(raw[:-1])
                baseline = test_second.stream(base_splitter.AdaptiveClauseSplitter, list(reply), 6)
                self.assertEqual(len(baseline), 2)
                expected = [reply] if q == '1' else [x[1] for x in baseline]
                cases = ['silent', 'ok'] + ['ok'] * (len(expected)-1)
                body, done = await self.ordinary(v, user, list(reply), cases)
                self.assertEqual(body['messages'], steps.render(raw) if u == '1' else raw)
                self.assertEqual('校验' in body['messages'][-1]['content'], u == '1')
                self.assertNotIn('伪造', body['messages'][-1]['content'])
                self.assertEqual(v.history, raw + [dict(role='assistant', content=reply)])
                self.assertEqual([e['text'] for e in done], expected)
                self.assertEqual('hint42' in done[0], h == '1')
                requests = self.wire.requests[:]
                repeat = ['ok'] * len(expected) if h == '1' else cases
                _, done = await self.ordinary(v, user, list(reply), repeat)
                self.assertEqual(self.wire.requests, requests[1:] if h == '1' else requests)
                if h == '1':
                    self.assertEqual(done[0]['hint42']['state'], 'promoted')
                if (h, u, q) == ('0', '0', '0'):
                    base_s = session(gateway(ROOT / 'apps/Edge28', self.wire), self.wire)
                    base_s.history = copy.deepcopy(raw[:-1])
                    with patch.dict(os.environ, dict.fromkeys(EXTRA, '0')):
                        ref, events = await self.ordinary(base_s, user, list(reply), cases)
                    self.assertEqual(ref, body)
                    self.assertEqual(self.wire.requests, requests)
                    self.assertEqual([e['text'] for e in events], expected)

    async def test_cancel_and_reset(self):
        v = session(self.mod, self.wire)
        v.history = ut.history('第一步是检查。', '第一步改成打样。', '第一步是什么？')[:-1]
        before = copy.deepcopy(v.history)
        args = (v, '第一步是什么？', list('第一步是“打样”。'), ['silent', 'ok'])
        with self.assertRaises(asyncio.CancelledError):
            await self.ordinary(*args, cancel=True)
        self.assertEqual(v.history, before)
        self.assertFalse(v._hint42.items)
        await self.ordinary(*args)
        previous = v._hint42
        self.assertEqual(len(previous.items), 1)
        v._cancel_active = v._drop_spec = AsyncMock()
        v._reset_vad_buffers = Mock()
        await v.handle_control({'type': 'reset'})
        self.assertFalse(previous.items or v._hint42.items)
        self.assertEqual(v.history, before[:1])
        body, events = await self.ordinary(*args)
        self.assertEqual(body['messages'][-1]['content'], args[1])
        self.assertEqual(events[0]['hint42']['state'], 'cold')

    async def test_f32_archive(self):
        rows = list(map(json.loads, (ARCHIVE / 'voice.jsonl').read_text().splitlines()))
        self.assertEqual(len(rows), 28)
        notes, merges, delayed = [], [], []
        counts = [0, 0]
        group = None
        for row in rows:
            if row['group'] != group:
                group = row['group']
                v = session(self.mod, self.wire)
                shadow = session(self.mod, self.wire)
                previous = []
            self.assertFalse(row['error'] or row['compromised'])
            user, = row['asr']
            ds = [e['delta'] for _, e in row['events'] if e['type'] == 'llm_delta']
            recorded = [e['text'] for _, e in row['events'] if e['type'] == 'tts_clause']
            self.assertEqual(''.join(ds), row['reply'])
            base = test_second.stream(base_splitter.AdaptiveClauseSplitter, ds, 6)
            trial = test_second.stream(splitter.AdaptiveClauseSplitter, ds, 6)
            self.assertEqual(recorded, [x[1] for x in base])
            self.assertEqual(''.join(recorded), ''.join(x[1] for x in trial))
            raw = copy.deepcopy(v.history) + [dict(role='user', content=user)]
            with patch.dict(os.environ, dict.fromkeys(FLAGS + EXTRA, '0')):
                self.assertEqual(test_second.stream(splitter.AdaptiveClauseSplitter, ds, 6), base)
                self.assertIs(self.mod._request_view(raw), raw)
            body, events = await self.ordinary(v, user, ds, ['ok'] * len(trial))
            self.assertEqual([e['text'] for e in events], [x[1] for x in trial])
            self.assertEqual(body['messages'][:-2], previous)
            self.assertEqual(body['messages'], steps.render(raw))
            self.assertEqual(v.history, raw + [dict(role='assistant', content=row['reply'])])
            previous = body['messages']
            shadow._client = Replay(ds)
            spec = self.mod.SpecTurn(1, user, 1, copy.deepcopy(raw), shadow._make_clause_splitter(), time.perf_counter())
            await shadow._spec_llm_loop(spec)
            self.assertIsNone(spec.llm_error_pre)
            self.assertEqual(spec.shadow_history, raw)
            self.assertEqual(shadow._client.body, body)
            self.assertEqual(spec.full_reply, row['reply'])
            self.assertEqual([spec.clause_q.get_nowait() for _ in trial], [x[1] for x in trial])
            self.assertIsNone(spec.clause_q.get_nowait())
            if body['messages'][-1] != raw[-1]:
                notes.append(row['id'])
                self.assertIn('第二步是“练习口语”', body['messages'][-1]['content'])
            if base != trial:
                if len(base) == len(trial):
                    self.assertEqual([x[1:] for x in base], [x[1:] for x in trial])
                    delayed.append((row['id'], base[0][0], trial[0][0]))
                else:
                    self.assertEqual(base[0][1] + base[1][1], trial[0][1])
                    self.assertEqual(base[2:], trial[1:])
                    merges.append(row['id'])
            counts[0] += len(base)
            counts[1] += len(trial)
        self.assertEqual(notes, ['s2_t13', 's2_t14'])
        self.assertEqual(merges, ['s2_t03', 's2_t05', 's2_t14'])
        self.assertEqual(delayed, [('s2_t04', 5, 8)])
        print('F32 fixed deltas, clauses', counts, 'notes', notes, 'merges', merges, 'later first cut', delayed)


class HintLateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ctx = patch.dict(os.environ, ENV, clear=True)
        ctx.start()
        self.addCleanup(ctx.stop)
        self.wire = cc.Wire()
        self.synth = cc.worker((APP / cc.WORKER).read_text())
        self.mod = gateway(APP, self.wire)

    async def run_clause(self, text, cases):
        v = session(self.mod, self.wire)
        v._tts_stream_host = 'offline'
        v._tts_stream_port = 0
        v.epoch = 1
        v._hint42 = hint.create()
        self.wire.reset(self.synth, cases, 1, 1)
        meta = hint.Meta()
        chunks = [p async for p in v._tts_stream_clause_robust(text, 1, 17, meta, owner=None)]
        return v, meta, chunks

    async def test_hint_and_late_retry(self):
        text = '避免长期食用同一种食物，'
        v = session(self.mod, self.wire)
        cands = v._tts_robust_candidates(text)
        self.assertGreaterEqual(len(cands), 2)
        # All normal candidates silent, the single 880 ms retry succeeds.
        v, meta, chunks = await self.run_clause(text, ['silent'] * len(cands) + ['ok'])
        self.assertTrue(chunks)
        self.assertFalse(self.wire.cases)
        self.assertEqual((self.wire.inflight, self.wire.closed), (0, len(cands) + 1))
        self.assertTrue(meta.get('late_onset_retry'))
        self.assertEqual(meta['attempts'], len(cands) + 1)
        self.assertFalse(meta['failed'] or meta['tail_cut'])
        self.assertIn('hint42', meta)
        self.assertFalse(meta['hint42']['proposed'])
        self.assertIsNone(meta.pending)
        self.assertFalse(v._hint42.items)
        # Same fixtures with the late-retry flag off fail after the normal candidates.
        with patch.dict(os.environ, TTS_LATE_ONSET_RETRY='0'):
            v2, meta2, chunks2 = await self.run_clause(text, ['silent'] * len(cands))
        self.assertEqual(chunks2, [])
        self.assertTrue(meta2['failed'])
        self.assertNotIn('late_onset_retry', meta2)
        self.assertFalse(v2._hint42.items)


def load_late_scope(version):
    src = (ROOT / 'apps' / version / 'gateway/session_orchestrator.py').read_text()
    tree = ast.parse(src)
    sess = next(n for n in tree.body if getattr(n, 'name', '') == 'VoiceSession')
    sess.body = [n for n in sess.body
                 if getattr(n, 'name', '').startswith('_tts_')
                 or getattr(n, 'name', '') in ('_spec_alive', '_spec_tts_loop', '_run_adopted_spec',
                                               '_make_clause_splitter')]
    adopt = next(n for n in sess.body if n.name == '_run_adopted_spec')
    end, = [i for i, x in enumerate(adopt.body) if ast.get_source_segment(src, x) == 'spec.adopt_event.set()']
    adopt.body = adopt.body[:end + 1]
    tree.body = ast.parse(
        'from __future__ import annotations\n'
        + src[src.index('SPEC_S0_LISTEN ='):src.index('class VoiceSession:')]
    ).body + [sess]
    from final46.breakfast import test_replay as r
    scope = dict(r.scope, hashlib=hashlib, asyncio=asyncio, hint42=hint)
    exec(compile(tree, version, 'exec'), scope)
    return scope


class JointAdoption:
    """Adapter for final56.test_late.Adoption; Joint58 clause_done has 9 fields."""

    @staticmethod
    def install(tl):
        from final46.breakfast import test_replay as r

        async def simulate(self, scope, fixtures, change='', idx=1):
            async def idle():
                pass
            s = scope['VoiceSession']()
            spec = scope['SpecTurn'](1, '早餐', 0, [], None, 0)
            vars(s).update(_spec_turn=spec, epoch=0, _trace=False, _spec_max_clauses=20,
                           _spec_pcm_max_bytes=999999, _llm_stop_hold_clause=False,
                           tts_stream_addr='offline', tts_stream_sr=24000,
                           _tts_stream_host='offline', _tts_stream_port=0, _tts_inc=None,
                           _tts_dec=None, _wait_tts_idle=idle, _next_metrics_seq=lambda: 1)
            if change != 'shadow':
                s.epoch = 1
                await s._run_adopted_spec(spec, '早餐', 1, 0, 0, 0)
                self.assertTrue(spec.adopt_event.is_set() and spec.live and spec.epoch == 0)
            class Wire(r.Wire):
                def close(self):
                    super().close()
                    if self.closed != idx + 4:
                        return
                    if change == 'replace':
                        s._spec_turn = object()
                    if change == 'discard':
                        spec.state = 'S4'
                    if change == 'interrupt':
                        s.epoch += 1
                    if change == 'child':
                        spec.tts_task = None
                    if change == 'cancel':
                        asyncio.current_task().cancel()
            wire = Wire([r.TONE] * idx + fixtures)
            for clause in ['好。'] * idx + [r.TEXT, None]:
                spec.clause_q.put_nowait(clause)
            proxy = SimpleNamespace(**dict(vars(asyncio), get_running_loop=lambda: wire))
            with patch.dict(scope, socket=wire, asyncio=proxy):
                task = spec.tts_task = asyncio.create_task(s._spec_tts_loop(spec))
                if change == 'cancel':
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                else:
                    await task
            self.assertEqual(wire.closed, len(wire.sent))
            self.assertIsNone(spec.tts_error_pre)
            events = []
            while not spec.out_q.empty():
                events.append(spec.out_q.get_nowait())
            for ev in events:
                if ev[0] == 'tts_error':
                    raise ev[1]
                if ev[0] == 'clause_done':
                    json.dumps(ev)
            pcm = b''.join(e[1] for e in events if e[0] == 'pcm' and e[2] == idx)
            dones = [e[7] if len(e) > 7 else e[-1]
                     for e in events if e[0] == 'clause_done' and e[1] == idx]
            return wire.sent[idx:], pcm, dones

        tl.Adoption.simulate = simulate


class LateJointTests(unittest.TestCase):
    def test_late_suite(self):
        from final56 import test_late as tl
        JointAdoption.install(tl)
        tl.NEW = load_late_scope('Joint58')
        suite = unittest.TestSuite()
        loader = unittest.defaultTestLoader
        suite.addTests(loader.loadTestsFromTestCase(tl.Adoption))
        suite.addTests(loader.loadTestsFromTestCase(tl.Regression))
        result = unittest.TestResult()
        suite.run(result)
        details = [f'{t}: {tb}' for t, tb in result.failures + result.errors]
        self.assertTrue(result.wasSuccessful(), '\n'.join(details) + f'\nran {result.testsRun}')
        self.assertEqual(result.testsRun, 11)


if __name__ == '__main__':
    unittest.main()
