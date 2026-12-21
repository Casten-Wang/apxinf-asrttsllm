import asyncio,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path('apps/H/gateway').resolve()))
import numpy as np
from session_orchestrator import VoiceSession
class Checks(unittest.IsolatedAsyncioTestCase):
 async def test_decisions(self):
    for text,want in [('嗯。',False),('对。',False),('好的。',False),('请停止。',True),('取消。',True),('不对。',True),('今天',False),('',False)]:
        s=VoiceSession.__new__(VoiceSession);s._barge_probe=None;s._bg_tasks=set();s._speech_frames=11;s._speech_buf=[np.zeros(256,'<i2')]*15;s._edge_noise_guard=False
        async def mock(x):return {'text':text}
        s._spec_asr=mock;self.assertFalse(s._confirmed_barge());await asyncio.sleep(0);s._speech_frames=19;self.assertEqual(s._confirmed_barge(),want);s._clear_barge_probe();self.assertFalse(s._confirmed_barge())
 async def test_cancel(self):
    s=VoiceSession.__new__(VoiceSession);s._barge_probe=asyncio.create_task(asyncio.Event().wait());task=s._barge_probe;s._clear_barge_probe();await asyncio.sleep(0);self.assertTrue(task.cancelled());self.assertIsNone(s._barge_probe)
 async def test_preroll(self):
    s=VoiceSession.__new__(VoiceSession);s._barge_probe=None;s._probe_barge=True;s._speech_buf=[np.zeros(256,'<i2')]*27;s._buf_total_frames=27;s._speech_frames=23;s._in_speech=False;s._is_assistant_echo=lambda x:False
    s.td=type('Fake',(),{'process_vad_frame':lambda self,x:(0,0)})();await s._process_frame(s._speech_buf[-1]);self.assertEqual((len(s._speech_buf),s._buf_total_frames,s._speech_frames),(4,4,0))
if __name__=='__main__':unittest.main()
