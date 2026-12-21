"""Same acoustics for four arms, including bounds of the buffer used if spec succeeds."""
import asyncio, json, os
from unittest.mock import patch
import numpy as np
from replay import (config, key, pcm, mix, cases, frames_for, intervals, engine, sha,
                    accepted, Original, Trial, HERE, FLAG)
from make_patch_v2 import candidate, diff

assert (HERE/'continuation_v2.patch').read_text()==diff()
New=engine(candidate())
env={k:v for k,v in config.items() if k.startswith(('VAD_','EDGE_','ASR_')) and isinstance(v,str)}
env.pop('EDGE_TTS_PREBUFFER_MS',None)


def observe(cls):
    class Observed(cls):
        async def _finalize_user_turn(self,trigger):
            start=self.ms-16*len(self._speech_buf)
            # Verify timestamps against the actual PCM, including pre-roll.
            assert np.array_equal(np.asarray(self._speech_buf),self.samples[(start+200)//16:self.frame_number+1])
            spec=(self._spec_task+1)*16-200 if self._spec_task is not None else None
            assert spec is None or start<spec<=self.ms
            await super()._finalize_user_turn(trigger)
            self.ends[-1].update(start=start,spec_ms=spec,content_ms=self.ms if spec is None else spec)
    return Observed


arms=[('base',observe(Original),'0'),('v1',observe(Trial),'1'),('off',observe(New),'0'),('v2',observe(New),'1')]


def more_cases():
    x=pcm(key)
    sigma=np.sqrt(np.mean(x[16*900:16*1100].astype(float)**2))
    for seed in range(5500,5508):
        tail=np.clip(np.rint(np.random.default_rng(seed).normal(0,sigma,64000)),-32768,32767).astype('<i2')
        yield 'target_'+str(seed),x,'actual_tail',tail
    for seed in range(5600,5624):
        x,tail=mix(pcm('w_10s'),0,seed)
        yield 'stress_'+str(seed),x,'stress0',tail


def reference(k,x,g):
    if g in ('silence','noise','noise27') or k=='leakback_only_asst_3p5s':return None,None
    if g in ('target','actual_tail','stress0') or g.startswith(('white','continued')):
        return pcm('w_10s'),'clean'
    if g=='other_tails':return pcm(k.rsplit('_mix',1)[0]),'clean'
    if g=='two_turns':
        y=pcm(k.rsplit('_gap2s_',1)[0]);return np.r_[y,np.zeros(32000,'<i2'),y],'clean'
    return x,'input'


def active_end(y):
    if y is None:return None
    # Last 10 ms bin at >= -40 dBFS, a proxy only (especially for wet controls).
    p=np.pad(y.astype(float),(0,(-len(y))%160)).reshape(-1,160)
    hits=np.flatnonzero(np.mean((p/32768)**2,axis=1)>=1e-4)
    return min(len(y)/16,int(hits[-1]+1)*10) if len(hits) else None


async def run_one(k,x,group,tail=None,tiers=('neutral',)):
    if tail is None:tail=np.zeros(25600,'<i2')
    frames,vad=frames_for(x,tail)
    y,ref=reference(k,x,group)
    assert y is None or len(y)==len(x)
    for tier in tiers:
        result=dict(id=k,group=group,tier=tier,sha=sha(x),tail_sha=sha(tail),ms=len(x)/16,
                    active_ms=active_end(y),ref=ref)
        for arm,cls,flag in arms:
            os.environ[FLAG]=flag
            c=cls(tier,12);c.samples=frames
            result[arm]=await c.run(frames,vad)
        assert result.pop('off')==result['base'],k
        if k==key:result['raw_quiet']=intervals(vad)
        yield result


def legacy(r,arm):
    return {**r[arm],'ends':[{k:v for k,v in e.items() if k not in ('start','spec_ms','content_ms')} for e in r[arm]['ends']]}


async def main():
    previous=list(map(json.loads,(HERE/'results.jsonl').read_text().splitlines()))
    rows=[]
    for case in list(cases())+list(more_cases()):
        async for r in run_one(*case):
            if len(rows)<len(previous):
                p=previous[len(rows)]
                for k in ('id','group','tier','sha','ms'):assert p[k]==r[k]
                assert p['base']==legacy(r,'base') and p['on']==legacy(r,'v1'),r['id']
            rows.append(r)
            if r['v1']!=r['v2'] or r['group'] in ('target','stress0'):
                print(r['id'],r['tier'],*[accepted(r[a]) for a in ('base','v1','v2')],flush=True)
    assert len(previous)==323 and len(rows)==355
    (HERE/'results_v2.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows))
    print('Verified',len(rows),'flag-off equalities and',len(previous),'historical base/v1 pairs.')


if __name__=='__main__':
    with patch.dict(os.environ,env,clear=True):asyncio.run(main())
