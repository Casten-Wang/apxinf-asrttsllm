#!/usr/bin/env python3
"""Offline R28/E28 pilot. Verify both archives and optionally the associated readback."""
import argparse
from collections import defaultdict
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import statistics
import sys
import wave
import unicodedata
import numpy as np

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
from tts.continuity27 import audit as evidence
from tts.continuity27.audit import sha, need, path, load_record, records, FAIL
from readback.readback import norm, alignment, spans, resample
import matched
import playout

IDS='w00_weather w03_fruits n02_short_command n03_math_question w01_greet w06_long_input w_2s p04_long_pause600'.split()
CMD='voice.py '+' '.join(IDS)
MATH=IDS[3]
GREET=IDS[4]
NOTICE='链接请看屏幕'
ANSWER='等于五百七十九。'
URL=re.compile(r'https?://[a-z0-9_\[][a-z0-9._~:/?#\[\]@!$&\'()*+,;=%-]*',re.I|re.ASCII)
RB='rbEdge28'
ARMS=('R28','E28')
SECOND='CLAUSE_SECOND_SOFT_MIN_CHARS'


@contextmanager
def root_cwd():
    # matched.admit and matched.identity resolve paths relative to the repository.
    cwd=Path.cwd()
    try:
        os.chdir(ROOT)
        yield
    finally:
        os.chdir(cwd)


def readback_archive():
    data=defaultdict(list)
    f=path(evidence.RUNS,RB)
    state={'status':'missing'}
    if not f.exists():
        return state,data
    try:
        inv=load_record(path(f,'invocation.json').read_bytes())
        need((inv['arm'],inv['parts'],inv['commands'])==('B','asr',['readback/readback.py --voice runs/fitR28 --voice runs/fitE28']),'readback_command')
        summary=load_record(path(f,'readback_summary.json').read_bytes())
        need(summary['dry_run'] is False and summary['script_sha256']==sha((ROOT/'readback/readback.py').read_bytes()),'readback_version')
        p=path(f,'readback.jsonl')
        rows=records(p)
        for i,r in enumerate(rows,1):
            data[r['run'],r['tag']].append((i,r))
        state.update(status='loaded',count=len(rows),sha256=sha(p.read_bytes()))
    except FAIL as exc:
        state.update(status='unavailable',reason=str(exc))
        data.clear()
    return state,data


def verify_readback(folder,row,index):
    run='runs/'+folder.name
    candidates=index.get((run,row['tag']),[])
    if not candidates:
        return {'status':'missing'}
    if len(candidates)!=1:
        return {'status':'duplicate'}
    line,r=candidates[0]
    try:
        expected=dict(kind='voice',run=run,tag=row['tag'],line=row['line'],group='base',
            file=run+'/'+row['tag']+'.wav',excluded=[],ref=row['reply'],clause_text=row['spoken'],
            pcm_sha256=row['pcm_sha256'],expected_bytes=row['pcm_bytes'],reported_audio=True,
            epochs=[row['epoch']],failed_clauses=[c['index'] for c in row['clauses'] if c['failed']],status='ok')
        for k,v in expected.items():
            need(r.get(k)==v,'readback_'+k)
        with wave.open(str(path(folder,row['tag']+'.wav')),'rb') as w:
            pcm=w.readframes(w.getnframes())
        need(sha(pcm)==row['pcm_sha256'],'changed_wav')
        x=np.frombuffer(pcm,'<i2')
        pieces=list(spans(x))
        need(len(pieces)==len(r['chunks']) and pieces,'chunk_count')
        for (a,b,why),c in zip(pieces,r['chunks']):
            need((c['start_sample'],c['end_sample'],c['cut'])==(a,b,why),'chunk_span')
            need(c['stopped_reason']=='eos' and c['engine'].startswith('qwen3-asr') and isinstance(c['text'],str),'decode')
            sound=resample(x[a:b])
            need(c['samples_16k']*2==len(sound) and sha(sound)==c['asr_input_sha256'],'chunk_audio')
        heard=''.join(c['text'] for c in r['chunks'])
        need(heard==r['heard'],'heard')
        ref=norm(row['spoken'])
        ops=alignment(ref,norm(heard))
        return dict(status='matched',line=line,heard=heard,spoken_chars=len(ref),edits=sum(o!='=' for o in ops),
                    web_edits=sum(o!='=' for o in alignment(norm(row['reply']),norm(heard))))
    except FAIL as exc:
        return dict(status='rejected',line=line,reason=str(exc))


def target(row):
    math=row['id']==MATH
    urls=URL.findall(row['reply'])
    if not math and not urls and row['id']!=GREET and NOTICE not in row['spoken']:
        return None
    source=row['source']
    if math:
        web=row['reply']==ANSWER and row['ui_match']
        local=(source.get('llm_generated') is False and source.get('tool_executed') is False
               and source.get('reply_source')=='local_calculation' and source.get('calculation_op')=='add')
        speak=row['spoken']==ANSWER
        focus=row['clauses']
    else:
        web=bool(urls) and row['ui_match'] and NOTICE not in row['reply']
        local=None
        speak=(bool(urls) and row['spoken'].count(NOTICE)==len(urls) and
               norm(URL.sub(NOTICE,row['reply']))==norm(row['spoken']))
        focus=[c for c in row['clauses'] if NOTICE in c['text']]
    output=bool(focus) and all(not c['failed'] and not c['tail_cut'] and c['active_ms']>0 for c in focus)
    rb=row['rb']
    heard=norm(rb['heard']) if rb['status']=='matched' else None
    result='无准入回读'
    if heard is not None:
        if math:
            # Preserve internal numeric punctuation. A decimal, range or sign is a different answer.
            heard=re.sub(r'\s+','',unicodedata.normalize('NFKC',rb['heard'])).strip('。.!！?？，,、')
            result=('全句吻合' if heard in ('等于五百七十九','等于579') else
                    '仅数值吻合' if heard in ('五百七十九','579') else '回读未吻合')
        else:
            result='提示吻合' if urls and heard.count(NOTICE)==len(urls) else '回读未吻合'
    if not math and not urls and NOTICE not in row['spoken']:
        verdict='未生成链接，未验证'
    elif not (web and speak and output and local is not False):
        verdict='文本、路由或输出异常'
    elif any(c['active_ms']<100 for c in focus):
        verdict='活动过短，需听检'
    elif heard is None:
        verdict='发音待核'
    elif result in ('全句吻合','提示吻合'):
        verdict='回读支持完整'
    else:
        verdict='需听检'
    return dict(kind='算术' if math else '链接',web=web,local_calc=local,spoken_match=speak,urls=urls,
                output=output,focus=[c['order'] for c in focus],readback=result,verdict=verdict)


def inspect(folder,raw,line,index):
    row=evidence.inspect(folder,raw,line,{})
    del row['readback']
    need(len(raw['asr'])==1 and raw['asr'][0] and row['timing'],'missing_asr_or_timing')
    need(raw['pcm_ms']==raw['timeline'][0][0],'first_packet')
    epoch=raw['metrics']['epoch']
    deltas=[e for _,e in raw['events'] if e['type']=='llm_delta']
    need(all(e['epoch']==epoch for e in deltas),'delta_epoch')
    cs=row['clauses']
    ui=''.join(e['delta'] for e in deltas).strip()
    source={k:raw['metrics'][k] for k in ('llm_generated','reply_source','tool_executed','calculation_op') if k in raw['metrics']}
    need(all(e.get(k)==v for e in deltas+[raw['events'][-2][1]] for k,v in source.items()),'source_mismatch')
    tm=row['timing']
    row.update(epoch=epoch,source=source,ui=ui,ui_match=ui==row['reply'],spoken=''.join(c['text']for c in cs),
               pcm_ms=raw['pcm_ms'],voice_ms=tm['web_voice_ms'],final_ms=raw['final_ms'],
               end_ms=playout.schedule(raw['timeline'],20)[2],gap_ms=tm['underrun_ms'],audio_ms=tm['audio_ms'],
               later_gap_ms=sum(c['boundary_ms'] for c in cs[2:]),inside_gap_ms=sum(c['inside_ms'] for c in cs),
               second_packet_ms=None,second_wait_ms=None,second_gap_ms=None,second_reserve_ms=None,
               attempts=sum(c['attempts']for c in cs),retries=sum(c['attempts']-1 for c in cs),
               retry_clauses=sum(c['attempts']>1 for c in cs),tail=sum(c['tail_cut']for c in cs),
               failed=sum(c['failed']for c in cs),short=sum(c['active_ms']<100 for c in cs))
    if len(cs)>1 and cs[1]['first_packet'] is not None:
        edge=tm['edges'][0]
        packet=raw['timeline'][cs[1]['first_packet']][0]
        need(edge['to']==1 and abs(packet-cs[0]['event_ms']-edge['next_packet_wait_ms'])<.02,'second_edge')
        row.update(second_packet_ms=packet,second_wait_ms=edge['next_packet_wait_ms'],
                   second_gap_ms=cs[1]['boundary_ms'],second_reserve_ms=edge['previous_reserve_ms'])
    need(abs(row['gap_ms']-(row['second_gap_ms'] or 0)-row['later_gap_ms']-row['inside_gap_ms'])<.02,'gap_sum')
    row['rb']=verify_readback(folder,row,index)
    row['target']=target(row)
    return row


def archive(arm,index):
    name='fit'+arm
    out=dict(name=name,arm=arm,rows={},errors=[],identity=None,logs=None)
    folder=path(evidence.RUNS,name)
    if not (folder/'voice.jsonl').is_file():
        out['errors'].append('缺语音归档')
        return out
    try:
        inv=load_record(path(folder,'invocation.json').read_bytes())
        need(inv['commands']==[CMD] and inv['arm']==arm and inv['parts']=='all' and Path(inv['app']).name=='Edge28','invocation')
        p=path(folder,'voice.jsonl')
        raw=records(p)
        out['voice_sha256']=sha(p.read_bytes())
        need(matched.validate_rows(CMD,raw,evidence.CAT)==8,'pilot_rows')
        with root_cwd():
            matched.admit(arm,name,IDS[:5])
            cfg,hashes=matched.identity(folder,arm)
        need(all(cfg.get(k)==v for k,v in load_record((ROOT/(arm+'.json')).read_bytes()).items()),'arm_settings')
        need(cfg.get(SECOND,'0')==('6' if arm=='E28' else '0'),'second_setting')
        root=Path(inv['app']).parents[1]
        need(all(str(root/'apps/Edge28'/f) in hashes for f in ('gateway/session_orchestrator.py','gateway/clause_splitter.py','workers/qwen3_tts_server.py')),'app_fingerprints')
        hashes.pop(str(root/(arm+'.json')))
        cfg.pop(SECOND,None)
        out['identity']=sha(json.dumps([cfg,hashes],sort_keys=True).encode())
        for line,r in enumerate(raw,1):
            try:
                out['rows'][r['id']]=inspect(folder,r,line,index)
            except FAIL as exc:
                out['errors'].append(f"{r['id']} {exc or type(exc).__name__}")
        out['logs']=evidence.logs(folder,list(out['rows'].values()))
        need(out['logs']=='matched','gateway_'+out['logs'])
    except FAIL as exc:
        out['errors'].append(str(exc) or type(exc).__name__)
    return out


FIELDS={'pcm_ms':'首包','voice_ms':'排播首声','second_packet_ms':'第二句首包','second_wait_ms':'上一句完成到次句首包',
        'second_reserve_ms':'上一句余量','second_gap_ms':'首句→次句断流','later_gap_ms':'后续句间断流',
        'inside_gap_ms':'句内断流','gap_ms':'整轮断流','final_ms':'终答','audio_ms':'PCM 长度','end_ms':'排播播完'}


def summarize(pairs):
    stats={}
    for field in FIELDS:
        values=[(a[field],b[field]) for a,b in pairs if a[field] is not None and b[field] is not None]
        if not values:
            continue
        d=[b-a for a,b in values]
        stats[field]=dict(n=len(d),means=[statistics.mean(v)for v in zip(*values)],mean_delta=statistics.mean(d),
                          median_delta=statistics.median(d),lower=sum(x<-.005 for x in d),higher=sum(x>.005 for x in d))
    for key in ['retries','retry_clauses','failed','tail','short','gap_ms','audio_ms']:
        stats[key+'_totals']=[sum(r[key] for r in rows) for rows in zip(*pairs)] if pairs else []
    stats['gap_per_min']=[60000*g/m for g,m in zip(stats['gap_ms_totals'],stats['audio_ms_totals'])]
    stats['clauses']=[sum(len(r['clauses'])for r in rows) for rows in zip(*pairs)]
    stats['second_retries']=[sum(r['clauses'][1]['attempts']-1 for r in rows if len(r['clauses'])>1)for rows in zip(*pairs)]
    stats['readback_paired']=sum(a['rb']['status']==b['rb']['status']=='matched' for a,b in pairs)
    stats['paired_cer']=[]
    for rows in zip(*[(a,b) for a,b in pairs if a['rb']['status']==b['rb']['status']=='matched']):
        total=sum(r['rb']['spoken_chars'] for r in rows)
        stats['paired_cer'].append(sum(r['rb']['edits'] for r in rows)/total if total else None)
    return stats


def compare(left,right,rb):
    pairs={}
    slots=defaultdict(list)
    for key in IDS:
        a,b=[arm['rows'].get(key)for arm in (left,right)]
        if not a or not b or a['input_sha256']!=b['input_sha256']:
            continue
        clean=not (a['interrupted'] or b['interrupted'])
        asr=a['asr']==b['asr']
        reply=a['reply']==b['reply']
        strict=clean and asr and reply and a['ui_match'] and b['ui_match']
        changed=[c['text'] for c in a['clauses']]!=[c['text'] for c in b['clauses']]
        complete=not any(r['failed'] or r['tail'] or r['short'] for r in [a,b])
        pairs[key]=dict(clean=clean,same_asr=asr,same_reply=reply,strict=strict,changed=changed,
                        completed=complete,same_pcm=a['pcm_sha256']==b['pcm_sha256'])
        slots['all'].append((a,b))
        if strict:
            slots['strict'].append((a,b))
            slots['changed' if changed else 'stable'].append((a,b))
            if complete:
                slots['complete'].append((a,b))
    admitted=bool(left['identity'] and left['identity']==right['identity'] and not left['errors'] and not right['errors'] and len(pairs)==8)
    return dict(admitted=admitted,readback=rb,left=left,right=right,pairs=pairs,summaries={k:summarize(v)for k,v in slots.items()})


def ms(v):
    return '—' if v is None else f'{v:.2f}'


def yes(v):
    return '—' if v is None else '是' if v else '否'


def text(s):
    return s.replace('|','\\|').replace('\n',' ').replace('<','&lt;').replace('>','&gt;')


def link(name,file,line,title):
    return f'[{title}]({(evidence.RUNS/name/file).as_uri()}#L{line})'


def direction(d):
    if not d['admitted']:
        return '未通过双方归档与配对核验，暂不下提速结论。'
    s=d['summaries'].get('strict')
    if not s:
        return '没有同输入、同识别、同回复且未早发打断的样本。'
    def change(key):
        if key not in s:
            return '不适用'
        diff=s[key]['mean_delta']
        return ('减少' if diff<0 else '增加')+f'{abs(diff):.2f} ms' if abs(diff)>.005 else '持平'
    delta=s['end_ms']['mean_delta']
    speed='平均更早播完' if delta<-.005 else '平均更晚播完' if delta>.005 else '播完时间持平'
    regular=d['summaries'].get('complete',{})
    if regular.get('end_ms',{}).get('n',0)!=s['end_ms']['n']:
        speed+='，含异常音频，不能据此判断有效提速'
    return (f"严格配对 {s['end_ms']['n']} 轮，E28 {speed}。相对 R28，播完耗时{change('end_ms')}，"
            f"首声{change('voice_ms')}，第二句首包{change('second_packet_ms')}，首句到第二句断流{change('second_gap_ms')}，"
            f"整轮断流{change('gap_ms')}。实际读完程度须另看回读。")


def report(d):
    left,right=d['left'],d['right']
    arms=(left,right)
    pairs=d['pairs']
    n=lambda key:sum(p[key] for p in pairs.values())
    same_identity=(left['identity']==right['identity']) if left['identity'] and right['identity'] else None
    lines=['# 第二句软标点门槛试测','',direction(d),'',
           f"同输入 {len(pairs)}/8，识别相同 {n('same_asr')}，网页终答相同 {n('same_reply')}，严格配对 {n('strict')}。"
           f"两次运行的公共参数和程序指纹匹配情况　{yes(same_identity)}。",
           f"回读归档 {d['readback']['status']} {d['readback'].get('reason','')}",'']
    for a in arms:
        rows=list(a['rows'].values())
        lines.append(f"- {a['name']} 已核 {len(rows)}/8 轮，回读 {sum(r['rb']['status']=='matched' for r in rows)} 轮，网关 {a['logs'] or '未知'}，归档错误 {'、'.join(a['errors']) or '无'}。")
    lines.extend(['','## 算术与链接','',
        '|样本|网页完整|本地算术|目标朗读文本|目标有声且未报失败截尾|同 PCM 回读|判断|',
        '|---|---|---|---|---|---|---|'])
    extra=[]
    for arm in arms:
        for key in [MATH,GREET]+[k for k in IDS if k not in (MATH,GREET)]:
            row=arm['rows'].get(key)
            if not row:
                if key in (MATH,GREET):
                    lines.append(f"|{arm['arm']} {key}|—|—|—|—|—|缺证据|")
                continue
            t=row['target']
            if not t:
                continue
            name=arm['arm']+' '+key
            src=link(arm['name'],'voice.jsonl',row['line'],name)
            rb=row['rb']
            heard=link(RB,'readback.jsonl',rb['line'],t['readback']) if 'line' in rb else t['readback']
            lines.append(f"|{src}|{yes(t['web'])}|{yes(t['local_calc'])}|{yes(t['spoken_match'])}|{yes(t['output'])}|{heard}|{t['verdict']}|")
            sound=(evidence.RUNS/arm['name']/(row['tag']+'.wav')).as_uri()
            extra.extend(['',f'- [{name} 音频]({sound})',f"  - 网页终答　{text(row['reply'])}",
                          f"  - TTS 分句　{' / '.join(text(c['text']) for c in row['clauses'])}",
                          f"  - 回读　{text(rb.get('heard',rb.get('reason',rb['status']))) or '空文本'}"])
    lines.extend(extra)
    lines.extend(['','## 逐轮比较','', '双值均按 R28 / E28 排列，单位为 ms。时刻相对输入末包。单句或第二句无包时以横线表示。', '',
      '|输入|同识别/同终答/严格|分句有变|首声|第二句首包|上一句结束到首包|次句断流|整轮断流|播完|',
      '|---|---|---|---:|---:|---:|---:|---:|---:|'])
    for key in IDS:
        p=pairs.get(key)
        flags='/'.join(yes(p[k])for k in ('same_asr','same_reply','strict')) if p else '缺配对'
        cells=[' / '.join(ms(a['rows'].get(key,{}).get(k))for a in arms)for k in ('voice_ms','second_packet_ms','second_wait_ms','second_gap_ms','gap_ms','end_ms')]
        lines.append(f"|{key}|{flags}|{yes(p['changed']) if p else '—'}|"+'|'.join(cells)+'|')
    lines.extend(['','## 分句与重试','',
       '|样本|分句数|第二句|次句尝试|首句余量|重试句/额外尝试|失败/截尾/活动不足100|回读|',
       '|---|---:|---|---:|---:|---:|---:|---|'])
    for key in IDS:
        for arm in arms:
            row=arm['rows'].get(key)
            if not row:
                continue
            c=row['clauses'][1] if len(row['clauses'])>1 else None
            src=link(arm['name'],'voice.jsonl',row['line'],arm['arm']+' '+key)
            log=next((e for q in row['clauses'] for e in q.get('log',[])),None)
            count=f"{row['retry_clauses']}/{row['retries']}"
            if log:
                count=link(arm['name'],'gw.log',log['line'],count)
            lines.append(f"|{src}|{len(row['clauses'])}|{text(c['text']) if c else '—'}|{c['attempts'] if c else '—'}|{ms(row['second_reserve_ms'])}|{count}|{row['failed']}/{row['tail']}/{row['short']}|{row['rb']['status']}|")
    views={'all':'同输入','strict':'严格配对','changed':'严格且分句有变','stable':'严格且分句未变','complete':'严格且双方无已知音频异常'}
    for key,label in views.items():
        s=d['summaries'].get(key)
        if not s:
            continue
        dual=lambda field:' / '.join(str(n) for n in s[field])
        lines.extend(['',f'## {label}','',f"分句 {dual('clauses')}，额外尝试 {dual('retries_totals')}，其中第二句额外尝试 {dual('second_retries')}。失败 {dual('failed_totals')}，截尾 {dual('tail_totals')}，活动不足 100 ms {dual('short_totals')}。",
          '每分钟 PCM 断流 '+' / '.join(ms(t) for t in s['gap_per_min'])+' ms。双方有回读 '+str(s['readback_paired'])+' 轮，按朗读文本计 CER '+(' / '.join('—' if x is None else f'{x:.2%}' for x in s['paired_cer']) or '未知')+'。','',
          '|指标 ms|对数|R28 均值|E28 均值|配对均差|配对差中位|降低/升高|','|---|---:|---:|---:|---:|---:|---:|'])
        for k,title in FIELDS.items():
            if k in s:
                t=s[k]
                lines.append(f"|{title}|{t['n']}|{ms(t['means'][0])}|{ms(t['means'][1])}|{ms(t['mean_delta'])}|{ms(t['median_delta'])}|{t['lower']}/{t['higher']}|")
    lines.extend(['','## 口径和限制','',
      '- 两臂均启用本地算术与链接提示。E28 的第二句软标点门槛从 9 字降至 6 字。固定顺序各跑一次，只有八轮，差异含温度、顺序、文本分词和合成波动，无法单独归因。',
      '- 严格配对要求同输入 ID、输入 SHA-256、完全相同 ASR 和终答，双方网页增量与终答一致，无早发或打断。分句有变按整轮分句列表判断。活动不足 100 ms 含空包。短时长只供筛查。',
      '- 差值为 E28 减 R28。计时以客户端输入末包为零点。排播按 20 ms 启动和断流重启估算，首声为首个 RMS 超过 −40 dBFS 的 10 ms 窗。播完包含尾静音。第二句等待从第一句完成事件起算。断流只计首末活动间队列缺口。余量越高可覆盖越多等待。',
      '- 发音分开核验网页原文、TTS 文本、目标句出声和整段 ASR。算术完整要求“等于五百七十九”或“等于579”，只读出数字单列。链接保留网页 URL，朗读须出现“链接请看屏幕”。回读使用同轮、同波形、同文本且分片和重采样输入摘要可复算的记录。缺回读保留未知，回读吻合也不能替代听检。CER 对照 TTS 朗读文本，网页 URL 不计作朗读缺字。'])
    return '\n'.join(lines)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--require-readback',action='store_true',help='双方缺任一回读时另返回退出码 3')
    args=parser.parse_args()
    need(__debug__,'禁止使用 python -O')
    rb,index=readback_archive()
    result=compare(*(archive(arm,index) for arm in ARMS),rb)
    for ext,content in [('md',report(result)),('json',json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False,default=lambda n:n.item())+'\n')]:
        out=path(HERE,'pilot.'+ext)
        out.write_text(content,encoding='utf8')
        print(out)
    print(direction(result))
    if not result['admitted']:
        return 2
    if args.require_readback and result['summaries']['all']['readback_paired']!=8:
        return 3
    return 0


if __name__=='__main__':
    sys.exit(main())
