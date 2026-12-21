"""Check v2 control logic, exact historical controls and seed 5104 waveform."""
import asyncio, os, json
import numpy as np
from unittest.mock import patch
from replay_v2 import env, New, FLAG, HERE, mix, pcm, frames_for, key, sha, diff, accepted
from compare_v2 import readrows, ARMS


async def main():
    rows=readrows()
    report=json.loads((HERE/'summary_v2.json').read_text())
    assert report['patch_sha']==sha(diff().encode()) and report['results_sha']==sha((HERE/'results_v2.jsonl').read_bytes())
    assert len(rows)==355 and len(report['groups'])>=18
    assert all(not r[a]['pending'] and not r[a]['extra'] for r in rows for a in ARMS)
    assert all(r['base']['onsets'][:1]==r[a]['onsets'][:1] for r in rows for a in ARMS)
    for group in report['tiers'].values():
        for pair in ('base_v2','v1_v2'):
            assert not any(group[pair]['lost'].values()) and not group[pair]['new_multi']
    # Union overlapping/adjacent accepted PCM ranges before comparing sample coverage.
    raw=pcm('w_10s').astype(float).reshape(-1,160)
    active=np.repeat(np.mean((raw/32768)**2,axis=1)>=1e-4,160)
    lost={};audited=0
    for row in rows:
        if row['ref']!='clean' or row['ms']!=10000:continue
        audited+=1
        masks=[]
        for a in ARMS:
            good=np.zeros(len(active),bool)
            for e in row[a]['ends']:
                if e['accepted']:good[max(0,e['start']*16):e['content_ms']*16]=True
            masks.append(good & active)
        missing=masks[0] & ~masks[2]
        if missing.any():
            lost[row['id']]=[[i/16,j/16] for i,j in np.flatnonzero(np.diff(np.r_[False,missing,False])).reshape(-1,2)]
        assert not missing[-3200:].any() and not (masks[1] & ~masks[2]).any()
    assert lost=={'mix_20_6':[[7272,7288]],'mix_20_6_more':[[7272,7288]]}
    first_turn={a:sum(any(e['accepted'] and (r['ms']-2000)/2-200<=e['content_ms']<(r['ms']-2000)/2+2000 for e in r[a]['ends']) for r in rows if r['group']=='two_turns') for a in ARMS}
    assert all(v==11 for v in first_turn.values())
    same=('clean10','base','pause','hard','extra','noise27','noise','silence','two_turns','other_tails')
    for r in rows:
        if r['group'] in same:assert accepted(r['base'])==accepted(r['v2']),r['id']
        if r['group']=='two_turns':
            ends=accepted(r['v2']);before=(r['ms']-2000)/2
            assert len(ends)==2 and before-200<=ends[0]<before+2000 and ends[1]>=r['ms']-200
        if r['group'] in ('noise','silence'):assert not accepted(r['v2'])
        if r['group']=='target' and r['tier']=='neutral':
            assert accepted(r['base'])==[1160,4408,10760] and accepted(r['v2'])==[10216]
    seed_rows=[r for r in rows if r['id'] in ('mix_0_4','mix_0_4_more')]
    assert len(seed_rows)==2
    for r,last in zip(seed_rows,[10216,10424]):
        assert accepted(r['v1'])==[2904,5480,9112] and not r['v1']['ends'][-1]['accepted']
        assert accepted(r['v2'])==[2904,5480,last] and r['v2']['ends'][-1]['content_ms']==last
    x,tail=mix(pcm('w_10s'),0,5104)
    frames,vad=frames_for(x,tail)
    i=(9112+200)//16-1
    z=frames[i-3:i+1].astype(float)
    h=(np.diff(z,axis=1)**2).sum(axis=1)
    trigger=dict(max_min=h.max()/h.min(),previous_max_min=h[:-1].max()/h[:-1].min(),
                 ratio=h[-1]/(z[-1]**2).sum(),p=float(vad[i][0]),p_next=float(vad[i+1][0]))
    assert h[-1]>2*h.min() and h[:-1].max()<=2*h[:-1].min() and trigger['ratio']<1.5 and not vad[i][1] and vad[i+1][1]
    os.environ[FLAG]='1'
    f=np.random.default_rng(51).normal(0,2500,256)
    raw=np.tile(np.rint(f+np.roll(f,1)).astype('<i2'),(300,1))
    a=await New('neutral',12).run(raw,[(.49,0)]*len(raw));assert not a['onsets'] and not a['extra']
    speech=pcm('w_10s')[:256*100].reshape(-1,256)
    frames=np.vstack((speech,raw));vad=[(.95,1)]*len(speech)+[(.49,0)]*len(raw)
    b=await New('neutral',12).run(frames,vad);last=len(speech)*16-200
    assert len(b['deferred'])==60 and not b['pending'] and len(b['ends'])==1 and b['ends'][0]['ms']==last+106*16
    timeout=await New('neutral',1000).run(frames,vad)
    assert timeout['ends'][0]['trigger']=='text_asr_timeout(sil=90)' and not timeout['deferred']
    frames[len(speech)+50:]=0
    zero=await New('neutral',12).run(frames,vad)
    assert zero['ends'][0]['ms']==last+51*16
    out=dict(rows=len(rows),accepted_times_unchanged=same,ten_second_pairs=audited,lost_active_ms=lost,first_turn_content=first_turn,seed5104=trigger,weak_tail_ms=b['ends'][0]['ms']-last,
             zero_release_ms=zero['ends'][0]['ms']-last-50*16,timeout=timeout['ends'][0]['trigger'])
    print(out)
    (HERE/'checks_v2.json').write_text(json.dumps(out,indent=2)+'\n')

if __name__=='__main__':
    with patch.dict(os.environ,env,clear=True):asyncio.run(main())
