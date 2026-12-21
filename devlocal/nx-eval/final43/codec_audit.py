"""Offline 48-input codec comparison. Run from nx-eval with python3 -B.

python3 -B final43/codec_audit.py --baseline-only final43/codec_f32
python3 -B final43/codec_audit.py final43/codec_report
python3 -B final43/codec_audit.py --verify final43/codec_report
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path as P
import sys
from unittest.mock import Mock, patch

import numpy as np

ROOT = P(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from direct18 import a, dist, load, pair, pct, sha, summarize
from playout import schedule

with patch.object(sys,'path',[str(ROOT/'apps/Edge28/gateway'),*sys.path]), \
     patch.dict(sys.modules,{k:Mock() for k in ('turn_detector','fastapi','httpx')}):
    from session_orchestrator import VoiceSession

ARMS={'F32':('hold33F32','clause33F32'),'D43':('hold43D','clause43D')}
RB={'rbhold33':['hold33F32'],'rbclause33':['clause33F32'],'rb43D':list(ARMS['D43'])}
PATHS={'direct':'直连','holdout':'网关单句'}
TTS_SOURCES=('tts/thermal.py','tts/heldout.py','tts/tts_probe.py','tts/clause_eval.py','tts/mandarin.py')
BASE_LIB='37ce5fbfa14f1958f869356037c3c316c275f2bf2371f1140174109ab553fa9f'
NEW_LIB='b56446d770493e5b36ca4ad2cf994613c159a3aa62499ec9c7cbae52634ca474'
ASR_LIB='a7260984359db047fd4e4c4e855cf5b7b0de308c3c6226c1e2f3bc52a2930bbf'
FLAGS=('missing_sentences','repeated_sentences','dropped_spans','repeated_phrases')


def need(ok, message):
    if not ok: raise ValueError(message)


def lines(p):return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def check_inputs(baseline):
    names=[*ARMS['F32'],'rbhold33','rbclause33']
    if not baseline:names.extend([*ARMS['D43'],'rb43D'])
    missing=[]
    for name in names:
        p=P('runs',name)
        if not p.is_dir():missing.append(str(p));continue
        files=['env.json','invocation.json','sha.json','memory.tsv','power.tsv']
        files+=['readback.jsonl','readback_summary.json','asr.log'] if name in RB else [
            'tts.log','thermal.jsonl','results.json','references.json']
        if name.startswith('hold'):files+=['heldout.json','plan.json']
        missing.extend(str(f) for f in [P(name+'.log'),*(p/k for k in files)] if not f.is_file())
    if missing:raise FileNotFoundError('归档未就绪，未生成报告。缺少 '+'、'.join(missing))


def frozen(files,baseline):
    pre=P('reports/evidence/hold48-pre.sha256');files.add(pre)
    for pair_ in pre.read_text().splitlines():
        digest,path=pair_.split();files.add(P(path));need(sha(P(path))==digest,'冻结输入变动 '+path)
    corpus=a.heldout.frozen()
    need(load(P('reports/evidence/hold48-pre.json'))==corpus and len(corpus['items'])==48,'冻结输入不一致')
    files.add(P('F32.json'))
    if not baseline:
        native=P('runs/native02TC8/sha.json'); files.update([native,P('TC8.json'),P('D43.json')])
        expected=load(P('F32.json'));expected.update({k:v for k,v in load(P('TC8.json')).items() if k!='APP_VARIANT'})
        expected.update(APXINF_QWEN3TTS_CODEC_BUCKETS='4,16,48',APXINF_QWEN3TTS_CODEC_SHARED_BUCKET='48',APXINF_TTS_PACK_FIXED_ROWS='1')
        need(expected==load(P('D43.json')) and load(native)[expected['TTS_LIB_DIR']+'/apxinf_py.so']==NEW_LIB,'D43 配置或 TC8 库不符')
    return corpus


def audit_run(name,arm,cmd,files):
    p=P('runs',name);log=P(name+'.log');inv=load(p/'invocation.json');env=load(p/'env.json'); hashes=load(p/'sha.json')
    kind='asr' if arm=='B' else 'tts';app='B' if kind=='asr' else 'Edge28';root=P(inv['app']).parents[1]
    need((inv['arm'],inv['parts'],inv['commands'],inv['app'])==(arm,kind,[cmd],str(root/'apps'/app)),name+' 调用不符')
    need(env.pop('RUN_DIR')==str(root/p) and env.pop('LLM_PID_FILE')==str(root/p/'llm.pid'),name+' 路径不符')
    required=[P('guard.py'),P('B.env'),P('readback/readback.py')]
    required+=list(P('apps',app).rglob('*.py'))+[P('apps',app,'web/index.html')]
    if kind=='tts':
        required.extend(map(P,TTS_SOURCES));required.append(P(arm+'.json'))
        need(load(P(arm+'.json')).items()<=env.items() and env['TTS_LIB_DIR']==env['QWEN3_TTS_LIB_DIR'],name+' 合成配置不符')
        pace=lines(p/'thermal.jsonl')
        need([r['index'] for r in pace]==list(range(1,49)) and all(10000<r['start_mC']<=75800 for r in pace),name+' 温控异常')
    for f in required:
        need(sha(f)==hashes.get(str(root/f)),name+' 源码不符 '+str(f));files.add(f)
    library=hashes[env['ASR_SO_DIR' if kind=='asr' else 'TTS_LIB_DIR']+'/apxinf_py.so']
    need(library=={'B':ASR_LIB,'F32':BASE_LIB,'D43':NEW_LIB}[arm],name+' 动态库不符')
    s=summarize(p)
    need(s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['extra_swap_MiB']<32
         and s['min_available_MiB']>(7500 if kind=='asr' else 6500) and f"reaped ['{kind}', 'probe']" in log.read_text(),name+' 健康检查失败')
    files.add(log);files.update(q for q in p.iterdir() if q.is_file())
    result=dict(library_sha256=library,kernel=inv['kernel'],**{k:s[k] for k in ('peak_C','extra_swap_MiB','min_available_MiB','exit_ok','safety_stop')})
    if kind=='tts':result.update(start_C=dist(t['start_mC']/1000 for t in pace),max_start_C=max(t['start_mC']/1000 for t in pace))
    return env,result


def readback(name,files,health):
    labels=RB[name];p=P('runs',name);cmd='readback/readback.py'+''.join(' --tts runs/'+k for k in labels)
    env,health[name]=audit_run(name,'B',cmd,files)
    report=load(p/'readback_summary.json');records=lines(p/'readback.jsonl')
    need(report['dry_run'] is False and report['script_sha256']==sha(P(a.decoder.__file__)) and
         report['asr_so_dir']==env['ASR_SO_DIR'] and report['asr_model_dir']==env['ASR_MODEL_DIR'],name+' 回读配置不符')
    expected=[];stats={}
    for label in labels:
        folder=P('runs',label); source=list(a.decoder.tts_items(folder));expected.extend(source)
        rows=[r for r in records if r['run']==str(folder)]
        need(len(rows)==48 and len(source)==48,label+' 回读数量不符')
        s=stats['tts:'+str(folder)]=a.decoder.summary(rows)
        s['groups']={k:a.decoder.summary([r for r in rows if r['group']==k]) for k in sorted({r['group'] for r in rows})}
    need(len(records)==len(expected) and report['runs']==stats,name+' 回读汇总不符')
    for target,r in zip(expected,records):
        need(all(r.get(k)==v for k,v in target.items()) and not r['excluded'],name+' 回读输入或顺序错误')
        if r['status']!='ok':continue
        data=P(target['file']).read_bytes(); x=np.frombuffer(data,'<i2')
        need(len(data)==r['expected_bytes'] and sha256(data).hexdigest()==r['expected_sha256']==r['pcm_sha256']
             and r['seconds']==len(x)/24000,name+' 回读音频错误 '+r['tag'])
        chunks=r['chunks'];need([(c['start_sample'],c['end_sample'],c['cut']) for c in chunks]==list(a.decoder.spans(x))
             and all(c.get('asr_input_sha256') and c.get('samples_16k') for c in chunks)
             and ''.join(c['text'] for c in chunks)==r['heard'] and r['score']==a.decoder.score(r['ref'],r['heard']),name+' 回读分段或评分不符')
    return env


def windows(x,record):
    if not len(x):return dict(onset_ms=None,end_ms=None,max_gap_ms=0,stall_ms=0,active_ms=0)
    spans,gaps,end=schedule([(t,1,2*n) for t,n in zip(record['arrivals_ms'],record['packet_samples'])])
    frames=x[:len(x)//240*240].reshape(-1,240).astype(float)/32768
    h=np.flatnonzero((frames*frames).mean(axis=1)>.01**2).tolist()
    def clock(pos):return next(t+(pos-a)/24 for a,b,t in spans if a<=pos<b)
    onset=next((clock(240*i) for i,j in zip(h,h[2:]) if j-i<=4 and
                not any(i*240<pos<(j+1)*240 for pos,_ in gaps)),None)
    holes=[dt for pos,dt in gaps if h and h[0]*240<pos<(h[-1]+1)*240]
    return dict(onset_ms=onset,end_ms=end,max_gap_ms=max(holes,default=0),stall_ms=sum(holes),active_ms=len(h)*10)


def boundary(x,packets):
    positions=np.cumsum(packets,dtype=np.int64)[:-1]
    values=x.astype(np.int32)
    return {int(i):int(values[i]-values[i-1]) for i in positions}


def waveform(x,y,sizes,other):
    # Compare the same sample offsets only. Never align or truncate unequal recordings.
    left,right=boundary(x,sizes),boundary(y,other)
    common=sorted(left.keys() & right.keys())
    z=dict(sample_delta=len(y)-len(x),same_packets=sizes==other,shared_boundaries=len(common),
           removed_boundaries=sorted(left.keys()-right.keys()),added_boundaries=sorted(right.keys()-left.keys()))
    if len(x)!=len(y):return z
    err=y.astype(np.int32)-x.astype(np.int32); nz=np.flatnonzero(err)
    power=float(np.sum(err.astype(float)**2));ref=float(np.sum(x.astype(float)**2))
    changes=[dict(sample=i,F32_step=left[i],D43_step=right[i],delta_abs=abs(right[i])-abs(left[i]))
             for i in common if left[i]!=right[i]]
    z.update(changed_samples=len(nz),first_difference=int(nz[0]) if len(nz) else None,
             peak_error_lsb=int(np.max(np.abs(err),initial=0)),rms_error_lsb=math.sqrt(power/len(x)) if len(x) else None,
             snr_db=10*math.log10(ref/power) if power and ref else None,
             changed_steps=changes,max_step_increase_lsb=max([0]+[c['delta_abs'] for c in changes]),
             max_step_decrease_lsb=min([0]+[c['delta_abs'] for c in changes]))
    return z


def attempts(p,raw,env,direct):
    log=(p/'tts.log').read_text().splitlines()
    need(sum(s.startswith('[q3tts] ready in ') for s in log)==sum(s.startswith('[q3tts] listening on ') for s in log)==1,p.name+' 启动异常')
    events=[s[8:] for s in log if s.startswith('[q3tts] ') and not s.startswith(('[q3tts] ready ','[q3tts] listening ','[q3tts] WARNING '))]
    need(sum('WARNING no EOS:' in s for s in log)==sum(s.endswith('complete=False') for s in events),p.name+' 缺失 EOS 警告不一致')
    v=VoiceSession.__new__(VoiceSession);retry_lines=[];out={};i=0
    with patch.dict(os.environ,env,clear=True):
        for r in raw['rows']:
            key=r['key'];text=raw['texts'][key];seq=[text];n=1
            if not direct:
                m=r['gateway'];seq=v._tts_robust_candidates(text);n=m.get('attempts')
                need(m.get('candidates')==seq and type(n) is int and 0<n<=len(seq),key+' 候选或尝试次数不一致')
                if not m.get('failed'):need(m.get('tts_text')==seq[n-1],key+' 最终候选不一致')
                retry_lines.extend(f'[gw-tts] retry clause=0 attempt={j+1}/{len(seq)} text={seq[j]!r} (no speech onset)' for j in range(n-1))
            states=[]
            for candidate in seq[:n]:
                need(i<len(events),key+' 缺少工作进程日志');line=events[i];i+=1
                if line.startswith('text='):
                    prefix='text='+repr(candidate[:24])+' chunks='
                    need(line.startswith(prefix) and line.endswith(('complete=True','complete=False')),key+' 工作进程候选不符')
                    if direct:need(int(line[len(prefix):].split()[0])==len(r['packet_samples']),key+' 直连分包数不一致')
                    state='eos' if line.endswith('complete=True') else 'no_eos'
                elif line.startswith('gateway stop=no-onset '):state='no_onset'
                elif line.startswith('gateway stop=stall '):state='stall'
                elif line.startswith('request failed: BrokenPipeError'):state='broken_pipe'
                elif line.startswith('request failed: '):state='worker_error'
                else:raise ValueError(key+' 未识别工作进程日志')
                states.append(state)
            out[key]=states
    need(i==len(events),p.name+' 额外工作进程请求')
    observed=[s for s in P(p.name+'.log').read_text().splitlines() if s.startswith('[gw-tts] retry ')]
    need(observed==retry_lines,p.name+' 重试日志不符')
    return out


def collect(p,mode,env,index,corpus,files):
    raw=load(p/'results.json'); direct=mode=='direct';texts=a.heldout.mapping(corpus,'text')
    need([r['key'] for r in raw['rows']]==list(texts) and all(r['round']==0 for r in raw['rows']),p.name+' 48 条录音缺失、重复或乱序')
    need({q.name for q in (p/'pcm').glob('*.pcm')}=={key+'_0.pcm' for key in texts},p.name+' PCM 文件集不符')
    work=attempts(p,raw,env,direct)
    if direct:
        with patch.dict(sys.modules,readback_report=a.rb): report=a.heldout.audit(p,[])
        need(report['attempts']==report['overall']['captured']==48 and not any('哈希不同' in t for t in report['notes']),p.name+' 直连尝试或程序不符')
        rows=report['rows']
    else:
        notes=[];rows=a.inspect(p,'holdout',index,notes);need(not notes,p.name+' 分句清单不完整')
    result=[]
    for r,u in zip(rows,raw['rows']):
        key=u['key'];path=p/'pcm'/(key+'_0.pcm');files.add(path)
        need(r['valid'] and r['key']==key and r['text']==texts[key] and r['sha256']==u['sha256'],key+' 音频或输入不符')
        x=np.fromfile(path,'<i2');states=work[key];meta=u.get('gateway',{})
        if direct:
            _,metrics=a.validate(path,u);r.update(metrics);r['silent']=not r['active5_ms'];r['flags']=[]
            a.attach(r,index,x)
            need(r['complete'] is None or r['complete']==(states[-1]=='eos'),key+' EOS 冲突')
        need(r['rb_status'] not in ('mismatch','ambiguous','missing'),key+' 回读记录失配')
        rb=index[p.name,key+'_0'][0][1];chunks=rb['chunks']
        if rb['status']=='ok' and not all(c.get('stopped_reason')=='eos' for c in chunks):
            r['rb_status']='non_eos'
            if not r['silent']:r.update(literal_score=None,spoken_score=None,score_basis='unknown')
        w=windows(x,u)
        need(not len(x) or (abs(w['end_ms']-r['web_end_ms'])<.001 and w['active_ms']==r['active10_ms']),key+' 分包排播不符')
        complete=states[-1]=='eos' and (r['complete'] is True if direct else r['meta_known'] and not (r['failed'] or r['tail_cut'] or meta.get('error') or meta.get('transport_error')))
        ok=bool(complete and w['active_ms']>=100 and w['onset_ms'] is not None and (direct or r['eligible']))
        steps=boundary(x,u['packet_samples']);score=r['spoken_score'];exact=score is not None and score['edits']==0
        z=dict(key=key,text=r['text'],spoken=r['spoken'],pcm=str(path),sha256=u['sha256'],samples=len(x),
               packet_samples=u['packet_samples'],arrivals_ms=u['arrivals_ms'],gateway=meta if not direct else None,
               issues=[msg for k,msg in raw['issues'] if k==key],worker=states,complete=complete,
               terminal_unknown=(r['complete'] is None if direct else not r['meta_known']) or states[-1] in ('broken_pipe','worker_error'),
               failed=r.get('failed'),tail_cut=r.get('tail_cut'),retries=len(states)-1,silent=r['silent'],
               first_ms=u['first_ms'],audio_ms=u['audio_ms'],total_ms=u['total_ms'],rtf=u['rtf'],
               clip_fraction=u['clip_fraction'],peak_lsb=int(np.max(np.abs(x.astype(np.int32)),initial=0)),
               max_boundary_lsb=max(map(abs,steps.values()),default=0),old_onset_ms=r.get('web_sustained_ms'),
               eligible=ok,fast=ok and w['onset_ms']<=1000 and w['max_gap_ms']<=300,
               rb_status=r['rb_status'],rb_non_eos=sum(c.get('stopped_reason')!='eos' for c in chunks),
               rb_fallback_cuts=sum(c['cut']=='low_energy_fallback' for c in chunks),heard=r.get('heard'),
               score_basis=r['score_basis'],literal_score=r['literal_score'],spoken_score=score,exact=exact,**w)
        result.append(z)
    need(len(result)==48,p.name+' 结果不足 48 句')
    return result


def rtf(rows):
    return sum(r['total_ms'] for r in rows)/sum(r['audio_ms'] for r in rows) if rows else None


def summary(rows):
    ok=[r for r in rows if r['eligible']]
    return dict(n=len(rows),eligible=len(ok),weighted_rtf=rtf(ok),
                first_ms=dist(r['first_ms'] for r in rows if r['first_ms'] is not None),
                **{k:dist(r[k] for r in ok) for k in ('onset_ms','total_ms','end_ms','max_gap_ms')},
                **{k:sum(bool(r[k]) for r in rows) for k in ('complete','terminal_unknown','failed','tail_cut','silent','fast','exact','clip_fraction')},
                fast_exact=sum(r['fast'] and r['exact'] for r in rows),long_gaps=sum(r['max_gap_ms']>300 for r in ok),
                retries=sum(r['retries'] for r in rows),retried=sum(r['retries']>0 for r in rows),
                worker=dict(Counter(s for r in rows for s in r['worker'])),readback=dict(Counter(r['rb_status'] for r in rows)),
                literal=a.scores(rows,'literal'),spoken=a.scores(rows,'spoken'),
                flagged={k:[r['key'] for r in rows if (r['spoken_score'] or {}).get(k)] for k in FLAGS},
                boundary_peak_lsb=max(r['max_boundary_lsb'] for r in rows),
                unusable=[r['key'] for r in rows if not r['eligible']],
                onset_revised=[r['key'] for r in rows if (r['old_onset_ms'] is None)!=(r['onset_ms'] is None) or
                               r['onset_ms'] is not None and abs(r['onset_ms']-r['old_onset_ms'])>.001])


def compare(left,right):
    need(len(left)==len(right)==48,'配对数量不符')
    pairs=[]
    for b,d in zip(left,right):
        need(all(b[k]==d[k] for k in ('key','text','spoken')),b['key']+' 输入配对不符')
        x,y=[np.fromfile(r['pcm'],'<i2') for r in (b,d)]
        z=waveform(x,y,b['packet_samples'],d['packet_samples'])
        changed=[k for k in ('eligible','complete','terminal_unknown','silent','failed','tail_cut','fast','exact','rb_status','heard','retries','worker','clip_fraction') if b[k]!=d[k]]
        for k in ('tts_text','candidates','error','transport_error'):
            if (b['gateway'] or {}).get(k)!=(d['gateway'] or {}).get(k):changed.append(k)
        both=b['eligible'] and d['eligible']
        delta={k:d[k]-b[k] for k in ('first_ms','onset_ms','total_ms','audio_ms','end_ms','rtf','max_gap_ms') if b[k] is not None and d[k] is not None}
        for label in ('spoken_score','literal_score'):
            if b[label] and d[label]:delta[label+'_edits']=d[label]['edits']-b[label]['edits']
        pairs.append(dict(key=b['key'],both_eligible=both,pcm_equal=b['sha256']==d['sha256'],changed=changed,delta=delta,**z))
    matched=[r for r in pairs if r['both_eligible']];same=[r for r in matched if r['pcm_equal']]
    def latency(rows):return {k:dist(r['delta'][k] for r in rows) for k in ('first_ms','onset_ms','total_ms','end_ms','max_gap_ms')}
    def keys(field,old,new):return [b['key'] for b,d in zip(left,right) if b[field]==old and d[field]==new]
    waves=[r for r in pairs if not r['sample_delta']];steps=[v for r in waves for v in r['changed_steps']]
    return dict(rows=pairs,both=len(matched),pcm_equal=sum(r['pcm_equal'] for r in pairs),same_pcm_eligible=len(same),
                all_eligible_delta_ms=latency(matched),same_pcm_delta_ms=latency(same),
                weighted_rtf=[rtf([r for r,pair_ in zip(group,pairs) if pair_['both_eligible']]) for group in (left,right)],
                changed={k:[r['key'] for r in pairs if k in r['changed']] for k in sorted({k for r in pairs for k in r['changed']})},
                transitions={k:dict(lost=keys(k,True,False),gained=keys(k,False,True)) for k in ('eligible','complete','fast','exact')},
                sample_length_changed=[r['key'] for r in pairs if r['sample_delta']],
                packet_layout_changed=[r['key'] for r in pairs if not r['same_packets']],
                equal_length=len(waves),changed_samples=sum(r['changed_samples'] for r in waves),
                max_error_lsb=max((r['peak_error_lsb'] for r in waves),default=None),
                max_row_rms_lsb=max((r['rms_error_lsb'] for r in waves if r['rms_error_lsb'] is not None),default=None),
                shared_steps=sum(r['shared_boundaries'] for r in waves),changed_steps=len(steps),
                increased_steps=sum(v['delta_abs']>0 for v in steps),decreased_steps=sum(v['delta_abs']<0 for v in steps),
                max_step_increase_lsb=max([0]+[v['delta_abs'] for v in steps]) if waves else None)


def audit(baseline):
    need(__debug__,'禁止以 -O 关闭依赖中的断言')
    check_inputs(baseline)
    files={P(__file__),P('final43/codec_test.py'),P('resources.py'),P('direct18.py'),P('playout.py'),P('readback/score.py'),P('final42/sound.py'),
           P('tts/extra/pcm_compare.py'),P(a.__file__),P(a.rb.__file__),P('final43/codec.sh')}
    corpus=frozen(files,baseline); health={};groups={};comparisons={}; envs={}
    names=list(RB)[:2] if baseline else list(RB)
    read_env=[readback(n,files,health) for n in names]
    need(all(v==read_env[0] for v in read_env),'回读环境漂移')
    index=a.rb.readbacks([P('runs',n) for n in names],[])
    for arm in (['F32'] if baseline else ['F32','D43']):
        for mode,name in zip(PATHS,ARMS[arm]):
            env,health[name]=audit_run(name,arm,'tts/thermal.py '+mode,files)
            need(env==envs.setdefault(arm,env),arm+' 合成路径环境漂移')
            rows=collect(P('runs',name),mode,env,index,corpus,files)
            groups[name]=dict(arm=arm,mode=mode,rows=rows,summary=summary(rows))
    need(len({r['kernel'] for r in health.values()})==1,'归档内核不一致')
    changes={}
    if not baseline:
        b,d=envs['F32'],envs['D43'];expected=dict(b,**load(P('D43.json')));expected['QWEN3_TTS_LIB_DIR']=expected['TTS_LIB_DIR']
        need(expected==d,'D43 存在计划外配置变化')
        changes={k:[b.get(k),d.get(k)] for k in d if b.get(k)!=d[k]}
        for i,mode in enumerate(PATHS):
            comparisons[mode]=compare(*(groups[ARMS[arm][i]]['rows'] for arm in ('F32','D43')))
    return dict(status='F32_only' if baseline else 'paired',health=health,configuration_delta=changes,
                groups=groups,comparisons=comparisons),files


def show(v):return '—' if v is None else str(round(v,6))
def ids(seq):return '、'.join(seq) or '无'


def markdown(data):
    paired=data['status']=='paired'
    md=['# 合成库与分桶配置核验','',
        'D43 同时更换合成库、将分桶改为 4 / 16 / 48、共享桶改为 48，并开启固定行打包、读取切片，尾帧参数设为 8。下文只比较整组配置，单次配对不能隔离各项贡献。' if paired else
        '**本报告仅核对 F32 基线，未纳入 D43 测量。**','',
        '每条路径按同一冻结顺序输入 48 句。直连为原文单试，网关调用真实的逐句合成方法，可以按原规则重试。两条路径均未运行整段对话。','',
        '首包覆盖有返回包的输入。首声、总耗时、断流和加权 RTF 只计终态完整、至少 100 ms 活动并检出持续首声的可用句。排播首次和断供后增加 20 ms，首声要求 50 ms 内至少三个完整 10 ms 活动窗，首窗开始至第三窗结束不得断流。断流统计到最后活动窗结束。RTF 为总耗时之和除以音频时长之和。时间单位 ms，双值为中位数 / 最近秩 P95。','',
        '|路径|配置|可用|首包|首声|总耗时|加权 RTF|长断流句|限时合格|回读一致|两项均过|',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for g in data['groups'].values():
        s=g['summary'];md.append('|'+ '|'.join(map(str,[PATHS[g['mode']],g['arm'],s['eligible'],pair(s['first_ms']),pair(s['onset_ms']),pair(s['total_ms']),show(s['weighted_rtf']),s['long_gaps'],s['fast'],s['exact'],s['fast_exact']]))+'|')
    md+=['','限时合格要求首声 ≤ 1 秒且最长断流 ≤ 300 ms。最后三列覆盖全部 48 句。回读一致按预定读法零编辑计算，无声按整句删除，回读未知不算一致。识别器固定为 B，回读仅用于筛查，不能确认听感或真实播放完成。','',
         '## 失败、分句完整性和回读','',
         '|归档|终态不完整 / 未知|静音 / 截尾|重试句 / 额外尝试|无起音停止 / 断管|回读正常|字面 / 预定读法 CER|缺句 / 重句 / 漏段 / 重复短语|削波句|分包最大跳变 LSB|',
         '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name,g in data['groups'].items():
        s=g['summary']; w=s['worker'];md.append('|'+ '|'.join(map(str,[name,f"{48-s['complete']-s['terminal_unknown']} / {s['terminal_unknown']}",f"{s['silent']} / {s['tail_cut']}",f"{s['retried']} / {s['retries']}",f"{w.get('no_onset',0)} / {w.get('broken_pipe',0)}",s['readback'].get('ok',0),pct(s['literal']['full_cer'])+' / '+pct(s['spoken']['full_cer']),' / '.join(str(len(s['flagged'][k])) for k in FLAGS),s['clip_fraction'],s['boundary_peak_lsb']]))+'|')
    md+=['','工作日志无请求 ID，按顺序、候选前 24 字及分包等字段交叉验证。断管不能证明全程静音。缺句与漏段按预定读法的编辑对齐筛查，同一句可能命中多项。','']
    for name,g in data['groups'].items():
        s=g['summary'];md.append(f"- {name} 有 {len(s['unusable'])} 句不可用（{ids(s['unusable'])}），完整窗修正 {len(s['onset_revised'])} 句首声（{ids(s['onset_revised'])}）。")
    for mode,p in data['comparisons'].items():
        md+=['',f'## {PATHS[mode]}配对','',f"差值取 D43 减 F32，负值表示耗时缩短。两端可用 {p['both']} 句，同一批句的加权 RTF 从 {show(p['weighted_rtf'][0])} 变为 {show(p['weighted_rtf'][1])}。",'',
             '|配对范围|句数|首包差|首声差|总耗时差|排播结束差|最大断流差|','|---|---:|---:|---:|---:|---:|---:|']
        for label,count,field in [('两端可用',p['both'],'all_eligible_delta_ms'),('两端可用且 PCM 相同',p['same_pcm_eligible'],'same_pcm_delta_ms')]:
            md.append(f'|{label}|{count}|'+ '|'.join(pair(v) for v in p[field].values())+'|')
        md+=['',f"全部 48 句中 {p['pcm_equal']} 句 PCM 逐字节一致。长度改变的句子为 {ids(p['sample_length_changed'])}。分包布局变化的句子为 {ids(p['packet_layout_changed'])}。",'',
             f"仅比较 {p['equal_length']} 句等长波形，逐样本不移位。共有 {p['changed_samples']} 个样本发生变化，最大绝对差 {show(p['max_error_lsb'])} LSB，单句最大均方根差 {show(p['max_row_rms_lsb'])} LSB。",'',
             f"在 {p['shared_steps']} 个相同采样位置的分包边界上，前后样本有符号差发生变化 {p['changed_steps']} 次。绝对跳变增大 {p['increased_steps']} 次，减小 {p['decreased_steps']} 次，最大增量 {show(p['max_step_increase_lsb'])} LSB。自然声波也有跳变，该数值不能单独判断爆音。",'']
        for k,label in [('eligible','可用'),('complete','完整终态'),('fast','限时合格'),('exact','回读一致')]:
            t=p['transitions'][k];md.append(f"- {label}句数减少 {len(t['lost'])} 句（{ids(t['lost'])}），新增 {len(t['gained'])} 句（{ids(t['gained'])}）。")
        for k,label in [('tts_text','最终候选'),('retries','重试次数'),('heard','回读转写'),('tail_cut','截尾状态'),('silent','静音状态'),('failed','失败标志'),('terminal_unknown','终态未知'),('rb_status','回读状态')]:
            if p['changed'].get(k):md.append(f"- {label}在以下句子发生变化。{ids(p['changed'][k])}。")
    md+=['','## 校验与健康','', '各归档已核对程序及动态库清单、命令、温控和进程退出。逐句核对 PCM、分包时序、24 → 16 kHz 回读分段、重采样摘要及评分。动态库依赖归档 SHA256，未提取板上二进制复算。','',
         '|归档|峰值 °C|最低可用 MiB|新增交换 MiB|库 SHA256 前 12 位|','|---|---:|---:|---:|---|']
    for key,h in data['health'].items():md.append(f"|{key}|{h['peak_C']:.3f}|{h['min_available_MiB']:.1f}|{h['extra_swap_MiB']:.1f}|`{h['library_sha256'][:12]}`|")
    return '\n'.join(md)+'\n'


def dumps(data):return json.dumps(data,ensure_ascii=False,allow_nan=False,indent=1)+'\n'


def verify(out):
    files=load(out/'checksums.json')
    need({os.path.relpath(out/f,ROOT) for f in ('report.md','rows.json')}<=files.keys(),'输出清单不完整')
    for p,h in files.items():need(sha(P(p))==h,'摘要不符 '+p)
    print('校验通过',len(files),'项')


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('out',type=P,nargs='?')
    modes=parser.add_mutually_exclusive_group();modes.add_argument('--baseline-only',action='store_true');modes.add_argument('--verify',action='store_true')
    args=parser.parse_args();out=args.out or P('final43/codec_f32' if args.baseline_only else 'final43/codec_report')
    need(P.cwd().resolve()==ROOT,'请在 nx-eval 根目录运行')
    if args.verify:return verify(out)
    need(not out.exists(),'输出目录已存在，请指定新目录')
    data,files=audit(args.baseline_only);md=markdown(data);rows=dumps(data)
    out.mkdir(parents=True);(out/'report.md').write_text(md);(out/'rows.json').write_text(rows)
    files.update(out.iterdir());manifest={os.path.relpath(f,ROOT):sha(f) for f in sorted(files)}
    (out/'checksums.json').write_text(dumps(manifest));verify(out);print(md)


if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,TypeError,AssertionError,IndexError) as exc:
        sys.exit('核验未完成。'+str(exc))
