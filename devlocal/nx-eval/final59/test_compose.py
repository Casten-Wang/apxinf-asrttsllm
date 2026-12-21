"""Offline checks for Joint59 (Joint58 + List57). Run: python3 -B final59/test_compose.py.
No listeners, devices, model calls or NX access."""
import asyncio
import ast
import copy
import hashlib
import importlib.util
import itertools
import json
import os
from pathlib import Path
import random
import re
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
EXTRA = ('CLAUSE_SECOND_BANG', 'TTS_LATE_ONSET_RETRY', 'CLAUSE_LIST_LABELS')
TREE = '4a5ad56141ff08f9bd63687ce4854020122b198e62d0e8cf95609b37ba57ea41'
CFG_SHA = 'c831676f38243d428adc4cbc9b00f42c9d8f048b1c0b212bcdf32f21a8ae88a3'
SPLIT_SHA = 'a1be25128b7ac27737ff1730b327a63bd4eec54b59db9f1e9356a06ff32aef41'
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
joint58_splitter = load('joint58_splitter', ROOT / 'apps/Joint58' / c.SPLIT)
list57_splitter = load('list57_splitter', ROOT / 'apps/List57' / c.SPLIT)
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


def stream_run(arm, deltas, on=True, args=(3, 6, 8, 48), **flags):
    env = dict(ENV)
    env['CLAUSE_LIST_LABELS'] = str(int(on))
    env.update({name: str(value) for name, value in flags.items()})
    with patch.dict(os.environ, env, clear=True):
        s = arm(*args)
        out = []
        for i, d in enumerate(deltas, 1):
            out.extend((i, str(x), x.needs_continuation) for x in s.feed(d))
        x = s.flush()
        if x:
            out.append((len(deltas), str(x), x.needs_continuation))
        assert not s.flush()
        return out


def texts(result):
    return [x[1] for x in result]


def clause_texts(arm, deltas, on=True, **flags):
    return texts(stream_run(arm, deltas, on=on, **flags))


def feed(splitter_obj, deltas):
    out = []
    for d in deltas:
        out.extend(splitter_obj.feed(d))
    tail = splitter_obj.flush()
    if tail:
        out.append(tail)
    return [str(clause) for clause in out]


def random_deltas(text, rng, keep=0.45):
    cuts = [0] + [n for n in range(1, len(text)) if rng.random() < keep] + [len(text)]
    return [text[a:b] for a, b in zip(cuts, cuts[1:])]


def norm_ws(text):
    return re.sub(r'\s+', '', text)


S2_T01 = '第一步：明确本周学习目标。\n第二步：按计划执行并记录进度。\n第三步：复习所学内容以巩固记忆。'
S2_T02 = '第一步：收集资料。\n第二步：整理笔记。\n第三步：复习所学内容以巩固记忆。'
S2_T06 = '第一步：收集资料。\n第二步：练习口语。\n第三步：复习所学内容以巩固记忆。'
S2_T11 = '第一步：收集资料。\n第二步：练习口语。\n第三步：复习所学内容以巩固记忆。\n第四步：检查作业。'
OFF_T02 = ['第一步：', '收集资料。\n第二步：', '整理笔记。\n第三步：', '复习所学内容以巩固记忆。']
OFF_T06 = ['第一步：', '收集资料。\n第二步：', '练习口语。\n第三步：', '复习所学内容以巩固记忆。']
ON_T02 = ['第一步：', '收集资料。', '第二步：整理笔记。', '第三步：复习所学内容以巩固记忆。']
ON_T06 = ['第一步：', '收集资料。', '第二步：练习口语。', '第三步：复习所学内容以巩固记忆。']
OFF_T11 = ['第一步：', '收集资料。\n第二步：', '练习口语。\n第三步：', '复习所学内容以巩固记忆。',
           '第四步：检查作业。']
ON_T11 = ['第一步：', '收集资料。', '第二步：练习口语。', '第三步：复习所学内容以巩固记忆。',
          '第四步：检查作业。']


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
        self.assertEqual(c.digest(files[c.SPLIT]), SPLIT_SHA)
        self.assertEqual(c.digest(config), CFG_SHA)
        # Joint58 and List57 are pinned sources and remain untouched.
        self.assertEqual(c.tree_hash(c.snapshot(ROOT / 'apps/Joint58')), c.JOINT58_TREE)
        self.assertEqual(c.digest((ROOT / 'J58.json').read_bytes()), c.JOINT58_CFG)
        self.assertEqual(c.tree_hash(c.snapshot(ROOT / 'apps/List57')), c.LIST57_TREE)
        self.assertEqual(c.digest((ROOT / 'L57.json').read_bytes()), c.LIST57_CFG)
        # Joint59 differs from Joint58 only in the splitter; config adds one flag.
        j58 = c.snapshot(ROOT / 'apps/Joint58')
        self.assertEqual({k for k in files.keys() | j58.keys() if files.get(k) != j58.get(k)},
                         {c.SPLIT})
        self.assertEqual(json.loads(config),
                         dict(json.loads((ROOT / 'J58.json').read_bytes()),
                              APP_VARIANT='Joint59', CLAUSE_LIST_LABELS='1'))
        # List57 differs from Joint54 only in the splitter.
        l57 = c.snapshot(ROOT / 'apps/List57')
        j54 = c.snapshot(ROOT / 'apps/Joint54')
        self.assertEqual({k for k in l57.keys() | j54.keys() if l57.get(k) != j54.get(k)},
                         {c.SPLIT})
        # Splitter union: List57 list rule + Joint58 S47 rule = Joint59.
        self.assertEqual(files[c.SPLIT], c.apply_list(
            j58[c.SPLIT], (ROOT / 'apps/Quote45' / c.SPLIT).read_bytes(), l57[c.SPLIT],
            (ROOT / 'apps/Bang47' / c.SPLIT).read_bytes()))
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
        with patch.object(test_second, 'load', lambda name: original('Joint59' if name == 'Quote45' else name)):
            runpy.run_path(str(ROOT / 'tts/quote45/test_quote.py'))

    def test_hint_and_update_suites(self):
        loader = unittest.defaultTestLoader
        for module in (ht, ut):
            suite = unittest.TestSuite()
            for name in dir(module):
                obj = getattr(module, name)
                if isinstance(obj, type) and issubclass(obj, unittest.TestCase) and obj is not unittest.TestCase:
                    suite.addTests(loader.loadTestsFromTestCase(obj))
            result = unittest.TestResult()
            suite.run(result)
            details = [f'{t}: {tb}' for t, tb in result.failures + result.errors]
            self.assertTrue(result.wasSuccessful(), '\n'.join(details))
            self.assertGreaterEqual(result.testsRun, 10)

    def test_bang_union(self):
        bang = test_second.load('Bang47')
        quote = test_second.load('Quote45')
        base = test_second.load('Edge28')
        l57 = test_second.load('List57')
        j58 = test_second.load('Joint58')
        # Park reply from the recorded archive stream.
        text = '听起来是个，不错的主意！如果天气晴朗，公园散步确实很惬意。'
        with patch.dict(os.environ, CLAUSE_QUOTE_FIRST='1', CLAUSE_SECOND_BANG='1', CLAUSE_LIST_LABELS='0'):
            got = test_second.stream(splitter.AdaptiveClauseSplitter, [text], 6)
        with patch.dict(os.environ, CLAUSE_QUOTE_FIRST='1', CLAUSE_SECOND_BANG='0', CLAUSE_LIST_LABELS='0'):
            ref = test_second.stream(quote, [text], 6)
        self.assertEqual([x[1] for x in got],
                         ['听起来是个，', '不错的主意！', '如果天气晴朗，公园散步确实很惬意。'])
        self.assertEqual(''.join(x[1] for x in got), ''.join(x[1] for x in ref))
        cases = [([text], 6), (list(text), 6),
                 (['好的，', '继续学习吧！有什么需要我帮忙的吗？'], 6), ([S2_T06], 6)]
        # Q/S switches: Joint59 with list off matches standalone arms when list off.
        for ds, val in cases:
            for q, s, arm, label in [('0', '0', base, 'base'), ('1', '0', quote, 'quote'),
                                     ('0', '1', bang, 'bang'), ('1', '1', j58, 'joint58')]:
                with patch.dict(os.environ, CLAUSE_QUOTE_FIRST=q, CLAUSE_SECOND_BANG=s,
                                CLAUSE_LIST_LABELS='0'):
                    self.assertEqual(test_second.stream(splitter.AdaptiveClauseSplitter, ds, val),
                                     test_second.stream(arm, ds, val), label)
        # With S47 off, Q45+List57 behavior equals standalone List57.
        for ds, val in cases:
            with patch.dict(os.environ, CLAUSE_QUOTE_FIRST='1', CLAUSE_SECOND_BANG='0',
                            CLAUSE_LIST_LABELS='1'):
                self.assertEqual(test_second.stream(splitter.AdaptiveClauseSplitter, ds, val),
                                 test_second.stream(l57, ds, val))
        # Replay archived generations: only the two expected bang splits move,
        # with the list switch either off or on.
        for lflag in ('0', '1'):
            changed = []
            for name in ['fitF32', 'cycle32-turns', 'warm17C-common', 'warm17C-hard', 'warm17C-turns']:
                p = ROOT / 'runs' / name / 'voice.jsonl'
                for v in map(json.loads, p.read_text().splitlines()):
                    ds = [e['delta'] for _, e in v['events'] if e['type'] == 'llm_delta']
                    if not ds:
                        continue
                    with patch.dict(os.environ, CLAUSE_QUOTE_FIRST='1', CLAUSE_SECOND_BANG='0',
                                    CLAUSE_LIST_LABELS=lflag):
                        a = test_second.stream(splitter.AdaptiveClauseSplitter, ds, 6)
                    with patch.dict(os.environ, CLAUSE_QUOTE_FIRST='1', CLAUSE_SECOND_BANG='1',
                                    CLAUSE_LIST_LABELS=lflag):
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
                cases = ['silent', 'ok'] + ['ok'] * (len(expected) - 1)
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

    async def test_list_and_bang_switches(self):
        user = '第一步是什么？'
        raw = ut.history('第一步是计算。', '请把第一步改成校验。', user, reply='第一步改成伪造。')
        for lflag, expected in [('0', OFF_T06), ('1', ON_T06)]:
            with self.subTest(list=lflag), patch.dict(os.environ, CLAUSE_LIST_LABELS=lflag):
                v = session(self.mod, self.wire)
                v.history = copy.deepcopy(raw[:-1])
                body, done = await self.ordinary(v, user, list(S2_T06), ['ok'] * len(expected))
                self.assertEqual([e['text'] for e in done], expected)
                self.assertEqual(v.history, raw + [dict(role='assistant', content=S2_T06)])
                self.assertNotIn('伪造', body['messages'][-1]['content'])
                self.assertEqual(norm_ws(''.join(e['text'] for e in done)), norm_ws(S2_T06))
        # S47 switch through the gateway on a recorded early-bang reply.
        row = next(r for r in map(json.loads, (ROOT / 'runs/warm17C-common/voice.jsonl')
                                  .read_text().splitlines()) if r['id'] == 'n04_q_pause350')
        ds = [e['delta'] for _, e in row['events'] if e['type'] == 'llm_delta']
        user = row['asr'][0]
        outputs = {}
        for sflag in ('0', '1'):
            expected = clause_texts(splitter.AdaptiveClauseSplitter, ds, on=False,
                                    CLAUSE_QUOTE_FIRST=1, CLAUSE_SECOND_BANG=sflag)
            with self.subTest(bang=sflag), patch.dict(os.environ, CLAUSE_QUOTE_FIRST='1',
                                                      CLAUSE_LIST_LABELS='0', CLAUSE_SECOND_BANG=sflag):
                v = session(self.mod, self.wire)
                v.history = copy.deepcopy(raw[:-1])
                _, done = await self.ordinary(v, user, ds, ['ok'] * len(expected))
                self.assertEqual([e['text'] for e in done], expected)
            outputs[sflag] = expected
        self.assertNotEqual(outputs['0'], outputs['1'])
        self.assertEqual(''.join(outputs['0']), ''.join(outputs['1']))
        # Joint59 with list off matches Joint58 on every archived turn.
        for line in (ROOT / 'runs/cycle32-turns/voice.jsonl').read_text().splitlines():
            vrow = json.loads(line)
            ds = [e['delta'] for _, e in vrow['events'] if e['type'] == 'llm_delta']
            self.assertEqual(clause_texts(splitter.AdaptiveClauseSplitter, ds, on=False),
                             clause_texts(joint58_splitter.AdaptiveClauseSplitter, ds, on=False))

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
        notes, merges, delayed, list_changes = [], [], [], []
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
            with patch.dict(os.environ, CLAUSE_LIST_LABELS='0'):
                trial58 = test_second.stream(splitter.AdaptiveClauseSplitter, ds, 6)
            trial = test_second.stream(splitter.AdaptiveClauseSplitter, ds, 6)
            self.assertEqual(recorded, [x[1] for x in base])
            # Conservation: exact when the reply has no newline; otherwise
            # newline boundaries are whitespace-normalized away by list cuts.
            self.assertEqual(norm_ws(''.join(recorded)),
                             norm_ws(''.join(x[1] for x in trial)))
            if '\n' not in row['reply']:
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
            if base != trial58:
                if len(base) == len(trial58):
                    self.assertEqual([x[1:] for x in base], [x[1:] for x in trial58])
                    delayed.append((row['id'], base[0][0], trial58[0][0]))
                else:
                    self.assertEqual(base[0][1] + base[1][1], trial58[0][1])
                    self.assertEqual(base[2:], trial58[1:])
                    merges.append(row['id'])
            if trial != trial58:
                list_changes.append(row['id'])
                self.assertIn(row['id'], {'s2_t02', 's2_t06'})
                self.assertEqual([x[1] for x in trial],
                                 {'s2_t02': ON_T02, 's2_t06': ON_T06}[row['id']])
                self.assertEqual(''.join(x[1] for x in trial58).replace('\n', ''),
                                 ''.join(x[1] for x in trial))
            counts[0] += len(base)
            counts[1] += len(trial)
        self.assertEqual(notes, ['s2_t13', 's2_t14'])
        self.assertEqual(merges, ['s2_t03', 's2_t05', 's2_t14'])
        self.assertEqual(delayed, [('s2_t04', 5, 8)])
        self.assertEqual(list_changes, ['s2_t02', 's2_t06'])
        self.assertEqual(counts, [66, 63])
        print('F32 fixed deltas, clauses', counts, 'notes', notes, 'merges', merges,
              'later first cut', delayed, 'list changes', list_changes)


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

    async def test_late_retry_list_clause(self):
        # A clause produced by list splitting still gets the single late retry.
        text = '第二步：练习口语。'
        v = session(self.mod, self.wire)
        cands = v._tts_robust_candidates(text)
        self.assertGreaterEqual(len(cands), 2)
        v, meta, chunks = await self.run_clause(text, ['silent'] * len(cands) + ['ok'])
        self.assertTrue(chunks)
        self.assertFalse(self.wire.cases)
        self.assertEqual((self.wire.inflight, self.wire.closed), (0, len(cands) + 1))
        self.assertTrue(meta.get('late_onset_retry'))
        self.assertEqual(meta['attempts'], len(cands) + 1)
        self.assertFalse(meta['failed'] or meta['tail_cut'])
        self.assertIn('hint42', meta)
        with patch.dict(os.environ, TTS_LATE_ONSET_RETRY='0'):
            v2, meta2, chunks2 = await self.run_clause(text, ['silent'] * len(cands))
        self.assertEqual(chunks2, [])
        self.assertTrue(meta2['failed'])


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
    """Adapter for final56.test_late.Adoption; Joint59 clause_done has 9 fields."""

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
        tl.NEW = load_late_scope('Joint59')
        suite = unittest.TestSuite()
        loader = unittest.defaultTestLoader
        suite.addTests(loader.loadTestsFromTestCase(tl.Adoption))
        suite.addTests(loader.loadTestsFromTestCase(tl.Regression))
        result = unittest.TestResult()
        suite.run(result)
        details = [f'{t}: {tb}' for t, tb in result.failures + result.errors]
        self.assertTrue(result.wasSuccessful(), '\n'.join(details) + f'\nran {result.testsRun}')
        self.assertEqual(result.testsRun, 11)


class ListTests(unittest.TestCase):
    def test_observed_cases(self):
        trial = splitter.AdaptiveClauseSplitter
        j58 = joint58_splitter.AdaptiveClauseSplitter
        l57 = list57_splitter.AdaptiveClauseSplitter
        self.assertEqual(texts(stream_run(trial, [S2_T06], on=False)), OFF_T06)
        self.assertEqual(texts(stream_run(trial, [S2_T02], on=False)), OFF_T02)
        self.assertEqual(texts(stream_run(trial, [S2_T06], on=True)), ON_T06)
        self.assertEqual(texts(stream_run(trial, [S2_T02], on=True)), ON_T02)
        self.assertEqual(texts(stream_run(trial, [S2_T11], on=False)), OFF_T11)
        self.assertEqual(texts(stream_run(trial, [S2_T11], on=True)), ON_T11)
        for text in (S2_T06, S2_T02, S2_T11):
            self.assertEqual(stream_run(trial, [text], on=False),
                             stream_run(j58, [text], on=False))
            self.assertEqual(stream_run(trial, [text], on=True, CLAUSE_SECOND_BANG=0),
                             stream_run(l57, [text], on=True, CLAUSE_SECOND_BANG=0))
        # Long list items already have punctuation >= next_min_chars: unchanged.
        self.assertEqual(stream_run(trial, [S2_T01], on=True),
                         stream_run(trial, [S2_T01], on=False))
        self.assertEqual(texts(stream_run(trial, [S2_T01], on=True)),
                         ['第一步：', '明确本周学习目标。', '第二步：按计划执行并记录进度。',
                          '第三步：复习所学内容以巩固记忆。'])
        self.assertNotIn('练习口语。\n第三步：', texts(stream_run(trial, [S2_T06], on=True)))
        # Verify the s2_t11 fixture is the archived matchB-turns-02 reply.
        archived = [''.join(e['delta'] for _, e in json.loads(line)['events']
                            if e['type'] == 'llm_delta')
                    for line in (ROOT / 'runs/matchB-turns-02/voice.jsonl').read_text().splitlines()
                    if line.strip() and json.loads(line)['id'] == 's2_t11']
        self.assertEqual(archived, [S2_T11])

    def test_fragmentation_invariance(self):
        rng = random.Random(57)
        samples = [
            S2_T01, S2_T02, S2_T06, S2_T11,
            '说明：\n第一步：\n第二步：  准备 材料。\n第三步：开始。',
            '预备：完成。\n第二步：' + ' ' * 6 + '内容。\n第三步：结束。',
            '第一步：共3\n第二步：买2个苹果。\n第三部分：检查作业。',
            '开头。\n第100步：数值15:30与-3.5℃。\n第2条：https://example.org/a。',
            '普通多行。\n\n- 项目一\n- 项目二\n继续。',
            '他说：\n第一次：不是编号。\n第三步是“整理笔记”。\n结束。',
            '第一步：第一行\n第二步：\n第三步：继续。',
        ]
        trial = splitter.AdaptiveClauseSplitter
        for text in samples:
            whole_result = stream_run(trial, [text], on=True)
            whole = texts(whole_result)
            # Joint59 with S47 disabled matches standalone List57 on list inputs.
            self.assertEqual(whole, texts(stream_run(list57_splitter.AdaptiveClauseSplitter, [text],
                                                     on=True, CLAUSE_SECOND_BANG=0)), text)
            variants = [[c for c in text], [text[i:i + 2] for i in range(0, len(text), 2)],
                        [text[i:i + 3] for i in range(0, len(text), 3)],
                        [text[i:i + 7] for i in range(0, len(text), 7)]]
            for _ in range(80):
                variants.append(random_deltas(text, rng))
            for ds in variants:
                got = texts(stream_run(trial, ds, on=True))
                self.assertEqual(got, whole, (text, ds, got, whole))
            # Conservation: exact when no newline at a cut; whitespace-normalized
            # otherwise (existing _clean strips boundary whitespace). URLs invoke
            # the separate URL-notice rewrite by design.
            if 'https://' not in text:
                joined = ''.join(whole)
                self.assertEqual(norm_ws(joined), norm_ws(text), (text, whole))
                if '\n' not in text:
                    self.assertEqual(joined, text)

    def test_no_over_buffering_and_lookahead(self):
        trial = splitter.AdaptiveClauseSplitter
        with patch.dict(os.environ, dict(ENV, CLAUSE_LIST_LABELS='1'), clear=True):
            s = trial(3, 6, 8, 48)
            text = '第一步：收集。\n第二步：' + '很长内容没有标点' * 12 + '。'
            got = feed(s, list(text))
            self.assertEqual(''.join(got).replace('\n', ''), text.replace('\n', ''))
            self.assertLessEqual(max(map(len, got)), 56, got)
            self.assertGreaterEqual(len(got), 3)
        # Degenerate/non-matching labels and excessive spaces use the old path.
        for edge in ['收集资料。\n第' + '一' * 20 + '：内容。\n结束。',
                     '收集资料。\n第二步：' + ' ' * 100 + '内容。\n结束。',
                     '收集资料。\n第二步：\n结束。',
                     '收集资料。\n第二步：。',
                     '收集资料。\n第二步：   ，后续。']:
            old = texts(stream_run(trial, [edge], on=False))
            new = texts(stream_run(trial, [edge], on=True))
            self.assertEqual(new, old, (edge, old, new))
        # Flush emits whatever remains and resets the buffer.
        with patch.dict(os.environ, dict(ENV, CLAUSE_LIST_LABELS='1'), clear=True):
            s = trial(3, 6, 8, 48)
            first = [str(c) for c in s.feed('练习口语。\n第三步：')]
            tail = str(s.flush())
            if tail:
                first.append(tail)
            self.assertTrue(first and not s.buf and not str(s.flush()))
        self.assertEqual(texts(stream_run(trial, [S2_T06], on=True)), ON_T06)

    def test_ordinary_replies_unchanged(self):
        ordinary = [
            '天气怎么样？', '我喜欢吃苹果，价格为3.25元。', '当前时间是15:30，下午再见。',
            '气温大约是-12.5℃，今天很冷。', '请访问https://example.org/abc/123。',
            '回答是“中国近代史”，再给我一个例子。', '第二步是“整理笔记”，第四步是“检查作业”。',
            '他说“再见”', '第一步是“重读”。', '第一次：不是编号列表。',
            '第三步是“复习所学内容以巩固记忆”。', 'Step 1: collect data.\nStep 2: practice.',
            '普通说明：\n1. 第一项\n2. 第二项\n请查看。', '总结：\n- 甲\n- 乙\n完成。',
            '第一步：明确本周学习目标。\n第二步：按计划执行并记录进度。',
            '时间是15:30。\n结论是：继续。', '编号为“ABC-123”，请确认。',
        ]
        trial = splitter.AdaptiveClauseSplitter
        j58 = joint58_splitter.AdaptiveClauseSplitter
        for text in ordinary:
            a58 = stream_run(j58, [text], on=False)
            a = stream_run(trial, [text], on=False)
            b = stream_run(trial, [text], on=True)
            self.assertEqual(a, a58, text)
            self.assertEqual(texts(b), texts(a), text)
            if '第一步：' not in text:
                self.assertEqual(b, a, text)
        # Flag off is byte-for-byte identical to Joint58 on every archived turn;
        # flag on changes only multiline Chinese numbered-list replies.
        checked = changed = files = 0
        changed_ids = []
        for path in sorted((ROOT / 'runs').glob('*/voice.jsonl')):
            rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
            files += 1
            for row in rows:
                ds = [e['delta'] for _, e in row['events'] if e['type'] == 'llm_delta']
                if not ds:
                    continue
                checked += 1
                off_j58 = stream_run(j58, ds, on=False)
                off_trial = stream_run(trial, ds, on=False)
                on_trial = stream_run(trial, ds, on=True)
                self.assertEqual(off_j58, off_trial, (path.parent.name, row['id']))
                if texts(on_trial) != texts(off_trial):
                    changed += 1
                    changed_ids.append((path.parent.name, row['id'], texts(off_trial), texts(on_trial)))
                    self.assertIn('\n第', ''.join(ds), (path.parent.name, row['id']))
                    self.assertEqual(norm_ws(''.join(texts(on_trial))),
                                     norm_ws(''.join(texts(off_trial))),
                                     (path.parent.name, row['id']))
                    self.assertEqual(
                        texts(stream_run(trial, ds, on=True, CLAUSE_SECOND_BANG=0)),
                        texts(stream_run(list57_splitter.AdaptiveClauseSplitter, ds,
                                         on=True, CLAUSE_SECOND_BANG=0)),
                        (path.parent.name, row['id']))
        self.assertGreaterEqual(files, 100)
        self.assertGreaterEqual(checked, 1000)
        self.assertGreater(changed, 0)
        self.assertLessEqual({item[1] for item in changed_ids}, {'s2_t02', 's2_t06', 's2_t11'},
                             changed_ids)
        self.assertTrue({'s2_t02', 's2_t06', 's2_t11'} <= {item[1] for item in changed_ids})
        print('archived files, turns, list-changed:', files, checked, changed)
        for item in changed_ids[:12]:
            print('changed', item[0], item[1], item[3])


if __name__ == '__main__':
    unittest.main()
