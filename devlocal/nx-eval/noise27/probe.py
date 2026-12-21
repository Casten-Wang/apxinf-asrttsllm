"""Paced automatic endpoints on non-speech. Never run outside a guard batch."""
import asyncio, json, os, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from wire import Probe, URL, sha, SHORT
from meeting10.meeting_probe import cooled
from paced14.voice import reserve

class Background(Probe):
    async def act(self,ws):
        await self.binary(ws,self.data,'background')
        self.row['input_end_ms']=self.ms()
        await self.binary(ws,bytes(512*150),'tail')
        self.row['tail_end_ms']=self.ms()


def inputs():
    entry=next(v for v in json.loads(Path('catalog.json').read_text()) if v['id']==SHORT)
    pcm=Path('noise27/sentinel.pcm').read_bytes()
    assert sha(pcm)==entry['sha256']
    sentinel=pcm
    yield Probe('sentinel_pre',SHORT,entry['ref'],pcm)
    rows=json.loads(Path('noise27/inputs.json').read_text())
    assert len(rows)==26 and len({i['sha'] for i in rows})==26
    for row in rows:
        pcm=Path('noise27',row['name']+'.pcm').read_bytes()
        assert sha(pcm)==row['sha'] and len(pcm) in (24000,48000)
        yield Background('silence',row['name'],'',pcm)
    yield Probe('sentinel_post',SHORT,entry['ref'],sentinel)

async def run():
    import websockets
    out=Path(os.environ['RUN_DIR'])
    inv=json.loads((out/'invocation.json').read_text())
    assert inv['parts']=='all' and inv['commands']==['noise27/probe.py']
    start_swap=int((out/'memory.tsv').read_text().splitlines()[1].split()[2])
    options={'proxy':None} if int(websockets.__version__.split('.')[0])>=15 else {}
    async def connect(p):
        async with websockets.connect(URL,open_timeout=3,close_timeout=.4,max_size=512*1024,max_queue=8,compression=None,**options) as ws:
            await p.session(ws)
    with (out/'background.jsonl').open('x') as f:
        for p in inputs():
            elapsed,temp=await cooled(Path('/sys/class/thermal/thermal_zone8/temp'))
            available,swap=reserve()
            if available<=2400*1024 or start_swap-swap>=32768:raise RuntimeError('low reserve')
            p.start=time.monotonic()
            try:await asyncio.wait_for(connect(p),12)
            except Exception as exc:p.row['errors'].append(repr(exc)[:300])
            row=p.finish()
            row.update(temp_mC=temp,wait_s=elapsed,available_kib=available)
            print(json.dumps(row,ensure_ascii=False),file=f,flush=True)
            print(row['case'],row['source'],row['passed'],row['errors'],flush=True)
            if p.mode!='silence' and not row['passed']:raise RuntimeError('sentinel failed')

if __name__=='__main__':
    assert __debug__ and Path.cwd()==ROOT
    asyncio.run(run())
