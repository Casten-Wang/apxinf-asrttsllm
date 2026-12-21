"""Offline long-turn coverage against the actual candidate gateway."""
import asyncio,os,sys,unittest,json
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace as NS
from asr import test_long as t
import numpy as np
arm=sys.argv[1] if len(sys.argv)>1 else 'S23'
cfg=json.loads(Path(arm+'.json').read_text());src=Path('apps',cfg['APP_VARIANT'],t.MODULE)
class Tests(unittest.IsolatedAsyncioTestCase):
    setUp=t.LongTurn.setUp
    session=t.LongTurn.session
    @classmethod
    def setUpClass(cls):
        fake={'httpx':NS(AsyncClient=t.FakeClient,Timeout=lambda *a,**kw:None),'fastapi':NS(WebSocket=object),'turn_detector':NS(TurnDetector=object),'clause_splitter':NS(AdaptiveClauseSplitter=lambda **kw:object())}
        ns={'__name__':'prefix_test'}
        with patch.dict(sys.modules,fake):exec(compile(src.read_text(),str(src),'exec'),ns)
        cls.session_class=ns['VoiceSession']
    async def start(self,block=0):
        s=self.session(**{k:v for k,v in cfg.items() if k.startswith('ASR_')});s._client.block=block
        x=np.full(1750*256,1000,dtype=np.int16);x[222000:226000]=40
        await s.handle_pcm_chunk(x.tobytes());self.assertIsNotNone(s._prefix_task)
        if block==1:await asyncio.wait_for(s._client.entered.wait(),1)
        else:await s._prefix_task
        self.assertFalse(s.ws.of_type('asr_final'));s._run_llm_and_tts.assert_not_awaited()
        return s,x
    async def test_late_correction(self):
        s,x=await self.start();s._client.texts[1]='不对，请别开窗。'
        await t.frames(s,187,1414);await t.finalize(s)
        a,=s.ws.of_type('asr_final');self.assertIn('early_prefix_ms',a['asr_segments'][0]);self.assertEqual(a['text'],'请打开不对，请别开窗。')
        self.assertEqual(b''.join(s._client.audio),x.tobytes()+np.full(187*256,1414,np.int16).tobytes());s._run_llm_and_tts.assert_awaited_once()
        self.assertIsNone(s._prefix_task)
    async def test_reset_and_client_barge(self):
        for control in ('reset','barge_in'):
            s,_=await self.start(1);task=s._prefix_task
            await s.handle_control({'type':control});await asyncio.gather(task,return_exceptions=True)
            self.assertTrue(task.cancelled());self.assertIsNone(s._prefix_task);self.assertFalse(s._client.busy)
    async def test_mismatch(self):
        s,x=await self.start();x[0]=1;s._client.texts+=['窗户。'];s._client.reasons+=['eos']
        a=await s._post_asr(x,s._prefix_task);self.assertNotIn('early_prefix_ms',a['asr_segments'][0]);self.assertEqual(b''.join(s._client.audio[1:]),x.tobytes())
    async def test_reuse_spec(self):
        s,x=await self.start();await t.frames(s,125);await t.frames(s,2,0);await s._spec_task;await t.finalize(s)
        a,=s.ws.of_type('asr_final');self.assertIn('early_prefix_ms',a['asr_segments'][0]);self.assertEqual(len(s._client.audio),2)
    async def test_invalid_suffix(self):
        s,_=await self.start();s._client.reasons[1]='length';s._client.texts+=['请打开','坏'];s._client.reasons+=['eos','length']
        await t.frames(s,62);await t.finalize(s);self.assertFalse(s.ws.of_type('asr_final'));s._run_llm_and_tts.assert_not_awaited()
    async def test_pending_at_eos(self):
        for pauses in (0,2):
            s,x=await self.start(1);pending=s._prefix_task
            s._client.texts=['旧内容','改成','下午。'];s._client.reasons=['eos']*3
            if pauses:
                await t.frames(s,pauses,0);self.assertIsNotNone(s._spec_task)
                await asyncio.sleep(0)
            await t.finalize(s)
            self.assertTrue(pending.cancelled());self.assertFalse(s._client.busy)
            a,=s.ws.of_type('asr_final');self.assertEqual(a['text'],'改成下午。')
            self.assertEqual(b''.join(s._client.audio[1:]),x.tobytes()+bytes(512*pauses))
            s._run_llm_and_tts.assert_awaited_once()
    async def test_resume_during_suffix(self):
        s,x=await self.start();s._client.block=2
        s._client.texts+=['不对，是明天。'];s._client.reasons+=['eos']
        await t.frames(s,2,0);await asyncio.wait_for(s._client.entered.wait(),1)
        task=s._spec_task;await t.frames(s,80,1234)
        self.assertTrue(task.cancelled());self.assertFalse(s._client.busy)
        await t.finalize(s);a,=s.ws.of_type('asr_final')
        self.assertEqual(a['text'],'请打开不对，是明天。')
        self.assertEqual(s._client.audio[0]+s._client.audio[-1],x.tobytes()+bytes(1024)+np.full(80*256,1234,np.int16).tobytes())
        s._run_llm_and_tts.assert_awaited_once()
    async def test_reset_completed_prefix(self):
        s,_=await self.start();await s.handle_control({'type':'reset'})
        self.assertIsNone(s._prefix_task);await t.frames(s,60,1010);await t.finalize(s)
        a,=s.ws.of_type('asr_final');self.assertEqual(a['text'],'窗户。')
        self.assertEqual(s._client.audio[-1],np.full(60*256,1010,np.int16).tobytes())
    async def test_invalid_prefix(self):
        for text,reason in (('坏','length'),('','eos')):
            s=self.session(ASR_EARLY_PREFIX='1');s._client.texts=[text,'改成','明天。'];s._client.reasons=[reason,'eos','eos']
            x=np.full(1750*256,1100,np.int16);x[222000:226000]=60
            await s.handle_pcm_chunk(x.tobytes());self.assertIsNone(await s._prefix_task)
            await t.finalize(s);a,=s.ws.of_type('asr_final');self.assertEqual(a['text'],'改成明天。')
            self.assertEqual(b''.join(s._client.audio[1:]),x.tobytes());s._run_llm_and_tts.assert_awaited_once()
    async def test_no_valley(self):
        s=self.session(ASR_EARLY_PREFIX='1');await t.frames(s,1800);self.assertIsNone(s._prefix_task);await t.finalize(s);self.assertEqual(len(s._client.audio),2)
if __name__=='__main__':unittest.main(argv=[sys.argv[0]])
