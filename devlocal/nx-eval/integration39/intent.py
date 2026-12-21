"""Paired intervention: 256 ms of speech and the same 64 ms leading context.
One partial request at most, no new transcript committed, same 29-frame fallback.
"""
from pathlib import Path as P
import sys,json,difflib,os,unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
sys.path[:0]=[str(P(__file__).resolve().parents[1]/'asr'),str(P(__file__).resolve().parents[1])]
import test_barge_probe as bt
from matched import identity
src=P('apps/Edge28');dst=P('apps/Intent39');mod=P('gateway/session_orchestrator.py')

def expected():
    data={f.relative_to(src):f.read_bytes() for f in src.rglob('*') if f.is_file() and '__pycache__' not in f.parts}
    old=data[mod].decode();text=old
    for a,b in [('self._speech_frames == 11 and not self._barge_probe','self._speech_frames == 16 and not self._barge_probe'),('np.concatenate(self._speech_buf[-15:])','np.concatenate(self._speech_buf[-20:])'),('(?:停|取消|暂停|等等|等一下|等会|换|别|不对|不要|打住|错了|重来|重新)',r'(?:停|取消|暂停|等等|等一下|等会|换|别|不对|不要|打住|错了|重来|重新|算了(?=$|[，,。！!. ]))')]:
        assert text.count(a)==1,a
        text=text.replace(a,b)
    compile(text,str(mod),'exec');data[mod]=text.encode()
    files={dst/f:x for f,x in data.items()}
    files[P('integration39/intent.patch')]=''.join(difflib.unified_diff(old.splitlines(True),text.splitlines(True),'a/'+str(mod),'b/'+str(mod))).encode()
    files[P('F39.json')]=(json.dumps(dict(json.loads(P('F32.json').read_bytes()),APP_VARIANT=dst.name),sort_keys=True,indent=2)+'\n').encode()
    return files

def build():
    for f,b in expected().items():
        if not f.exists():
            f.parent.mkdir(exist_ok=True,parents=True)
            with f.open('xb') as fp:fp.write(b)
        assert f.read_bytes()==b

def load(root):
    stubs={'httpx':NS(AsyncClient=bt.FakeClient,Timeout=lambda *a,**kw:None),'fastapi':NS(WebSocket=object),'turn_detector':NS(TurnDetector=object),'clause_splitter':NS(AdaptiveClauseSplitter=lambda **kw:object())}
    ns={'__name__':'offline_gateway'}
    with patch.dict(sys.modules,stubs):exec(compile((root/mod).read_bytes(),str(root/mod),'exec'),ns)
    return ns['VoiceSession']

class Check(unittest.IsolatedAsyncioTestCase):
    trial=bt.BargeProbe.trial
    async def test_fast(self):
        for answer in ('算了。','算了，别说了。','请停一下。','不对。','换个话题。','等等。'):
            r,_=await self.trial(load(dst),False,answer=answer)
            self.assertEqual((r[1],r[2],r[5],r[6]),(2,17,[16*bt.HOP],True))
    async def test_negative(self):
        for answer in ('嗯。','好的。','好啊。','对。','青衣。','算。','算了多少？','不。','啊。','  '):
            r,_=await self.trial(load(dst),False,n=26,answer=answer)
            self.assertEqual((r[1],r[2],r[6]),(1,0,True))
    async def test_fallback(self):
        for opts in ({'slow':True},{'intent':False},{'answer':'好啊。'}):
            r,_=await self.trial(load(dst),False,**opts)
            self.assertEqual((r[1],r[2],r[6]),(2,29,True))
    async def test_reset(self):
        for opts in ({'echo':True,'slow':True},{'n':15},{'prob_min':.95}):
            r,_=await self.trial(load(dst),False,answer='算了。',**dict({'n':26},**opts))
            self.assertEqual((r[1],r[2],r[6]),(1,0,True))
    async def test_base(self):
        r,_=await self.trial(load(src),False,answer='不对。');self.assertEqual(r[2],12)
        r,_=await self.trial(load(src),False,answer='算了。');self.assertEqual(r[2],29)

def verify():
    for f,b in expected().items():assert f.read_bytes()==b
    a,u=identity(P('runs/fitF32'),'F32');b,v=identity(P('runs/fitF39'),'F39')
    assert {k for k in a.keys()|b.keys() if a.get(k)!=b.get(k)}=={'APP_VARIANT','QWEN3_ASR_PY_ROOT'}
    def clean(d):return {k.replace('/Edge28/','/Intent39/'):x for k,x in d.items() if P(k).name not in ('F32.json','F39.json',mod.name)}
    assert clean(u)==clean(v)
    def answers(f):return [(x['id'],x['asr'],x['reply']) for x in map(json.loads,P('runs',f,'voice.jsonl').read_text().splitlines())]
    assert answers('fitF39')==answers('fitF32')[:3]

if __name__=='__main__':
    assert __debug__
    if sys.argv[1:]==['verify']:verify()
    else:build();unittest.main()
