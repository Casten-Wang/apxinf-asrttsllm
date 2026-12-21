"""Read-only evidence analysis. Run python3 -B tts/transfer15/transfer.py from nx-eval."""
import ast
import hashlib
import wave
import json
import os
from pathlib import Path
import re
import shlex
import statistics
import sys
from unittest.mock import patch

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUNS = ROOT/'runs'
FB = 'FB2Trial07'
APPS = dict(A='A', B='B', T23='C', Z23='Z', CapP='Cap', C11='Interrupt')
GW, WK, SP = 'gateway/session_orchestrator.py', 'workers/qwen3_tts_server.py', 'gateway/clause_splitter.py'
METHODS = ('_tts_stream_clause', '_tts_stream_clause_robust', '_tts_robust_candidates',
           '_tts_robust_clean_text', '_tts_sanitize_text', '_make_clause_splitter', '_run_full_turn',
           '_spec_tts_loop', '_run_adopted_spec', '_run_llm_and_tts', 'send_audio')
PREFIX = ('APXINF_TTS', 'APXINF_QWEN3TTS', 'TTS_', 'QWEN3_TTS_', 'CLAUSE_', 'EDGE_TTS')
SCOPE = {'tts/mandarin.py':'lang', 'tts/thermal.py direct':'direct', 'tts/thermal.py holdout':'holdout',
         'tts/clause_eval.py dev':'gwdev', 'tts/clause_eval.py holdout':'gwhold', 'tts/heldout.py':'early'}
LABELS = dict(lang='直连开发', direct='控温直连留出', holdout='控温网关留出', gwdev='网关开发', gwhold='网关留出', early='直连留出', voice='整轮',fallback='FB2 网关开发')

def check(ok, why):
    if not ok:
        raise ValueError(why)

def read(path):
    return json.loads(path.read_bytes())

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def pin():
    paths = {}
    for line in (HERE/'inputs.sha256').read_text().splitlines():
        digest, name = line.split('  ')
        check(name not in paths and sha(ROOT/name)==digest, '锁定输入变化 '+name)
        paths[name] = digest
    return paths

PINNED = pin()
sys.path[:0] = [str(ROOT/'tts/cap_review'), str(ROOT/'tts/fallback'), str(ROOT)]
import paired_tts as pt
import pair
import resources


def profile(env):
    return {k:v for k,v in env.items() if k.startswith(PREFIX)}


def projected(arm):
    # Read literal overrides from the non-A branch, never execute the guard.
    cfg = dict(line.split('=',1) for line in (ROOT/'B.env').read_text().splitlines() if line)
    branch = next(x for x in ast.parse((ROOT/'guard.py').read_bytes()).body if isinstance(x,ast.If))
    if arm=='A':
        for k in list(cfg):
            if k.startswith(('CLAUSE_NEXT','CLAUSE_CONT','TTS_RETRY','TTS_TEXT','TTS_TRIM')):
                del cfg[k]
        cfg.update(TTS_LIB_DIR='/home/wwxq/.nx16g/backup_sota_20261215/tts_nodev_shift',
                   CLAUSE_FIRST_MIN_CHARS='2', CLAUSE_FIRST_MAX_CHARS='6',
                   APXINF_QWEN3TTS_MAX_WINDOW='16',APXINF_TTS_PREFILL_GRAPH_BUCKETS='1')
    else:
        cfg.update({kw.arg:ast.literal_eval(kw.value) for kw in branch.orelse[0].value.keywords})
    if arm not in ('A','B'):
        cfg.update(read(ROOT/(arm+'.json')))
    check(cfg.get('APP_VARIANT',arm)==APPS[arm], '配置与应用不符 '+arm)
    cfg.update(QWEN3_TTS_LIB_DIR=cfg['TTS_LIB_DIR'], APXINF_TTS_MODEL_DIR=cfg['TTS_MODEL_DIR'],
               APXINF_QWEN3TTS_VOICEPACK=cfg['TTS_VOICEPACK'], QWEN3_TTS_HOST='127.0.0.1',QWEN3_TTS_PORT='18404',
               TTS_URL='http://127.0.0.1:18403', TTS_STREAM_ADDR='127.0.0.1:18404',TTS_STREAM_SR='24000')
    return profile(cfg)


def session(app):
    """Compile only literal local text methods, avoiding any gateway initialization."""
    base = ROOT/'apps'/app
    cls = next(n for n in ast.parse((base/GW).read_bytes()).body if isinstance(n, ast.ClassDef) and n.name=='VoiceSession')
    methods = {x.name:hashlib.sha256(ast.dump(x).encode()).hexdigest() for x in cls.body
               if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef)) and (x.name in METHODS or x.name.startswith('_tts_'))}
    if app=='A':
        return None,methods
    keep = {'_make_clause_splitter', '_tts_robust_candidates', '_tts_robust_clean_text', '_tts_clause_candidates',
            '_tts_clause_text','_tts_clause_base','_tts_sanitize_text','_tts_punct_clean','_tts_terminal_safe'}
    cls.body = [n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in keep]
    ns = dict(re=re,os=os,List=list)
    exec(compile((base/SP).read_bytes(),str(base/SP),'exec'),ns)
    exec(compile(ast.Module(body=[cls],type_ignores=[]),str(base/GW),'exec'),ns)
    return ns['VoiceSession'](),methods


def replay(sess, text, chunks):
    sp = sess._make_clause_splitter()
    parts = [v for delta in chunks for v in sp.feed(delta)]
    tail = sp.flush()
    if tail:
        parts.append(tail)
    check(parts or not text, '异常空分句')
    return [[str(part),bool(getattr(part,'needs_continuation',False)),sess._tts_robust_candidates(part)] for part in parts]


def variants():
    corpora = {key:pt.base.clause_eval.corpus(key)[0] for key in ('dev','holdout')}
    check([len(v) for v in corpora.values()]==[24,48], '计划数有误')
    corpora['counterexamples'] = dict(multiply='3*4等于12。', compare='5>=3。', list='* 牛奶\n* 面包', time='请在12:35出发。')
    result = {}
    for arm,app in APPS.items():
        folder=ROOT/'apps'/app
        s,methods=session(app)
        cfg=projected(arm)
        item=result[arm]=dict(app=app,env=cfg,methods=methods,
                files={f:sha(folder/f) for f in (GW,WK,SP)},corpora={})
        with patch.dict(os.environ,cfg,clear=True):
            for scope,texts in corpora.items():
                data=item['corpora'][scope]={}
                for key,text in texts.items():
                    if arm=='A':
                        data[key]=dict(input=text,candidates=[text])
                        continue
                    # The outer candidate method catches exceptions from this helper. Check it independently.
                    check(s._tts_clause_candidates(text),'空候选 '+key)
                    data[key]=dict(input=text,candidates=s._tts_robust_candidates(text),
                                   whole=replay(s,text,[text]),chars=replay(s,text,text))
    for arm in ('Z23','CapP'):
        a,c=result[arm],result['C11']
        check(a['files'][WK]==c['files'][WK] and a['env']==c['env'], 'worker 或计划 TTS 配置发生变化 '+arm)
        for method in METHODS[:3]:
            check(a['methods'][method]==c['methods'][method], '网关核心变化 '+method)
    comparisons={}
    for left,right in [('A','B'),('B','T23'),('T23','Z23'),('Z23','CapP'),('Z23','C11'),('CapP','C11')]:
        a,b=result[left],result[right]
        diffs=comparisons[left+'→'+right]={}
        for scope in corpora:
            x,y=a['corpora'][scope],b['corpora'][scope]
            diffs[scope]={f:[k for k in x if x[k][f]!=y[k][f]] for f in x[next(iter(x))] if f!='input'}
            diffs[scope]['primary']=[k for k in x if x[k]['candidates'][0]!=y[k]['candidates'][0]]
    return result,comparisons


def verify_file(hashes,path):
    check(hashes.get(str(pair.NX/path))==PINNED[path], '归档指纹不符 '+path)


def identity(folder, variants, mode):
    inv,env,h = [read(folder/k) for k in ('invocation.json','env.json','sha.json')]
    arm = inv['arm']
    var = variants[arm]
    app='apps/'+var['app']
    check(inv['app']==str(pair.NX/app) and env.get('APP_VARIANT',arm)==var['app'], '应用与配置不匹配')
    check(profile(env)==var['env'] and env['RUN_DIR']==str(pair.NX/'runs'/folder.name), 'TTS 配置或运行路径不符 '+folder.name)
    check(len(inv['commands'])==1 and ((mode=='voice' and inv['parts']=='all' and inv['commands'][0].startswith('voice.py '))
           or (inv['parts']=='tts' and SCOPE.get(inv['commands'][0])==mode)), '运行范围不符')
    files = [app+'/'+f for f in var['files']]+['B.env']
    if arm not in ('A','B'):
        files.append(arm+'.json')
    files.append(inv['commands'][0].split()[0])
    if mode!='voice':
        files.append('tts/tts_probe.py')
    if mode in ('gwdev','gwhold','holdout','direct'):
        files.extend(['tts/clause_eval.py','tts/heldout.py','tts/mandarin.py'])
    for f in files:
        verify_file(h,f)
    lib=h[env['TTS_LIB_DIR']+'/apxinf_py.so']
    check(re.fullmatch('[0-9a-f]{64}',lib),'动态库指纹无效')
    return dict(arm=arm,mode=mode,invocation=inv,native=lib,guard=h[str(pair.NX/'guard.py')],
                checked_files=files,health=resources.summarize(folder))


def discover():
    selected = {}
    for p in sorted(RUNS.glob('*/invocation.json')):
        inv=read(p)
        if inv['arm'] not in APPS or len(inv['commands'])!=1:
            continue
        cmd = inv['commands'][0]
        if cmd in SCOPE:
            selected[p.parent.name]=SCOPE[cmd]
        elif cmd.startswith('voice.py ') and (inv['arm'] in ('CapP','C11','Z23') or p.parent.name=='fitB03'):
            selected[p.parent.name]='voice'
    for arm in ['langA','langB','langT23','hold08B','hold08T23','clause09A','gwHold06Z23','gwBdev02','gwZdev02','fitCap06']:
        check(arm in selected,'缺失已知运行 '+arm)
    return selected


def valid_health(h):
    return h['exit_ok'] and not h['safety_stop'] and h['min_available_MiB']>=2150 and h['extra_swap_MiB']<=64 and h['peak_C']<=85


def verified_sources(names):
    notes=[]
    idx,digests=pt.transcripts(RUNS,names,notes)
    info={}
    for src,digest in digests.items():
        p=Path(src).parent
        inv,env,h=[read(p/f) for f in ('invocation.json','env.json','sha.json')]
        verify_file(h,'readback/readback.py')
        commands=[shlex.split(x) for x in inv['commands']]
        check(inv['parts']=='asr' and all(cmd[0]=='readback/readback.py' for cmd in commands),'回读运行范围不符')
        targets=[cmd[i+1] for cmd in commands for i,k in enumerate(cmd) if k=='--tts']
        health=resources.summarize(p)
        info[src]=dict(sha256=digest,inv=inv,targets=targets,asr_lib=h[env['ASR_SO_DIR']+'/apxinf_py.so'],
                 asr_model=env['ASR_MODEL_DIR'],health=health)
    for (name,tag),items in idx.items():
        for loc,item in items:
            src=loc.rsplit('#',1)[0]
            rec=info[src]
            check(item['run'] in rec['targets'] and item['file']==str(Path(item['run'])/'pcm'/(tag+'.pcm')), '回读来源或路径不符 '+loc)
            if name.startswith(FB):
                check(valid_health(rec['health']), 'FB2 回读未通过保护记录检查')
                if item.get('status')=='ok':
                    check(all(c.get('asr_input_sha256') and c.get('samples_16k') for c in item['chunks']), '缺回读输入指纹')
    check(not notes, '回读来源校验失败 '+str(notes[:4]))
    return idx,info,notes


def check_gateway(g,candidates,enabled=False):
    check(candidates and g['candidates']==candidates,'候选次序不符')
    native=g.get('onset_retry_v1',False)
    check(type(native) is bool and (enabled or not native), '意外的原生重试开关')
    check(type(g['attempts']) is int and 1<=g['attempts']-native<=len(candidates),'尝试次数与候选不符')
    check(type(g['failed']) is bool and type(g['tail_cut']) is bool,'状态缺失')
    check(g['tts_text']==candidates[g['attempts']-native-1],'末次送入文本不符')


def transcript(row):
    return row['valid'] and row.get('rb_status')=='ok' and row['silent'] is False


def quality(rows, mode='literal'):
    scores=pt.base.scores(rows,mode)
    scores['macro']=statistics.mean(r[mode+'_score']['cer'] for r in rows) if rows else None
    return scores


def summarize(rows,gateway):
    ok = [r for r in rows if r['valid']]
    def weighted(group):
        group=[r for r in group if r['audio_ms']>0]
        return sum(r['total_ms'] for r in group)/sum(r['audio_ms'] for r in group) if group else None
    def done(r):
        if gateway:
            g=r['gateway']
            if any(r.get(k) is None for k in ('failed','tail_cut','retries')):
                return None
            return not (r['failed'] or r['tail_cut'] or g.get('error') or g.get('transport_error'))
        return r.get('complete')
    strict=[r for r in ok if done(r) and r.get('raw_sustained_ms') is not None and r['active10_ms']>=100]
    failed=[r for r in ok if done(r) is False or r['active10_ms']<100]
    timing={}
    for f in ('first_ms','raw_voice_ms','raw_sustained_ms'):
        values=[r[f] for r in ok if r.get(f) is not None]
        timing[f]=dict(n=len(values),stats=pt.stats(values))
    scored=[r for r in ok if transcript(r)]
    total=sum(r['total_ms'] for r in ok)
    return dict(n=len(ok),plan=len(rows),strict=len(strict),known=sum(done(r) is not None for r in ok),
            zero=sum(r['active10_ms']==0 for r in ok), ten=sum(r['active10_ms']==10 for r in ok),
            short=sum(r['active10_ms']<100 for r in ok),
            retries=sum(r['retries'] for r in ok if r.get('retries') is not None) if gateway else None,
            tail_cut=sum(bool(r.get('tail_cut')) for r in ok) if gateway else None,
            failed=sum(done(r) is False for r in ok),failed_keys=[r['key'] for r in failed],
            failed_cost=sum(r['total_ms'] for r in failed)/total if total else None,timing=timing,
            all_rtf=weighted(ok),strict_rtf=weighted(strict),readback=quality(scored),spoken=quality(scored,'spoken'),
            unknown_rb=[r['key'] for r in ok if not transcript(r)])


def archival(folder,mode,variants,idx):
    before=pt.manifest(folder,mode)
    result=identity(folder,variants,mode)
    arm=result['arm']
    if mode=='voice':
        src=folder/'voice.jsonl'
        before[str(src)]=sha(src)
        voice=[]
        for line in src.read_text().splitlines():
            r=json.loads(line)
            clauses=[ev for _,ev in r['events'] if ev['type']=='tts_clause']
            voice.append(dict(id=r['id'],error=r['error'],clauses=len(clauses),source=(r.get('metrics') or {}).get('reply_source')))
        check(before[str(src)]==sha(src),'整轮读取期间变化')
        return dict(**result,voice=voice,manifest=before)
    notes=[]
    if mode in ('lang','direct','holdout'):
        check(folder.name.endswith(arm),'控温或开发标签不符 '+folder.name)
        report=pt.load(folder,mode,folder.name[:-len(arm)],idx)
        rows=report['rows']
        result['probe_info']=report['source']
    elif mode=='early':
        result['probe_info'],rows=pt.direct.load(folder,idx,False,notes)
    else:
        rows=pt.base.inspect(folder,'dev' if mode=='gwdev' else 'holdout',idx,notes)
    data=read(folder/'results.json')
    check([x['key'] for x in data['rows']]==list(data['texts'])[:len(data['rows'])], '缺行或乱序')
    valid=[r for r in rows if r['valid']]
    check(len(valid)==len(data['rows']), '已录 PCM 或元数据校验失败 '+folder.name)
    gateway=mode in ('gwdev','gwhold','holdout')
    if gateway and arm!='A':
        scope='dev' if mode=='gwdev' else 'holdout'
        ref=variants[arm]['corpora'][scope]
        for r in valid:
            check_gateway(r['gateway'],ref[r['key']]['candidates'])
        result['c11_same_candidates']=[r['key'] for r in valid if r['gateway']['candidates']==variants['C11']['corpora'][scope][r['key']]['candidates']]
    check(before==pt.manifest(folder,mode),'读取期间存档发生改变')
    return dict(**result,notes=notes,manifest=before,metrics=summarize(rows,gateway),
                complete=valid_health(result['health']) and len(valid)==len(rows),
                rows=[{k:r.get(k) for k in ('key','sha256','valid','active10_ms','gateway','complete','raw_sustained_ms','total_ms','audio_ms','rb_status','rb_source','literal_score','spoken_score','flags')} for r in rows])


def sequence(log,rows):
    """Each row may have a native attempt only immediately after its first stop."""
    parts=log.split('[q3tts] listening on 127.0.0.1:18404')
    check(len(parts)==2 and parts[0].count('prefill code=')==1,'预热不唯一')
    events=[]
    for line in parts[1].splitlines():
        if 'prefill code=' in line:
            events.append(('code',int(line.split('prefill code=')[1])))
        elif '[q3tts] onset_retry_v1' in line:
            check(line=='[q3tts] onset_retry_v1 same_text=1','协议日志异常')
            events.append(('retry',True))
        elif '[tts-onset]' in line:
            m=re.fullmatch(r'\[tts-onset\] original=468 next=(\d+)(?: margin=[+0-9.eE-]+)?',line)
            check(m is not None,'原生首码日志异常')
            events.append(('change',int(m[1])))
        elif line.startswith('[q3tts] gateway stop='):
            events.append(('stop',line.split('stop=')[1].split()[0]))
        elif line.startswith('[q3tts] text='):
            events.append(('text',ast.literal_eval(line.split('text=',1)[1].split(' chunks=')[0])))
    def pop(kind):
        check(events and events[0][0]==kind, '无法对齐 worker 日志 '+kind)
        return events.pop(0)[1]
    changes={}
    for r in rows:
        g=r['gateway']
        attempts=list(g['candidates'])
        if g.get('onset_retry_v1'):
            attempts.insert(1,attempts[0])
        codes=[]
        for i,text in enumerate(attempts[:g['attempts']]):
            change=None
            if i==1 and g.get('onset_retry_v1'):
                pop('retry')
                if events and events[0][0]=='change':
                    change=pop('change')
            code=pop('code')
            codes.append(code)
            if change is not None:
                check(0<=change<2048 and change!=468 and change==code,'原生首码与 prefill 不符')
                changes[r['key']]=change
            if events and events[0][0]=='stop':
                why=pop('stop')
                check(why=='no-onset' or i==g['attempts']-1 and g['tail_cut'],'异常停止原因')
            else:
                check(pop('text')==text[:24],'worker 文本前缀与候选不符')
                check(not (i==0 and g.get('onset_retry_v1')), '首轮未停止却重试')
        check(codes==r['prefill_codes'], '预填充首码记录不匹配')
    check(not events,'无法归属的 worker 日志')
    return changes


def build():
    import stage_pair
    folder=RUNS/(FB+'Build')
    digest=hashlib.sha256(pair.payload_text().encode()).hexdigest()
    rec=pair.receipt(FB,digest)
    meta=read(folder/'pair.json')
    check(rec==meta['build'] and sha(folder/'payload.sha256')==digest,'构建载荷不符')
    check((folder/'outputs.sha256').read_text().strip()==rec['sha256']+'  '+rec['lib'],'库摘要与构建不符')
    check(meta['arms']==[FB+'Off',FB+'On'],'不匹配的开关组')
    inv=read(folder/'invocation.json')
    check(inv['arm']=='W23' and inv['parts']=='none' and inv['app']==str(pair.NX/'apps/W') and len(inv['commands'])==1,'构建调用不符')
    cmd=inv['commands'][0].split()
    check(cmd[1:]==[FB,FB,digest,'new'] and re.fullmatch('tts/fallback/'+FB+'/payload[a-f0-9]+/stage_pair.py',cmd[0]),'构建命令不符')
    for name,cfg in stage_pair.configs(ROOT,FB,Path(rec['lib'])).items():
        check(read(folder/(name+'.json'))==cfg, 'FB2 外部配置变更')
    for name in ['inputs.sha256','patched.sha256']:
        check(sha(folder/name)==sha(pair.HERE/name),'构建输入变化')
    return dict(**meta,probe=str(Path(cmd[0]).with_name('probe.py')),health=pair.health(folder.name))


def fb_arm(folder,enabled,meta,idx):
    before=pt.manifest(folder,'fallback')
    health=pair.health(folder.name)
    inv,h=read(folder/'invocation.json'),read(folder/'sha.json')
    for path in ('tts/mandarin.py','tts/tts_probe.py','guard.py','B.env'):
        verify_file(h,path)
    check(h[str(pair.NX/(folder.name+'.json'))]==sha(RUNS/(FB+'Build')/(folder.name+'.json')), '配置指纹不符')
    check(inv['commands'][0].split()[0]==meta['probe'],'探针载荷路径变化')
    obs=pair.evidence(folder,enabled,meta['build'],meta['app'])
    report=pt.load(folder,'fallback',FB,idx)
    check(report['summary']['valid']==24 and obs[2]['prefill_aligned'],'PCM 验证失败或预填充次数异常')
    session_w,_=session('W')
    with patch.dict(os.environ,obs[0],clear=True):
        for r in obs[1]['rows']:
            check_gateway(r['gateway'],session_w._tts_robust_candidates(obs[1]['texts'][r['key']]),enabled)
    check(all(r['rb_status'] not in ('ambiguous','mismatch') for r in report['rows']), 'FB2 回读重复或身份不符')
    changes=sequence((folder/'tts.log').read_text(),obs[1]['rows'])
    check(before==pt.manifest(folder,'fallback'),'FB2 存档变化')
    return obs,dict(report=report,health=health,changes=changes,events=obs[2],metrics=summarize(report['rows'],True))


def fb_pair(arms,evidence,sources):
    a,b=[arms[k]['report'] for k in ('Off','On')]
    compared=pair.compare(evidence['Off'],evidence['On'])
    timings=pt.paired(a,b,'fallback')
    # pt.paired's conservative proxy treats silent PCM as deletion. Keep that separate from actual ASR.
    for key in ('literal','spoken'):
        timings.pop(key)
    both=[(x,y) for x,y in zip(a['rows'],b['rows']) if transcript(x) and transcript(y)]
    identities={(s['asr_lib'],s['asr_model'],s['inv']['arm']) for p in both for r in p for s in [sources[r['rb_source'].rsplit('#',1)[0]]]}
    check(len(identities)<=1,'ASR 回读条件不同')
    asr=[quality([p[i] for p in both]) for i in (0,1)]
    for detail,x,y in zip(compared['pairs'],a['rows'],b['rows']):
        detail['readback']=[dict(status=r['rb_status'],source=r.get('rb_source'),heard=r.get('heard') if transcript(r) else None,
                                edits=r['literal_score']['edits'] if transcript(r) else None) for r in (x,y)]
    return dict(native=compared,paired=timings,readback=asr,rb_keys=[x['key'] for x,y in both],
                cer_change=asr[1]['observed_cer']-asr[0]['observed_cer'] if both else None)


def fallback(idx,sources):
    if not (RUNS/(FB+'Build')).exists():
        check(not any((RUNS/(FB+k)).exists() for k in ('Off','On')),'FB2 独立构建凭证缺失')
        return dict(arms={},pending=['Build','Off','On'])
    meta=build()
    arms,evidence,pending={},{},[]
    for suffix in ('Off','On'):
        folder=RUNS/(FB+suffix)
        if not folder.exists():
            pending.append(suffix)
            continue
        evidence[suffix],arms[suffix]=fb_arm(folder,suffix=='On',meta,idx)
    return dict(build=meta,arms=arms,pending=pending,compare=None if pending else fb_pair(arms,evidence,sources))


def voice_rows(name):
    folder=RUNS/name
    ns=dict(np=pt.base.np)
    body=[n for n in ast.parse((ROOT/'voice.py').read_bytes()).body if isinstance(n,ast.FunctionDef) and n.name in ('levels','playback')]
    exec(compile(ast.Module(body=body,type_ignores=[]),'voice.py','exec'),ns)
    items={}
    for line in (folder/'voice.jsonl').read_text().splitlines():
        r=json.loads(line)
        check(not (r['error'] or r['barge'] or r['multi_epoch'] or r['compromised']) and r['id'] not in items,'整轮存在异常或重复')
        with wave.open(str(folder/(r['tag']+'.wav')),'rb') as f:
            check((f.getnchannels(),f.getframerate(),f.getsampwidth())==(1,24000,2),'WAV 格式不符')
            raw=f.readframes(f.getnframes())
        pos,packets=0,[]
        for t,e,n in r['timeline']:
            check(n>0 and n%2==0,'WAV 分包不符')
            packets.append((t,e,24000,raw[pos:pos+n]))
            pos+=n
        check(pos==len(raw),'整轮 WAV 与时间轴长度不符')
        calc=ns['playback'](packets)
        check(all(r[key]==calc[key] for key in ('voice_ms','stall_ms','active_ms','pcm_ms','timeline')),'整轮排播复核失败')
        clauses=[[ev[k] for k in ('text','attempts','failed','tail_cut')] for _,ev in r['events'] if ev['type']=='tts_clause']
        items[r['id']]=dict(tag=r['tag'],input_sha256=r['sha256'],reply=r['reply'],clauses=clauses,
                voice_ms=calc['voice_ms'],stall_ms=calc['stall_ms'],sha256=hashlib.sha256(raw).hexdigest(),pcm=raw)
    return items


def shared_voice(archives):
    left,right='fitCap06','fitC11v13'
    if right not in archives:
        return None
    for name,arm in [(left,'CapP'),(right,'C11')]:
        check(archives[name]['arm']==arm and valid_health(archives[name]['health']),'整轮身份或保护记录不符')
    a,b=voice_rows(left),voice_rows(right)
    check(list(a)==list(b)==['w00_weather','w03_fruits','n02_short_command','w_30s'],'整轮顺序不符')
    rb=RUNS/'rbCap06'
    source=rb/'readback.jsonl'
    items={}
    if source.exists():
        inv=read(rb/'invocation.json')
        check(inv['parts']=='asr' and inv['commands']==['readback/readback.py --voice runs/fitCap06'] and valid_health(resources.summarize(rb)),'回读范围不符')
        verify_file(read(rb/'sha.json'),'readback/readback.py')
        for line in source.read_text().splitlines():
            x=json.loads(line)
            check(x['tag'] not in items and x['run']=='runs/fitCap06' and x['kind']=='voice','整轮回读身份不符')
            items[x['tag']]=x
    rows=[]
    for key,x in a.items():
        y=b[key]
        check(x['input_sha256']==y['input_sha256'],'整轮输入摘要不同')
        raw=x.pop('pcm')
        same=raw==y.pop('pcm')
        rec=dict(id=key,CapP=x,C11=y,same_pcm=same,same_reply=x['reply']==y['reply'],same_clauses=x['clauses']==y['clauses'])
        item=items.get(x['tag'])
        if item and item['status']=='ok' and not item['excluded']:
            check(item['ref']==x['reply'] and item['pcm_sha256']==x['sha256'] and item['expected_bytes']==len(raw),'整轮参考或 PCM 不符')
            check(item['file']=='runs/fitCap06/'+x['tag']+'.wav','整轮 WAV 路径不符')
            offset=0
            for chunk in item['chunks']:
                end=chunk['end_sample']
                check(offset==chunk['start_sample']<end and chunk['stopped_reason']=='eos','整轮 ASR 分片异常')
                decoded=pt.base.decoder.resample(pt.base.np.frombuffer(raw[2*offset:2*end],'<i2'))
                check(hashlib.sha256(decoded).hexdigest()==chunk['asr_input_sha256'] and len(decoded)==2*chunk['samples_16k'],'整轮 ASR 输入不符')
                offset=end
            check(offset*2==len(raw) and ''.join(c['text'] for c in item['chunks'])==item['heard'],'整轮回读缺片')
            rec.update(heard=item['heard'],score=pt.base.rb.score(x['reply'],item['heard']),reusable=same and rec['same_reply'])
        rows.append(rec)
    return dict(rows=rows,source_sha256=sha(source) if source.exists() else None)


def fmt(n,digits=1):
    return '—' if n is None else f'{n:.{digits}f}'


def timing(metric):
    stats=metric['stats'] if 'stats' in metric else metric['delta']
    return (fmt(stats['p50'])+'/'+fmt(stats['p95'])+' ('+str(metric['n'])+')') if stats else '—'


def table(lines,headers,rows):
    lines.extend(['','| '+' | '.join(headers)+' |','|'+'---|'*len(headers)])
    for row in rows:
        check(len(row)==len(headers),'表列数不符')
        lines.append('| '+' | '.join(str(v).replace('|','\\|').replace('\n',' ') for v in row)+' |')
    lines.append('')


def quality_cell(q):
    return f"{q['n']} 句，{q['edits']}/{q['ref_chars']}" if q['n'] else '待回读'


def fb_text(f):
    lines=['## FB2Trial07 独立试验', '', 'W23 补丁单句探针，固定 24 句，所有输入均按第 0 句处理。每臂单独校验应用、动态库、开关、候选顺序、日志及 PCM。此处未启用 C11 的起音确认，也没有真实打断或跨句负载。']
    if 'build' in f:
        b=f['build']
        lines.append(f"构建收据的库、worker、网关摘要依次为 `{b['build']['sha256'][:12]}`、`{b['app'][WK][:12]}`、`{b['app'][GW][:12]}`。")
    rows=[]
    for k in ('Off','On'):
        if k not in f['arms']:
            rows.append([k,'待测']+['—']*8)
            continue
        a=f['arms'][k]
        m,e=a['metrics'],a['events']
        rows.append([k,f"{m['strict']}/{m['plan']}",f"{m['zero']}/{m['ten']}/{m['short']}",f"{m['failed']}/{m['tail_cut']}",
                     f"{m['retries']}/{len(e['ack'])}/{len(a['changes'])}",timing(m['timing']['first_ms']),timing(m['timing']['raw_voice_ms']),timing(m['timing']['raw_sustained_ms']),fmt(m['strict_rtf'],3),quality_cell(m['readback'])])
    table(lines,['开关','严格','0/10/<100 ms','失败/截尾','重试/原生确认/换码','首包','首活跃','持续首响','严格 RTF','有效 ASR，编辑/字符'],rows)
    for key,arm in f['arms'].items():
        retried=arm['report']['summary']['retries']['positive']
        lines.append(f"{key} 重试句 {', '.join(retried) or '无'}。原生换码按日志顺序与预填充首码核对，{arm['changes'] or '无换码'}。")
    cmp=f.get('compare')
    if not cmp:
        lines.extend(['',f"{', '.join(f['pending'])} 待测。暂无双臂差值、恢复率或配对回读结论。"])
        return lines
    t,n=cmp['paired'],cmp['native']
    lines.extend(['',f"两臂 {t['matched']} 对。{len(t['same'])} 对 PCM 相同。无原生触发却发生 PCM 或元数据差异的键为 {', '.join(n['nontriggered_drift']) or '无'}。",
             f"共同严格可用的持续首响差值 On 减 Off 为 {timing(t['strict']['raw_sustained_ms'])}。首包差值为 {timing(t['strict']['first_ms'])}。"])
    q=cmp['readback']
    if cmp['rb_keys']:
        lines.append(f"同条件真实回读共同覆盖 {len(cmp['rb_keys'])}/24。Off {quality_cell(q[0])}，On {quality_cell(q[1])}，合并字符错误率差值 {100*cmp['cer_change']:+.2f} 个百分点。")
    else:
        lines.append('共同通过核验的回读为 0/24，配对 CER 待测。')
    rows=[]
    for row in n['pairs']:
        a,b=row['readback']
        def heard(x):
            return x['heard'] if x['heard'] is not None else '— '+x['status']
        rows.append([row['key'],row['primary'],row['off']['attempts'],row['on']['attempts'],'是' if row['ack'] else '否',
                     str(row['codes'][0])+' → '+str(row['codes'][1]),'同' if row['same_pcm'] else '异',heard(a),heard(b)])
    table(lines,['键','首选','关次数','开次数','原生重试','首码','PCM','关回读','开回读'],rows)
    lines.append('一次顺序试验无法排除热状态和运行顺序影响。触发重试、首码变化、持续起音和回读都不能单独证明内容完整或自然度提升。')
    return lines


def render(result):
    v,a,d=result['variants'],result['archives'],result['differences']
    lines=['# TTS 单句可转用范围与实测核对','','在 nx-eval 目录执行 `python3 -B -W error tts/transfer15/transfer.py`。只读本机归档，更新本目录下两份报告。源码或归档验证失败时命令非零退出，先前报告不代表此次复核通过。',
           '', '## CapP 与 C11 的边界','']
    for arm in ('CapP','C11'):
        seen=[(name,r) for name,r in a.items() if r['arm']==arm and r['mode'] in ('holdout','gwhold')]
        if not seen:
            lines.append(arm+' 网关 48 句留出待测。')
        for name,r in seen:
            m=r['metrics']
            lines.append(f"{arm} 网关留出 {name} 实录 {m['n']}/48，和 C11 候选顺序相符 {len(r['c11_same_candidates'])}/{m['n']}，{'完整批次' if r['complete'] else '未通过完整批次检查'}。")
    lines.extend(['', 'Z23、CapP、C11 的 worker 字节、TTS 计划配置、网关单句流及重试主方法一致。控制输入为单个字符串时，冻结 48 句和开发 24 句的候选与顺序逐项复核如下。只有同一语料、配置、二进制和协议下的单句行为可作旁证。CapP 或 Z23 的任何计时和失败率都不能登记为 C11 实测。',
            '', '留出探针直接调用单句生成器，固定句序号 0，跳过 LLM、分句器、WebSocket 发送和端侧预缓冲。真实请求还涉及语音识别、投机生成、打断、历史提交和网络。权重和音色包仅核对了路径，归档没有完整内容哈希。',
            '', '## 六组源码、配置和归档原生库', '', 'SHA-256 仅展示前八位。源码和环境来自锁定版本，原生库由各臂归档记录，完整值见机器可读报告。'])
    rows=[]
    for arm,x in v.items():
        env=x['env']
        lib=sorted(set(r['native'] for r in a.values() if r['arm']==arm))
        check(len(lib)<=1,'同一 arm 出现多种原生库 '+arm)
        rows.append([arm,x['app'],*[x['files'][k][:8] for k in (WK,GW,SP)],lib[0][:8] if lib else '待测',
                    '/'.join(env['APXINF_QWEN3TTS_'+k] for k in ('STREAM_FRAMES','MAX_WINDOW','CODEC_SHARED_BUCKET')),
                    env.get('TTS_RETRY_ABORT_MS','900 默认' if arm!='A' else '无')])
    table(lines,['组','应用','worker','网关','分句','原生库','帧/窗口/共享桶','重试阈值 ms'],rows)
    lines.extend(['A 直接传原文，旧网关无完成元数据。B 增加 TCP_NODELAY、文本清洗和静音重试。T23 使用 C 的可复用 PCM 写缓冲、4/16/28 解码桶与 I8 32、BF16 8 网格。A→B 还有库和窗口等变动，B→T23 也有多项变化，不能孤立归因于窗口。',
            '', 'Z23 增加完成尾标、静音停止与起音确认，保护数字、合并句内停顿并保持合并重试。CapP 修改 KV、简短回复和本地命令等上游路径。C11 新增打断回复、算式读法与切分保护，发送失败和历史提交路径也发生改变。三者计划端侧预缓冲均为 150 ms。',
            '', '方法列为原始语法树摘要，包含文档字符串。不同摘要需要结合逻辑和开关判断。'])
    table(lines,['组','单句流','重试流','候选','清洗','分句入口','整轮','投机采用','LLM 与 TTS','发送'],[[arm]+[x['methods'].get(k,'—')[:8] for k in ('_tts_stream_clause','_tts_stream_clause_robust','_tts_robust_candidates','_tts_robust_clean_text','_make_clause_splitter','_run_full_turn','_run_adopted_spec','_run_llm_and_tts','send_audio')] for arm,x in v.items()])
    rows=[]
    for edge,diff in d.items():
        for scope in ('dev','holdout'):
            x=diff[scope]
            rows.append([edge,'开发 24' if scope=='dev' else '留出 48',len(x['primary']),len(x['candidates']),*[len(x[k]) if k in x else '—' for k in ('whole','chars')]])
    table(lines,['对照','语料','首选不同','候选列表不同','整段分句不同','逐字分句不同'],rows)
    lines.extend(['分句对照同时比较文本、续接标记、合成候选。整段与逐字是两种离线回放，未穷尽 LLM 增量边界。A 按原文单一候选计。下列反例仅用于检验代码差异，未计入实测。'])
    table(lines,['输入','CapP 首选','C11 首选'],[[x['input'],x['candidates'][0],v['C11']['corpora']['counterexamples'][k]['candidates'][0]] for k,x in v['CapP']['corpora']['counterexamples'].items()])
    lines.extend(['## 实测档案','','每条录音按字节数、SHA、分包时序和重算声学指标验证。开发集和留出集、直连和网关、控温和未控温各自保留独立分母。保护停止仅作覆盖记录。'])
    rows=[]
    for name,x in sorted(a.items(),key=lambda kv:(kv[1]['mode'],kv[0])):
        if 'metrics' not in x:
            continue
        m=x['metrics']
        health=x['health']
        status='完整' if x['complete'] else ('保护停止' if health['safety_stop'] else '不完整')
        rows.append([name,x['arm'],LABELS[x['mode']],f"{m['n']}/{m['plan']}",f"{status} {health['peak_C']:.3f}°C",m['strict'] if m['known'] else '未知',
                   f"{m['zero']}/{m['ten']}/{m['short']}",m['failed'] if m['known'] else '未知',f"{m['tail_cut']}/{m['retries']}" if m['known'] and m['retries'] is not None else '—',
                   fmt(m['all_rtf'],3)+'/'+fmt(m['strict_rtf'],3),quality_cell(m['readback'])])
    table(lines,['运行','组','范围','验收/计划','状态与峰温','严格','0/10/<100 ms','未完成','截尾/重试次数','全/严格 RTF','真实回读，编辑/字符'],rows)
    rows=[]
    for name,x in a.items():
        if 'metrics' in x:
            m=x['metrics']
            rows.append([name,*[timing(m['timing'][k]) for k in ('first_ms','raw_voice_ms','raw_sustained_ms')],
                        fmt(100*m['failed_cost'])+'%' if m['failed_cost'] is not None else '—'])
    table(lines,['运行','首包','首活跃','持续首响','已知失败耗时占比'],rows)
    lines.append('已知失败耗时占比按未完成、网关失败或截尾、活跃不足 100 ms 的并集求和，再除以有记录的总耗时。旧网关无完成状态时只能给出下限。')
    rows=[]
    for left,right in [('langA','langB'),('langB','langT23'),('hold08B','hold08T23'),('gwBdev02','gwZdev02')]:
        x,y=a[left],a[right]
        check(x['mode']==y['mode'] and [r['key'] for r in x['rows']]==[r['key'] for r in y['rows']],'基准配对不符')
        paired=[(p,q) for p,q in zip(x['rows'],y['rows']) if p['valid'] and q['valid']]
        rows.append([left+' → '+right,len(paired),sum(p['sha256']==q['sha256'] for p,q in paired),sum(p['active10_ms']==q['active10_ms'] for p,q in paired)])
    table(lines,['相同探针和原文','配对','PCM 字节相同','活跃总量相同'],rows)
    lines.append('相同活跃总量或相同候选无法证明音频相同。不同 PCM 也未必有可听差异。直连只支持相应 worker 和合成配置，对网关重试和整轮体验不作推断。')
    lines.extend(['严格指有持续首响、活跃总量 ≥100 ms，直连需工作日志确认完成，网关需状态齐全且未报告失败、传输错误或截尾。A 旧网关无法据此确认。0 与 10 按 10 ms 活跃窗累计，两项均计入 <100。RTF 为有音频记录的总耗时除以总音频时长。',
            '', '首包、首活跃、持续首响为 P50/P95 毫秒，括号内列可算句数。按收到分包立即排播，10 ms RMS >0.01 首次命中为首活跃，50 ms 内至少三次命中的首窗为持续首响。首响时刻未加端侧缓冲。回读只计 PCM、文字、分片和终止状态均匹配且有活跃的有效 ASR，空白识别按删除计。静音遗漏另列，不将缺失回读当作零错误。',
            '', '## 实际整轮'])
    table(lines,['运行','组','请求记录','分句事件','记录错误','保护检查'],[[name,r['arm'],len(r['voice']),sum(x['clauses'] for x in r['voice']),sum(bool(x['error']) for x in r['voice']),'通过' if valid_health(r['health']) else '未通过'] for name,r in a.items() if 'voice' in r])
    shared=result['shared_voice']
    if shared:
        lines.append('同一归档输入摘要的 fitCap06 与 fitC11v13。按各自 WAV 和分包时间线复算首活跃与断流。两列均为 CapP → C11，单位 ms。')
        rows=[]
        for r in shared['rows']:
            x,y=r['CapP'],r['C11']
            rows.append([r['id'],len(x['clauses']),'同' if r['same_reply'] and r['same_clauses'] else '异',x['sha256'][:12] if r['same_pcm'] else '不同',
               *[fmt(x[k],2)+' → '+fmt(y[k],2) for k in ('voice_ms','stall_ms')],f"{r['score']['edits']}/{r['score']['ref_chars']}" if r.get('reusable') else '不可转用'])
        table(lines,['输入','段数','回复及分句状态','共同 PCM 摘要','首活跃','断流累计','CapP 回读编辑/字符'],rows)
        lines.append('仅音频和回复相同的行可引用 rbCap06 对该录音的识别，来源仍为 CapP。各自排播时序须单列。长输入 w_30s 两边仅答“小”，回读“笑。”，相同音频不保证语义或可懂度。未测并发取消和打断。')
    lines.append('')
    lines.extend(fb_text(result['fb2']))
    if result['notes']:
        lines.extend(['','## 校验备注','',*result['notes']])
    return '\n'.join(lines)+'\n'


def collect():
    variants_map,comparison=variants()
    names=discover()
    idx,sources,notes=verified_sources(set(names)|{FB+'Off',FB+'On'})
    archives={name:archival(RUNS/name,mode,variants_map,idx) for name,mode in names.items()}
    result=dict(inputs=PINNED,script=sha(HERE/'transfer.py'),plan=pt.base.heldout.PIN,variants=variants_map,
                differences=comparison,archives=archives,shared_voice=shared_voice(archives),readbacks=sources,notes=notes,
                fb2=fallback(idx,sources))
    for src,info in sources.items():
        check(sha(Path(src))==info['sha256'],'回读存档发生变化')
    for obj in [*archives.values(),*result['fb2']['arms'].values()]:
        for f,digest in obj['health']['sha256'].items():
            check(sha(Path(f))==digest,'运行凭证发生变化')
    for name,obj in archives.items():
        for path,digest in obj['manifest'].items():
            check(sha(Path(path))==digest,'归档变化 '+name)
    for obj in result['fb2']['arms'].values():
        for path,digest in obj['report']['source']['sha256'].items():
            check(sha(Path(path))==digest,'FB2 归档变化')
    native={x['native'] for x in archives.values() if x['arm'] in ('Z23','CapP','C11')}
    check(len(native)==1,'Z23、CapP、C11 上板库不一致')
    check(pin()==PINNED,'源码发生变化')
    return result


def main():
    check(__debug__,'禁用优化模式，保留底层校验')
    report=collect()
    text=render(report)
    data=json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    for fname,content in [('evidence.json',data),('evidence.md',text)]:
        tmp=HERE/(fname+'.new')
        with tmp.open('x') as out:
            out.write(content)
        tmp.replace(HERE/fname)
        print(fname,sha(HERE/fname))
    print('FB2',list(report['fb2']['arms']),'待测',report['fb2']['pending'])

if __name__=='__main__':
    main()
