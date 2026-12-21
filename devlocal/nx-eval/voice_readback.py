#!/usr/bin/env python3
"""Offline verification of voice output WAVs and optional readback/readback.py evidence.

python3 -B voice_readback.py --out reports/check J=runs/devJ B=runs/refB-common D=runs/devD
python3 -B voice_readback.py --out reports/check2 --readback runs/RB B=runs/refB J=runs/refJ

Repeat --readback for different source runs. Supply a fresh output directory.
No ASR requests, playback, model loading or device access.
"""
import argparse
from collections import Counter, defaultdict
import io
import json
from pathlib import Path
import re
import wave

import numpy as np
import assess
import voice_report as vr
from readback import readback as rb, score

ROOT=Path(__file__).resolve().parent
FLAGS=('missing_sentences','dropped_spans','repeated_sentences','repeated_phrases')


def uri(p,line=None):
    return p.resolve().as_uri()+(f'#L{line}' if line else '')


def inspect_wav(path,item):
    """Compute the same chunks as the collector without calling its ASR function."""
    if not path.is_file():
        return dict(wav_status='missing' if item['reported_audio'] else 'no_output')
    data=path.read_bytes()
    out=dict(wav=uri(path),wav_sha256=assess.sha(data))
    try:
        with wave.open(io.BytesIO(data),'rb') as w:
            if w.getparams()[:3]!=(1,2,rb.SR):
                raise ValueError('expected 24 kHz mono PCM16')
            pcm=w.readframes(w.getnframes())
            if len(pcm)!=2*w.getnframes() or not pcm:
                raise ValueError('empty or truncated audio')
        if item['expected_bytes'] not in (len(pcm),None):
            raise ValueError('timeline length mismatch')
    except (wave.Error,EOFError,ValueError) as e:
        return dict(out,wav_status='invalid',wav_error=repr(e))
    x=np.frombuffer(pcm,'<i2')
    # Include a final partial frame, using its actual length for RMS.
    starts=np.arange(0,len(x),rb.FRAME)
    power=np.add.reduceat((x.astype(float)/32768)**2,starts)/np.diff(np.r_[starts,len(x)])
    chunks=[]
    for a,b,why in rb.spans(x):
        part=rb.resample(x[a:b])
        chunks.append(dict(start_sample=a,end_sample=b,cut=why,samples_16k=len(part)//2,
                           asr_input_sha256=assess.sha(part)))
    return dict(out,wav_status='ok',pcm_sha256=assess.sha(pcm),seconds=len(x)/rb.SR,
                digital_zero=not bool(x.any()),quiet=bool(np.max(power)<=.01**2),
                peak_rms=float(np.sqrt(np.max(power))),chunks=chunks)


def index_evidence(inputs,hashes):
    index=defaultdict(list)
    files=[]
    for folder in inputs:
        path=folder if folder.is_file() else folder/'readback.jsonl'
        summary=path.with_name(path.stem+'_summary.json')
        hashes[str(path)]=assess.sha(path.read_bytes())
        info=dict(file=uri(path),voice_rows=0,other_rows=0)
        if summary.is_file():
            hashes[str(summary)]=assess.sha(summary.read_bytes())
            meta=json.loads(summary.read_text())
            info.update(summary=uri(summary),model=meta.get('asr_model_dir'),script=meta.get('script_sha256'),
                        dry_run=meta.get('dry_run'),script_match=meta.get('script_sha256')==hashes[rb.__file__])
        for p in ('sha.json','invocation.json','env.json'):
            q=path.parent/p
            if q.is_file():
                hashes[str(q)]=assess.sha(q.read_bytes())
        files.append(info)
        for i,line in enumerate(path.read_text().splitlines(),1):
            if not line.strip():
                continue
            v=json.loads(line)
            if v.get('kind')!='voice':
                info['other_rows']+=1
                continue
            info['voice_rows']+=1
            key=(Path(v['run']).name,v['tag'])
            index[key].append((uri(path,i),v,info))
    return index,files


def verify(row,item,matches):
    row.update(readback=[u for u,_,_ in matches],scored=False)
    if not matches:
        return 'absent'
    if len(matches)!=1:
        return 'duplicate'
    link,v,info=matches[0]
    row.update(reported_status=v.get('status'),readback_error=v.get('error'),model=info.get('model'))
    if v.get('status')!='ok':
        return 'dry_run' if v.get('status')=='dry_run' else 'failed'
    if info.get('dry_run') or row['wav_status']!='ok':
        return 'unverifiable'
    # A line can come from the original shard or from the checked merge.
    expected_line=row['merge_line'] if Path(v['run']).name==row['merge'] else item['line']
    if v.get('line')!=expected_line or any(item.get(k)!=v.get(k) for k in
            ('ref','group','expected_bytes','epochs','clause_text','excluded','failed_clauses')):
        return 'identity_mismatch'
    if v.get('pcm_sha256')!=row['pcm_sha256']:
        return 'pcm_mismatch'
    chunks=v.get('chunks') or []
    if len(chunks)!=len(row['chunks']) or any(not isinstance(b,dict) or
            any(b.get(k)!=val for k,val in a.items()) or not isinstance(b.get('text'),str)
            for a,b in zip(row['chunks'],chunks)):
        return 'chunks_mismatch'
    heard=''.join(c['text'] for c in chunks)
    scores=rb.score(item['ref'],heard)
    if heard!=v.get('heard') or scores!=v.get('score'):
        return 'score_mismatch'
    row.update(heard=heard,reply_score=scores,clause_score=rb.score(item['clause_text'],heard),
               readback_chunks=chunks,scored=bool(scores and not row['excluded']))
    if any(c.get('stopped_reason')!='eos' for c in chunks):
        row['risks'].append('non_eos')
    if any(not rb.norm(c['text']) for c in chunks):
        row['risks'].append('empty_chunk')
    if not info.get('script_match') or not info.get('model'):
        row['risks'].append('check_asr_provenance')
    if scores:
        row['flags']=[k for k in FLAGS if scores[k]]
    return 'verified'


def audit_row(r,item,batch,index,events):
    src=Path(r['source_path'])
    tag=r['tag']
    merge=Path(batch['path']).name if r.get('shard') else None
    out={k:r.get(k) for k in ('label','batch','id','tag','group','eos','warmup','performance','failures','flags',
                             'sha256','source_voice_sha256','source_line','retries','tail_cuts')}
    out['source_flags']=out.pop('flags')
    out.update(source=uri(src/'voice.jsonl',r['source_line']),run=src.name,merge=merge,merge_line=r['line'],
               merge_source=uri(Path(batch['path'])/'voice.jsonl',r['line']) if merge else None,
               reply=item['ref'],clause_text=item['clause_text'],failed_clauses=item['failed_clauses'],
               clause_vs_reply=rb.score(item['ref'],item['clause_text']),flags=[],risks=[])
    excluded=item['excluded']+r['identity_problems']+[k for k in r['failures'] if k in
        ('multi_epoch','compromised','unexpected_barge','pre_end_buffer_limit','missing_or_multiple_reply')]
    out['excluded']=list(dict.fromkeys(excluded))
    if not tag or Path(tag).name!=tag or (src/(tag+'.wav')).resolve().parent!=src.resolve():
        out['wav_status']='unsafe_tag_or_path'
    else:
        out.update(inspect_wav(src/(tag+'.wav'),item))
    if r.get('pcm_sha256') and out.get('pcm_sha256')!=r['pcm_sha256']:
        raise ValueError(f'{src}/{tag}: PCM changed during audit')
    risks=out['risks']
    out['clauses']=[e for _,e in events if e['type']=='tts_clause']
    if out['clauses'] and out.get('seconds') is not None:
        durations=[c.get('audio_ms') for c in out['clauses']]
        out['clause_total_matches']=all(score.numeric(t) for t in durations) and abs(sum(durations)-out['seconds']*1000)<.1
        if not out['clause_total_matches']:
            risks.append('check_clause_durations')
    if not rb.norm(item['clause_text']):
        risks.append('missing_clause_text')
    elif rb.norm(item['ref'])!=rb.norm(item['clause_text']):
        risks.append('clause_reply_diff')
    if '�' in item['ref']+item['clause_text']:
        risks.append('replacement_character')
    if re.search(r'[A-Za-z0-9]',item['ref']):
        risks.append('letters_or_numbers')
    if len(rb.norm(item['ref']))<4:
        risks.append('short_reply')
    if r['tail_cuts']:
        risks.append('tail_cut')
    if item['failed_clauses']:
        risks.append('failed_clause')
    if len(out.get('chunks',[]))>1:
        risks.append('split')
    if any(c['cut']=='low_energy_fallback' for c in out.get('chunks',[])):
        risks.append('low_energy_fallback')
    matches=index.pop((src.name,tag),[])
    if merge:
        matches+=index.pop((merge,tag),[])
    out['status']=verify(out,item,matches)
    return out


def stats(rows):
    wav=[r for r in rows if r['wav_status']=='ok']
    scored=[r for r in rows if r['scored']]
    counts=Counter(r['status'] for r in rows)
    out=dict(expected=len(rows),excluded=sum(bool(r['excluded']) for r in rows),
             excluded_reasons=dict(Counter(k for r in rows for k in r['excluded'])),
             wav_status=dict(Counter(r['wav_status'] for r in rows)),wav=len(wav),
             unique_pcm=len({r['pcm_sha256'] for r in wav}),
             digital_zero=sum(r['digital_zero'] for r in wav) if wav else None,
             quiet=sum(r['quiet'] for r in wav) if wav else None,
             chunks=sum(len(r['chunks']) for r in wav),
             risks=dict(Counter(k for r in rows for k in r['risks'])),statuses=dict(counts),
             supplied=len(rows)-counts['absent'],verified=counts['verified'],scored=len(scored),
             unique_scored_pcm=len({r['pcm_sha256'] for r in scored}))
    for key in ('reply_score','clause_score'):
        scores=[r[key] for r in scored if r.get(key)]
        chars=sum(s['ref_chars'] for s in scores)
        errors=sum(s['edits'] for s in scores)
        out[key]=dict(n=len(scores),ref_chars=chars,edits=errors if chars else None,cer=errors/chars if chars else None,
                      exact=sum(s['edits']==0 for s in scores) if chars else None,
                      empty=sum(not s['hyp_chars'] for s in scores) if chars else None,
                      flags={k:sum(bool(s[k]) for s in scores) if chars else None for k in FLAGS})
    return out


def collect(paths,inputs,catalog=ROOT/'catalog.json'):
    summary,tables=vr.collect(paths,catalog,None,0,0)
    hashes=summary['sha256']
    for script in (__file__,rb.__file__):
        hashes[script]=assess.sha(Path(script).read_bytes())
    index,files=index_evidence(inputs,hashes)
    rows=[]
    cache={}
    seen={}
    for r in tables['rows']:
        if r['interrupt']:
            continue
        src=Path(r['source_path'])
        if seen.setdefault(src.name,src.resolve())!=src.resolve():
            raise ValueError(f'Ambiguous run name {src.name}')
        if src not in cache:
            # rb.voice_items uses the nonblank ordinal, score uses the file line.
            lines=[(n,json.loads(s).get('events',[])) for n,s in enumerate((src/'voice.jsonl').read_text().splitlines(),1) if s.strip()]
            cache[src]={}
            for item in rb.voice_items(src):
                line,events=lines[item['line']-1]
                cache[src][line]=(item,events)
        batch=summary['runs'][r['label']][r['batch']]
        item,events=cache[src][r['source_line']]
        rows.append(audit_row(r,item,batch,index,events))
    batches=[]
    for label,parts in summary['runs'].items():
        for key,b in parts.items():
            if b['kind']!='voice':
                continue
            selected=[r for r in rows if r['label']==label and r['batch']==key]
            batches.append(dict(label=label,batch=key,path=b['path'],ignored=b['ignored'],state=b['state'],
                                planned=b['planned'],received=b['received'],missing=b['missing'],extra=b['extra'],
                                interrupt=b['received']-len(selected) if b['received'] is not None else None,
                                stats=stats(selected) if b['received'] is not None else None,
                                setup=stats([r for r in selected if r['warmup']]) if selected else None,
                                non_setup=stats([r for r in selected if not r['warmup']]) if selected else None,
                                groups={g:stats([r for r in selected if r['group']==g])
                                        for g in sorted({r['group'] for r in selected})}))
    if any(assess.sha(Path(p).read_bytes())!=h for p,h in hashes.items()):
        raise ValueError('An input changed during analysis')
    return dict(sha256=hashes,readbacks=files,unmatched=[u for values in index.values() for u,_,_ in values],
                batches=batches,total=stats(rows) if rows else None,rows=rows)


def markdown(report):
    lines=['# 整机输出语音回读核验','',
           '按实收普通轮核验，含多轮准备和异常轮。插话单列。横线表示没有数据或不适用。',
           '核验对象为网关接收的拼接 PCM，无法反映扬声器、网页排队、网络断流和真实听感。','',
           '|批次|计划|实收|插话|应查|WAV 有效|全零|低能量|源排除|有回读记录|通过校验|计分|',
           '|---|---|---|---|---|---|---|---|---|---|---|---|']
    def table_row(fields):
        lines.append('| '+' | '.join(vr.fmt(k) for k in fields)+' |')
    def name(b):
        return b['label']+' · '+b['batch']
    for b in report['batches']:
        s=b['stats'] or {}
        table_row([name(b)+' · '+b['state'],b['planned'],b['received'],b['interrupt']]+[
            s.get(k) for k in ('expected','wav','digital_zero','quiet','excluded','supplied','verified','scored')])
    lines+=['','全零指所有 PCM 样本均为零。低能量含全零，要求每个 10 ms 窗 RMS ≤ 0.01，末窗按实际长度计算。分母均为有效 WAV。缺失、损坏和空文件另列。',
            '核验逐条比对来源、回复、分句、PCM、切片边界及重采样哈希，再按切片转写重算分数。源端排除与录音异常可能重合。','',
            '## 回读差异','',
            '|批次|计分|唯一 PCM|编辑数/参考字|CER|空转写|疑漏句|疑漏段|疑复句|疑复段|分句 CER|',
            '|---|---|---|---|---|---|---|---|---|---|---|']
    def percent(v):
        return f'{v:.2%}' if v is not None else None
    for b in report['batches']:
        s=b['stats']
        if not s or not s['expected']:
            continue
        m=s['reply_score']
        table_row([name(b),s['scored'],s['unique_scored_pcm'],vr.ratio(m['edits'],m['ref_chars']),
                   percent(m['cer']),m['empty'],*m['flags'].values(),percent(s['clause_score']['cer'])])
    lines+=['','以最终回复为参考，分句 CER 改用 TTS 分句拼接文本。按 NFKC、大小写折叠、去标点及空白后的总编辑数除以总参考字符。',
            '疑漏句为句内至少 80% 的字对齐为删除，疑漏段为连续删除至少 4 字。疑复句为整句出现次数增加，疑复段为额外连续重复至少 4 字的短语。均按命中轮计，分母为计分轮，类别可重叠。',
            '空转写与全零须分开核实。ASR 错漏、同音字、数字和英文读法、短回复、分片边界及非 EOS 结束均可能误判。回读无法独立证明合成错误。相同 PCM 可能跨轮复用，不能视作独立样本。',
            '回复内容因运行而异，直接对比整机回读 CER 受文本差异影响。源采集仅记录时间线长度，无法排除回读前发生等长替换。','',
            '## 疑似漏读、重复与尾裁','',
            '|批次|输入|依据|分句尾裁记录|回读文本|',
            '|---|---|---|---|---|']
    for r in report['rows']:
        if not (r['flags'] or r['tail_cuts']):
            continue
        evidence=[]
        for k in r['flags']:
            for hit in r['reply_score'][k]:
                text=hit if isinstance(hit,str) else hit.get('sentence',hit.get('text'))
                evidence.append(k+' '+text)
        cuts=[f"#{c.get('clause_idx')} {c.get('audio_ms')} ms {c.get('text')}" for c in r['clauses'] if c.get('tail_cut')]
        table_row([name(r),r['id'],'、'.join(evidence) or None,'、'.join(cuts) or None,r.get('heard')])
    lines+=['','尾裁来自合成事件，未回读或回读未命中缺失时不能单凭此项断定漏读。此表保留源排除轮的诊断，计分范围以逐条证据为准。','',
            '## 逐条证据','',
            '|批次|输入|录音|原始记录|回读|核验|源排除|疑点与风险|',
            '|---|---|---|---|---|---|---|---|']
    for r in report['rows']:
        wav=f"[WAV]({r['wav']})" if r.get('wav') else r['wav_status']
        links=' '.join(f'[回读]({u})' for u in r['readback']) or None
        issues=r['flags']+r['risks']+(['全零'] if r.get('digital_zero') else ['低能量'] if r.get('quiet') else [])
        if r['wav_status']!='ok':
            issues.append(r['wav_status'])
        table_row([name(r),r['id'],wav,f"[第 {r['source_line']} 行]({r['source']})",links,r['status'],
                   '、'.join(r['excluded']) or None,'、'.join(issues) or None])
    lines+=['',f"未配对的整机回读记录共 {len(report['unmatched'])} 条。固定文本回读未计入。",
            '回读状态 absent 表示未提供，verified 表示录音与回读证据匹配，仍须排除源异常。其余状态不进入计分。',
            '完整回复、转写、缺失和重复片段、模型路径、切片哈希及排除原因保存在同目录的 JSON 和 CSV 中。','']
    return '\n'.join(lines)


def write(out,report):
    data=json.dumps(report,ensure_ascii=False,allow_nan=False,indent=2)
    rendered=markdown(report)
    out.mkdir(parents=True,exist_ok=False)
    (out/'summary.json').write_text(data+'\n')
    (out/'readback.md').write_text(rendered)
    fields=list(dict.fromkeys(k for r in report['rows'] for k in r)) or ['label','batch','id']
    score.save_csv(out/'rows.csv',report['rows'],fields)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('runs',nargs='+',type=assess.named_run,metavar='[LABEL=]PREFIX')
    p.add_argument('--readback',action='append',type=Path,default=[])
    p.add_argument('--catalog',type=Path,default=ROOT/'catalog.json')
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    report=collect(args.runs,args.readback,args.catalog)
    write(args.out,report)
    for b in report['batches']:
        s=b['stats'] or {}
        print(b['label'],b['batch'],b['state'],'应查',s.get('expected'),'WAV',s.get('wav'),'计分',s.get('scored'),s.get('statuses'))


if __name__=='__main__':
    main()
