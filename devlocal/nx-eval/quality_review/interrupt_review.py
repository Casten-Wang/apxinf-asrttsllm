"""Offline audit of archived interruption probes, recovery chains and wire guards.
Run from nx-eval with python3 -B quality_review/interrupt_review.py [run ...].
A run is an immediate subdirectory of runs. No network or archive writes.
"""
import argparse
from collections import Counter
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path
import re
import statistics
import unicodedata
import wave

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT = ['refB-recovery', 'refB-wire', 'diagV-barge', 'devJS', 'devJS23']
POS = ['p_cancel', 'p_stop', 'p_switch_weather', 'p_wrong_wait']
BACK = ['b_dui', 'b_en', 'b_haode']
NOISE = ['noise_babble_m18dbfs_3s', 'noise_white_m12dbfs_3s']
EXPECTED = {'voice': POS + BACK + NOISE + ['echo'], 'recovery': POS + BACK + ['echo'],
            'wire': 'sentinel_pre odd jitter pause burst silence odd_reset reset_active reconnect sentinel_post'.split()}
STORY, FOLLOW, SHORT = 'w04_story', 'w00_weather', 'n02_short_command'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


CAT = {r['id']: r for r in load(ROOT / 'catalog.json') if r['id'] in EXPECTED['voice'] + [STORY, FOLLOW, SHORT]}


def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFKC', s).casefold()
                   if not c.isspace() and not unicodedata.category(c).startswith('P'))


def number(t):
    return type(t) in (float, int) and math.isfinite(t)


def stats(values):
    v = sorted(t for t in values if number(t))
    return dict(n=len(v), p50=statistics.median(v) if v else None,
                p95=v[math.ceil(.95*len(v))-1] if v else None)


def wav(path, rate):
    with wave.open(str(path), 'rb') as f:
        data = f.readframes(f.getnframes())
        if (f.getnchannels(), f.getsampwidth(), f.getframerate(), len(data)) != (1, 2, rate, 2*f.getnframes()):
            raise ValueError('bad_wav')
        return sha(data), len(data)


def audit_follow(r, d):
    floor = r.get('follow_order')
    follow = r.get('follow') or {}
    d.update(attempt=r.get('follow_attempted') is True, raw_follow=r.get('follow_ok'),
             follow_ok=False, raw_pass=r.get('passed'), issues=r.get('issues'),
             response_ok=(r.get('response') or {}).get('ok'), follow_gap=r.get('follow_after_drain_ms'))
    if not d['attempt'] or not number(floor) or not number(r.get('follow_end_ms')):
        return
    ev = [e for e in r['events'] if e['order'] > floor]
    asr = [e for e in ev if e['type']=='asr_final']
    finals = [e for e in ev if e['type']=='llm_final']
    if len(asr)!=1 or len(finals)!=1:
        return
    ep = asr[0]['epoch']
    packets = [p for p in r['timeline'] if p['order'] > floor]
    idle = [e for e in ev if e.get('state')=='idle' and e.get('epoch')==ep]
    onset = next((p['onset_ms'] for p in packets if number(p.get('onset_ms'))), None)
    d['follow_reply'] = finals[0].get('text')
    if (r.get('follow_ok') is True and follow.get('ok') is True and onset is not None
            and r.get('input_hashes', {}).get(FOLLOW)==CAT[FOLLOW]['sha256']
            and ep > r['follow_floor'] and finals[0].get('epoch')==ep and d['follow_reply']
            and norm(asr[0]['text'])==norm(CAT[FOLLOW]['ref']) and idle and packets
            and all(p['accepted'] and p['epoch']==ep for p in packets)
            and asr[0]['order'] < packets[0]['order'] <= packets[-1]['order'] < finals[0]['order'] < idle[-1]['order']
            and not any(e['type'] in ('barge_in','error') or e.get('failed') for e in ev)
            and number(d['follow_gap']) and d['follow_gap'] >= 200 and onset >= r['follow_end_ms']):
        d.update(follow_ok=True, follow_ms=onset-r['follow_end_ms'])


def interrupt(r, folder, protocol, d):
    rec = protocol=='recovery'
    key = d['id']
    bad = d['invalid']
    d['kind'] = 'positive' if key in POS else 'backchannel' if key in BACK else 'noise' if key in NOISE else 'echo'
    if rec:
        hashes = r['input_hashes']
        d.update(source=hashes.get(STORY), injection=hashes.get('injection'), raw_pass=r.get('passed'),
                 issues=r.get('issues'), attempt=r.get('follow_attempted'), raw_follow=r.get('follow_ok'))
        if r.get('expect_cut') is not (key in POS):
            bad.append('label')
    else:
        d.update(source=r.get('source_sha256'), injection=r.get('inject_sha256'), error=r.get('error'))
        if r.get('compromised') or r.get('eos'):
            bad.append('wrong_context')
    if d['source']!=CAT[STORY]['sha256']:
        bad.append('story_hash')
    length = 32768 if key=='echo' else round(CAT[key]['sec']*32000)
    if key!='echo' and d['injection']!=CAT[key]['sha256']:
        bad.append('injection_hash')
    if rec or key=='echo':
        filename = f'recovery_{key}_inject.wav' if rec else Path(r['tag']).name+'.inject.wav'
        if wav(folder/filename, 16000)!=(d['injection'], length):
            bad.append('injection_wav')
        if rec and (r['files'].get(filename)!=d['injection'] or r['stages']['injection']['bytes']!=length):
            bad.append('injection_manifest')
    if not rec and r.get('inject_sec')!=length/32000:
        bad.append('duration')
    if r.get('active_at_inject') is not True or not number(r.get('inject_ms')):
        bad.append('inactive')
        return
    t = r['inject_ms']
    if rec:
        events = r['events']
        timeline = r['timeline']
        floor = r['inject_order']
        end = r.get('follow_order', math.inf)
        if not r['queued_at_inject_ms']>0 or t-r['story_onset_ms']<180:
            bad.append('inactive_queue')
    else:
        events = [dict(e, at_ms=at, order=at) for at,e in r['events']]
        timeline = [dict(order=at, at_ms=at, epoch=ep, nbytes=n) for at,ep,n in r['timeline']]
        floor, end = t, math.inf
        if t-timeline[0]['at_ms']<179.98:
            bad.append('inactive_queue')
    ep = timeline[0]['epoch']
    before = [e for e in events if e['order'] <= floor]
    story = [e for e in before if e['type']=='asr_final']
    if (len(story)!=1 or norm(story[0]['text'])!=norm(CAT[STORY]['ref']) or story[0]['epoch']!=ep
            or any(e['type'] in ('llm_final', 'barge_in', 'error') for e in before)):
        bad.append('story_context')
    after = [e for e in events if floor < e['order'] <= end]
    cuts = [e for e in after if e['type']=='barge_in' and e.get('reason')=='speech_barge_in']
    cut = cuts[0] if cuts else None
    d.update(cut=bool(cut), correct=bool(cut)==(key in POS), cut_ms=r.get('cut_ms'),
             delay_from_pcm=t-timeline[0]['at_ms'], extra_cuts=max(0,len(cuts)-1))
    if cut:
        if (cut['epoch']<=ep or not number(d['cut_ms']) or d['cut_ms']<0
                or abs(cut['at_ms']-t-d['cut_ms'])>.011):
            bad.append('cut_evidence')
        d['stale'] = sum(p['order']>cut['order'] and p['epoch']<cut['epoch'] for p in timeline)
        d['stale_disagreement'] = d['stale']!=r.get('stale_packets' if rec else 'stale')
        d['stale_delta'] = sum(e['type']=='llm_delta' and e['epoch']==ep and e['order']>cut['order'] for e in after)
        d['old_final'] = any(e['type']=='llm_final' and e['epoch']==ep for e in after)
        if rec:
            d['cancelled_queue_ms'] = cut.get('cancelled_queue_ms')
        new_asr = [e for e in after if e['type']=='asr_final' and e['epoch']>cut['epoch'] and e['order']>cut['order']]
        d['asr'] = [e['text'] for e in new_asr]
        new = new_asr[0]['epoch'] if len(new_asr)==1 else None
        d['new_pcm'] = any(p['epoch']==new and cut['order']<p['order']<=end and p['nbytes']>0 for p in timeline)
        d['finals'] = [e['text'] for e in after if e['type']=='llm_final' and e['epoch']==new]
        d['new_delta_replacement'] = any(e['type']=='llm_delta' and e['epoch']==new and '\ufffd' in e.get('delta','') for e in after)
        d['new_clause_replacement'] = any(e['type']=='tts_clause' and e['epoch']==new and '\ufffd' in e.get('text','') for e in after)
        d['replacement_char'] = any('\ufffd' in text for text in d['finals'])
    else:
        if d['cut_ms'] is not None:
            bad.append('cut_evidence')
        if not any(e['type']=='llm_final' and e['epoch']==ep for e in after):
            bad.append('incomplete_no_cut_window')
    if rec:
        audit_follow(r, d)
    # Preserve notification evidence even when subsequent TTS/follow processing fails.
    d['downstream_error'] = bool(r.get('error') or any(e['type']=='error' or e.get('failed') for e in after))


def wire(r, d):
    key, bad = d['id'], d['invalid']
    ev, tx = r['events'], r['tx']
    d.update(raw_pass=r.get('passed'), issues=r.get('errors'), source=r.get('input_sha256'),
             sent=r.get('sent_pcm_sha256'), received=r.get('received_pcm_sha256'), finals=r.get('finals'))
    src = None if key=='silence' else STORY if key=='reset_active' else SHORT
    if r['source']!=src or d['source']!=(sha(bytes(40960)) if src is None else CAT[src]['sha256']):
        bad.append('source')
    parts = [p for p in tx if p[0] in ('speech','silence')]
    if (not parts or sum(x[1] for x in parts)!=r['input_bytes'] or sum(x[1] for x in tx)!=r['sent_bytes']
            or not re.fullmatch('[0-9a-f]{64}', d['sent'] or '')):
        bad.append('tx')
    d['max_tx_gap_ms'] = max((b[3]-a[3] for a,b in zip(parts,parts[1:])), default=None)
    pcm = [e for e in ev if e['type']=='pcm']
    eos = [e for e in ev if e['type']=='send_end_of_speech']
    asrs = [e for e in ev if e['type']=='asr_final']
    d['accepted'] = len(eos)==len(asrs)==1 and asrs[0].get('trigger')=='explicit_eos' and asrs[0]['ms']>=eos[0]['ms']
    d['asr_exact'] = bool(src and len(r['asr'])==1 and norm(r['asr'][0])==norm(CAT[src]['ref']))
    d.update(pcm=len(pcm), leak=sum(bool(e['leak']) for e in pcm), inflight=0, post_ack=0, stale=0)
    if key in ('odd_reset','reset_active'):
        index = next((i for i,e in enumerate(ev) if e['type']=='send_reset'), None)
        if index is None:
            bad.append('no_reset')
            return
        floor = max([e['epoch'] for e in ev[:index] if e['type'] in ('pcm','ready')], default=-1)
        ack = next((j for j,e in enumerate(ev) if j>index and e.get('epoch',-1)>floor and
                    ((e['type']=='barge_in' and e.get('reason')=='reset') or
                     (e['type']=='state' and e.get('state')=='idle'))), None)
        if ack is None:
            bad.append('no_ack')
            return
        d['ack_ms'] = r['ack_ms']-r['reset_ms']
        if r['reset_epoch']!=ev[ack]['epoch'] or abs(ev[ack]['ms']-r['ack_ms'])>1:
            bad.append('ack_disagreement')
        window = len(ev)
        if key=='odd_reset':
            window = next((i for i,e in enumerate(ev) if i>ack and e['type']=='same_socket_recovery'), None)
            if window is None:
                bad.append('missing_recovery')
                return
        d['window_ms'] = (ev[window]['ms'] if window<len(ev) else r['elapsed_ms'])-r['ack_ms']
        d['inflight'] = sum(e['type']=='pcm' for e in ev[index+1:ack])
        d['post_ack'] = sum(e['type']=='pcm' for e in ev[ack+1:window])
        d['stale'] = sum(e['type']=='pcm' and e['epoch']<ev[ack]['epoch'] for e in ev[ack+1:])
        if d['window_ms'] < (900 if key=='reset_active' else 250):
            bad.append('short_window')
    if key=='silence':
        d['window_ms'] = r['elapsed_ms']-eos[0]['ms']
        if d['window_ms']<1300:
            bad.append('short_window')
    if (d['pcm'],d['leak'],d['inflight'],d['stale'])!=(r['audio_packets'],r['leak_packets'],r['in_flight_packets'],r['stale_after_ack']):
        bad.append('packet_counts')
    d['correct'] = bool(d['raw_pass'] is True and not d['issues'] and not d['post_ack'] and not d['leak']
                        and not d['stale'] and (d['asr_exact'] if src else not pcm and not asrs and not d['finals']))


def signals(path):
    result = []
    if path.is_file():
        for line in path.read_text(errors='replace').splitlines():
            if line.startswith(('[barge-acoustic] ', '[barge-semantic] ')):
                try:
                    data = json.loads(line.split(' ',1)[1])
                except ValueError:
                    continue
                result.append({k:data[k] for k in ('session','decision','frames','normal_frames','probe','intent_match','chars','asr_wall_ms') if k in data})
    return result


def summarize(rows, protocol):
    valid = [r for r in rows if not r['invalid']]
    s = dict(total=len(rows), valid=len(valid), correct=sum(r['correct'] for r in valid),
             raw_pass=sum(r.get('raw_pass') is True for r in rows), invalid=[r['id'] for r in rows if r['invalid']])
    if protocol=='voice':
        del s['raw_pass']
    if protocol=='wire':
        spoken = [r for r in valid if r['id']!='silence']
        s.update(spoken=len(spoken), accepted=sum(r['accepted'] for r in spoken), exact=sum(r['asr_exact'] for r in spoken),
                 leak=sum(r['leak'] for r in valid), packets=sum(r['pcm'] for r in valid))
        return s
    cuts = [r for r in valid if r['cut']]
    for k in ('positive','backchannel','noise','echo'):
        members = [r for r in valid if r['kind']==k]
        s[k] = [sum(r['cut'] for r in members), len(members)]
    s.update(notify_ms=stats(r['cut_ms'] for r in cuts if r['kind']=='positive'), cuts=len(cuts),
             stale=sum(r['stale'] for r in cuts), old_final=sum(r['old_final'] for r in cuts),
             stale_delta=sum(r['stale_delta'] for r in cuts), new_asr=sum(len(r['asr'])==1 for r in cuts), new_pcm=sum(r['new_pcm'] for r in cuts),
             new_final=sum(len(r['finals'])==1 for r in cuts), damaged=sum(r['replacement_char'] for r in cuts),
             downstream_errors=sum(r['downstream_error'] for r in valid))
    if protocol=='recovery':
        follows = [r for r in valid if r.get('follow_ok')]
        s.update(attempts=sum(r.get('attempt') is True for r in valid), follow_ok=len(follows),
                 raw_follow=sum(r.get('raw_follow') is True for r in rows), follow_ms=stats(r['follow_ms'] for r in follows),
                 passed=sum(r['correct'] and r.get('raw_pass') is True and r.get('follow_ok') and not r.get('stale')
                            and r['response_ok'] is True and not r['downstream_error'] for r in valid))
    return s


def review(folder, protocol):
    if protocol not in EXPECTED:
        raise ValueError(protocol)
    info = load(folder/'invocation.json')
    hashes = load(folder/'sha.json')
    env = load(folder/'env.json')
    def recorded(suffix):
        hits = [v for k,v in hashes.items() if k.endswith('/'+suffix)]
        return hits[0] if len(hits)==1 else None
    version = {name:recorded(name) for name in (protocol+'.py','catalog.json','corpus.py')}
    app = Path(info['app']).name
    code = 'apps/'+app+'/gateway/session_orchestrator.py'
    gateway = recorded(code)
    source_matches = (ROOT/code).is_file() and sha((ROOT/code).read_bytes())==gateway
    verified = all(sha((ROOT/name).read_bytes())==v for name,v in version.items())
    archive = folder/(protocol+'.jsonl')
    data = [json.loads(line) for line in archive.read_text().splitlines() if line.strip()]
    inputs = [r for r in data if protocol!='voice' or r.get('group')=='interrupt']
    id_field = 'case' if protocol=='wire' else 'id'
    counts = Counter(r.get(id_field) for r in inputs)
    rows = []
    for r in inputs:
        key = r.get(id_field)
        d = dict(id=key, invalid=[])
        rows.append(d)
        if key not in EXPECTED[protocol]:
            d['invalid'].append('unknown_case')
            continue
        if counts[key]!=1:
            d['invalid'].append('duplicate')
        try:
            wire(r,d) if protocol=='wire' else interrupt(r,folder,protocol,d)
        except (KeyError, IndexError, TypeError, AttributeError, ValueError, OSError, wave.Error, EOFError) as error:
            d['invalid'].append(type(error).__name__)
    config = {k:v for k,v in env.items() if k.startswith(('VAD_BARGE_', 'BARGE_IN_', 'VAD_ONSET_', 'APXINF_QWEN3TTS_CODEC_'))}
    return dict(run=folder.name, protocol=protocol, version=version, verified=verified, gateway=gateway,
                gateway_match=source_matches, app=app, config=config, commands=info['commands'], data_sha=sha(archive.read_bytes()),
                missing=[key for key in EXPECTED[protocol] if counts[key]==0], excluded=len(data)-len(inputs),
                signals=signals(folder/'gw.log') if protocol=='voice' else [], rows=rows, summary=summarize(rows,protocol))


def pair(a,b):
    if a['protocol']!=b['protocol']:
        raise ValueError('different protocols')
    protocol = a['protocol']
    left, right = ({r['id']: r for r in item['rows'] if not r['invalid']} for item in (a,b))
    pairs = []
    for key in EXPECTED[protocol]:
        x, y = left.get(key), right.get(key)
        p = dict(id=key)
        pairs.append(p)
        if key=='echo':
            p['excluded'] = 'dynamic'
        elif not a['verified'] or not b['verified'] or a['version']!=b['version']:
            p['excluded'] = 'protocol'
        elif not x or not y:
            p['excluded'] = 'missing_or_invalid'
        elif any(x.get(k)!=y.get(k) for k in ('source','injection','sent')):
            p['excluded'] = 'input'
        else:
            p.update(left=x['correct'], right=y['correct'])
            if key in POS and x['cut'] and y['cut']:
                p['delta_ms'] = y['cut_ms']-x['cut_ms']
    valid = [p for p in pairs if 'excluded' not in p]
    return dict(left=a['run'], right=b['run'], protocol=protocol, rows=pairs, n=len(valid),
                gain=sum(p['right'] and not p['left'] for p in valid), loss=sum(p['left'] and not p['right'] for p in valid),
                delta_ms=stats(p.get('delta_ms') for p in valid))


def fmt(x):
    return f'{x:.2f}' if number(x) else '—'


def quant(s):
    return f"{fmt(s['p50'])} / {fmt(s['p95'])} ({s['n']})"


def ratio(pair):
    return '/'.join(map(str,pair)) if pair[1] else '—'


def text(items):
    return ' · '.join(' '.join(s.split()).replace('|','\\|')[:32] for s in items) or '—'


def render(report):
    lines = ['# 打断和协议存档复算', '', '在 nx-eval 目录复算以下存档。', '', '```sh',
             'python3 -B quality_review/interrupt_review.py '+' '.join(report['runs'])+' --out '+report['out'], '```', '',
             '## 采集范围', '', '|存档|协议|网关 SHA 前八位|采集/网关与本地一致|目标行/可评|另有非目标行|标准集缺项|无效行|',
             '|---|---|---|---|---|---|---|---|']
    groups = report['groups']
    for g in groups:
        s = g['summary']
        checks = '/'.join('是' if x else '否' for x in (g['verified'], g['gateway_match']))
        lines.append(f"|{g['run']}|{g['protocol']}|{(g['gateway'] or '—')[:8]}|{checks}|{s['total']}/{s['valid']}|{g['excluded']}|{','.join(g['missing']) or '—'}|{','.join(s['invalid']) or '—'}|")
    lines += ['', '采集比对包含采集脚本、语料加载器和目录清单。原始缺项按各协议默认集合列出，子集运行也会有缺项。重复项整组排除，错误和原始判定保留在 JSON。', '',
              '## 注入后的事件', '', '真切、附和、多种噪声、回声均为切断数/可评数。耗时为注入开始到收到通知的毫秒数，列出真切 p50 / p95（样本数）。p50 取中位数，p95 取向上整秩。后继 ASR、PCM、final 列的分母为全部切断数，U+FFFD 只在已收到的后继 final 中检查。旧包指切断通知后收到的较低 epoch PCM。', '',
              '|存档|真切|附和|噪声|动态回声|真切通知 ms|全部切断|旧包|后继 ASR|后继 PCM|后继 final|含 U+FFFD 的后继 final|',
              '|---|---|---|---|---|---|---|---|---|---|---|---|']
    probes = [g for g in groups if g['protocol']!='wire']
    for g in probes:
        s = g['summary']
        lines.append(f"|{g['run']}|{ratio(s['positive'])}|{ratio(s['backchannel'])}|{ratio(s['noise'])}|{ratio(s['echo'])}|{quant(s['notify_ms'])}|{s['cuts']}|{s['stale']}|{s['new_asr']}|{s['new_pcm']}|{s['new_final']}|{s['damaged']}|")
    lines += ['', '短窗 voice 以首包后 ≥180 ms 且最近 32 ms 有活动为注入条件。发送结束后补 1.6 s 静音，已切断时再等约 450 + 120 ms。未见 final 的后继可能被窗口截断。recovery 要求排播首个活动音后 ≥180 ms，首播或队列重启加 20 ms，跟踪到排空和追问。两种时钟分开呈现，均无法测量真实扬声器止声。', '',
              '## 同协议同静态输入配对', '', '只比较采集代码和目录哈希核验通过的有效行。动态回声依赖实际输出，永不配对。得失为右组相对左组的判定变化，voice 和 recovery 仅比较是否如期切断，wire 比较协议通过。通知差只取双方都切断的正例，按每条右减左后统计。', '',
              '|左 → 右|协议|配对数|得/失|真切通知差 ms，p50 / p95 (n)|', '|---|---|---|---|---|']
    for p in report['pairs']:
        lines.append(f"|{p['left']} → {p['right']}|{p['protocol']}|{p['n']}|{p['gain']}/{p['loss']}|{quant(p['delta_ms'])}|")
    for g in probes:
        s = g['summary']
        lines += ['', '## '+g['run'], '']
        if g['protocol']=='recovery':
            lines += [f"原始通过 {s['raw_pass']}/{s['total']}，复核结构通过 {s['passed']}/{s['valid']}。同连接追问尝试 {s['attempts']}/{s['valid']}，通过 {s['follow_ok']}/{s['valid']}。成功追问从输入结束到排播首个活动音为 {quant(s['follow_ms'])} ms。结构通过核验后继识别、音频、回复和状态恢复，不验证其是否符合请求。", '']
        if g['signals']:
            ac = [x for x in g['signals'] if 'decision' in x]
            hint = [x for x in g['signals'] if 'decision' not in x]
            ready = [x for x in hint if x.get('probe')=='ready']
            lines += [f"网关声学日志按顺序记录 {'、'.join(str(x.get('decision'))+' '+str(x.get('frames'))+' 帧' for x in ac)}。语义探针已返回 {len(ready)}/{len(hint)}，命中 {sum(x.get('intent_match') is True for x in ready)}/{len(ready)}。按日志汇总，客户端没有对应的网关会话标识。", '']
        lines += ['|注入|判定|通知 ms|取消的模拟播放队列 ms|后继识别|后继 final 摘录|', '|---|---|---|---|---|---|']
        for r in g['rows']:
            status = '无效' if r['invalid'] else ('真切' if r['cut'] else '未切') if r['correct'] else ('误切' if r['cut'] else '漏切')
            lines.append(f"|{r['id']}|{status}|{fmt(r.get('cut_ms'))}|{fmt(r.get('cancelled_queue_ms'))}|{text(r.get('asr',[]))}|{text(r.get('finals',[]))}|")
    for g in groups:
        if g['protocol']!='wire':
            continue
        s = g['summary']
        lines += ['', '## '+g['run']+' 协议断言', '',
                  f"原始通过 {s['raw_pass']}/{s['total']}，复核通过 {s['correct']}/{s['valid']}。有声输入中，显式 EOS 触发 {s['accepted']}/{s['spoken']}，识别归一化匹配 {s['exact']}/{s['spoken']}。原始记录标记泄漏 {s['leak']}/{s['packets']} 包。", '',
                  '|用例|通过|PCM 包|发送到确认 ms|在途包|确认后静默窗内包|窗长 ms|回复摘录|','|---|---|---|---|---|---|---|---|']
        for r in g['rows']:
            reset = r['id'] in ('odd_reset','reset_active')
            result = '无效' if r['invalid'] else '是' if r['correct'] else '否'
            lines.append(f"|{r['id']}|{result}|{r.get('pcm','—')}|{fmt(r.get('ack_ms'))}|{r.get('inflight','—') if reset else '—'}|{r.get('post_ack','—') if reset else '—'}|{fmt(r.get('window_ms'))}|{text(r.get('finals') or [])}|")
        lines += ['', '在途包只计发送重置到确认之间。odd_reset 等待空闲并在同一连接重发，reset_active 后的 reconnect 另建连接。静音从 EOS 开始计窗，主动重置从确认计至客户端结束，包含收尾开销。协议只检验本机 WebSocket 传输及响应结构，未核验操作是否执行。']
    lines += ['', '每种注入在每套中只观测一次。配对约束输入和采集版本，未控制输出故事、运行顺序、系统负载或网关配置。单个合成回声和两段噪声无法代表真实声场。本工具不推断物理止声、跨设备延迟或长期故障率。']
    return '\n'.join(lines)+'\n'


def build(runs, out):
    groups = []
    for label in runs:
        if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*',label):
            raise ValueError('invalid run name')
        folder = ROOT/'runs'/label
        kinds = [p for p in EXPECTED if (folder/(p+'.jsonl')).is_file()]
        if not kinds:
            raise ValueError('no supported records in '+label)
        groups.extend(review(folder,p) for p in kinds)
    paired = [pair(a,b) for a,b in combinations(groups,2) if a['protocol']==b['protocol']]
    return dict(runs=runs, out=out, groups=groups, pairs=paired)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs', nargs='*', default=DEFAULT)
    parser.add_argument('--out', default='interrupt_archive', help='output basename inside quality_review')
    args = parser.parse_args()
    if not re.fullmatch(r'interrupt_[A-Za-z0-9_-]+',args.out) or len(args.runs)!=len(set(args.runs)):
        parser.error('Use a distinct list of run names and an output stem starting with interrupt_')
    report = build(args.runs,args.out)
    for ext,data in (('md',render(report)), ('json',json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)+'\n')):
        target = HERE/(args.out+'.'+ext)
        if target.is_symlink():
            raise ValueError('output must not be a symlink')
        target.write_text(data,encoding='utf-8')
        print(target)


if __name__=='__main__':
    main()
