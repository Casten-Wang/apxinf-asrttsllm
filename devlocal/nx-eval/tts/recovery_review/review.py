"""Strictly offline. Replay Z with recorded T23 frames and deterministic virtual time.

    python3 -B tts/recovery_review/review.py
    python3 -B tts/recovery_review/review.py --rb rbPhrase --rb rbNums --out with_rb
    python3 -B tts/recovery_review/review.py --gateway EXISTING_RUN --rb EXISTING_READBACK --out measured

Inputs must be completed local run directories. No worker, ASR service or socket.
"""
import argparse
import ast
import asyncio
from collections import Counter,defaultdict
import json
import os
from pathlib import Path
import re
import struct
import sys
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(HERE.parent))
from onset_audit import replay_za as z
from number_audit import audit as num
import readback_report as rb
from readback import resample,score
from tts_probe import measure
from phrasing import corpus
from mandarin import texts as mandarin
from clause_eval import corpus as clause_plan

read,sha,require=z.read,z.digest,z.require
SOURCES={'langT23':24,'phraseT23':24,'numbersT23':20}
CONF=z.config('Z')
GW=ROOT/'apps/Z'/z.GW


def gateway(grace=False):
    names=set(('''_tts_sanitize_text _tts_clause_base _tts_robust_candidates _tts_robust_clean_text
        _tts_clause_candidates _tts_clause_text _tts_terminal_safe _tts_punct_clean
        _tts_stream_clause _tts_stream_clause_robust _edge_prebuffer_pcm''').split())
    source=GW.read_text()
    if grace:
        # In memory only. Neither change worker silence thresholds nor lower the four-window test.
        before='if tail_aborted or checked_windows * win_ms >= abort_ms:'
        after='if tail_aborted or checked_windows * win_ms >= abort_ms + (0.0 if trimming else 240.0):'
        require(source.count(before)==1,'Z guard changed')
        source=source.replace(before,after)
    tree=ast.parse(source);cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='VoiceSession')
    cls.body=[n for n in cls.body if getattr(n,'name',None) in names]
    require(len(cls.body)==len(names),'Z methods changed')
    tree.body=ast.parse('from __future__ import annotations').body+[cls]
    return compile(tree,str(GW),'exec')


CODE=gateway();GRACE=gateway(True)


def run_path(label):
    require(re.fullmatch('[a-zA-Z0-9_-]+',label),'use a local run name')
    return ROOT/'runs'/label


def readbacks(labels):
    paths=[run_path(label) for label in labels];notes=[]
    index=rb.readbacks(paths,notes)
    require(not notes,str(notes))
    return index


def reading(index,run,key,text,ref,pcm):
    tag=key+'_0';entries=index.get((run,tag),[])
    out=dict(status='missing',heard=None,reference=ref)
    if not entries:return out
    if len(entries)!=1:return dict(out,status='ambiguous')
    _,entry=entries[0];out.update(raw_heard=entry.get('heard'),raw_status=entry.get('status'))
    if not pcm:return dict(out,status='no_pcm')
    if entry.get('status')!='ok' or entry.get('excluded')!=[]:return dict(out,status='unusable')
    if (entry.get('expected_bytes')!=len(pcm) or entry.get('expected_sha256')!=sha(pcm) or
        num.verify_chunks(entry,len(pcm)//2)):
        return dict(out,status='mismatch')
    rec=dict(run=run,key=key,tag=tag,text=text,flags=[],sha256=sha(pcm),samples=len(pcm)//2,valid=True,round=0)
    rb.attach_readback(rec,index)
    if rec['rb_status']!='ok':return dict(out,status=rec['rb_status'])
    for c in entry['chunks']:
        samples=np.frombuffer(pcm,'<i2')[c['start_sample']:c['end_sample']]
        if sha(resample(samples))!=c.get('asr_input_sha256'):return dict(out,status='asr_input_mismatch')
    heard=rec['heard'];s=score(ref,heard)
    out.update(status='ok',heard=heard,score=s,flags=rec['flags'])
    if run=='numbersT23':out['numeric']=num.assess(key.rsplit('_',1)[0],heard)
    return out


def collect(index):
    ptexts,prefs,groups=corpus()
    plans={'langT23':(mandarin,mandarin),'phraseT23':(ptexts,prefs),
           'numbersT23':tuple({k:v[i] for k,v in num.PLAN.items()} for i in (0,1))}
    rows={};bank={};refs={}
    for run,(texts,references) in plans.items():
        base=run_path(run)
        require(read(base/'invocation.json')['arm']=='T23' and read(base/'results.json')['texts']==texts,'probe drift')
        if run!='langT23':require(read(base/'references.json')==references,'reference drift')
        if run=='phraseT23':require(read(base/'phrasing.json')['groups']==groups,'group drift')
        with patch.dict(z.SOURCES,SOURCES):
            for info,attempt in z.recordings(run):
                key=info['key'].removesuffix('_0');text=info['text'];uid=run+'/'+key
                require(uid not in rows and key in texts and texts[key]==text,'key mismatch')
                rec=reading(index,run,key,text,references[key],b''.join(attempt[0]))
                pcm=b''.join(attempt[0]);samples=np.frombuffer(pcm,'<i2').astype(np.float32)/32768
                levels=np.sqrt(np.mean(samples[:len(samples)//120*120].reshape(-1,120)**2,axis=1))
                hits=np.flatnonzero(levels>.01)
                confirm=next((int(t+1)*5 for t in hits if np.count_nonzero(levels[max(0,t-9):t+1]>.01)>=4),None)
                rows[uid]=dict(**info,id=uid,reference=references[key],readback=rec,
                               first_strong_windows_ms=(hits[:5]*5).tolist(),earliest_confirmation_ms=confirm)
                bank[uid]=attempt;refs[run,text]=uid
    require(len(rows)==sum(SOURCES.values()),'incomplete corpus')
    return rows,bank,refs,groups


class ReplayWire(z.Wire):
    def __init__(self):
        self.costs=[]
        super().__init__([])
    def close(self):
        self.costs.append(self.now-self.start)
        super().close()


async def exercise(text,bank,forced=None,grace=False):
    """Limit replay to an unbroken recorded prefix. A missing next attempt is unknown."""
    w=ReplayWire()
    loop=SimpleNamespace(get_running_loop=lambda:w,wait_for=asyncio.wait_for,CancelledError=asyncio.CancelledError)
    ns=dict(os=os,np=np,re=re,asyncio=loop,socket=w,struct=struct,json=json,time=SimpleNamespace(perf_counter=lambda:w.now/1000),print=lambda *a,**k:None)
    exec(GRACE if grace else CODE,ns);s=ns['VoiceSession']()
    vars(s).update(_trace=False,_tts_stream_host='offline',_tts_stream_port=0,tts_stream_sr=24000,_tts_inc=w.inc,_tts_dec=w.dec,_edge_tts_prebuffer_ms=150)
    meta={};wire=[];edge=[]
    async def source():
        async for data in s._tts_stream_clause(text,1,0,meta):
            wire.append((w.now,len(w.sent),data));yield data
    with patch.dict(os.environ,CONF,clear=True):
        order=s._tts_robust_candidates(text) if forced is None else forced
        prefix=[]
        for t in order:
            if t not in bank:break
            prefix.append(t);w.attempts.append(bank[t][1])
        if prefix:
            s._tts_robust_candidates=lambda _:prefix
            async for packet in s._edge_prebuffer_pcm(source(),24000,{}):edge.append((w.now,packet))
    sent=[r['text'] for r in w.sent]
    require(sent==prefix[:len(sent)] and len(sent)==w.closed==meta.get('attempts',0) and w.busy==0,'attempt mismatch')
    require(all(i==len(sent) for _,i,_ in wire),'post-commit retry')
    require(not meta.get('error','').startswith('transport_'),'unexpected transport error')
    pcm=b''.join(p for _,p in edge)
    require(pcm==b''.join(p for _,_,p in wire),'prebuffer changed output')
    absent=order[len(sent)] if not pcm and len(sent)<len(order) else None
    require(not absent or absent not in bank,'improper early stop')
    timing=z.play(edge)
    status=('unknown' if absent else 'failed' if meta['failed'] else 'tail_cut' if meta['tail_cut'] else
            'short' if timing['active_ms']<100 else 'emitted')
    if sent:require(meta['failed']==(not pcm),'bad completion signal')
    return dict(order=order,status=status,missing=absent,attempts_observed=len(sent),attempt_ms=w.costs,
                attempt_sources=[bank[t][0] for t in sent],tts_text=sent[-1] if pcm else None,
                stops=w.stops,observed_ms=w.now,wire_ms=wire[0][0] if wire else None,
                error=meta.get('error'),**timing)


def summarize(rows):
    counts={}
    for run in SOURCES:
        source=[r for r in rows.values() if r['run']==run]
        counts[run]=dict(n=len(source),readback=dict(Counter(r['readback']['status'] for r in source)),
          direct=dict(Counter(r['literal']['status'] for r in source)),z=dict(Counter(r['z']['status'] for r in source)),
          grace=dict(Counter(r['grace']['status'] for r in source)),
          grace_deltas=[r['id'] for r in source if r['grace']!=r['z']],
          changed=[r['id'] for r in source if r['text']!=r['z']['order'][0]],
          recovered=[r['id'] for r in source if r['z']['attempts_observed']>1 and r['z']['status']=='emitted'],
          unknown=[r['id'] for r in source if r['z']['status']=='unknown'])
    return counts


async def review(index):
    rows,bank,refs,groups=collect(index)
    for uid,row in rows.items():
        run=row['run'];text=row['text']
        # Match exact TTS payloads, preferring same-run frames. Other T23 input only for an exact string.
        lookup={t:(ref,bank[ref]) for (src,t),ref in refs.items()}
        lookup.update({t:(ref,bank[ref]) for (src,t),ref in refs.items() if src==run})
        row['literal']=await exercise(text,lookup,[text])
        row['z']=await exercise(text,lookup)
        row['grace']=await exercise(text,lookup,grace=True)
        for label in ('literal','z','grace'):
            r=row[label]
            if r['tts_text']:
                selected=rows[r['attempt_sources'][-1]]
                r['source_readback']=selected['readback']['status']
                r['same_pcm_as_source']=r['pcm_sha256']==selected['source_sha256']
    contrasts=[]
    for group in groups:
        base,other=[rows['phraseT23/'+group[k]] for k in ('baseline','variant')]
        g=dict(**group,original=base['literal']['status'],z=base['z']['status'],variant_alone=other['literal']['status'],
               in_z=other['text'] in base['z']['order'])
        if not base['literal']['audio_ms'] and rb.norm(base['text'])==rb.norm(other['text']):
            texts=[base['text'],other['text']]
            lookup={r['text']:(r['id'],bank[r['id']]) for r in (base,other)}
            g['paired_retry']=await exercise(base['text'],lookup,texts)
        if group['split']:
            parts=[rows['phraseT23/'+key]['literal'] for key in group['split']]
            g['split_all_emitted']=all(p['status']=='emitted' for p in parts)
            g['split_total_ms']=sum(p['observed_ms'] for p in parts)
        contrasts.append(g)
    for row in rows.values():
        if row['run']=='numbersT23':
            core=row['text'].rstrip('。')
            clean=lambda t:t.rstrip('。！，') if row['key'].endswith('_literal_0') else t.rstrip('。！，').replace('，','')
            require(all(clean(t)==clean(core) for t in row['z']['order']),'number changed')
    controls={}
    late=z.attempt(z.windows([0,140,142,144,146])+bytes(1300*48))
    for key,kind,first in [*z.fixtures(),('late_clicks','negative',late)]:
        if kind!='negative':continue
        pair={'首选。':('first',first),'首选！':('other',z.attempt(z.tone(160,.05,600)))}
        controls[key]={label:await exercise('首选。',pair,grace=label=='grace') for label in ('z','grace')}
    return dict(rows=rows,groups=contrasts,summary=summarize(rows),controls=controls)


def measured_row(r,pcm):
    """Validate a clause_eval row. Output with a cut or no speech never counts as recovery."""
    n=r['packet_samples'];t=r['arrivals_ms'];total=r['total_ms'];m=r['gateway']
    require(len(n)==len(t) and all(type(v) is int and v>0 for v in n) and t==sorted(t) and
            all(0<=v<=total for v in t) and np.isfinite(total) and total>=0,'bad packet clock')
    require(len(pcm)==2*sum(n)==2*r['samples'] and sha(pcm)==r['sha256'],'PCM mismatch')
    data=[];offset=0
    for size in n:data.append(pcm[offset:offset+2*size]);offset+=2*size
    active=measure(data,t,total)['active_ms'] if data else 0
    require(active==r['active_ms'],'active time mismatch')
    tries=m.get('attempts') if r.get('metadata') else None
    if tries is not None:
        require(type(tries) is int and tries>=1,'invalid attempt count')
        if 'candidates' in m:
            require(tries<=len(m['candidates']) and (m.get('transport_error') or m['tts_text']==m['candidates'][tries-1]),'candidate mismatch')
    status=('transport' if m.get('transport_error') else 'inconsistent' if m.get('failed') and pcm or m.get('tail_cut') and not pcm else
            'failed' if m.get('failed') else 'no_pcm' if not pcm else 'tail_cut' if m.get('tail_cut') else
            'short' if active<100 else 'emitted' if tries and m.get('failed') is False and m.get('tail_cut') is False else 'unverified')
    return dict(status=status,attempts=tries,retried=tries>1 if tries else None,active_ms=active,metadata=m,
                recovered=(tries>1 and status=='emitted') if tries else None,total_ms=total,sha256=sha(pcm))


def measured(base,index):
    raw=read(base/'results.json');refs=read(base/'references.json')
    require(raw['scope']=='gateway_clause' and raw['rounds']==1 and refs.keys()==raw['texts'].keys(),'not a gateway clause run')
    require(raw['mode'] in ('dev','holdout') and (raw['texts'],refs)==clause_plan(raw['mode']),'altered evaluation plan')
    grouped=defaultdict(list)
    for r in raw['rows']:
        require(r['key'] in refs and r['round']==0,'unplanned row')
        grouped[r['key']].append(r)
    results={}
    for key,text in raw['texts'].items():
        records=grouped[key];tag=key+'_0'
        if len(records)!=1:
            results[key]=dict(status='missing' if not records else 'duplicate');continue
        try:
            require(re.fullmatch('[a-zA-Z0-9_-]+',key),'invalid key')
            pcm=(base/'pcm'/(tag+'.pcm')).read_bytes()
            item=measured_row(records[0],pcm)
        except (ValueError,KeyError,TypeError,OSError) as e:
            results[key]=dict(status='invalid',reason=str(e));continue
        results[key]=item
        item['readback']=reading(index,base.name,key,text,refs[key],pcm)
        if not pcm:item['readback']['status']='no_pcm'
    return dict(run=base.name,planned=len(results),counts=dict(Counter(r['status'] for r in results.values())),
                readback=dict(Counter(r.get('readback',{}).get('status','not_validated') for r in results.values())),
                known_attempts=sum(r.get('attempts') is not None for r in results.values()),
                retried=[k for k,r in results.items() if r.get('retried')],recovered=[k for k,r in results.items() if r.get('recovered')],
                rows=results)


def sealed(labels):
    files=[Path(__file__),GW,ROOT/'apps/Z'/z.WORKER,ROOT/'Z23.json',ROOT/'runs/devB/env.json',
           ROOT/'readback/readback.py',*[HERE.parent/path for path in ['onset_audit/replay_za.py','number_audit/audit.py','readback_report.py',
           'tts_probe.py','phrasing.py','mandarin.py','numerals.py','clause_eval.py','heldout.py']]]
    for name in SOURCES:
        base=run_path(name);files.extend([base/f for f in ('results.json','tts.log','invocation.json')])
        if name!='langT23':files.append(base/'references.json')
    files.append(run_path('phraseT23')/'phrasing.json')
    files.append(run_path('refB-common')/'voice.jsonl')
    files.extend(ROOT/r['path'] for r in z.transient()[1].values())
    files.extend(run_path(n)/'readback.jsonl' for n in labels)
    return {str(p.relative_to(ROOT)):sha(p.read_bytes()) for p in files}


def markdown(j):
    rows=j['rows'];summary=j['summary']
    counts=lambda d:'/'.join(str(d.get(x,0)) for x in ('emitted','tail_cut','failed','unknown'))
    lines=['''# 网关 Z 无声恢复核查

**建议保留 Z 的四窗确认、640 ms 纯静音截止、句中合并和现有重试顺序。** 最小改动是增加“首尝试无输出、换候选、换候选后有声、尾截、仍失败、回读缺失”的分项统计，尤其记录未确认瞬态。仅把瞬态后的确认时间延长约一包作为可选对照。现有样本显示它会延后真实失败的处理，尚无足够证据修改默认值。

## 按请求重建

分别列出正常放行 / 尾截 / 无输出 / 未知。“原文”只把直连原文送过 Z 的门限和裁剪一次。“Z”使用真实候选顺序，严格逐字查找已有直连音频，同一批次优先，允许其他 T23 批次同文本。遇到第一个缺录候选即停止，既不跳到后面的成功尝试，也不记失败。放行要求至少 100 ms 活动、无失败或尾截，仍有可能漏字。

| 来源 | 请求数 | 原文 | Z | 延长确认 | Z 重试放行 | 原始 PCM 有效回读 | Z 输出等同有回读的所选原始 PCM |
|---|---:|---|---|---|---:|---:|---:|''']
    for name,s in summary.items():
        exact=sum(row['z'].get('source_readback')=='ok' and row['z'].get('same_pcm_as_source') for row in rows.values() if row['run']==name)
        lines.append(f"| {name} | {s['n']} | {counts(s['direct'])} | {counts(s['z'])} | {counts(s['grace'])} | {len(s['recovered'])} | {s['readback'].get('ok',0)} | {exact} |")
    lines.append(f'''
共 {len(rows)} 次请求，{len({r['text'] for r in rows.values()})} 个不同输入。仅使用已完成的直连录音模拟每条独立首分句，未执行模型。重复请求不独立。计时依次累加相应包的实测相对时刻，含首分句 150 ms 预缓冲及网页初始或断供后 20 ms，不含跨请求的进程清理、排队与网络时延。不能将重放值视为在板端测得的重试耗时。

### 影响选择的记录

仅展示原文未放行、候选变化或 Z 未知的行。合并句中标点属于首选改写。已出包不再重试，单列尾截。时间为重建的首次 10 ms RMS > 0.01 窗和 50 ms 中至少 3 个活动窗的首窗时刻，单位 ms。

| 来源与键 | 原文 | Z | 实际重放次数 | Z 已选或首个缺录文本 | Z 首响 / 持续响 | 延长后首响 / 持续响 |
|---|---|---|---:|---|---|---|''')
    def times(r):return '—' if r['sustained_ms'] is None else f"{r['voice_ms']:.1f} / {r['sustained_ms']:.1f}"
    for key,row in rows.items():
        orig=row['literal'];r=row['z']
        if orig['status']=='emitted' and r['status']=='emitted' and row['text']==r['tts_text']:continue
        lines.append(f"| {key} | {orig['status']} | {r['status']} | {r['attempts_observed']} | {r['missing'] or r['tts_text']} | {times(r)} | {times(row['grace'])} |")
    lines.append('''
## 对照判断

- “首先。”仅出现 10 ms 活动。Z 原有四窗要求挡下误触发，改用“首先！”后发声。苹果、时光同样由现有叹号备选放行。小明、科学模拟和反问句由首选内部逗号避开原文的尾截或无声。两组分拆的两个部分均有输出，缺少支持默认多一次请求的证据。
- “银行门口，停着一辆自行车。”可在人工指定的第二请求中放行，但它不在 Z 的候选列表。“猕猴桃和柚子，都含有维生素。”仍无活动，原文直到 3900 ms 才起音。没有证据支持普遍加逗号或将纯静音截止拉长到数秒。引号例 Z 首选为`他说：“不用等我，你们先走吧，”。`，缺对应请求，应保留未知。
- 10 组数字的所有候选都保留了数字、符号及上下文。数字字面组 10 条首选均放行。中文展开版的“今天的比分是二比一。”只有 55 ms 处的单个 5 ms 强窗，705 ms 才继续活动，725 ms 达到四窗。原始 10 ms 检测的首响为 50 ms，活动长达 1390 ms，worker 正常完成。这些条件都无法保证网关首尝试正常。
- 在内存中仅把 Z 未确认的包尾截止条件改为 `checked_windows * win_ms >= abort_ms + (0.0 if trimming else 240.0)`，保持 worker 的 640 ms 静音限制、1200 ms 尾静音限制和四窗要求。只会改变已出现瞬态但仍未确认的路径，按包检查，非硬性 880 ms 上限。比分中文展开版首尝试可发声，但初始脉冲仍会播放，未知原 Z 后备是否同样有效。“首先。”走同一后备，首响延后约 159.3 ms。其他 66 次重放无差异。判据由开发样本启发，仍需独立验证。

额外压力测试复用 16 个离线噪声负例，在第 17 例中先放一个脉冲，再于 700、710、720 和 730 ms 放入 4 个脉冲，最后拼接静音。Z 能切换到后备，延长确认版会误放并尾截。两版均会被早期密集点击或强噪声骗过。构造用例只说明边界，不代表发生率。

## 回读与故障覆盖

原始音频回读按版本、标签、请求、PCM 哈希和长度、分片覆盖、转 16 kHz 后的实际输入哈希及 EOS 校验。记录字面输入和口语参考，数字复用独立语义规则。没有回读的项目保留缺失。已裁剪的网关输出与源 PCM 不同，不能沿用源回读。即便哈希相同，能量和机器回读也不能替代听评。''')
    if all(rows['langT23/'+key]['readback'].get('heard')=='嗯。' for key in ('retry','story','polyphone','rhetorical')):
        lines.append('\n`langT23` 的四条无活动音频都被识别成“嗯。”。`fruit` 原始回读虽含完整文本，网关已在首尝试 640 ms 的音频位置放弃。仅检查回读非空会掩盖这两类故障。')
    lines.append('''
现有 `clause_eval` 格式可以核对尝试次数、最后候选、空输出、尾截和输出 PCM。普通回读汇总会排除没有 PCM 的条目，必须以请求清单为分母。单独的实测审计模式保留空音频、缺行和重复、校验失败、未知次数、失败与尾截。重试成功仅代表后备输出满足声学及完成条件。现有元数据没有逐次失败原因和耗时，无法据此断言所有重试都因无声。
''')
    for rec in j.get('measured',[]):
        lines.append(f"实测组 {rec['run']} 共 {rec['planned']} 条，已知次数 {rec['known_attempts']} 条，重试 {len(rec['retried'])} 条，重试后正常放行 {len(rec['recovered'])} 条。")
    lines.append(f"\n[逐项结果与输入哈希]({(HERE/j['output']/'results.json').as_uri()})。在 nx-eval 根目录执行 `python3 -B tts/recovery_review/review.py` 重建基线，执行 `python3 -B -W error tts/recovery_review/test_review.py -v` 运行回归。可用 `--rb` 和 `--gateway` 加入已保存的本地回读及网关结果目录名，用 `--out` 指定此脚本目录内的子目录名。")
    return '\n'.join(lines)+'\n' 


async def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rb',action='append',default=[]);parser.add_argument('--gateway',action='append',default=[])
    parser.add_argument('--out',default='baseline');args=parser.parse_args()
    require(re.fullmatch('[a-zA-Z0-9_-]+',args.out),'output must be a local subdirectory')
    out=HERE/args.out;require(not out.is_symlink(),'symlink output refused')
    labels=list(dict.fromkeys(['rbMandarin',*args.rb]));inputs=sealed(labels);index=readbacks(labels)
    j=await review(index);j['inputs']=inputs;j['output']=args.out;j['measured']=[measured(run_path(n),index) for n in args.gateway]
    require(sealed(labels)==inputs,'source changed during audit')
    out.mkdir(exist_ok=True)
    for name,content in [('results.json',json.dumps(j,ensure_ascii=False,allow_nan=False,indent=2)+'\n'),('report.md',markdown(j))]:
        require(not (out/name).is_symlink(),'symlink output refused');(out/name).write_text(content)
    print('PASS',len(j['rows']),'requests',len(j['groups']),'contrasts',out)


if __name__=='__main__':asyncio.run(main())
