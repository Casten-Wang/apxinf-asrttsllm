"""Regression checks and an adversarial constant-probability tail, offline."""
import asyncio, json, os
from unittest.mock import patch
import numpy as np
from replay import HERE, FLAG, Trial, config, key, pcm, accepted, run_one, sha, diff

async def checks():
    rows=list(map(json.loads,(HERE/'results.jsonl').read_text().splitlines()))
    report=json.loads((HERE/'summary.json').read_text())
    assert report['patch_sha']==sha(diff().encode())
    t=next(r for r in rows if r['id']==key and r['tier']=='neutral')
    assert t['base']['onsets'][0]==[72,.537]
    assert t['base']['latched'][0]==200 and [968,1224,16] in t['raw_quiet'] and [3672,4760,68] in t['raw_quiet']
    assert accepted(t['base'])==[1160,4408,10760] and accepted(t['on'])==[10216]
    assert all(r['base']['onsets'][:1]==r['on']['onsets'][:1] for r in rows)
    assert not any(accepted(r['on']) for r in rows if r['group'] in ('silence','noise'))
    assert all(not r['on']['extra'] and not r['on']['pending'] for r in rows)
    for r in rows:
        if r['group']=='hard' and r['id'] in ('SSB07490091_noise0','SSB01390365_mixed'):
            assert r['base']==r['on']
        if r['group']=='two_turns':
            ends=accepted(r['on']); before=(r['ms']-2000)/2
            assert len(ends)==2 and before-200<=ends[0]<before+2000 and ends[1]>=r['ms']-200
    # Simulate a stream held at 0.49 indefinitely after a verified onset.
    os.environ[FLAG]='1'
    rng=np.random.default_rng(51)
    # Repeat correlated broadband noise to keep all acoustic conditions true.
    f=rng.normal(0,2500,256)
    raw=np.tile(np.rint(f+np.roll(f,1)).astype('<i2'),(300,1))
    a=await Trial('neutral',12).run(raw,[(.49,0)]*len(raw))
    assert not a['onsets'] and not a['extra']
    speech=pcm('w_10s')[:256*100].reshape(-1,256)
    frames=np.vstack((speech,raw))
    b=await Trial('neutral',12).run(frames,[(.95,1)]*len(speech)+[(.49,0)]*len(raw))
    last=len(speech)*16-200
    assert len(b['deferred'])==60 and not b['pending'] and len(b['ends'])==1
    assert b['ends'][0]['ms']==last+(60+46)*16
    timeout=await Trial('neutral',1000).run(frames,[(.95,1)]*len(speech)+[(.49,0)]*len(raw))
    assert timeout['ends'][0]['trigger']=='text_asr_timeout(sil=90)' and not timeout['deferred']
    # Compare clean reference energy during the two TEN-negative intervals.
    clean=pcm('w_10s').astype(float)
    active=[]
    for start,stop in [(968,1224),(3672,4760)]:
        wave=clean[16*start:16*stop].reshape(-1,256)
        active.append(int(np.count_nonzero(np.mean((wave/32768)**2,axis=1)>=1e-4)))
    assert active==[5,57]
    # Test original target with a continued white floor estimated from the first internal pause.
    x=pcm(key)
    sigma=np.sqrt(np.mean(x[16*900:16*1100].astype(float)**2))
    results=[]
    for seed in range(8):
        tail=np.clip(np.rint(np.random.default_rng(seed+5500).normal(0,sigma,64000)),-32768,32767).astype('<i2')
        async for r in run_one('continued_target',x,'actual_tail',tail):
            results.append({k:accepted(r[k]) for k in ('base','on')})
            assert not r['on']['pending']
    out=dict(rows=len(rows),clean_active=active,timeout=timeout['ends'][0]['trigger'],weak_tail_ms=b['ends'][0]['ms']-last,target_tail=results)
    (HERE/'checks.json').write_text(json.dumps(out,indent=2)+'\n')
    print(out)

if __name__=='__main__':
    env={k:v for k,v in config.items() if k.startswith(('VAD_','EDGE_','ASR_')) and isinstance(v,str)}
    env.pop('EDGE_TTS_PREBUFFER_MS',None)
    with patch.dict(os.environ,env,clear=True):asyncio.run(checks())
