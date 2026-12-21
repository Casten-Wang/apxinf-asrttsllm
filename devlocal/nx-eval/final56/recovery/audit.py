"""Offline-only recovery validation. Run from nx-eval with assertions enabled."""
import sys, json, struct, wave, hashlib, statistics
from collections import Counter
from pathlib import Path as P
import numpy as np
ROOT=P(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import recovery as rec
from final47.clock import Evidence, Inputs, sha
from final54.follow import follow
from final55.successors import playback
from integration38.overlap import read

HERE=P('final56/recovery')
OUT=P('reports/recovery56')
RAW=P('reports/recovery56Raw')
NOISE=P('reports/recovery56Noise')
FOLLOW=P(str(RAW)+'Follow')
OVER=P(str(RAW)+'Overlap')


def rerun(d,r,refs,inputs):
    key=r['id']; tr=rec.Trace(key)
    # Replay in monotonic receive order, reconstructing binary headers and payloads from the captures.
    data={ep:read(d,r,'epoch'+str(ep),24000).tobytes() for ep in {p['epoch'] for p in r['timeline']}}
    offsets=Counter(); inject=read(d,r,'inject',16000).tobytes()
    for name in [rec.STORY,rec.FOLLOW]+([] if key=='echo' else [key]):
        assert sha(inputs.pcm(name).tobytes())==r['input_hashes'][name]
    if key!='echo':assert inject==inputs.pcm(key).tobytes()
    sequence=sorted(r['events']+r['timeline'],key=lambda x:x['order'])
    prev=0
    for i,x in enumerate(sequence,1):
        t=x['at_ms']; assert t>=prev and i==x['order'];prev=t
        if 'type' in x:
            tr.event(t,{k:v for k,v in x.items() if k not in ('at_ms','order','cancelled_queue_ms')})
        else:
            ep=x['epoch'];n=x['nbytes'];a=offsets[ep];offsets[ep]+=n
            tr.packet(t,struct.pack('<II',ep,24000)+data[ep][a:a+n])
        if i==r['inject_order']:
            assert t<=r['inject_ms']<=sequence[i]['at_ms'] and tr.active(r['inject_ms'])
        if i==r['follow_order']:
            assert tr.state=='idle' and tr.current==r['follow_floor']
            assert tr.head+rec.LIMITS_MS['drain']<=r['follow_start_ms']<=sequence[i]['at_ms']
    assert all(len(v)==offsets[k] for k,v in data.items())
    if key=='echo':
        # 64 blocks at 16 kHz, each delayed by 80 ms and attenuated by ~12 dB.
        blocks=[tr.played(r['inject_ms']+(i+1)*16-16-80,256,r['story_epoch']) for i in range(64)]
        assert np.rint(np.concatenate(blocks)*.2512).astype('<i2').tobytes()==inject
    tr.now=lambda:r['elapsed_ms']
    tr.row.update({k:r[k] for k in ('story_end_ms','inject_end_ms','follow_attempted','follow_floor','follow_order','follow_end_ms')})
    tr.assess(refs)
    for k,v in tr.row.items():
        if k not in ('input_hashes','stages'): assert v==r[k],(d,key,k)
    cut=tr.cut();end=max(p['end_ms'] for p in tr.row['timeline'] if p['epoch']==r['story_epoch'] and p['end_ms']>p['begin_ms'])
    metrics,=[e for e in r['events'] if e['type']=='metrics' and e['epoch']==r['response']['epoch']]
    hints=[e['hint42'] for e in r['events'] if e.get('hint42')]
    return dict(positive=r['expect_cut'],id=key,passed=r['passed'],issues=r['issues'],cut_ms=r['cut_ms'],
        received_packets=len(r['timeline']),events=len(r['events']),cancelled_ms=r.get('cancelled_queue_ms'),
        old_queue_end_from_inject_ms=end-r['inject_ms'],empty_before_cut_ms=cut['at_ms']-end if cut else None,
        action=metrics.get('barge_action'),source=metrics.get('reply_source'),asr=r['response']['asr'],reply=r['response']['reply'],
        hints=hints,stale=r['stale_packets'],inject_after_onset_ms=r['inject_after_onset_ms'],input_sha=sha(inject),
        first_follow_sent_after_drain_ms=r['follow_start_ms']-max(x['end_ms'] for x in tr.row['timeline'] if x['order']<=r['follow_order'] and x['begin_ms']<x['end_ms']))


def stamp(ev,d):
    ev.add(P(d.name+'.log'))
    for name in ('invocation.json','env.json','sha.json','memory.tsv','power.tsv'):
        ev.add(d/name)
    for name,h in ev.read(d/'sha.json').items():
        if '/apps/' in name and '/nx_eval_953de4/' in name:ev.add(P(name.split('/nx_eval_953de4/')[-1]),h)


def collect():
    ev=Evidence();ev.validate(RAW);inputs=Inputs(ev)
    for p in (FOLLOW/'checksums.json',OVER/'checksums.json',NOISE/'sha256.json'):
        for file,h in ev.read(p).items():ev.add(file,h)
    for p in (RAW/'recovery/summary.json',NOISE/'barge/summary.json'):
        for file,h in ev.read(p)['sha256'].items():ev.add(file,h)
    group=ev.read(HERE/'plan.json')['scenarios']['recovery']; arms=ev.read(HERE/'noise.json')['scenarios']['barge']
    follows=ev.read(FOLLOW/'rows.json');overs=ev.read(OVER/'rows.json');result=[];noise=[]
    for arm,prefix in group.items():
        fit=P('runs','fit'+arm+('03' if arm=='B' else ''));stamp(ev,fit);ev.add(fit/'voice.jsonl')
        ev.add(arm+'.json' if arm!='B' else 'B.env');d=P('runs',prefix+'-recovery');stamp(ev,d)
        rows=ev.lines(d/'recovery.jsonl');summary=ev.read(d/'recovery_summary.json')
        assert tuple(r['id'] for r in rows)==rec.DEFAULT and summary['script_sha256']==ev.add('recovery.py')
        assert summary['n']==len(rows) and summary['passed']==sum(r['passed'] for r in rows)
        for i,r in enumerate(rows,1):
            assert summary['cases'][i-1]=={k:v for k,v in r.items() if k not in ('timeline','events','stages','files')}
            info=rerun(d,r,summary['refs'],inputs);n=len(result)
            f=follow(ev,d,r,i,arm,inputs.pcm(rec.FOLLOW));m,clip=playback(d,r,ev)
            assert f==follows[n] and dict(m,arm=arm,source=f['source'])==overs[n]
            if m['cuts']:
                with wave.open(str(OVER/(arm+'_'+r['id']+'.wav')),'rb') as w:
                    assert (w.getnchannels(),w.getsampwidth(),w.getframerate())==(2,2,24000)
                    assert clip.tobytes()==w.readframes(w.getnframes())
            info.update(arm=arm,overlap_ms=m['old_and_user_ms'],activity_ms=m['user_ms'],wait_ms=m['response_wait_ms'],cuts=m['cuts'],follow=f)
            result.append(info)
    assert len(result)==len(follows)==len(overs)==40
    for arm,prefix in arms.items():
        d=P('runs',prefix+'-barge');stamp(ev,d);ev.add(d/'starts.jsonl')
        for r in ev.lines(d/'voice.jsonl'):
            assert r['active_at_inject'] and not r['error']
            if r['id']!='echo':assert sha(inputs.pcm(r['id']).tobytes())==r['inject_sha256']
            noise.append(dict(arm=arm,id=r['id'],cut_ms=r['cut_ms'],barge=r['barge']))
    for name in ('catalog.json','admission.py','resources.py','paced14/run.py','paced14/voice.py','meeting10/meeting_probe.py','corpus.py','guard.py','PROTOCOL.md'):
        ev.add(name)
    return ev,result,noise


def summarize(rows):
    arms=list(dict.fromkeys(x['arm'] for x in rows));out={}
    for arm in arms:
        r=[x for x in rows if x['arm']==arm];p=[x for x in r if x['positive']];neg=[x for x in r if not x['positive']]
        h=[z for x in r for z in x['hints']]
        out[arm]=dict(passed=sum(x['passed'] for x in r),notifications=sum(bool(x['cuts']) for x in p),
            false_cuts=[x['id'] for x in neg if x['cuts']],stale=sum(x['stale'] for x in r),repeated=sum(x['cuts']>1 for x in r),
            p50_ms={k:statistics.median(x[k] for x in p) for k in ['cut_ms','overlap_ms','wait_ms']},max_cut_ms=max(x['cut_ms'] for x in p),
            follow_p50_ms=statistics.median(x['follow']['ms'] for x in r),follow_fast=sum(x['follow']['fast'] for x in r),
            follow_max_stall_ms=max(x['follow']['stall'] for x in r),hints=Counter(x['state'] for x in h),proposals=sum(x['proposed'] for x in h))
    return out


def main():
    if P.cwd()!=ROOT or not __debug__:raise RuntimeError('Run under nx-eval with assertions enabled')
    ev,rows,noise=collect();data=dict(summary=summarize(rows),rows=rows,noise=noise)
    text=json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+'\n'; file=OUT/'audit.json'
    if '--save' in sys.argv:
        OUT.mkdir(exist_ok=True)
        with file.open('x') as stream:stream.write(text)
    if file.exists():assert file.read_text()==text
    print(json.dumps(data['summary'],ensure_ascii=False,indent=1))
    print('events',sum(x['events'] for x in rows),'packets',sum(x['received_packets'] for x in rows))
    if '--seal' in sys.argv:
        assert file.exists() and (OUT/'report.md').exists()
        for f in [*HERE.iterdir(),*OUT.iterdir()]:
            if f.is_file():ev.add(f)
        with (OUT/'SHA256SUMS').open('x') as stream:
            for k,h in sorted(ev.hashes.items()):
                assert h==sha(P(k).read_bytes())
                stream.write(f'{h}  {k}\n')
        print(len(ev.hashes),'files')

if __name__=='__main__':main()
