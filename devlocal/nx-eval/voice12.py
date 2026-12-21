"""Paced 16 ms speech at gateway; capture PCM, events, queue clock and onset."""
import asyncio,os,time,json,struct,sys,hashlib,re
from pathlib import Path as P
import numpy as np, soundfile as sf, websockets
from corpus import load,clean
out=P(os.environ['RUN_DIR']); clock=time.monotonic
cases=json.loads(P('catalog12.json').read_text()); byid={c['id']:c for c in cases}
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
def played(pcm,start,n,epoch):
    # Real-time 24 kHz playback queue, 16 kHz delayed microphone samples.
    at=start+np.arange(n)/16000
    y=np.zeros(n);end=-float('inf')
    for t,e,sr,b in pcm:
        if e!=epoch:continue
        begin=max(t,end);end=begin+len(b)/(2*sr)
        if end<=start or begin>=at[-1]+1/16000:continue
        mask=(at>=begin)&(at<end)
        a=np.frombuffer(b,'<i2')
        y[mask]=np.interp((at[mask]-begin)*sr,np.arange(len(a)),a)
    return np.rint(y).astype('<i2')
async def echo_send(ws,pcm,stamp):
    chunks=[]
    for i in range(64):
        await asyncio.sleep(max(0,stamp+(i+1)*.016-clock()))
        a=played(pcm,stamp+i*.016-.080,256,pcm[0][1])
        chunks.append(np.rint(a*.2512).astype('<i2'));await ws.send(chunks[-1].tobytes())
    return np.concatenate(chunks)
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
    task=asyncio.create_task(read()); inject=None; eos_sent=None; late=0; error=None; last=start; playing=False
    try:
        await send(ws,np.zeros(3200,'<i2'));last,late=await send(ws,x)
        if eos:
            # Pad just the final partial VAD frame. A fixed 500 ms tail would
            # frequently let the automatic endpoint win before push-to-talk release.
            assert not interrupt
            pad=(-3200-len(x))%256
            if pad:await send(ws,np.zeros(pad,'<i2'))
            await ws.send(json.dumps(dict(type='end_of_speech')));eos_sent=clock()
        elif not interrupt:await send(ws,np.zeros(25600,'<i2'))
        if interrupt:
            # Keep the simulated microphone live. Trigger only once playout has
            # reached an audible 32 ms interval at least 180 ms into the reply.
            for i in range(500):
                await asyncio.sleep(max(0,last+(i+1)*.016-clock()))
                await ws.send(bytes(512)); now=clock()
                if pcm and now-pcm[0][0]>=.18 and len(levels(played(pcm,now-.032,512,pcm[0][1]),16000)):
                    playing=not done.is_set();break
                if done.is_set():break
            if not playing:raise TimeoutError('no active playout')
            inject=clock()
            if c['id']=='echo':
                data=await echo_send(ws,pcm,inject);sf.write(out/(tag+'.inject.wav'),data,16000)
            else:await send(ws,data)
            await send(ws,np.zeros(25600,'<i2'))
            if barge.is_set():await asyncio.sleep(.45)
            elif not done.is_set():await asyncio.wait_for(done.wait(),70)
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
    if eos:
        record['eos_sent_ms']=rel(eos_sent) if eos_sent is not None else None
        record['eos_accepted']=len(trans)==1 and any(v.get('trigger')=='explicit_eos' for _,v in ev if v['type']=='asr_final')
    if inject is not None:
        cut=next(((t,v) for t,v in bars if t>=inject and v.get('reason')=='speech_barge_in'),None);record.update(inject_ms=rel(inject),cut_ms=(cut[0]-inject)*1000 if cut else None,stale=sum(t>cut[0] and e<cut[1]['epoch'] for t,e,_,_ in pcm) if cut else None,active_at_inject=playing,inject_sha256=hashlib.sha256(data.tobytes()).hexdigest(),source_sha256=hashlib.sha256(x.tobytes()).hexdigest(),inject_after_pcm_ms=(inject-pcm[0][0])*1000,inject_sec=len(data)/16000)
    epochs=list(dict.fromkeys(p[1] for p in pcm));record['multi_epoch']=len(epochs)>1
    if pcm:
        packets=[(rel(t),e,r,b) for t,e,r,b in pcm]
        record.update(playback([p for p in packets if p[1]==epochs[0]]))
        if len(epochs)>1:
            record['epoch_playback']={e:playback([p for p in packets if p[1]==e]) for e in epochs}
            record['timeline']=[[t,e,len(b)] for t,e,r,b in packets]
            record['audio_ms']=sum(len(b)/48 for t,e,r,b in packets)
        sf.write(out/(tag+'.wav'),np.frombuffer(b''.join(p[3] for p in pcm),'<i2'),24000)
    return record
async def main():
    ws=None;session=None; datafile=out/'voice.jsonl';bad=set();used=set()
    if datafile.exists():used={json.loads(l)['tag'] for l in datafile.read_text().splitlines()}
    for arg in sys.argv[1:]:
        eos=arg.startswith('eos:');key=arg.split(':')[-1]
        if key=='mix':batch=[byid[k] for k in ['noise_white_s10_w00','noise_babble_s00_w03_fruits','noise_tv_s05_w00','noise_music_s00_n01_short_statement','reverb_rt80_w00_weather','echo_delay80ms_09db_w03_fruits','gain_m30db_w03_fruits','clip_hard20db_w00_weather','band_telephone_q_f09','drop_w03_fruits_150ms','gap_900ms_at450ms_w00_weather','hum_60hz_m18db_q_f09']]
        elif key=='real':
            pool=[x for x in cases if x['group']=='holdout']
            speakers=list(dict.fromkeys(x['speaker'] for x in pool))
            chosen={next(x['id'].split('_')[0] for x in pool if x['speaker']==sp) for sp in speakers}
            batch=[x for x in pool if x['id'].split('_')[0] in chosen and x['condition'] in ('clean','lp800','noise0','mixed')]
            assert len(batch)==32
        else:batch=[byid[key]] if key in byid else [x for x in cases if x['group']==key]
        assert batch,key
        for c in batch:
            tag=arg.replace(':','-')+'_'+c['id']; continuous=c['group'] in ('s1','s2','turns12')
            base=tag;idx=1
            while tag in used:idx+=1;tag=f'{base}_r{idx}'
            used.add(tag)
            if not continuous or session!=c['group']:
                if ws:await ws.close()
                ws=await websockets.connect(url,max_size=2**25);assert json.loads(await asyncio.wait_for(ws.recv(),8))['type']=='ready';session=c['group']
            r=await turn(ws,c,tag,eos)
            r['compromised']=continuous and c['group'] in bad
            with datafile.open('a') as f:print(json.dumps(r,ensure_ascii=False),file=f)
            print(tag, r.get('voice_ms'),r.get('stall_ms'),len(r['reply']),r['error'],r.get('cut_ms'),flush=True)
            if continuous and (r['error'] or r['multi_epoch'] or len(r['asr'])!=1 or r['replies']!=1):
                print('session compromised',tag);bad.add(c['group']);await ws.close();ws=None;session=None
            if continuous and r.get('play_end_ms') and r.get('final_ms'):await asyncio.sleep(max(0,(r['play_end_ms']-r['final_ms'])/1000))
    if ws:await ws.close()
if __name__=='__main__':asyncio.run(main())
