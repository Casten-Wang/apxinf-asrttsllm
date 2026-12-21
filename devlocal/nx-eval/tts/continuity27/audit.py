#!/usr/bin/env python3
"""离线普通语音句序审计。只读归档，报告输出到本目录。"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import wave
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUNS = ROOT/'runs'
sys.path.insert(0,str(ROOT))
from tts.cap_review import flow_audit as flow
from readback.readback import norm, alignment
from quality_review.interactions15.compare import load_record

CAT = {c['id']:c for c in json.loads((ROOT/'catalog.json').read_bytes()) if c['group']=='base'}
BATCH_B = 'warm14B-common'
BATCH_C = 'warm17C-common'
RB_SOURCES = ['rbB25','rbCap06','rbFlow09','rbP','rbZ23','rbD']
FAIL = (OSError,ValueError,TypeError,AttributeError,KeyError,IndexError,EOFError,AssertionError,wave.Error,OverflowError)
sha = lambda data: hashlib.sha256(data).hexdigest()


def need(test, message):
    if not test:
        raise ValueError(message)


def path(folder,name):
    p=folder/name
    need(p.resolve().parent==folder.resolve() and not p.is_symlink(), 'unsafe:'+name)
    return p


def records(p):
    return [load_record(line) for line in p.read_bytes().splitlines()]


def rb_index(tags):
    index=defaultdict(list)
    sources={}
    for tag in tags:
        p=path(path(RUNS,flow.simple(tag)),'readback.jsonl')
        if not p.is_file():
            sources[tag]='missing'
            continue
        sources[tag]=sha(p.read_bytes())
        for i,r in enumerate(records(p),1):
            if r.get('kind')=='voice' and r.get('pcm_sha256'):
                index[r['pcm_sha256']].append((tag,i,r))
    return index,sources


def readback(row,index):
    # Same complete PCM and exact transcript. Never infer a match from an ID or similar text.
    choices=index.get(row['pcm_sha256'],[])
    out=[]
    for tag,i,r in choices:
        if (r.get('status')!='ok' or r.get('excluded')!=[] or r.get('ref')!=row['reply']
                or r.get('expected_bytes')!=row['pcm_bytes'] or r.get('pcm_sha256')!=row['pcm_sha256']
                or not isinstance(r.get('heard'),str) or not isinstance(r.get('chunks'),list) or not r['chunks']
                or not all(isinstance(r.get(k),str) for k in ('run','tag','clause_text'))
                or norm(r['clause_text'])!=''.join(norm(c['text']) for c in row['clauses'])):
            continue
        pos=0
        for c in r['chunks']:
            if (not isinstance(c,dict) or c.get('start_sample')!=pos or type(c.get('end_sample')) is not int or c['end_sample']<=pos
                    or c.get('stopped_reason')!='eos' or not isinstance(c.get('text'),str)):
                break
            pos=c['end_sample']
        else:
            if pos*2==row['pcm_bytes'] and ''.join(c['text'] for c in r['chunks'])==r['heard']:
                out.append((tag,i,r))
    if not out or len({r['heard'] for _,_,r in out})!=1:
        return dict(status='ambiguous' if out else 'excluded_or_mismatch' if choices else 'missing')
    tag,i,r=next((x for x in out if x[2]['tag']==row['tag']),out[0])
    text=''.join(norm(c['text']) for c in row['clauses'])
    heard=norm(r['heard'])
    ops=alignment(text,heard)
    mapped=ops.replace('I','')
    pos=0
    for c in row['clauses']:
        sub=norm(c['text'])
        span=mapped[pos:pos+len(sub)]
        c['rb_ops']=span
        c['deletions']=[sub[m.start():m.end()] for m in re.finditer('D+',span)]
        if sub and (span=='D'*len(sub) or 'DDDD' in span):
            c['flags'].append('回读缺段')
        pos+=len(sub)
    return dict(status='matched',source=tag,line=i,run=r['run'],tag=r['tag'],heard=r['heard'],
                edits=sum(x!='=' for x in ops),reference_chars=len(text),deletions=ops.count('D'))


def acoustic(data):
    x=np.frombuffer(data[:len(data)//240*240],'<i2').astype(np.float32).reshape(-1,120)/32768
    hits=np.flatnonzero(np.sqrt((x*x).mean(axis=1))>.01)
    return dict(active_ms=len(hits)*5, lead_ms=int(hits[0])*5 if len(hits) else None,
                tail_ms=(len(x)-1-int(hits[-1]))*5 if len(hits) else None,
                internal_quiet_ms=int((np.diff(hits).max()-1)*5) if len(hits)>1 else None)


def classify(c):
    flags=[]
    if c['failed']:
        flags.append('失败')
    if c['tail_cut']:
        flags.append('截尾')
    if c['attempts']>1:
        flags.append('重试')
    if c['active_ms']==0:
        flags.append('无活动')
    elif c['active_ms']<100:
        flags.append('活动不足100')
    # Conservative screen for unusually short Chinese output. Never call this an omission alone.
    han=len(re.findall('[\u3400-\u9fff]',c['text']))
    if han>=4 and c['active_ms']<70*han:
        flags.append('每汉字活动过短')
    if (c['internal_quiet_ms'] or 0)>300:
        flags.append('句内静音')
    return flags


def split(raw,pcm):
    packets=raw['timeline']
    clauses=[(t,e) for t,e in raw['events'] if e['type']=='tts_clause']
    epoch=raw['metrics']['epoch']
    need(len(clauses)==raw['metrics']['clauses'] and clauses, 'clause_count')
    need(all(type(n) is int and n>0 and n%2==0 and ep==epoch and math.isfinite(t) for t,ep,n in packets),'packet')
    need(all(a[0]<=b[0] for seq in [packets,raw['events']] for a,b in zip(seq,seq[1:])),'order')
    need(len(pcm)==sum(p[2] for p in packets) and abs(len(pcm)/48-raw['audio_ms'])<.03,'pcm_size')
    js=offset=0
    parts=[]
    for i,(t,e) in enumerate(clauses):
        need(e['epoch']==epoch and e['clause_idx']==i and e['sample_rate']==24000 and e['audio_ms']>=0,'clause_order')
        need(type(e['attempts']) is int and e['attempts']>=1 and type(e['failed']) is bool and type(e['tail_cut']) is bool,'completion')
        end=offset+round(e['audio_ms']*24)*2
        need(end>offset or e['failed'],'empty_without_failure')
        pos=offset
        start=js
        while js<len(packets) and pos<end:
            pos+=packets[js][2]
            js+=1
        need(pos==end and (not js or packets[js-1][0]<=t) and (js==len(packets) or t<=packets[js][0]),'packet_boundary')
        data=pcm[offset:end]
        c={k:e[k] for k in ('text','audio_ms','tts_ms','failed','tail_cut','attempts')}
        c.update(index=i,order=i+1,event_ms=t,first_packet=start if js>start else None,last_packet=js-1 if js>start else None,
                 start_sample=offset//2,end_sample=end//2,pcm_sha256=sha(data),error=e.get('error'),**acoustic(data))
        need(c['active_ms']==e['speech_ms'],'active_disagreement')
        c['flags']=classify(c)
        parts.append(c)
        offset=end
    need(offset==len(pcm) and js==len(packets),'unattributed_pcm')
    for metric,key in [('tts_tail_cuts_clauses','tail_cut'),('tts_failed_clauses','failed')]:
        need(raw['metrics'].get(metric,0)==sum(c[key] for c in parts),metric)
    return parts


def inspect(folder,raw,line,index):
    key=raw['id']
    need(raw['group']=='base' and raw['sha256']==CAT[key]['sha256'] and raw['eos'] is False,'input_identity')
    need(raw['multi_epoch'] is False and not raw['error'] and not raw['compromised'] and raw['replies']==1,'session')
    need([e['text'] for t,e in raw['events'] if e['type']=='asr_final']==raw['asr'],'asr_identity')
    finals=[e for t,e in raw['events'] if e['type']=='llm_final']
    need(len(finals)==1 and finals[0]['text']==raw['reply'] and finals[0]['metrics']==raw['metrics'],'final_identity')
    epoch=raw['metrics']['epoch']
    (t,last),(_,idle)=raw['events'][-2:]
    need(last['type']=='llm_final' and last['epoch']==epoch and t==raw['final_ms'],'final_order')
    need(idle['type']=='state' and idle['state']=='idle' and idle['epoch']==epoch,'final_idle')
    need(raw['barge']==sum(e['type']=='barge_in' for t,e in raw['events']),'barge_identity')
    wav=path(folder,flow.simple(raw['tag'])+'.wav')
    with wave.open(str(wav),'rb') as f:
        need(f.getparams()[:3]==(1,2,24000),'wav_format')
        pcm=f.readframes(f.getnframes())
        need(len(pcm)==f.getnframes()*2,'truncated_wav')
    parts=split(raw,pcm)
    row=dict(id=key,line=line,tag=raw['tag'],input_sha256=raw['sha256'],pcm_sha256=sha(pcm),pcm_bytes=len(pcm),
             asr=raw['asr'],reply=raw['reply'],clauses=parts,interrupted=bool(raw['barge'] or raw['early']),
             text_equal=norm(raw['reply'])==''.join(norm(c['text']) for c in parts),timing=None)
    row['readback']=readback(row,index)
    if raw.get('voice_ms') is not None:
        # A failed suffix with no packets must stay in the denominator. Only the
        # already-emitted prefix can contribute to playout, never an invented gap.
        trailing=len(parts)
        while trailing and not parts[trailing-1]['audio_ms']:
            trailing-=1
        need(trailing and all(c['audio_ms']>0 for c in parts[:trailing]),'interior_empty_clause')
        playback=raw
        if trailing<len(parts):
            playback=dict(raw,metrics=dict(raw['metrics'],clauses=trailing),
                          events=[(t,e) for t,e in raw['events'] if e['type']!='tts_clause' or e['clause_idx']<trailing])
        detail=flow.inspect(folder,playback)
        need(detail['pcm_sha256']==row['pcm_sha256'],'pcm_mismatch')
        row['final_minus_playout_ms']=raw['final_ms']-flow.playout.schedule(raw['timeline'],20)[2]
        row['history_status']=raw['metrics'].get('history_status')
        row['timing']={k:detail[k] for k in ('web_voice_ms','audio_ms','underrun_ms','gaps','quiet','edges')}
        for c in parts:
            gaps=[g for g in detail['gaps'] if g['active'] and g['clause']==c['index']]
            c.update(boundary_ms=sum(g['gap_ms'] for g in gaps if g['kind']!='within'),
                     inside_ms=sum(g['gap_ms'] for g in gaps if g['kind']=='within'),
                     max_gap_ms=max((g['gap_ms'] for g in gaps),default=0))
    return row


def logs(folder,rows):
    p=path(folder,'gw.log')
    if not p.exists():
        return 'missing'
    groups=[]
    for line,s in enumerate(p.read_text().splitlines(),1):
        if 'WebSocket /ws/voice' in s and '[accepted]' in s:
            groups.append([])
        m=re.search(r'\[gw-tts\] (retry|tail-cut) clause=(\d+) attempt=(\d+)/(\d+)',s)
        if not m:
            m=re.search(r'\[gw-tts\] (FAILED) clause=(\d+) attempts=(\d+)',s)
        if m and groups:
            groups[-1].append(dict(line=line,kind=m[1],index=int(m[2]),attempt=int(m[3]),message=s))
    if len(groups)!=len(rows):
        return 'connection_count_mismatch'
    for row,events in zip(rows,groups):
        expected=[]
        for c in row['clauses']:
            expected.extend(('retry',c['index'],a) for a in range(1,c['attempts']))
            if c['failed']:
                expected.append(('FAILED',c['index'],c['attempts']))
            if c['tail_cut']:
                expected.append(('tail-cut',c['index'],c['attempts']))
        if expected!=[(e['kind'],e['index'],e['attempt']) for e in events]:
            return 'event_order_mismatch'
    for row,events in zip(rows,groups):
        for c in row['clauses']:
            c['log']=[e for e in events if e['index']==c['index']]
    return 'matched'


def identity(folder,raw,arm):
    inv,env,hashes=[load_record(path(folder,n+'.json').read_bytes()) for n in ('invocation','env','sha')]
    app={'C11':'Interrupt','B':'B'}[arm]
    need(inv['arm']==arm and inv['parts']=='all' and Path(inv['app']).name==app,'arm')
    if arm=='C11':
        need(all(env.get(k)==v for k,v in load_record((ROOT/'C11.json').read_bytes()).items()),'C11_settings')
    paths=['voice.py','catalog.json','corpus.py',f'apps/{app}/gateway/session_orchestrator.py',f'apps/{app}/gateway/clause_splitter.py',f'apps/{app}/workers/qwen3_tts_server.py']
    paced=inv['commands'][0].startswith('paced14/voice.py ')
    if paced:
        paths.append('paced14/voice.py')
        starts=records(path(folder,'starts.jsonl'))
        need([(x['id'],x['tag'],x['eos']) for x in starts]==[(r['id'],r['tag'],r['eos']) for r in raw],'starts')
        need(inv['commands']==['paced14/voice.py '+' '.join(r['id'] for r in raw)],'command_order')
    root=Path(inv['app']).parents[1]
    for rel in paths:
        need(hashes.get(str(root/rel))==sha((ROOT/rel).read_bytes()),'source_digest:'+rel)
    return dict(paced=paced,commands=inv['commands'],app=app,env={k:v for k,v in env.items() if k.startswith(('TTS_','EDGE_TTS_'))})


def batch(name,arm,index):
    b=dict(name=name,arm=arm,errors=[],rows=[],complete=False,missing=list(CAT))
    try:
        folder=path(RUNS,flow.simple(name))
        p=path(folder,'voice.jsonl')
        need(p.is_file(),'missing_archive')
        raw=records(p)
        b.update(identity(folder,raw,arm))
        counts=Counter(r['id'] for r in raw)
        b['missing']=[key for key in CAT if key not in counts]
        b['sha256']={x.name:sha(x.read_bytes()) for x in (path(folder,n) for n in ('voice.jsonl','gw.log','tts.log','env.json','invocation.json','sha.json','starts.jsonl')) if x.is_file()}
        for line,r in enumerate(raw,1):
            try:
                need(counts[r['id']]==1 and r['id'] in CAT,'unknown_or_duplicate')
                b['rows'].append(inspect(folder,r,line,index))
            except FAIL as exc:
                b['errors'].append(f"{line} {r['id']} {exc}")
        b['logs']=logs(folder,b['rows'])
        b['complete']=not b['missing'] and not b['errors'] and b['paced'] and b['logs']=='matched' and all(r['timing'] for r in b['rows'])
    except FAIL as exc:
        b['errors'].append(str(exc) or type(exc).__name__)
    return b


def summarize(rows):
    if not rows:
        return None
    cs=[c for r in rows for c in r['clauses']]
    timed=[r['timing'] for r in rows if r['timing']]
    gaps=[g for t in timed for g in t['gaps'] if g['active']]
    boundaries=[g for g in gaps if g['kind']!='within']
    duration=sum(t['audio_ms'] for t in timed)
    under=sum(g['gap_ms'] for g in gaps)
    return dict(rows=len(rows),unique_input=len({r['input_sha256'] for r in rows}),
        unique_pcm=len({r['pcm_sha256'] for r in rows}),clauses=len(cs),timed=len(timed),audio_ms=duration,
        readbacks=sum(r['readback']['status']=='matched' for r in rows),
        retry_clauses=sum(c['attempts']>1 for c in cs),extra=sum(c['attempts']-1 for c in cs),
        tail=sum(c['tail_cut'] for c in cs),failed=sum(c['failed'] for c in cs),
        short=sum(0<c['active_ms']<100 for c in cs),zero=sum(c['active_ms']==0 for c in cs),
        empty=sum(c['end_sample']==c['start_sample'] for c in cs),
        gaps=len(gaps),underrun_ms=under,underrun_per_audio_min_ms=under*60000/duration if duration else None,
        gap_turns=sum(t['underrun_ms']>0 for t in timed),
        gt500=sum(g['gap_ms']>500 for g in gaps),
        pcm_quiet_gt500=sum(t['quiet']['max_pcm_ms']>500 for t in timed),
        web_quiet_gt500=sum(t['quiet']['max_web_ms']>500 for t in timed),
        retry_boundary_ms=sum(g['gap_ms']for g in boundaries if g['attempts']>1),
        post_tail_ms=sum(g['gap_ms']for g in boundaries if g['previous_cut']),
        **{k+'_ms':sum(g['gap_ms']for g in gaps if g['kind']==k)for k in ('first','later','within')})


def pair(b,c):
    a,d=({r['id']:r for r in x['rows']}for x in (b,c))
    out={}
    for key in CAT:
        if key not in a or key not in d or a[key]['input_sha256']!=d[key]['input_sha256']:
            continue
        x,y=a[key],d[key]
        same=[dict(order=m['order'],text=m['text'],same_pcm=m['pcm_sha256']==n['pcm_sha256'],
                   audio_ms=[m['audio_ms'],n['audio_ms']],active_ms=[m['active_ms'],n['active_ms']])
              for m,n in zip(x['clauses'],y['clauses']) if m['text']==n['text']]
        out[key]=dict(same_asr=x['asr']==y['asr'],same_reply=x['reply']==y['reply'],same_pcm=x['pcm_sha256']==y['pcm_sha256'],
                      same_order_text=same,clean_turn=not(x['interrupted'] or y['interrupted']))
    return out


def generate(rb_tags,b=BATCH_B,c=BATCH_C):
    index,sources=rb_index(rb_tags)
    left,right=batch(b,'B',index),batch(c,'C11',index)
    pairs=pair(left,right)
    clean=[key for key,p in pairs.items() if p['clean_turn']]
    for arm in [left,right]:
        arm['summary']=summarize(arm['rows'])
        arm['clean_summary']=summarize([r for r in arm['rows']if r['id'] in clean])
    return dict(complete=bool(left['complete'] and right['complete'] and left['commands']==right['commands']
                              and len(pairs)==len(CAT)),readback_sources=sources,base=left,candidate=right,pairs=pairs)


def link(name,file,line,label):
    return f'[{label}]({(RUNS/name/file).as_uri()}#L{line})'


def markdown(result):
    arms=[result['base'],result['candidate']]
    pairs=result['pairs']
    lines=['# 常规语音集逐句连续性复核','',
           '归档和时序核验通过。语音质量问题见下表。' if result['complete'] else '**归档或时序证据不全，以下仅列已核样本，不做整批推断。**','']
    for a in arms:
        lines.append(f"- `{a['name']}` · 网关日志 {a.get('logs','未知')} · 缺行 {len(a['missing'])} · 归档错误 {a['errors'] or '无'}")
    lines.append('- 回读来源按整段 PCM 和原文核验。'+'、'.join(tag+('（缺失）' if value=='missing' else '') for tag,value in result['readback_sources'].items()))
    same=sum(len(x['same_order_text']) for x in pairs.values())
    lines.extend(['',f"按用例 ID 和输入 SHA-256 配对 {len(pairs)}/{len(CAT)}，其中识别原文相同 {sum(x['same_asr'] for x in pairs.values())}，回复全文相同 {sum(x['same_reply'] for x in pairs.values())}，整段 PCM 相同 {sum(x['same_pcm'] for x in pairs.values())}。同输入、同序号、同原文分句共 {same} 个，PCM 相同 {sum(c['same_pcm'] for x in pairs.values() for c in x['same_order_text'])} 个。分句长度及内容不同，不能据总耗时归因于单项改动。",'',
        '|范围|轮/独立输入/独立输出|句数|重试句/额外尝试|截尾/失败|无包/零活动/非零不足100|可用回读|有断流轮/次数|单次超500|纯静音/排播静音超500轮|',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|'])
    views=[(a['arm']+suffix,a[key])for key,suffix in [('summary',' 全部'),('clean_summary',' 双方无打断')] for a in arms if a[key]]
    for label,s in views:
        lines.append(f"|{label}|{s['rows']}/{s['unique_input']}/{s['unique_pcm']}|{s['clauses']}|{s['retry_clauses']}/{s['extra']}|{s['tail']}/{s['failed']}|{s['empty']}/{s['zero']}/{s['short']}|{s['readbacks']}|{s['gap_turns']}/{s['gaps']}|{s['gt500']}|{s['pcm_quiet_gt500']}/{s['web_quiet_gt500']}|")
    lines.extend(['','|范围|PCM 秒|断流总 ms|每分钟 PCM 的断流 ms|首句→第二句|后续句间|句内|进入重试句|截尾后|','|---|---:|---:|---:|---:|---:|---:|---:|---:|'])
    for label,s in views:
        if s['timed']:
            lines.append(f"|{label}|{s['audio_ms']/1000:.2f}|{s['underrun_ms']:.2f}|{s['underrun_per_audio_min_ms']:.2f}|{s['first_ms']:.2f}|{s['later_ms']:.2f}|{s['within_ms']:.2f}|{s['retry_boundary_ms']:.2f}|{s['post_tail_ms']:.2f}|")
    lines.extend(['','首句到第二句、后续句间与句内三栏互斥。最后两栏是重叠条件，关联时长不能当作可消除的时延。双方无打断按相同输入成对排除早发或被打断的轮次。','',
                  '## 逐句异常与重试','', '序号从 1 开始。前两列链接原始事件和波形，网关栏链接第一条相关日志。音频、活动、最大缺包间隔均为 ms。', '',
                  '|轮次|句序|文字|标记|音频/活动|尝试|最大断流|网关|同 PCM 回读删除字符|','|---|---:|---|---|---:|---:|---:|---|---|'])
    for a in arms[::-1]:
        for r in a['rows']:
            for c in r['clauses']:
                if not c['flags'] and c.get('max_gap_ms',0)<=500:
                    continue
                events=link(a['name'],'voice.jsonl',r['line'],a['arm']+' '+r['id'])
                media=f"[{c['order']}]({(RUNS/a['name']/(r['tag']+'.wav')).as_uri()})"
                log=link(a['name'],'gw.log',c['log'][0]['line'],c.get('error') or '日志') if c.get('log') else '—'
                rb=r['readback']
                lost=link(rb['source'],'readback.jsonl',rb['line'],'、'.join(c.get('deletions',[])) or '未见删除') if rb['status']=='matched' else '无准入回读'
                text=c['text'].replace('|','\\|').replace('\n',' ')
                gap=f"{c['max_gap_ms']:.2f}" if c.get('first_packet') is not None and 'max_gap_ms' in c else '—'
                lines.append(f"|{events}|{media}|{text}|{'、'.join(c['flags']) or '断流'}|{c['audio_ms']:.0f}/{c['active_ms']}|{c['attempts']}|{gap}|{log}|{lost}|")
    lines.extend(['','## 逐轮对照','', '同一行内 B 在前、C11 在后。缺口仅计有声音频范围内的排播断流，时长单位 ms。','',
        '|输入|同识别/同回复|双方无早发打断|句数|同序同文句数|断流 B / C11|最大排播静音 B / C11|','|---|---|---|---:|---:|---:|---:|'])
    for key,p in pairs.items():
        x,y=[next(r for r in a['rows'] if r['id']==key)for a in arms]
        yes=lambda b:'是' if b else '否'
        gap=' / '.join(f"{r['timing']['underrun_ms']:.2f}" if r['timing'] else '未知' for r in (x,y))
        quiet=' / '.join(f"{r['timing']['quiet']['max_web_ms']:.2f}" if r['timing'] else '未知' for r in (x,y))
        lines.append(f"|{key}|{yes(p['same_asr'])}/{yes(p['same_reply'])}|{yes(p['clean_turn'])}|{len(x['clauses'])}/{len(y['clauses'])}|{len(p['same_order_text'])}|{gap}|{quiet}|")
    lines.extend(['','## 口径','',
        '- 网关每个 `tts_clause` 的序号、采样率、包边界、时刻、字节数及活动时长须与 24 kHz 单声道 PCM 对齐。按 5 ms 整窗 RMS 超过 −40 dBFS 复算活动。无包属于零活动。少于 100 ms 或至少四个汉字且每字活动不足 70 ms 仅供筛查。失败末句没有 PCM 时保留失败事件，并仅用已发包重建排播，不把终答等待计作中途断音。',
        '- 以完整 10 ms 窗检查同阈值活动。包到达晚于预计队列尾时，按客户端重启加 20 ms。首末活动间的缺包空档为断流，排播静音还包括 PCM 自带静音。估算不含真实扬声器或回声路径。',
        '- 回读只接收整段 PCM 哈希、长度、原回复均匹配且完整分片正常结束的非排除记录。逐句标注来自整段 ASR 和分句文字的编辑距离对齐，未做声学强制对齐。缺少回读保留未知。单靠回读删除、语速、重试次数或截尾标志都不能定位真实漏读字符。',
        '- 每个重试句只计一次，额外尝试为尝试总数减一。网关日志按连接次序、句序和尝试号交叉核验。终答原文与合并分句文本的规范化一致性另见逐条 JSON。'])
    return '\n'.join(lines)+'\n'


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base',default=BATCH_B)
    p.add_argument('--candidate',default=BATCH_C)
    p.add_argument('--rb',action='append',default=[],help='另加本地回读批次名，可重复')
    p.add_argument('--out',default='common',type=flow.simple)
    args=p.parse_args(argv)
    result=generate(list(dict.fromkeys(RB_SOURCES+args.rb)),args.base,args.candidate)
    for ext,text in [('json',json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False,default=lambda n:n.item())+'\n'),('md',markdown(result))]:
        out=path(HERE,args.out+'.'+ext)
        out.write_text(text,encoding='utf8')
        print(out)
    print('配对',len(result['pairs']),'覆盖齐全',result['complete'])
    return 0 if result['complete'] else 2


if __name__=='__main__':
    sys.exit(main())
