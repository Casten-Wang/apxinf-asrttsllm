"""Run each gateway's own TTS transport against a local synthetic worker."""
import asyncio, contextlib, importlib.util, io, json, os, struct, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import clause_eval

async def exercise(arm, mode):
    calls=[]
    async def serve(reader,writer):
        try:
            obj=json.loads(await reader.readline());calls.append(obj['text'])
            pcm=b'\0\x08'*4800
            writer.write(struct.pack('<I',len(pcm))+pcm+bytes(4)+(b'Q1OK' if obj.get('completion_v1') else b''))
            await writer.drain()
        finally:
            writer.close();await writer.wait_closed()
    d=Path('apps',arm,'gateway')
    config=json.loads(Path('Z23.json').read_text()) if arm=='Z' else {}
    if arm!='A':config['TTS_ROBUST_STREAM']='1'
    fakes={'httpx':SimpleNamespace(), 'fastapi':SimpleNamespace(WebSocket=object),'turn_detector':SimpleNamespace(TurnDetector=object),'clause_splitter':SimpleNamespace(AdaptiveClauseSplitter=object)}
    with tempfile.TemporaryDirectory() as p,patch.dict(sys.modules,fakes),patch.dict(os.environ,config,clear=True):
        spec=importlib.util.spec_from_file_location('gw',d/'session_orchestrator.py');gw=importlib.util.module_from_spec(spec);sys.modules['gw']=gw;spec.loader.exec_module(gw)
        session=gw.VoiceSession.__new__(gw.VoiceSession)
        session._tts_inflight=0;session._tts_idle=asyncio.Event();session._tts_idle.set()
        session._trace=False;session.tts_stream_sr=24000
        async with await asyncio.start_server(serve,'127.0.0.1',0) as server:
            session._tts_stream_host,session._tts_stream_port=server.sockets[0].getsockname()
            with contextlib.redirect_stdout(io.StringIO()):
                r=await clause_eval.run(session,Path(p),mode)
        assert not r['issues'] and len(calls)==len(r['rows'])==len(r['texts'])
        assert all(row['active_ms']==200 and row['metadata']==(arm!='A') for row in r['rows'])
        print(arm,mode,len(calls),'OK')

async def main():
    for arm in ['A','B','Z']:
        for mode in ['dev','holdout']:await exercise(arm,mode)

if __name__=='__main__':asyncio.run(main())
