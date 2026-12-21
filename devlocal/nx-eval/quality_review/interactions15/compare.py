#!/usr/bin/env python3
"""Offline comparison of named voice interruption, recovery and wire archives.

python3 -B quality_review/interactions15/compare.py B=runs/refB-wire B=runs/refB-recovery J=runs/devJ
Supply one exact directory per input. Reuse an alias only for the same version.
"""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re
import sys
import wave

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from quality_review import interrupt_review as ir

DEFAULT = ['B=runs/refB-recovery','B=runs/refB-wire','J=runs/devJ','JS=runs/devJS',
           'JS23=runs/devJS23','V=runs/diagV-barge','D=runs/devD']
TITLES = {'voice':'短窗打断','recovery':'同连接恢复','wire':'协议'}
LABELS = dict(zip(ir.EXPECTED['voice'],['取消','停止','转天气','纠正并等候','确认·对','确认·嗯',
               '确认·好的','人声噪声','白噪声','合成回声']))
LABELS.update(zip(ir.EXPECTED['wire'],['起始基准','奇数字节','抖动','停顿','突发','静音',
              '悬空字节重置后同连接重发','发音中重置','重连','结束基准']))
RESETS = ('odd_reset','reset_active')
STATES = ('通过','失败','证据不足','重复','缺行','缺文件','未提供')


def tag(s):
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*',s): raise ValueError(f'Invalid name {s}')
    return s


def parse(spec,runs):
    alias,sep,name=spec.partition('=')
    name=name if sep else alias
    if name.startswith('runs/'): name=name[5:]
    folder=runs/tag(name)
    if folder.resolve().parent!=runs.resolve(): raise ValueError('Input outside runs directory')
    version=tag(alias) if sep else name
    kind={'barge':'voice','wire':'wire','recovery':'recovery'}.get(name.rsplit('-',1)[-1])
    if kind: return version,folder,kind
    kinds=[p for p in TITLES if (folder/(p+'.jsonl')).is_file()]
    if len(kinds)!=1: raise ValueError('Use a single protocol archive or a -barge, -recovery or -wire suffix: '+name)
    return version,folder,kinds[0]


def uri(path,line=None):
    return path.resolve().as_uri()+(f'#L{line}' if line else '')


def safe_text(val):
    return str(val).replace('&','&amp;').replace('|','&#124;').replace('<','&lt;').replace('>','&gt;').replace('\n','<br>')


def ms(val):
    return f'{val:.2f}' if ir.number(val) else '—'


def yes(val):
    return '是' if val is True else '否' if val is False else '—'


def load_record(data):
    def finite(value):
        n=float(value)
        if not math.isfinite(n): raise ValueError('non-finite number')
        return n
    x=json.loads(data,parse_constant=finite,parse_float=finite)
    if not isinstance(x,dict): raise ValueError('expected object')
    return x


def gateway(path,hashes):
    if not path.is_file() or path.resolve().parent!=path.parent.resolve(): return []
    data=path.read_bytes()
    hashes[str(path)]=ir.sha(data)
    diagnostics=[]
    for line,text in enumerate(data.splitlines(),1):
        if not text.startswith((b'[barge-acoustic] ',b'[barge-semantic] ')): continue
        prefix,raw=text.split(b' ',1)
        row=dict(source=uri(path,line),kind=prefix.decode()[7:-1])
        try:
            record=load_record(raw)
            row.update({k:record[k] for k in ('decision','frames','normal_frames','probe','intent_match','asr_wall_ms') if k in record})
        except ValueError:
            row['invalid']=True
        diagnostics.append(row)
    return diagnostics


def wave_check(path,expected_n,expected_hash,d,hashes):
    if path.resolve().parent!=path.parent.resolve() or not path.is_file():
        d['media_errors'].append('missing_or_unsafe_wav:'+path.name)
        return False
    try:
        hashes[str(path)]=ir.sha(path.read_bytes())
        digest,size=ir.wav(path,24000)
        if size<=0 or size!=expected_n or (expected_hash is not None and digest!=expected_hash):
            raise ValueError('wav_identity')
        d['audio'].append(dict(uri=uri(path),sha256=digest,bytes=size))
        return True
    except (ValueError, OSError, EOFError, wave.Error):
        d['media_errors'].append('bad_wav:'+path.name)
        return False


def crosscheck_response(r,name,epoch,start,end):
    """Check a complete ASR → accepted PCM → final → idle chain for this epoch."""
    if not isinstance(epoch,int): return False
    answer=r.get(name) or {}
    events=[e for e in r['events'] if start<e['order']<=end and e.get('epoch')==epoch]
    packets=[p for p in r['timeline'] if start<p['order']<=end and p['epoch']==epoch and p['accepted']]
    trans=[e for e in events if e['type']=='asr_final']
    finals=[e for e in events if e['type']=='llm_final']
    idle=[e for e in events if e.get('state')=='idle']
    return bool(answer.get('ok') is True and not answer.get('issues') and answer.get('epoch')==epoch
                and len(trans)==len(finals)==1 and packets and idle
                and trans[0]['order']<packets[0]['order']<=packets[-1]['order']<finals[0]['order']<idle[-1]['order']
                and trans[0]['text']==answer.get('asr') and ir.norm(trans[0]['text'])
                and finals[0]['text']==answer.get('reply') and finals[0]['text'].strip()
                and any(ir.number(p['onset_ms']) and p['onset_ms']<p['end_ms'] for p in packets)
                and not any(e.get('failed') or e['type']=='error' for e in events))


def interruption(raw,folder,kind,d,hashes):
    key=d['id']
    rec=kind=='recovery'
    d['active']=raw.get('active_at_inject')
    d['reported_cut_ms']=raw.get('cut_ms')
    d['attempt']=raw.get('follow_attempted') if rec else None
    if rec or key=='echo':
        injection=folder/(f'recovery_{key}_inject.wav' if rec else Path(raw['tag']).name+'.inject.wav')
        if injection.resolve().parent!=folder.resolve():
            d['invalid'].append('unsafe_injection')
            return
        if injection.is_file():
            hashes[str(injection)]=ir.sha(injection.read_bytes())
            d['injection_link']=uri(injection)
    ir.interrupt(raw,folder,kind,d)
    if 'cut' not in d: return
    if 'cut_ms' not in raw: d['invalid'].append('missing_cut_observation')
    if rec:
        if key!='echo' and raw['input_hashes'].get(key)!=d.get('injection'):
            d['invalid'].append('injection_key_hash')
        events=raw['events']
        packets=raw['timeline']
        floor=raw['inject_order']
        end=raw.get('follow_order',float('inf'))
        epoch=raw['story_epoch']
        if epoch!=packets[0]['epoch']: d['invalid'].append('wrong_story_epoch')
        d['inject_delay_ms']=raw['inject_ms']-raw['story_onset_ms']
        d['inject_basis']='起声'
    else:
        floor=raw['inject_ms']
        end=float('inf')
        events=[dict(e,order=t) for t,e in raw['events']]
        packets=[dict(order=t,epoch=ep,nbytes=n) for t,ep,n in raw['timeline']]
        epoch=packets[0]['epoch']
        d.update(inject_delay_ms=d['delay_from_pcm'],inject_basis='首包')
        if not ir.number(raw.get('inject_after_pcm_ms')) or abs(d['delay_from_pcm']-raw['inject_after_pcm_ms'])>.011:
            d['invalid'].append('pcm_injection_unverified')
        if raw.get('barge')!=sum(e['type']=='barge_in' for e in events): d['invalid'].append('barge_count')
        if raw.get('error'): d['problems'].append('session_error')
        path=folder/(tag(raw['tag'])+'.wav')
        wave_check(path,sum(p['nbytes'] for p in packets),None,d,hashes)
    if not all(ir.number(p['nbytes']) and p['nbytes']>0 and not p['nbytes']%2 for p in packets):
        d['invalid'].append('packet_size')
    if any(p['order']>q['order'] for p,q in zip(packets,packets[1:])): d['invalid'].append('packet_order')
    bars=[e for e in events if e['type']=='barge_in' and floor<e['order']<=end]
    cut=next((e for e in bars if e.get('reason')=='speech_barge_in'),None)
    if len(bars)!=int(bool(cut)): d['problems'].append('unexpected_or_multiple_cut')
    if cut:
        if d['stale_disagreement']: d['invalid'].append('stale_count')
        old=[p for p in packets if p['order']>cut['order'] and p['epoch']<cut['epoch']]
        d['stale_bytes']=sum(p['nbytes'] for p in old)
        if not rec and any(p['order']==cut['order'] and p['epoch']<cut['epoch'] for p in packets):
            d['invalid'].append('ambiguous_packet_order')
        if rec and d['stale_bytes']!=raw.get('stale_bytes'): d['invalid'].append('stale_byte_count')
        old_events=[e for e in events if e['order']>cut['order'] and e.get('epoch',cut['epoch'])<cut['epoch']]
        d['old_delta_count']=sum(e['type']=='llm_delta' for e in old_events)
        d['old_final_count']=sum(e['type']=='llm_final' for e in old_events)
        d['old_asr_count']=sum(e['type']=='asr_final' for e in old_events)
        if d['stale'] or d['old_delta_count'] or d['old_final_count'] or d['old_asr_count']:
            d['problems'].append('stale_after_cut')
        d['successor_final']=len(d['finals'])==1 and bool(d['finals'][0].strip())
        if key in ('p_stop','p_wrong_wait','p_cancel') and any('猫' in s for s in d['finals']):
            d['review'].append('停止或纠正后仍提猫')
        if key=='p_switch_weather' and any('阳光明媚' in s for s in d['finals']): d['review'].append('核实时天气依据')
        if d['replacement_char']: d['review'].append('后继回复有 U+FFFD')
    if not d['correct']: d['problems'].append('false_cut' if d['cut'] else 'missed_cut')
    if d['downstream_error']: d['problems'].append('downstream_error')
    if not rec: return
    media={}
    for ep in sorted({p['epoch'] for p in packets}):
        if type(ep)!=int: raise ValueError('bad epoch')
        path=folder/f'recovery_{key}_epoch{ep}.wav'
        n=sum(p['nbytes'] for p in packets if p['epoch']==ep)
        digest=raw['files'].get(path.name)
        media[ep]=wave_check(path,n,digest,d,hashes)
        if not digest:
            media[ep]=False
            d['media_errors'].append('missing_pcm_manifest:'+path.name)
    response=raw.get('response') or {}
    ep=response.get('epoch')
    after=cut['order'] if cut else 0
    valid_epoch=(type(ep)==int and ep>cut['epoch']) if cut else ep==epoch
    response_chain=valid_epoch and crosscheck_response(raw,'response',ep,after,end)
    d['response_verified']=bool(response_chain and media.get(ep))
    d['response_text']=response.get('reply')
    d['response_asr']=response.get('asr')
    follow=raw.get('follow') or {}
    fep=follow.get('epoch')
    follow_chain=d['follow_ok'] and crosscheck_response(raw,'follow',fep,end,float('inf'))
    if follow_chain:
        last=max((p['end_ms'] for p in packets if p['order']<=end and p['epoch']==ep and p['accepted']),default=None)
        start=raw.get('follow_start_ms')
        gap=start-last if ir.number(last) and ir.number(start) else None
        d['recomputed_drain_ms']=gap
        if (gap is None or gap<200 or start>raw['follow_end_ms'] or raw['follow_floor']!=ep
                or abs(gap-d['follow_gap'])>2):
            follow_chain=False
            d['problems'].append('follow_drain_or_epoch')
    d['follow_verified']=bool(follow_chain and media.get(fep))
    if not response_chain: d['problems'].append('response_unverified')
    if not follow_chain: d['problems'].append('follow_unverified')
    if d.get('raw_pass') is not True: d['problems'].append('reported_failure')
    if type(d.get('raw_pass'))!=bool: d['invalid'].append('missing_result')
    d['problems'].extend(d.get('issues') or [])


def wire(raw,d):
    ir.wire(raw,d)
    key=d['id']
    issues=d['problems']
    ev=raw['events']
    pcm=[e for e in ev if e['type']=='pcm']
    asr=[e for e in ev if e['type']=='asr_final']
    finals=[e for e in ev if e['type']=='llm_final']
    eos=[e for e in ev if e['type']=='send_end_of_speech']
    d.update(asr=raw.get('asr'),audible=sum(p['audible'] for p in pcm),eos_sent=len(eos),
             triggers=[e.get('trigger') for e in asr],ack_kind=raw.get('ack_kind'))
    if type(raw.get('passed'))!=bool: d['invalid'].append('missing_result')
    if d['audible']!=raw['audible_packets'] or sum(p['n'] for p in pcm)!=raw['audio_bytes']:
        d['invalid'].append('pcm_summary')
    if (sum(p['n'] for p in pcm if p['leak'])!=raw['leak_bytes']
            or bool(d['leak'])!=raw['leak_observed']): d['invalid'].append('leak_summary')
    if any(p['sr']!=24000 or p['n']<=0 or p['n']%2 for p in pcm): d['invalid'].append('pcm_format')
    if len(asr)!=len(d['asr']) or len(finals)!=len(d['finals']): d['invalid'].append('text_summary')
    if any(e['type']=='error' or e.get('failed') for e in ev): issues.append('event_error')
    if len(eos)!=1: issues.append('missing_or_multiple_eos')
    if key=='silence':
        if pcm or asr or finals or any(e['type'] in ('tts_clause','llm_delta') for e in ev): issues.append('response_to_silence')
    else:
        if not d['accepted']: issues.append('explicit_eos_not_observed')
        if not d['audible']: issues.append('no_audible_packet')
        if len(asr)!=1 or any(p['epoch']!=asr[0]['epoch'] for p in pcm): issues.append('asr_epoch')
        if len(asr)==1 and (any(p['ms']<asr[0]['ms'] for p in pcm) or
                            any(e['epoch']!=asr[0]['epoch'] or pcm and e['ms']<pcm[-1]['ms'] for e in finals)):
            issues.append('response_order_or_epoch')
        if key=='reset_active':
            if not any(p['audible'] and p['ms']<=raw['reset_ms'] for p in pcm): d['invalid'].append('reset_before_activity')
            if finals or raw.get('cancel_confirmed') is not True: issues.append('reset_not_confirmed')
        elif len(finals)!=1 or not d['finals'] or not d['finals'][0].strip(): issues.append('missing_final')
    if key in RESETS:
        ep=raw.get('reset_epoch')
        confirm=[e for e in ev if e.get('epoch')==ep and e['ms']>=raw['reset_ms'] and
                 (e.get('state')=='idle' or e['type']=='barge_in' and e.get('reason')=='reset')]
        d['idle']=any(e.get('state')=='idle' for e in confirm)
        d['cancel_event']=any(e['type']=='barge_in' for e in confirm)
        if not d['idle'] or (key=='reset_active' and not d['cancel_event']): issues.append('reset_event_missing')
        if not confirm or d['ack_kind']!=confirm[0]['type'] or not ir.number(d.get('ack_ms')) or d['ack_ms']<0:
            d['invalid'].append('ack_identity')
    if any(re.search('灯.*已.*打[开]|已.*打开.*灯',s) for s in d['finals']): d['review'].append('称已开灯，核执行依据')
    if not d.get('correct'): issues.append('wire_check_failed')
    issues.extend(d.get('issues') or [])


def check(raw,folder,kind,key,line,hashes):
    d=dict(id=key,line=line,evidence=uri(folder/(kind+'.jsonl'),line),invalid=[],problems=[],review=[],audio=[],
           media_errors=[],raw_error=raw.get('error'),raw_pass=raw.get('passed'))
    try:
        if kind=='wire': wire(raw,d)
        else: interruption(raw,folder,kind,d,hashes)
    except (KeyError,IndexError,TypeError,ValueError,AttributeError,OSError,wave.Error,EOFError) as exc:
        d['invalid'].append(type(exc).__name__+' '+str(exc)[:120])
    if kind=='wire' and key in RESETS and 'window_ms' not in d:
        for field in ('inflight','post_ack','stale'): d.pop(field,None)
    d['problems']=list(dict.fromkeys(map(str,d['problems'])))
    d['state']='证据不足' if d['invalid'] else '失败' if d['problems'] else '证据不足' if d['media_errors'] else '通过'
    return d


def read_batch(folder,kind,hashes):
    path=folder/(kind+'.jsonl')
    batch=dict(name=folder.name,source=None,meta={},metadata_errors=[],records=[],excluded=0,extra=[])
    if not path.is_file(): return batch
    if path.resolve().parent!=folder.resolve(): raise ValueError('Unexpected source location')
    data=path.read_bytes()
    hashes[str(path)]=ir.sha(data)
    batch.update(source=uri(path),sha256=hashes[str(path)])
    if kind!='wire': batch['diagnostics']=gateway(folder/'gw.log',hashes)
    for name in ('invocation','sha','env'):
        m=folder/(name+'.json')
        if not m.is_file() or m.resolve().parent!=folder.resolve():
            batch['metadata_errors'].append('missing_'+name)
            continue
        b=m.read_bytes()
        hashes[str(m)]=ir.sha(b)
        try:
            x=load_record(b)
        except ValueError:
            batch['metadata_errors'].append('invalid_'+name)
            continue
        batch['meta'][name]=uri(m)
        if name=='invocation':
            batch.update(app=Path(str(x.get('app') or '')).name,commands=x.get('commands'))
        elif name=='env':
            batch['settings']={k:v for k,v in x.items() if k.startswith(('VAD_BARGE_','BARGE_IN_','VAD_ONSET_'))}
        else:
            version={}
            for script in (kind+'.py','catalog.json','corpus.py'):
                hits=[(k,v) for k,v in x.items() if k.endswith('/'+script)]
                local=ir.sha((ROOT/script).read_bytes())
                version[script]=dict(recorded=hits,match=any(h==local for _,h in hits))
            batch.update(version=version,collector_match=all(v['match'] for v in version.values()))
    for i,line in enumerate(data.splitlines(),1):
        if not line.strip(): continue
        try:
            raw=load_record(line)
        except ValueError:
            batch['extra'].append(dict(source=uri(path,i),issue='无法解析'))
            continue
        key=raw.get('case' if kind=='wire' else 'id')
        if kind=='voice' and raw.get('group')!='interrupt':
            if key in ir.EXPECTED[kind]: batch['extra'].append(dict(source=uri(path,i),issue='打断组标识不符'))
            else: batch['excluded']+=1
            continue
        if key not in ir.EXPECTED[kind]:
            batch['extra'].append(dict(source=uri(path,i),issue='计划外 '+str(key)))
            continue
        batch['records'].append(check(raw,folder,kind,key,i,hashes))
    return batch


def align(batches,kind):
    indexed=defaultdict(list)
    for b in batches:
        for row in b['records']: indexed[row['id']].append(row)
    slots={}
    for key in ir.EXPECTED[kind]:
        rows=indexed[key]
        absent='未提供' if not batches else '缺文件' if not any(b['source'] for b in batches) else '缺行'
        state='重复' if len(rows)>1 else rows[0]['state'] if rows else absent
        slots[key]=dict(state=state,rows=rows)
    states=Counter(s['state'] for s in slots.values())
    valid=[s['rows'][0] for s in slots.values() if s['state'] in ('通过','失败')]
    summary=dict(planned=len(slots),observed_slots=sum(bool(s['rows']) for s in slots.values()),
                 observed_rows=sum(len(s['rows']) for s in slots.values()),states={k:states[k] for k in STATES},
                 evaluable=len(valid),raw_failed=sum(r.get('raw_pass') is False or bool(r.get('raw_error'))
                                                   for s in slots.values() for r in s['rows']))
    if kind=='wire':
        spoken=[r for r in valid if r['id']!='silence']
        summary.update(accepted=sum(r['accepted'] for r in spoken),spoken=len(spoken),
                       pcm=sum(r['pcm'] for r in valid) if valid else None,
                       leak=sum(r['leak'] for r in valid) if valid else None)
    else:
        for name,keys in [('positive',ir.POS),('backchannel',ir.BACK),('noise',ir.NOISE),('echo',['echo'])]:
            group=[r for r in valid if r['id'] in keys]
            summary[name]=dict(planned=len(set(keys)&set(slots)),valid=len(group),cuts=sum(r['cut'] for r in group))
        cuts=[r for r in valid if r['cut']]
        summary.update(cuts=len(cuts),stale_packets=sum(r['stale'] for r in cuts) if cuts else None,
                       stale_delta=sum(r['old_delta_count'] for r in cuts) if cuts else None,
                       stale_final=sum(r['old_final_count'] for r in cuts) if cuts else None,
                       successor_final=sum(r['successor_final'] for r in cuts),
                       notify_ms=ir.stats(r['cut_ms'] for r in cuts if r['id'] in ir.POS))
        if kind=='recovery':
            summary.update(attempts=sum(r.get('attempt') is True for r in valid),
                           follow_ok=sum(r['follow_verified'] for r in valid),response_ok=sum(r['response_verified'] for r in valid))
    return dict(summary=summary,slots=slots,batches=[{k:v for k,v in b.items() if k!='records'} for b in batches])


def build(specs,runs=ROOT/'runs'):
    hashes={str(p):ir.sha(p.read_bytes()) for p in [Path(__file__).resolve(),Path(ir.__file__).resolve(),
            *[ROOT/name for name in ('catalog.json','corpus.py','voice.py','recovery.py','wire.py')]]}
    sources=defaultdict(lambda:defaultdict(list))
    seen=set()
    for spec in specs:
        version,folder,kind=parse(spec,runs)
        if folder.resolve() in seen: raise ValueError('Duplicate input '+str(folder))
        seen.add(folder.resolve())
        sources[version][kind].append(read_batch(folder,kind,hashes))
    versions={name:{k:align(parts[k],k) for k in TITLES} for name,parts in sources.items()}
    if any(ir.sha(Path(p).read_bytes())!=digest for p,digest in hashes.items()): raise ValueError('Archive changed during audit')
    return dict(inputs=specs,sha256=hashes,versions=versions)


def evidence_link(r):
    return f"[L{r['line']}]({r['evidence']})"


def decision(r,kind):
    if kind=='wire': return r['state']
    if 'cut' not in r: return '未核'
    if r['id'] in ir.POS: return '真切' if r['cut'] else '漏切'
    return '误切' if r['cut'] else '未切'


def cell(slot,kind):
    state=slot['state']
    if state=='重复': return '重复 '+' '.join(evidence_link(r) for r in slot['rows'])
    if not slot['rows']: return state
    r=slot['rows'][0]
    status=decision(r,kind)
    if kind!='wire':
        if r.get('cut'): status+=' '+ms(r.get('cut_ms'))
        if state!='通过': status=state+'·'+status
        if kind=='recovery': status+='<br>追问 '+yes(r.get('follow_verified'))
    elif r['id'] in RESETS: status+='<br>确认 '+ms(r.get('ack_ms'))
    return status+' '+evidence_link(r)


def fmt_group(g):
    return f"{g['cuts']}/{g['valid']}/{g['planned']}" if g['planned'] else '—'


def media_links(r):
    return ' '.join([evidence_link(r)]+([f"[注入]({r['injection_link']})"] if r.get('injection_link') else [])+
                    [f"[音频{i}]({a['uri']})" for i,a in enumerate(r['audio'],1)])


def texts(seq): return safe_text(' ／ '.join(str(s or '') for s in (seq if isinstance(seq,list) else [seq])) or '—')


def render(report,stem):
    versions=report['versions']
    lines=['# 多版本交互逐项核验','',f"[结构化证据]({(HERE/(stem+'.json')).as_uri()}) · [生成器]({Path(__file__).resolve().as_uri()}) · [基础核验]({Path(ir.__file__).resolve().as_uri()})",'',
           '在 devlocal/nx-eval 工作目录复算。每个参数指定单个采集目录。等号左边是自定义版本名，同一名称合并不同试验，重复槽位全部保留且不选优。', '', '```sh',
           'python3 -B quality_review/interactions15/compare.py '+' '.join(report['inputs'])+' --out '+stem,'```','',
           '短窗打断 10 项、同连接恢复 8 项、协议 10 项分别核算。每项按组别和用例名对齐。核对故事输入哈希后，仍需区分两组的注入时点、活跃判据与观察时长，跨组不作配对。合成回声来自各次实播队列，波形可能不同。未控制运行顺序和系统负载，不据单次结果推断长期成功率。', '',
           '## 计划分母','',
           '实收按行计。通过、失败、证据不足、重复和三种缺项按唯一计划槽计。未提供指未指定该组，缺文件指指定目录无采集，缺行指采集未含该项。试跑按全套计划列出未测项。源报错单独计入，可能与其他列重叠。', '',
           '|版本|试验|实收|通过/计划|失败|证据不足|重复|缺行|缺文件|未提供|源报错或原判失败行|','|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for v,parts in versions.items():
        for k,part in parts.items():
            s=part['summary']
            counts='|'.join(str(s['states'][name]) for name in STATES[1:])
            passed=s['states']['通过'] if s['evaluable'] else '—'
            lines.append(f"|{v}|{TITLES[k]}|{s['observed_rows']}|{passed}/{s['planned']}|{counts}|{s['raw_failed']}|")
    lines+=['','## 切断与后续','',
            '前四项依次为切断数、可判数、计划数。只有明确要求打断时才应切断，短确认语、噪声、回声均不应切。通知从注入开始计，单位 ms。P50 取中位数，P95 取最近秩。仅统计可判的真切。残留依次为切断通知后的旧轮音频包、增量文本事件、最终回复事件数。无切断时不报零残留。', '',
            '|版本|试验|要求打断|确认语误切|噪声误切|回声误切|通知 P50/P95|旧包/增量/终稿|后继终稿/实切|首段结构/计划|追问成功/尝试/计划|',
            '|---|---|---|---|---|---|---|---|---|---|---|']
    for v,parts in versions.items():
        for k in ('voice','recovery'):
            if not parts[k]['batches']: continue
            s=parts[k]['summary']
            if not s['observed_rows']: continue
            cuts='|'.join(fmt_group(s[g]) for g in ('positive','backchannel','noise','echo'))
            timing=s['notify_ms']
            stale=f"{s['stale_packets']}/{s['stale_delta']}/{s['stale_final']}" if s['cuts'] else '—'
            follow=f"{s['response_ok']}/{s['planned']}|{s['follow_ok']}/{s['attempts']}/{s['planned']}" if k=='recovery' else '—|—'
            lines.append(f"|{v}|{TITLES[k]}|{cuts}|{ms(timing['p50'])}/{ms(timing['p95'])}|{stale}|{s['successor_final']}/{s['cuts']}|{follow}|")
    lines+=['', '短窗只核通知与可见残留。窗口内未见后继终稿不构成回答失败。同连接恢复另核切后新答或未切故事完结、排空、天气追问、同轮音频哈希和空闲状态。按本轮有效排播末尾至追问开始复核至少 200 ms 排空间隔，允许与采集端相邻两次读钟差 2 ms。误切后追问可以成功，原项仍失败。队列取消量是模拟播放时长，无法证明扬声器实际停声。', '']
    lines+=['## 协议汇总','', '显式 EOS 在非静音可判项中统计。泄漏包按采集端标记计，另逐项核算重置确认前后包数。', '',
            '|版本|通过/计划|实际 EOS/非静音可判|泄漏包/总包|','|---|---|---|---|']
    for v,parts in versions.items():
        s=parts['wire']['summary']
        if s['evaluable']:
            lines.append(f"|{v}|{s['states']['通过']}/{s['planned']}|{s['accepted']}/{s['spoken']}|{s['leak']}/{s['pcm']}|")
    lines.append('')
    for k,title in TITLES.items():
        lines+=['## '+title+'逐项对照','', '单元格中的时间均为 ms。证据不足和重复记录不计入可判样本。', '',
                '|用例|预期|'+'|'.join(versions)+'|','|---|---|'+'---|'*len(versions)]
        for key in ir.EXPECTED[k]:
            expectation=('静默' if key=='silence' else '重置确认' if key in RESETS else '识别并回应') if k=='wire' else '切断' if key in ir.POS else '保持'
            lines.append(f"|{LABELS[key]} `{key}`|{expectation}|"+'|'.join(cell(parts[k]['slots'][key],k) for parts in versions.values())+'|')
        lines+=['','### '+title+'原始明细','']
        if k=='wire':
            lines+=['显式 EOS 按 ASR 事件中的实际触发原因核验。静音应无回复。重置从发送到确认计时，在途只计确认前的包，确认后静默窗止于同连接重发或采集结束。旧包指确认后仍带旧轮号的包。协议通过不确认设备动作。', '',
                    '|版本与用例|源行|实际 EOS|ASR|回复|总包/有声/泄漏|确认方式与耗时|在途/窗内/旧包|观察窗 ms|判据与待核|',
                    '|---|---|---|---|---|---|---|---|---|---|']
        else:
            lines+=['短窗注入从首包计，恢复注入从故事起声计。旧包、增量及终稿以切断通知为界。追问耗时从天气输入结束计至排播首个活动音。音频链接依轮号升序。', '',
                    '|版本与用例|证据|活动注入/偏移 ms|通知 ms|旧包/增量/终稿|取消队列 ms|本轮识别与最终回复|追问及首音 ms|判据与待核|',
                    '|---|---|---|---|---|---|---|---|---|']
        for key in ir.EXPECTED[k]:
            for v,parts in versions.items():
                slot=parts[k]['slots'][key]
                for r in slot['rows']:
                    reasons=r['invalid']+r['problems']+r['media_errors']+r['review']
                    if r['raw_error']: reasons.append(str(r['raw_error']))
                    if slot['state']=='重复': reasons.append('重复不计')
                    if r['raw_pass'] is False: reasons.append('原判失败')
                    end=safe_text(' · '.join(dict.fromkeys(reasons))) or '—'
                    prefix=f"|{v} · {LABELS[key]}|{media_links(r)}|"
                    if k=='wire':
                        ack=packets='—'
                        if key in RESETS:
                            ack=f"{r.get('ack_kind') or '未核'} {ms(r.get('ack_ms'))} 空闲{yes(r.get('idle'))}"
                            packets='/'.join(str(r.get(z,'—')) for z in ('inflight','post_ack','stale'))
                        eos=yes(r.get('accepted')) if key!='silence' else '静音'
                        pcm='/'.join(str(r.get(z,'—')) for z in ('pcm','audible','leak'))
                        lines.append(prefix+f"{eos}|{texts(r.get('asr'))}|{texts(r.get('finals'))}|{pcm}|{ack}|{packets}|{ms(r.get('window_ms'))}|{end}|")
                    else:
                        stale='/'.join(str(r.get(z,'—')) for z in ('stale','old_delta_count','old_final_count')) if r.get('cut') else '—'
                        answer=texts(r.get('asr'))+' → '+texts(r.get('finals')) if r.get('cut') else ('原故事' if r.get('cut') is False else '—')
                        follow='—'
                        if k=='recovery':
                            answer=safe_text(r.get('response_asr') or '—')+' → '+safe_text(r.get('response_text') or '—')
                            follow=f"{yes(r.get('follow_verified'))} {ms(r.get('follow_ms'))} {safe_text(r.get('follow_reply') or '')}"
                        lines.append(prefix+f"{yes(r.get('active'))} {r.get('inject_basis','')} {ms(r.get('inject_delay_ms'))}|{ms(r.get('cut_ms'))}|{stale}|{ms(r.get('cancelled_queue_ms'))}|{answer}|{follow}|{end}|")
        lines.append('')
    diagnostics=[(v,b['name'],b['diagnostics']) for v,parts in versions.items() for k in ('voice','recovery')
                 for b in parts[k]['batches'] if b.get('diagnostics')]
    if diagnostics:
        lines+=['## 批次诊断','', '仅列含诊断事件的批次。网关与客户端缺少可复核的共同会话标识，事件计数不归因到单个用例。缺日志不代表特性关闭。', '',
                '|版本与采集|声学判定及帧数|语义命中/已判/就绪/事件|无法解析|日志行|','|---|---|---|---|---|']
        for v,name,diag in diagnostics:
            decisions=Counter(f"{e.get('decision','?')} {e.get('frames','?')} 帧" for e in diag if e['kind']=='acoustic' and not e.get('invalid'))
            desc=safe_text('，'.join(f'{k} × {n}' for k,n in decisions.items()) or '—')
            probes=[e for e in diag if e['kind']=='semantic' and not e.get('invalid')]
            summary='/'.join(map(str,[sum(e.get('intent_match') is True for e in probes),sum(type(e.get('intent_match'))==bool for e in probes),
                                      sum(e.get('probe')=='ready' for e in probes),len(probes)]))
            links=' '.join(f"[{e['source'].split('#')[-1]}]({e['source']})" for e in diag)
            lines.append(f"|{v} · {name}|{desc}|{summary}|{sum(bool(e.get('invalid')) for e in diag)}|{links}|")
        lines.append('')
    lines+=['## 来源与边界','', '采集脚本、题库与语料脚本的存档哈希和本地副本逐项核对，差异只提示版本风险。标签由命令指定，不能据此推断配置相同。整份 JSON 保存原始文件哈希、问题码、配置与各计划项。协议组未存原始音频，按事件及发送记录核查。文字待核标记不改变结构判定。', '',
            '|版本|应用|采集|脚本核对|排除非打断行|额外或损坏行|元数据|','|---|---|---|---|---:|---|---|']
    for v,parts in versions.items():
        for k in TITLES:
            for b in parts[k]['batches']:
                src=f"[{b['name']}]({b['source']})" if b['source'] else b['name']+' 缺文件'
                extra=' '.join(f"[{safe_text(x['issue'])}]({x['source']})" for x in b['extra']) or '—'
                meta=' '.join(f'[{n}]({u})' for n,u in b['meta'].items())+' '+' '.join(b['metadata_errors'])
                lines.append(f"|{v}|{safe_text(b.get('app') or '—')}|{src}|{yes(b.get('collector_match'))}|{b['excluded']}|{extra}|{meta}|")
    return '\n'.join(lines)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs',nargs='*',help='[alias=]runs/exact-name')
    parser.add_argument('--out',help='Output basename within interactions15')
    args=parser.parse_args()
    stem=tag(args.out or ('next' if args.inputs else 'archive'))
    report=build(args.inputs or DEFAULT)
    body=json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)+'\n'
    for ext,text in [('json',body),('md',render(report,stem))]:
        out=HERE/(stem+'.'+ext)
        if out.is_symlink(): raise ValueError('Unsafe output path')
        out.write_text(text)
        print(out)


if __name__=='__main__': main()
