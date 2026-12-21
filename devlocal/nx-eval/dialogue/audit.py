#!/usr/bin/env python3
"""Offline multi-turn fact audit. Use a new output folder for each evidence set.

python3 -B dialogue/audit.py --out dialogue/pilot --readback runs/rbD B=runs/devB D=runs/devD J=runs/devJ
python3 -B dialogue/audit.py --out dialogue/full --readback runs/rbFull B=runs/refB J=runs/refJ
"""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dialogue import facts
import assess
from readback import score,readback as rb
import voice_readback as playback
import voice_report as vr


def choose(prefix):
    if (prefix/'voice.jsonl').is_file():
        return prefix,[]
    choices=[(root,ignored) for part,root,kind,exact,split,runs,ignored in vr.discover(prefix) if part=='turns']
    if len(choices)!=1:
        raise ValueError(f'{prefix}: expected a voice run or prefix')
    return choices[0]


def load(paths,readbacks,catalog):
    if not paths or len({k for k,_ in paths})!=len(paths) or any(not k for k,_ in paths):
        raise ValueError('Specify unique nonempty arm labels')
    cases={v['id']:v for v in json.loads(catalog.read_text()) if v['group'] in facts.ASK}
    if assess.digest({k:v['ref'] for k,v in cases.items()})!=facts.REF_DIGEST:
        raise ValueError('Dialogue references changed. Review facts.py before scoring.')
    inputs={}
    selected=[]
    for label,prefix in paths:
        root,ignored=choose(prefix)
        present=(root/'voice.jsonl').is_file()
        inputs[label]=dict(input=str(prefix),selected=str(root) if present else None,ignored=ignored)
        if present:
            selected.append((label,root))
    hashes={str(p):assess.sha(p.read_bytes()) for p in map(Path,(__file__,facts.__file__,rb.__file__,playback.__file__,catalog))}
    index,files=playback.index_evidence(readbacks,hashes)
    rows=defaultdict(list)
    sources={}
    names={}
    if selected:
        summary,tables=vr.collect(selected,catalog,None,0,0)
        hashes.update(summary['sha256'])
        for r in tables['rows']:
            if r['id'] not in cases:
                continue
            path=Path(r['source_path'])
            if names.setdefault(path.name,path.resolve())!=path.resolve():
                raise ValueError('Ambiguous source labels')
            if path not in sources:
                raw=[(n,json.loads(s)) for n,s in enumerate((path/'voice.jsonl').read_text().splitlines(),1) if s.strip()]
                sources[path]={}
                for item in rb.voice_items(path):
                    n,v=raw[item['line']-1]
                    sources[path][n]=item,v
            if r['source_line'] not in sources[path]:
                raise ValueError(f'{path}: expected a dialogue recording at line {r["source_line"]}')
            item,v=sources[path][r['source_line']]
            batch=summary['runs'][r['label']][r['batch']]
            ev=playback.audit_row(r,item,batch,index,v.get('events',[]))
            ev.update(asr=r['asr'],prior=r['prior'],identity=r['identity_problems'],history_sha256=r['history_sha256'],
                      compromised=r['compromised'],replies=r['replies'],source_path=str(path))
            rows[r['label'],r['id']].append(ev)
    if any(assess.sha(Path(p).read_bytes())!=h for p,h in hashes.items()):
        raise ValueError('An input changed during analysis')
    return cases,rows,dict(sha256=hashes,inputs=inputs,readback_files=files,
                            unused_readbacks=[u for matches in index.values() for u,_,_ in matches])


def audio_check(rule,ev,answer,initial):
    result=dict(status='未回读',wording=None,lost=[],facts=None)
    if ev.get('digital_zero'):
        result['status']='全零'
        return result
    if ev['status']!='verified':
        if ev['status']!='absent' or ev['wav_status']!='ok':
            result['status']='证据异常'
        return result
    heard=ev['heard']
    judgement=facts.judge(rule,heard,initial)
    edits=(ev.get('reply_score') or {}).get('edits')
    wording='归一化一致' if edits==0 else '有差异'
    lost=[]
    # Deletion in ASR is evidence about the transcript, never proof of a TTS failure.
    for slot in answer['hits']:
        val=rule['required'][slot]
        if slot!=facts.LIMIT and val in rb.norm(ev['reply']) and val not in rb.norm(heard):
            lost.append(slot+' '+val)
    if ev['excluded'] or ev.get('quiet') or 'non_eos' in ev['risks'] or 'check_asr_provenance' in ev['risks']:
        status='复核'
    elif not rb.norm(heard):
        status='空转写'
    elif judgement['status']=='矛盾':
        status='矛盾'
    elif lost:
        status='回读缺项'
    else:
        status=judgement['status']
    return dict(status=status,wording=wording,lost=lost,facts=judgement)


def assess_group(label,group,cases,records):
    previous=[]
    initial=None
    history_risks=[]
    roots=set()
    for rule in facts.truth(group):
        key=rule['id']
        ref=cases[key]['ref']
        matches=records.get((label,key),[])
        row=dict(label=label,**rule,reference=ref,received=len(matches),candidates=matches,
                 initial_second=initial if group=='s2' else None,prior_risks=history_risks.copy(),
                 asr_status=None,chain=[],answer=None,audio=None,final='缺测')
        if len(matches)!=1:
            if matches:
                row['final']='重复待核'
            history_risks.append(key+' '+row['final'])
            previous.append(key)
            yield row
            continue
        ev=matches[0]
        roots.add(ev['source_path'])
        if len(roots)!=1 or [p[0] for p in ev['prior']]!=previous:
            row['chain'].append('非同一完整历史前缀')
        if ev['identity'] or ev['failures'] or ev['compromised']:
            row['chain']+=ev['identity']+ev['failures']
            if ev['compromised']:
                row['chain'].append('会话受损')
        a=ev['asr']
        row['asr_status']='一致' if len(a)==1 and score.norm(a[0])==score.norm(ref) else '有差异' if len(a)==1 else '缺失或多条'
        if row['asr_status']!='一致':
            row['chain'].append('输入 ASR '+row['asr_status'])
        if key=='s2_t01':
            initial=facts.initial_second(ev['reply'])
            row['initial_second']=initial
        row['answer']=answer=facts.judge(rule,ev['reply'],initial)
        row['audio']=audio_check(rule,ev,answer,initial)
        row['final']='复核' if row['chain'] or history_risks else answer['status']
        if row['chain']:
            history_risks.append(key+' '+'、'.join(dict.fromkeys(row['chain'])))
        previous.append(key)
        yield row


def counts(rows):
    measured=[r for r in rows if r['received']==1]
    return dict(planned=len(rows),received_rows=sum(r['received'] for r in rows),unique=len(measured),
                missing=sum(not r['received'] for r in rows),duplicates=sum(r['received']>1 for r in rows),
                final=dict(Counter(r['final'] for r in rows)),
                text=dict(Counter(r['answer']['status'] for r in measured)),
                audio=dict(Counter(r['audio']['status'] for r in measured)),
                verified=sum(r['candidates'][0]['status']=='verified' for r in measured),
                joint_supported=sum(r['audio']['status']=='支持' and r['final']=='支持' for r in measured) if any(
                    r['candidates'][0]['status']=='verified' for r in measured) else None)


def collect(paths,readbacks,catalog=ROOT/'catalog.json'):
    cases,records,report=load(paths,readbacks,catalog)
    rows=report['rows']=[]
    summary=report['summary']={}
    for label,_ in paths:
        summary[label]={}
        for g in facts.ASK:
            part=list(assess_group(label,g,cases,records))
            rows+=part
            summary[label][g]=dict(all=counts(part),setup=counts(part[:2]),questions=counts(part[2:]))
    return report


def join(items):
    return '、'.join(str(i) for i in items) or None


def facts_text(fields):
    return join([k+' = '+v for k,v in fields.items()])


def flatten(r):
    answer=r['answer'] or {}
    audio=r['audio'] or {}
    ev=r['candidates'][0] if r['received']==1 else {}
    links=[]
    for e in r['candidates']:
        links.append(f"[原始 {e['source_line']}]({e['source']})")
        if e.get('wav'):
            links.append(f"[WAV]({e['wav']})")
        links.extend(f'[回读]({url})' for url in e['readback'])
    return dict(label=r['label'],id=r['id'],setup=r['setup'],received=r['received'],reference=r['reference'],
                truth=facts_text(r['required']),note=r['note'],state=facts_text(r['state']),expired=facts_text(r['stale']),
                changes=join(r['changes']),initial_second=r['initial_second'],asr_status=r['asr_status'],
                asr=join(ev.get('asr',[])),reply=ev.get('reply'),text=answer.get('status'),
                hits=facts_text(answer.get('hits',{})),missing=join(answer.get('missing',[])),
                conflicts=join(answer.get('conflicts',[])),history=join(answer.get('history',[])),
                review=join(answer.get('review',[])),chain=join(r['chain']),prior_risks=join(r['prior_risks']),
                final=r['final'],audio=audio.get('status'),wording=audio.get('wording'),heard=ev.get('heard'),
                audio_lost=join(audio.get('lost',[])),audio_conflicts=join((audio.get('facts') or {}).get('conflicts',[])),
                audio_review=join((audio.get('facts') or {}).get('review',[])),audio_risks=join(ev.get('risks',[])),
                readback_status=ev.get('status'),source=ev.get('source'),wav=ev.get('wav'),readback=ev.get('readback'),
                source_sha256=ev.get('source_voice_sha256'),pcm_sha256=ev.get('pcm_sha256'),links=' '.join(links) or None)


def markdown(report):
    lines=['# 两组多轮对话事实审计','',
           '两组各 14 轮，前两轮为准备。事实按用户原始语句依次更新。问当前状态时，旧事实只能作为历史或被否定。',
           '支持要求所问事实有完整对应关系且没有已识别矛盾。未答全表示可解析内容缺项。未知说法、歧义和受损历史保留复核。',
           '识别一致按去标点、空白及大小写归一化后逐字比较。识别或历史有差异时单列文本判定，保守结论降为复核。',
           '回读按同一真值独立判定，另列与回复的文字差异。回读缺项只说明转写少了对应字词，需听音确认。全零依据原始 PCM。',
           '准备轮的支持指主动复述信息的完整性，简短确认不能证明已记住。事实检查不评价计划可行性、音质或完整对话体验。',
           '不汇总关键词命中率。统计为按轮计数，缺测、重复与人工复核保留在计划分母内。','',
           '|组别|范围|计划|唯一实收|缺测|重复|支持|矛盾|未答全|复核|已验回读|回读支持|双侧支持|',
           '|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    def line(fields):
        lines.append('| '+' | '.join(vr.fmt(k) for k in fields)+' |')
    for name,groups in report['summary'].items():
        for g,scopes in groups.items():
            for k,title in [('setup','准备'),('questions','后续')]:
                s=scopes[k]
                line([name+' · '+g,title,s['planned'],s['unique'],s['missing'],s['duplicates'],
                      *(s['final'].get(x,0) if s['unique'] else None for x in ('支持','矛盾','未答全','复核')),
                      s['verified'] if s['unique'] else None,
                      s['audio'].get('支持',0) if s['joint_supported'] is not None else None,s['joint_supported']])
    lines+=['','## 来源目录','','|标签|所选目录|未采用目录|','|---|---|---|']
    for name,entry in report['inputs'].items():
        root=entry['selected']
        line([name,f'[{Path(root).name}]({playback.uri(Path(root))})' if root else None,join(entry['ignored'])])
    lines+=['','前缀仅采用已核验的合并批次或普通批次。单独核查未合并的分片时请指定其原始目录。',
            '同一轮重复出现时逐条保留原始证据，标为重复待核，不参与唯一实收的事实统计。']
    for name in report['summary']:
        for g in facts.ASK:
            rows=[flatten(r) for r in report['rows'] if r['label']==name and r['group']==g]
            lines+=['',f'## {name} · {g}','',
                    '|轮次|原始输入|本轮真值与规则|变更|识别|回答|文本判定|历史、冲突及复核依据|保守结论|',
                    '|---|---|---|---|---|---|---|---|---|']
            for r in rows:
                reasons=[r['conflicts'],r['review'],r['chain']]
                if r['history']:
                    reasons.append('历史提及 '+r['history'])
                if r['missing']:
                    reasons.append('待证 '+r['missing'])
                if r['prior_risks'] and r['received']:
                    reasons.append('前序异常，详见明细')
                if r['id']=='s2_t08' and r['received']:
                    reasons.append('初稿第二步 '+(r['initial_second'] or '未提取'))
                line([r['id'],r['reference'],join(filter(None,[r['truth'],r['note']])),r['changes'],
                      join(filter(None,[r['asr_status'],r['asr']])),r['reply'],r['text'],join(filter(None,reasons)),r['final']])
            lines+=['','|轮次|回读内容|文字对照|回读事实|待核证据|原始证据|','|---|---|---|---|---|---|']
            for r in rows:
                details=[r['audio_lost'],r['audio_conflicts'],r['audio_review'],r['audio_risks']]
                if r['readback_status'] not in (None,'verified','absent'):
                    details.append(r['readback_status'])
                line([r['id'],r['heard'],r['wording'],r['audio'],join(filter(None,details)),r['links']])
    return '\n'.join(lines)+'\n'


def write(out,report):
    rows=list(map(flatten,report['rows']))
    data=json.dumps(report,ensure_ascii=False,allow_nan=False,indent=2)
    md=markdown(report)
    out.mkdir(parents=True,exist_ok=False)
    (out/'audit.json').write_text(data+'\n')
    (out/'audit.md').write_text(md)
    score.save_csv(out/'turns.csv',rows,list(rows[0]))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('paths',nargs='+',type=assess.named_run,metavar='[LABEL=]RUN_OR_PREFIX')
    p.add_argument('--readback',type=Path,action='append',default=[])
    p.add_argument('--catalog',type=Path,default=ROOT/'catalog.json')
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    report=collect(a.paths,a.readback,a.catalog)
    write(a.out,report)
    for label,groups in report['summary'].items():
        for group,scopes in groups.items():
            s=scopes['all']
            print(label,group,'唯一实收',s['unique'],'/',s['planned'],'保守判定',s['final'],'回读',s['audio'])


if __name__=='__main__':
    main()
