"""Offline X/Z/ZA test. Same source packets, actual gateway methods, no services.

    python3 -B tts/onset_audit/replay_za.py

Each real item replays only the first candidate. Counterexamples have an extra
controlled second attempt. No recording, log, or existing application is edited.
"""
import ast
import asyncio
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
from types import SimpleNamespace
from unittest.mock import patch
import wave

import numpy as np

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'reports/onsetZA'
ARMS=('X','Z','ZA')
SOURCES={'ttsB':10,'langA':24,'langB':24,'langT23':24}
GW='gateway/session_orchestrator.py'
WORKER='workers/qwen3_tts_server.py'
PREBUFFER_MS=150


def require(test,msg):
    if not test: raise ValueError(msg)


def digest(data):return hashlib.sha256(data).hexdigest()
def read(path):return json.loads(path.read_text())


def inputs():
    paths=[Path(__file__), ROOT/'runs/devB/env.json',ROOT/'runs/refB-common/voice.jsonl']
    for v in ARMS:
        paths += [ROOT/(v+'23.json')]+[ROOT/'apps'/v/n for n in (GW,WORKER,'web/index.html')]
    for name in SOURCES:
        paths += [ROOT/'runs'/name/n for n in ('tts.log','results.json')]
        paths += [ROOT/'reports/evidence'/f'{a}23-{name}-wire.json' for a in ARMS[1:]]
    for name in (WORKER,'web/index.html'):
        require(len({(ROOT/'apps'/a/name).read_bytes() for a in ARMS})==1,'worker or browser changed')
    require('c.head === null || c.head < now) c.head = now + 0.02' in (ROOT/'apps/X/web/index.html').read_text(),'browser policy changed')
    return {str(p.relative_to(ROOT)):digest(p.read_bytes()) for p in paths}


def config(arm):
    env={**read(ROOT/'runs/devB/env.json'), **read(ROOT/(arm+'23.json'))}
    require(env['APP_VARIANT']==arm and env['EDGE_TTS_PREBUFFER_MS']=='150' and env['TTS_RETRY_ABORT_MS']=='640','config drift')
    require(all(env[k]=='1' for k in ('TTS_ROBUST_STREAM','TTS_STOP_SILENCE','TTS_COMPLETION_V1','TTS_STREAM_QUIET')), 'missing streaming guard')
    return env


def methods(arm):
    tree=ast.parse((ROOT/'apps'/arm/GW).read_text())
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='VoiceSession')
    names={'_tts_stream_clause','_tts_stream_clause_robust','_edge_prebuffer_pcm'}
    cls.body=[n for n in cls.body if getattr(n,'name','') in names]
    require(len(cls.body)==3,'missing gateway methods')
    tree.body=ast.parse('from __future__ import annotations').body+[cls]
    return compile(tree,GW,'exec')


METHODS={a:methods(a) for a in ARMS}
LIMIT={'np':np}
_tree=ast.parse((ROOT/'apps/X'/WORKER).read_text())
_tree.body=[n for n in _tree.body if isinstance(n,ast.ClassDef) and n.name in ('SilenceLimit','GatewayCut')]
exec(compile(_tree,WORKER,'exec'),LIMIT)


class Wire:
    AF_INET=SOCK_STREAM=IPPROTO_TCP=TCP_NODELAY=SHUT_RDWR=0
    def __init__(self,attempts):
        self.attempts=attempts
        self.sent=[]
        self.now=0.
        self.closed=self.busy=0
        self.stops=[]
    def socket(self,*_):
        self.start=self.now
        self.index=-1
        self.frames,self.arrivals,self.total,self.trailer=self.attempts[len(self.sent)]
        self.cut=False
        return self
    def close(self):self.closed+=1
    def setblocking(self,*_):pass
    def setsockopt(self,*_):pass
    def shutdown(self,*_):pass
    def inc(self):self.busy+=1
    def dec(self):self.busy-=1
    async def sock_connect(self,*_):pass
    async def sock_sendall(self,s,data):
        req=json.loads(data)
        self.sent.append(req)
        require(req['stop_silence_v1']==[.01,640,1200] and req['completion_v1'],'unexpected request')
        self.limit=LIMIT['SilenceLimit'](*req['stop_silence_v1'])
    async def sock_recv(self,s,limit):
        self.index+=1
        if self.cut:return bytes(4)+b'Q1ST'
        if self.index==len(self.frames):
            self.now=self.start+self.total
            return bytes(4)+self.trailer
        data=self.frames[self.index]
        self.now=self.start+self.arrivals[self.index]
        try:self.limit.observe(np.frombuffer(data,'<i2'))
        except LIMIT['GatewayCut'] as exc:
            self.cut=True
            self.stops.append([len(self.sent),self.index,str(exc)])
        require(len(data)+4<=limit,'oversized recorded frame')
        return struct.pack('<I',len(data))+data


def schedule(chunks):
    # A web client starts 20 ms after the first packet or a depleted queue.
    spans=[];gaps=[];head=None;offset=0
    for arrival,data in chunks:
        start=head if head is not None and head>=arrival else arrival+20
        if head is not None and head<arrival:gaps.append((offset,start-head))
        end=offset+len(data)//2
        spans.append((offset,end,start))
        head=start+(end-offset)/24
        offset=end
    return spans,gaps,head


def play(chunks):
    pcm=b''.join(p for _,p in chunks)
    spans,gaps,end=schedule(chunks)
    def at(pos):return next(t+(pos-lo)/24 for lo,hi,t in spans if lo<=pos<hi)
    x=np.frombuffer(pcm,'<i2').astype(float)/32768
    rms=np.sqrt(np.mean(x[:len(x)//240*240].reshape(-1,240)**2,axis=1))
    hits=[int(i)*240 for i in np.flatnonzero(rms>.01)]
    times=list(map(at,hits))
    sustained=next((a for i,a in enumerate(times[:-2]) if times[i+2]-a<=40.001),None)
    gaps_voice=[g for pos,g in gaps if hits and hits[0]<pos<=hits[-1]]
    return dict(pcm_sha256=digest(pcm),audio_ms=len(pcm)/48,edge_ms=chunks[0][0] if chunks else None,
                web_start_ms=spans[0][2] if spans else None,voice_ms=times[0] if times else None,sustained_ms=sustained,
                last_voice_ms=times[-1]+10 if times else None,end_ms=end,active_ms=len(times)*10,
                stall_ms=sum(gaps_voice) if hits else None,all_stall_ms=sum(g for _,g in gaps) if chunks else None,
                web_packets=[[t,len(p)//2] for t,p in chunks],gaps=gaps)


async def replay(arm,text,attempts):
    w=Wire(attempts)
    loop=SimpleNamespace(get_running_loop=lambda:w,wait_for=asyncio.wait_for,CancelledError=asyncio.CancelledError)
    env=dict(os=os,np=np,asyncio=loop,socket=w,struct=struct,json=json,time=SimpleNamespace(perf_counter=lambda:w.now/1000),print=lambda *a,**kw:None)
    exec(METHODS[arm],env)
    s=env['VoiceSession']()
    vars(s).update(_trace=False,_tts_stream_host='offline',_tts_stream_port=0,tts_stream_sr=24000,_tts_inc=w.inc,_tts_dec=w.dec,
                   _tts_robust_candidates=lambda _: [text,'替代。'][:len(attempts)],_edge_tts_prebuffer_ms=PREBUFFER_MS)
    meta={};timing={};raw=[];edge=[]
    async def record():
        async for packet in s._tts_stream_clause(text,1,0,meta):
            raw.append((w.now,w.index,packet))
            yield packet
    with patch.dict(os.environ,config(arm),clear=True):
        async for packet in s._edge_prebuffer_pcm(record(),24000,timing):edge.append((w.now,packet))
    require(w.busy==0 and w.closed==len(w.sent)==meta['attempts'] and w.sent[0]['text']==text,'wire mismatch')
    require(b''.join(p for _,_,p in raw)==b''.join(p for _,p in edge),'prebuffer mutated PCM')
    require('error' not in meta or not meta['error'].startswith('transport_'),str(meta))
    return dict(**play(edge),wire_ms=raw[0][0] if raw else None,indices=[i for _,i,_ in raw],lengths=[len(p)//2 for _,_,p in raw],
                stream_end_ms=w.now,meta=meta,worker_stops=w.stops,first_committed=bool(raw and len(w.sent)==1))


def recordings(name):
    root=ROOT/'runs'/name
    data=read(root/'results.json')
    log=(root/'tts.log').read_text()
    require(log.count('[q3tts] listening on ')==1 and re.search(r'^\[q3tts\] ready .* sr=24000$',log,re.M),'bad worker log')
    reports=re.findall(r'^\[q3tts\] text=(.+?) chunks=(\d+) .* complete=(True|False)$',log,re.M)
    require(len(reports)==len(data['rows'])==SOURCES[name],'missing recordings')
    require([(r['key'],r['round']) for r in data['rows']]==[(k,i) for i in range(data['rounds']) for k in data['texts']], 'request order')
    for row,(logged,n,complete) in zip(data['rows'],reports):
        key=row['key']+'_'+str(row['round']);text=data['texts'][row['key']]
        pcm=(root/'pcm'/(key+'.pcm')).read_bytes()
        sizes=row['packet_samples'];arrivals=row['arrivals_ms'];total=row['total_ms']
        require(ast.literal_eval(logged)==text[:24] and int(n)==len(arrivals)==len(sizes),'worker alignment '+key)
        require(len(pcm)==2*sum(sizes)==2*row['samples'] and digest(pcm)==row['sha256'],'PCM integrity '+key)
        require(all(k>0 for k in sizes) and all(math.isfinite(t) for t in [*arrivals,total]) and
                0<=arrivals[0] and arrivals==sorted(arrivals) and arrivals[-1]<=total,'packet clock')
        x=np.frombuffer(pcm,'<i2').astype(float)/32768
        hits=np.flatnonzero(np.mean(x[:len(x)//240*240].reshape(-1,240)**2,axis=1)>.01**2)
        require(row['active_ms']==len(hits)*10 and row['lead_ms']==(int(hits[0])*10 if len(hits) else None),'energy mismatch '+key)
        packets=[];i=0
        for k in sizes:packets.append(pcm[i:i+2*k]);i+=2*k
        yield dict(run=name,key=key,text=text,source_sha256=row['sha256'],source_complete=complete=='True',
                   source_lead_ms=row['lead_ms'],source_active_ms=row['active_ms']), (packets,arrivals,total,b'Q1OK' if complete=='True' else b'Q1NO')


async def actual():
    results=[]
    for name in SOURCES:
        historical={a:read(ROOT/'reports/evidence'/f'{a}23-{name}-wire.json') for a in ARMS[1:]}
        for idx,(item,attempt) in enumerate(recordings(name)):
            for arm in ARMS:
                r=item[arm]=await replay(arm,item['text'],[attempt])
                e=historical['Z' if arm=='X' else arm][idx]
                ref=e['X' if arm=='X' else 'candidate']
                require(e['key']==item['key'] and r['indices']==ref['indices'] and r['lengths']==ref['lengths'] and
                        r['pcm_sha256']==ref['digest'] and r['meta']['failed']==ref['meta']['failed'],'prior wire mismatch '+item['key'])
            require(len({item[a]['pcm_sha256'] for a in ARMS})==1,'actual PCM changed')
            if item['ZA']['wire_ms']!=item['Z']['wire_ms']:
                prefix=b''.join(attempt[0][:item['ZA']['indices'][0]+1])
                x=np.frombuffer(prefix,'<i2').astype(np.float32)/32768
                level=np.sqrt(np.mean(x[:len(x)//120*120].reshape(-1,120)**2,axis=1))
                windows50=[level[max(0,i-10):i] for i in range(1,len(level)+1)]
                item['max_anchors']=max(int((w>.01).sum()) for w in windows50 if (w>.005).sum()>=6)
            results.append(item)
    return results


def transient():
    base=ROOT/'runs/refB-common'
    ids={'w06_long_input','p04_long_pause600'}
    samples=[];provenance={}
    for r in map(json.loads,(base/'voice.jsonl').read_text().splitlines()):
        if r['id'] not in ids:continue
        clauses=[x for _,x in r['events'] if x['type']=='tts_clause']
        c=clauses[4]
        require(c['tail_cut'] and not c['failed'] and c['speech_ms']==c['audio_ms']==10,'transient label')
        path=base/(r['tag']+'.wav')
        with wave.open(str(path),'rb') as w:
            require((w.getsampwidth(),w.getnchannels(),w.getframerate())==(2,1,24000) and
                    w.getnframes()==sum(x['audio_ms']*24 for x in clauses),'unexpected transient file')
            pos=int(sum(x['audio_ms']*24 for x in clauses[:4]))
            w.setpos(pos);samples.append(w.readframes(240))
        provenance[r['id']]=dict(path=str(path.relative_to(ROOT)),sha256=digest(path.read_bytes()),first_sample=pos)
    require(set(provenance)==ids and len(samples)==2 and samples[0]==samples[1] and len(samples[0])==480,'transient mismatch')
    return samples[0],provenance


def tone(ms,level=.04,hz=400):
    x=np.sin(np.arange(ms*24)*2*np.pi*hz/24000)
    return np.rint(x*(32768*level*math.sqrt(2))).astype('<i2').tobytes()


def windows(pulses=(),noise=(),level=.007):
    # Indices are zero-based 5 ms bins. One 0.25 FS sample is strong in a 5 ms bin.
    x=np.zeros((max([0,*noise,*pulses])+1,120))
    rng=np.random.default_rng(1218)
    for i in noise:
        z=rng.standard_normal(120)
        x[i,:]=z*level/np.sqrt(np.mean(z*z))
    for i in pulses:x[i,60]+=.25
    return np.rint(x*32768).astype('<i2').tobytes()


def attempt(pcm,sizes=(160,240),interval=160):
    require(len(pcm)%48==0,'whole ms fixtures only')
    packets=[]
    while pcm:
        n=sizes[min(len(packets),len(sizes)-1)]*48
        packets.append(pcm[:n]);pcm=pcm[n:]
    times=[100+i*interval for i in range(len(packets))]
    return packets,times,times[-1]+3,b'Q1OK'


def fixtures():
    snippet,_=transient();suffix=bytes(1300*48)
    for key,pcm in [
        ('silence',bytes(48*100)),('weak_only',windows(noise=range(24))),('pulse',windows([0])),
        ('real_10ms_plus_quiet',snippet),('pulse_4weak',windows([0],range(1,5))),
        ('pulse_5weak_low',windows([0],range(1,6),.0049)),('pulse_5weak_high',windows([0],range(1,6),.0051)),
        ('pulse_in_hiss',windows([5],range(24))),('weak_before_pulse',windows([5],range(5))),
        ('weak_gapped',windows([0],[1,3,5,7,9])),('weak_outside',windows([0],[1,3,5,7,10])),
        ('three_clicks',windows([0,3,6])),('four_clicks',windows([0,3,6,9])),
        ('four_outside',windows([0,3,6,10])),('loud_noise',windows(noise=range(8),level=.013))]:
        yield key,'negative',attempt(pcm+suffix)
    yield 'pulse_short_eos','negative',attempt(windows([0])+bytes(5*48))
    yield 'tone20','control',attempt(tone(20))
    yield 'tone20_split','control',attempt(bytes(150*48)+tone(20)+bytes(50*48))
    yield 'tone_weak_anchor','control',attempt(tone(5)+tone(25,.007))
    yield 'delayed_tone','control',attempt(windows([0])+bytes(300*48)+tone(80))
    # Same PCM and duration. The 640 ms cutoff is checked only on an unconfirmed packet boundary after a click.
    late=windows([0])+bytes(640*48)+tone(80)
    yield 'late_boundary640','boundary',attempt(late)
    yield 'late_boundary720','boundary',attempt(late,(160,280))


async def examples():
    alt=tone(160,.05,600);rows=[]
    for key,kind,first in fixtures():
        source=b''.join(first[0]);x=np.frombuffer(source,'<i2').astype(float).reshape(-1,120)/32768
        rms=np.sqrt(np.mean(x*x,axis=1))
        item=dict(key=key,kind=kind,source_sha256=digest(source),packet_ms=[len(p)//48 for p in first[0]],
                  strong_bins=np.flatnonzero(rms>.01).tolist(),weak_or_strong_bins=np.flatnonzero(rms>.005).tolist())
        for arm in ARMS:
            r=item[arm]=await replay(arm,'首选。',[first,attempt(alt)])
            require(not r['meta']['failed'],'lost alternative '+key)
            if not r['first_committed']:
                require(r['meta']['attempts']==2 and r['pcm_sha256']==digest(alt) and not r['meta']['tail_cut'],'retry leaked PCM '+key)
        rows.append(item)
    return rows


METRICS=('wire_ms','edge_ms','voice_ms','sustained_ms','stall_ms','last_voice_ms','end_ms')


def stats(values):
    v=sorted(values)
    return dict(n=len(v),mean=sum(v)/len(v),p50=v[math.ceil(.5*len(v))-1],p95=v[math.ceil(.95*len(v))-1],
                min=v[0],max=v[-1],increased=sum(t>1e-6 for t in v),decreased=sum(t< -1e-6 for t in v))


def summary(rows):
    answer={}
    for name in ('all',*SOURCES):
        group=[r for r in rows if name=='all' or r['run']==name]
        ok=[r for r in group if all(r[a]['first_committed'] for a in ARMS)]
        require(all(all(r[a]['first_committed']==r['X']['first_committed'] and r[a]['meta']==r['X']['meta'] for a in ARMS) for r in group),'outcome mismatch')
        answer[name]=dict(n=len(group),accepted=len(ok),unique_text=len({r['text'] for r in group}),
            unique_pcm=len({r['source_sha256'] for r in group}),incomplete=sum(not r['source_complete'] for r in group),
            tail_cut=sum(r['X']['meta']['tail_cut'] for r in ok),
            no_active=sum(r['source_active_ms']==0 for r in group),
            missed_active=sum(r['source_active_ms']>0 and not r['X']['first_committed'] for r in group),
            absolute={a:{k:stats([r[a][k] for r in ok]) for k in METRICS} for a in ARMS},
            delta={a:{k:stats([r[a][k]-r['X'][k] for r in ok]) for k in METRICS} for a in ARMS[1:]})
    return answer


def export(path,rows):
    base=['run','key','kind','text','source_sha256','source_complete','source_lead_ms','source_active_ms','max_anchors']
    with path.open('w',encoding='utf-8',newline='') as f:
        out=csv.writer(f);out.writerow(base+['arm','first_committed','attempts','failed','tail_cut','error','pcm_sha256','audio_ms',*METRICS]+['delta_'+k for k in METRICS])
        for row in rows:
            for a in ARMS:
                r=row[a];m=r['meta']
                out.writerow([row.get(k) for k in base]+[a,r['first_committed'],m['attempts'],m['failed'],m['tail_cut'],m.get('error'),r['pcm_sha256'],r['audio_ms']]+[r[k] for k in METRICS]+[r[k]-row['X'][k] if row['X'][k] is not None and r[k] is not None else None for k in METRICS])


def markdown(result):
    totals=result['summary'];overall=totals['all'];cases=result['fixtures']
    negative=[r for r in cases if r['kind']=='negative']
    counts=' / '.join(str(sum(r[a]['first_committed'] for r in negative)) for a in ARMS)
    lines=[f'''# X、Z、ZA 起音重放与脉冲误判

**建议先选 Z 做重试保护，保留 X 作时延基准。** ZA 在录音上比 Z 更早放行，但单个脉冲叠加底噪就能让它停止重试。若把错失可重试语音看得比约一包的等待代价更重，Z 最符合这一取舍。Z 也会放过密集点击，且会拒绝弱起音对照，仍需听测。

## 录音重建

共 {overall['n']} 次直连合成，{overall['unique_text']} 条不同文本、{overall['unique_pcm']} 份不同输入 PCM。三个版本逐条输出音频哈希、首尝试放行与截尾均一致。放行 {overall['accepted']} 条，均有持续响声，含 3 条 `pause_0` 尾截。三个 lang 组各有 `retry_0`、`story_0`、`polyphone_0`、`rhetorical_0` 全程无活动，合计 {overall['no_active']} 条且 worker 均未完整结束。另有 {overall['missed_active']} 条 `fruit_0` 原始录音到 3900 ms 才出现活动，被共用 640 ms 静音截止挡住。未发现仅由本次判据差异导致的整条漏放或新增挽回。

按实际发送的每条文本单独作为首分句，只重建第一次合成。固定直连请求的相对到包时间，运行三个版本网关原函数、worker 静音限制和完成协议，复核既有包级证据。网关累计至少 150 ms PCM 后整包发送，不足时结束即发。浏览器首次起播和队列耗尽后再等 20 ms。省略网络、线程、设备开销及后续重试，不能据此推断真实端到端时延、听懂率或误报率。

下表按每组放行记录逐对减 X，单位 ms，包含零差值。延后数按播放首响计。分位数取排序第 ⌈p×n⌉ 个。末响为最后活动窗末端，断供为第一至最后活动窗起点之间的排队缺口，负数表示减少。

| 组别 | 版本 | 放行/总数 | 首包均差 | 首响延后数 | 首响均差 | 首响 P50 | 首响 P95 | 首响最大 | 持续响均差 | 断供均差 | 末响均差 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|''']
    for name,s in totals.items():
        for arm,d in s['delta'].items():
            v=d['voice_ms']
            lines.append(f"| {name} | {arm} | {s['accepted']}/{s['n']} | {d['wire_ms']['mean']:.1f} | {v['increased']} | {v['mean']:.1f} | {v['p50']:.1f} | {v['p95']:.1f} | {v['max']:.1f} | {d['sustained_ms']['mean']:.1f} | {d['stall_ms']['mean']:.1f} | {d['last_voice_ms']['mean']:.1f} |")
    lines.append('''
首包取网关首次产出 PCM 的时刻。播放首响按 24 kHz 波形中首个 RMS > 0.01 的 10 ms 窗起点映射到浏览器时钟。持续响取 50 ms 内至少 3 个活动窗的首窗起点。两者均为能量代理指标，短脉冲也可能触发首响。

### ZA 比 Z 提早放行的全部记录

强窗列统计 ZA 首次放行前缀内，满足至少 6 个 RMS > 0.005 窗的任一 50 ms 区间中，RMS > 0.01 的 5 ms 窗最多有几个。`currency_0` 的收益依赖单强窗，`langA` 这一条还多了同等长度的断供。

| 来源 | 键 | 强窗最多 | 首响提前 ms | 额外断供 ms |
|---|---|---:|---:|---:|''')
    for r in result['actual']:
        if 'max_anchors' in r:
            lines.append(f"| {r['run']} | {r['key']} | {r['max_anchors']} | {r['Z']['voice_ms']-r['ZA']['voice_ms']:.1f} | {r['ZA']['stall_ms']-r['Z']['stall_ms']:.1f} |")
    lines.append(f'''
## 受控反例与重试

网关以 5 ms 窗计算 RMS。X 有一个强窗即放行。Z 要求最近 10 窗中至少 4 个强窗。ZA 另允许至少 1 个强窗且至少 6 个超过半阈值的窗，强窗可计入这 6 个。所有条件均允许不连续窗口。

在 {len(negative)} 条刻意构造的负例中，X / Z / ZA 分别误放 **{counts}** 条。这些计数仅用于比较边界。每条后备尝试都固定为 160 ms 的 600 Hz 正弦，所有重试均校验后备 PCM 哈希 并排除前段泄漏。首尝试一旦输出，预缓冲也无法重新开启重试。表中“截尾”表示已放行首尝试且随后发生尾截，“首选”表示首尝试放行且未截尾。

| 条件 | 用例 | X | Z | ZA |
|---|---|---|---|---|''')
    for r in cases:
        labels=['重试' if not r[a]['first_committed'] else '截尾' if r[a]['meta']['tail_cut'] else '首选' for a in ARMS]
        lines.append('| '+' | '.join([r['kind'],r['key'],*labels])+' |')
    lines.append(f'''
- `real_10ms_plus_quiet` 从两条 refB-common 尾截音频中取相同的 10 ms 片段，拼入 1300 ms 人工静音。其余样本为人工生成。单脉冲为一个 0.25 满幅样本，短窗噪声按固定种子逐窗定标。
- 单脉冲再加 5 个 RMS 0.0051 的弱窗即骗过 ZA。将噪声降到 0.0049 或仅给 4 个弱窗则拦截。噪声先于脉冲、与脉冲叠加或间隔出现仍可能误放。4 个分散脉冲或 40 ms 强噪声能骗过三版。
- `tone_weak_anchor` 用 5 ms 强正弦接 25 ms 弱正弦，Z 会换后备。`tone20_split` 虽有确认延迟，但 150 ms 预缓冲把差异吸收。这些控制信号仅检验算法边界。
- 最后两例源 PCM 相同。一个脉冲之后在 645 ms 开始连续正弦。Z 和 ZA 在未确认时在包尾检查累计时长，若恰有 640 ms 包边界会放弃，若同一包延至 720 ms 则确认。强脉冲已使 worker 切换到 1200 ms 尾静音限制。

## 复现与文件

在 nx-eval 根目录执行 `python3 -B tts/onset_audit/replay_za.py`，测试用 `python3 -B -W error tts/onset_audit/test_replay_za.py -v`。仅需本地 Python、NumPy 和已存输入，无服务调用。

[逐条录音]({(OUT/'recordings.csv').as_uri()}) 与 [反例结果]({(OUT/'counterexamples.csv').as_uri()}) 按版本分行。反例的时间含模拟重试，不能纳入录音统计。[核对明细]({(OUT/'audit.json').as_uri()}) 包含输入哈希、瞬态取样位置、输出哈希、原包下标、浏览器队列、完成状态、截止与统计。缺失时间保留为空。''')
    return '\n'.join(lines)+'\n'


async def main():
    provenance=inputs()
    rows=await actual();cases=await examples()
    report=dict(input_sha256=provenance,transient=transient()[1],prebuffer_ms=PREBUFFER_MS,
                web_startup_ms=20,summary=summary(rows),actual=rows,fixtures=cases)
    require(inputs()==provenance,'inputs changed while replaying')
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    export(OUT/'recordings.csv',rows);export(OUT/'counterexamples.csv',cases)
    (OUT/'report.md').write_text(markdown(report))
    print('PASS',len(rows),'recordings',len(cases),'fixtures',OUT)


if __name__=='__main__':asyncio.run(main())
