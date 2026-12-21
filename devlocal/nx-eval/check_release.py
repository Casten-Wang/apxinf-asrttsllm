"""Run mock regressions against the actual selected app tree, independently of NX."""
import sys, asyncio, os, unittest, json
from types import SimpleNamespace as NS
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path('tts/extra').resolve()))
import check_j as audio
from llm import test_turn_commit as commit
from asr import test_long

def suite(arm):
    cfg=json.loads(Path(arm+'.json').read_text());d=Path('apps')/cfg['APP_VARIANT']/'gateway'
    src=d/'session_orchestrator.py';new=src.read_text();old=(audio.J/src.name).read_text()
    with patch.dict(os.environ,{**audio.BASE_ENV,**cfg},clear=True):
        asyncio.run(commit.exercise(commit.gateway(src),True))
        audio.boundaries((audio.J/'clause_splitter.py').read_text(),(d/'clause_splitter.py').read_text())
        original=audio.flow.methods
        def fixture(text):
            spec,session=original(text)
            session._trim_history_copy=staticmethod(list);session._use_kv=False
            session._abort_kv_request=lambda self,key:None
            return spec,session
        # The minimal legacy fixtures test strict discard on incomplete audio.
        with patch.dict(os.environ,{'TTS_HISTORY_AUDIO_NOTICE':'0'}), patch.object(audio.flow,'methods',fixture):
            asyncio.run(audio.compare_flow(old,new))
        # Legacy replay fixtures emit only a zero frame. Check compatibility, then
        # exercise both actual endpoints, including missing-status failures.
        with patch.dict(os.environ,{'TTS_COMPLETION_V1':'0'}):
            asyncio.run(audio.transport(old,new))
        if cfg.get('TTS_COMPLETION_V1')=='1':
            import check_completion as status
            def endpoints(root):return {f:(root/f).read_text() for f in (status.GW,status.WORKER)}
            with patch.dict(os.environ,{'TTS_HISTORY_AUDIO_NOTICE':'0'}):
                asyncio.run(status.run(endpoints(status.BASE),endpoints(d.parent)))
            if cfg.get('TTS_HISTORY_AUDIO_NOTICE')=='1':
                import check_history_audio as history
                import check_direct_cleanup as cleanup
                cls=history.tx.gateway(src)
                cls.worker=staticmethod(status.worker((d.parent/status.WORKER).read_text()))
                cls._spec_tts_loop.__globals__.update(np=status.np,AdaptiveClauseSplitter=status.Splitter,print=lambda *a,**k:None)
                async def actual_history():
                    await history.matrix(cls)
                    await history.faults(cls)
                    if 'stop_consumer = True' in new:
                        for op in ('sock_connect','sock_sendall','sock_recv'):
                            for stream in ('reset','error','eof_usage'):
                                for case in ('ok','incomplete','empty'):
                                    for kv in (False,True):
                                        await cleanup.race(cls,op,stream,case,kv,True)
                        print('Passed 54 direct races and following turns for',arm)
                async def bounded():await asyncio.wait_for(actual_history(),timeout=45)
                with patch.dict(os.environ,{**status.ENV,**cfg},clear=True):asyncio.run(bounded())
    fakes={'httpx':NS(AsyncClient=test_long.FakeClient,Timeout=lambda *a,**kw:None),'fastapi':NS(WebSocket=object),'turn_detector':NS(TurnDetector=object),'clause_splitter':NS(AdaptiveClauseSplitter=lambda **kw:object())}
    with patch.dict(sys.modules,fakes):
        import importlib.util
        spec=importlib.util.spec_from_file_location('session_orchestrator',src)
        gateway=importlib.util.module_from_spec(spec);sys.modules[spec.name]=gateway;spec.loader.exec_module(gateway)
        import test_barge
        with patch.object(test_long,'load_session',lambda:gateway.VoiceSession):
            tests=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromModule(m) for m in (test_long,test_barge))
            assert unittest.TextTestRunner().run(tests).wasSuccessful()
    print('PASS',arm,d)
if __name__=='__main__':suite(sys.argv[1] if len(sys.argv)>1 else 'M23K')
