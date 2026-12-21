"""N audio notice transaction, offline SSE, worker, WebSocket and cancellation tests.

Run python3 -B tts/extra/check_history_audio.py. No device, signals or sockets.
"""
import asyncio
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

import check_completion as wiretest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'llm'))
import test_turn_commit as tx

BASE = ROOT / 'apps/N'
GATE = 'TTS_HISTORY_AUDIO_NOTICE'
QUESTION = '记住我叫小明，我住在北京，不能吃香菜。'
NEXT = '我的忌口是什么？'
NOTICE = {'role':'assistant', 'content':'【系统状态】语音回复未播全或未确认播完。'}
USER = {'role':'user', 'content':QUESTION}
ANSWER = {'role':'assistant', 'content':tx.ANSWER}
MODES = ('direct', 'live', 'pre')


class UI:
    def __init__(self):
        self.events, self.audio = [], []
        self.block = self.fail = False
        self.enter, self.release = asyncio.Event(), asyncio.Event()

    async def send_text(self, msg):
        payload = json.loads(msg)
        if payload['type']=='llm_final':
            self.enter.set()
            if self.block: await self.release.wait()
            if self.fail: raise ConnectionResetError('UI closed')
        self.events.append(payload)

    async def send_bytes(self, packet): self.audio.append(packet[8:])

    @property
    def finals(self): return [e for e in self.events if e['type']=='llm_final']


def session(cls, stream, kv, sid='A'):
    s = tx.make_session(cls, stream, kv, sid)
    # Keep the real spec consumer, session methods and WS writes. The fixture's
    # no-TTS stubs are only appropriate for its isolated LLM transaction test.
    for name in ('_spec_tts_loop','send_json'): delattr(s,name)
    s.__dict__.update(_make_clause_splitter=wiretest.Splitter, _spec_max_clauses=1,
                      _spec_pcm_max_bytes=96000, _llm_stop_hold_clause=False,
                      _llm_stop_only_first=False, _llm_paused=False, llm_stop_path='',
                      _resume_audio_ms=0, tts_stream_addr=True, tts_stream_sr=24000,
                      _tts_stream_host='offline', _tts_stream_port=0, _echo_guard=False,
                      _ws_lock=asyncio.Lock(), ws=UI(), _set_state_nowait=lambda *a:None,
                      _tts_idle=asyncio.Event(), _tts_robust_candidates=lambda c:[c,c[:-1]+'！'])
    s._tts_idle.set()
    return s


async def run_turn(s, mode, case, user=QUESTION):
    wire = wiretest.Wire()
    wire.reset(s.worker, [case]* (2 if case=='empty' else 1), True, True)
    # Per-session transport namespace. Concurrent sessions never share packets.
    for name in ('_tts_stream_clause','_tts_stream_clause_robust'):
        func = getattr(type(s),name)
        env = dict(func.__globals__, socket=wire)
        proxy = wiretest.SimpleNamespace(**vars(asyncio))
        proxy.get_running_loop = lambda:wire
        env.update(asyncio=proxy)
        method = type(func)(func.__code__,env,func.__name__,func.__defaults__,func.__closure__)
        setattr(s,name,method.__get__(s))
    now = time.perf_counter()
    spec = None
    if mode == 'direct':
        s.epoch += 1
        coro = s._run_llm_and_tts(user,s.epoch,now,0)
    else:
        s._spec_asr_epoch = s.epoch
        s._spec_task = asyncio.get_running_loop().create_future()
        s._spec_task.set_result({'text':user})
        s._maybe_start_spec_turn()
        spec = s._spec_turn
        assert spec is not None
        if mode == 'pre':
            await spec.llm_task
            if spec.llm_error_pre is None: await spec.tts_task
        s.epoch += 1
        await s._cancel_active('new_turn',keep_spec=spec)
        ok,reason = s._spec_adopt_ok(spec,user,s.epoch)
        if not ok:
            assert reason=='pre_error',reason
            await s._drop_spec_turn(spec,'discard:pre_error')
            return
        coro = s._run_adopted_spec(spec,user,s.epoch,now,0,0)
    s._active_task = asyncio.current_task()
    try:
        await coro
    finally:
        # Match _run_full_turn's safety net when calling adoption directly.
        if spec is not None and s._spec_turn is spec:
            await s._drop_spec_turn(spec, reason='turn_finally', timeout=0.2)
        assert s._tts_inflight == 0


async def turn(*args):
    await asyncio.wait_for(asyncio.create_task(run_turn(*args)),timeout=3)


async def matrix(cls):
    n = chains = 0
    for kv in (False,True):
        for mode in MODES:
            for enabled in ('0','1'):
                for case in ('ok','incomplete','stall','exception','empty','short_body'):
                    s = session(cls,'ok',kv)
                    prev = copy.deepcopy(s.history)
                    with patch.dict(os.environ,{GATE:enabled}): await turn(s,mode,case)
                    n += 1
                    final, = s.ws.finals
                    assert final['text']==tx.ANSWER
                    metrics = final['metrics']
                    assert s._spec_turn is None
                    assert b''.join(s.ws.audio)=={'ok':wiretest.ALL,'stall':wiretest.TAIL,'empty':b''}.get(case,wiretest.PFX)
                    if case=='ok':
                        assert s.history[-2:]==[USER,ANSWER] and 'history_status' not in metrics
                        if kv: assert (s._kv_id,s._kv_turn)==('A',17)
                        continue
                    if kv: assert s._kv_id!='A' and s._kv_turn==0
                    assert metrics['tts_failed_clauses' if case=='empty' else 'tts_tail_cuts_clauses']==1
                    if enabled=='0':
                        assert s.history==prev and metrics['history_uncommitted'] is True
                        continue
                    assert s.history==[prev[0], *prev[3:], USER, NOTICE]
                    assert metrics['history_status']=='user_with_audio_notice' and 'history_uncommitted' not in metrics
                    assert tx.ANSWER not in str(s.history)
                    s._client = tx.HTTP('ok')
                    next_mode = {'direct':'live','live':'pre','pre':'direct'}[mode]
                    await turn(s,next_mode,'ok',NEXT)
                    req, = s._client.calls
                    assert req['messages'][-3:]==[USER,NOTICE,{'role':'user','content':NEXT}]
                    assert s.history[-4:]==[*req['messages'][-3:],ANSWER]
                    if kv: assert req['kv_reset'] and req['kv_turn']==1 and req['kv_session_id']!='A'
                    chains += 1
            # Even if the optional flag is set the original protocol is unchanged.
            s = session(cls,'ok',kv)
            with patch.dict(os.environ,{wiretest.FLAG:'0'}): await turn(s,mode,'incomplete')
            assert s.history[-2:]==[USER,ANSWER] and 'history_status' not in s.ws.finals[0]['metrics']
            n+=1
            s = session(cls,'ok',kv)
            long_user='很长的输入'*351
            await turn(s,mode,'incomplete',long_user)
            assert s.history[-2:]==[{'role':'user','content':long_user},NOTICE]
            n+=1
    print('Passed',n,'normal/partial/disabled/long turns and',chains,'next-turn chains')


async def faults(cls):
    n = 0
    for mode in MODES:
        for stream in ('reset','error','eof','eof_usage','empty','no_usage'):
            s = session(cls,stream,True)
            prev = copy.deepcopy(s.history)
            try: await turn(s,mode,'incomplete')
            except (ConnectionResetError,RuntimeError) as e:
                assert str(e) in ('mock reset after delta','server failure','LLM stream ended before [DONE]',
                                  'LLM stream ended before KV usage'),e
            assert not s.ws.finals and s.history==prev and s._kv_id!='A' and s._kv_turn==0
            assert s._spec_turn is None, (mode,stream,s._spec_turn.state,s._spec_turn.llm_task,s._spec_turn.tts_task)
            n+=1
        if mode!='pre':
            s = session(cls,'cancel',True)
            prev = copy.deepcopy(s.history)
            t = asyncio.create_task(run_turn(s,mode,'incomplete'))
            await s._client.started.wait()
            s.epoch+=1
            await s._cancel_active('client_barge_in')
            assert t.cancelled() and s.history==prev and not s.ws.finals
            n+=1
        s = session(cls,'ok',True)
        prev = copy.deepcopy(s.history)
        s.ws.fail=True
        try: await turn(s,mode,'incomplete')
        except ConnectionResetError as e: assert str(e)=='UI closed'
        else: raise AssertionError('final write failure swallowed')
        assert not s.ws.finals and s.history==prev and s._kv_id!='A'
        n+=1
        for effect in ('cancel','epoch','new_kv','owner','replace_spec'):
            if effect=='replace_spec' and mode=='direct':continue
            s = session(cls,'ok',True)
            prev = copy.deepcopy(s.history)
            s.ws.block=True
            t = asyncio.create_task(run_turn(s,mode,'incomplete'))
            await s.ws.enter.wait()
            assert s.history == prev
            if effect=='cancel':
                s.epoch+=1
                await s._cancel_active('client_barge_in')
                assert t.cancelled() and not s.ws.finals
            else:
                if effect=='epoch':s.epoch+=1
                if effect=='new_kv':s._kv_request()
                if effect=='owner':s._active_task=asyncio.current_task()
                if effect=='replace_spec':s._spec_turn=None
                s.ws.release.set()
                await t
            assert s.history==prev
            if effect=='new_kv': assert (s._kv_id,s._kv_turn)==('A',18)
            else: assert s._kv_id!='A' and s._kv_turn==0
            n+=1
    a,b=session(cls,'ok',True),session(cls,'ok',True,'B')
    await asyncio.gather(turn(a,'live','exception','甲的问题'),turn(b,'direct','ok','乙的问题'))
    assert a.history[-2:]==[{'role':'user','content':'甲的问题'},NOTICE] and a._kv_id!='A'
    assert b.history[-2:]==[{'role':'user','content':'乙的问题'},ANSWER] and (b._kv_id,b._kv_turn)==('B',17)
    print('Passed',n,'LLM/UI failures, cancellations, stale epochs, keys and owners, plus two concurrent sessions')


def main():
    original = (BASE/wiretest.GW).read_text()
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        target=Path(tmp)/wiretest.GW
        target.parent.mkdir()
        target.write_text(original)
        p=subprocess.run(['patch','-F','0','-p1','-i',str(HERE/'history_audio.patch')],cwd=tmp,check=True,capture_output=True,text=True)
        assert 'offset' not in p.stdout.lower() and 'fuzz' not in p.stdout.lower(), p.stdout
        compile(target.read_text(),str(target),'exec')
        cls=tx.gateway(target)
    cls.worker = staticmethod(wiretest.worker((BASE/wiretest.WORKER).read_text()))
    cls._spec_tts_loop.__globals__.update(np=wiretest.np,AdaptiveClauseSplitter=wiretest.Splitter,print=lambda *a,**k:None)
    async def exercise():
        await matrix(cls)
        await faults(cls)
    with patch.dict(os.environ,{**wiretest.ENV,'GW_HISTORY_TURNS':'16',wiretest.FLAG:'1',GATE:'1'},clear=True):
        async def run(): await asyncio.wait_for(exercise(),timeout=25)
        asyncio.run(run())
    assert (BASE/wiretest.GW).read_text()==original


if __name__=='__main__': main()
