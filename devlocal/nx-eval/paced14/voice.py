"""Run the frozen voice client. Cool between turns, outside all client timers."""
import asyncio,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from meeting10.meeting_probe import cooled

def reserve():
    mem={k:int(v.split()[0]) for k,v in (s.split(':',1) for s in Path('/proc/meminfo').read_text().splitlines())}
    return mem['MemAvailable'],mem['SwapFree']

async def run(client,sensor,read=reserve):
    original=client.turn
    initial=int((client.out/'memory.tsv').read_text().splitlines()[1].split()[2])
    async def paced(ws,c,tag,eos=False):
        elapsed,temp=await cooled(sensor)
        avail,swap=read()
        if avail<=2400*1024 or initial-swap>=32768:raise RuntimeError(('insufficient reserve',avail,initial-swap))
        with (client.out/'starts.jsonl').open('a') as f:
            print(json.dumps(dict(tag=tag,id=c['id'],eos=eos,temp_mC=temp,wait_s=elapsed,avail_kib=avail,swap_kib=swap,start=time.monotonic())),file=f)
        return await original(ws,c,tag,eos)
    client.turn=paced
    try:await client.main()
    finally:client.turn=original

if __name__=='__main__':
    import voice
    assert __debug__ and Path.cwd()==ROOT and Path(voice.__file__).resolve()==ROOT/'voice.py'
    meta=json.loads((voice.out/'invocation.json').read_text())
    assert meta['parts']=='all' and meta['commands']==[' '.join(sys.argv)]
    asyncio.run(run(voice,Path('/sys/class/thermal/thermal_zone8/temp')))
