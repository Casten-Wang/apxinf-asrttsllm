"""Read-only direct TTS analysis. First run is the reference, no model or socket.

python3 -B tts/onset_audit/audit.py runs/langA runs/langT23 --out tts/onset_audit/initial
python3 -B tts/onset_audit/audit.py runs/langON0 runs/langON1 --rb runs/rbOnset --out NEW_DIR

Use a separate invocation for heldout.py. Repeat --rb for multiple readbacks.
"""
import argparse
import ast
import bisect
from collections import Counter, defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

import numpy as np

TTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TTS))
import readback_report as rb
from readback import alignment, norm, score
import heldout
import mandarin


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def timing(x, record):
    """Raw immediate playback and onset-gated playback with 30 ms preroll.

    A packet arriving after its scheduled start shifts all later audio by the
    deficit. For a trim, all retained samples through the packet completing
    the first active window become available together, never before detection.
    """
    sizes, at, total = record['packet_samples'], record['arrivals_ms'], record['total_ms']
    require(sizes and len(at) == len(sizes) and all(type(n) is int and n > 0 for n in sizes)
            and sum(sizes) == len(x) == record['samples'], '分包样本数不符')
    require(all(isinstance(v, (float, int)) and math.isfinite(v) for v in [*at, total])
            and 0 <= at[0] <= at[-1] <= total and at == sorted(at), '分包时间不符')
    ends = np.cumsum(sizes).tolist()
    starts = [0]+ends[:-1]
    frames = x[:len(x)//240*240].astype(np.float32).reshape(-1, 240)/32768
    rms = np.sqrt(np.mean(frames*frames, axis=1)).astype(float)
    hits = np.flatnonzero(rms > .01).tolist()
    # First active window that starts a 3-of-5 group, not the third hit.
    sustained = next((a for a,b in zip(hits,hits[2:]) if b-a < 5), None)
    gaps = [((a+1)*10,(b-a-1)*10) for a,b in zip(hits,hits[1:]) if b-a >= 9]
    duration = len(x)/24
    clip = int(np.count_nonzero(np.abs(x.astype(np.int32)) >= 32767))
    stats = dict(samples=len(x), first_ms=at[0], total_ms=total, audio_ms=duration,
                 rtf=total/duration, active_ms=len(hits)*10, silent=not hits,
                 unscored_tail_samples=len(x)%240, clipped_samples=clip,
                 clip_fraction=clip/len(x), inner_max_ms=max((d for _,d in gaps),default=0),
                 pauses_80_ms=gaps, long_gaps=sum(d>=1200 for _,d in gaps),
                 gap_max_ms=max((b-a for a,b in zip(at,at[1:])),default=0.))
    for name in ('lead_ms','tail_ms','span_ms','detect_ms','sustained_lead_ms','weak_before_cut_ms',
                 'cut_ms','raw_onset_ms','trim_onset_ms','raw_sustained_ms','trim_sustained_ms',
                 'trim_stall_ms','trim_stalls','trim_audible_stall_ms','raw_audible_stall_ms'):
        stats[name] = None
    if hits:
        h, last = hits[0], hits[-1]
        gate = bisect.bisect_left(ends,(h+1)*240)
        cut = max(0,h-3)
        # Low-level energy in the discarded 80 ms nearest the cut may contain
        # aspiration or room noise. It is not evidence of an omitted phoneme.
        weak = rms[max(0,cut-8):cut]
        stats.update(lead_ms=h*10, tail_ms=duration-(last+1)*10, span_ms=(last-h+1)*10,
                     detect_ms=at[gate],cut_ms=cut*10, weak_before_cut_ms=int((weak>.003).sum())*10,
                     sustained_lead_ms=None if sustained is None else sustained*10)

    def play(mode, index, offset):
        # Cumulative playback clock displacement at the beginning of each packet.
        shift = at[index] - offset/24
        clocks = [shift]*(index+1)
        stalls = []
        for i in range(index+1,len(at)):
            delta = max(0., at[i] - starts[i]/24 - shift)
            if delta > 1e-7:
                stalls.append((starts[i]/24,delta))
                shift += delta
            clocks.append(shift)
        stats[mode+'_stall_ms'] = sum((delay for _,delay in stalls),0.)
        stats[mode+'_stalls'] = len(stalls)
        if hits:
            for label, window in [('onset',h),('sustained',sustained)]:
                if window is not None:
                    i = bisect.bisect_right(ends,window*240)
                    stats[mode+'_'+label+'_ms'] = window*10+clocks[i]
            stats[mode+'_audible_stall_ms'] = sum((delay for pos,delay in stalls
                                                    if h*10 < pos < (last+1)*10),0.)
    play('raw',0,0)
    if hits:
        play('trim',gate,cut*240)
    for field, sample in [('first_ms','first_ms'),('active_packet_ms','detect_ms'),('lead_ms','lead_ms'),
                          ('audio_ms','audio_ms'),('active_ms','active_ms'),('rtf','rtf'),
                          ('stall_ms','raw_stall_ms'),('trim_stall_ms','trim_stall_ms'),
                          ('clip_fraction','clip_fraction')]:
        a,b = record[field],stats[sample]
        require(a == b or (a is not None and b is not None and math.isclose(a,b,abs_tol=1e-5)),
                f'重算值与探针不符 {field}')
    return stats


STATUS = re.compile(r'^\[q3tts\] text=(.+?) chunks=(\d+) first=([\d.]+)ms total=([\d.]+)ms complete=(True|False)$')


def logs(content, texts, notes):
    # Native messages are interleaved with worker results. Pair per unique
    # 24-character prefix, never zip unrelated log sequences after failures.
    chunks = content.split('[q3tts] listening on ')
    require(len(chunks)==2 and re.search(r'^\[q3tts\] ready .* sr=24000$', chunks[0], re.M),
            '启动次数或采样率未确认')
    lookup = {t[:24]:k for k,t in texts.items()}
    require(len(lookup)==len(texts), '请求日志前 24 字不唯一')
    result = {}
    block = []
    for line in chunks[1].splitlines():
        if not line.startswith('[q3tts] text='):
            block.append(line)
            continue
        parsed = STATUS.fullmatch(line)
        require(parsed, 'worker 日志格式不符')
        key = lookup.get(ast.literal_eval(parsed[1]))
        require(key is not None and key not in result, 'worker 文本重复或未登记')
        segment = '\n'.join(block)
        block.clear()
        pre = re.findall(r'^\[qwen3-tts\] prefill code=(\d+)$',segment,re.M)
        frame = re.findall(r'^\[qwen3-tts\] frame0 codes: \[(\d+),',segment,re.M)
        alt = re.findall(r'^\[tts-onset\] original=(\d+) next=(\d+) margin=(\S+)$',segment,re.M)
        first,elapsed = float(parsed[3]),float(parsed[4])
        require(0 <= first <= elapsed and math.isfinite(elapsed), 'worker 日志时序无效')
        item = dict(chunks=int(parsed[2]),worker_first_ms=first,worker_total_ms=elapsed,
                    complete=parsed[5]=='True',original_code=None,frame0=None,margin=None,switched=False)
        if len(pre)==len(frame)==1 and len(alt)<=1:
            chosen = int(frame[0])
            old = int(pre[0])
            margin = None
            if alt:
                orig,new,m = alt[0]
                margin = float(m)
                require(int(orig)==468 and int(new)==chosen and old in (468,chosen)
                        and math.isfinite(margin), f'{key} 替换日志与首帧不符')
                old = int(orig)
            else:
                require(chosen==old, f'{key} 首帧与预填充不符')
            item.update(original_code=old,frame0=chosen,margin=margin,switched=old!=chosen)
        else:
            notes.append(f'{key} 无法唯一匹配首码，排除首码判断。')
        result[key] = item
    require(list(result)==[k for k in texts if k in result], 'worker 请求先后顺序不符')
    if len(result)!=len(texts): notes.append(f'worker 仅匹配 {len(result)}/{len(texts)}，缺项完成状态未知。')
    return result


def source(root, data):
    invocation = read(root/'invocation.json')
    env = read(root/'env.json')
    manifest = read(root/'sha.json')
    held = 'plan_sha256' in data
    name = 'heldout.py' if held else 'mandarin.py'
    require(invocation['commands']==['tts/'+name] and data['rounds']==1,'只接受固定单轮直连探针')
    for fn in (name,'tts_probe.py'):
        hashes = [v for k,v in manifest.items() if k.endswith('/tts/'+fn)]
        require(hashes==[digest(TTS/fn)],f'{fn} 运行时哈希与本地不符')
    if held:
        plan = heldout.frozen()
        original = heldout.mapping(plan,'text')
        spoken = heldout.mapping(plan,'spoken')
        stamp = read(root/'heldout.json')
        require(digest(root/'plan.json')==data['plan_sha256']==stamp['plan_sha256']==heldout.PIN
                and read(root/'references.json')==spoken and stamp['script_sha256']==digest(TTS/name)
                and stamp['probe_sha256']==digest(TTS/'tts_probe.py'), '留出计划或运行哈希不符')
        ledger = data['attempts']
        require([a['key'] for a in ledger]==list(original)[:len(ledger)]
                and [(a['key'],a['sha256']) for a in ledger if a['status']=='captured']==
                    [(r['key'],r['sha256']) for r in data['rows']], '留出请求账本不符')
    else:
        original = spoken = mandarin.texts
    require(list(data['texts'].items())==list(original.items()), '原始文案或顺序变化')
    files = ['results.json','tts.log','env.json','invocation.json','sha.json']
    if held: files += ['plan.json','heldout.json','references.json']
    provenance = dict(arm=invocation['arm'], corpus=name, source_sha256=digest(TTS/name),
                      probe_sha256=digest(TTS/'tts_probe.py'), files={k:digest(root/k) for k in files},
                      worker_sha256=manifest.get(invocation['app']+'/workers/qwen3_tts_server.py'),
                      library_sha256=manifest.get(env['QWEN3_TTS_LIB_DIR']+'/apxinf_py.so'),
                      intervention=str(env.get('APXINF_TTS_ZH_ONSET','0'))=='1',
                      plan_sha256=data.get('plan_sha256'))
    return spoken,provenance


def examine(root, index):
    data = read(root/'results.json')
    refs, provenance = source(root,data)
    notes = []
    texts = data['texts']
    records = {r['key']:r for r in data['rows']}
    require(len(records)==len(data['rows']) and list(records)==[k for k in texts if k in records]
            and all(x['round']==0 for x in records.values()), '直连记录重复、错序或未登记')
    worker = logs((root/'tts.log').read_text(),texts,notes)
    files = {p.name for p in (root/'pcm').glob('*.pcm')}
    require(files <= {k+'_0.pcm' for k in texts},'未登记录音')
    rows = []
    for k,text in texts.items():
        item = dict(run=root.name,key=k,text=text,spoken=refs[k],tag=k+'_0',round=0,flags=[],
                    complete=None,original_code=None,frame0=None,switched=False,valid=False,success=False,
                    silent=None,rb_status='missing',head_deletion=None,head_mismatch=None)
        rows.append(item)
        if k in worker:
            item.update(worker[k])
            require(provenance['intervention'] or not item['switched'], f'{k} 意外替换首码')
        if k not in records or k+'_0.pcm' not in files:
            item['flags'].append('缺录或无对应请求记录')
            continue
        rec = records[k]
        path = root/'pcm'/(k+'_0.pcm')
        pcm = path.read_bytes()
        require(pcm and len(pcm)%2==0 and hashlib.sha256(pcm).hexdigest()==rec['sha256'],f'{k} PCM 哈希或长度不符')
        item.update(timing(np.frombuffer(pcm,'<i2'),rec),valid=True,sha256=rec['sha256'])
        if k in worker:
            require(len(rec['packet_samples'])==item['chunks'],f'{k} worker 包数不符')
            for key in ('first_ms','total_ms'):
                delay = item[key]-item['worker_'+key]
                item['wire_'+key] = delay
                if abs(delay)>10: item['flags'].append(f'{key} 与 worker 相差超过 10 ms')
        item['success'] = item['complete'] is True and not item['silent']
        for flag,label in [(item['complete'] is False,'worker 未完成'),(item['complete'] is None,'完成状态未知'),
                           (item['silent'],'全静音'),(not item['silent'] and item['sustained_lead_ms'] is None,'无持续响'),
                           ((item['lead_ms'] or 0)>=640,'迟起音'),(item['long_gaps'],'句内长停顿'),
                           ((item['tail_ms'] or 0)>=1200,'长尾静音'),(item['clip_fraction']>.001,'削波超过 0.1%'),
                           ((item['weak_before_cut_ms'] or 0)>=20,'裁切边界前有弱能量')]:
            if flag: item['flags'].append(label)
        rb.attach_readback(item,index)
        if item['cer'] is not None:
            heard = norm(item['heard'])
            item['spoken_score'] = score(refs[k],item['heard'])
            ops = alignment(norm(refs[k]),heard).replace('I','')
            item['head_deletion'] = len(ops)-len(ops.lstrip('D'))
            item['head_mismatch'] = not heard or heard[0]!=norm(refs[k])[0]
            if item['head_mismatch']: item['flags'].append('读回首字符不符')
    return dict(run=root.name,source=provenance,notes=notes,issues=data['issues'],rows=rows)


FIELDS = ('first_ms','detect_ms','raw_onset_ms','trim_onset_ms','raw_sustained_ms','trim_sustained_ms',
          'raw_stall_ms','trim_stall_ms','raw_audible_stall_ms','trim_audible_stall_ms','total_ms',
          'lead_ms','tail_ms','active_ms','span_ms','audio_ms','inner_max_ms','clip_fraction','rtf')


def distribution(values):
    v = sorted(x for x in values if x is not None)
    return dict(n=len(v),median=median(v) if v else None,p95=v[math.ceil(.95*len(v))-1] if v else None,
                total=sum(v) if v else None,max=v[-1] if v else None)


def weighted(rows):
    return sum(r['total_ms'] for r in rows)/sum(r['audio_ms'] for r in rows) if rows else None


def confusion(rows, late):
    result = {k:[] for k in ['tp','fp','fn','tn','excluded']}
    for r in rows:
        if not r['valid'] or r['original_code'] is None or r['switched']:
            label = 'excluded'
        else:
            predicted = r['original_code']==468
            actual = r['silent'] or (late and r['lead_ms']>=640)
            label = ('t' if predicted==actual else 'f')+('p' if predicted else 'n')
        result[label].append(r['key'])
    return result


def summary(rows):
    ok = [r for r in rows if r['success']]
    valid = [r for r in rows if r['valid']]
    scoring = [r for r in valid if r.get('cer') is not None]
    matrix = Counter(('unknown' if r['complete'] is None else 'complete' if r['complete'] else 'incomplete')+
                     ('_missing' if not r['valid'] else '_silent' if r['silent'] else '_active') for r in rows)
    return dict(expected=len(rows),valid=len(valid),success=len(ok),worker_silence=matrix,
                incomplete=sum(r['complete'] is False for r in rows),unknown=sum(r['complete'] is None for r in rows),
                silent=sum(r['silent'] for r in valid),switched=sum(r['switched'] for r in rows),
                late=sum((r['lead_ms'] or 0)>=640 for r in valid),no_sustain=sum(r['sustained_lead_ms'] is None for r in ok),
                rtf_all=weighted(valid) if len(valid)==len(rows) else None,rtf_captured=weighted(valid),rtf_success=weighted(ok),
                all_first=distribution(r['first_ms'] for r in valid),ok={k:distribution(r[k] for r in ok) for k in FIELDS},
                stalled={k:sum(r[k]>1e-6 for r in ok) for k in ('raw_stall_ms','trim_stall_ms','trim_audible_stall_ms')},
                trim_stall_40=sum(r['trim_stall_ms']>=40 for r in ok),
                separated=sum(r['sustained_lead_ms'] is not None and r['sustained_lead_ms']-r['lead_ms']>=100 for r in ok),
                long_inside=sum(r['long_gaps']>0 for r in valid),long_tail=sum((r['tail_ms'] or 0)>=1200 for r in valid),
                clipped=sum(r['clipped_samples']>0 for r in valid),over_clip=sum(r['clip_fraction']>.001 for r in valid),
                weak_cut=sum((r['weak_before_cut_ms'] or 0)>=20 for r in valid),
                code468_silent=confusion(rows,False),code468_silent_or_late=confusion(rows,True),
                readbacks=len(scoring),head_deletions=sum(r['head_deletion']>0 for r in scoring),
                head_mismatches=sum(r['head_mismatch'] for r in scoring),
                literal_cer=sum(r['edits'] for r in scoring)/sum(r['ref_chars'] for r in scoring) if scoring else None,
                spoken_cer=sum(r['spoken_score']['edits'] for r in scoring)/sum(r['spoken_score']['ref_chars'] for r in scoring) if scoring else None)


def compare(base,other):
    left,right = base['rows'],other['rows']
    require([(r['key'],r['text'],r['spoken']) for r in left]==[(r['key'],r['text'],r['spoken']) for r in right],
            '必须分开比较不同语料，各臂的键、顺序、原文和参考读法须完全相同')
    rows = []
    for a,b in zip(left,right):
        paired = a['valid'] and b['valid']
        good = a['success'] and b['success']
        status = ('缺录' if not paired else '完成未知' if None in (a['complete'],b['complete']) else
                  '双方成功' if good else '恢复' if b['success'] else '退化' if a['success'] else '双方失败')
        risk = []
        if b['head_deletion']: risk.append('读回首部疑似缺字')
        if b['head_mismatch'] and a['head_mismatch'] is False: risk.append('候选读回首字符不同')
        if (b.get('weak_before_cut_ms') or 0)>=20: risk.append('裁剪前弱能量')
        if good and a['active_ms']-b['active_ms']>=max(150,a['active_ms']*.20): risk.append('活跃时长显著缩短')
        if b['success'] and b.get('sustained_lead_ms') is None: risk.append('没有持续响')
        row=dict(base=base['run'],run=other['run'],key=a['key'],text=a['text'],status=status,
                 paired_success=good,exact=a.get('sha256')==b.get('sha256') if paired else None,
                 baseline_code=a['original_code'],candidate_code=b['original_code'],chosen_code=b['frame0'],
                 switched=b['switched'],margin=b.get('margin'),review=risk)
        for k in FIELDS:
            x,y = a.get(k),b.get(k)
            row['delta_'+k] = y-x if x is not None and y is not None else None
        row['baseline_heard'],row['candidate_heard'] = a.get('heard'),b.get('heard')
        row['baseline_head_deletion'],row['candidate_head_deletion'] = a['head_deletion'],b['head_deletion']
        rows.append(row)
    indices = [i for i,r in enumerate(rows) if r['paired_success']]
    ok = [rows[i] for i in indices]
    return dict(base=base['run'],run=other['run'],states=Counter(r['status'] for r in rows),
                exact=sum(r['exact'] is True for r in rows),paired=sum(r['exact'] is not None for r in rows),
                paired_success=len(ok),rtf_left=weighted([left[i] for i in indices]),rtf_right=weighted([right[i] for i in indices]),
                changed_lengths=sum(r['delta_audio_ms'] not in (None,0) for r in rows),
                paired_deltas={k:distribution(r['delta_'+k] for r in ok) for k in FIELDS},
                switched_outcomes=Counter(r['status'] for r in rows if r['switched']),rows=rows)


def build(paths,backs):
    require(len({p.name for p in paths})==len(paths),'运行名重复')
    notes = []
    index = rb.readbacks(backs,notes)
    files = [p if p.suffix=='.jsonl' else p/'readback.jsonl' for p in backs]
    arms = [examine(p,index) for p in paths]
    for arm in arms:
        arm['summary'] = summary(arm['rows'])
    return dict(notes=notes,arms=arms,pairs=[compare(arms[0],r) for r in arms[1:]],
                readback_sha256={str(p):digest(p) for p in files if p.is_file()},
                audit_sha256=digest(Path(__file__)),report_sha256=digest(Path(rb.__file__)),
                readback_code_sha256=digest(Path(sys.modules['readback'].__file__)))


def f(x,d=1):
    return '—' if x is None else f'{x:.{d}f}'


def spread(item):
    return f(item['median'])+' / '+f(item['p95'])


def markdown(doc):
    lines = ['# 直连合成的首响与音频对照','']
    def table(header,rows):
        def line(cells):
            return '| '+' | '.join(str(c).replace('|','\\|').replace('\n',' ') for c in cells)+' |'
        lines.extend([line(header),line(['---']*len(header)),*(line(row) for row in rows),''])
    arms = [(r['run'],r['summary']) for r in doc['arms']]
    lines.append('成功要求录音已核验、worker 报告完成且至少一个活跃窗。未完成和全静音可能重叠。RTF 为总请求时间除以总音频时长，包含录音内的静音。缺录时不报告全量 RTF。')
    lines.append('')
    table(['运行','成功 / 计划','缺录','完成未知','未完成','全静音','未完成且静音','完成但静音','未完成仍有声','成功 RTF','全量 RTF'],
          [(n,f"{s['success']} / {s['expected']}",s['expected']-s['valid'],s['unknown'],s['incomplete'],s['silent'],
            *(s['worker_silence'].get(k,0) for k in ['incomplete_silent','complete_silent','incomplete_active']),
            f(s['rtf_success'],4),f(s['rtf_all'],4)) for n,s in arms])
    lines.extend(['## 播放时间','', '单位为毫秒，每格按中位数 / P95 展示。首包统计全部已录请求，其他列仅统计成功项。P95 取升序第 ⌈0.95n⌉ 项。',''])
    table(['运行','首包','收到首活跃窗','原样首响','裁后首响','原样持续响','裁后持续响','裁后断供'],
          [(n,spread(s['all_first']),*(spread(s['ok'][k]) for k in ['detect_ms','raw_onset_ms','trim_onset_ms',
            'raw_sustained_ms','trim_sustained_ms','trim_stall_ms'])) for n,s in arms])
    table(['运行','原样断供条数','裁后断供条数','裁后有声区间断供条数','迟起音','成功但无持续响','句内长停顿','长尾','有削波 / 超阈','裁剪前弱响','读回首部疑缺 / 已读回'],
          [(n,*s['stalled'].values(),s['late'],s['no_sustain'],s['long_inside'],s['long_tail'],f"{s['clipped']} / {s['over_clip']}",
            s['weak_cut'],f"{s['head_deletions']} / {s['readbacks']}" if s['readbacks'] else '无配对') for n,s in arms])
    for run in doc['arms']:
        s=run['summary']
        long=[r['key']+' '+f(r['inner_max_ms'],0)+' ms' for r in run['rows'] if r.get('long_gaps')]
        late=[r['key']+' '+f(r['lead_ms'],0)+' ms' for r in run['rows'] if (r.get('lead_ms') or 0)>=640]
        lines.extend([f"{run['run']} 成功样本中，裁后累计断供 ≥40 ms 的有 {s['trim_stall_40']} 条，首活跃窗早于持续响至少 100 ms 的有 {s['separated']} 条。长停顿为 {'、'.join(long) or '无'}，迟起音前导为 {'、'.join(late) or '无'}。",''])
        if s['readbacks']:
            lines.extend([f"{run['run']} 有 {s['readbacks']} 条读回通过核对。字面 / 规范参考的总字符编辑率为 {f(s['literal_cer']*100,2)}% / {f(s['spoken_cer']*100,2)}%。首字符不符 {s['head_mismatches']} 条，按规范参考对齐从首字开始删除 {s['head_deletions']} 条。",''])
        elif doc['readback_sha256']:
            lines.extend([f"{run['run']} 没有可验证的同录音读回。",''])
    lines.extend(['24 kHz 单声道 PCM16，每 10 ms 算一次 RMS，严格大于 0.01 为活跃。持续响从 50 ms 内至少 3 个活跃窗的第一个活跃窗算起。起音时间均从请求开始，按数据包到达时间重建即时播放，遇断供就顺延。原样播放从首包开始，裁后播放在收齐首个活跃窗后开始，最多保留 30 ms 前导。仅模拟裁头，不模拟网关重试、停顿压缩、输出设备或网络缓存。','',
                  '断供是播放等待新包的累计时长，有声区间只计首末活跃窗之间的断供。迟起音按前导 ≥640 ms，长停顿和长尾按 ≥1200 ms。削波计绝对值 ≥32767 的样点，超过 0.1% 单列。裁切点前 80 ms 内至少 20 ms 的 RMS 超过 0.003 标记为弱响，可能是轻辅音或底噪。首字符风险另看未裁剪音频的读回对齐和活跃时长下降至少 150 ms 且至少 20% 的配对。以上信号只用于选择复听位置，不能判定漏字、韵律或音质。','',
                  '## 首码 468 的误判','', '只统计原始首码可确认且未改码的录音。改码样本的原始表现须回到未改码对照核实。',''])
    data=[]
    for n,s in arms:
        for label,key in [('全静音','code468_silent'),('全静音或迟起音','code468_silent_or_late')]:
            counts=s[key]
            data.append((n,label,*(len(counts[k]) for k in ('tp','fp','fn','tn','excluded')),', '.join(counts['fp']) or '—'))
    table(['运行','以 468 预测','命中','误报','漏报','正确排除','排除分析','误报样本'],data)
    for p in doc['pairs']:
        diff=p['paired_deltas']
        lines.extend([f"## {p['run']} 相对 {p['base']}",'',
          f"有效配对 {p['paired']} 条，PCM 逐字节相同 {p['exact']} 条，总时长变化 {p['changed_lengths']} 条。双方成功 {p['paired_success']} 条，配对加权 RTF 从 {f(p['rtf_left'],4)} 到 {f(p['rtf_right'],4)}。恢复 {p['states'].get('恢复',0)} 条，退化 {p['states'].get('退化',0)} 条。",'',
          f"仅在双方成功项中，逐对裁后首响差值中位数为 {f(diff['trim_onset_ms']['median'])} ms，裁后断供差值中位数为 {f(diff['trim_stall_ms']['median'])} ms。活跃时长总变化 {f(diff['active_ms']['total'])} ms，首末活跃窗跨度总变化 {f(diff['span_ms']['total'])} ms。",'',
          '下表按固定输入顺序列出每一对。差值均为候选减参考，单位毫秒。两边全静音的活跃时长差值可以为零。',''])
        ref=doc['arms'][0]['rows']
        other=next(a for a in doc['arms'] if a['run']==p['run'])['rows']
        detail=[]
        for a,b,r in zip(ref,other,p['rows']):
            code=lambda x:str(x['frame0']) if x['frame0'] is not None else '—'
            detail.append((r['key'],r['status'],code(a)+' → '+code(b),f(r['delta_first_ms']),f(r['delta_raw_onset_ms']),
                           f(a.get('trim_onset_ms'))+' → '+f(b.get('trim_onset_ms')),f(r['delta_trim_sustained_ms']),
                           f(r['delta_trim_stall_ms']),f(r['delta_active_ms'],0),f(r['delta_span_ms'],0),
                           '，'.join(dict.fromkeys([*b['flags'],*r['review']])) or '—'))
        table(['键','状态','首帧','首包差','原样首响差','裁后首响','裁后持续响差','裁后断供差','活跃差','跨度差','候选复听提示'],detail)
    lines.extend(['## 来源和局限','', '按固定请求全文与顺序核对探针清单，worker 日志只记录前 24 字，按唯一前缀和包数配对。逐条核对 PCM 哈希、长度、时序和探针重算值。源文件、环境、日志、读回和 PCM 哈希见同目录 JSON。多项配置同时改变时，差异不能归因于单个开关。',''])
    for note in doc['notes']+[a['run']+' '+x for a in doc['arms'] for x in a['notes']]: lines.append('- '+note)
    return '\n'.join(lines)+'\n'


def export(doc,out):
    md = markdown(doc)
    raw = json.dumps(doc,ensure_ascii=False,allow_nan=False,indent=2)+'\n'
    out.mkdir(parents=True,exist_ok=False)
    (out/'report.md').write_text(md,encoding='utf8')
    (out/'report.json').write_text(raw,encoding='utf8')
    for group in ['arms','pairs']:
        data = [row for item in doc[group] for row in item['rows']]
        if not data: continue
        names = list(dict.fromkeys(k for row in data for k in row))
        with (out/(group+'.csv')).open('x',newline='',encoding='utf-8-sig') as fobj:
            writer = csv.DictWriter(fobj,fieldnames=names)
            writer.writeheader()
            for row in data:
                writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else v for k,v in row.items()})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths',type=Path,nargs='+')
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--rb',type=Path,action='append',default=[])
    args=parser.parse_args()
    doc=build(args.paths,args.rb)
    export(doc,args.out)
    for arm in doc['arms']:
        s=arm['summary']
        print(arm['run'],s['success'],'/',s['expected'],'success. RTF',f(s['rtf_success'],4),f(s['rtf_all'],4))
    return 2 if any(a['summary']['valid']!=a['summary']['expected'] or a['summary']['unknown'] for a in doc['arms']) else 0


if __name__=='__main__':
    raise SystemExit(main())
