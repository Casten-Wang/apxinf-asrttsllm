"""Replay only the first 640 ms. Report potential changes, not live latency."""
import hashlib,json,sys,unittest,os,asyncio,struct
from pathlib import Path as P
from unittest.mock import patch,Mock,AsyncMock
import numpy as np
root=P('apps/Quiet17').resolve()
sys.path[:0]=[str(root/'workers'),str(root/'gateway')]
import qwen3_tts_server as worker
# No VAD model, HTTP client or web server is used in these method-level tests.
with patch.dict(sys.modules,{name:Mock() for name in ('turn_detector','fastapi','httpx')}):
    import session_orchestrator as gateway
config=json.loads(P('Q17.json').read_text())

def examine(tag):
    directory=P('runs',tag);data=json.loads((directory/'results.json').read_text());result=[]
    for r in data['rows']:
        key=r['key'];pcm=(directory/'pcm'/f'{key}_0.pcm').read_bytes()
        assert hashlib.sha256(pcm).hexdigest()==r['sha256'] and 2*sum(r['packet_samples'])==len(pcm)
        limit=worker.QuietFirst(.01,640,1200);base=worker.SilenceLimit(.01,640,1200)
        arr=np.frombuffer(pcm,'<i2');offset=0;stopped=False;flag=False
        for size in r['packet_samples']:
            chunk=arr[offset:offset+size];offset+=size
            if not flag:
                try:limit.observe(chunk)
                except worker.GatewayCut as err:flag=str(err)=='quiet-first-400'
            try:base.observe(chunk)
            except worker.GatewayCut as err:
                stopped=str(err)=='no-onset';break
            if offset>=15360:break
        if flag:
            assert stopped and not base.voiced and offset==15360,(tag,key)
            result.append({'id':key,'pcm':r['sha256'],'has_later_activity':r['active_ms']>0,'original_next_packet_ms':r['arrivals_ms'][2]-r['arrivals_ms'][1]})
    return {'n':len(data['rows']),'hits':result}

class Tests(unittest.TestCase):
    def test_held(self):
        d=examine('hold08T23');self.assertEqual(d['n'],48);self.assertEqual(len(d['hits']),8)
        self.assertEqual({x['id'] for x in d['hits'] if x['has_later_activity']},{'h_num02','h_short03'})
    def test_archive(self):
        for tag in ['langT23','phraseT23','numbersT23','hold08B']:examine(tag)
    def test_threshold(self):
        for size,value,want in [(3840,16,True),(3840,-16,True),(3840,17,False),(3840,-32768,False),(3841,0,False),(0,0,False)]:
            lim=worker.QuietFirst(.01,640,1200);v=np.zeros(size,dtype='<i2');v[:1]=value;lim.observe(v)
            try:lim.observe(np.zeros(5760,dtype='<i2'))
            except worker.GatewayCut as e:self.assertEqual(str(e),'quiet-first-400');self.assertTrue(want)
            else:self.assertFalse(want)
    def test_opt_in(self):
        for cfg,opts,enabled in [({}, {},True),({'TTS_QUIET400':'0'},{},False),({'TTS_COMPLETION_V1':'0'},{},False),({}, {'quiet_first_v1':1},False),({}, {'stop_silence_v1':[.01,900,1200]},False),({}, {'completion_v1':False},False)]:
            conn=Mock();conn.recv.return_value=json.dumps(dict({'text':'继续','quiet_first_v1':True,'completion_v1':True,'stop_silence_v1':[.01,640,1200]},**opts)).encode()+b'\n'
            with patch.dict(os.environ,{**config,**cfg}):self.assertEqual(isinstance(worker.read_request(conn)[1],worker.QuietFirst),enabled)
    def test_gateway(self):
        async def run(candidates):
            session=gateway.VoiceSession.__new__(gateway.VoiceSession);session._tts_stream_host='localhost';session._tts_stream_port=18404;session._trace=False;session.tts_stream_sr=24000;session.epoch=1;session._tts_inflight=0;session._tts_idle=asyncio.Event();session._tts_idle.set()
            session._tts_robust_candidates=lambda text:candidates
            loop=asyncio.get_running_loop();sent=[];buf=bytearray();meta={}
            async def send(sock,b):
                sent.append(json.loads(b));quiet=len(sent)<len(candidates);arr=np.full(3840,0 if quiet else 2400,dtype='<i2')
                buf.extend(struct.pack('<I',arr.nbytes)+arr.tobytes()+bytes(4)+(b'Q1ST' if quiet else b'Q1OK'))
            async def receive(sock,n):
                out=bytes(buf[:n]);del buf[:n];return out
            with patch.dict(os.environ,config),patch.object(loop,'sock_connect',AsyncMock()),patch.object(loop,'sock_recv',receive),patch.object(loop,'sock_sendall',send),patch.object(gateway.socket,'socket',Mock()):
                data=b''.join([x async for x in session._tts_stream_clause_robust('继续',1,0,meta)])
            self.assertEqual(len(data),7680);self.assertFalse(meta['failed']);self.assertEqual(session._tts_inflight,0)
            self.assertEqual([r.get('quiet_first_v1',False) for r in sent],[i==0 and len(candidates)>1 for i in range(len(candidates))])
        for n in range(1,4):asyncio.run(run(['继续。','继续！','继续？'][:n]))

if __name__=='__main__':
    if sys.argv[1:]==['--audit']:
        assert __debug__;print(json.dumps({tag:examine(tag) for tag in ['langT23','phraseT23','numbersT23','hold08T23','hold08B']},indent=2))
    else:unittest.main()
