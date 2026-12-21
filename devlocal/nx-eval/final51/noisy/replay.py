"""Acoustic counterfactual only. No network, speculative decoding or playout."""
import asyncio, json, os, sys, hashlib, types
from unittest.mock import Mock, patch
import numpy as np
from make_patch import HERE, ROOT, GATEWAY, FLAG, BASE, candidate, diff
sys.path[:0] = [str(HERE/'deps'), str(ROOT), str(ROOT/GATEWAY.parent)]
from ten_vad import TenVad
from bundle.wavlib import read_wav_any

RUN = ROOT/'runs/wide41F-extra'
read = lambda p: json.loads(p.read_bytes())
sha = lambda data: hashlib.sha256(data).hexdigest()
config = read(RUN/'env.json')
index = read(ROOT/'inputs15/index.json')
cat = {c['id']:c for c in read(ROOT/'catalog.json')}
key = 'noise_white_s00_w_10s'
board = next(r for r in map(json.loads,(RUN/'voice.jsonl').read_text().splitlines()) if r['id']==key)
assert board['sha256']==index[key]['sha256'] and not board['eos']
assert next(v for k,v in read(RUN/'sha.json').items() if k.endswith(str(GATEWAY)))==sha(BASE.encode())
assert (HERE/'continuation.patch').read_text()==diff()

def pcm(k):
    meta = index[k]
    f = ROOT/meta['local']
    assert sha(f.read_bytes())==meta['wav_sha256']
    x,s,_ = read_wav_any(f)
    if s!=16000:
        x=np.interp(np.arange(round(len(x)*16000/s))*s/16000,np.arange(len(x)),x)
    x=np.clip(np.rint(x*32768),-32768,32767).astype('<i2')
    assert sha(x)==cat[k]['sha256']==meta['sha256']
    return x

def engine(source):
    # Preserve session constructor, PCM frame handling, state machine, guards,
    # latch and endpoint logic. Only replace the async ASR task with a timestamp.
    op = 'self._spec_task = asyncio.create_task(self._spec_asr(audio_s16, self._prefix_task))'
    assert source.count(op)==2
    source=source.replace(op,'self._spec_task = self.frame_number')
    ns={'__name__':'offline_session'}
    with patch.dict(sys.modules,{k:Mock() for k in ('httpx','fastapi','turn_detector')}):
        exec(compile(source,str(GATEWAY),'exec'),ns)
    class Replay(ns['VoiceSession']):
        def __init__(self, tier, delay):
            td=types.SimpleNamespace(hop_size=256,process_vad_frame=lambda x:self.raw)
            super().__init__(None,td,'','','')
            self.tier, self.delay=tier,delay
            self._prefix_enabled=False
            self.onsets=[];self.ends=[];self.latches=[];self.promoted=[];self.launches=0;self.deferred=[]
        def _defer_noisy_cut(self,threshold):
            held=super()._defer_noisy_cut(threshold)
            if held:self.deferred.append(self.ms)
            return held
        def _maybe_start_spec_turn(self): pass
        def _is_assistant_echo(self,x): return False
        async def _drop_spec(self,reason): self._spec_task=None
        async def _set_state(self,state,**kw):
            self.state=state
            self.onsets.append([self.ms,kw['vad_prob']])
        def _text_endpoint_poll(self):
            if self._spec_task is None or self.frame_number-self._spec_task<self.delay:
                return None,0
            return self.tier,getattr(self,'_text_ep_'+self.tier+'_frames')
        async def _finalize_user_turn(self,trigger):
            buf=np.concatenate(self._speech_buf)
            hit,flat,zcr,n=self._edge_input_noise(buf)
            self.ends.append(dict(ms=self.ms,trigger=trigger,accepted=bool(len(buf)>=3200 and not hit),
                                  latched=self._edge_noise_latched,flat=round(flat,3),zcr=round(zcr,3)))
            self._spec_task=None
            self._reset_vad_buffers()
            self.state='idle'  # no synthetic playback or barge-in after a cut
        async def run(self,frames,vad):
            for i,(frame,self.raw) in enumerate(zip(frames,vad)):
                self.frame_number=i; self.ms=(i+1)*16-200
                prev,latch=self._spec_task,self._edge_noise_latched
                await self._process_frame(frame)
                if prev is None and self._spec_task is not None:self.launches+=1
                if not latch and self._edge_noise_latched:self.latches.append(self.ms)
                if not self.raw[1] and self._in_speech and not self._silence_frames:self.promoted.append(self.ms)
            return dict(onsets=self.onsets,ends=self.ends,latched=self.latches,extra=self.promoted,
                        pending=self._in_speech,spec=self.launches,deferred=self.deferred)
    return Replay

Original=engine(BASE);Trial=engine(candidate())

def frames_for(x,tail):
    data=np.concatenate((np.zeros(3200,'<i2'),x,tail))
    frames=data[:len(data)//256*256].reshape(-1,256)
    v=TenVad(256,.5)
    return frames,[v.process(f) for f in frames]

def intervals(vad):
    quiet=np.array([not hit for p,hit in vad],int)
    return [[int(i)*16-200,int(j)*16-200,int(j-i)] for i,j in
            np.where(np.diff(np.r_[0,quiet,0]))[0].reshape(-1,2) if j-i>=2]

async def run_one(k,x,group,tail=None,tiers=('neutral',)):
    if tail is None:tail=np.zeros(25600,'<i2')
    frames,vad=frames_for(x,tail)
    for tier in tiers:
        result=dict(id=k,group=group,tier=tier,sha=sha(x),ms=len(x)/16)
        for arm,cls,flag in [('base',Original,'0'),('off',Trial,'0'),('on',Trial,'1')]:
            os.environ[FLAG]=flag
            result[arm]=await cls(tier,12).run(frames,vad)
        assert result.pop('off')==result['base'],k
        if k==key:result['raw_quiet']=intervals(vad)
        yield result

def mix(x,snr,seed):
    # Entire-clip RMS, joint scaling to avoid clipping, same continued floor at EOT.
    y=x.astype(float)
    n=np.random.default_rng(seed).normal(size=len(x)+64000)
    n*=np.linalg.norm(y)/np.linalg.norm(n[:len(x)])*10**(-snr/20)
    n[:len(x)]+=y
    n=np.rint(n*28000/np.max(np.abs(n))).astype('<i2')
    return n[:len(x)],n[len(x):]

def cases():
    tiers=('neutral','request','question','open')
    yield key,pcm(key),'target',None,tiers
    yield 'w_10s',pcm('w_10s'),'clean10',None,tiers
    for k in cat:
        if k!='w_10s' and cat[k]['group']=='base':yield k,pcm(k),'base'
        if k.startswith('gap_') or ('pause' in k and cat[k]['group']=='base'):yield k,pcm(k),'pause'
    hard=list(map(json.loads,(ROOT/'runs/warm14B-hard/voice.jsonl').read_text().splitlines()))
    assert len(hard)==44
    for r in hard:
        assert r['sha256']==cat[r['id']]['sha256']
        yield r['id'],pcm(r['id']),'hard'
    for r in map(json.loads,(RUN/'voice.jsonl').read_text().splitlines()):
        if r['id']!=key:yield r['id'],pcm(r['id']),'extra'
    for db in (0,5,10,20):
        for seed in range(8):
            x,tail=mix(pcm('w_10s'),db,5100+seed)
            k='mix_%d_%d'%(db,seed)
            yield k,x,'white%d'%db
            yield k+'_more',x,'continued%d'%db,tail
    for k in ('w00_weather','w03_fruits','n01_short_statement','n04_q_pause350','n05_s_pause600','n06_open_pause1000','p04_long_pause600'):
        for db in (0,5,10,20):
            x,tail=mix(pcm(k),db,5200+db)
            yield k+'_mix%d'%db,x,'other_tails',tail
    for k in ('w00_weather','w03_fruits','n01_short_statement'):
        y=pcm(k);gap=np.zeros(32000,'<i2')
        for db in (0,5,10,20):
            x,tail=mix(np.r_[y,gap,y],db,5300+db)
            yield k+'_gap2s_%d'%db,x,'two_turns',tail
    yield 'zeros',np.zeros(160000,'<i2'),'silence'
    for db in (-12,-20,-30,-40,-50):
        for seed in range(4):
            x=np.random.default_rng(5400+seed).normal(size=160000)*32768*10**(db/20)
            yield 'white_%d_%d'%(db,seed),np.clip(np.rint(x),-32768,32767).astype('<i2'),'noise'
    for m in read(ROOT/'noise27/inputs.json'):
        x=np.fromfile(ROOT/'noise27'/(m['name']+'.pcm'),'<i2');assert sha(x)==m['sha']
        yield m['name'],x,'noise27'

def accepted(arm):return [e['ms'] for e in arm['ends'] if e['accepted']]

def summarize(rows):
    out={}
    for group in dict.fromkeys(r['group'] for r in rows):
        part=[r for r in rows if r['group']==group and r['tier']=='neutral']
        stats={'n':len(part)}
        for arm in ('base','on'):
            pairs=[(r['ms'],accepted(r[arm])) for r in part]
            stats[arm]=dict(none=sum(not a for _,a in pairs),multi=sum(len(a)>1 for _,a in pairs),
                early=sum(bool(a) and a[0]<ms-200 for ms,a in pairs),
                pending=sum(r[arm]['pending'] for r in part),spec=sum(r[arm]['spec'] for r in part),
                single_near_end=sum(len(a)==1 and ms-200<=a[0]<=ms+1600 and not r[arm]['pending'] for r,(ms,a) in zip(part,pairs)))
        delta=[accepted(r['on'])[0]-accepted(r['base'])[0] for r in part if all(len(accepted(r[a]))==1 and accepted(r[a])[0]>=r['ms']-200 for a in ('base','on'))]
        stats['paired_single_delta_ms']=[len(delta),float(np.median(delta)),max(delta)] if delta else None
        stats['changed']=sum(accepted(r['base'])!=accepted(r['on']) for r in part)
        out[group]=stats
    return out

async def main():
    rows=[]
    for case in cases():
        async for r in run_one(*case):
            rows.append(r)
            if r['group']=='target':print(r['tier'],accepted(r['base']),accepted(r['on']),flush=True)
    info=dict(session_sha=sha(BASE.encode()),patch_sha=sha(diff().encode()),numpy=np.__version__,
              client=board['id'],board_events=[[round(t+10000,2),e] for t,e in board['events'] if e['type'] in ('state','asr_final')],
              summary=summarize(rows))
    (HERE/'results.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows))
    (HERE/'summary.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n')
    for k,v in info['summary'].items():print(k,v)

if __name__=='__main__':
    env={k:v for k,v in config.items() if k.startswith(('VAD_','EDGE_','ASR_')) and isinstance(v,str)}
    env.pop('EDGE_TTS_PREBUFFER_MS',None)
    with patch.dict(os.environ,env,clear=True):asyncio.run(main())
