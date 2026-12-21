"""Recompute FB2Trial07 locally, without invoking any experiment, native model or ASR."""
from pathlib import Path
from collections import Counter
import hashlib
import json
import math
import re
import shlex
import statistics
import sys
import numpy as np

sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
PINS=HERE/'inputs.sha256'

def validate_lock():
    locked={}
    for line in PINS.read_text().splitlines():
        digest,name=line.split('  ')
        if name in locked or hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('锁定证据或依赖变化 '+name)
        locked[name]=digest
    return locked

validate_lock()
sys.path.insert(0,str(ROOT/'tts/fault17'))
import audit_faults as audit

t=audit.t
check=t.check
SIDES=('Off','On')
NAMES={s:t.FB+s for s in SIDES}
RB=t.RUNS/'rbFB07'
CMP=HERE.parent/t.FB/'comparison.json'
METRICS=('first_ms','raw_voice_ms','raw_sustained_ms','total_ms','raw_underrun_ms')


def check_index(index,targets):
    for (name,tag),items in index.items():
        check(len(items)==1 and name in NAMES.values() and tag in {k+'_0' for k in t.pt.base.clause_eval.dev},'回读重复或来源超出试验')
        _,item=items[0];run='runs/'+name
        check(item['run']==run and run in targets and item['file']==run+'/pcm/'+tag+'.pcm','回读来源不符')
        check(item['tag']==tag and item['group']+'_0'==tag and item['round']==0,'回读键错位')
        if item.get('status')=='ok':
            check(item.get('chunks') and all(c.get('samples_16k') and c.get('asr_input_sha256') for c in item['chunks']), '回读缺分片指纹')


def readbacks():
    f=RB/'readback.jsonl'
    if not f.is_file():return {},dict(state='待回收')
    h=t.resources.summarize(RB)
    if not t.valid_health(h):return {},dict(state='保护记录未通过或尚不完整',health=h)
    inv,env,sha=[t.read(RB/n) for n in ('invocation.json','env.json','sha.json')]
    t.verify_file(sha,'readback/readback.py')
    argv=[shlex.split(s) for s in inv['commands']]
    check(inv['parts']=='asr' and argv and all(c[0]=='readback/readback.py' for c in argv),'回读调用不符')
    targets=[c[i+1] for c in argv for i,s in enumerate(c) if s=='--tts']
    check(set('runs/'+n for n in NAMES.values())<=set(targets),'回读命令缺少一臂')
    before=t.sha(f);notes=[];idx=t.pt.base.rb.readbacks([f],notes)
    check(not notes and before==t.sha(f),'回读记录读取时变化')
    check_index(idx,targets)
    return idx,dict(state='已回收',n=len(idx),invocation=inv,health=h,sha256=before,model=env['ASR_MODEL_DIR'],lib=sha[env['ASR_SO_DIR']+'/apxinf_py.so'])


def events(log,rows):
    changed=t.sequence(log,rows)
    # Ignore protocol acknowledgements only after independent order validation.
    clean=re.sub(r'^\[q3tts\] onset_retry_v1 same_text=1$','',log,flags=re.M)
    blocks=audit.parse_worker(clean)
    lines=log.splitlines();offset=0;groups={}
    for row in rows:
        g=row['gateway'];same=g.get('onset_retry_v1',False);n=g['attempts'];texts=list(g['candidates'])
        if same:texts.insert(1,texts[0])
        seq=[audit.bind(a,c) for a,c in zip(blocks[offset:offset+n],texts)]
        check(len(seq)==n and [a['first'] for a in seq]==row['prefill_codes'],'原生记录错位')
        check(all(a['terminal']=='no-onset' for a in seq[:-1]),'非未起音触发重试')
        check(seq[-1]['terminal']==('stall' if g['tail_cut'] else 'ok'), '网关与 worker 终态不符')
        if same:
            check(n==2 and seq[0]['first']==468 and changed.get(row['key'])==seq[1]['first']==439,'重试换码不符')
            change=lines[seq[1]['line']-2]
            m=re.fullmatch(r'\[tts-onset\] original=468 next=439 margin=([+0-9.eE-]+)',change)
            check(m is not None and math.isfinite(float(m[1])),'缺原生换码前后证据')
            seq[1]['margin']=float(m[1])
        groups[row['key']]=seq;offset+=n
    check(offset==len(blocks),'多余尝试')
    return groups


def arm(side,meta,idx):
    folder=t.RUNS/NAMES[side];original,record=t.fb_arm(folder,side=='On',meta,idx)
    inv=t.read(folder/'invocation.json');build=meta['build']
    check(inv['commands']==[' '.join((meta['probe'],t.FB,t.FB,side,build['payload'],build['sha256']))],'探针命令或版本不符')
    for k in ('inputs.sha256','patched.sha256'):
        check(t.sha(folder/k)==t.sha(t.RUNS/(t.FB+'Build')/k),'构建记录不符')
    check(original[0].get('TTS_CONFIRM_ONSET')!='1','存在非计划起音确认')
    attempts=events((folder/'tts.log').read_text(),original[1]['rows'])
    rows={};issues=[]
    for raw,r in zip(original[1]['rows'],record['report']['rows']):
        k=r['key'];g=r['gateway'];check(k==raw['key'],'记录错位')
        row={f:r[f] for f in (*METRICS,'text','tag','sha256','audio_ms','active5_ms','active10_ms','clip_fraction','raw_sustained5_ms','gateway','strict','rb_status')}
        row['packet_samples']=raw['packet_samples'];row['attempts']=attempts[k]
        for field in ('failed','tail_cut'):
            if g[field]:issues.append([k,field])
        if r['active10_ms']<100 or r['clip_fraction']>.001:issues.append([k,'audio'])
        pcm=Path(r['pcm']).read_bytes();stats,hits=audit.acoustic(pcm,r);row.update(stats)
        row['hits5_ms']=(np.flatnonzero(hits)*5).tolist() if r['active5_ms']<100 else None
        row['asr']=None
        if t.transcript(r):
            row['asr']=dict(source=r['rb_source'],heard=r['heard'],**{f:r['literal_score'][f] for f in ('ref_chars','edits','deletions','insertions','substitutions')})
        rows[k]=row
    check(issues==original[1]['issues'],'探针问题清单不符')
    return original,dict(rows=rows,health=record['health'],changes=record['changes'],issues=issues)


def reconcile(raw,arms,meta,archived):
    calculated=t.pair.compare(raw['Off'],raw['On'])
    check(archived==dict(**calculated,build=meta['build'],resources={n:arms[n]['health'] for n in SIDES},order=list(SIDES)), '归档比较与重建不符')


def pairs(arms):
    rows={}
    for k,a in arms['Off']['rows'].items():
        b=arms['On']['rows'][k];ack=b['gateway'].get('onset_retry_v1',False)
        check(a['text']==b['text'] and a['gateway']['candidates']==b['gateway']['candidates'],'文本不匹配')
        same=dict(pcm=a['sha256']==b['sha256'],packet=a['packet_samples']==b['packet_samples'],gateway=a['gateway']==b['gateway'],
                  codes=[x['first'] for x in a['attempts']]==[x['first'] for x in b['attempts']],
                  frames=[x['frame0'] for x in a['attempts']]==[x['frame0'] for x in b['attempts']],
                  terminal=[x['terminal'] for x in a['attempts']]==[x['terminal'] for x in b['attempts']])
        delta={f:b[f]-a[f] if a[f] is not None and b[f] is not None else None for f in METRICS}
        first_eq=a['attempts'][0]['frame0']==b['attempts'][0]['frame0']
        changed=sum(x!=y for x,y in zip(a['attempts'][-1]['frame0'],b['attempts'][-1]['frame0']))
        rows[k]=dict(ack=ack,strict_both=a['strict'] and b['strict'],same=same,drift=not ack and not all(same.values()),
                     primary_frame_equal=first_eq,final_frame_differences=changed,delta=delta,Off=a,On=b)
    return rows


def timing(values):
    xs=sorted(v for v in values if v is not None)
    if not xs:return dict(n=0,p50=None,p95=None,mean=None)
    return dict(n=len(xs),p50=statistics.median(xs),p95=xs[math.ceil(.95*len(xs))-1],mean=statistics.mean(xs))


def group(rows):
    r=list(rows);q=dict(n=len(r),delta={f:timing(x['delta'][f] for x in r) for f in METRICS})
    for s in SIDES:
        items=[p[s] for p in r];failed=[x for x in items if not x['strict']];elapsed=sum(x['total_ms'] for x in items)
        q[s]=dict(timing={f:timing(x[f] for x in items) for f in METRICS},strict=len(items)-len(failed),tail=sum(x['gateway']['tail_cut'] for x in items),
                  failed=sum(x['gateway']['failed'] for x in items),zero=sum(x['active10_ms']==0 for x in items),ten=sum(x['active10_ms']==10 for x in items),
                  short=sum(x['active10_ms']<100 for x in items),attempts=sum(len(x['attempts']) for x in items),
                  cost=sum(x['total_ms'] for x in failed)/elapsed,rtf=elapsed/sum(x['audio_ms'] for x in items))
    return q


def quality(rows):
    both={k:p for k,p in rows.items() if all(p[s]['asr'] is not None for s in SIDES)}
    out=dict(keys=list(both),n=len(both))
    for s in SIDES:
        a=[p[s]['asr'] for p in both.values()];n=sum(v['ref_chars'] for v in a);e=sum(v['edits'] for v in a)
        out[s]=dict(chars=n,edits=e,cer=e/n if n else None)
    return out


def collect():
    locked=validate_lock();idx,rb=readbacks();meta=t.build();raw={};arms={}
    for side in SIDES:raw[side],arms[side]=arm(side,meta,idx)
    reconcile(raw,arms,meta,t.read(CMP));p=pairs(arms)
    subsets={'all':p,'trigger':{k:x for k,x in p.items() if x['ack']},'untouched':{k:x for k,x in p.items() if not x['ack']},
             'strict':{k:x for k,x in p.items() if x['strict_both']},'trigger_strict':{k:x for k,x in p.items() if x['strict_both'] and x['ack']}}
    stats={k:dict(**group(v.values()),quality=quality(v)) for k,v in subsets.items()}
    check(len(p)==24 and list(subsets['trigger'])==['retry','story','fruit','polyphone'] and len(subsets['strict'])==23,'试验范围变化')
    check([k for k,x in p.items() if not x['On']['strict']]==['polyphone'] and stats['all']['Off']['strict']==24,'失败范围变化')
    check(all(x['same']['codes'] and x['primary_frame_equal'] and not x['drift'] for x in p.values()), '首码、首帧或未触发数据异常')
    check(all(x['Off']['attempts'][0]['terminal']=='no-onset' and x['Off']['gateway']['tts_text'].endswith('！') and x['On']['gateway']['tts_text']==x['On']['text'] for x in subsets['trigger'].values()),'重试候选变化')
    check(p['polyphone']['On']['hits5_ms']==[0,20] and p['polyphone']['On']['gateway']['error']=='silence_stall','失败形态变化')
    check(locked==validate_lock(),'归档变化')
    if 'sha256' in rb:check(t.sha(RB/'readback.jsonl')==rb['sha256'],'回读变化')
    return dict(inputs=locked,script=t.sha(Path(__file__)),rb=rb,build=meta,stats=stats,order=list(SIDES),
                comparison_match=True,health={s:arms[s]['health'] for s in SIDES},rows=p)


def fmt(x,sign=False):
    return '—' if x is None else f'{x:+.1f}' if sign else f'{x:.1f}'


def render(d):
    rows=d['rows'];stats=d['stats'];all24=stats['all'];failed=rows['polyphone']['On'];q=d['rb']
    out=['# FB2Trial07 同文换码重试复核','',
         '**建议保持 Off，不集成本版同文换码重试。** 两臂同 4 条首稿在 640 ms 音频内未起音，均重试一次。Off 以标点候选获得 4 条可用输出，On 保留原文并改首码，3 条可用，新增 1 条截尾。没有救回 Off 失败样本。','',
         '## 24 句结果','']
    def table(headers,values):
        out.append('| '+' | '.join(headers)+' |');out.append('|'+'---|'*len(headers))
        for row in values:out.append('| '+' | '.join(str(c).replace('|','\\|').replace('\n',' ') for c in row)+' |')
        out.append('')
    def sideline(s):
        a=all24[s];return [s,a['attempts'],a['strict'],a['failed'],a['tail'],f"{a['zero']}/{a['ten']}/{a['short']}",
                         f"{100*a['cost']:.2f}%",f"{a['rtf']:.4f}",f"{stats['strict'][s]['rtf']:.4f}",f"{stats['trigger_strict'][s]['rtf']:.4f}"]
    table(['臂','尝试','可用','failed','截尾','活动 0/10/<100','不可用耗时占比','全量 RTF','共同可用 23 句 RTF','触发且可用 3 句 RTF'],map(sideline,SIDES))
    out += ['可用要求录音核验通过、无失败或截尾或传输异常、10 ms 活动总长至少 100 ms 且有持续首响。活动栏依次列出 0、恰好 10、少于 100 ms 的句数，前两项包含在第三项内。加权 RTF 为各组总耗时除以总输出时长。','',
            f"`polyphone` 的 On 结果仅 {failed['audio_ms']:.0f} ms，两个 5 ms 活动窗起于 0 和 20 ms。首包在 {failed['first_ms']:.1f} ms 到达，最终没有持续首响。网关 `failed=False`，同时有 `tail_cut=True` 与 `silence_stall`，worker 在第 6 包后停于 `stall`。该尝试未返回原生 EOS 状态。只看是否出包、零活动或 `failed` 会漏报。",'',
            '## 触发细节与配对时延','',
            '下文时间均为 ms，成对数值从 Off 到 On。首包为网关首次输出。单窗首响取第一个 10 ms 活动窗。持续首响取 50 ms 内至少 3 个 10 ms 活动窗的首个起点，按逐包到达后立即排播估算，RMS 门限 0.010。未测扬声器、网络或实际客户端播放。','']
    def pair(p,k):return '→'.join(fmt(p[s][k]) for s in SIDES)
    table(['键','Off 末稿','On 末稿','首包','单窗首响','持续首响','持续差值','总耗时','末次首帧异位数'],
          [[k,p['Off']['gateway']['tts_text'],p['On']['gateway']['tts_text'],pair(p,'first_ms'),pair(p,'raw_voice_ms'),pair(p,'raw_sustained_ms'),fmt(p['delta']['raw_sustained_ms'],True),pair(p,'total_ms'),p['final_frame_differences']] for k,p in rows.items() if p['ack']])
    out+=['四条首稿的 16 码首帧在两臂分别一致。两臂的首码序列均为 468→439。仅 On 有同文重试确认和原生替换日志，Off 的 439 来自改标点后的候选。两臂第二次尝试的完整首帧均不同，无法隔离首码、标点等因素的作用。640 ms 是音频窗长度，不能当作墙钟耗时。','']
    def line(key,title):
        g=stats[key];return [title,g['n']]+[' / '.join(fmt(g['delta'][f][j],True) for j in ('p50','p95','mean')) for f in ('first_ms','raw_sustained_ms','total_ms')]+[g['delta']['raw_sustained_ms']['n']]
    table(['配对范围','对数','首包差','持续首响差','总耗时差','有持续差值'],[line(*v) for v in [('all','全量'),('trigger','触发'),('trigger_strict','触发且共同可用'),('untouched','未触发'),('strict','全部共同可用')]])
    out+=['各差值列为逐句 On 减 Off 后的中位数 / P95 / 均值。P95 按升序第 ⌈0.95n⌉ 个值，3 对时就是最大值。无持续首响的失败不填零。截尾使输出缩短，总耗时下降也不能证明速度改善。','',
          '未触发 20 句的 PCM SHA-256、分包样本数、网关元数据、逐次首帧及终态全部相同。计时有波动。本实验按 Off 再 On 固定顺序各跑一次，不能分离热状态和执行顺序的影响。','',
          '## 同录音回读','']
    out.append(f"回读归档状态为{q['state']}。只用本轮对应臂、键、原文、PCM、分片边界及 16 kHz 重采样指纹均匹配且 ASR 各片 EOS 的结果。全量共同回读包含通过校验的截尾录音，另列共同可用子集。不借用其他批次或另一臂的回读。")
    out.append('')
    def score(x):return f"{x['edits']}/{x['chars']} ({100*x['cer']:.2f}%)" if x['chars'] else '—'
    def quality_line(k,title):
        a=stats[k]['quality'];return [title,f"{a['n']}/{stats[k]['n']}",score(a['Off']),score(a['On'])]
    table(['子集','同键双臂','Off 编辑/参考字','On 编辑/参考字'],[quality_line(*v) for v in [('all','全量'),('trigger','触发'),('strict','共同可用'),('trigger_strict','触发且共同可用'),('untouched','未触发')]])
    out+=['无回读时不估算 CER。即使有回读，字面差异也可能来自识别误差、数字读法或同音字。短音出现识别文字仍不能覆盖截尾证据。','','## 全部配对','']
    def heard(x):
        if x['asr'] is None:return '—' if x['rb_status']=='missing' else x['rb_status']
        return (x['asr']['heard'] or '空识别')+'（'+str(x['asr']['edits'])+'）'
    def detail(k,p):
        return [k,p['Off']['text'],'换码' if p['ack'] else '未触发','同' if p['same']['pcm'] else '异',
                '→'.join(str(p[s]['active10_ms']) for s in SIDES),pair(p,'first_ms'),pair(p,'raw_sustained_ms'),
                '→'.join('可用' if p[s]['strict'] else '截尾' if p[s]['gateway']['tail_cut'] else '未通过' for s in SIDES),heard(p['Off']),heard(p['On'])]
    table(['键','原文','On','PCM','活动','首包','持续首响','判定','Off 回读（编辑数）','On 回读（编辑数）'],[detail(k,p) for k,p in rows.items()])
    out+=['## 证据范围与复现','',
          f"已核对独立构建收据、应用、原生库 `{d['build']['build']['sha256'][:12]}`、开关、24 句顺序、候选、worker 日志、各次首帧、PCM 与探针计时。原始配对比较及资源记录全部重算一致。Off 和 On 峰温分别为 {d['health']['Off']['peak_C']:.1f} ℃ 和 {d['health']['On']['peak_C']:.1f} ℃。",'',
          '本次为 W23 补丁单句开发集，所有输入均以首句调用，未开启 C11 起音确认。四个触发样本不足以推断留出集效果。两窗短音提示需在提交首包前确认持续起音，实际重试结果、并发打断与多句历史均须独立验证。','',
          '从评测根目录执行 `python3 -B -W error tts/fallback/review18/test_review.py` 和 `python3 -B -W error tts/fallback/review18/review.py`。回读归档到齐后重跑同一命令。逐句证据见 [evidence.json](evidence.json)。','']
    return '\n'.join(out)


def main():
    d=collect()
    for name,text in [('evidence.md',render(d)),('evidence.json',json.dumps(d,ensure_ascii=False,allow_nan=False,indent=2)+'\n')]:
        dest=HERE/name;temp=HERE/(name+'.new');temp.write_text(text);temp.replace(dest)
        print(name,t.sha(dest))


if __name__=='__main__':main()
