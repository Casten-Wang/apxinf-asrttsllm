"""Read-only independent checks for frozen local snapshots. Run python3 -B audit42/recheck.py."""
from pathlib import Path as P
import csv, json, hashlib, math, statistics, struct, wave, unicodedata, os
from functools import lru_cache
from collections import defaultdict, Counter
import numpy as np

HERE=P(__file__).resolve().parent
os.chdir(HERE.parent)
assert __debug__
load=lambda p:json.loads(P(p).read_bytes())
sha=lambda b:hashlib.sha256(b).hexdigest()
@lru_cache(None)
def lines(p): return list(map(json.loads,P(p).read_bytes().splitlines()))
def table(p,delimiter=','):
    with P(p).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f,delimiter=delimiter))
def dist(v):
    x=sorted(t for t in v if t is not None)
    return dict(n=len(x),p50=round(statistics.median(x),3),p95=round(x[math.ceil(.95*len(x))-1],3),gt350=sum(t>350 for t in x)) if x else dict(n=0)
index=load('inputs15/index.json')
@lru_cache(None)
def tails(key):
    meta=index[key]; b=P(meta['local']).read_bytes(); assert sha(b)==meta['wav_sha256']
    pos=12;chunks={}
    while pos+8<=len(b):
        tag,n=struct.unpack_from('<4sI',b,pos);chunks[tag]=b[pos+8:pos+8+n];pos+=8+n+(n%2)
    codec,ch,sr,_,_,bits=struct.unpack_from('<HHIIHH',chunks[b'fmt ']); assert ch==1 and sr==16000
    x=np.frombuffer(chunks[b'data'],{(1,16):'<i2',(3,32):'<f4'}[codec,bits]);
    if codec==3:x=np.clip(np.rint(x*32768),-32768,32767).astype('<i2')
    assert sha(x.tobytes())==meta['sha256']
    return {str(th):len(x)/16-(hit[-1]+1)*10 if len(hit:=hits(x,160,th)) else None for th in (.005,.01,.015)}
def hits(x,size,threshold):
    p=x[:len(x)//size*size].astype('float64').reshape(-1,size)
    return np.flatnonzero(np.sum(p*p,axis=1)>size*(32768*threshold)**2).tolist()
def wav(p):
    with wave.open(str(p)) as w:
        assert w.getparams()[:3]==(1,2,24000);return w.readframes(w.getnframes())
def play(row,v,folder):
    root=P(row['source_path']);pcm=wav(root/(v['tag']+'.wav')); assert sha(pcm)==row['pcm_sha256']
    x=np.frombuffer(pcm,'<i2'); bins=hits(x,240,.01); assert bins
    # units of 1/1200 ms give exact packet timestamps and 24 kHz sample times
    pos=0; end=None;holes=[];render=bytearray();offset=0
    for t,epoch,n in v['timeline']:
        t=round(t*1200); assert n%2==0 and n>0
        if end is None or end<t:
            if end is not None: holes.append((pos,t+24000-end))
            else:offset=t+24000;assert offset>=0
            end=t+24000
        render+=bytes(2*max(0,round(end/50)-len(render)//2))+pcm[2*pos:2*pos+n];pos+=n//2;end+=25*n
    assert pos==len(x)
    def sample_clock(i):return (offset+50*i+sum(dt for p,dt in holes if p<=i))/1200
    def clock(i):return sample_clock(i*240)
    full_bins=next(clock(a) for a,c in zip(bins,bins[2:]) if c-a<=4 and not any(240*a<p<240*(c+1) for p,_ in holes))
    # Re-anchor 10 ms bins after actual underruns. Never splice a bin across silent gaps.
    for start,stop in zip([0]+[p for p,_ in holes],[p for p,_ in holes]+[pos]):
        seg=hits(x[start:stop],240,.01)
        candidate=next((a for a,c in zip(seg,seg[2:]) if c-a<=4),None)
        if candidate is not None:
            segmented=sample_clock(start)+candidate*10;break
    else:raise ValueError('cannot find a contiguous triplet')
    onset=next(clock(a) for a,c in zip(bins,bins[2:]) if c-a<=4 and clock(c)-clock(a)<=40.001)
    gaps=[dt/1200 for p,dt in holes if 240*bins[0]<p<240*(bins[-1]+1)]
    expected=dict(web_sustained_ms=onset,web_max_stall_ms=max(gaps,default=0),web_underrun_ms=sum(gaps),web_end_ms=end/1200,pcm_ms=v['timeline'][0][0])
    for k,val in expected.items():assert abs(float(row[k])-val)<.001,(root,v['id'],k,val,row[k])
    if (folder/'audio').exists():
        replay=folder/'audio'/f"{root.name}-{int(row['source_line']):03d}.wav";assert wav(replay)==render
    return onset,max(gaps,default=0),full_bins,segmented
def norm(s):return ''.join(c for c in unicodedata.normalize('NFKC',s).casefold() if not c.isspace() and unicodedata.category(c)[0]!='P')
def edits(s,t):
    a=list(range(len(t)+1))
    for i,c in enumerate(s):
        b=[i+1]
        for j,d in enumerate(t):b.append(min(a[j]+(c!=d),b[-1]+1,a[j+1]+1))
        a=b
    return a[-1]
rb={}
for batch in ('rb17C','rb27B'):
    for v in lines(P('runs')/batch/'readback.jsonl'):
        key=v['run'],v['line'],v['tag'];assert key not in rb;rb[key]=v
out={'snapshots':{},'groups':{},'noise0':[],'history':{},'threshold_350_crossings':[],'onset_recheck':[]}
for run in ['safe32','turn41','hard36']:
    root=P('reports')/run
    for name in ('proof','sha256'):
        files=load(root/(name+'.json'));assert all(sha(P(k).read_bytes())==h for k,h in files.items());out['snapshots'][run+'/'+name]=len(files)
    for scene,arms in load(root/'joint/rows.json').items():
        folder=root/scene;rows=table(folder/'rows.csv');listening=load(folder/'listening.json');assert len(rows)==len(listening)
        for arm,vals in arms.items():
            key=f'{run}/{scene}/{arm}'; health=load(root/'results.json')[scene]['health'][arm]; original={v['id']:v for v in vals}
            items=[(r,l) for r,l in zip(rows,listening) if r['label']==arm];assert len(items)==health['planned']
            assert len({r['id'] for r,l in items})==len(items)
            d,={P(r['source_path']) for r,l in items}; mem=table(d/'memory.tsv','\t');starts=lines(d/'starts.jsonl');assert len(starts)==len(items)
            peak=max(int(m['temp_mC']) for m in mem)/1000;assert peak==health['max_C']
            h=dict(peak_C=peak,median_start_C=statistics.median(s['temp_mC'] for s in starts)/1000,cooling_s=round(sum(s['wait_s'] for s in starts),3),max_sample_interval_s=round(max(float(b['sec'])-float(a['sec']) for a,b in zip(mem,mem[1:])),3))
            history=[];count=Counter();delay=defaultdict(list);le1=Counter();source=d/'voice.jsonl';digest=sha(source.read_bytes()); following=False
            for row,l in items:
                i=int(row['source_line']);v=lines(source)[i-1];tag=v['id'];assert row['source_voice_sha256']==digest and tag==row['id']==l['id'] and v['sha256']==index[tag]['sha256']==row['sha256']
                ts=tails(tag);assert ts['0.01']==(float(row['tail_ms']) if row['tail_ms'] else None)
                if l['observed']:
                    onset,worst,full_bins,segmented=play(row,v,folder);count['timing_verified_including_setup']+=1
                if row['warmup']=='True':continue
                count['n']+=1;count['strict']+=int(l['strict']);count['valid_pass']+=int(row['failed']=='False');count['keywords']+=int(row.get('alias_pass')=='True');count['reported_reads']+=int(l['heard'] is not None)
                if l['exclusions']:history.append([tag,l['exclusions']])
                if scene=='turns' and (v.get('metrics') or {}).get('history_status')=='user_with_audio_notice':history.append([tag,'user_with_audio_notice']);following=True
                elif following:count['after_notice']+=1
                if not l['observed']:continue
                z=original[tag];clean=bool(l['strict'] and not l['tail'] and not l['failed'] and l['fault']=='none' and '�' not in v['reply'] and worst<=300)
                assert z['ok']==bool(clean and ts['0.01'] is not None and onset+ts['0.01']>=0)
                count['play']+=int(z['ok']);count['joint_1s']+=int(z['within'][1]);delay['file'].append(onset)
                if abs(full_bins-onset)>.001 or abs(segmented-onset)>.001:
                    out['onset_recheck'].append(dict(group=key,id=tag,original=onset,full_bins=full_bins,segmented=segmented,tail=ts['0.01'],max_gap=worst,play=bool(z['ok'])))
                alt=ts['0.01']
                if tag.endswith('_noise0'):
                    ref=tag.split('_')[0]+'_clean'; assert index[tag]['sec']==index[ref]['sec'] and index[tag]['ref']==index[ref]['ref'];alt=tails(ref)['0.01']
                    out['noise0'].append(dict(group=key,id=tag,file_ms=onset,noisy_tail=ts['0.01'],clean_tail=alt,play=bool(z['ok']),measured_ms=onset+ts['0.01'],aligned_ms=onset+alt))
                if ts['0.01'] is not None:
                    for name,observed in [('full_bins',full_bins),('segmented',segmented)]:
                        t=observed+ts['0.01'];delay[name].append(t);le1[name]+=int(clean and 0<=t<=1000)
                for name,tail in {**ts,'clean_for_noise0':alt}.items():
                    if tail is None:continue
                    t=onset+tail;delay[name].append(t);le1[name]+=int(clean and 0<=t<=1000)
                    if name=='0.01':
                        assert abs(t-z['ms'])<.001
                        if onset<=350<t:out['threshold_350_crossings'].append([key,tag,onset,t])
                r=rb.get((str(d),i,v['tag']))
                if r and r['status']=='ok' and not r['excluded'] and norm(v['reply']):
                    assert r['pcm_sha256']==row['pcm_sha256'] and r['ref']==v['reply'];a=norm(r['ref']);b=norm(r['heard']);e=edits(a,b);assert e==r['score']['edits']
                    count['available_reads']+=1;count['available_chars']+=len(a);count['available_edits']+=e;count['available_exact']+=int(e==0);count['play_and_exact']+=int(z['ok'] and e==0)
            assert count['n']==len(vals) and count['joint_1s']==le1['0.01'];out['groups'][key]=dict(count=count,thermal=h,latency={k:dist(x) for k,x in delay.items()},play_le1s=le1)
            if scene=='turns':out['history'][key]=history
            print(key,dict(count),dict(le1))
out['definitions']={
    'units':'时延毫秒，温度摄氏度。相同源批次在多个快照中重复出现，勿合并计数。',
    'n':'剔除建历史轮后的全部计划输入，计时分位数只取可测轮，联合达标数按全部计划轮解释。',
    'file':'原报告按输入发送结束至模拟网页持续首响计时。',
    '0.01':'原首响加回输入末个完整 10 ms RMS 超过满幅 1% 的窗之后的时长。0.005 和 0.015 只调整输入阈值。无法证明真实人声终点。',
    'clean_for_noise0':'仅对 noise0 使用同文本、同长度的干净原音尾静音。其余保持原值，仅作敏感性分析。',
    'full_bins':'保留原始 PCM 网格，要求第三个活动窗结束前无断流。汇总计时含原 1% 尾音修正。',
    'segmented':'每次断流后重新分窗，要求连续排播段中存在符合规则的三个活动窗。汇总计时含原 1% 尾音修正。',
    'onset_recheck':'明细中三个首响值均从文件结束算，尾音修正值另列。',
    'valid_pass':'计分轮中原有效且通过数，不包含建历史轮。strict 不含断流和尾裁限制。',
    'reported_reads':'原快照选用的回读条数。available 系列仅复核本地 rb17C、rb27B 可观测输出，按原音摘要与回复对齐，不证明语义或发音正确。',
    'thermal':'按 memory.tsv 全阶段最大值和 starts.jsonl 全部起始样点复核，仅 thermal_zone8。',
}
out['readback_hashes']={batch:sha((P('runs')/batch/'readback.jsonl').read_bytes()) for batch in ('rb17C','rb27B')}
(HERE/'results.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
