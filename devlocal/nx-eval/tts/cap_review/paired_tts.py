"""Local PCM and transcript audit only. From nx-eval:
python3 -B tts/cap_review/paired_tts.py --out paired01
The new output directory must be a child of cap_review. Existing results are never updated.
"""
import argparse
from collections import Counter, defaultdict
from itertools import combinations
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
TTS = HERE.parent
ROOT = TTS.parent
sys.path.insert(0, str(TTS/'clauses_audit'))
import audit as base
import direct

require, digest = base.require, base.digest
FB = 'FB2Trial07'
FLAG = 'TTS_ONSET_FALLBACK_V1'
KINDS = {'lang':'普通话 24 句 · 直连', 'direct':'控温留出 48 句 · 直连',
         'holdout':'控温留出 48 句 · 网关单句', 'fallback':'FB2Trial07 普通话 24 句 · 网关单句'}
ERRORS = (KeyError, TypeError, IndexError, ValueError, OSError, AttributeError, SyntaxError)


def read(path):
    return json.loads(path.read_bytes())


def discover(runs):
    groups = {('lang','lang'):['langA','langB','langT23'], ('fallback',FB):[FB+'Off',FB+'On']}
    notes = []
    for path in sorted(runs.glob('*/invocation.json')):
        try:
            inv = read(path)
            for mode in ('direct','holdout'):
                if inv.get('commands') != ['tts/thermal.py '+mode]:
                    continue
                arm, name = inv['arm'], path.parent.name
                require(arm and name.endswith(arm) and name!=arm, '运行名与 arm 不匹配')
                groups.setdefault((mode,name[:-len(arm)]),[]).append(name)
        except ERRORS as e:
            notes.append(f'{path.parent.name} 无法核对运行身份，已跳过 {e}')
    for mode in ('direct','holdout'):
        if not any(t==mode for t,p in groups):
            groups[mode,''] = []
    return groups, notes


def transcripts(runs, names, notes):
    index = defaultdict(list)
    sources = {}
    for path in sorted(runs.glob('*/readback.jsonl')):
        try:
            sha = digest(path)
            items = base.rb.readbacks([path], notes)
            items = {k:v for k,v in items.items() if k[0] in names}
            if not items:
                continue
            require(sha == digest(path), '读取中发生变化')
            sources[str(path)] = sha
            for key, rows in items.items():
                for loc, item in rows:
                    # A basename match alone is insufficient for provenance.
                    run = Path(item['run'])
                    if run not in (Path('runs')/key[0], runs/key[0]):
                        notes.append(f'{loc} 回读路径不属于本批次，已排除')
                        continue
                    index[key].append((loc,item))
        except ERRORS as e:
            notes.append(f'{path.parent.name} 回读文件无效，整份排除 {e}')
    return index,sources


def manifest(root,mode):
    files = ['results.json','env.json','invocation.json','sha.json','tts.log',
             'thermal.jsonl','references.json','plan.json','heldout.json','payload.sha256']
    paths = [root/name for name in files]
    if mode=='fallback':
        paths += [root.parent/(FB+'Build')/f for f in ('pair.json','build.json',root.name+'.json')]
    return {str(p):digest(p) for p in paths if p.is_file()}


def fallback_identity(root, inv, hashes, data):
    setup = root.parent/(FB+'Build')
    env = read(root/'env.json')
    record, pair = read(setup/'build.json'),read(setup/'pair.json')
    enabled = root.name==FB+'On'
    cmd = inv['commands'][0].split()
    require(inv['arm']==root.name and inv['app'].endswith('/apps/'+FB) and env['APP_VARIANT']==FB
            and len(inv['commands'])==1 and cmd[0].startswith('tts/fallback/'+FB+'/') and cmd[0].endswith('/probe.py')
            and cmd[1:]==[FB,FB,root.name[len(FB):],record['payload'],record['sha256']], '探针或命令身份不符')
    require(pair['arms']==[FB+'Off',FB+'On'] and pair['build']==record and record['source']==FB and hashes[record['lib']]==record['sha256']
            and env['TTS_LIB_DIR']==str(Path(record['lib']).parent)
            and digest(root/'payload.sha256')==record['payload']
            and all(hashes[inv['app']+'/'+k]==pair['app'][k] for k in
                    ('gateway/session_orchestrator.py','workers/qwen3_tts_server.py')), '二进制或应用身份不符')
    require(all(env[k]==v for k,v in read(setup/(root.name+'.json')).items())
            and env[FLAG]==str(int(enabled)) and env['APXINF_TTS_ZH_ONSET']=='0'
            and env['TTS_RETRY_ABORT_MS']=='640' and env['TTS_STREAM_SR']=='24000', '开关、重试或采样率不符')
    log = (root/'tts.log').read_text(errors='replace')
    triggered = [r['key'] for r in data['rows'] if r['gateway'].get('onset_retry_v1')]
    changed = re.findall(r'\[tts-onset\] original=468 next=(\d+)',log)
    require((enabled or not triggered) and len(triggered)==log.count('[q3tts] onset_retry_v1 same_text=1')
            and len(changed)<=len(triggered) and all(int(c)<2048 and int(c)!=468 for c in changed), '触发与日志不一致')
    for r in data['rows']:
        g = r['gateway']
        require(isinstance(g.get('candidates'),list) and g['candidates'] and
                (not g.get('onset_retry_v1') or g['attempts']>=2), '网关候选或重试记录异常')
    stable = {k:v for k,v in env.items() if k not in ('RUN_DIR','LLM_PID_FILE',FLAG)}
    return dict(triggered=triggered, native_changes=len(changed), build=record,
                environment_sha256=hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest())


def short_rows(root,mode,data,index,notes):
    texts = base.clause_eval.dev
    gateway = mode=='fallback'
    require(list(data['texts'].items())==list(texts.items()) and data.get('scope')==('gateway_clause' if gateway else None),
            '语料、顺序或探针范围不符')
    records = {r['key']:r for r in data['rows']}
    require(len(records)==len(data['rows']) and list(records)==[k for k in texts if k in records], '重复、乱序或未知键')
    logs = {} if gateway else base.rb.worker_log(root,data,notes)
    rows=[]
    for key,text in texts.items():
        row = dict(key=key, tag=key+'_0', run=root.name, round=0, text=text, spoken=text,
                   valid=False, silent=None, flags=[v for k,v in data['issues'] if k==key])
        rows.append(row)
        rec = records.get(key)
        x = None
        if rec is not None:
            try:
                x, values = base.validate(root/'pcm'/(row['tag']+'.pcm'),rec)
                row.update(values)
                row.update(valid=True, samples=len(x), sha256=rec['sha256'],
                           silent=None if len(x)<120 and x.any() else not row['active10_ms'] and not row['active5_ms'])
            except ERRORS as exc:
                row['flags'].append(f'音频校验失败 {exc}')
            if gateway:
                g=rec['gateway']
                row['gateway']=g
                for k in ('failed','tail_cut'):
                    if type(g.get(k)) is bool:
                        row[k]=g[k]
                if type(g.get('attempts')) is int and g['attempts']>=1:
                    row['retries']=g['attempts']-1
            else:
                row['complete']=logs.get((key,0),(None,None))[0]
        else:
            row['flags'].append('缺录')
        base.attach(row,index,x)
    return rows


def load(root, mode, prefix, index):
    before = manifest(root,mode)
    inv, hashes, data = [read(root/f) for f in ('invocation.json','sha.json','results.json')]
    require(inv['parts']=='tts' and data['rounds']==1 and all(r['round']==0 for r in data['rows']), '探针或轮数不符')
    notes=[]
    info=dict(invocation=inv,sha256=before,notes=notes,issues=data['issues'])
    if mode!='fallback':
        command = 'tts/mandarin.py' if mode=='lang' else 'tts/thermal.py '+mode
        require(inv['commands']==[command] and prefix+inv['arm']==root.name, '命令或组别不符')
        for f in (['mandarin.py','tts_probe.py'] if mode=='lang' else ['thermal.py','clause_eval.py','heldout.py','tts_probe.py']):
            require([v for k,v in hashes.items() if k.endswith('/tts/'+f)]==[digest(TTS/f)], '运行脚本校验失败 '+f)
    if mode in ('lang','fallback'):
        if mode=='fallback':
            info['switch']=fallback_identity(root,inv,hashes,data)
        rows=short_rows(root,mode,data,index,notes)
    elif mode=='direct':
        src,rows=direct.load(root,index,False,notes)
        info['pacing']=src['pacing']
    else:
        rows=base.inspect(root,'holdout',index,notes)
        require([r['key'] for r in data['rows']]==list(data['texts'])[:len(data['rows'])], '网关顺序异常')
        info['pacing'],_=direct.pacing(root,dict(attempts=[dict(status='captured')]*len(data['rows'])),inv['commands'],notes)
    if mode in ('direct','holdout'):
        info['plan_sha256']=base.heldout.PIN
        require(info['pacing'].get('count')==48, '控温放行记录不满 48 条')
    require(before==manifest(root,mode),'读取期间存档变化，请重新审计')
    records={r['key']:r for r in data['rows']}
    for row in rows:
        g=row.get('gateway',{})
        if mode in ('direct','lang'):
            done = row.get('complete') is True
        else:
            done = (row.get('failed') is False and row.get('tail_cut') is False and
                    row.get('retries') is not None and not (g.get('transport_error') or g.get('error')))
        row['strict']=bool(row['valid'] and done and row.get('raw_sustained_ms') is not None and row['active10_ms']>=100)
        row['incomplete']=None if row.get('complete') is None else not row['complete']
        if row['valid']:
            row['empty']=row['samples']==0
            row['lead10_ms']=records[row['key']]['lead_ms']
            row['active_ok']=row['active10_ms']>=100
            row['probe_ok']=row['active_ok'] and row['lead10_ms']<900 and row['clip_fraction']<=.001
            row['pcm']=str(root/'pcm'/(row['tag']+'.pcm'))
            row['known_failure']=bool(not row['active_ok'] or row['incomplete'] or row.get('failed') or
                                      row.get('tail_cut') or g.get('error') or g.get('transport_error'))
    return dict(name=root.name,source=info,rows=rows,summary=summary(rows))


def summary(rows):
    d=dict(expected=len(rows), valid=sum(r['valid'] for r in rows), strict=sum(r['strict'] for r in rows),
           readback=dict(Counter(r['rb_status'] for r in rows)), basis=dict(Counter(r['score_basis'] for r in rows)))
    for k in ('silent','empty','incomplete','failed','tail_cut','retries'):
        known = [r for r in rows if r.get(k) is not None]
        d[k]=dict(known=len(known),positive=[r['key'] for r in known if r[k]],total=sum(r[k] for r in known) if known else None)
    valid=[r for r in rows if r['valid']]
    d['quality']={}
    for label in ('literal','spoken'):
        scoreable=[r for r in valid if r.get(label+'_score') is not None]
        if any(r['rb_status']=='ok' and r['silent'] is False for r in scoreable):
            d['quality'][label]=base.scores(scoreable,label)
    d['elapsed_ms']=sum(r['total_ms'] for r in valid)
    d['costs']={}
    for key,check in [('zero',lambda r:r['active10_ms']==0),('ten',lambda r:r['active10_ms']==10),
                      ('short',lambda r:not r['active_ok']),('late',lambda r:(r['lead10_ms'] or 0)>=900),
                      ('probe_issues',lambda r:not r['probe_ok']),('known_failure',lambda r:r['known_failure'])]:
        selected=[r for r in valid if check(r)]
        spent=sum(r['total_ms'] for r in selected)
        d['costs'][key]=dict(keys=[r['key'] for r in selected], elapsed_ms=spent,
                             share=spent/d['elapsed_ms'] if d['elapsed_ms'] else None)
    d['timing']={}
    for field in ('all','active_ok','probe_ok','strict'):
        selected=[r for r in valid if field=='all' or r[field]]
        with_audio=[r for r in selected if r['audio_ms']>0]
        t=sum(r['total_ms'] for r in with_audio)
        a=sum(r['audio_ms'] for r in with_audio)
        d['timing'][field]=dict(n=len(selected), audio_n=len(with_audio),audio_ms=a,total_ms=t,
                                weighted_rtf=t/a if a else None)
    d['latency']={}
    for field in ('first_ms','raw_voice_ms','raw_sustained_ms'):
        values=[r[field] for r in valid if r.get(field) is not None]
        d['latency'][field]=dict(n=len(values),stats=stats(values))
    return d


def stats(values):
    return dict(p50=median(values),p95=sorted(values)[math.ceil(.95*len(values))-1]) if values else None


def timed(rows,key):
    both=[(x,y) for x,y in rows if x.get(key) is not None and y.get(key) is not None]
    return dict(n=len(both),keys=[x['key'] for x,y in both], left=stats([x[key] for x,y in both]),
                right=stats([y[key] for x,y in both]), delta=stats([y[key]-x[key] for x,y in both]))


def paired(a,b,mode):
    left,right=a['rows'],b['rows']
    require([(r['key'],r['text'],r['spoken']) for r in left]==[(r['key'],r['text'],r['spoken']) for r in right], '配对文本或读法不一致')
    both=[(x,y) for x,y in zip(left,right) if x['valid'] and y['valid']]
    out=dict(left=a['name'],right=b['name'], matched=len(both),same=[x['key'] for x,y in both if x['sha256']==y['sha256']])
    if mode=='fallback':
        s,t=[r['source']['switch'] for r in (a,b)]
        require(s['environment_sha256']==t['environment_sha256'] and s['build']==t['build'], '双臂环境不匹配')
        require(all(x['gateway']['candidates']==y['gateway']['candidates'] for x,y in both),'双臂候选不匹配')
        out['nontriggered_drift']=[x['key'] for x,y in both if not y['gateway'].get('onset_retry_v1') and
                                   (x['sha256']!=y['sha256'] or x['gateway']!=y['gateway'])]
    for label in ('all','active_ok','probe_ok','strict'):
        subset=[(x,y) for x,y in both if label=='all' or (x[label] and y[label])]
        d={k:timed(subset,k) for k in ('first_ms','raw_voice_ms','raw_sustained_ms','rtf')}
        audio=[p for p in subset if all(r['audio_ms']>0 for r in p)]
        d['weighted_rtf']=[sum(p[i]['total_ms'] for p in audio)/sum(p[i]['audio_ms'] for p in audio) for i in (0,1)] if audio else None
        out[label]=d
    out['recoveries']=[x['key'] for x,y in both if x['silent'] is True and y['strict']]
    out['losses']=[x['key'] for x,y in both if x['strict'] and y['silent'] is True]
    for label in ('literal','spoken'):
        subset=[p for p in both if all(r.get(label+'_score') is not None for r in p)]
        out[label]=dict(keys=[x['key'] for x,y in subset],
                        asr=[sum(p[i]['rb_status']=='ok' and p[i]['silent'] is False for p in subset) for i in (0,1)],
                        scores=[base.scores([p[i] for p in subset],label) for i in (0,1)])
    return out


def audit(runs=ROOT/'runs'):
    groups,notes=discover(runs)
    index,sources=transcripts(runs,{name for names in groups.values() for name in names},notes)
    scripts=[Path(__file__),base.HERE/'audit.py',base.HERE/'direct.py',TTS/'heldout.py',TTS/'tts_probe.py',
             TTS/'mandarin.py',TTS/'readback_report.py',TTS/'clause_eval.py',TTS/'thermal.py',
             ROOT/'playout.py',ROOT/'readback/readback.py',ROOT/'readback/score.py']
    output=dict(notes=notes,readback_sha256=sources,analysis_sha256={str(p):digest(p) for p in scripts},batches=[])
    for mode in KINDS:
        for (kind,prefix),names in groups.items():
            if kind!=mode:
                continue
            group=dict(mode=mode,prefix=prefix,expected=names,runs=[],pairs=[],notes=[])
            output['batches'].append(group)
            if not names:
                group['notes'].append('没有匹配的控温运行清单。旧版探针及其它模式均排除。')
            for name in names:
                path=runs/name
                if not (path/'results.json').is_file():
                    group['notes'].append(name+' 缺少结果清单。')
                    continue
                try:
                    group['runs'].append(load(path,mode,prefix,index))
                except ERRORS as e:
                    group['notes'].append(f'{name} 排除，证据核验失败 {e}')
            for a,b in combinations(group['runs'],2):
                try:
                    group['pairs'].append(paired(a,b,mode))
                except ERRORS as e:
                    group['notes'].append(f"{a['name']} 与 {b['name']} 配对失败 {e}")
            if not group['pairs']:
                group['notes'].append('缺少可核验的双臂配对，无法比较。')
    require(all(digest(Path(k))==v for k,v in sources.items()),'回读存档发生变化，请重跑')
    return output


def keys(items):
    return '、'.join(items) if items else '无'


def render(data):
    lines=['中文 TTS 配对审计','',
           '仅重放本地分包和 PCM，未执行推理。每批按运行前缀、调用方式、固定请求、顺序、轮次、读法单独配对。',
           '直连从探针发请求计时，网关从单句调用计时并含内部重试。控温等待在计时外，不含整段对话、网络播放、设备预缓冲或扬声器。',
           '首包可能只含静音。首个可听为按到包时刻立即排播时首个 10 ms 窗 RMS > 0.01 的起点，持续首响要求 50 ms 内至少 3 个活跃窗。两者均为估算。',
           '全样本逐指标取双方有值的配对。严格子集另要求双方活跃 ≥100 ms、有持续首响，且直连已完成或网关已知重试次数并无失败、截尾、错误。迟起音保留。',
           '每行依次给出左、右两侧中位数/P95 和逐对右减左的中位数。P95 取向上整位秩。加权 RTF 为总请求耗时除以总输出时长，仅配对双方非空的音频。',
           '活跃按 10 ms 窗累计。可用按 ≥100 ms 计，探针达标另要求前静音 <900 ms 且削波 ≤0.1%，用于各批统一诊断。严格子集独立于探针达标。',
           '耗时占比按单臂有效记录的请求总耗时计算，含重试，不含控温等待。已知失败取活跃不足、工作进程未完成、网关失败、截尾或报错的并集。各类可重叠。',
           '静音含空输出及 5、10 ms 窗均无活跃的录音。直连未完成与网关截尾分开统计，缺元数据按未知处理。重试按尝试次数减一。',
           '回读须唯一、身份及 PCM 匹配、分片完整并正常结束。CER 为归一化编辑数除以参考字符总数。已证实静音按全删计，缺失回读的有声项留空。',
           '字面按请求原文，控温另列固定读法。对照 CER 仅取双方均可评分项。回读包含识别误差，不能证明内容无遗漏或音质改善。不同音频长度和静音都会影响 RTF。',
           '本报告不核验整机温度峰值、资源裕量或运行退出码。控温只校验放行记录。逐条指标、键、原始记录位置和 SHA256 见同目录 JSON。',*data['notes']]
    for g in data['batches']:
        mode=g['mode']
        gateway=mode in ('holdout','fallback')
        lines.extend(['',f"【{KINDS[mode]}】 {g['prefix']}",*g['notes']])
        for run in g['runs']:
            d=run['summary']; src=run['source']
            lines.append(f"{run['name']}  录音校验 {d['valid']}/{d['expected']}，严格 {d['strict']}，回读通过 {d['readback'].get('ok',0)}/{d['expected']}。")
            fields=[('silent','静音'),('empty','空输出')]+([('failed','网关失败'),('tail_cut','截尾'),('retries','重试')] if gateway else [('incomplete','工作进程未完成')])
            for field,label in fields:
                c=d[field]; n=c['known']
                s=f"{len(c['positive'])}/{n} 条，{keys(c['positive'])}" if n else '未知'
                if field=='retries' and n:
                    s+=f"，共 {c['total']} 次"
                lines.append(f"  {label} {s}。")
            if not gateway:
                lines.append('  网关重试及截尾不适用于直连。')
            if d['elapsed_ms']:
                lines.append(f"  总请求耗时 {d['elapsed_ms']/1000:.3f} 秒。")
                for field,label in [('zero','活跃 0 ms'),('ten','活跃 10 ms'),('short','活跃不足 100 ms'),
                                    ('late','前静音 ≥900 ms'),('probe_issues','探针未达标'),('known_failure','已知失败')]:
                    cost=d['costs'][field]
                    lines.append(f"  {label} {len(cost['keys'])} 条，{cost['elapsed_ms']/1000:.3f} 秒，占 {cost['share']:.2%}，{keys(cost['keys'])}。")
            for field,label in [('all','所有非空'),('active_ok','可用'),('probe_ok','探针达标'),('strict','严格')]:
                t=d['timing'][field]
                rt=f"{t['weighted_rtf']:.5f}" if t['weighted_rtf'] is not None else '缺'
                lines.append(f"  {label} {t['audio_n']} 条，加权 RTF {rt}。")
            for field,label in [('first_ms','首包'),('raw_voice_ms','首个可听'),('raw_sustained_ms','持续首响')]:
                m=d['latency'][field]
                if m['n']:
                    lines.append(f"  {label} n={m['n']}，中位/P95 {m['stats']['p50']:.1f}/{m['stats']['p95']:.1f} ms。")
            for field,label in [('literal','字面'),('spoken','固定读法')]:
                if field=='spoken' and mode in ('lang','fallback'):
                    continue
                q=d['quality'].get(field)
                if q and q['observed_cer'] is not None:
                    lines.append(f"  单臂{label} CER {q['edits']}/{q['ref_chars']} ({q['observed_cer']:.2%})，可评分 {q['n']}/{d['expected']}，完全一致 {q['exact']} 条。")
                else:
                    lines.append(f'  单臂{label} CER 缺有声回读，无法评价。')
            missing=[r['key'] for r in run['rows'] if not r['valid']]
            if missing:
                lines.append('  缺录或校验失败 '+keys(missing)+'。')
            voices=[r for r in run['rows'] if r.get('raw_voice_ms') is not None]
            if voices:
                worst=max(voices,key=lambda r:r['raw_voice_ms'])
                lines.append(f"  最慢首个可听 {worst['key']} {worst['raw_voice_ms']:.1f} ms。")
            if 'pacing' in src:
                pc=src['pacing']
                lines.append(f"  放行 {pc['count']} 条，最高起始 {pc['start_max_C']:.2f} °C，总等待 {pc['wait_s']:.1f} 秒。")
            if 'switch' in src:
                sw=src['switch']
                lines.append(f"  原文回退触发 {keys(sw['triggered'])}，日志首码变化 {sw['native_changes']} 次。")
            lines.extend('  '+s for s in src['notes'])
        for p in g['pairs']:
            lines.append(f"\n{p['left']} → {p['right']}  共同校验 {p['matched']}，PCM 相同 {len(p['same'])}，静音转严格 {keys(p['recoveries'])}，严格转静音 {keys(p['losses'])}。")
            if 'nontriggered_drift' in p:
                lines.append('  未触发仍有录音或网关元数据差异 '+keys(p['nontriggered_drift'])+'。')
            for tag,label in [('all','全样本'),('active_ok','可用'),('probe_ok','探针达标'),('strict','严格子集')]:
                c=p[tag]
                lines.append('  '+label)
                if tag in ('active_ok','probe_ok'):
                    if c['weighted_rtf']:
                        l,r=c['weighted_rtf']
                        lines.append(f"    加权 RTF  n={c['rtf']['n']}  {l:.5f} → {r:.5f}  Δ {r-l:+.5f}")
                    else:
                        lines.append('    无配对样本。')
                    continue
                for key,title in [('first_ms','首包 ms'),('raw_voice_ms','首个可听 ms'),('raw_sustained_ms','持续首响 ms'),('rtf','单句 RTF')]:
                    stat=c[key]; digits=4 if key=='rtf' else 1
                    line=f"    {title}  n={stat['n']}"
                    if stat['n']:
                        line+='  '+' → '.join(f"{stat[k]['p50']:.{digits}f}/{stat[k]['p95']:.{digits}f}" for k in ('left','right'))
                        line+=f"  Δ {stat['delta']['p50']:+.{digits}f}"
                    lines.append(line)
                if c['weighted_rtf']:
                    l,r=c['weighted_rtf']
                    lines.append(f"    加权 RTF  n={c['rtf']['n']}  {l:.4f} → {r:.4f}  Δ {r-l:+.4f}")
            for tag,label in [('literal','字面'),('spoken','固定读法')]:
                if tag=='spoken' and mode in ('lang','fallback'):
                    continue
                vals=p[tag]
                if min(vals['asr'])==0:
                    lines.append(f'  {label}回读缺少双臂证据，无法评价。仅凭静音推定的删字不单独报告 CER。')
                    continue
                text=' → '.join(f"{s['edits']}/{s['ref_chars']} ({s['observed_cer']:.2%})，完全一致 {s['exact']} 条" if s['observed_cer'] is not None else '缺' for s in vals['scores'])
                lines.append(f"  {label} CER  n={len(vals['keys'])}  {text}")
    return '\n'.join(lines)+'\n'


def save(data,out):
    require(bool(re.fullmatch('[A-Za-z0-9_-]+',out)), '输出必须是 cap_review 下的新目录名')
    payload=json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    text=render(data)
    folder=HERE/out
    folder.mkdir()
    (folder/'evidence.json').write_text(payload,encoding='utf8')
    (folder/'summary.txt').write_text(text,encoding='utf8')
    return text


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',required=True)
    args=parser.parse_args()
    print(save(audit(),args.out),end='')
