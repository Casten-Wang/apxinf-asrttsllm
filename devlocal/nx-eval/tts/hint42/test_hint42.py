"""Offline H42 checks, with real Edge28 worker framing and no listeners or devices."""
import ast
import asyncio
from contextlib import redirect_stdout
import inspect
import io
import json
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT/'apps/Hint42'
EDGE = ROOT/'apps/Edge28'
sys.path[:0] = [str(APP/'gateway'), str(ROOT/'tts/extra')]
import check_completion as cc
import hint42 as h

ENV = {**cc.ENV, **json.loads((ROOT/'H42.json').read_text())}
ZERO = bytes(4)
CANDS = ['继续。','继续！','继续，。','继续']

def gateway(src, wire):
    classes = cc.gateway(src, wire)
    cls = classes[0]
    ns = cls._tts_stream_clause_robust.__globals__
    ns['hint42'] = h
    tree = ast.parse(src)
    body = next(node.body for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'VoiceSession')
    tree.body = [node for node in body if getattr(node, 'name', '') in {'_audio_history_current', '_record_audio_notice', 'close', 'handle_control'}]
    import __future__
    exec(compile(tree, cc.GW, 'exec', flags=__future__.annotations.compiler_flag), ns)
    for node in tree.body:
        setattr(cls, node.name, ns[node.name])
    return classes


def edge_turn(cancel_final=False):
    # Adapt the older M test driver only. F32 retains a notice on audio failure.
    src = inspect.getsource(cc.turn)
    src = src.replace('await v._run_llm_and_tts', 'v._active_task = asyncio.current_task()\n        await v._run_llm_and_tts')
    src = src.replace('async def adopt(): await', 'async def adopt(): v._active_task = asyncio.current_task(); await')
    src = src.replace("assert bool(v.final.get('history_uncommitted')) == lost",
                      "assert (v.final.get('history_status') == 'user_with_audio_notice') == lost")
    src = src.replace('v.history == original and',
                      "v.history == shadow + [{'role':'assistant', 'content':'【系统状态】语音回复未播全或未确认播完。'}] and")
    if cancel_final:
        src = src.replace('async def send_json(p): events.append(p)',
                          'async def send_json(p):\n        if p["type"] == "llm_final": raise asyncio.CancelledError\n        events.append(p)')
    ns = dict(vars(cc))
    exec(compile(src, 'offline-turn', 'exec'), ns)
    return ns['turn']


turn = edge_turn()


class Tests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(__debug__)
        self.assertEqual(Path(h.__file__).resolve(), APP/'gateway/hint42.py')
        self.assertEqual((APP/cc.WORKER).read_bytes(), (EDGE/cc.WORKER).read_bytes())
        self.log = io.StringIO()
        for ctx in (patch.dict(os.environ, ENV), redirect_stdout(self.log)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__,None,None,None)
        self.wire = w = cc.Wire()
        self.native = cc.worker((EDGE/cc.WORKER).read_text())
        self.classes = gateway((APP/cc.GW).read_text(),w)
        self.v = self.classes[0]()
        vars(self.v).update(_hint42=h.create(), _tts_stream_host='offline', _tts_stream_port=0,
                            _trace=False, _tts_inc=w.inc, _tts_dec=w.dec, epoch=1)

    def answer(self, req, case, enabled, reuse):
        if case.startswith('quiet'):
            n = 160 if case in ('quiet_short','quiet_short_er') else 700
            pcm = bytearray(n*48)
            if case == 'quiet_click': pcm[:240] = struct.pack('<h',3200)*120
            if case == 'quiet_late': pcm[-240:] = struct.pack('<h',3200)*120
            trailer = {'quiet_bad':ZERO+b'Q1ER','quiet_no':ZERO+b'Q1NO','quiet_short':ZERO+b'Q1OK',
                       'quiet_short_er':ZERO+b'Q1ER','quiet_eof':b'', 'quiet_half': ZERO+b'Q1',
                       'quiet_wrong':ZERO+b'Q1OK'}.get(case,ZERO+b'Q1ST')
            return [struct.pack('<I',len(pcm))+pcm,trailer]
        return self.native(req,case,enabled,reuse)

    async def stream(self,cases,candidates=CANDS,clause='继续。',publish=True):
        w, v = self.wire,self.v
        w.reset(self.answer,cases,1,1)
        v._tts_robust_candidates = lambda c: list(candidates)
        meta = h.Meta()
        audio = [p async for p in v._tts_stream_clause_robust(clause,1,0,meta)]
        self.assertFalse(w.cases)
        self.assertEqual((w.closed,w.inflight), (len(cases),0))
        json.dumps(meta)
        if publish and meta.pending:
            h.publish(v,[meta.pending],1)
        return [r['text'] for r in w.requests],meta,audio

    def check(self,*args,**kwargs):
        return asyncio.run(self.stream(*args,**kwargs))

    def test_silent_then_repeat_and_fallback(self):
        order,meta,audio = self.check(['silent','silent','ok'])
        self.assertEqual(order,CANDS[:3])
        self.assertEqual(meta['hint42'],dict(state='cold',first_index=0,silent=2,proposed=True))
        self.assertEqual(b''.join(audio),cc.ALL)
        order,meta,same = self.check(['ok'])
        self.assertEqual(order,[CANDS[2]])
        self.assertEqual(meta['hint42']['state'],'promoted')
        self.assertEqual(audio,same)
        self.assertEqual(meta['attempts'],1)
        order,meta,_ = self.check(['silent','exception0','silent','ok'])
        self.assertEqual(order,[CANDS[2],CANDS[0],CANDS[1],CANDS[3]])
        self.assertFalse(self.v._hint42.items)
        self.assertEqual(self.check(['ok'])[0],CANDS[:1])

    def test_first_must_be_explicit_silence(self):
        for case in ['quiet_click','quiet_late','quiet_bad','quiet_no','quiet_eof','quiet_half',
                     'quiet_short_er','quiet_wrong','eof0','reset0','exception0','empty']:
            order,meta,_ = self.check([case,'ok'])
            self.assertEqual(order,CANDS[:2],case)
            self.assertIsNone(meta.pending,case)
            self.assertFalse(self.v._hint42.items,case)
        for cases in (['silent','exception0','ok'], ['exception0','silent','ok']):
            self.assertIsNone(self.check(cases)[1].pending)
        self.assertTrue(self.check(['quiet_short','ok'])[1].pending)

    def test_no_eos_or_cut_no_promotion(self):
        for case in ['incomplete','stall','exception','reset','eof','short_body','short_header',
                     'short_status','bad_status','odd','huge','timeout']:
            _,meta,audio = self.check(['silent',case])
            self.assertEqual(meta['attempts'],2)
            self.assertTrue(meta['tail_cut'] and audio)
            self.assertIsNone(meta.pending)
            self.assertFalse(self.v._hint42.items)
        self.check(['silent','ok'])
        self.assertTrue(self.check(['incomplete'])[1]['tail_cut'])
        self.assertFalse(self.v._hint42.items)

    def test_never_promote_rewording_or_internal_change(self):
        for new in ('繼續。','继续吗！','继，续。','继续', '继续.','继 续！','继续1。'):
            _,meta,_ = self.check(['silent','ok'],[CANDS[0],new])
            self.assertEqual(meta['hint42']['state'],'bypass')
        _,meta,_ = self.check(['silent','silent','silent','ok'])
        self.assertIsNone(meta.pending)
        self.assertFalse(self.v._hint42.items)

    def test_exact_sequence_settings_session_and_no_refresh(self):
        self.check(['silent','ok'])
        hints = self.v._hint42
        saved = list(hints.items.items())
        self.assertEqual(len(saved),1)
        self.assertEqual(len(saved[0][0]),32)
        self.assertEqual(self.check(['ok'], CANDS[:2]+CANDS[3:])[0],CANDS[:1])
        self.assertEqual(self.check(['ok'], clause='继续')[0],CANDS[:1])
        with patch.dict(os.environ,{'TTS_TRIM_THRESHOLD':'0.011'}):
            self.assertEqual(self.check(['ok'])[0],CANDS[:1])
        self.v._hint42 = h.create()
        self.assertEqual(self.check(['ok'])[0],CANDS[:1])
        self.v._hint42 = hints
        self.assertEqual(self.check(['ok'])[0],CANDS[1:2])
        self.assertEqual(list(hints.items.items()),saved)
        hints.expire(saved[0][1][1])
        self.assertEqual(self.check(['ok'])[0],CANDS[:1])

    def test_bound_and_stale_proposals(self):
        async def run():
            pending = []
            for i in range(40):
                _,meta,_ = await self.stream(['silent','ok'],clause=str(i))
                h.stage(pending,meta.pending)
            self.assertEqual(len(pending),32)
            self.assertEqual(len(self.v._hint42.items),32)
            self.assertEqual((await self.stream(['ok'],clause='0'))[0],CANDS[:1])
            self.assertEqual((await self.stream(['ok'],clause='39'))[0],CANDS[1:2])
            self.v._hint42.items.clear()
            h.publish(self.v,pending,2)
            self.assertFalse(self.v._hint42.items)
            owner,digest,index,_ = pending[-1]
            h.publish(self.v,[(owner,digest,index,0)],1)
            self.assertFalse(self.v._hint42.items)
        asyncio.run(run())

    def test_reset_close_and_cancel(self):
        async def run():
            v = self.v
            vars(v).update(_cancel_active=AsyncMock(),_drop_spec=AsyncMock(),system_prompt='',
                           _reset_vad_buffers=Mock(), _set_state=AsyncMock(), _resume_llm=Mock(),
                           _bg_tasks=set(), _client=AsyncMock())
            _,meta,_ = await self.stream(['silent','ok'])
            old = v._hint42
            await v.handle_control({'type':'reset'})
            self.assertFalse(old.items)
            h.publish(v,[meta.pending],v.epoch)
            self.assertFalse(v._hint42.items)
            v.epoch = 1
            await self.stream(['silent','ok'])
            old = v._hint42
            await v.close()
            self.assertIsNone(v._hint42)
            self.assertFalse(old.items)
        asyncio.run(run())

    def test_broken_pipe_timeout_and_cancel_at_stop(self):
        async def run():
            original = self.wire.sock_recv
            for mode in ('error','timeout','cancel','reset'):
                async def broken(sock,n):
                    if self.wire.case == 'silent' and len(self.wire.data) <= 8:
                        if mode == 'error': raise BrokenPipeError
                        if mode == 'timeout': await asyncio.Future()
                        if mode == 'cancel': raise asyncio.CancelledError
                        if mode == 'reset': self.v._hint42 = h.create()
                    return await original(sock,n)
                self.wire.sock_recv = broken
                if mode in ('cancel','reset'):
                    with self.assertRaises(asyncio.CancelledError): await self.stream(['silent'])
                    self.assertEqual((self.wire.closed,self.wire.inflight),(1,0))
                else:
                    self.assertEqual((await self.stream(['silent','ok']))[0],CANDS[:2])
                self.assertFalse(self.v._hint42.items)
        asyncio.run(run())

    def test_cancellation_after_audio(self):
        async def run():
            w,v = self.wire,self.v
            w.reset(self.answer,['silent','ok'],1,1)
            v._tts_robust_candidates=lambda c:CANDS
            meta=h.Meta()
            stream=v._tts_stream_clause_robust('继续。',1,0,meta)
            self.assertEqual(await stream.__anext__(), cc.PFX)
            await stream.aclose()
            self.assertFalse(v._hint42.items)
            self.assertIsNone(meta.pending)
            self.assertEqual((w.closed,w.inflight),(2,0))
        asyncio.run(run())

    def test_full_turn_paths_and_disabled_parity(self):
        async def run():
            w = self.wire
            spec = self.classes[1]
            baseline = gateway((EDGE/cc.GW).read_text(),w)
            for mode in ('ordinary','live','buffered'):
                self.v._hint42 = h.create()
                classes = (lambda:self.v,spec)
                w.reset(self.answer,['silent','ok'],1,1)
                ref,(event,) = await turn(baseline,w,mode)
                requests = list(w.requests)
                w.reset(self.answer,['silent','ok'],1,1)
                audio,(done,) = await turn(classes,w,mode)
                self.assertEqual(w.requests,requests)
                self.assertEqual(ref,audio)
                self.assertTrue(done.pop('hint42')['proposed'])
                self.assertEqual(len(self.v._hint42.items),1)
                for e in event,done: e.pop('tts_ms',None)
                self.assertEqual(event,done)
                w.reset(self.answer,['ok'],1,1)
                repeat,(done,) = await turn(classes,w,mode)
                self.assertEqual(w.requests,[requests[1]])
                self.assertEqual(done['attempts'],1)
                self.assertEqual(done['hint42']['state'],'promoted')
                self.assertEqual(ref,repeat)
                self.assertTrue(json.dumps(done))
                with patch.dict(os.environ,{'TTS_HINT42':'0'}):
                    self.v._hint42 = h.create()
                    w.reset(self.answer,['silent','ok'],1,1)
                    audio,(disabled,) = await turn(classes,w,mode)
                    self.assertNotIn('hint42',disabled)
                    self.assertEqual(w.requests,requests)
                    self.assertEqual(ref,audio)
        asyncio.run(run())

    def test_cancelled_final_does_not_publish(self):
        async def run():
            interrupted = edge_turn(cancel_final=True)
            for mode in ('ordinary','live','buffered'):
                self.wire.reset(self.answer,['silent','ok'],1,1)
                with self.assertRaises(asyncio.CancelledError):
                    await interrupted((lambda:self.v,self.classes[1]),self.wire,mode)
                self.assertEqual((self.wire.closed,self.wire.inflight),(2,0))
                self.assertFalse(self.v._hint42.items)
        asyncio.run(run())

    def test_failed_turn_does_not_publish_earlier_proposal(self):
        async def run():
            for mode in ('ordinary','live','buffered'):
                self.wire.reset(self.answer,['silent','ok','incomplete'],1,1)
                _,(good,bad) = await turn((lambda:self.v,self.classes[1]),self.wire,mode,2)
                self.assertTrue(good['hint42']['proposed'] and bad['tail_cut'])
                self.assertFalse(self.v._hint42.items)
        asyncio.run(run())


if __name__ == '__main__':
    unittest.main(verbosity=2)
