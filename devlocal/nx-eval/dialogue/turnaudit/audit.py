#!/usr/bin/env python3
"""Local two-script audit. No service calls, model loading or device access.

python3 -B dialogue/turnaudit/audit.py --out dialogue/turnaudit/pilot --readback runs/rbD P=runs/devP B=runs/devB D=runs/devD J=runs/devJ
Specify a new output folder. A run prefix selects its checked turns merge or the
unsplit turns batch. Multiple --readback directories are accepted.
"""
from collections import Counter
from pathlib import Path
import argparse
import json
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from dialogue import audit as old,facts
from dialogue.turnaudit import semantics as sem
from readback import score
import assess
import voice_report as vr

POLICY=[
 '脚本每组 14 轮，前两轮是准备。按用户原话更新姓名、住址、偏好、忌口和计划，不将助手的错误说法写回用户真值。准备轮只看是否复述，简短确认无法证明后续记忆。',
 '逐轮保留原有事实判定并增加角色复核。用户事实需要指向用户。助手自述不能替代用户信息，自我介绍后另答用户问题可以成立。',
 '明确遗忘仅表示回答自称忘记。已告知却称未知仅表示回答在已提供的范围内表示不知道。两者均不定位模型、提示词或历史裁剪等内部原因。',
 '更正后的现值与历史分开。只问是否仍住北京时明确否定即可。初稿第二步若不能证实与用户首定的整理笔记相同，“最早”一题保留复核。',
 '串话线索表示出现了另一组的专有内容，不能证明上下文泄漏。疑问、引用、双重否定、无法可靠解析的附加内容和相互冲突的身份都留待复核。',
 '保守结论要求输入识别归一化一致、同一组来源和顺序完整，且无继承的技术或识别风险。受损历史保留本轮文本结果，保守结论列复核。不能从连续正确或错误回答反推实际送入模型的上下文。',
 '仅在录音、分块及回读身份通过校验时独立复核听回文本。自动回读缺项需听音确认。归一化文字相同不能证明发音、音质或实际扬声器播放。',
 '缓存仅取唯一匹配回复的 llm_final.metrics.llm_usage。kv_hit 是本轮布尔值，kv_hits 为累计数。reset 表示缓存重置，不能据此断言对话历史丢失或推断回答对错的原因。',
 '缺测按计划保留。重复不选优。无唯一实收时各项表现以横线表示。各组是固定脚本的局部观测，不能据此估计总体记忆率。']


KVFIELDS=('kv_hit','kv_reason','kv_cached_tokens','kv_hits','prompt_tokens','completion_tokens','ttft_ms')


def cache_evidence(record):
    finals=[(idx,at,e) for idx,(at,e) in enumerate(record.get('events',[])) if e['type']=='llm_final']
    if len(finals)!=1:return dict(status='无唯一终答事件')
    idx,at,evt=finals[0]
    if evt.get('text')!=record.get('reply'):return dict(status='终答原文不匹配')
    usage=(evt.get('metrics') or {}).get('llm_usage') or {}
    values={k:usage.get(k) for k in KVFIELDS}
    hit=values['kv_hit'];reason=values['kv_reason'];cached=values['kv_cached_tokens']
    if type(hit) is not bool:
        status='无本轮标志'
    elif (hit and (reason in ('disabled','reset') or cached==0)) or (not hit and reason=='hit'):
        status='字段冲突'
    else:
        status='命中' if hit else '未命中'
    return dict(status=status,event_index=idx,event_ms=at,epoch=evt.get('epoch'),**values)


def add_cache(rows):
    files={}
    for r in rows:
        for e in r['candidates']:
            path=Path(e['source_path'])/'voice.jsonl'
            if path not in files:
                data=path.read_bytes()
                if assess.sha(data)!=e['source_voice_sha256']:raise ValueError('Source changed during audit')
                files[path]=data.decode().splitlines()
            record=json.loads(files[path][e['source_line']-1])
            if (record['id'],record['tag'],record.get('reply',''))!=(r['id'],e['tag'],e['reply']):
                raise ValueError('Mismatched source row')
            e['kv']=cache_evidence(record)


def adjudicate(r):
    r.update(original=r['final'],semantic=None,heard_review=None,heard_status=None,heard_usable=False,usable=False)
    if r['received']!=1:
        return
    e=r['candidates'][0]
    d=r['semantic']=sem.judgment(r,e['reply'],r['initial_second'])
    r['usable']=not r['chain'] and not r['prior_risks'] and not e['excluded']
    r['final']=d['verdict'] if r['usable'] else '复核'
    r['heard_status']=r['audio']['status']
    if e['status']!='verified':return
    h=r['heard_review']=sem.judgment(r,e.get('heard',''),r['initial_second'])
    r['heard_usable']=bool(r['usable'] and e['wav_status']=='ok' and not e.get('quiet') and not e.get('digital_zero') and
                           not {'non_eos','check_asr_provenance','empty_chunk'}.intersection(e['risks']))
    if not r['heard_usable']:
        if r['heard_status']!='全零':r['heard_status']='复核'
    elif r['audio']['status'] not in ('空转写','全零'):
        lost=set(d['claims']['hits'])-set(h['claims']['hits'])
        r['lost_slots']=sorted(lost)
        r['heard_status']='回读缺项' if lost and h['verdict'] not in ('支持','矛盾') else h['verdict']


def counts(rows):
    unique=[r for r in rows if r['received']==1]
    verified=[r for r in unique if r['candidates'][0]['status']=='verified']
    valid=[r for r in unique if r['usable']]
    audible=[r for r in unique if r['heard_usable']]
    return dict(planned=len(rows),recordings=sum(r['received'] for r in rows),unique=len(unique),
                missing=sum(r['received']==0 for r in rows),duplicates=sum(r['received']>1 for r in rows),
                kv=dict(Counter(r['candidates'][0]['kv']['status'] for r in valid)) or None,
                valid=len(valid),final=dict(Counter(r['final'] for r in unique)) or None,
                categories=dict(Counter(r['semantic']['category'] for r in valid)) or None,
                flags=dict(Counter(f for r in valid for f in r['semantic']['flags'])) or None,
                verified=len(verified) if any(r['candidates'][0]['status']!='absent' for r in unique) else None,
                heard=dict(Counter(r['heard_status'] for r in unique)) or None,
                joint=sum(r['final']==r['heard_status']=='支持' for r in audible) if audible else None,
                joint_denominator=len(audible) if verified else None)


def collect(paths,readbacks=(),catalog=ROOT/'catalog.json'):
    report=old.collect(paths,readbacks,catalog)
    report.update(schema=sem.VERSION,policy=POLICY,original_summary=report['summary'],summary={})
    for file in [__file__,sem.__file__]:report['sha256'][file]=assess.sha(Path(file).read_bytes())
    add_cache(report['rows'])
    for r in report['rows']:adjudicate(r)
    for label,_ in paths:
        groups=report['summary'][label]={}
        for group in facts.ASK:
            rows=[r for r in report['rows'] if r['label']==label and r['group']==group]
            groups[group]=dict(all=counts(rows),setup=counts(rows[:2]),questions=counts(rows[2:]))
    return report


def flatten(r):
    e=r['candidates'][0] if r['received']==1 else {}
    x=old.flatten(r)
    d=r['semantic'] or {};h=r['heard_review'] or {};c=d.get('claims',{})
    x.update(group=r['group'],origins=r['origins'],original=r['original'],semantic=d.get('verdict'),category=d.get('category'),
             flags=d.get('flags'),reasons=d.get('reasons'),usable=r['usable'] if r['received']==1 else None,
             assertions=c.get('matched'),unanswered=c.get('missing'),omitted=d.get('omitted'),
             heard_category=h.get('category'),heard_status=r['heard_status'],heard_reasons=h.get('reasons'),
             lost_slots=r.get('lost_slots'),exclusions=e.get('excluded'),history_sha256=e.get('history_sha256'),
             input_sha256=e.get('sha256'),wav_sha256=e.get('wav_sha256'),readback_links=e.get('readback'))
    x.update({k:e.get('kv',{}).get(k) for k in KVFIELDS})
    x['cache_status']=e.get('kv',{}).get('status')
    return x


def markdown(report):
    lines=['# 两组 14 轮对话的语义复核','']+['- '+p for p in POLICY]+['','## 覆盖与判断','']
    def row(*cells):lines.append('| '+' | '.join(vr.fmt(v) for v in cells)+' |')
    def table(*keys):
        row(*keys);row(*(['---']*len(keys)))
    def hist(h):return '、'.join(f'{k} {n}' for k,n in h.items()) if h else None
    table('运行','组','范围','计划','唯一实收','缺测','重复','有效历史','保守结论','有效轮答复类型','回读','双侧支持 / 可核')
    for label,groups in report['summary'].items():
        for g,scopes in groups.items():
            for k,name in [('setup','准备'),('questions','后续')]:
                m=scopes[k]
                row(label,g,name,m['planned'],m['unique'],m['missing'],m['duplicates'],m['valid'],hist(m['final']),hist(m['categories']),hist(m['heard']),
                    f"{m['joint']} / {m['joint_denominator']}" if m['joint_denominator'] else None)
    lines+=['','## 脚本和真值','']
    table('轮','用户原话','本轮目标','来源轮','更新','失效值','特殊边界')
    for r in report['rows'][:28]:
        row(r['id'],r['reference'],old.facts_text(r['required']),old.facts_text({k:r['origins'][k] for k in r['required']}),
            old.join(r['changes']),old.facts_text(r['stale']),r['note'])
    for label,item in report['inputs'].items():
        lines+=['',f'## {vr.fmt(label)} 实收复核','']
        root=item['selected']
        if root:lines+=['证据目录为 '+f'[{Path(root).name}]({Path(root).resolve().as_uri()})。','']
        if item['ignored']:lines+=['未采用目录为 '+old.join(item['ignored'])+'。','']
        rows=[r for r in report['rows'] if r['label']==label]
        lines+=['缺测轮为 '+(old.join([r['id'] for r in rows if not r['received']]) or '无')+'。','']
        table('轮','用户原话','实际 ASR','回答原文','原事实判定','语义复核','类型','保守结论','依据与风险')
        for r in rows:
            if not r['received']:continue
            x=flatten(r)
            reasons=(x['reasons'] or [])+(r['chain'] or [])+(r['prior_risks'] or [])+(x['exclusions'] or [])
            if not reasons and r['semantic']:reasons=[old.facts_text(r['semantic']['claims']['hits']) or '见原文']
            if r['id']=='s2_t08':reasons.append('初稿第二步 '+(r['initial_second'] or '未提取'))
            for e in r['candidates']:
                row(r['id'],r['reference'],old.join(e['asr']),e['reply'],x['text'],x['semantic'],x['category'],r['final'],old.join(reasons))
        lines+=[''];table('轮','本轮缓存','原因','缓存 token','累计命中数','提示 token','生成 token','TTFT 毫秒','语义类型')
        for r in rows:
            for e in r['candidates']:
                kv=e['kv']
                row(r['id'],kv['status'],*[kv.get(k) for k in KVFIELDS[1:]],(r['semantic'] or {}).get('category'))
        lines+=[''];table('轮','实际回读','文字对照','回读判断','回读类型','待核证据','可追溯链接')
        for r in rows:
            if not r['received']:continue
            x=flatten(r)
            for e in r['candidates']:
                notes=(x['heard_reasons'] or [])+e['risks']+e['flags']
                if r.get('lost_slots'):notes.append('回读未支持 '+old.join(r['lost_slots']))
                if e['status'] not in ('verified','absent'):notes.append(e['status'])
                links=[f"[原始 {e['source_line']}]({e['source']})"]
                if e.get('wav'):links.append(f"[WAV]({e['wav']})")
                if e.get('merge_source'):links.append(f"[合并]({e['merge_source']})")
                links.extend(f'[回读]({u})' for u in e['readback'])
                row(r['id'],e.get('heard'),x['wording'],x['heard_status'],x['heard_category'],old.join(notes),' '.join(links))
    return '\n'.join(lines)+'\n'


def write(out,report):
    out.mkdir(parents=True,exist_ok=False)
    (out/'audit.md').write_text(markdown(report))
    (out/'audit.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    rows=[flatten(r) for r in report['rows']]
    score.save_csv(out/'turns.csv',rows,list(rows[0]))
    score.save_csv(out/'review.csv',[r for r in rows if r['received'] and (r['final']!='支持' or r['heard_status'] not in ('支持','未回读'))],list(rows[0]))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('runs',nargs='+',type=assess.named_run)
    p.add_argument('--readback',type=Path,action='append',default=[])
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    result=collect(args.runs,args.readback)
    write(args.out,result)
    for name,groups in result['summary'].items():
        for g,scopes in groups.items():
            x=scopes['questions'];print(name,g,'后续',x['unique'],'/',x['planned'],x['final'],x['categories'])
