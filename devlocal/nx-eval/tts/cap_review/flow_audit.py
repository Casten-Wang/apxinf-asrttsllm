"""Local-only queue audit. python3 -B flow_audit.py [fitFlow09 fitF10] --out flow

All extra names are added to the six defaults. Writes a new directory beside this
script. Requires numpy and the repo's playout.py. Never starts an inference client.
"""
import argparse
from bisect import bisect_right
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys
import wave
import numpy as np

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
import playout

BASE=('refB-common','devJS','devJS23','fitZP04','devZ23','fitCap06')
DELAY=20
SHORT=600

def require(value,why):
    if not value: raise ValueError(why)


def fingerprint(p):return sha256(p.read_bytes()).hexdigest()


def simple(name):
    require(re.fullmatch('[a-zA-Z0-9_-]+',name),'single directory name required')
    return name


def bounds(row):
    packets=row['timeline']; epoch=row['metrics']['epoch']
    events=[(t,c) for t,c in row['events'] if c['type']=='tts_clause']
    require(events and len(events)==row['metrics']['clauses'],'missing clause')
    clock=-math.inf; n=0; by_end={}; ends=[]
    for j,(t,e,size) in enumerate(packets):
        require(e==epoch and math.isfinite(t) and t>=clock and size>0 and size%2==0,'invalid packet')
        n+=size//2; by_end[n]=j; clock=t
    n=0
    for i,(t,c) in enumerate(events):
        require(c['epoch']==epoch and c['clause_idx']==i and c['sample_rate']==24000 and c['attempts']>=1,'invalid clause')
        n+=round(24*c['audio_ms']); j=by_end.get(n)
        require(j is not None and (not ends or ends[-1]<j),'clause length does not align with packet')
        require(packets[j][0]<=t and (j+1==len(packets) or packets[j+1][0]>=t),'event not between packets')
        ends.append(j)
    require(ends[-1]==len(packets)-1,'unattributed packets')
    return events,ends


def active_bins(base,row,spans):
    with wave.open(str(base/(row['tag']+'.wav')),'rb') as w:
        require((w.getnchannels(),w.getsampwidth(),w.getframerate())==(1,2,24000),'WAV format')
        data=w.readframes(w.getnframes())
    require(len(data)==spans[-1][1]*2,'packet/WAV length mismatch')
    x=np.frombuffer(data,'<i2').astype(float)/32768
    rms2=np.mean(x[:len(x)//240*240].reshape(-1,240)**2,axis=1)
    hits=np.flatnonzero(rms2>.01**2)*240
    require(len(hits)>0,'no active bins')
    return hits,sha256(data).hexdigest()


def quiet(hits,spans):
    # Consecutive active bin starts. Match playout.calculate, including gaps
    # inside a 10 ms bin. Each queue gap contributes to at most one interval.
    starts=np.array([x[0] for x in spans]);times=np.array([x[2] for x in spans])
    j=np.searchsorted(starts,hits,side='right')-1
    played=times[j]+(hits-starts[j])/24
    pcm=np.diff(hits)/24-10
    stall=np.maximum(0,np.diff(played)-10-pcm)
    total=pcm+stall
    k=int(np.argmax(total)) if len(total) else None
    intervals=[dict(offset_ms=hits[i]/24,quiet_pcm_ms=pcm[i],gap_ms=stall[i],quiet_web_ms=total[i])
               for i in range(len(total)) if total[i]>300.00001 or i==k]
    return dict(max_pcm_ms=max(pcm,default=0),max_web_ms=max(total,default=0),gap_sum_ms=float(stall.sum()),intervals=intervals)


def split_delay(head,arrival,dispatch):
    # Only split uncovered wall time. A dispatch estimate before head contributes
    # zero uncovered dispatch wait, even if producing text took hundreds of ms.
    if arrival<=head: return 0.,0.,0.
    before=max(0.,min(arrival,dispatch)-head)
    return before,arrival-head-before,float(DELAY)


def inspect(base,row):
    events,ends=bounds(row); packets=row['timeline']
    spans,scheduled,_=playout.schedule(packets,DELAY)
    hits,digest=active_bins(base,row,spans);silence=quiet(hits,spans)
    zero=playout.calculate(base,row,0);web=playout.calculate(base,row,DELAY)
    require(digest==web['pcm_sha256'] and abs(zero['web_voice_ms']-row['voice_ms'])<.02
            and abs(zero['web_all_stall_ms']-row['stall_ms'])<.02,'zero-delay audit')
    require(abs(web['web_quiet_ms']-silence['max_web_ms'])<.02,'quiet audit')
    gaps=[];edges=[];meta=[]
    for i,(t,c) in enumerate(events):
        j=ends[i-1]+1 if i else 0
        meta.append(dict(index=i,text=c['text'],audio_ms=c['audio_ms'],attempts=c['attempts'],tail_cut=c['tail_cut'],
                         event_ms=t,tts_ms=c['tts_ms'],first_packet=j,last_packet=ends[i]))
        if not i:continue
        prev=events[i-1][0]; head=spans[j-1][2]+packets[j-1][2]/48; arrival=packets[j][0];dispatch=t-c['tts_ms']
        deltas=[u for u,e in row['events'] if e['type']=='llm_delta' and prev<u<dispatch]
        valid=prev<=dispatch<=arrival
        before,after,restart=split_delay(head,arrival,dispatch)
        edges.append(dict(to=i,previous_reserve_ms=head-prev,next_packet_wait_ms=arrival-prev,
                          next_dispatch_est_ms=dispatch,dispatch_est_valid=valid,
                          to_dispatch_est_ms=dispatch-prev,dispatch_to_packet_est_ms=arrival-dispatch,
                          between_deltas=len(deltas),delta_span_ms=deltas[-1]-deltas[0] if deltas else 0,
                          uncovered_pre_est_ms=before if valid else None,uncovered_post_est_ms=after if valid else None,
                          restart_ms=restart,gap_ms=before+after+restart,attempts=c['attempts'],prev_tail_cut=events[i-1][1]['tail_cut']))
    for j in range(1,len(packets)):
        head=spans[j-1][2]+packets[j-1][2]/48;arrival=packets[j][0]
        if arrival<=head:continue
        i=bisect_right(ends,j-1);boundary=(i>0 and ends[i-1]==j-1);pos=spans[j][0]
        duration=arrival-head+DELAY
        if boundary:require(abs(edges[i-1]['gap_ms']-duration)<.01,'boundary timing')
        gaps.append(dict(packet=j,offset_ms=pos/24,clause=i,packet_in_clause=j-meta[i]['first_packet'],
                         kind=('first' if i==1 else 'later') if boundary else 'within',
                         active=bool(hits[0]<pos<=hits[-1]),gap_ms=duration,arrival_ms=arrival,queue_end_ms=head,
                         attempts=meta[i]['attempts'],tail_cut=meta[i]['tail_cut'],
                         previous_cut=bool(boundary and meta[i-1]['tail_cut'])))
    require(len(scheduled)==len(gaps) and abs(sum(g['gap_ms'] for g in gaps)-web['web_all_stall_ms'])<.01,'all gap accounting')
    require(abs(sum(g['gap_ms'] for g in gaps if g['active'])-web['web_underrun_ms'])<.01,'active gap accounting')
    require(abs(silence['gap_sum_ms']-web['web_underrun_ms'])<.01,'quiet decomposition')
    return dict(id=row['id'],tag=row['tag'],input_sha256=row['sha256'],eos=row['eos'],asr=row['asr'],reply=row['reply'],
                group=row['group'],barge=row['barge'],early=row['early'],pcm_sha256=digest,web_voice_ms=web['web_voice_ms'],
                audio_ms=row['audio_ms'],underrun_ms=web['web_underrun_ms'],clauses=meta,edges=edges,gaps=gaps,quiet=silence)


def total(items,key='gap_ms'):return sum(x[key] for x in items)


def summarize(rows):
    clauses=[c for r in rows for c in r['clauses']];edges=[e for r in rows for e in r['edges']]
    gaps=[g for r in rows for g in r['gaps'] if g['active']];bound=[g for g in gaps if g['kind']!='within']
    by_edge=[r['edges'][g['clause']-1] for r in rows for g in r['gaps'] if g['active'] and g['kind']!='within']
    valid=[e for e in by_edge if e['dispatch_est_valid']]
    out=dict(turns=len(rows),clauses=len(clauses),boundaries=len(edges),audio_ms=total(rows,'audio_ms'),
             retry_clauses=sum(c['attempts']>1 for c in clauses),extra_attempts=sum(c['attempts']-1 for c in clauses),
             first_extra=sum(r['clauses'][0]['attempts']-1 for r in rows),tail_cuts=sum(c['tail_cut'] for c in clauses),
             affected_turns=sum(r['underrun_ms']>0 for r in rows),turns_gt100=sum(any(g['active'] and g['gap_ms']>100 for g in r['gaps']) for r in rows),
             outside_ms=total(g for r in rows for g in r['gaps'] if not g['active']),underrun_ms=total(gaps),gap_count=len(gaps),
             boundary_retry_ms=total(g for g in bound if g['attempts']>1),boundary_retry_n=sum(g['attempts']>1 for g in bound),
             boundary_retry_opportunities=sum(e['attempts']>1 for e in edges),after_cut_ms=total(g for g in bound if g['previous_cut']),
             within_cut_ms=total(g for g in gaps if g['kind']=='within' and g['tail_cut']),
             within_first_refill_ms=total(g for g in gaps if g['kind']=='within' and g['packet_in_clause']==1),
             pre_est_ms=total(valid,'uncovered_pre_est_ms'),post_est_ms=total(valid,'uncovered_post_est_ms'),restart_ms=total(valid,'restart_ms'),
             unknown_boundary_ms=total(e for e in by_edge if not e['dispatch_est_valid']),
             pcm_gt300=sum(r['quiet']['max_pcm_ms']>300 for r in rows),web_gt300=sum(r['quiet']['max_web_ms']>300.00001 for r in rows),
             pcm_gt500=sum(r['quiet']['max_pcm_ms']>500 for r in rows),web_gt500=sum(r['quiet']['max_web_ms']>500.00001 for r in rows))
    for key in ('first','later','within'):
        sample=[g for g in gaps if g['kind']==key];out[key+'_ms']=total(sample);out[key+'_n']=len(sample)
    for key,short in [('short',True),('long',False)]:
        pool=[r for r in rows if r['edges'] and (r['clauses'][0]['audio_ms']<=SHORT)==short]
        sample=[g for r in pool for g in r['gaps'] if g['active'] and g['kind']=='first']
        out[key]=dict(eligible=len(pool),gaps=len(sample),ms=total(sample),retry_ms=total(g for g in sample if g['attempts']>1))
    require(abs(out['underrun_ms']-sum(out[k+'_ms'] for k in ('first','later','within')))<.01,'position accounting')
    require(abs(total(bound)-sum(out[k] for k in ('pre_est_ms','post_est_ms','restart_ms','unknown_boundary_ms')))<.01,'dispatch accounting')
    return out


def audit(name):
    base=ROOT/'runs'/simple(name);raw=list(map(json.loads,(base/'voice.jsonl').read_text().splitlines()))
    rows=[];excluded=[];notice=[]
    for row in raw:
        reason=next((label for label,bad in [('interrupt',row['group']=='interrupt'),('error',row.get('error')),('multi_epoch',row.get('multi_epoch')),
                    ('compromised',row.get('compromised')),('missing reply',row.get('replies')!=1),('no onset',row.get('voice_ms') is None),
                    ('failed clause',any(e.get('failed') for _,e in row['events'] if e['type']=='tts_clause'))] if bad),None)
        if reason:
            excluded.append(dict(id=row['id'],reason=reason));continue
        r=inspect(base,row);rows.append(r)
        for c in r['clauses']:
            notice.extend(('retry',c['index'],k) for k in range(1,c['attempts']))
            if c['tail_cut']:notice.append(('tail-cut',c['index'],c['attempts']))
    require(len({r['tag'] for r in rows})==len(rows),'duplicate tags')
    log=(base/'gw.log');found=[];onset=0
    if log.exists():
        for line in log.read_text().splitlines():
            m=re.search(r'\[gw-tts\] (retry|tail-cut) clause=(\d+) attempt=(\d+)/',line)
            if m:
                found.append((m[1],int(m[2]),int(m[3])))
                onset+=int(m[1]=='retry' and 'no speech onset' in line)
    matched=log.exists() and notice==found
    files={p.name:fingerprint(p) for p in (base/'voice.jsonl',base/'env.json',log) if p.exists()}
    return dict(files=files,excluded=excluded,aligned_notices=matched,aligned_onset_retries=onset if matched else None,
                summary=summarize(rows),strict=summarize([r for r in rows if not (r['barge'] or r['early']) and len(r['asr'])==1]),rows=rows)


def rounded(x):
    if isinstance(x,dict):return {k:rounded(v) for k,v in x.items()}
    if isinstance(x,list):return list(map(rounded,x))
    if isinstance(x,np.integer):return int(x)
    if isinstance(x,(float,np.floating)):return round(float(x),4)
    return x


def overview(runs):
    parts=['网页队列重建，单位 ms。仅统计首末活跃帧之间的断供。',
           '批次  有断流/回复  断流总量  首个句界  后续句界  句内  额外重试  裁尾  重试后句界  PCM/网页静音>500ms回复数']
    for name,v in runs.items():
        s=v['summary'];parts.append(f"{name}  {s['affected_turns']}/{s['turns']}  {s['underrun_ms']:.2f}  {s['first_ms']:.2f}  {s['later_ms']:.2f}  {s['within_ms']:.2f}  {s['extra_attempts']}  {s['tail_cuts']}  {s['boundary_retry_ms']:.2f}  {s['pcm_gt500']}/{s['web_gt500']}")
    parts.extend(['','首句长度分组仅含多句回答，按第一处边界有断流/可观察统计。下句启动时刻按句末事件减 tts_ms 估计。',
                  '批次  首句≤600ms  首句>600ms  跨句断流中启动前/启动后/重启/未定位  重试裁尾日志顺序匹配  排除数'])
    for name,v in runs.items():
        s=v['summary'];p=s['short'];q=s['long']
        parts.append(f"{name}  {p['gaps']}/{p['eligible']}  {q['gaps']}/{q['eligible']}  {s['pre_est_ms']:.2f}/{s['post_est_ms']:.2f}/{s['restart_ms']:.2f}/{s['unknown_boundary_ms']:.2f}  {v['aligned_notices']}  {len(v['excluded'])}")
    parts.extend(['','启动前包含分句和调度，启动后包含生成、缓冲、重试和传输。重试与裁尾是交叉标记，不能额外累加。',
                  '不含设备时延或实际扬声器确认。各批请求及回答可能不同，不宜按总时长排名。',
                  '逐条明细列出时序、PCM 哈希和排除记录。strict 另剔除 barge、early 及非单一 ASR 回复。'])
    return '\n'.join(parts)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('extra',nargs='*');parser.add_argument('--out',default='flow')
    args=parser.parse_args();dest=HERE/simple(args.out);require(not dest.exists(),'choose a fresh --out')
    runs={name:audit(name) for name in dict.fromkeys((*BASE,*args.extra))}
    payload=dict(replay_sha256=fingerprint(Path(playout.__file__)),script_sha256=fingerprint(Path(__file__)),delay_ms=DELAY,short_threshold_ms=SHORT,runs=runs)
    data=json.dumps(rounded(payload),allow_nan=False,ensure_ascii=False,indent=2)+'\n'
    text=overview(runs);dest.mkdir();(dest/'audit.json').write_text(data)
    (dest/'summary.txt').write_text(text);print(text)


if __name__=='__main__':main()
