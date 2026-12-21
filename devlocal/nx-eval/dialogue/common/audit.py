#!/usr/bin/env python3
"""Offline common-answer audit for a single run, merged common shards or run prefixes.

python3 -B dialogue/common/audit.py --out dialogue/common/pilot B=runs/refB-common J=runs/devJ
Use --readback DIR for each optional real voice readback. No network or audio playback.
Use --reviews FILE (repeatable) to replace the bundled initial judgments with a
complete, non-overlapping set of reviews. Fill the generated queue.json using
the rubric and supply its own provenance. Preserve exact task, text and hash.
Use --adjudications FILE for filled queue entries that resolve pending texts.
A previously resolved answer cannot be overridden through --adjudications.
"""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from dialogue.common import rubric as q,evidence as evlog
import assess
from readback import score,readback as rb
import voice_readback as playback
import voice_report as vr


def choose(prefix):
    if (prefix/'voice.jsonl').is_file():
        return prefix,[]
    choices=[(root,ignored) for part,root,kind,exact,split,runs,ignored in vr.discover(prefix) if part=='common']
    if len(choices)!=1:
        raise ValueError(f'{prefix}: expected a voice run or prefix')
    return choices[0]


def load(paths,readbacks,catalog,tails):
    if not paths or len({k for k,_ in paths})!=len(paths) or any(not k for k,_ in paths):
        raise ValueError('Specify unique nonempty arm labels')
    catalog_data=json.loads(catalog.read_text())
    cases=q.rules(catalog_data)
    if len(catalog_data)!=len({c['id'] for c in catalog_data}):
        raise ValueError('Duplicate catalog ID')
    inputs={}
    selected=[]
    for label,prefix in paths:
        root,ignored=choose(prefix)
        present=(root/'voice.jsonl').is_file()
        inputs[label]=dict(input=str(prefix),selected=str(root) if present else None,ignored=ignored)
        if present:
            selected.append((label,root))
    hashes={str(p):assess.sha(p.read_bytes()) for p in map(Path,(__file__,q.__file__,evlog.__file__,rb.__file__,playback.__file__,catalog))}
    index,files=playback.index_evidence(readbacks,hashes)
    rows=defaultdict(list)
    sources={}
    names={}
    if selected:
        summary,tables=vr.collect(selected,catalog,tails,0,0)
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
                raise ValueError(f'{path}: expected a common recording at line {r["source_line"]}')
            item,v=sources[path][r['source_line']]
            batch=summary['runs'][r['label']][r['batch']]
            ev=playback.audit_row(r,item,batch,index,v.get('events',[]))
            ev.update({k:r.get(k) for k in evlog.TIMES})
            ev.update(asr=r['asr'],prior=r['prior'],identity=r['identity_problems'],history_sha256=r['history_sha256'],
                      diagnostics=r['diagnostics'],state_trace=r['state_trace'],error=r['error'],
                      compromised=r['compromised'],replies=r['replies'],source_path=str(path))
            rows[r['label'],r['id']].append(ev)
    if any(assess.sha(Path(p).read_bytes())!=h for p,h in hashes.items()):
        raise ValueError('An input changed during analysis')
    return cases,rows,dict(sha256=hashes,inputs=inputs,readback_files=files,
                            unused_readbacks=[u for matches in index.values() for u,_,_ in matches])


DEFAULT=Path(__file__).with_name('reviews.json')
RUBRIC_SHA=assess.sha(Path(q.__file__).read_bytes())
AXES=list(q.AXES)


def reviewers(paths,hashes):
    result={}
    provenance=[]
    tasks={s[0] for s in q.SPECS}
    for path in paths:
        data=path.read_bytes()
        hashes[str(path)]=assess.sha(data)
        book=json.loads(data)
        if book['version']!=q.VERSION or book['rubric_sha256']!=RUBRIC_SHA or not book['provenance'].strip():
            raise ValueError('Missing provenance or changed rubric')
        provenance.append(dict(path=str(path),description=book['provenance']))
        for entry in book['entries']:
            h,t,text=entry['answer_id'],entry['task'],entry['text']
            if t not in tasks or h!=q.answer_id(t,text) or h in result or not entry['rationale'].strip():
                raise ValueError(f'Invalid or duplicate review {h}')
            d={k:entry[k] for k in AXES}
            if any(d[k] not in valid for k,valid in q.AXES.items()):
                raise ValueError(f'Invalid axis value {h}')
            form=q.mechanical(t,text)['format']
            if (t!='fruits' and d['format']!=form) or (t=='fruits' and d['format']=='无要求'):
                raise ValueError(f'Incorrect format grade {h}')
            result[h]=dict(**d,rationale=entry['rationale'],review_file=str(path))
    return result,provenance


def judge(task,text,book):
    h=q.answer_id(task,text)
    m=q.mechanical(task,text)
    if h in book:
        decision=book[h]
    elif task=='choice' and text.strip() in ('大','大。','小','小。'):
        decision=dict(correctness='符合',external='无',clarification='无需',relevance='切题',format='遵守',
                      rationale='仅选允许的一个选项。',review_file='一字规则')
    else:
        decision={k:'复核' for k in AXES}
        decision.update(format=m['format'],rationale='新回答，须按原始意图审阅全文。',review_file=None)
    axes={k:decision[k] for k in AXES}
    return dict(answer_id=h,task=task,text=text,chars=m['chars'],sentences=m['sentences'],
                status=q.conclusion(task,axes),pending='复核' in axes.values() or task=='mixed',**decision)


def audio(ev):
    if ev.get('digital_zero'):
        return '全零'
    if ev['wav_status']!='ok':
        return '录音异常'
    if ev['status']=='absent':
        return '未回读'
    if ev['status']!='verified':
        return '回读证据异常'
    if not rb.norm(ev['heard']):
        return '空转写'
    if ev['excluded'] or ev.get('quiet') or set(ev['risks']) & {'non_eos','empty_chunk','check_asr_provenance'}:
        return '回读待核'
    edits=(ev.get('reply_score') or {}).get('edits')
    return '回读待核' if edits is None else '归一化一致' if edits==0 else '有差异'


def evaluate(label,rule,events,book):
    for ev in events:
        ev['grading']=judge(rule['task'],ev['reply'],book) if q.compact(ev['reply']) else None
        ev['audio']=audio(ev)
        evlog.annotate(ev)
        a=ev['asr']
        ev['input_diff']=evlog.changes(rule['ref'],''.join(a))
        ev['asr_status']=('缺失或多条' if len(a)!=1 else '一致' if score.norm(a[0])==score.norm(rule['ref']) else '有差异')
        # Output synthesis/playout defects remain in audio evidence. Only input/session
        # failures invalidate text attribution. Keep the rejected reply for diagnosis.
        ev['reject']=list(dict.fromkeys(ev['excluded']+ev['identity']+[v for v in ev['failures'] if v in
             ('missing_or_multiple_asr','early_endpoint','pre_end_output','thinking_before_last_active_input')]))
    status='缺测'
    if len(events)>1:
        status='重复待核'
    elif events:
        e=events[0]
        status='无有效回答' if not e['grading'] else '来源异常' if e['reject'] else '可审计'
    return dict(label=label,id=rule['id'],task=rule['task'],reference=rule['ref'],state=status,
                received=len(events),candidates=events,final=events[0]['grading']['status'] if status=='可审计' else None)


def counts(rows):
    valid=[x['candidates'][0] for x in rows if x['final']]
    all_events=[e for x in rows for e in x['candidates']]
    def hist(iterable):
        return dict(Counter(iterable)) or None
    return dict(timing=evlog.timing(valid),planned=len(rows),received=len(all_events),states=hist(x['state'] for x in rows),
                valid=len(valid),conclusions=hist(e['grading']['status'] for e in valid),
                axes={k:hist(e['grading'][k] for e in valid) for k in AXES},
                input_asr=hist(e['asr_status'] for e in valid),audio=hist(e['audio'] for e in all_events),
                verified=sum(e['status']=='verified' for e in all_events) if any(e['status']!='absent' for e in all_events) else None,
                pending=sum(e['grading']['pending'] for e in valid) if valid else None)


def collect(paths,readbacks=(),reviews=(DEFAULT,),catalog=ROOT/'catalog.json',adjudications=(),tails=None):
    rules,records,meta=load(paths,readbacks,catalog,tails)
    book,provenance=reviewers(reviews,meta['sha256'])
    extra,notes=reviewers(adjudications,meta['sha256'])
    for h in extra.keys() & book.keys():
        if '复核' not in [book[h][a] for a in AXES]:
            raise ValueError(f'Resolved review conflict {h}')
    book.update(extra)
    provenance.extend(notes)
    groups={k:[evaluate(k,rule,records[k,key],book) for key,rule in rules.items()] for k,_ in paths}
    matched=[]
    if len(groups)>1:
        for group in zip(*groups.values()):
            if all(r['final'] for r in group):
                signatures={tuple(r['candidates'][0][k] for k in ('sha256','eos','history_sha256')) for r in group}
                if len(signatures)==1:
                    matched.append(group[0]['id'])
    rows=[r for group in groups.values() for r in group]
    queue={}
    for r in rows:
        for e in r['candidates']:
            g=e['grading']
            if not g or not g['pending']:
                continue
            item={k:g[k] for k in ('answer_id','task','text')}
            item.update({k:'' for k in AXES},format=q.mechanical(g['task'],g['text'])['format'],rationale='')
            item['rubric']=[v for v in rules.values() if v['task']==g['task']]
            queue[g['answer_id']]=item
    return dict(version=q.VERSION,rubric_sha256=RUBRIC_SHA,reference_hash=q.REF_DIGEST,policy=q.POLICY,
                rubric=rules,axes=q.AXES,provenance=provenance,rows=rows,summary={k:counts(v) for k,v in groups.items()},
                matched_ids=matched,matched={k:counts([r for r in v if r['id'] in matched]) for k,v in groups.items()} if len(groups)>1 else None,
                queue=dict(version=q.VERSION,rubric_sha256=RUBRIC_SHA,provenance='',policy=q.POLICY,axes=q.AXES,entries=[queue[k] for k in sorted(queue)]),**meta)


def flatten(row):
    e=row['candidates'][0] if row['received']==1 else {}
    return {**row,**{k:e.get(k) for k in ('asr','asr_status','reply','source','wav','readback','heard','audio','reject',
                 'risks','diagnostics','input_diff','output_diff','cuts','readback_notes','performance','failures',*evlog.TIMES,'sha256','history_sha256','eos','pcm_sha256')},**(e.get('grading') or {})}


def markdown(report):
    lines=['# 常规语音回答初判','',f"评分规则 {q.VERSION}，按每组 25 条原始输入列示。",'']
    def row(*values):
        lines.append('| '+' | '.join(vr.fmt(v) for v in values)+' |')
    def table(*keys):
        row(*keys)
        row(*(['---']*len(keys)))
    def hist(h):
        return '、'.join(f'{k} {v}' for k,v in h.items()) if h else None
    lines.extend('- '+p for p in report['policy'])
    lines.extend('- '+p['description'] for p in report['provenance'])
    lines+=['','## 分母与初判','','各轴及综合判定均按可审计答复统计，含待复核项。音频分布按全部实收记录统计。横线表示缺测或不适用。','']
    table('组','计划','实收','样本状态','综合初判','需复核文本数','输入识别','输出回读')
    for k,v in report['summary'].items():
        row(k,v['planned'],v['received'],hist(v['states']),hist(v['conclusions']),v['pending'],hist(v['input_asr']),hist(v['audio']))
    lines+=['']
    table('组','可审计','正确性','外部能力','澄清','相关性','形式')
    for k,v in report['summary'].items():
        row(k,v['valid'],*[hist(v['axes'][a]) for a in AXES])
    if report['matched']:
        lines+=['','所有组按相同 ID、输入哈希、EOS 和历史取可审计交集。覆盖不同时仅对照交集，不据此推断版本总体优劣。','',
                '交集条目为 '+('、'.join(report['matched_ids']) or '空')+'。','']
        table('组','交集数','综合初判','外部能力','澄清','相关性','形式')
        for k,v in report['matched'].items():
            row(k,v['valid'],hist(v['conclusions']),*[hist(v['axes'][a]) for a in AXES[1:]])
    lines+=['','## 固定评分表','']
    table('ID','原始输入','任务','满足条件','反例与风险','澄清要求','形式要求')
    for rule in report['rubric'].values():
        row(*(rule[k] for k in ('id','ref','task','goal','risk','clarify','format')))
    lines+=['','## 逐条证据','','来源异常、重复和无有效回答行保留诊断及原文，综合初判留空。输入识别比较使用归一化文本。字数按去标点和空白计。','']
    table('组','ID','原始输入','状态','输入识别','回复原文','正确性','外部能力','澄清','相关性','形式','字 / 句','综合初判','依据','回读','回读原文','异常和提示','证据')
    for x in report['rows']:
        if not x['received']:
            row(x['label'],x['id'],x['reference'],x['state'],*([None]*14))
        for e in x['candidates']:
            g=e['grading'] or {}
            links=[f"[源行]({e['source']})"]
            if e['merge_source']:links.append(f"[合并]({e['merge_source']})")
            if e.get('wav'):links.append(f"[录音]({e['wav']})")
            links.extend(f'[回读]({u})' for u in e['readback'])
            notes=e['reject']+e['failures']+e['diagnostics']+e['risks']+e['flags']
            if e.get('quiet'): notes.append('低能量')
            row(x['label'],x['id'],x['reference'],x['state'],e['asr_status']+' '+' ／ '.join(e['asr']),e['reply'],
                *[g.get(k) for k in AXES],f"{g['chars']} / {g['sentences']}" if g else None,x['final'],g.get('rationale'),
                e['audio'],e.get('heard'),'、'.join(dict.fromkeys(notes)) or None,' '.join(links))
    evlog.timing_table(lines,report,row,table)
    return '\n'.join(lines)+'\n'


def write(out,report):
    out.mkdir(parents=True,exist_ok=False)
    for name,obj in [('audit.json',report),('queue.json',report['queue'])]:
        (out/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')
    (out/'audit.md').write_text(markdown(report))
    fields='label id task reference state received asr asr_status reply correctness external clarification relevance format chars sentences final rationale pending answer_id review_file audio heard reject risks diagnostics input_diff output_diff readback_notes cuts performance failures source wav readback sha256 history_sha256 eos pcm_sha256 candidates'.split()+evlog.TIMES
    score.save_csv(out/'rows.csv',[flatten(r) for r in report['rows']],fields)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('runs',nargs='+',type=assess.named_run,metavar='[LABEL=]PREFIX')
    p.add_argument('--readback',action='append',type=Path,default=[])
    p.add_argument('--reviews',action='append',type=Path)
    p.add_argument('--adjudications',action='append',type=Path,default=[])
    p.add_argument('--tails',type=Path,help='Optional semProbe tails.json')
    p.add_argument('--out',required=True,type=Path)
    args=p.parse_args()
    report=collect(args.runs,args.readback,args.reviews or [DEFAULT],adjudications=args.adjudications,tails=args.tails)
    write(args.out,report)
    for k,s in report['summary'].items():
        print(k,{key:value for key,value in s.items() if key!='timing'})
    print('共同可审计',report['matched_ids'],'去重待审',len(report['queue']['entries']))


if __name__=='__main__':
    main()
