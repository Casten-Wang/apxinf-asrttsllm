"""NX diagnostic. Send the public cancel command on the first actual retry packet."""
import asyncio, hashlib, json, os, struct, sys, time, wave
from pathlib import Path as P
ROOT=P(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
MARK='[gw-tts] late-retry clause=17 adopted=1 budget_ms=880'
CASE='w06_long_input'
FOLLOW='w00_weather'

def validate(r):
    packets=r['packets'];events=r['events'];trigger=r['trigger'];ack=r['ack']
    assert r['markers']==1 and 0<trigger<ack and r['sent_ms']<=r['ack_ms']
    cs=[x for x in events if x['type']=='tts_clause']
    assert [x['clause_idx'] for x in cs]==list(range(17)) and all(not x['failed'] and not x['tail_cut'] for x in cs)
    epoch=cs[-1]['epoch'];assert all(x['epoch']==epoch for x in cs)
    assert [x['type'] for x in events if x['type'] in ('barge_in','error','llm_final')]==['barge_in']
    assert events[-1]['reason']=='client_barge_in' and events[-1]['epoch']>epoch
    assert all(x['epoch']==epoch and x['size']>0 and x['order']<ack for x in packets)
    prior=[x for x in packets if x['order']<cs[-1]['order']]
    assert sum(x['size'] for x in prior)==sum(round(x['audio_ms']*24)*2 for x in cs)
    assert [x['order'] for x in packets if x['order']>cs[-1]['order'] and x['active']][0]==trigger
    assert any(x['order']==trigger and x['active'] for x in packets)
    f=r['follow'];assert not f['error'] and f['replies']==1 and f['voice_ms'] and not f['multi_epoch'] and not f['barge']
    assert f['timeline'] and f['metrics']['epoch']>epoch and all(p[1]==f['metrics']['epoch'] for p in f['timeline'])
    assert all(x.get('epoch',epoch+1)>epoch for _,x in f['events'] if x['type']!='state')
    assert len(f['asr'])==1 and '天气' in f['asr'][0] and '天气' in f['reply']
    assert all(not x['failed'] and not x['tail_cut'] for _,x in f['events'] if x['type']=='tts_clause')

async def test(v,ws,output):
    import numpy as np
    row=v.byid[CASE];samples=v.load(row['path']);assert hashlib.sha256(samples.tobytes()).hexdigest()==row['sha256']
    async def send_input():
        await v.send(ws,np.zeros(3200,'<i2'));await v.send(ws,samples);await v.send(ws,np.zeros(25600,'<i2'))
    task=asyncio.create_task(send_input());start=time.monotonic();pcm=[];events=[];packets=[]
    def elapsed():return (time.monotonic()-start)*1000
    ready=False;trigger=None;order=0
    try:
        while True:
            frame=await ws.recv();order+=1;t=elapsed()
            if isinstance(frame,bytes):
                epoch,sr=struct.unpack_from('<II',frame);assert sr==24000
                data=frame[8:];pcm.append(data)
                p=dict(order=order,t=t,size=len(data),epoch=epoch,active=bool(len(v.levels(np.frombuffer(data,'<i2'),sr))))
                packets.append(p)
                if ready and trigger is None and p['active']:
                    markers=(output/'gw.log').read_text().count(MARK)
                    assert markers==1,'no fifth attempt at trigger'
                    trigger=order;sent=elapsed();await ws.send(json.dumps(dict(type='barge_in')))
            else:
                obj=json.loads(frame);events.append(dict(obj,order=order,t=t))
                if obj['type']=='tts_clause' and obj['clause_idx']==16:ready=True
                if obj['type']=='barge_in':
                    assert trigger is not None,'unexpected cut before retry audio'
                    break
                if obj['type'] in ('llm_final','error') or (obj['type']=='tts_clause' and obj['clause_idx']>=17):
                    raise AssertionError('retry not interrupted before completion')
        await task
    finally:
        if not task.done():task.cancel()
        await asyncio.gather(task,return_exceptions=True)
    rec=dict(case=CASE,sha256=row['sha256'],events=events,packets=packets,markers=markers,trigger=trigger,ack=order,sent_ms=sent,ack_ms=t)
    # Start the existing receiver immediately. Any post-ack packets stay on this socket.
    rec['follow']=await v.turn(ws,v.byid[FOLLOW],'followC')
    with wave.open(str(output/'sent57.wav'),'wb') as w:
        w.setparams((1,2,24000,0,'NONE','NONE'));w.writeframes(b''.join(pcm))
    with (output/'cancel.json').open('x') as f:json.dump(rec,f,ensure_ascii=False,allow_nan=False)
    validate(rec);print('cancel acknowledged after',round(t-sent,2),'ms. Follow-up:',rec['follow']['reply'])

async def run():
    import voice as v
    from paced14.voice import reserve,cooled
    assert P.cwd()==ROOT and v.out.name.startswith('cut') and os.environ['TTS_LATE_ONSET_RETRY']=='1'
    wait,temp=await cooled(P('/sys/class/thermal/thermal_zone8/temp'));avail,swap=reserve()
    initial=int((v.out/'memory.tsv').read_text().splitlines()[1].split()[2]);print('start',wait,temp,avail,swap)
    assert avail>2400*1024 and initial-swap<32768 and temp<=75800
    async with v.websockets.connect(v.url,max_size=2**25) as ws:
        assert json.loads(await asyncio.wait_for(ws.recv(),8))['type']=='ready'
        await asyncio.wait_for(test(v,ws,v.out),110)
if __name__=='__main__':
    if not __debug__:raise RuntimeError('requires assertions')
    asyncio.run(run())
