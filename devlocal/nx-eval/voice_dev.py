"""Paced 16 ms speech at gateway; capture PCM, events, queue clock and onset."""
import asyncio,os,time,json,struct,sys,hashlib,re
from pathlib import Path as P
import numpy as np, soundfile as sf, websockets
from corpus import load,clean
out=P(os.environ['RUN_DIR']); clock=time.monotonic
cases=json.loads(P('catalog.json').read_text()); byid={c['id']:c for c in cases}
url='ws://127.0.0.1:18400/ws/voice'
def levels(x,sr):
    w=sr//100; y=x[:len(x)//w*w].astype(float).reshape(-1,w)/32768
    return np.flatnonzero(np.mean(y*y,axis=1)>.01**2)
def playback(packets):
    if not packets:return {}
    sr=packets[0][2]; assert sr==24000 and all(p[2]==sr for p in packets)
    x=np.frombuffer(b''.join(p[3] for p in packets),'<i2'); hits=levels(x,sr)
    onset=int(hits[0])*10 if len(hits) else None
    end=0; gaps=[]; pos=0; audible=None; timeline=[]
    for t,e,r,b in packets:
        if pos:gaps.append(max(0,t-end))
        begin=max(t,end) if pos else t; dur=len(b)*500/sr
        if onset is not None and pos<=onset<pos+dur: audible=begin+onset-pos
        end=begin+dur;pos+=dur;timeline.append([t,e,len(b)])
    return dict(pcm_ms=packets[0][0],voice_ms=audible,lead_ms=onset,play_end_ms=end,audio_ms=pos,stall_ms=sum(gaps),worst_ms=max(gaps,default=0),silence_ms=int((np.diff(hits).max()-1)*10) if len(hits)>1 else None,active_ms=len(hits)*10,clip=float(np.mean(np.abs(x.astype(float))>=32767)),timeline=timeline)
async def send(ws,x):
    start=clock(); late=0
    for i in range(0,len(x),256):
        target=start+min(i+256,len(x))/16000
        await asyncio.sleep(max(0,target-clock()));await ws.send(x[i:i+256].tobytes());late=max(late,clock()-target)
    return clock(),late*1000
async def turn(ws,c,tag,eos=False):
    interrupt=c['group']=='interrupt'; data=load(c['path']);assert hashlib.sha256(data.tobytes()).hexdigest()==c['sha256']
    x=load(clean/'w04_story.wav') if interrupt else data
    ev=[]; pcm=[]; first=asyncio.Event();done=asyncio.Event();barge=asyncio.Event(); start=clock()
    async def read():
        while True:
            v=await ws.recv(); t=clock()
            if isinstance(v,bytes):
                e,sr=struct.unpack_from('<II',v);pcm.append((t,e,sr,v[8:]));first.set()
            else:
                obj=json.loads(v);k=obj['type'];ev.append((t,obj))
                if k=='barge_in':barge.set()
                if k in ('llm_final','error'):done.set()
    task=asyncio.create_task(read()); inject=None; late=0; error=None
    try:
        await send(ws,np.zeros(3200,'<i2'));last,late=await send(ws,x)
        await send(ws,np.zeros(8000 if eos else 25600,'<i2'))
        if eos:await ws.send(json.dumps(dict(type='end_of_speech')))
        if interrupt:
            await asyncio.wait_for(first.wait(),6);await asyncio.sleep(.18)
            if c['id']=='echo':
                y=np.frombuffer(b''.join(p[3] for p in pcm),'<i2'); data=np.rint(np.interp(np.arange(0,min(len(y),24000),1.5),np.arange(len(y)),y)*.2512).astype('<i2')
            inject=clock();await send(ws,data);await send(ws,np.zeros(25600,'<i2'))
            if barge.is_set():await asyncio.sleep(.45)
            elif not done.is_set():await asyncio.wait_for(done.wait(),45)
        else:
            if not first.is_set() and not done.is_set() and not any(v['type']=='asr_final' for _,v in ev):
                for _ in range(40):
                    if first.is_set() or done.is_set() or any(v['type']=='asr_final' for _,v in ev):break
                    await asyncio.sleep(.1)
                else:raise TimeoutError('no turn')
            await asyncio.wait_for(done.wait(),70)
        await asyncio.sleep(.12)
    except Exception as ex:error=repr(ex)
    finally:
        task.cancel()
        try:await task
        except asyncio.CancelledError:pass
        except Exception as ex:error=repr(ex)
    def rel(t):return round((t-last)*1000,2)
    events=[[rel(t),v] for t,v in ev];trans=[v['text'] for t,v in ev if v['type']=='asr_final']; finals=[(t,v) for t,v in ev if v['type']=='llm_final']; bars=[(t,v) for t,v in ev if v['type']=='barge_in'];fail=[v for _,v in ev if v['type']=='error'];ans=finals[-1][1]['text'] if finals else ''
    record=dict(**c,tag=tag,eos=eos,late_ms=late,events=events,error=error or fail or None,asr=trans,reply=ans,barge=len(bars),final_ms=rel(finals[-1][0]) if finals else None,metrics=finals[-1][1].get('metrics') if finals else {},early=any(t<last-.08 and v['type']=='asr_final' for t,v in ev),replies=len(finals))
    if inject is not None:
        cut=next(((t,v) for t,v in bars if t>=inject),None);record.update(inject_ms=rel(inject),cut_ms=(cut[0]-inject)*1000 if cut else None,stale=sum(t>cut[0] and e<cut[1]['epoch'] for t,e,_,_ in pcm) if cut else None,active_at_inject=not any(t<inject for t,v in finals),inject_sec=len(data)/16000)
    if pcm:
        record.update(playback([(rel(t),e,r,b) for t,e,r,b in pcm]));sf.write(out/(tag+'.wav'),np.frombuffer(b''.join(p[3] for p in pcm),'<i2'),24000)
    return record
async def main():
    ws=None;session=None; datafile=out/'voice.jsonl'
    for arg in sys.argv[1:]:
        eos=arg.startswith('eos:');key=arg.split(':')[-1]
        if key=='mix':batch=[byid[k] for k in ['noise_white_s10_w00','noise_babble_s00_w03_fruits','noise_tv_s05_w00','noise_music_s00_n01_short_statement','reverb_rt80_w00_weather','echo_delay80ms_09db_w03_fruits','gain_m30db_w03_fruits','clip_hard20db_w00_weather','band_telephone_q_f09','drop_w03_fruits_150ms','gap_900ms_at450ms_w00_weather','hum_60hz_m18db_q_f09']]
        elif key=='real':batch=[x for x in cases if x['group']=='holdout' and x['condition'] in ('clean','lp800','noise0','mixed')];batch=[x for i,x in enumerate(batch) if i%16 in (0,5,10,15)]
        else:batch=[byid[key]] if key in byid else [x for x in cases if x['group']==key]
        assert batch,key
        for c in batch:
            tag=arg.replace(':','-')+'_'+c['id']; continuous=c['group'] in ('s1','s2')
            if not continuous or session!=c['group']:
                if ws:await ws.close()
                ws=await websockets.connect(url,max_size=2**25);assert json.loads(await asyncio.wait_for(ws.recv(),8))['type']=='ready';session=c['group']
            r=await turn(ws,c,tag,eos)
            with datafile.open('a') as f:print(json.dumps(r,ensure_ascii=False),file=f)
            print(tag, r.get('voice_ms'),r.get('stall_ms'),len(r['reply']),r['error'],r.get('cut_ms'),flush=True)
            if continuous and r['error']:print('session compromised',tag)
            if continuous and r.get('play_end_ms') and r.get('final_ms'):await asyncio.sleep(max(0,(r['play_end_ms']-r['final_ms'])/1000))
    if ws:await ws.close()
if __name__=='__main__':asyncio.run(main())
