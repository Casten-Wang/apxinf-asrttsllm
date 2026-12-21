"""Offline checks using the assembled gateway, synthetic ASR and PCM streams."""
import asyncio,os,sys,json,time,copy
from pathlib import Path
from unittest.mock import patch,AsyncMock
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from dialogue.capability.test_capability import new, load, fixture, tx, ROOT

async def exercise(cls):
    action=new(cls)._barge_route
    with patch.dict(os.environ,{'GW_BARGE_REPLY':'0'}):assert not new(cls)._barge_route
    assert new(cls,system_prompt='定制')._barge_route is None
    positives=['停一下。','停止','请停止！','算了，不用讲了。','不对，等等。','等一下','别说了','暂停','听一下。']
    for x in positives:
        assert action(x)[1]=='好的。'
        for y in ('“'+x+'”','不要'+x,'复述'+x,x+'继续讲',x.rstrip('。！')+'？','如果'+x):assert not action(y),y
    for x in ('天气怎么样？','先等等，换个话题','不对，明天再来','算了，帮我关灯','别停','不要停一下','嗯。','听一下音乐','不对。','请取消闹钟'):
        assert not action(x)
    n=0
    for interrupted in (False,True):
        for initial,final in [('停一下。','停一下。'),('停一下？','停一下。'),('停一下。','停一下？'),('停一下。','别停'),('嗯嗯','算了，不用讲了。'),('不对，等等。','不对，等等。'),('听一下。','听一下。'),('停一下。','换个问题，天气怎么样？')]:
            for buffered in (False,True):
                s=new(cls);old=copy.deepcopy(s.history)
                async def frames(clause,*args,**kw):yield fixture.PFX if clause==tx.ANSWER else fixture.ALL
                s._tts_stream_clause=frames
                if interrupted:s._cut_epoch=s.epoch
                s._spec_asr_epoch=s.epoch;s._spec_task=asyncio.get_running_loop().create_future();s._spec_task.set_result({'text':initial})
                s._maybe_start_spec_turn();spec=s._spec_turn
                assert (spec is None)==bool(interrupted and action(initial)),(initial,interrupted)
                if spec and buffered:await asyncio.gather(spec.llm_task,spec.tts_task)
                assert s.history==old and not s.ws.audio and not s.ws.events
                s.epoch+=1;s._active_task=asyncio.current_task();s._reset_vad_buffers()
                asr=asyncio.get_running_loop().create_future();asr.set_result({'text':final,'asr_ms':124})
                await s._run_full_turn([],s.epoch,time.perf_counter(),'explicit_eos',asr,spec,interrupted=interrupted)
                r,=s.ws.finals;m=r['metrics'];ack=interrupted and action(final)
                assert r['text']==('好的。' if ack else tx.ANSWER),r
                assert b''.join(s.ws.audio)==(fixture.ALL if ack else fixture.PFX)
                assert [v['content'] for v in s.history[-2:]]==[final,r['text']]
                if ack:
                    assert m['reply_source']=='local_barge' and m['barge_action']==ack[0] and not m['llm_generated'] and not m['tool_executed']
                    assert not m.get('llm_usage') and not m.get('llm_ttft_ms') and not m.get('spec_adopt') and not s._kv_turn
                else:assert 'reply_source' not in m
                n+=1
    print('ASR provisional/final transitions passed',n)
    for mode in ('speech','reset','manual','blip','standalone','noise','text'):
        s=new(cls);s._probe_barge=False;s._edge_noise_guard=False;s.td.process_vad_frame=lambda f:(1.,True)
        s.state='idle' if mode=='standalone' else 'speaking';s._cancel_active=AsyncMock();s._run_full_turn=AsyncMock();s._run_text_turn_guarded=AsyncMock()
        for _ in range(32):await s._process_frame(fixture.np.ones(256,dtype='int16'))
        assert (s._cut_epoch==s.epoch)==(mode!='standalone')
        s.state='listening'
        if mode in ('reset','manual','text'):
            await s.handle_control({'type':{'reset':'reset','manual':'barge_in','text':'text_turn'}[mode],'text':'停一下'})
            if mode=='text':await s._active_task
        elif mode=='blip':s._speech_buf=s._speech_buf[:1]
        elif mode=='noise':s._edge_noise_guard=True;s._edge_is_noise_like=lambda x:(True,0,0,0)
        await s._finalize_user_turn('explicit_eos')
        if s._active_task:await s._active_task
        assert s._cut_epoch is None
        if mode in ('reset','blip','noise'):s._run_full_turn.assert_not_called()
        else:assert s._run_full_turn.call_args.kwargs.get('interrupted',False)==(mode=='speech')
    print('7 capture and cancellation paths passed')
    for fault in ('epoch','cancel','exception'):
        s=new(cls);old=copy.deepcopy(s.history);s.ws.block=fault!='exception';s.ws.fail=not s.ws.block
        async def frames(*a,**kw):yield fixture.ALL
        s._tts_stream_clause=frames
        asr=asyncio.get_running_loop().create_future();asr.set_result({'text':'停一下。','asr_ms':1})
        task=s._active_task=asyncio.create_task(s._run_full_turn([],s.epoch,time.perf_counter(),'offline',asr,interrupted=True))
        await asyncio.wait_for(s.ws.enter.wait(),2)
        if fault=='cancel':task.cancel()
        if fault=='epoch':s.epoch+=1
        s.ws.release.set()
        try:await task
        except asyncio.CancelledError:assert fault=='cancel'
        assert s.history==old and not s._tts_inflight and not s._kv_turn
    print('3 acknowledgement delivery failures passed')
if __name__=='__main__':
    assert __debug__
    for name in sys.argv[1:] or ['F11','C11']:
        cfg=json.loads((ROOT/(name+'.json')).read_text())
        print('Verifying',name)
        with patch.dict(os.environ,{**fixture.ENV,**cfg,'LLM_PID_FILE':''},clear=True):
            asyncio.run(asyncio.wait_for(exercise(load(ROOT/'apps'/cfg['APP_VARIANT'])),timeout=25))
