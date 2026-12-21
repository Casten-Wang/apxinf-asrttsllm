"""Meeting-only branch of the normal client. One connection per speaker."""
from pathlib import Path
import asyncio,hashlib,json,sys,wave,time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
BASE=Path('asr/natural')

def digest(b):return hashlib.sha256(b).hexdigest()

def cases():
    rows=[]
    for item in map(json.loads,(BASE/'manifest.jsonl').read_text().splitlines()):
        path=BASE/item['wav']; assert digest(path.read_bytes())==item['sha256']
        with wave.open(str(path),'rb') as w:
            assert w.getparams()[:3]==(1,2,16000)
            pcm=w.readframes(w.getnframes());assert len(pcm)==2*w.getnframes() and len(pcm)/32000==item['duration_s']
        rows.append(dict(group='meeting',id=item['id'],path=str(path),sha256=digest(pcm),ref=item['text'],sec=item['duration_s'],speaker=item['speaker'],condition=item['condition']))
    assert len(rows)==len({r['speaker'] for r in rows})==len({r['id'] for r in rows})==9
    assert digest(json.dumps(rows,sort_keys=True).encode())=='d897ee99ae2838b659215e123ab90f25efda08113bb8523e6a3e9ba31990ff08'
    return rows

async def cooled(sensor,clock=time.monotonic,wait=asyncio.sleep):
    start=clock()
    while True:
        temp=int(sensor.read_text()); elapsed=clock()-start
        if not 10000<temp<84000 or elapsed>90:raise RuntimeError('temperature admission failed')
        if temp<=75800:break
        await wait(.5)
    return elapsed,temp

def guard_clients(rows):
    import voice
    assert Path(voice.__file__).resolve()==ROOT/'voice.py'
    meta=json.loads((voice.out/'invocation.json').read_text());assert meta['parts']=='all'
    assert sys.argv[1:]==[r['id'] for r in rows]
    assert not any(r['id'] in voice.byid for r in rows)
    voice.byid.update({r['id']:r for r in rows})
    (voice.out/'meeting.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
    original=voice.websockets.connect
    async def connect(*args,**kwargs):
        elapsed,temp=await cooled(Path('/sys/class/thermal/thermal_zone8/temp'))
        with (voice.out/'starts.jsonl').open('a') as f:print(json.dumps(dict(wait_s=elapsed,temp_mC=temp)),file=f)
        return await original(*args,**kwargs)
    voice.websockets.connect=connect
    try:asyncio.run(voice.main())
    finally:
        voice.websockets.connect=original
        for r in rows: del voice.byid[r['id']]

if __name__=='__main__':
    assert __debug__ and Path.cwd()==ROOT
    data=cases()
    if sys.argv[1:]==['--check']:
        print(len(data),sum(r['sec'] for r in data),digest(json.dumps(data,sort_keys=True).encode()))
    else:guard_clients(data)
