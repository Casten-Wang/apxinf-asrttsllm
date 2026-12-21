"""只读控温 48 句归档。运行 python3 -B tts/fault17/audit_faults.py。"""
import ast
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

def digest(data):
    return hashlib.sha256(data).hexdigest()

for lock in (HERE/'inputs.sha256').read_text().splitlines():
    expected, rel = lock.split('  ')
    if digest((ROOT/rel).read_bytes()) != expected:
        raise ValueError('依赖指纹变化 '+rel)
sys.path.insert(0, str(ROOT/'tts/transfer15'))
import transfer as t
check = t.check


def parse_worker(log):
    """严格按服务启动后 prefill / frame0 / terminal 边界解析。"""
    starts = [i for i, s in enumerate(log.splitlines(),1) if s.startswith('[q3tts] listening on ')]
    check(len(starts)==1, 'worker 启动边界异常')
    blocks=[]
    for n, s in enumerate(log.splitlines()[starts[0]:], starts[0]+1):
        if s.startswith('[qwen3-tts] prefill code='):
            blocks.append(dict(first=int(s.split('=')[-1]), line=n, complete=None))
        elif s.startswith('[qwen3-tts] frame0 codes: '):
            check(blocks and 'frame0' not in blocks[-1], '首帧边界异常')
            vector=json.loads(s.split(': ',1)[1])
            check(len(vector)==16 and all(type(x) is int and x>=0 for x in vector) and vector[0]==blocks[-1]['first'], '首码不一致')
            blocks[-1]['frame0']=vector
        elif s.startswith('[qwen3-tts] prompt='):
            check(blocks and 'frames' not in blocks[-1], '原生帧数边界异常')
            blocks[-1]['frames']=int(re.search(r' frames=(\d+) ',s)[1])
        elif s.startswith('[q3tts] '):
            check(blocks and 'frame0' in blocks[-1] and 'terminal' not in blocks[-1], 'worker 终态边界异常')
            a=blocks[-1]
            warn=re.fullmatch(r'\[q3tts\] WARNING no EOS: text=(.+) chars=(\d+) budget=([\d.]+)s audio=([\d.]+)s -> truncated \(runaway guard\)',s)
            if warn:
                check('warn' not in a,'重复警告')
                a['warn']=dict(line=n,text=ast.literal_eval(warn[1]),chars=int(warn[2]),budget_s=float(warn[3]),wall_s=float(warn[4]))
                continue
            a['terminal_line']=n
            end=re.fullmatch(r'\[q3tts\] text=(.+) chunks=(\d+) first=([\d.na]+)ms total=([\d.]+)ms complete=(True|False)',s)
            cut=re.fullmatch(r'\[q3tts\] gateway stop=(no-onset|stall) chunks=(\d+) total=([\d.]+)ms',s)
            if end:
                good=end[5]=='True'
                a.update(terminal='ok' if good else 'no_eos',complete=good,text24=ast.literal_eval(end[1]),chunks=int(end[2]),wall_ms=float(end[4]))
                check('frames' in a,'缺原生帧数')
            elif cut:
                a.update(terminal=cut[1],chunks=int(cut[2]),wall_ms=float(cut[3]))
            elif s.startswith('[q3tts] request failed: '):
                a.update(terminal='pipe' if 'BrokenPipeError(' in s else 'error',detail=s.split(': ',1)[1])
            else:
                raise ValueError('未知终态 '+s)
            check(('warn' in a)==(a['complete'] is False), '未完成标记与警告冲突')
    check(blocks and all('terminal' in a for a in blocks), 'worker 尾部不完整')
    return blocks


def bind(a, text, raw=None):
    a=dict(a, candidate=text, mapping='order')
    if a['complete'] is not None:
        check(a['text24']==text[:24], '送入文本前 24 字与 worker 不符')
        a['mapping']='order+prefix'
        if raw is not None:
            check(a['chunks']==len(raw['packet_samples']) and a['frames']*1920==raw['samples'], '原始 PCM 与帧或包数不符')
        if 'warn' in a:
            w=a['warn']
            check(w['chars']==len(text) and w['text']==text[:24] and abs(w['budget_s']-min(20,1+.6*len(text)))<.001, '警告文本或预算不符')
            check(abs(w['wall_s']*1000-a['wall_ms'])<=5.06,'警告耗时与 worker 不符')
            a['at_budget']=a['frames']==math.ceil(12*w['budget_s'])
    elif raw is not None:
        raise ValueError('直出缺原生终态')
    return a


def pcm_windows(pcm):
    check(len(pcm)%240==0,'非整数 5 ms')
    x=np.frombuffer(pcm,dtype='<i2').astype(np.float32).reshape(-1,120)*(1./32768.)
    return np.sqrt(np.mean(x*x,axis=1)).astype(float)>.010


def replay_b(pcm, hits):
    # B 默认值已由配置指纹和应用源码锁定。整包内停顿阈值与 worker 分包边界无关。
    ids=np.flatnonzero(hits)
    if not len(ids) or ids[0]>=180:
        return dict(decision='retry',duration_ms=0,sha256=None,cut_at_ms=min(len(hits),180)*5)
    begin=int(ids[0]); prev=begin; out=bytearray(pcm[max(0,begin-6)*240:(begin+1)*240])
    for n in ids[1:]:
        n=int(n)
        if n-prev-1>=240:
            break
        out.extend(pcm[(prev+1)*240:min(n,prev+37)*240])
        out.extend(pcm[n*240:(n+1)*240]);prev=n
    cut=len(hits)-prev-1>=240
    if not cut:
        out.extend(pcm[(prev+1)*240:(prev+37)*240])
    return dict(decision='tail' if cut else 'pass',duration_ms=len(out)//48,sha256=digest(out),cut_at_ms=(prev+241)*5 if cut else None)


def acoustic(pcm,row):
    check(digest(pcm)==row['sha256'],'音频指纹变化')
    hits=pcm_windows(pcm)
    check(int(hits.sum())*5==row['active5_ms'],'5 ms 活动不符')
    ids=np.flatnonzero(hits)
    peak=int(np.max(np.abs(np.frombuffer(pcm,dtype='<i2').astype(np.int32)),initial=0))
    # 网关起音确认要求最近十窗中有四窗活动。量化特征不模拟重试结果。
    confirm=next(((int(b)+1)*5 for a,b in zip(ids,ids[3:]) if b-a<10),None)
    return dict(peak=peak,confirm4_ms=confirm,lead5_ms=int(ids[0])*5 if len(ids) else None,
                tail5_ms=(len(hits)-int(ids[-1])-1)*5 if len(ids) else None), hits


def readback(row,idx,src):
    # 上游 attach 已核对分片和 16 kHz 指纹。这里额外要求每片都具备指纹及健康记录。
    if not t.transcript(row):
        return None
    matches=idx.get((row['run'],row['tag']),[])
    if len(matches)!=1:
        return None
    loc,item=matches[0]
    if (item.get('pcm_sha256')!=row['sha256'] or item.get('tag')!=row['tag'] or Path(item['run']).name!=row['run']
        or item.get('ref')!=row['text'] or not item.get('chunks') or not t.valid_health(src[loc.rsplit('#',1)[0]]['health'])
        or not all(c.get('asr_input_sha256') and c.get('samples_16k') and c.get('stopped_reason')=='eos' for c in item['chunks'])):
        return None
    return dict(source=loc,heard=row['heard'],literal=row['literal_score'],spoken=row['spoken_score'])


def archive(folder,mode,variants,index,sources):
    before=t.pt.manifest(folder,mode)
    info=t.identity(folder,variants,mode);arm=info['arm']
    check(t.valid_health(info['health']), '控温或退出记录不完整 '+folder.name)
    check(folder.name.endswith(arm), '运行名后缀与组别不符')
    report=t.pt.load(folder,mode,folder.name[:-len(arm)],index)
    data=t.read(folder/'results.json');rows=report['rows']
    ref=variants[arm]['corpora']['holdout']
    check(len(rows)==len(data['rows'])==48 and [r['key'] for r in rows]==[r['key'] for r in data['rows']]==list(ref),'48 句顺序不符')
    check(all(r['valid'] for r in rows), 'PCM 校验失败')
    blocks=parse_worker((folder/'tts.log').read_text())
    pos=0;items={};raw=mode=='direct' or arm=='A'
    for rec,row in zip(data['rows'],rows):
        key=row['key'];g=row.get('gateway') or {};text=row['text']
        check(text==ref[key]['input'], '原文变化')
        if raw:
            check(not g,'直出元数据冲突');candidates=[text]
        else:
            t.check_gateway(g,ref[key]['candidates']);candidates=g['candidates'][:g['attempts']]
        attempts=[bind(b,c,rec if raw else None) for b,c in zip(blocks[pos:],candidates)]
        check(len(attempts)==len(candidates),'worker 尝试数不足');pos+=len(attempts)
        if mode=='direct':
            check(row['complete'] is attempts[0]['complete'],'直连终态不符')
        pcm=Path(row['pcm']).read_bytes();stats,hits=acoustic(pcm,row)
        out={k:row[k] for k in ('tag','text','sha256','samples','audio_ms','total_ms','active5_ms','active10_ms','raw_sustained_ms','rb_status')}
        out.update(stats,attempts=attempts,gateway=g or None,asr=readback(row,index,sources),
                   lead10_ms=row['lead10_ms'] if row['active10_ms'] else None)
        if mode=='direct' and arm=='B':
            out['replay']=replay_b(pcm,hits)
        items[key]=out
    check(pos==len(blocks),'存在额外 worker 尝试')
    check(before==t.pt.manifest(folder,mode),'归档读取期间发生变化')
    return dict(**info,manifest=before,issues=data['issues'],rows=items,terminals=dict(Counter(a['terminal'] for a in blocks)))


def discover():
    names={};pending={}
    for p in sorted(t.RUNS.glob('*/invocation.json')):
        inv=t.read(p);cmd=inv['commands'];mode=t.SCOPE.get(cmd[0]) if len(cmd)==1 else None
        if mode not in ('direct','holdout') or inv['arm'] not in t.APPS:
            continue
        f=p.parent
        if not (f/'results.json').exists() or len(t.read(f/'results.json')['rows'])!=48:
            pending[f.name]='未满 48 条';continue
        if not t.valid_health(t.resources.summarize(f)):
            pending[f.name]='保护记录未通过或尚未收齐';continue
        names[f.name]=mode
    return names,pending


def primary(row):
    return row['attempts'][0]


def compare(base,other):
    result={}
    for k,b in base.items():
        q=other[k];u=primary(b);v=primary(q)
        result[k]=dict(text=u['candidate']==v['candidate'],code=u['first']==v['first'],frame=u['frame0']==v['frame0'],
                       pcm=b['sha256']==q['sha256'],complete=u['complete']==v['complete'] if v['complete'] is not None else None)
    return result


def collect():
    variants,_=t.variants();names,pending=discover();idx,sources,_=t.verified_sources(set(names))
    runs={name:archive(t.RUNS/name,mode,variants,idx,sources) for name,mode in names.items()}
    core={arm:next(n for n,r in runs.items() if r['arm']==arm and n==('hold08' if arm in ('B','T23') else 'clause09')+arm) for arm in ('B','T23','A')}
    core['gw']='clause09'+'B';base=runs[core['B']]['rows']
    faults=[k for k,r in base.items() if primary(r)['complete'] is False];check(len(faults)==9,'基准异常数变化')
    controls=[k for k,r in base.items() if primary(r)['complete'] and r['lead10_ms'] is not None and r['lead10_ms']>=900]
    linked={n:compare(base,record['rows']) for n,record in runs.items()}
    for k,b in base.items():
        row=runs[core['gw']]['rows'][k];g=row['gateway'];sim=b['replay']
        check(linked[core['gw']][k]['text'],'首稿变化，不能回放')
        actual='retry' if g['attempts']>1 else 'tail' if g['tail_cut'] else 'failed' if g['failed'] else 'pass'
        sim['actual']=actual;sim['same_decision']=actual==sim['decision']
        sim['same_pcm']=sim['sha256']==row['sha256'] if actual!='retry' and sim['sha256'] else None
    # The Chinese narrative describes these archived controls. Never silently reuse it for changed data.
    check(set(controls)=={'h_num02','h_short03'},'迟起音对照变化')
    check(all(primary(base[k])['at_budget'] for k in faults),'未完成帧边界变化')
    check(all(all(v[f] is True for f in ('text','frame','complete')) for a in ('A','T23') for v in linked[core[a]].values()),'原生对照变化')
    gw=runs[core['gw']]['rows']
    check(all(r['replay']['same_decision'] and r['replay']['same_pcm'] is not False for r in base.values()),'网关回放变化')
    short={k for k in faults if base[k]['active5_ms']==5 and base[k]['lead5_ms']==0 and base[k]['confirm4_ms'] is None and gw[k]['audio_ms']==5}
    silent={k for k in faults if base[k]['active5_ms']==0 and base[k]['peak']>0}
    check(short=={'h_entity01','h_neg04'} and len(silent)==6 and set(faults)-short-silent=={'h_pause03'},'异常键或活动口径变化')
    check(base['h_pause03']['tail5_ms']==14965 and gw['h_pause03']['audio_ms']==1685,'尾部对照变化')
    check({k for k,r in gw.items() if len(r['attempts'])>1}==silent|set(controls) and
          all(gw[k]['active5_ms']>=100 and gw[k]['attempts'][-1]['complete'] is True for k in silent|set(controls)), '重试结局变化')
    for name,r in runs.items():
        by_code={}
        for row in r['rows'].values():
            a=primary(row);counts=by_code.setdefault(str(a['first']),dict(ok=0,no_eos=0,unknown=0))
            counts[{True:'ok',False:'no_eos',None:'unknown'}[a['complete']]]+=1
        r['first_code_counts']=by_code
    check(runs[core['B']]['first_code_counts']['468']==dict(ok=11,no_eos=7,unknown=0), '首码对照变化')
    for src,rec in sources.items():
        check(t.sha(Path(src))==rec['sha256'],'回读归档变化')
    return dict(core=core,plan=t.pt.base.heldout.PIN,faults=faults,controls=controls,runs=runs,pending=pending,
                sources=sources,compare=linked,script=t.sha(Path(__file__)),inputs=t.sha(HERE/'inputs.sha256'))


def value(n):
    return '—' if n is None else f'{n:g}'


def chain(row):
    labels=dict(ok='✓',pipe='断',no_eos='限',error='错',stall='停')
    labels['no-onset']='静'
    return '→'.join(str(a['first'])+labels[a['terminal']] for a in row['attempts'])


def result(row):
    g=row['gateway']
    if g is None:
        return '完成' if primary(row)['complete'] else '未完成'
    if g['failed']:
        return '失败'
    if g['tail_cut']:
        return '截尾'
    if g.get('transport_error') or g.get('error'):
        return '传输异常'
    return '已重试' if g['attempts']>1 else '首选'


def render(d):
    runs=d['runs'];core=d['core'];b=runs[core['B']]['rows'];gw=runs[core['gw']]['rows'];bad=d['faults'];extra=d['controls']
    lines=['# 控温 48 句的原生未完成、网关截尾与首码', '',
           '以直连 B 启动后的 worker 终态 `complete=False` 和同次 `WARNING no EOS` 定义异常。下表仅按一次固定 48 句计数，复测不扩大样本量。时间均为 ms，活动采用 RMS > 0.010。绝对峰值为 int16 计数。', '']
    def table(headers,rows):
        lines.append('| '+' | '.join(headers)+' |')
        lines.append('|'+'---|'*len(headers))
        for row in rows:
            lines.append('| '+' | '.join(str(s).replace('|','\\|').replace('\n',' ') for s in row)+' |')
        lines.append('')
    def same(name,field):
        return sum(v[field] is True for v in d['compare'][name].values())
    def stats(name,run):
        items=list(run['rows'].values());end=run['terminals'];meta=[r['gateway'] for r in items if r['gateway']]
        return [name,'直连' if run['mode']=='direct' else '网关',sum(end.values()),end.get('ok',0),end.get('no_eos',0),sum(v for k,v in end.items() if k not in ('ok','no_eos')),
                sum(g['attempts']-1 for g in meta) if meta else '—',sum(g['tail_cut'] for g in meta) if meta else '—',same(name,'frame'),same(name,'pcm'),sum(r['asr'] is not None for r in items)]
    table(['批次','路径','尝试','完成','未完成','终态未知','重试次数','截尾句','同首帧','同 PCM','可用回读'],[stats(n,v) for n,v in runs.items()])
    for arm in ('CapP','C11'):
        if not any(r['arm']==arm and r['mode']=='holdout' for r in runs.values()):
            lines.append(f'- {arm} 缺完整控温网关 48 句，待测。')
    for n,why in d['pending'].items():
        lines.append(f'- {n} 暂不计入，{why}。')
    lines+=['','同首帧指与直连 B 同键首次尝试的 16 码相同。同 PCM 比较各路径最终输出 SHA-256。A 没有网关终态字段，原生完成性取自 worker。回读只认本批同键、同文本、同 PCM、分片覆盖完整、重采样指纹一致且 ASR 正常结束的有效活动音频。缺失时不推断读全或字错率。','',
            '## 九条异常和两条迟起音对照','',
            '直连 B 的帧数按实际返回统计。网关尝试栏逐次列出首码，✓ 表示完成，断为断管，静或停为 worker 主动止于未起音或停顿，限为未完成，错为请求异常。断、静、停、错均无原生完成结论。末两条为原生完成的迟起音对照。','']
    def detail(k):
        r=b[k];p=primary(r);g=gw[k];w=p.get('warn');
        return [k,p['first'],str(p['frames'])+('/'+str(w['budget_s'])+'s' if w else '/完成'),int(r['audio_ms']),
                f"{r['active5_ms']}/{r['active10_ms']}",value(r['lead5_ms'])+'/'+value(r['tail5_ms']),r['peak'],chain(g),result(g),f"{int(g['audio_ms'])}/{g['active5_ms']}"]
    table(['键','首码','帧/预算','PCM','活动 5/10','前/尾静 5','绝对峰值','B 网关逐次','网关','输出/活动 5'],map(detail,bad+extra))
    for arm in ('T23','A'):
        name=core[arm];differ=[k for k,r in d['compare'][name].items() if r['complete'] is not True]
        lines.append(f'- {name} 与 B 原生终态一致 {48-len(differ)}/48，首码一致 {same(name,"code")}/48。'+('差异键 '+', '.join(differ) if differ else ''))
    issues={x[0] for x in runs[core['B']]['issues']};limits=sum(primary(b[k])['at_budget'] for k in bad)
    lines+=[f'- B 音频探针标记 {len(issues)} 条，与 9 条未完成重叠 {len(issues.intersection(bad))} 条。漏报 {"、".join(sorted(set(bad)-issues))}，另报 {"、".join(sorted(issues-set(bad)))}。',
            f'- {limits}/9 未完成都到达 `ceil(预算秒数 × 12)` 帧。每帧 1920 个 24 kHz 样本。h_story01 预算 20 s，240 帧输出 19.2 s。警告中 `audio={primary(b["h_story01"])["warn"]["wall_s"]}s` 来自 worker 墙钟耗时。达到预算能解释返回边界，日志无法解释模型为何未及时结束。',
            '- 六条 5 ms 活动为零的 PCM 仍有低电平样本。h_entity01 和 h_neg04 仅首窗活动，B 交付各 5 ms，短于一个完整的 10 ms 窗。h_pause03 起音后留有约 15 秒尾静，网关已输出 1685 ms 后截尾，不能据活动推断剩余文本。','',
            '## 哪些判断可以复现','']
    sims=[r['replay'] for r in b.values()];scored=[s for s in sims if s['same_pcm'] is not None]
    lines+=[f'- 对直连 B 原 PCM 按真实 B 的 5 ms 窗、30 ms 预留、900 ms 无起音、1200 ms 停顿、180 ms 静音保留上限重放。首选通过、重试、截尾共 {sum(s["same_decision"] for s in sims)}/48 与网关一致。可比输出中 {sum(s["same_pcm"] for s in scored)}/{len(scored)} 逐字节一致。重试句未存网关初稿 PCM，仅能对照决策。',
            f'- B 有 {runs[core["gw"]]["terminals"].get("pipe",0)} 条断管。按发送顺序及全量尝试数归位，有正常终态时再对照日志文本前 24 字。无文本终态的尝试只能按顺序推定。6 条无活动原稿和 2 条迟起音在重试后均有活动且原生完成。改动标点与恢复同时出现，未做相同文本重试对照，无法识别标点的因果作用。',
            '- 直连 B 各首码的未完成比例中，'+ '，'.join(f'{c} 为 {v["no_eos"]}/{sum(v.values())}' for c,v in sorted(runs[core['B']]['first_code_counts'].items()))+'。首码 468 仍有 11 条完成，且多条重试仍以 468 完成。屏蔽该码会误伤并漏掉两条 439。相同首帧也不保证 PCM 一致。',
            '- 在 B 原始 PCM 上检查最近 10 个 5 ms 窗至少 4 窗活动，两条单窗短音均不通过。h_pause03 在 '+value(b['h_pause03']['confirm4_ms'])+' ms 已通过，仍需显式处理截尾。两条迟起音最终有活动，提前终止会放弃原稿。建议仅未发出音频时有限重试，已发出后记录不完整并避免整句重播。此处未验证新策略的延时或内容收益。','']
    for n,run in runs.items():
        if n in core.values():continue
        lines+=['## 新增对照 '+n,'']
        table(['键','逐次','终态','输出/活动 5','与 B 同 PCM'],[[k,chain(r),result(r),f"{int(r['audio_ms'])}/{r['active5_ms']}",'是' if d['compare'][n][k]['pcm'] else '否'] for k in bad+extra for r in [run['rows'][k]]])
    heard=[[n,k,r['asr']['heard']] for n,run in runs.items() for k,r in run['rows'].items() if k in bad+extra and r['asr'] is not None]
    if heard:
        lines+=['## 同 PCM 回读',''];table(['批次','键','回读文字'],heard)
    lines+=['## 复现','', '在评测根目录依次执行 `python3 -B -W error tts/fault17/test_faults.py` 和 `python3 -B -W error tts/fault17/audit_faults.py`。脚本只读归档，逐条日志行号、候选文本、首帧、终态、PCM 指纹及比对结果写入 [evidence.json](evidence.json)。','']
    return '\n'.join(lines)


def main():
    d=collect()
    outputs={'evidence.json':json.dumps(d,ensure_ascii=False,allow_nan=False,indent=2)+'\n','evidence.md':render(d)}
    for name,text in outputs.items():
        dest=HERE/name;temp=dest.with_suffix(dest.suffix+'.new');temp.write_text(text);temp.replace(dest)
        print(name,t.sha(dest))


if __name__=='__main__':
    main()
