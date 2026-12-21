import asyncio,json,struct,unittest
from unittest.mock import patch,AsyncMock
from probe import inputs,sha
class Tests(unittest.IsolatedAsyncioTestCase):
    async def test_plan(self):
        p=list(inputs());self.assertEqual(len(p),28);self.assertEqual(p[0].data,p[-1].data)
        for sample in p[1:-1]:
            ws=AsyncMock()
            with patch('wire.asyncio.sleep',new=AsyncMock()):await sample.act(ws)
            r=sample.finish();self.assertTrue(r['passed']);self.assertEqual(r['sent_pcm_sha256'],sha(sample.data+bytes(76800)))
    async def test_leak(self):
        for message in (struct.pack('<IIh',1,24000,2000),json.dumps({'type':'asr_final','text':'你好'}),json.dumps({'type':'llm_delta'})):
            p=list(inputs())[1];p.ready_epoch=0;p.incoming(message);self.assertFalse(p.finish()['passed'])
if __name__=='__main__':unittest.main()
