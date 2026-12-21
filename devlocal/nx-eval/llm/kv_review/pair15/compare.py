#!/usr/bin/env python3
"""Offline matched turns. One slot per arm and catalog ID. Never execute a board client."""
import argparse
from collections import defaultdict
import hashlib
import importlib.util
import itertools
import json
from pathlib import Path
import re
import shlex
from statistics import median
import sys
import wave

sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import voice_turns as vt
from long09_review import RUN,ROOT,load,rows,hashfile,require,number

BASELINES=('Ah','A28')
FIXED=('B','C11')
ARMS=BASELINES+FIXED
GROUPS=('s1','s2')
CASES={x['id']:x for x in load(ROOT/'catalog.json') if x['group'] in GROUPS}
IDS={g:[k for k,v in CASES.items() if v['group']==g] for g in GROUPS}
require(all(len(v)==14 for v in IDS.values()),'expected two 14-turn sessions')
PATTERN=re.compile(r'([A-Za-z0-9_-]+)-turns(?:-(01|02))?')
TIMES=('ttft_ms','ttfa_ms','voice_ms')


def choose(candidates,options):
    """Prefer a complete block over overlapping split measurements. Never union two runs of one session."""
    preferences={}
    for item in options:
        arm,sep,prefix=item.partition('=')
        require(arm in ARMS and arm not in preferences and sep and re.fullmatch(r'[A-Za-z0-9_-]+',prefix),'use --source ARM=PREFIX once per arm')
        preferences[arm]=prefix
    selection={}
    skipped=[]
    for arm in ARMS:
        available=sorted(k for k in candidates if k[0]==arm)
        if arm in preferences:
            key=(arm,preferences[arm])
            require(key in candidates,'no archive for '+str(key))
        elif available:
            # Only choose automatically for a unique best candidate, e.g. warm14B vs matchB.
            def score(k):return 3 if None in candidates[k] else len(candidates[k])
            best=max(map(score,available))
            winners=[k for k in available if score(k)==best]
            require(len(winners)==1,f'ambiguous {available}, set --source {arm}=PREFIX')
            key=winners[0]
        else:continue
        parts=candidates[key]
        selected=[parts[None]] if None in parts else [parts[k] for k in sorted(parts)]
        selection[arm]=selected
        skipped.extend(p.name for k in available for p in candidates[k].values() if p not in selected)
    return selection,sorted(skipped)


def roster(found,baseline='auto'):
    require(baseline in ('auto','both',*BASELINES),'invalid baseline')
    if baseline=='auto':
        selected=tuple(a for a in BASELINES if a in found)
    elif baseline=='both':selected=BASELINES
    else:selected=(baseline,)
    return selected+FIXED


def discover(options,baseline='auto'):

    candidates=defaultdict(dict)
    ignored=[]
    for path in sorted(RUN.glob('*-turns*')):
        m=PATTERN.fullmatch(path.name)
        if not m or not path.is_dir():continue
        inv=load(path/'invocation.json')
        arm=inv['arm']
        if arm not in ARMS:continue
        if arm in BASELINES and baseline in BASELINES and arm!=baseline:
            ignored.append(path.name)
            continue
        candidates[arm,m[1]][m[2]]=path
    selected,skipped=choose(candidates,options)
    return selected,sorted(skipped+ignored)


def check_groups(records,part):
    groups=GROUPS if part is None else (GROUPS[int(part)-1],)
    require([r['id'] for r in records]==[i for g in groups for i in IDS[g]] and
            all(r['group']==CASES[r['id']]['group'] and r['eos'] is False for r in records),'duplicate, incomplete, displaced or EOS inputs')


def paced(path,data):
    starts=rows(path/'starts.jsonl')
    require(len(starts)==len(data),'paced starts count')
    for i,(x,y) in enumerate(zip(data,starts)):
        require(all(x[k]==y[k] for k in ('tag','id','eos')) and 10000<y['temp_mC']<=75800 and
                y['avail_kib']>2400*1024 and y['wait_s']>=0 and (not i or y['start']>starts[i-1]['start']),
                f'paced starts mismatch line {i+1}')
    return starts


def legacy(data):
    """Ac sends no seq or per-clause failure fields. Preserve unknowns in the output."""
    group=None
    for r in data:
        finals=vt.decoded(r)  # validate original mirror *before* deriving any values
        if group!=r['group'] or group not in GROUPS:seq=0
        group=r['group']
        seq+=1
        for e in finals:
            require('seq' not in e['metrics'],'unexpected Ac sequence, review schema')
            e['metrics']['seq']=seq
        if finals:r['metrics']['seq']=seq
        for _,e in r['events']:
            if e['type']=='tts_clause':e.setdefault('failed',None)
        if r['error'] or r['multi_epoch'] or len(r['asr'])!=1 or len(finals)!=1:group=None


def engine(path,app):
    # Use a private copy of the analyzer namespace. The original module and archives remain untouched.
    spec=importlib.util.spec_from_file_location('pair15_voice',vt.__file__)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    def plan(label,inv,catalog,data):
        require(len(inv['commands'])==1,'one voice invocation required')
        cmd,*args=shlex.split(inv['commands'][0])
        require(cmd in ('voice.py','paced14/voice.py'),'unknown voice client')
        # The paced wrapper delegates argv unchanged to voice.main after each cooling check.
        vt.plan(label,dict(inv,commands=[shlex.join(['voice.py']+args)]),catalog,data)
        if app=='Ac':legacy(data)
    module.plan=plan
    return module.analyze(path)


def identity(path,arm,wrapped):
    config=ROOT/(arm+'.json')
    overrides=load(config) if config.is_file() else {}
    app=overrides.get('APP_VARIANT',arm)
    needed=['B.env','voice.py','catalog.json',f'apps/{app}/gateway/session_orchestrator.py']
    if config.is_file():needed.append(config.name)
    if wrapped:needed+=['paced14/voice.py','meeting10/meeting_probe.py']
    env,inv,binary=vt.inventory(path,needed)
    root=Path(env['RUN_DIR']).parents[1]
    require(inv['arm']==arm and Path(inv['app'])==root/'apps'/app and all(env.get(k)==v for k,v in overrides.items()),'wrong arm/app/configuration')
    sha=load(path/'sha.json')
    files=[env['LLM_BIN'],env['ASR_SO_DIR']+'/apxinf_py.so',env['TTS_LIB_DIR']+'/apxinf_py.so']
    signatures={k:sha[k] for k in files}
    signatures.update({k:v for k,v in sha.items() if '/apps/' in k})
    signature=[{k:v for k,v in env.items() if k not in ('LLM_PID_FILE','RUN_DIR')},signatures,wrapped]
    return app,hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()


def unique(records):
    out={}
    for x in records:
        require(x['id'] not in out,'duplicate final or overlapping session '+x['id'])
        out[x['id']]=x
    return out


def history(x):
    if x.get('history_messages') is None:return '未知'
    if x['orphan']:return '孤立助手'
    if x['seq']==1:return '首轮'
    return '追加' if x['append'] else '裁剪'


def annotate(label,arm,app,raw,steps,audit):
    records=unique(audit['records'])
    out=[]
    history_log=[]
    for i,r in enumerate(raw,1):
        if r['group'] not in GROUPS:continue
        ident=r['id']
        rec=records.get(ident)
        x=dict(rec or {},id=ident,group=r['group'],arm=arm,label=label,line=i,ref=r['ref'],expected=r['expect'],excluded=r.get('exclude') or [],
               input_asr=r['asr'],seq_origin='connection_order' if app=='Ac' else 'event',
               paced=steps[i-1] if steps else None,followup=IDS[r['group']][0]!=ident,
               source=rec['source'] if rec else 'missing',error=r['error'])
        if rec:
            require(rec['line']==i,'wrong final mapping')
            if app=='Ac':
                x['audio_ok']=None if x['audio_ok'] else False
                x['clean']=None if x['clean'] else False
                if not x['failed']:x['failed']=None
                if not x['tail_cut']:x['tail_cut']=None
            x['counter_delta']=x['gap_hits']+int(x['hit']) if x['hit'] is not None else None
            if x['hit'] is None:x['gap_hits']=None
            x['history']=history(x)
            x['commit']=('未提交' if r['metrics'].get('history_uncommitted') else
                         x.get('history_status') or ('推定完整' if x['history_messages'] is not None else '未知'))
            if x['seq']==1:history_log=[]
            n=x['history_messages']
            x['sources']=None
            if n is not None:
                require(0<n<=len(history_log)+1,'unreconstructable preceding history')
                prior=history_log[len(history_log)+1-n:]
                def matches(words,role):
                    return [turn for who,turn,text in prior if who==role and any(w in text for w in words)]
                x['sources']=[dict(target=words,user=matches(words,'user'),assistant=matches(words,'assistant'),
                                   current=any(w in x['asr'] for w in words),reply=any(w in x['reply'] for w in words))
                              for words in r['expect']]
                x['assistant_only']=[q['target'] for q in x['sources'] if q['assistant'] and not q['user'] and not q['current']]
            history_log.extend([('user',ident,x['asr']),('assistant',ident,x['reply'])])
            # Evidence of previous lexical sources, not a semantic classifier.
            x['current_any']=any(w in x['asr'] for group in r['expect'] for w in group) if r['expect'] else None
        out.append(x)
    return out


def read_archive(path,arm):
    part=PATTERN.fullmatch(path.name)[2]
    raw=rows(path/'voice.jsonl')
    check_groups(raw,part)
    inv=load(path/'invocation.json')
    wrapped=shlex.split(inv['commands'][0])[0]=='paced14/voice.py'
    app,signature=identity(path,arm,wrapped)
    steps=paced(path,raw) if wrapped else None
    audit=engine(path,app)
    out=annotate(path.name,arm,app,raw,steps,audit)
    provenance={k:audit[k] for k in ('label','arm','binary','voice_sha256','gw_sha256','llm_sha256','policy','inputs',
                    'aligned','connections','gw_stages','issues','last_counter','min_model_calls','missing_finals')}
    provenance.update(signature=signature,app=app,wrapped=wrapped,sha_starts=hashfile(path/'starts.jsonl') if wrapped else None)
    return provenance,out


def p50(values):return round(median(values),2) if values else None


def stats(data):
    reported=[x for x in data if x.get('hit') is not None]
    active=[x for x in reported if x['reason']!='disabled']
    hits=[x for x in active if x['hit']]
    def count(key):return sum(x.get(key) is True for x in data)
    def times(group):
        return {k:dict(n=len(v),p50=p50(v)) for k in TIMES for v in [[x[k] for x in group if number(x.get(k))]]}
    return dict(n=len(data),model=sum(x['source']=='model' for x in data),local=sum(x['source']=='local' for x in data),
                missing=sum(x['source']=='missing' for x in data),reported=len(reported),active=len(active),
                hits=len(hits) if reported else None,cached=sum(x['cached'] for x in hits) if reported else None,
                hit_prompt=sum(x['prompt'] for x in hits) if reported else None,
                delta=sum(x['counter_delta'] for x in reported) if reported else None,
                gaps=sum(x['gap_hits'] for x in reported) if reported else None,
                lexical_n=sum(x.get('lexical') is not None for x in data),lexical=count('lexical'),
                past_n=count('past_user_present'),past=sum(x.get('past_user_present') is True and x['lexical'] is True for x in data),
                history_n=sum(x.get('history_messages') is not None for x in data),append=count('append'),orphan=count('orphan'),
                audio_n=sum(x.get('audio_ok') is not None for x in data),audio=count('audio_ok'),clean=count('clean'),
                shadow_extra=sum(x.get('shadow_extra') or 0 for x in data) if any(x.get('shadow_extra') is not None for x in data) else None,
                timings=times(data),model_timings=times([x for x in data if x['source']=='model']),hit_timings=times(hits))


def paired(left,right,ids):
    both=[(left[k],right[k]) for k in ids if k in left and k in right and left[k]['source']==right[k]['source']=='model']
    same=[(x,y) for x,y in both if x['asr']==y['asr']]
    def delta(pairs):
        out={}
        for k in TIMES:
            values=[(x['id'],y[k]-x[k]) for x,y in pairs if number(x[k]) and number(y[k])]
            out[k]=dict(ids=[i for i,_ in values],n=len(values),median_right_minus_left=p50([d for _,d in values]))
        return out
    return dict(model_pairs=len(both),same_asr=len(same),same_text=sum(x['reply']==y['reply'] for x,y in same),
                all=delta(both),matched_asr=delta(same),matched_asr_hits=delta([(x,y) for x,y in same if y['hit']]))


def build(options=(),baseline='auto'):
    selected,skipped=discover(options,baseline)
    arms_used=roster(selected,baseline)
    archive=[]
    index={}
    for arm in arms_used:
        records=[]
        signatures=set()
        for path in selected.get(arm,[]):
            info,items=read_archive(path,arm)
            signatures.add(info['signature'])
            archive.append(info)
            records.extend(items)
        require(len(signatures)<=1,'version/configuration drift between shards '+arm)
        index[arm]=unique(records)
    sessions={}
    for g,ids in IDS.items():
        arms={}
        for arm,mapping in index.items():
            data=[mapping[k] for k in ids if k in mapping]
            arms[arm]=dict(all=stats(data),followups=stats([x for x in data if x['followup']])) if data else None
        pairs={f'{a}/{b}':paired(index[a],index[b],ids[1:]) for a,b in itertools.combinations(arms_used,2)}
        sessions[g]=dict(arms=arms,pairs=pairs,turns=[dict(id=k,ref=CASES[k]['ref'],arms={a:index[a].get(k) for a in arms_used}) for k in ids])
    return dict(arms=list(arms_used),available=list(selected),baseline=baseline,archives=archive,skipped=skipped,sessions=sessions)


def show(v):
    if v is None:return '—'
    if type(v) is bool:return '是' if v else '否'
    if type(v) is float:return f'{v:.2f}'
    return str(v).replace('|','\\|').replace('\n',' ')


def row(*values):return '| '+' | '.join(map(show,values))+' |'
def head(names):return [row(*names.split()),row(*(['---']*len(names.split())))]
def joined(*items):return ' / '.join(map(show,items))
def frac(n,d):return f'{n}/{d}' if d else None


def timing(metric,delta=False):
    key='median_right_minus_left' if delta else 'p50'
    return joined(*(show(metric[t][key])+' ('+str(metric[t]['n'])+')' if metric[t]['n'] else None for t in TIMES))


def link(label,name,text,line=None):
    path=RUN/label/name
    return '['+text+']('+path.as_uri()+(f'#L{line}' if line else '')+')'


def render(result):
    out=['# '+'、'.join(result['arms'])+' 真实语音同轮对照','',
         ('尚无 Ah 或 A28 多轮归档，暂不计算混合对照。' if not any(a in result['available'] for a in BASELINES) else '对照按实测版本分别展示，Ah 与 A28 互不替代缺失的会话。'),'',
         '每个版本每轮只占一个位置。缺批记作空缺，缺少回执记作未报告。所有时延单位为毫秒，汇总显示中位数和括号内样本量。','',
         *head('归档 版本 网关 方式 KV策略 输入数 连接数 对齐 最后累计 模型调用下界 异常项')]
    for r in result['archives']:
        out.append(row(link(r['label'],'voice.jsonl',r['label']),r['arm'],r['app'],'逐轮准入' if r['wrapped'] else '普通',
                       {'unreported':'未报告','disabled':'关闭'}.get(r['policy'],r['policy']),r['inputs'],r['connections'],r['aligned'],
                       r['last_counter'],r['min_model_calls'],len(r['issues'])))
    if not result['archives']:out.append(row('无归档',*([None]*10)))
    out+=['',('未计入的重叠或未选批次有 '+'、'.join(result['skipped'])+'。' if result['skipped'] else '没有跳过其他候选批次。'), '',
          '后文三列时延均依次为最终模型请求 TTFT、网关轮末至首包 TTFA、客户端最后一包输入至估计可听帧。累计增量按服务进程连续差分，差额为增量减该最终事件的命中数。音频项依据分句标志和录音检查，Ac 网关无分句失败字段。', '']
    for g,group in result['sessions'].items():
        arms=group['arms']
        missing=[a for a in arms if arms[a] is None]
        out+=[f'## {g} · '+('个人事实与更正' if g=='s1' else '学习计划与更正'),'',
              ('缺批版本为 '+'、'.join(missing)+'。' if missing else '所列版本齐全。'),'']
        if not any(arms.values()):continue
        out+=head('版本 输入 模型/本地/缺回复 最终命中/开启KV续轮 复用/命中输入 全会话增量/差额 文字词面 旧用户词面 追加/孤立 音频通过 续轮模型时延')
        for a,t in arms.items():
            if t is None:continue
            q=t['all'];f=t['followups']
            out.append(row(a,q['n'],joined(q['model'],q['local'],q['missing']),frac(f['hits'],f['active']),frac(f['cached'],f['hit_prompt']),
                           joined(q['delta'],q['gaps']),frac(q['lexical'],q['lexical_n']),frac(q['past'],q['past_n']),joined(q['append'],q['orphan']),
                           frac(q['audio'],q['audio_n']),timing(f['model_timings'])))
        out+=['','同轮差值按右版减左版计算，负数表示右版更快。限定续轮、双方都是模型最终回复、两边识别文本完全相同。若配置、温度、历史或推测不同，差值无法单独归因于 KV。','']
        pairs=[(k,p) for k,p in group['pairs'].items() if p['model_pairs']]
        if pairs:
            out+=head('左/右 共同模型轮 同识别 同识别且同回复 配对时延差 右侧最终命中子集差')
            for k,p in pairs:out.append(row(k,p['model_pairs'],p['same_asr'],p['same_text'],timing(p['matched_asr'],True),timing(p['matched_asr_hits'],True)))
        else:out.append('尚无共同模型续轮，暂不计算版本差值。')
        out+=['','逐轮的“事实”依次为回复词面通过、旧用户词面齐全且本轮没给出任何目标词、当前识别含任一目标词。历史列记录当前输入的可重建情况。', '',
              *head('题号 版本 网关 来源 最终KV 复用/输入 累计/增量/差额 TTFT/TTFA/可听 事实 历史 音频 识别 回复')]
        for turn in group['turns']:
            for a,x in turn['arms'].items():
                if x is None:continue
                src=link(x['label'],'voice.jsonl',turn['id'],x['line'])
                gw=link(x['label'],'gw.log',str(x['gw_line']),x['gw_line']) if x.get('gw_line') else None
                if x['source']=='missing':
                    out.append(row(src,a,gw,'无最终回复',*([None]*7),str(x['input_asr']),x.get('error')))
                    continue
                audio='失败' if x['failed'] else '尾截' if x['tail_cut'] else {True:'通过',False:'异常',None:'缺标志'}[x['audio_ok']]
                reason={'unreported':'未报告','disabled':'关闭','local':'本地','unknown':'未知'}.get(x['reason'],x['reason'])
                hist=x['history']+(' · '+x['commit'] if x['commit'] not in ('推定完整','未知') else '')
                if x.get('assistant_only'):hist+=' · 仅助手含'+ '、'.join('/'.join(words) for words in x['assistant_only'])
                out.append(row(src,a,gw,x['source'],reason,joined(x['cached'],x['prompt']),joined(x['counter'],x['counter_delta'],x['gap_hits']),
                               joined(*(x[k] for k in TIMES)),joined(x['lexical'],x['past_user_present'],x['current_any']),hist,audio,x['asr'],x['reply']))
        out+=['']
    out+=['## 解释边界','',
          '- 每个版本可使用两个分片或同一进程的两段会话。后者在 s2 重新建立连接并清空历史，累计命中继续沿用服务计数。各段的额外命中只定位到回执间隔，不能归属某个推测任务。',
          '- 未报告 KV 用量的旧服务无法仅靠时延判断是否复用。计入模型调用下界的只有模型最终用量和累计额外命中。',
          '- 词面核对按语料中的分组和排除词执行，不识别否定、归属或新旧冲突。旧用户词面只查可见窗口，较近助手也可能复述过。历史可重建不代表已核对服务实际输入 ID。',
          '- 单轮音频通过不保证整会话无中断。尾截或失败的测量仍保留，Ac 网关的轮序依据连接与输入顺序推导。打开题号可查原始事件。','']
    return '\n'.join(out)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--baseline',default='auto',choices=('auto','both',*BASELINES),help='use actual Ah and/or A28 archives, never relabel input')
    ap.add_argument('--source',action='append',default=[],metavar='ARM=PREFIX',help='select one prefix for this arm, e.g. B=matchB')
    ap.add_argument('--json',action='store_true',help='show structured evidence instead of Markdown')
    ap.add_argument('--write',action='store_true',help='regenerate comparison.md in this directory')
    ap.add_argument('--complete',action='store_true',help='exit nonzero on missing sessions, missing finals or unaligned logs')
    args=ap.parse_args()
    try:result=build(args.source,args.baseline)
    except (ValueError,KeyError,TypeError,IndexError,OSError,wave.Error) as exc:ap.error(str(exc))
    if args.write:(HERE/'comparison.md').write_text(render(result))
    if args.json:print(json.dumps(result,ensure_ascii=False,indent=2))
    elif not args.write:print(render(result),end='')
    incomplete=not any(a in result['available'] for a in BASELINES) or any(not all(s['arms'].values()) for s in result['sessions'].values()) or any(not r['aligned'] or r['missing_finals'] for r in result['archives'])
    return int(args.complete and incomplete)


if __name__=='__main__':raise SystemExit(main())
