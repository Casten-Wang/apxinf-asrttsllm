"""Offline socket fixtures, production adoption through event.set and complete speculative TTS loop."""
import ast,asyncio,hashlib,json,os,sys,unittest
from pathlib import Path as P
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final46.breakfast import test_replay as r

def load(version):
    src=P('apps',version,'gateway/session_orchestrator.py').read_text()
    tree=ast.parse(src);session=next(n for n in tree.body if getattr(n,'name','')=='VoiceSession')
    session.body=[n for n in session.body if getattr(n,'name','').startswith('_tts_') or getattr(n,'name','') in ('_spec_alive','_spec_tts_loop','_run_adopted_spec','_make_clause_splitter')]
    adopt=next(n for n in session.body if n.name=='_run_adopted_spec')
    end,=[i for i,x in enumerate(adopt.body) if ast.get_source_segment(src,x)=='spec.adopt_event.set()']
    adopt.body=adopt.body[:end+1]
    tree.body=ast.parse('from __future__ import annotations\n'+src[src.index('SPEC_S0_LISTEN ='):src.index('class VoiceSession:')]).body+[session]
    scope=dict(r.scope,hashlib=hashlib,asyncio=asyncio)
    exec(compile(tree,version,'exec'),scope)
    return scope

OLD=load('Late47');NEW=load('Late56')
class Regression(r.Replay):
    def setUp(self):
        super().setUp()
        def proxy(**kw):return SimpleNamespace(**kw,current_task=asyncio.current_task,sleep=asyncio.sleep)
        for ctx in (patch.dict(r.scope,VoiceSession=NEW['VoiceSession']),patch.object(r,'SimpleNamespace',proxy)):
            ctx.start();self.addCleanup(ctx.stop)
    async def replay(self,fixtures,idx=17,epoch=1,text=r.TEXT):
        # r.Replay installs the socket in its own module globals.
        with patch.object(r,'scope',NEW):return await super().replay(fixtures,idx,epoch,text)

class Adoption(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ctx=patch.dict(os.environ,dict(r.CFG,TTS_LATE_ONSET_RETRY='1'),clear=True);ctx.start();self.addCleanup(ctx.stop)
    async def simulate(self,scope,fixtures,change='',idx=1):
        async def idle():pass
        s=scope['VoiceSession']();spec=scope['SpecTurn'](1,'早餐',0,[],None,0)
        vars(s).update(_spec_turn=spec,epoch=0,_trace=False,_spec_max_clauses=20,_spec_pcm_max_bytes=999999,
                       _llm_stop_hold_clause=False,tts_stream_addr='offline',tts_stream_sr=24000,_tts_stream_host='offline',
                       _tts_stream_port=0,_tts_inc=None,_tts_dec=None,_wait_tts_idle=idle,_next_metrics_seq=lambda:1)
        if change!='shadow':
            s.epoch=1;await s._run_adopted_spec(spec,'早餐',1,0,0,0)
            self.assertTrue(spec.adopt_event.is_set() and spec.live and spec.epoch==0)
        class Wire(r.Wire):
            def close(self):
                super().close()
                if self.closed!=idx+4:return
                if change=='replace':s._spec_turn=object()
                if change=='discard':spec.state='S4'
                if change=='interrupt':s.epoch+=1
                if change=='child':spec.tts_task=None
                if change=='cancel':asyncio.current_task().cancel()
        wire=Wire([r.TONE]*idx+fixtures)
        for clause in ['好。']*idx+[r.TEXT,None]:spec.clause_q.put_nowait(clause)
        proxy=SimpleNamespace(**dict(vars(asyncio),get_running_loop=lambda:wire))
        with patch.dict(scope,socket=wire,asyncio=proxy):
            task=spec.tts_task=asyncio.create_task(s._spec_tts_loop(spec))
            if change=='cancel':
                with self.assertRaises(asyncio.CancelledError):await task
            else:await task
        self.assertEqual(wire.closed,len(wire.sent));self.assertIsNone(spec.tts_error_pre)
        events=[]
        while not spec.out_q.empty():events.append(spec.out_q.get_nowait())
        for ev in events:
            if ev[0]=='tts_error':raise ev[1]
            if ev[0]=='clause_done':json.dumps(ev)
        pcm=b''.join(e[1] for e in events if e[0]=='pcm' and e[2]==idx)
        return wire.sent[idx:],pcm,[e[-1] for e in events if e[0]=='clause_done' and e[1]==idx]
    async def test_original_miss_and_new_adoption(self):
        for case in ('w06_long_input','p04_long_pause600'):
            clip=r.excerpt('refB-common',case,22);raw=bytes(745*48)+clip
            fixtures=[raw,r.QUIET,r.QUIET,r.QUIET,raw]
            before,empty,err=await self.simulate(OLD,fixtures,idx=17)
            self.assertEqual((len(before),empty,err[0]['error']),(4,b'','no_speech_onset'))
            now,pcm,ok=await self.simulate(NEW,fixtures,idx=17)
            self.assertEqual((now[:-1],pcm,ok[0]['attempts'],ok[0]['failed'],ok[0]['tail_cut']),(before,clip,5,False,False))
            self.assertEqual(now[-1]['text'],before[0]['text']);self.assertEqual([req['stop_silence_v1'][1] for req in now],[640]*4+[880])
    async def test_invalidated_before_extension(self):
        for change in ['shadow','replace','discard','interrupt','child','cancel']:
            with self.subTest(change=change):
                sent,pcm,_=await self.simulate(NEW,[r.QUIET]*4+[r.TONE],change)
                self.assertEqual((len(sent),pcm),(4,b''))
    async def test_bounded_and_no_duplicate(self):
        for fixtures,count,pcm in [([r.QUIET]*6,5,b''),([None]+[r.QUIET]*3+[r.TONE],4,b''),([(r.TONE,b'Q1NO'),r.TONE],1,r.TONE)]:
            sent,actual,_=await self.simulate(NEW,fixtures);self.assertEqual((len(sent),actual),(count,pcm))
        sent,pcm,_=await self.simulate(NEW,[r.QUIET]*4+[r.TONE],idx=0);self.assertEqual((len(sent),pcm),(4,b''))
if __name__=='__main__':unittest.main()
