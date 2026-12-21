"""Offline tests. Use the repository fixtures, synthetic PCM and in-memory network boundaries."""
import asyncio
import copy
import json
import os
from pathlib import Path
import struct
import sys
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parent))
import build
sys.path.insert(0,str(build.ROOT))
from dialogue.capability import test_capability as cap
from dialogue.interrupt import verify
from dialogue.capability.test_capability import fixture

FLAG='TTS_LOCAL16'
CONFIG=json.loads((build.ROOT/'C11.json').read_text())
ENV={**fixture.ENV,**CONFIG,FLAG:'1','LLM_PID_FILE':''}


class Runner:
    sample_rate=24000

    def __init__(self,mode='ok'):
        self.calls=[]
        self.mode=mode
        self.pcm=b''

    def speak_stream(self,text,sink,max_seconds):
        self.calls.append(text)
        samples=(np.sin(np.arange(14400)*.06)*.22).astype(np.float32)
        if self.mode=='empty': return dict(complete=True)
        if self.mode=='dc': samples[:]=.3
        if self.mode=='silent': samples[:]=0
        if self.mode=='nan': samples[700]=np.nan
        if self.mode=='click': samples[5:]=0
        if self.mode=='clipped': samples*=10
        if self.mode=='short': samples=samples[:1200]
        if self.mode=='stall': samples=np.concatenate([samples,np.zeros(32000,np.float32)])
        self.pcm=(np.nan_to_num(samples)*32767).astype('<i2').tobytes()
        for a in np.array_split(samples,5): sink(a)
        if self.mode=='exception': raise RuntimeError('after audio')
        return {'complete':self.mode!='incomplete'}


def warm(worker,runner):
    with patch('select.select',return_value=([],[],[])):
        return worker.warm_fixed(runner,object())


def request(text,**kwargs):
    return (json.dumps(dict({'text':text,'completion_v1':True,'local16_v1':True,
                             'stop_silence_v1':[.010,640,1200]},**kwargs))+'\n').encode()


def serve(w,runner,cache,raw):
    sock=fixture.WorkerSocket(raw)
    trailer=w.serve_one(runner,sock,w.PcmWriter(),cache)
    return sock.parts+[fixture.ZERO+trailer]


class Base:
    @classmethod
    def setUpClass(cls):
        cm=build.candidate()
        cls.app=cm.__enter__()
        cls.addClassCleanup(cm.__exit__,None,None,None)
        cls.session=cap.load(cls.app)

    def setUp(self):
        env=patch.dict(os.environ,ENV,clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.logs=[]
        ns={'__name__':'offline','print':lambda m,**kw:self.logs.append(m)}
        exec(compile((self.app/build.WORKER).read_bytes(),build.WORKER,'exec'),ns)
        self.w=NS(**ns)
        self.runner=Runner()
        self.text=self.w._FIXED_REPLIES[0][1]


class WorkerTests(Base,unittest.TestCase):
    def test_allowlist_eos_and_immutable_packets(self):
        cache=warm(self.w,self.runner)
        env=self.session.__init__.__globals__
        expected={r[2] for r in env['_NO_TOOL_RULES']}|{env['_barge_reply']('停一下。')[1]}
        self.assertEqual(set(cache.entries),expected)
        self.assertEqual(len(self.runner.calls),4)
        for text in expected:
            packets=serve(self.w,self.runner,cache,request(text))
            self.assertEqual((packets[0],packets[-1]),(b'L16H',fixture.ZERO+b'Q1OK'))
            for pkt in packets[1:-1]: self.assertEqual(struct.unpack('<I',pkt[:4])[0],len(pkt)-4)
            self.assertEqual(b''.join(pkt[4:] for pkt in packets[1:-1]),self.runner.pcm)
        self.assertEqual(len(self.runner.calls),4)
        self.assertEqual(sum('tts_model_called=false' in m for m in self.logs),4)
        cache.prepare('other','机密',lambda:False)
        self.assertEqual(set(cache.entries),expected)
        self.assertEqual(len(self.runner.calls),4)

    def test_reject_bad_warm_audio_then_live_fallback(self):
        for mode in ('incomplete','silent','stall','nan','exception','short','clipped','dc','click','empty'):
            with self.subTest(mode=mode):
                runner=Runner(mode)
                cache=warm(self.w,runner)
                self.assertEqual(cache.entries,{})
                runner.mode='ok'
                packets=serve(self.w,runner,cache,request(self.text))
                self.assertNotIn(b'L16H',packets)
                self.assertEqual(packets[-1],fixture.ZERO+b'Q1OK')
                self.assertEqual(len(runner.calls),5)
                self.assertEqual(cache.entries,{})

    def test_misses_never_populate_cache(self):
        cache=warm(self.w,self.runner)
        before=dict(cache.entries)
        for req in (request('手机号 13900000000'),request(self.text+' '),request(self.text,local16_v1=False),
                    request(self.text,completion_v1=False),request(self.text,stop_silence_v1=[.8,640,1200])):
            self.assertNotIn(b'L16H',serve(self.w,self.runner,cache,req))
        self.assertEqual(len(self.runner.calls),9)
        self.assertEqual(cache.entries,before)
        self.assertIsNone(cache.lookup(Runner(),self.text,None))
        with patch.dict(os.environ,{'APXINF_QWEN3TTS_VOICEPACK':'other'}):
            self.assertIsNone(cache.lookup(self.runner,self.text,None))
        with patch('os.getpid',return_value=-1):
            self.assertIsNone(cache.lookup(self.runner,self.text,None))
        self.runner.sample_rate=16000
        self.assertIsNone(warm(self.w,self.runner))
        self.assertIsNone(cache.lookup(self.runner,self.text,None))

    def test_disabled_legacy_and_setup_errors(self):
        cache=warm(self.w,self.runner)
        raw=request(self.text)
        for kind in (FLAG,'TTS_COMPLETION_V1'):
            with patch.dict(os.environ,{kind:'0'}):
                self.assertIsNone(warm(self.w,self.runner))
                self.assertNotIn(b'L16H',serve(self.w,self.runner,cache,raw))
        with patch.object(cache,'lookup',side_effect=ValueError('bad item')):
            self.assertNotIn(b'L16H',serve(self.w,self.runner,cache,raw))
        with patch('select.select',side_effect=ValueError('bad listener')):
            self.assertIsNone(self.w.warm_fixed(self.runner,None))
        self.assertEqual(len(self.runner.calls),7)

    def test_listen_before_warm_and_client_priority(self):
        runner=self.runner
        fake=fixture.WorkerSocket(request(self.text))
        ns=self.w.main.__globals__
        ns.update(socket=fake,load=lambda:runner)
        def arriving(*args):
            self.assertTrue(any('listening on' in m for m in self.logs))
            return ([fake] if runner.calls else [],[],[])
        with patch('select.select',side_effect=arriving),self.assertRaises(fixture.End): self.w.main()
        self.assertTrue(fake.closed)
        self.assertNotIn(b'L16H',fake.parts)
        self.assertEqual(fake.parts[-1],fixture.ZERO+b'Q1OK')
        self.assertEqual(runner.calls,[self.text,self.text])
        with patch('time.monotonic',side_effect=[0,13]):
            self.assertEqual(self.w.warm_fixed(runner,None).entries,{})

    def test_send_failure_after_prefix_no_duplicate(self):
        cache=warm(self.w,self.runner)
        sock=fixture.WorkerSocket(request(self.text))
        def broken(payload):
            if len(sock.parts)==2: raise BrokenPipeError('client closed')
            sock.parts.append(bytes(payload))
        sock.sendall=broken
        with self.assertRaises(BrokenPipeError): self.w.serve_one(self.runner,sock,None,cache)
        self.assertEqual(len(self.runner.calls),4)
        self.assertEqual(sock.parts[0],b'L16H')


class Fragmented(fixture.Wire):
    async def sock_recv(self,sock,n):
        if self.data[:1] in (b'L',b'1',b'6',b'H'): n=1
        return await super().sock_recv(sock,n)


def connect(session,server):
    del session._tts_robust_candidates  # use the production text-normalization path
    wire=Fragmented()
    wire.reset(lambda req,*_:server(req),['ok']*10,True,True)
    for method in ('_tts_stream_clause','_tts_stream_clause_robust'):
        func=getattr(type(session),method)
        proxy=NS(**vars(asyncio));proxy.get_running_loop=lambda:wire
        ns=dict(func.__globals__,socket=wire,asyncio=proxy)
        bound=type(func)(func.__code__,ns,func.__name__,func.__defaults__,func.__closure__)
        setattr(session,method,bound.__get__(session))
    session._edge_tts_prebuffer_ms=150
    session.epoch+=1
    session._active_task=asyncio.current_task()
    return wire


class GatewayTests(Base,unittest.IsolatedAsyncioTestCase):
    def setup_channel(self,cache,server=None):
        s=cap.new(self.session)
        wire=connect(s,server or (lambda req:serve(self.w,self.runner,cache,req)))
        return s,wire

    async def test_sessions_hit_first_audio_and_no_model(self):
        cache=warm(self.w,self.runner)
        for text in ('开灯','给妈妈发条短信','设个闹钟','停一下。','不对，等等。'):
            s,wire=self.setup_channel(cache)
            ack=s._barge_route(text)
            t0=time.perf_counter(); sent=[]
            async def record(pkt):
                self.assertEqual((wire.closed,s._tts_inflight),(1,0))
                self.assertEqual(struct.unpack('<II',pkt[:8]),(s.epoch,24000))
                sent.append((time.perf_counter()-t0,pkt[8:]))
            s.ws.send_bytes=record
            await s._run_llm_and_tts(text,s.epoch,t0,0,barge_ack=ack)
            self.assertEqual(len(wire.requests),1)
            self.assertTrue(wire.requests[0]['local16_v1'])
            self.assertEqual(wire.requests[0]['text'],(ack or s._no_tool(text))[1])
            self.assertEqual(b''.join(p for _,p in sent),self.runner.pcm)
            self.assertLessEqual(max(len(p) for _,p in sent),4800)
            self.assertGreaterEqual(sent[-1][0]-sent[0][0],.30)
            self.assertEqual((wire.closed,s._tts_inflight,len(s._client.calls)),(1,0,0))
            final,=s.ws.finals
            m=final['metrics']
            self.assertTrue(m['tts_cache_hit'])
            self.assertFalse(m['tts_model_called'] or m['llm_generated'] or m['tool_executed'])
            self.assertIsNone(m['llm_ttft_ms'])
            self.assertGreater(m['tts_first_ms'],0)
            self.assertLessEqual(m['ttfa_ms'],sent[0][0]*1000+.01)
            self.assertEqual(s.emitted,[m])
            for event in [e for e in s.ws.events if e['type'] in ('metrics','tts_clause')]:
                self.assertTrue(event['tts_cache_hit'])
                self.assertFalse(event['tts_model_called'])
                if event['type']=='tts_clause':
                    self.assertIsNone(event['tts_ms'])
                    self.assertGreater(event['tts_delivery_wall_ms'],300)
            self.assertEqual(s.history[-1]['content'],final['text'])
        self.assertEqual(len(self.runner.calls),4)

    async def test_cancel_reset_disconnect_and_new_connection(self):
        cache=warm(self.w,self.runner)
        for mode in ('cancel','reset','barge_in','epoch','disconnect'):
            s,wire=self.setup_channel(cache)
            previous=copy.deepcopy(s.history)
            entered=asyncio.Event()
            async def send(pkt):
                entered.set()
                if mode=='disconnect': raise ConnectionError('closed')
                s.ws.audio.append(pkt)
            s.ws.send_bytes=send
            task=s._active_task=asyncio.create_task(s._run_llm_and_tts('开灯',s.epoch,time.perf_counter(),0))
            await asyncio.wait_for(entered.wait(),1)
            if mode=='cancel':
                task.cancel()
                with self.assertRaises(asyncio.CancelledError): await task
            elif mode in ('reset','barge_in'):
                await s.handle_control({'type':mode})
                reason='reset' if mode=='reset' else 'client_barge_in'
                self.assertTrue(any(e['type']=='barge_in' and e['reason']==reason for e in s.ws.events))
            elif mode=='epoch':
                s.epoch+=1
                await task
            else:
                with self.assertRaises(ConnectionError): await task
            self.assertTrue(task.done())
            self.assertFalse(s.ws.finals)
            self.assertFalse(any(e['type']=='tts_clause' for e in s.ws.events))
            self.assertEqual(s.history,previous[:1] if mode=='reset' else previous)
            self.assertEqual((wire.closed,s._tts_inflight),(1,0))
            self.assertLess(sum(map(len,s.ws.audio)),len(self.runner.pcm))
        self.assertEqual(len(self.runner.calls),4)

    async def test_second_socket_while_first_paused_and_same_socket_recovery(self):
        cache=warm(self.w,self.runner)
        first,a=self.setup_channel(cache)
        second,b=self.setup_channel(cache)
        entered=asyncio.Event()
        paused=asyncio.Event()
        sent=[]
        initial_epoch=first.epoch
        async def hold(pkt):
            sent.append(pkt)
            if len(sent)==1:
                entered.set()
                await paused.wait()
        first.ws.send_bytes=hold
        task=first._active_task=asyncio.create_task(first._run_llm_and_tts('开灯',first.epoch,time.perf_counter(),0))
        await asyncio.wait_for(entered.wait(),1)
        state=type(first).__init__.__globals__['_global_tts_state']()
        self.assertEqual((a.closed,state['inflight']),(1,0))
        await second._run_llm_and_tts('设个闹钟',second.epoch,time.perf_counter(),0)
        self.assertTrue(second.ws.finals[0]['metrics']['tts_cache_hit'])
        self.assertEqual((b.closed,state['inflight']),(1,0))
        self.assertFalse(task.done())
        await asyncio.wait_for(first.handle_control({'type':'reset'}),1)
        self.assertTrue(task.done())
        self.assertFalse(first.ws.finals)
        self.assertEqual(len(sent),1)
        first.epoch+=1
        first._active_task=asyncio.current_task()
        await first._run_llm_and_tts('给妈妈发条短信',first.epoch,time.perf_counter(),0)
        self.assertNotEqual(first.epoch,initial_epoch)
        self.assertTrue(all(struct.unpack('<II',p[:8])==(first.epoch,24000) for p in sent[1:]))
        self.assertEqual(b''.join(p[8:] for p in sent[1:]),self.runner.pcm)
        final,=first.ws.finals
        self.assertTrue(final['metrics']['tts_cache_hit'])
        self.assertEqual(first.history[-1]['content'],final['text'])
        self.assertEqual((a.closed,state['inflight'],len(self.runner.calls)),(2,0,4))

    async def test_local_miss_old_worker_and_same_text_from_model(self):
        cache=warm(self.w,self.runner)
        for enabled in ('0','1'):
            with patch.dict(os.environ,{FLAG:enabled}):
                s,wire=self.setup_channel(None)
                await s._run_llm_and_tts('开灯',s.epoch,time.perf_counter(),0)
                self.assertEqual(bool(wire.requests[0].get('local16_v1')),enabled=='1')
                self.assertFalse(s.ws.finals[0]['metrics'].get('tts_cache_hit'))
                self.assertEqual(b''.join(s.ws.audio),self.runner.pcm)
        s,wire=self.setup_channel(cache)
        meta={}
        pcm=[p async for p in s._tts_stream_clause(self.text,s.epoch,0,meta=meta)]
        self.assertNotIn('local16_v1',wire.requests[0])
        self.assertNotIn('tts_cache_hit',meta)
        self.assertEqual(b''.join(pcm),self.runner.pcm)
        self.assertEqual(len(self.runner.calls),7)

    async def test_partial_transfer_retries_live_before_ws(self):
        cache=warm(self.w,self.runner)
        def corrupt(req):
            parts=serve(self.w,self.runner,cache,req)
            return parts[:3] if parts[0]==b'L16H' else parts
        s,wire=self.setup_channel(cache,corrupt)
        await s._run_llm_and_tts('开灯',s.epoch,time.perf_counter(),0)
        self.assertEqual([r.get('local16_v1') for r in wire.requests],[True,None])
        self.assertEqual(len(self.runner.calls),5)
        self.assertEqual(b''.join(s.ws.audio),self.runner.pcm)
        self.assertFalse(s.ws.finals[0]['metrics'].get('tts_cache_hit'))
        self.assertEqual(s.history[-1]['content'],s.ws.finals[0]['text'])
        self.assertEqual((wire.closed,s._tts_inflight),(2,0))

    async def test_partial_cached_reply_cannot_commit(self):
        cache=warm(self.w,self.runner)
        s,wire=self.setup_channel(cache,lambda req:serve(self.w,self.runner,cache,req)[:3])
        await s._run_llm_and_tts('开灯',s.epoch,time.perf_counter(),0)
        self.assertEqual(len(wire.requests),2)
        self.assertEqual(s.ws.finals[0]['metrics']['tts_tail_cuts_clauses'],1)
        self.assertEqual(s.history[-1],cap.history.NOTICE)
        self.assertEqual((wire.closed,s._tts_inflight),(2,0))


class ExistingRegression(unittest.TestCase):
    def test_baseline_and_candidate_routes(self):
        if not __debug__: self.fail('Existing regressions require assertions')
        async def check(cls):
            await cap.transactions(cls)
            await cap.failures(cls)
            await cap.transitions(cls)
            await verify.exercise(cls)
        with build.candidate() as app:
            for name in ('C11','F11'):
                cfg=json.loads((build.ROOT/(name+'.json')).read_text())
                for enable in ('0','1'):
                    with self.subTest(name=name,flag=enable), patch.dict(os.environ,
                          {**fixture.ENV,**cfg,FLAG:enable,'LLM_PID_FILE':''},clear=True):
                        asyncio.run(check(cap.load(app)))


if __name__=='__main__': unittest.main()
