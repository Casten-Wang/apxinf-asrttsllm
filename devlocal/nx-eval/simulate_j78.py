#!/usr/bin/env python3
import json, os, sys, types
from pathlib import Path
ROOT=Path(__file__).resolve().parent
APP=ROOT/'apps'/'Joint78'
sys.path.insert(0,str(APP/'gateway'))
sys.path.insert(0,str(APP/'workers'))

def stub(name, **attrs):
    if name in sys.modules: return sys.modules[name]
    m=types.ModuleType(name)
    for k,v in attrs.items(): setattr(m,k,v)
    sys.modules[name]=m; return m

class _DummyWS: pass
class _DummyApp:
    def __init__(self,*a,**k): pass
    def websocket(self,*a,**k): return lambda f:f
    def get(self,*a,**k): return lambda f:f
    def post(self,*a,**k): return lambda f:f
    def on_event(self,*a,**k): return lambda f:f
    def add_middleware(self,*a,**k): pass
    def mount(self,*a,**k): pass

stub('httpx', AsyncClient=object, Client=object, Timeout=object, Limits=object)
stub('fastapi', FastAPI=_DummyApp, WebSocket=_DummyWS, WebSocketDisconnect=Exception, HTTPException=Exception, Request=object, Response=object, File=object, Form=object)
stub('fastapi.responses', JSONResponse=object, StreamingResponse=object, FileResponse=object)
stub('fastapi.staticfiles', StaticFiles=object)
stub('fastapi.middleware', BaseHTTPMiddleware=object)
stub('fastapi.middleware.cors', CORSMiddleware=object)
stub('uvicorn', run=object, Config=object, Server=object)
stub('onnxruntime', InferenceSession=object, SessionOptions=object, GraphOptimizationLevel=object)
stub('ten_vad', TenVad=object)
stub('websockets', connect=object, serve=object)
import session_orchestrator as so
from clause_splitter import AdaptiveClauseSplitter

# env from actual j77d plus J78 overrides
env=json.loads((ROOT/'runs'/'j77d'/'env.json').read_text())
for k in ('TTS_TEXT_SAFE','TTS_INNER_PAUSE','TTS_KEEP_JOINED','TTS_PROTECT_NUMBERS','TTS_CAND_PRIORITY','CLAUSE_CONT_PUNCT','TTS_ROBUST_STREAM','TTS_PUNCT_DEDUP'):
    if k in env: os.environ[k]=env[k]
for k in ('CLAUSE_NEXT_MIN_CHARS','CLAUSE_NEXT_SOFT_MIN_CHARS','CLAUSE_SECOND_SOFT_MIN_CHARS','CLAUSE_SECOND_BANG','CLAUSE_QUOTE_FIRST','CLAUSE_LIST_LABELS','CLAUSE_AVOID_DANGLING'):
    if k in env: os.environ[k]=env[k]
j78=json.loads((ROOT/'J78.json').read_text())
for k in ('CLAUSE_NEXT_MIN_CHARS','CLAUSE_NEXT_SOFT_MIN_CHARS','CLAUSE_SECOND_SOFT_MIN_CHARS'):
    os.environ[k]=j78[k]

sess=so.VoiceSession.__new__(so.VoiceSession)
out={}
for l in open(ROOT/'runs'/'j77d'/'voice.jsonl'):
    e=json.loads(l)
    deltas=[ev['delta'] for t,ev in e['events'] if ev.get('type')=='llm_delta']
    sp=AdaptiveClauseSplitter(first_min_chars=int(os.environ.get('CLAUSE_FIRST_MIN_CHARS','3')),
        first_max_chars=int(os.environ.get('CLAUSE_FIRST_MAX_CHARS','6')),
        next_min_chars=int(os.environ.get('CLAUSE_NEXT_MIN_CHARS','18')),
        next_max_chars=int(os.environ.get('CLAUSE_NEXT_MAX_CHARS','48')),
        punct_only=os.environ.get('CLAUSE_PUNCT_ONLY','0')=='1',
        hard_extra=int(os.environ.get('CLAUSE_HARD_EXTRA','8')),
        avoid_dangling=os.environ.get('CLAUSE_AVOID_DANGLING','1')=='1')
    clauses=[]
    for d in deltas: clauses += sp.feed(d)
    tail=sp.flush()
    if tail: clauses.append(tail)
    rows=[]
    for c in clauses:
        cands=sess._tts_robust_candidates(c)
        rows.append({'clause':str(c),'needs_continuation':bool(getattr(c,'needs_continuation',False)),
                     'tts_text':cands[0],'candidates':cands[:4]})
    out[e['id']]={'reply':e['reply'],'clauses':rows}
    print(e['id'], [(r['clause'],r['tts_text']) for r in rows])
open(ROOT/'j78_clauses.json','w').write(json.dumps(out, ensure_ascii=False, indent=1)+'\n')
