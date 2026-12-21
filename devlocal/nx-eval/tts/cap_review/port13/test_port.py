"""C11 protocol and lifecycle tests. Only Unix socket pairs and recorded/mock PCM."""
import asyncio
import hashlib
import json
import os
import sys
import types
import time
import unittest
from unittest.mock import patch

from port import BASE, FB, FLAG, ROOT, g, load, staged, v2

sys.path.insert(0, str(ROOT))
from dialogue.capability.test_capability import fixture, new, history, load as load_session

CFG = json.loads((ROOT/'C11.json').read_text())
ENV = {**fixture.ENV, **CFG, 'APXINF_TTS_ZH_ONSET': '0', FLAG: '1', 'LLM_PID_FILE': ''}
if ENV['TTS_ROBUST_STREAM'] != '1' or ENV['TTS_CONFIRM_ONSET'] != '1' or ENV['TTS_RETRY_ABORT_MS'] != '640':
    raise ValueError('expected C11 robust 640 ms configuration')


def harness(app, raw=False):
    # The old protocol test reads its base and candidate via generate. Supply
    # the original C11 tree and the ACTUAL staged texts, never edit a test.
    def endpoint(name):
        def read(src):
            if src != (BASE/name).read_text():
                raise ValueError('unexpected base')
            if raw:
                return (v2.gateway if name == g.GW else v2.worker)(src)
            return (app/name).read_text()
        return read
    both = types.SimpleNamespace(W=BASE, ROOT=ROOT, GW=g.GW, WORKER=g.WORKER,
                                 gateway=endpoint(g.GW), worker=endpoint(g.WORKER))
    with patch.dict(sys.modules, generate=both):
        return load(FB/'test_fallback.py', 'protocol_on_interrupt')


class C11(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env = patch.dict(os.environ, ENV, clear=True)
        env.start()
        self.addCleanup(env.stop)

    async def test_w23_transform_is_unreachable(self):
        raw = harness(app, raw=True)
        wire = raw.Wire(raw.Runner([[Q], [t.A]]))
        data, meta = await wire.run()
        self.assertEqual(data, t.pcm(t.A))
        self.assertEqual([r[:2] for r in wire.runner.calls], [(t.TEXT, {}), (t.ALT, {})])
        self.assertNotIn('onset_retry_v1', meta)

    async def test_confirmation_restart(self):
        for fragmented in (False, True):
            for reuse in (False, True):
                wire = t.Wire(t.Runner([[Q[:1301], Q[1301:]], [t.B[:120], t.B[120:480], t.B[480:]]]),
                              fragment=fragmented, reuse=reuse)
                data, meta = await wire.run()
                self.assertEqual(data, t.pcm(t.B))
                self.assertEqual(wire.responses, [(b'Q1OK', 2)])
                self.assertEqual(meta['attempts'], 2)
                self.assertTrue(meta['onset_retry_v1'])
                self.assertEqual(len(wire.sent), 1)
                self.assertEqual([r[:2] for r in wire.runner.calls], [(t.TEXT, {}), (t.TEXT, {'onset_retry_v1': True})])

    async def test_short_impulses_and_partial_packets(self):
        for frames in ([t.A[:120], Q], [t.A[:360], Q], [Q[:-120]],
                       [t.np.concatenate((Q,t.A))], [t.np.append(Q,0.0)]):
            wire = t.Wire(t.Runner([frames, [t.B]]))
            data, meta = await wire.run()
            self.assertEqual(data, t.pcm(t.B))
            self.assertNotIn('onset_retry_v1', meta)
            self.assertEqual([r[:2] for r in wire.runner.calls], [(t.TEXT, {}), (t.ALT, {})])
        wire = t.Wire(t.Runner([[Q], [t.B[:360]], [t.A]]))
        data, meta = await wire.run()
        self.assertEqual(data, t.pcm(t.A))
        self.assertEqual(meta['attempts'], 3)
        self.assertEqual([bool(r[1]) for r in wire.runner.calls], [False, True, False])

    async def test_first_only_and_allowlist(self):
        for idx, ms in ((0,635), (0,639), (0,640), (0,641), (0,645), (0,900), (1,640), (2,640)):
            with patch.dict(os.environ,TTS_RETRY_ABORT_MS=str(ms)):
                wire = t.Wire(t.Runner([[t.Q],[t.B]]))
                data, meta = await wire.run(idx=idx)
                self.assertEqual(data, t.pcm(t.B))
                allow = idx == 0 and ms in (640,900)
                self.assertEqual(bool(meta.get('onset_retry_v1')),allow)
                self.assertEqual(bool(wire.sent[0].get('onset_offer_v1')),allow)
                self.assertEqual(bool(wire.runner.calls[-1][1]),allow)
        with patch.dict(os.environ, APXINF_TTS_ZH_ONSET='1'):
            worker = t.worker()
            with self.assertRaisesRegex(ValueError, 'global onset ablation'):
                worker.main()
            wire = t.Wire(t.Runner([[Q],[t.A]]))
            await wire.run()
            self.assertNotIn('onset_offer_v1', wire.sent[0])

    async def test_expire_before_or_after_ack(self):
        for phase in ('initial', 'connect', 'ack', 'pcm', 'cancel_pcm'):
            current = phase != 'initial'
            outer = asyncio.current_task()
            class Wire(t.Wire):
                async def sock_connect(self, *args):
                    nonlocal current
                    if phase == 'connect': current = False
                async def sock_recv(self, *args):
                    nonlocal current
                    chunk = await super().sock_recv(*args)
                    if phase == 'ack' and b'Q1NS' in chunk: current = False
                    if len(self.runner.calls) == 2:
                        if phase == 'pcm': current = False
                        if phase == 'cancel_pcm': outer.cancel()
                    return chunk
            wire = Wire(t.Runner([[Q], [t.A]]))
            if phase == 'cancel_pcm':
                with self.assertRaises(asyncio.CancelledError):
                    await wire.run(alive=lambda: current)
            else:
                data, meta = await wire.run(alive=lambda: current)
                self.assertEqual(data, b'')
                self.assertTrue(meta['failed'])
            self.assertEqual(len(wire.runner.calls), {'initial':0,'connect':0,'ack':1}.get(phase,2))
            self.assertEqual(wire.inflight,0)

    async def test_disabled_wire_equivalence(self):
        async def replay(scripts, original):
            wire = t.Wire(t.Runner(scripts), legacy=original)
            result = await wire.run(original=original,skip_guard=True)
            return result, wire.sent, wire.runner.calls, sorted(wire.responses)
        for flag in (None, '0'):
            if flag is None: os.environ.pop(FLAG, None)
            else: os.environ[FLAG] = flag
            for frames in ([t.A], [t.A,None], [t.A,RuntimeError()], [t.A,t.np.zeros(28800)],
                           [Q], [t.A[:120],Q], [Q[:-120]], [], [RuntimeError()], [Q[:120],t.A]):
                scripts = [frames, [t.B]]
                self.assertEqual(await replay(scripts, True), await replay(scripts, False))

    async def test_recorded_640(self):
        for arm in ('langA', 'langB', 'langT23'):
            root = ROOT/'runs'/arm
            manifest = json.loads((root/'results.json').read_text())
            eligible = []
            for row in manifest['rows']:
                key = row['key']
                raw = (root/'pcm'/f'{key}_0.pcm').read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(),row['sha256'])
                samples = t.np.frombuffer(raw,dtype='<i2')
                frames = t.np.split(samples.astype(t.np.float32)/32767,t.np.cumsum(row['packet_samples'])[:-1])
                self.assertEqual(b''.join(map(t.pcm,frames)),raw)
                args = {'candidates':(manifest['texts'][key],)}
                with patch.dict(os.environ, {FLAG:'0'}):
                    base = t.Wire(t.Runner([frames]),legacy=True)
                    off = t.Wire(t.Runner([frames]))
                    original = await base.run(original=True,skip_guard=True,**args)
                    self.assertEqual(await off.run(skip_guard=True,**args),original)
                    self.assertEqual(off.sent,base.sent)
                on = t.Wire(t.Runner([frames,[t.B]]))
                result = await on.run(**args)
                if result[1].get('onset_retry_v1'):
                    eligible.append(key)
                    self.assertEqual(result[0],t.pcm(t.B))
                    self.assertEqual(len(on.sent),1)
                else:
                    self.assertEqual(result,original)
            print('640 ms',arm,'eligible',eligible)
            self.assertEqual(eligible,['retry','story','fruit','polyphone','rhetorical'])


    async def test_c11_forwarded_pause_on_stall(self):
        # W's original Protocol assumes held silence. C11 forwards up to 180 ms.
        for retry in (False,True):
            scripts = ([[Q]] if retry else []) + [[t.A,t.np.zeros(28800)]]
            wire = t.Wire(t.Runner(scripts))
            data,meta = await wire.run()
            self.assertEqual(data,t.pcm(t.A) + bytes(180 * 48))
            self.assertTrue(meta['tail_cut'])
            self.assertEqual(meta['error'],'silence_stall')
            self.assertEqual(len(wire.runner.calls),1 + retry)
            self.assertEqual(bool(meta.get('onset_retry_v1')),retry)
        with patch.dict(os.environ,{FLAG:'0'}):
            original = t.Wire(t.Runner([[t.A,t.np.zeros(28800)]]),legacy=True)
            self.assertEqual((await original.run(original=True,skip_guard=True))[0],data)

    @staticmethod
    def session(cls, wire, kv=True):
        s = new(cls, kv=kv)
        s._edge_tts_prebuffer_ms = int(CFG['EDGE_TTS_PREBUFFER_MS'])
        del s._tts_robust_candidates  # Remove the fixture's two-item override.
        # Replace only the actual stream transport. All adoption, history and
        # cancellation paths still use the real session methods and event loop.
        for name in ('_tts_stream_clause','_tts_stream_clause_robust'):
            fn = getattr(cls,name)
            proxy = types.SimpleNamespace(**{**vars(asyncio), 'get_running_loop':lambda:wire})
            globals_ = dict(fn.__globals__, socket=wire, asyncio=proxy)
            method = types.FunctionType(fn.__code__,globals_,fn.__name__,fn.__defaults__,fn.__closure__)
            setattr(s,name,method.__get__(s))
        return s

    async def test_c11_turns_and_history(self):
        cls = load_session(app)
        prefix = t.A[:1200]  # 50 ms, still below C11's 150 ms prebuffer.
        count = 0
        for mode in ('direct','live','pre'):
            for kv in (False, True):
                for case, scripts in [('ok',[[Q],[prefix,t.B]]), ('partial',[[Q],[prefix,None]]),
                                      ('error',[[Q],[prefix,RuntimeError()]]),
                                      ('primary',[[prefix,None]]), ('silent',[[Q]]*11)]:
                    with self.subTest(mode=mode,kv=kv,case=case):
                        wire = t.Wire(t.Runner(scripts))
                        s = self.session(cls, wire, kv)
                        await asyncio.wait_for(history.tx.start(s,mode),timeout=4)
                        await asyncio.gather(*wire.jobs)
                        self.assertEqual(s._tts_inflight,0)
                        self.assertTrue(s._tts_idle.is_set())
                        self.assertIsNone(s._spec_turn)
                        clause, = [e for e in s.ws.events if e['type']=='tts_clause']
                        self.assertEqual(bool(clause.get('onset_retry_v1')),case!='primary')
                        self.assertEqual(clause['attempts'],len(wire.runner.calls))
                        self.assertEqual(sum(bool(row[1]) for row in wire.runner.calls),int(case!='primary'))
                        self.assertTrue(wire.sent[0]['onset_offer_v1'])
                        self.assertFalse(any('onset_offer_v1' in req for req in wire.sent[1:]))
                        if case != 'primary':
                            self.assertEqual(wire.runner.calls[0][0],wire.runner.calls[1][0])
                        self.assertEqual(clause['failed'],case=='silent')
                        self.assertEqual(clause['tail_cut'],case in ('primary','partial','error'))
                        if case in ('primary','partial','error'):
                            self.assertEqual(clause['error'],'worker_error' if case=='error' else 'worker_incomplete')
                        expected = b'' if case == 'silent' else t.pcm(prefix) + (t.pcm(t.B) if case=='ok' else b'')
                        self.assertEqual(b''.join(s.ws.audio),expected)
                        metrics = s.ws.finals[0]['metrics']
                        if case == 'ok':
                            self.assertEqual(s.history[-1], history.ANSWER)
                            self.assertNotIn('history_status',metrics)
                            if kv: self.assertEqual((s._kv_id,s._kv_turn),('A',17))
                        else:
                            self.assertEqual(s.history[-1],history.NOTICE)
                            self.assertEqual(metrics['history_status'],'user_with_audio_notice')
                            if kv: self.assertNotEqual(s._kv_id,'A')
                        count += 1
        self.assertEqual(count,30)

    async def test_actual_cancel_at_marker(self):
        cls = load_session(app)
        for mode in ('direct','live','pre'):
            ready = asyncio.Event()
            blocker = asyncio.Event()
            class Wire(t.Wire):
                async def sock_recv(self,*args):
                    chunk = await super().sock_recv(*args)
                    if b'Q1NS' in chunk:
                        ready.set()
                        await blocker.wait()
                    return chunk
            wire = Wire(t.Runner([[Q],[t.A]]))
            s = self.session(cls,wire)
            before = list(s.history)
            task = asyncio.create_task(history.tx.start(s,mode))
            await asyncio.wait_for(ready.wait(),2)
            s.epoch += 1
            if mode == 'pre':
                await s._drop_spec_turn(s._spec_turn,'discard:cancelled')
            else:
                await asyncio.wait_for(s._cancel_active('client_barge_in'),2)
            await asyncio.gather(task,return_exceptions=True)
            await asyncio.gather(*wire.jobs)
            self.assertEqual(len(wire.runner.calls),1)
            self.assertEqual(s._tts_inflight,0)
            self.assertFalse(s.ws.audio)
            self.assertFalse(s.ws.finals)
            self.assertEqual(s.history,before)

    async def test_pending_asr_denies_retry_without_adopting_failed_turn(self):
        cls = load_session(app)
        ready,release = asyncio.Event(),asyncio.Event()
        class Wire(t.Wire):
            async def sock_recv(self,*args):
                chunk = await super().sock_recv(*args)
                if b'Q1NS' in chunk:
                    ready.set()
                    await release.wait()
                return chunk
        wire = Wire(t.Runner([[Q],[t.B]]))
        s = self.session(cls,wire)
        s._spec_asr_epoch = s.epoch
        s._spec_task = asyncio.get_running_loop().create_future()
        s._spec_task.set_result({'text':history.QUESTION})
        s._maybe_start_spec_turn()
        spec = s._spec_turn
        self.assertIsNotNone(spec)
        await asyncio.wait_for(ready.wait(),2)
        s.epoch += 1
        await s._cancel_active('new_turn',keep_spec=spec)
        release.set()
        await asyncio.wait_for(asyncio.gather(spec.llm_task,spec.tts_task),2)
        self.assertFalse(s.ws.audio)
        self.assertEqual(len(wire.runner.calls),1)
        self.assertEqual(s._spec_adopt_ok(spec,history.QUESTION,s.epoch),(False,'pre_error'))
        asr = asyncio.get_running_loop().create_future()
        asr.set_result({'text':history.QUESTION,'asr_ms':123})
        s._active_task = asyncio.current_task()
        await s._run_full_turn([],s.epoch,time.perf_counter(),'offline',asr,spec)
        await asyncio.gather(*wire.jobs)
        self.assertEqual(b''.join(s.ws.audio),t.pcm(t.B))
        self.assertFalse(s.ws.finals[0]['metrics'].get('spec_adopt'))
        self.assertEqual([r[1] for r in wire.runner.calls],[{},{}])
        self.assertEqual(s._tts_inflight,0)
        self.assertEqual(s.history[-1],history.ANSWER)

    async def test_trailer_loss_after_retry(self):
        for trailer, reason in ((b'', 'missing_status'),(b'Q1', 'short_status'),
                                (b'????', 'invalid_status'),(b'Q1ST','worker_stop')):
            class Wire(t.Wire):
                def serve(self,conn):
                    with conn:
                        status = self.worker.serve_one(self.runner,conn,self.writer)
                        self.responses.append(status)
                        conn.sendall(bytes(4) + trailer)
            wire = Wire(t.Runner([[Q],[t.A]]),fragment=True)
            data,meta = await wire.run()
            self.assertEqual(data,t.pcm(t.A))
            self.assertEqual(meta['attempts'],2)
            self.assertTrue(meta['tail_cut'])
            self.assertEqual(meta['error'],reason)
            self.assertEqual(wire.responses,[b'Q1OK'])
            self.assertEqual(len(wire.sent),1)

    async def test_real_two_clause_scope(self):
        class Two(history.tx.HTTP):
            async def aiter_lines(self):
                async for line in super().aiter_lines():
                    yield line
                    if 'choices' in line:
                        yield 'data: ' + json.dumps({'choices':[{'delta':{'content':'还有苹果。'}}]})
        cls = load_session(app)
        for mode in ('direct','live'):
            wire = t.Wire(t.Runner([[Q],[t.A],[Q],[t.B]]))
            s = self.session(cls,wire)
            s._client = Two('ok')
            await asyncio.wait_for(history.tx.start(s,mode),3)
            await asyncio.gather(*wire.jobs)
            self.assertEqual([bool(r.get('onset_offer_v1')) for r in wire.sent],[True,False,False])
            self.assertEqual([bool(r[1]) for r in wire.runner.calls],[False,True,False,False])
            clauses = [e for e in s.ws.events if e['type']=='tts_clause']
            self.assertEqual([(e['clause_idx'],e['attempts'],bool(e.get('onset_retry_v1'))) for e in clauses],
                             [(0,2,True),(1,2,False)])
            self.assertEqual(b''.join(s.ws.audio),t.pcm(t.A)+t.pcm(t.B))
            self.assertEqual(s._tts_inflight,0)

    async def test_bad_or_lost_ack(self):
        worker = t.worker()
        for failure in (b'X',b'',TimeoutError()):
            class Peer:
                def __init__(self):
                    self.timeouts = []
                    self.sent = []
                def recv(self,n):
                    if n==1:
                        if isinstance(failure,Exception): raise failure
                        return failure
                    return (json.dumps(dict(text=t.TEXT,completion_v1=True,onset_offer_v1=True,
                                            stop_silence_v1=[0.010,640,1200]))+'\n').encode()
                def settimeout(self,value): self.timeouts.append(value)
                def gettimeout(self): return 2.0
                def sendall(self,data): self.sent.append(bytes(data))
            peer = Peer()
            runner = t.Runner([[Q],[t.A]])
            status = worker.serve_one(runner,peer)
            self.assertEqual(peer.sent[-1],b'Q1NS')
            self.assertEqual(peer.timeouts,[0.5,2.0])
            self.assertEqual(len(runner.calls),1)
            self.assertEqual(status,b'Q1ER' if isinstance(failure,Exception) else b'Q1ST')

if __name__ == '__main__':
    if not __debug__: raise RuntimeError('tests require enabled assertions')
    with staged() as app, patch.dict(os.environ, {}, clear=True):
        t = harness(app)
        Q = t.Q[:15360]
        suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(cls) for cls in (t.Protocol, C11))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful(): raise SystemExit(1)
