import os,sys,unittest,asyncio,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path('apps/C/gateway').resolve()))
import voice
from session_orchestrator import VoiceSession as Session
import numpy as np
class Test(unittest.TestCase):
 def test_playback(self):
    p=[(100,1,24000,bytes(4800)),(250,1,24000,np.full(2400,800,'<i2').tobytes())]
    d=voice.playback(p);self.assertEqual((d['stall_ms'],d['voice_ms'],d['play_end_ms']),(50,250,350))
    self.assertEqual(voice.playback([p[0]])['voice_ms'],None)
 def test_echo(self):
    b=np.full(2400,555,'<i2').tobytes();p=[(0,1,24000,b),(.3,2,24000,b)]
    x=voice.played(p,0,6400,1);self.assertEqual(len(x),6400);self.assertTrue(np.all(x[:1600]==555));self.assertFalse(np.any(x[1600:]))
 def test_trim(self):
    h=[dict(role='system',content='s')]+[dict(role=r,content='abc') for i in range(22) for r in ('user','assistant')]
    with patch.dict(os.environ,GW_HISTORY_TURNS='20'):
        self.assertEqual(len(Session._trim_history_copy(h)),41)
        self.assertEqual(Session._trim_history_copy(h+[dict(role='user',content='query')],9),[h[0],dict(role='user',content='query')]);self.assertEqual(len(h),45)
 def test_kv(self):
    s=Session.__new__(Session);s._use_kv=False;s._kv_id='k';s._kv_turn=0;self.assertEqual(s._kv_request(),{});s._use_kv=True;self.assertTrue(s._kv_request()['kv_reset']);self.assertEqual(s._kv_request(),dict(kv_reset=False,kv_session_id='k',kv_turn=2))
 def test_pause(self):
    s=Session.__new__(Session)
    with patch.dict(os.environ,TTS_INNER_PAUSE='1'):
        self.assertEqual(s._tts_robust_candidates('小明。记得你住在北京，')[:2],['小明，记得你住在北京。','小明。记得你住在北京。']);self.assertEqual(s._tts_robust_candidates('你好吗？')[0],'你好吗？')
 def test_real(self):
    async def fake(ws,c,tag,eos):self.seen.add((c['speaker'],c['condition']));return dict(error=None,reply='')
    class WS:
        async def close(self):pass
        async def recv(self):return '{"type":"ready"}'
    async def connect(*a,**kw):return WS()
    from tempfile import TemporaryDirectory
    self.seen=set()
    with TemporaryDirectory(dir=voice.out) as folder,patch.object(voice,'out',Path(folder)),patch.object(voice,'turn',fake),patch.object(voice.websockets,'connect',connect),patch.object(sys,'argv',['voice.py','real']):asyncio.run(voice.main())
    self.assertEqual(len(self.seen),32)
if __name__=='__main__':unittest.main()
