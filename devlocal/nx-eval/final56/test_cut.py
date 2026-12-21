import sys,unittest,json,struct,asyncio,wave,hashlib,types
from pathlib import Path as P
from unittest.mock import patch
import numpy as np
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final56 import cut as c
class TestCut(unittest.IsolatedAsyncioTestCase):
    async def replay(self,fail=''):
        src=P('runs/late47-common');r=next(r for r in map(json.loads,(src/'voice.jsonl').read_text().splitlines()) if r['id']==c.CASE)
        f=json.loads((src/'voice.jsonl').read_text().splitlines()[0]);f['metrics']['epoch']=3
        for _,x in f['events']:x['epoch']=3
        for x in f['timeline']:x[1]=3
        messages=[];tone=b'\x00\x08'*2400;sent=[]
        def packet(body):return struct.pack('<II',1,24000)+body
        with wave.open(str(src/(r['tag']+'.wav')),'rb') as w:
            for _,e in r['events']:
                if e['type']=='tts_clause':
                    if e['clause_idx']==17:break
                    messages.append(packet(w.readframes(round(e['audio_ms']*24))))
                messages.append(json.dumps(e))
        messages.extend([packet(bytes(len(tone))),packet(tone),json.dumps(dict(type='barge_in',epoch=2,reason='client_barge_in'))])
        if fail=='stale':f['timeline'][0][1]=1
        if fail=='repeat':f['barge']=1
        if fail=='no_ack':messages[-1]=json.dumps(dict(type='error'))
        if fail=='no_speech':messages[-2]=packet(bytes(len(tone)))
        async def recv():return messages.pop(0)
        async def send(x):sent.append(json.loads(x))
        data=np.zeros(3200,'<i2')
        async def dummy(*args):pass
        async def follow(*args):return f
        v=types.SimpleNamespace(byid={c.CASE:dict(path='',sha256=hashlib.sha256(data.tobytes()).hexdigest()),c.FOLLOW:{}},load=lambda path:data,send=dummy,levels=lambda x,sr:[1] if x.any() else [],turn=follow)
        with patch.object(P,'read_text',return_value='' if fail=='no_marker' else c.MARK),patch.object(P,'open',unittest.mock.mock_open()),patch.object(wave,'open',unittest.mock.MagicMock()):
            await c.test(v,types.SimpleNamespace(recv=recv,send=send),P('offline'))
        self.assertEqual(sent,[dict(type='barge_in')]);self.assertFalse(messages)
    async def test_clean(self):await self.replay()
    async def test_invalid(self):
        for key in ('stale','repeat','no_ack','no_marker','no_speech'):
            with self.subTest(key=key),self.assertRaises(AssertionError):await self.replay(key)
if __name__=='__main__':unittest.main()
