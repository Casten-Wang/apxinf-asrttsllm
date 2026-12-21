#!/usr/bin/env python3
"""Offline C11 audit. One row per input, one nested record per visible final."""
import argparse
import ast
from collections import Counter
import json
from hashlib import sha256
from pathlib import Path
import re
import shlex
from statistics import median
import sys
from typing import Optional, Tuple
import wave

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent/'pair15'), str(ROOT/'quality_review')]
import compare as cp
import interrupt_review as ir
import semantic_audit as sa
from long09_review import RUN, require, load, rows, hashfile, number, inventory

GATE = ROOT/'apps/Interrupt/gateway/session_orchestrator.py'
CAT = {x['id']:x for x in load(ROOT/'catalog.json')}
PLANS, EXPAND = sa.vr.selections(CAT)
DEFAULT = ('fitAc','fitAh06','fitAm02','fitAs','fitB03','fitC11v13','fitCap06','fitF10','fitFlow09',
           'fitR','fitV','fitZ23','fitZP04','devMK','warm14B-common','matchC13-recovery','warm16C-barge')


def route_functions():
    # Import neither the FastAPI application nor its model/streaming dependencies.
    tree = ast.parse(GATE.read_text())
    keys = set('_REQUEST _LAMP _SWITCH _HOUR _MIN _CLOCK _SET _TO _SMS _NO_TOOL_RULES'.split())
    selected = [n for n in tree.body if (isinstance(n,ast.Assign) and getattr(n.targets[0],'id','') in keys)
                or (isinstance(n,ast.FunctionDef) and n.name in ('_no_tool_reply','_barge_reply'))]
    require(len(selected)==len(keys)+2, 'route source schema changed')
    ns = dict(re=re,Optional=Optional,Tuple=Tuple,__builtins__={'len':len,'str':str})
    exec(compile(ast.Module(body=selected,type_ignores=[]), str(GATE), 'exec'),ns)
    return ns['_no_tool_reply'],ns['_barge_reply']


NO_TOOL, BARGE = route_functions()


def route(text, interrupted=False):
    if interrupted and (pair := BARGE(text)):
        return ('local_barge', *pair)
    if pair := NO_TOOL(text):
        return ('local_no_tool', *pair)
    return None


def probe():
    return {part:dict(n=len(PLANS[part]), matches={k:a for k in PLANS[part] if (a:=route(CAT[k]['ref']))})
            for part in ('common','turns')}


def verify_local(e, events, expected):
    m = e['metrics']
    require(expected is not None, 'local reply outside matcher')
    source,action,reply = expected
    key = 'barge_action' if source=='local_barge' else 'unavailable_action'
    stream = [d for d in events if d['type']=='llm_delta' and d['epoch']==e['epoch']]
    require(len(stream)==1 and stream[0]['delta']==e['text']==reply,'local delta/final or template mismatch')
    for marker in stream+[e,m]:
        require(marker.get('reply_source')==source and marker.get(key)==action and
                marker.get('tool_executed') is False and marker.get('llm_generated') is False and
                marker.get('llm_usage') is None and marker.get('llm_ttft_ms') is None and
                not marker.get('spec_adopt'),'invalid local markers or invented usage')


def stats(events):
    model = [x for x in events if x['source']=='model']
    local = [x for x in events if x['source']=='local']
    reported = [x for x in model if x['hit'] is not None]
    hits = [x for x in reported if x['hit']]
    def dist(data,k):
        values = [x[k] for x in data if number(x.get(k))]
        return dict(n=len(values),p50=round(median(values),4) if values else None)
    return dict(finals=len(events),model=len(model),local=len(local),unknown=len(events)-len(local)-len(model),
                reported=len(reported),hits=len(hits) if reported else None,
                cached=sum(x['cached'] for x in hits) if reported else None,
                prompt_on_hits=sum(x['prompt'] for x in hits) if reported else None,
                counter=reported[-1]['counter'] if reported else None,
                gap=sum(x['gap_hits'] for x in reported) if reported else None,
                reasons=dict(Counter(x['reason'] for x in events)),adopt=sum(x['adopt'] for x in model),
                discard=sum(x['discard'] for x in events),model_ttft=dist(model,'ttft_ms'),
                voice=dist(events,'voice_ms'),model_voice=dist(model,'voice_ms'),local_voice=dist(local,'voice_ms'))


def plan_check(name,arm,declared,wrapped):
    m = re.fullmatch(r'[\w-]+-(common|turns)(?:-(\d\d))?',name)
    if name.startswith('warm17C-'):
        require(arm=='C11' and m and wrapped,'warm17C requires paced C11 common or turns')
    if m:
        expected = PLANS[m[1]]
        if m[2]:
            groups = sa.vr.layout(m[1],expected,CAT)
            require(1<=int(m[2])<=len(groups),'invalid shard')
            expected = groups[int(m[2])-1]
        require(declared==expected, 'incorrect common/turns plan')
    require(declared and len(declared)==len(set(declared)) and all(k in CAT for k in declared),'duplicate or unknown input')


def metadata(path,inv,wrapped):
    arm = inv['arm']
    if path.name=='fitAs':
        require(arm=='As' and Path(inv['app']).name=='A', 'unexpected partial arm')
        app,sig = 'A',None
    else:
        app,sig = cp.identity(path,arm,wrapped)
    required = ['voice.py','catalog.json',f'apps/{app}/gateway/session_orchestrator.py']
    if arm=='C11':required.append('apps/Interrupt/gateway/app.py')
    env,_,binary = inventory(path,required)
    return dict(name=path.name,arm=arm,app=app,binary=binary,signature=sig,
                gateway_sha=hashfile(ROOT/required[2]), brief=env.get('GW_VOICE_BRIEF'),
                no_tool=env.get('GW_NO_TOOL_REPLY'),barge_reply=env.get('GW_BARGE_REPLY'),
                hashes={f:hashfile(path/f) for f in ['env.json','invocation.json','sha.json','gw.log','llm.log']})


def voice(path,inv):
    name = path.name
    require(len(inv['commands'])==1 and inv['parts']=='all', 'expected one whole-stack invocation')
    wrapped = shlex.split(inv['commands'][0])[0]=='paced14/voice.py'
    plan = sa.vr.single_plan(inv['commands'],'voice',EXPAND)
    plan_check(name,inv['arm'],plan,wrapped)
    meta = metadata(path,inv,wrapped)
    raw = rows(path/'voice.jsonl')
    ids = [v['id'] for v in raw]
    require(ids==[k for k in plan if k in ids] and all(v['eos'] is False for v in raw),'unexpected order or duplicates')
    if wrapped:
        starts = cp.paced(path,raw)
        meta['hashes']['starts.jsonl'] = hashfile(path/'starts.jsonl')
        meta['paced_count'] = len(starts)
    meta.update(planned=len(plan),observed=len(raw),missing_inputs=[k for k in plan if k not in ids])
    meta['hashes']['voice.jsonl'] = digest = hashfile(path/'voice.jsonl')
    frozen = sa.build([name],[])['rows']
    require(len(raw)==len(frozen), 'frozen count')
    meta['frozen'] = sa.summary(frozen)
    if ids!=plan or name=='fitAs':
        for v in raw:cp.vt.decoded(v)
        return dict(meta,partial=True,summary=None,rows=[dict(id=v['id'],asr=v['asr'],reply=v['reply'],line=i,
                         finals=v['replies']) for i,v in enumerate(raw,1)])
    audit = cp.engine(path,meta['app'])
    meta.update({k:audit[k] for k in ('aligned','connections','gw_stages','issues','missing_finals','multiple_finals','policy')})
    result = []
    for i,(v,f) in enumerate(zip(raw,frozen),1):
        require((f['source_line'],f['source_voice_sha256'],f['id'],f['asr'],f['reply'])==
                (i,digest,v['id'],v['asr'],v['reply']),'semantic join mismatch')
        finals = cp.vt.decoded(v)
        records = [x for x in audit['records'] if x['line']==i]
        require(len(finals)==len(records),'missing event join')
        alerts = []
        if len(finals)!=1: alerts.append('missing_final' if not finals else 'multiple_finals')
        if len(v['asr'])!=1 or not all(t.strip() for t in v['asr']):alerts.append('asr_count_or_empty')
        ref_match = route(v['ref'])
        for e,x in zip(finals,records):
            m = e['metrics']
            x['route_name'] = m.get('reply_source',x['source'])
            x['action'] = m.get('unavailable_action',m.get('barge_action'))
            if not x['reply'].strip():alerts.append('empty_reply')
            if not x['audio_ok']:alerts.append('audio_risk')
            if x['source']=='unknown':alerts.append('missing_usage')
            if meta['arm']=='C11':
                interrupted = any(d['type']=='barge_in' and d['epoch']+1==e['epoch'] for _,d in v['events'])
                matched = route(x['asr'],interrupted)
                if matched!=ref_match:alerts.append('asr_changed_route')
                if x['source']=='local':
                    # The ordinary common/turns plan contains no intentional interruption.
                    if x['route_name']=='local_barge': alerts.append('unexpected_interruption')
                    verify_local(e,[d for _,d in v['events']],matched)
                elif matched:alerts.append('expected_local')
                if m.get('tool_executed') or e.get('tool_executed'):alerts.append('unexpected_tool')
        a = f['audio']
        result.append(dict(id=v['id'],line=i,ref=v['ref'],asr=v['asr'],reply=v['reply'],finals=records,
                           route_on_reference=ref_match,alerts=alerts,
                           frozen={k:f[k] for k in ('performance','failures','errors','diagnostics','asr_edits','facts',
                                  'identity_problems','history_commit','alias_pass','context_pass')},
                           wav_sha256=a.get('wav_sha256'),wav_status=a['wav_status'],risks=a['risks'],
                           text_edits=(a.get('clause_vs_reply') or {}).get('edits')))
    return dict(meta,partial=False,summary=stats(audit['records']),rows=result)


def recovery_epochs(r):
    asrs = [e for e in r['events'] if e['type']=='asr_final']
    finals = [e for e in r['events'] if e['type']=='llm_final']
    cuts = [e for e in r['events'] if e['type']=='barge_in']
    expected = [r[k]['epoch'] for k in ('response','follow')]
    require([e['epoch'] for e in finals]==expected and expected[0]<expected[1], 'missing/duplicate recovery final')
    if r['expect_cut']:
        require([e['epoch'] for e in cuts]==[r['cut_epoch']] and r['story_epoch']<r['cut_epoch']<expected[0]
                and asrs[0]['order']<cuts[0]['order']<asrs[1]['order'],'missing or misordered cut')
        expected.insert(0,r['story_epoch'])
    else:require(not cuts and expected[0]==r['story_epoch'],'unexpected cut')
    require([a['epoch'] for a in asrs]==expected,'missing/extra ASR stage')
    return asrs,finals


def recover_kv(e,prior,counter):
    mode,hit = cp.vt.classify(e,'1')
    require(mode=='model' and hit is not None,'recovery usage absent')
    u = e['metrics']['llm_usage']
    gap = u['kv_hits']-counter-int(hit)
    require(gap>=0,'counter regression')
    if not prior or prior['source']=='local':require(u['kv_reason']=='reset','reset expected')
    if hit:require(prior and prior['source']=='model' and u['kv_cached_tokens']<=prior['prompt'],'prompt-only cap')
    return dict(source=mode,hit=hit,reason=u['kv_reason'],cached=u['kv_cached_tokens'],prompt=u['prompt_tokens'],
                gap_hits=gap,counter=u['kv_hits'],ttft_ms=u['ttft_ms'])


def recovery(path,inv):
    require(inv['arm']=='C11' and inv['commands']==['recovery.py'],'expected C11 recovery protocol')
    meta = metadata(path,inv,False)
    inventory(path,['recovery.py'])
    review = ir.review(path,'recovery')
    require(review['verified'] and review['gateway_match'] and not review['missing'], 'unverified recovery')
    raw = rows(path/'recovery.jsonl')
    require([r['id'] for r in raw]==PLANS['recovery'],'recovery roster')
    meta['hashes']['recovery.jsonl'] = hashfile(path/'recovery.jsonl')
    stages,audio,connections = cp.vt.gateway((path/'gw.log').read_text())
    require(len(raw)==connections and len(stages)==len(audio),'recovery gateway count')
    cursor = counter = 0
    cancelled,events = [],[]
    for line,r in enumerate(raw,1):
        for key,digest in r['files'].items():
            require(Path(key).name==key,'invalid recovery file')
            with wave.open(str(path/key)) as w:
                pcm = w.readframes(w.getnframes())
                require(w.getparams()[:3]==(1,2,16000 if key.endswith('_inject.wav') else 24000) and
                        len(pcm)==2*w.getnframes() and sha256(pcm).hexdigest()==digest,'recovery PCM hash mismatch')
        asrs,finals = recovery_epochs(r)
        prior = None
        for seq,a in enumerate(asrs,1):
            ep = a['epoch']
            stage,ttfa = stages[cursor],audio[cursor]
            require(stage[2]==ttfa[2]==line and (not cursor or audio[cursor-1][0]<stage[0]) and stage[0]<ttfa[0],
                    'recovery websocket order')
            cursor += 1
            x = dict(id=r['id'],line=line,seq=seq,asr=a['text'],epoch=ep,stage_line=stage[0],gw_line=ttfa[0])
            if r['expect_cut'] and ep==r['story_epoch']:
                require(stage[1]=='llm_start' and ttfa[1]['llm_ttft']!='local','cancelled story route')
                cancelled.append(x)
                continue
            role = 'response' if ep==r['response']['epoch'] else 'follow'
            e = finals[0 if role=='response' else 1]
            m = e['metrics']
            group = [d for d in r['events'] if d.get('epoch')==ep]
            require((m['seq'],m['epoch'],r[role]['asr'],r[role]['reply'])==(seq,ep,a['text'],e['text']) and
                    a['order']<e['order'] and e['text'].strip() and
                    ''.join(d['delta'] for d in group if d['type']=='llm_delta')==e['text'],'recovery stream mismatch')
            matched = route(a['text'],r['expect_cut'] and role=='response')
            cp.vt.same_log(m,stage,ttfa,bool(matched))
            if matched:
                verify_local(e,group,matched)
                x.update(source='local',hit=None,reason='local',ttft_ms=None,action=matched[1],route_name=matched[0])
            else:
                x.update(recover_kv(e,prior,counter))
                counter = x['counter']
            pcm = sum(t['nbytes'] for t in r['timeline'] if t['epoch']==ep and t['accepted'])
            clauses = [d for d in group if d['type']=='tts_clause']
            wav = f"recovery_{r['id']}_epoch{ep}.wav"
            with wave.open(str(path/wav)) as w:
                require(w.getparams()[:3]==(1,2,24000) and w.getnframes()*2==pcm>0 and
                        wav in r['files'] and pcm==round(sum(d['audio_ms'] for d in clauses)*48),'recovery PCM mismatch')
            require(len(clauses)==m['clauses'] and ''.join(d['text'] for d in clauses)==e['text'],'recovery clause text')
            x.update(role=role,reply=e['text'],ttfa_ms=m['ttfa_ms'],adopt=m.get('spec_adopt',0),discard=m.get('spec_discard',0),
                     audio_ok=r[role]['ok'] and all(not d['failed'] and not d['tail_cut'] and d['speech_ms']>0 for d in clauses),
                     onset_ms=r[role]['onset_ms'],pcm_sha256=r['files'][wav],wav_sha256=hashfile(path/wav),pcm_bytes=pcm)
            events.append(x)
            prior = x
    require(cursor==len(stages),'orphan gateway stage')
    return dict(meta,observed=len(raw),planned=len(PLANS['recovery']),connections=connections,gw_stages=cursor,
                policy='prompt-only',cancelled=cancelled,frozen=review['summary'],rows=events,summary=stats(events),
                follow=stats([x for x in events if x['role']=='follow']))


def barge(path,inv):
    # This client ends its observation shortly after a cut. A delta and PCM do not establish a final.
    require(inv['arm']=='C11' and inv['commands']==['paced14/voice.py '+' '.join(PLANS['barge'])], 'paced barge plan')
    meta = metadata(path,inv,True)
    inventory(path,['corpus.py','voice.py','paced14/voice.py','catalog.json'])
    data = rows(path/'voice.jsonl')
    cp.paced(path,data)
    review = ir.review(path,'voice')
    require(review['gateway_match'] and not review['missing'] and not review['summary']['invalid'] and
            [v['id'] for v in data]==PLANS['barge'],'invalid barge block')
    stages,audio,connections = cp.vt.gateway((path/'gw.log').read_text())
    require(connections==len(data) and len(audio)==len(stages),'barge stages')
    cursor = counter = 0
    records,items = [],[]
    for line,(v,d) in enumerate(zip(data,review['rows']),1):
        finals = cp.vt.decoded(v)
        asrs = [e for _,e in v['events'] if e['type']=='asr_final']
        require(d['id']==v['id'] and len(asrs)==1+int(d['cut']) and len(finals)<=1,'barge stage count')
        for a in asrs:
            stage,sound = stages[cursor],audio[cursor]
            require(stage[2]==sound[2]==line and stage[0]<sound[0] and
                    (not cursor or audio[cursor-1][0]<stage[0]),'barge order')
            cursor += 1
        epoch = asrs[-1]['epoch']
        group = [e for _,e in v['events'] if e.get('epoch')==epoch]
        delta = ''.join(e['delta'] for e in group if e['type']=='llm_delta')
        pcm = sum(n for t,ep,n in v['timeline'] if ep==epoch)
        require(Path(v['tag']).name==v['tag'],'barge tag')
        wav = path/(v['tag']+'.wav')
        with wave.open(str(wav)) as w:
            require(w.getparams()[:3]==(1,2,24000) and w.getnframes()*2==sum(n for _,_,n in v['timeline']),'barge WAV length')
        x = dict(id=v['id'],line=line,asr=asrs[-1]['text'],reply=v['reply'],cut=d['cut'],correct=d['correct'],
                 delta=delta,pcm_ms=pcm/48,wav_sha256=hashfile(wav),stage_line=stage[0],gw_line=sound[0],
                 source='unconfirmed',reason='no_final')
        if finals:
            e = finals[0]
            m = e['metrics']
            require(e['epoch']==epoch==m['epoch'] and e['text']==delta and pcm>0,'barge final mismatch')
            matched = route(x['asr'],d['cut'])
            cp.vt.same_log(m,stage,sound,bool(matched))
            if matched:
                verify_local(e,group,matched)
                x.update(source='local',hit=None,reason='local',ttft_ms=None,action=matched[1],route_name=matched[0])
            else:
                x.update(recover_kv(e,None,counter))
                counter = x['counter']
            x.update(adopt=m.get('spec_adopt',0),discard=m.get('spec_discard',0),ttfa_ms=m['ttfa_ms'])
            records.append(x)
        items.append(x)
    require(cursor==len(stages),'orphan barge stages')
    for key in ('voice.jsonl','starts.jsonl'):meta['hashes'][key] = hashfile(path/key)
    return dict(meta,planned=len(PLANS['barge']),observed=len(data),policy='prompt-only',connections=connections,
                gw_stages=cursor,summary=stats(records),frozen=review['summary'],rows=items,
                suffix_verified=review['verified'],exact_path_verified=True,
                incomplete=[x['id'] for x in items if x['source']=='unconfirmed'])


def build(names=DEFAULT):
    require(len(set(names))==len(names),'duplicate run')
    batches = {}
    for name in names:
        require(re.fullmatch('[A-Za-z0-9_-]+',name),'use bare archive name')
        path = RUN/name
        require((path/'invocation.json').is_file(),f'未归档 {name}')
        require(not name.startswith('warm17C-') or re.fullmatch(r'warm17C-(common|turns)(?:-\d\d)?',name),'unexpected warm17C plan')
        inv = load(path/'invocation.json')
        handler = recovery if name.endswith('-recovery') else barge if name.endswith('-barge') else voice
        batches[name] = handler(path,inv)
    return dict(probe=probe(),gateway_sha=hashfile(GATE),batches=batches)


def render(report):
    def val(x):return '—' if x is None else str(x)
    lines = ['# 语音最终事件复核','','输入按归档 / 计划列示，恢复批按场景计。命中分母只含带完整 KV 指标的模型最终事件。各时延为毫秒，中位数按有记录的最终事件计算。破折号表示无报告或不适用。', '',
             '|批次|输入|策略|模型 / 本地 / 未知|命中 / 报告|累计 / 差额|复用 / 命中时提示|模型 TTFT|首响（全 / 模型 / 本地）|',
             '|---|---:|---|---:|---:|---:|---:|---:|---:|']
    details = []
    for name,b in report['batches'].items():
        r = b['summary']
        if r is None:
            lines.append(f"|{name}|{b['observed']} / {b['planned']}|仅部分记录|—|—|—|—|—|—|")
            details.append(f"- {name} 缺少 {', '.join(b['missing_inputs'])}，不外推。")
            continue
        def join(keys):return ' / '.join(val(r[k]) for k in keys.split())
        t = ' / '.join(val(r[k]['p50']) for k in ['voice','model_voice','local_voice'])
        lines.append(f"|{name}|{b['observed']} / {b['planned']}|{b['policy']}|{join('model local unknown')}|{join('hits reported')}|{join('counter gap')}|{join('cached prompt_on_hits')}|{val(r['model_ttft']['p50'])}|{t}|")
        if 'incomplete' in b:
            details.append(f"- {name} 打断判定 {b['frozen']['correct']} / {b['observed']} 正确。截窗内无最终事件的有 {', '.join(b['incomplete'])}，不计入模型命中分母。")
        elif 'cancelled' in b:
            details.append(f"- {name} 取消 {len(b['cancelled'])} 次，追问命中 {b['follow']['hits']} / {b['follow']['model']}，回复音频异常 {sum(not x['audio_ok'] for x in b['rows'])} 次。")
        else:
            flags = [f"{x['id']} ({', '.join(dict.fromkeys(x['alerts']+x['frozen']['failures']+x['frozen']['errors']))})" for x in b['rows']
                     if x['alerts'] or x['frozen']['failures'] or x['frozen']['errors']]
            s = b['frozen']
            extra = f"，历史题词面 / 严格 / 总数 {s['aliases']} / {s['strict_alias']} / {s['context']}" if s['context'] else ''
            details.append(f"- {name} 技术合格 {s['technical']} / {s['n']}{extra}，网关逐项对齐 {'是' if b['aligned'] else '否'}。"+'、'.join(flags))
    lines += ['','## 覆盖与告警','',*details,'','## 逐项核对','','C11 按实际 ASR 重放路由。其他候选也列出实际回复，便于在同一题检查完整性。取消故事另计。技术合格与音频风险按不同规则独立列示。','','|批次与原文|输入 / 角色|ASR|最终文本|来源与 KV 原因|','|---|---|---|---|---|']
    for name,b in report['batches'].items():
        rec = 'cancelled' in b
        source = (RUN/name/('recovery.jsonl' if rec else 'voice.jsonl')).as_uri()
        for x in b['rows']:
            events = [x] if rec or 'incomplete' in b else x['finals'] if not b['partial'] else []
            label = ', '.join(e.get('route_name',e['source'])+' / '+e['reason'] for e in events)
            asr = x['asr'] if rec or 'incomplete' in b else ' / '.join(x['asr'])
            lines.append(f"|[{name} L{x['line']}]({source}#L{x['line']})|{x['id']} {x.get('role','')}|{sa.escape(asr)}|{sa.escape(x['reply'] or ('仅增量 '+x['delta'] if x.get('delta') else '—'))}|{label or '—'}|")
    return '\n'.join(lines)+'\n'


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('names',nargs='*',help='exact archive names under runs/')
    p.add_argument('--json',action='store_true')
    args = p.parse_args()
    try:
        out = build(args.names or DEFAULT)
        print(json.dumps(out,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False) if args.json else render(out).rstrip())
    except (ValueError,OSError,KeyError,IndexError,AssertionError) as exc:
        p.error(str(exc))
