#!/usr/bin/env python3
"""只读审计 C11 和 Ack20 的两种打断存档。默认打印中文，--json 输出逐条证据。"""
import argparse
from collections import Counter
from pathlib import Path
import statistics
import json
import sys
import wave
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from quality_review.interactions15 import compare as source
from quality_review import interrupt_review as ir

ACK = ('p_stop', 'p_cancel', 'p_wrong_wait')
POS = ACK + ('p_switch_weather',)
BASE = {'recovery': 'matchC13-recovery', 'voice': 'warm16C-barge'}
REPLAY = 'barge_ack_replayed'
HOLD = 'barge_ack_hold_ms'
PCM_REF = 'd7a27a2461db25fa9eba4c242345126fad2fb7ce2ff57ee553027d393ffad1a7'
ACK_METRICS = ('cut_to_voice_ms', 'end_to_voice_ms', 'asr_to_pcm_ms', 'asr_to_voice_ms',
               'pcm_to_voice_ms', 'ttfa_ms', 'tts_first_ms', 'tts_prebuffer_ms', 'idle_minus_end_ms')
ERRORS = (KeyError, TypeError, ValueError, AttributeError, IndexError, OSError, EOFError, wave.Error, OverflowError)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def close(x, y):
    return x == y if x is None or y is None else ir.number(x) and abs(x-y) <= .03


def one(items, what):
    values = list(items)
    require(len(values) == 1, what + '_count')
    return values[0]


def traces(raw, rec):
    if rec:
        events, packets = raw['events'], raw['timeline']
        merged = sorted(events + packets, key=lambda e: e['order'])
        require(all(a['order'] < b['order'] and a['at_ms'] <= b['at_ms']
                    for a,b in zip(merged, merged[1:])), 'clock_or_order')
    else:
        events = [dict(e, at_ms=t, order=t) for t,e in raw['events']]
        packets = [dict(at_ms=t, order=t, epoch=ep, nbytes=n) for t,ep,n in raw['timeline']]
    for seq in (events, packets):
        require(seq and all(a['order'] <= b['order'] for a,b in zip(seq,seq[1:])), 'unsorted_trace')
        require(all(ir.number(e['at_ms']) and type(e['epoch']) is int for e in seq), 'bad_trace')
    return events, packets


def onset(data):
    # Complete, non-overlapping 10 ms blocks of little-endian signed PCM, RMS > -40 dBFS.
    x = np.frombuffer(data[:len(data)//480*480], '<i2').astype(float).reshape(-1,240)
    hits = np.flatnonzero((x*x).mean(axis=1) > (32768*.01)**2)
    return int(hits[0])*10 if len(hits) else None


def playback(folder, raw, packets, ep, rec, name='response'):
    wav = f"recovery_{raw['id']}_epoch{ep}.wav" if rec else source.tag(raw['tag'])+'.wav'
    path = folder/wav
    require(path.resolve().parent == folder.resolve(), 'unsafe_media')
    with wave.open(str(path), 'rb') as f:
        require(f.getparams()[:3] == (1,2,24000), 'pcm_format')
        data = f.readframes(f.getnframes())
    selected, chunks, offset = [], [], 0
    for p in packets:
        if rec and p['epoch'] != ep:
            continue
        n = p['nbytes']
        require(type(n) is int and n > 0 and n%2 == 0, 'pcm_length')
        if p['epoch'] == ep:
            require(not rec or p['accepted'] is True, 'rejected_response_packet')
            selected.append(p)
            chunks.append(data[offset:offset+n])
        offset += n
    require(len(data) == offset and selected, 'packet_file_size')
    pcm = b''.join(chunks)
    digest = ir.sha(pcm)
    if rec:
        require(raw['files'][wav] == digest, 'pcm_manifest')
    else:
        stream = raw['epoch_playback'][str(ep)]
        require(stream['timeline'] == [[p['at_ms'],ep,p['nbytes']] for p in selected], 'epoch_timeline')
    lead = onset(pcm)
    pos, end, first = 0, 0, None
    for p,chunk in zip(selected,chunks):
        t = p['at_ms']
        begin = t + (20 if rec else 0) if t > end else end
        dur = len(chunk)/48
        end = begin + dur
        if rec:
            offset = onset(chunk)
            active = None if offset is None else begin+offset
            require(all(close(p[k], v) for k,v in [('begin_ms',begin),('end_ms',end),('onset_ms',active)]), 'packet_clock')
            if first is None:
                first = active
        elif lead is not None and pos <= lead < pos+dur:
            first = begin+lead-pos
        pos += dur
    require(first is not None, 'inaudible_pcm')
    arrival = selected[0]['at_ms']
    if rec:
        origin = raw['inject_end_ms' if name == 'response' else 'follow_end_ms']
        for key,value in [('pcm_ms',arrival),('onset_ms',first),('playout_end_ms',end)]:
            require(close(raw[name][key], value-origin), name+'_'+key)
    else:
        for key,value in [('pcm_ms',arrival),('voice_ms',first),('play_end_ms',end),('lead_ms',lead)]:
            require(close(stream[key],value), key)
    return dict(wav=wav, pcm_sha256=digest, pcm_bytes=len(pcm), duration_ms=pos,
                arrival_ms=arrival, voice_ms=first, end_ms=end, last_ms=selected[-1]['at_ms'])


def local_ack(folder, raw, events, packets, cut, ep, rec, warm, issues, errors):
    ev = [e for e in events if e['epoch'] == ep]
    def event(kind):
        return one((e for e in ev if e['type'] == kind),kind)
    asr, delta, clause, final = map(event, ('asr_final','llm_delta','tts_clause','llm_final'))
    idle = one((e for e in ev if e.get('state') == 'idle'), 'idle')
    speaking = one((e for e in ev if e.get('state') == 'speaking'), 'speaking')
    metrics = final['metrics']
    early = event('metrics')
    require(rec or raw.get('metrics') == metrics, 'final_metrics_summary')
    require(ir.norm(asr['text']) and delta['delta'] == clause['text'] == final['text'] == '好的。', 'ack_text')
    require(all(e['reply_source']=='local_barge' and e['llm_generated'] is False and e['tool_executed'] is False
                and e['barge_action']==final['barge_action'] in ('wait','stop') for e in (delta,final,metrics)), 'ack_route')
    require(metrics['epoch']==ep and metrics['clauses']==1 and clause['failed'] is False and clause['tail_cut'] is False
            and clause['attempts']==1 and clause['sample_rate']==24000, 'ack_completion')
    result = playback(folder,raw,packets,ep,rec)
    t, voice = result['arrival_ms'], result['voice_ms']
    require(close(clause['audio_ms'], result['duration_ms']), 'ack_duration')
    require(t <= early['at_ms'] <= clause['at_ms'], 'initial_metrics_order')
    require(cut['at_ms'] <= asr['at_ms'] <= delta['at_ms'] <= speaking['at_ms'] <= t <= result['last_ms']
            <= clause['at_ms'] <= final['at_ms'] <= idle['at_ms'], 'ack_order')
    end = raw['inject_end_ms'] if rec else raw['inject_ms'] + raw['inject_sec']*1000
    if rec:
        require(ep == raw['response']['epoch'] and idle['order'] <= raw['follow_order'], 'response_epoch')
        for key,e in [('asr_ms',asr),('final_ms',final),('idle_ms',idle)]:
            require(close(raw['response'][key],e['at_ms']-end), key)
    for key in ('ttfa_ms','tts_first_ms','tts_prebuffer_ms'):
        require(ir.number(metrics[key]) and metrics[key]>=0 and early[key]==metrics[key], 'missing_or_changed_'+key)
        result[key] = metrics[key]
    hold, flag = metrics.get(HOLD), metrics.get(REPLAY)
    result.update(epoch=ep, action=final['barge_action'], asr=asr['text'], replay=flag, clause_replay=clause.get(REPLAY),
                  hold_ms=hold, cut_to_voice_ms=voice-cut['at_ms'], end_to_voice_ms=voice-end,
                  asr_to_pcm_ms=t-asr['at_ms'], asr_to_voice_ms=voice-asr['at_ms'], pcm_to_voice_ms=voice-t,
                  final_delay_ms=final['at_ms']-clause['at_ms'], idle_minus_end_ms=idle['at_ms']-result['end_ms'])
    if result['pcm_sha256'] != PCM_REF:
        issues.append('pcm_changed')
    if warm:
        if type(flag) is not bool or clause.get(REPLAY) is not flag:
            errors.append('missing_or_inconsistent_replay')
        elif not flag:
            issues.append('replay_miss')
        if flag is True:
            # Receiver clocks include scheduling and transport jitter. These are audit tolerances.
            if not ir.number(hold) or hold<=0 or hold>970 or abs(result['final_delay_ms']-hold)>50:
                errors.append('missing_or_inconsistent_hold')
            if result['idle_minus_end_ms'] < -25:
                issues.append('early_idle')
        elif HOLD in metrics:
            issues.append('hold_without_replay')
    elif any(k in obj for obj in (clause, metrics) for k in (HOLD,REPLAY)):
        issues.append('baseline_marked')
    return result


def inspect(folder, kind, raw, check, warm):
    key, rec = raw['id'], kind=='recovery'
    errors = check['invalid'] + check['media_errors']
    issues = list(check['problems'])
    row = dict(id=key, line=check['line'], errors=errors, issues=issues, evidence=check['evidence'])
    if errors:
        return row
    try:
        events, packets = traces(raw,rec)
        require(check['active'] is True and type(check['cut']) is bool, 'inactive_or_unknown')
        row.update(cut=check['cut'], cut_ms=check.get('cut_ms'), source=check['source'], injection=check['injection'])
        bars = [e for e in events if e['type']=='barge_in']
        if check['downstream_error']:
            issues.append('downstream_error')
        if len(bars) != int(row['cut']):
            issues.append('extra_cut')
        cut = next((e for e in bars if e.get('reason')=='speech_barge_in'),None)
        require(bool(cut)==row['cut'], 'ambiguous_cut')
        if cut:
            require(close(row['cut_ms'],cut['at_ms']-raw['inject_ms']), 'cut_clock')
            row.update(stale_packets=check['stale'], stale_bytes=check['stale_bytes'],
                       stale_text=sum(check['old_'+name+'_count'] for name in ('asr','delta','final')))
        row['cut_valid'] = True
        limit = raw['follow_order'] if rec else float('inf')
        ep = packets[0]['epoch'] if not cut else next((e['epoch'] for e in events if cut['order']<e['order']<=limit
                                                      and e['type']=='asr_final' and e['epoch']>cut['epoch']),None)
        row['idle'] = any(e['epoch']==ep and e.get('state')=='idle' and e['order']<=limit for e in events) or None
        if not row['idle'] and (rec or key in ACK or not cut):
            errors.append('missing_idle')
        for e in events:
            for obj in (e,e.get('metrics',{})):
                if obj.get('reply_source')=='local_barge' or REPLAY in obj or HOLD in obj:
                    if key not in ACK or not cut or e['epoch']!=ep or not cut['order']<e['order']<=limit:
                        issues.append('unexpected_ack')
                    elif (REPLAY in obj or HOLD in obj) and not (warm and (e['type']=='tts_clause' and obj is e and HOLD not in obj
                                                                          or e['type']=='llm_final' and obj is not e)):
                        issues.append('unexpected_marker')
        if rec:
            row.update(follow=False, response=check['response_verified'], drain_ms=check.get('recomputed_drain_ms'),
                       follow_input=raw['input_hashes']['w00_weather'])
            if check['follow_verified'] and raw['follow_attempted'] is True and ep is not None and raw['follow']['epoch'] > ep:
                follow = playback(folder,raw,packets,raw['follow']['epoch'],True,'follow')
                row.update(follow=True, follow_voice_ms=follow['voice_ms']-raw['follow_end_ms'])
            else:
                errors.append('follow_not_verified')
            if not row['response']:
                errors.append('response_not_verified')
        if key in ACK:
            require(cut and ep is not None, 'missing_ack_epoch')
            row['ack'] = local_ack(folder,raw,events,packets,cut,ep,rec,warm,issues,errors)
    except ERRORS as exc:
        errors.append(str(exc)[:120] or type(exc).__name__)
    row['issues'] = list(dict.fromkeys(issues))
    return row


def identity(folder, kind, batch, warm):
    require(not batch['metadata_errors'] and batch.get('collector_match') is True, 'missing_metadata_or_collector')
    env, inv, hashes = [source.load_record((folder/(name+'.json')).read_bytes()) for name in ('env','invocation','sha')]
    app = 'Ack20' if warm else 'Interrupt'
    expected = source.load_record((ROOT/'C11.json').read_bytes())
    expected['APP_VARIANT'] = app
    require(all(env.get(k)==v for k,v in expected.items()), 'settings_mismatch')
    require(env.get('TTS_BARGE_ACK_WARM','0')==str(int(warm)), 'warm_switch')
    require(batch['app']==app and (warm or inv['arm']=='C11'), 'app_or_arm')
    root = str(Path(inv['app']).parents[1])
    paths = [kind+'.py', 'catalog.json', 'corpus.py', f'apps/{app}/gateway/session_orchestrator.py',
             f'apps/{app}/workers/qwen3_tts_server.py']
    if kind=='voice':
        paths.append('paced14/voice.py')
    for path in paths:
        require(hashes.get(root+'/'+path)==ir.sha((ROOT/path).read_bytes()), 'digest:'+path)
    return inv['arm']


def read(folder, kind, warm):
    out = dict(name=folder.name, warm=warm, errors=[], rows={}, ready=False)
    try:
        require(folder.resolve().parent == folder.parent.resolve(), 'unsafe_folder')
        batch = source.read_batch(folder,kind,{})
        require(batch['source'], 'missing_archive')
        out.update(source=batch['source'], sha256=batch['sha256'], commands=batch.get('commands'))
        out['arm'] = identity(folder,kind,batch,warm)
        if batch['extra'] or batch['excluded']:
            out['errors'].append('unexpected_rows')
        data = (folder/(kind+'.jsonl')).read_bytes()
        require(ir.sha(data)==batch['sha256'], 'archive_changed')
        lines = data.splitlines()
        counts = Counter(d['id'] for d in batch['records'])
        for key in ir.EXPECTED[kind]:
            if counts[key] != 1:
                out['errors'].append(('duplicate:' if counts[key] else 'missing:')+key)
        for check in batch['records']:
            key = check['id']
            if counts[key] == 1:
                raw = source.load_record(lines[check['line']-1])
                out['rows'][key] = inspect(folder,kind,raw,check,warm)
        out['ready'] = not out['errors'] and all(not r['errors'] for r in out['rows'].values())
    except ERRORS as exc:
        out['errors'].append(str(exc)[:120] or type(exc).__name__)
    return out


def paired(base, trial, kind):
    rows, deltas = {}, {}
    complete = base['ready'] and trial['ready'] and base['commands']==trial['commands']
    for key in ir.EXPECTED[kind]:
        a,b = (x['rows'].get(key) for x in (base,trial))
        if not a or not b or not a.get('cut_valid') or not b.get('cut_valid'):
            rows[key] = dict(state='unavailable')
            continue
        if key == 'echo':
            rows[key] = dict(state='dynamic_echo',cut=[a['cut'],b['cut']])
            continue
        fields = ['source','injection'] + (['follow_input'] if kind=='recovery' else [])
        if not all(a.get(k) and a[k]==b.get(k) for k in fields) or base['commands']!=trial['commands']:
            rows[key] = dict(state='unmatched')
            complete = False
            continue
        row = rows[key] = dict(state='paired',cut=[a['cut'],b['cut']],delta_ms={})
        if key in POS and a['cut'] and b['cut']:
            row['delta_ms']['cut_ms'] = b['cut_ms']-a['cut_ms']
        if key in ACK and (a['errors'] or b['errors']):
            row['state'] = 'ack_unavailable'
        elif key in ACK:
            x,y = a['ack'],b['ack']
            row.update(pcm_equal=x['pcm_sha256']==y['pcm_sha256'], same_route=x['action']==y['action'], same_asr=x['asr']==y['asr'])
            if row['pcm_equal'] and row['same_route'] and not a['issues'] and not b['issues'] and y['replay'] is True:
                row['delta_ms'].update({k:y[k]-x[k] for k in ACK_METRICS})
            else:
                row['state'] = 'ack_review'
        for k,v in row['delta_ms'].items():
            deltas.setdefault(k,[]).append(v)
    changes = {k:dict(n=len(vals),median=statistics.median(vals)) for k,vals in deltas.items()}
    return dict(base=base, trial=trial, complete=complete, pairs=rows, paired_delta_ms=changes)


def fmt(value):
    return f'{value:.2f}' if ir.number(value) else '—'


def display(report):
    print('时间单位 ms。切断从注入开始算到 speech_barge_in。首声按原始 PCM 每 10 ms 的 RMS > −40 dBFS 估算。')
    for kind,block in report.items():
        rec = kind=='recovery'
        print('\n'+('同连接恢复，实测注入结束，播放队列空时加 20 ms' if rec else '短窗打断，名义注入结束，无额外播放偏移'))
        for arm in ('base','trial'):
            batch = block[arm]
            print(batch['name'], '证据齐全' if batch['ready'] else '证据不足', *batch['errors'])
            rows = batch['rows']
            if not rows:
                continue
            valid = [r for r in rows.values() if r.get('cut_valid')]
            cuts = [r for r in valid if r['cut']]
            neg = [r for r in valid if r['id'] not in POS]
            old = [sum(r[k] for r in cuts) for k in ('stale_packets','stale_bytes','stale_text')] if cuts else ['—']*3
            print(f"  切断可审 {len(valid)}/{len(ir.EXPECTED[kind])}，正例切断 {sum(r['id'] in POS for r in cuts)}/{len(valid)-len(neg)}，"
                  f"负例误切 {sum(r['cut'] for r in neg)}/{len(neg)}，观测到 idle {sum(bool(r['idle']) for r in valid)}/{len(valid)}，"
                  f"切后旧包/字节/旧文本 {old[0]}/{old[1]}/{old[2]}")
            if rec:
                print(f"  同连接跟进核实 {sum(r.get('follow') is True for r in valid)}/8")
            for key,r in rows.items():
                print(' ',key, '切断',fmt(r.get('cut_ms')), 'idle', '有' if r.get('idle') else '未观察', *r['errors'],*r['issues'])
                if 'ack' in r:
                    ack = r['ack']
                    print('    PCM',ack['pcm_sha256'], '回放',ack['replay'] if ack['replay'] is not None else '—', 'hold',fmt(ack['hold_ms']))
                    print('    切断→首声/注入尾→首声/ASR→首包/ASR→首声/idle−播放尾',
                          *(fmt(ack[k]) for k in (*ACK_METRICS[:4],'idle_minus_end_ms')))
        print('配对证据齐全' if block['complete'] else '配对证据不足，缺项不计入差值')
        for key,p in block['pairs'].items():
            if p['state'] not in ('unavailable','dynamic_echo') and key in POS:
                print(' ',key,p['state'],'PCM 相同',p.get('pcm_equal','—'),'切断差',fmt(p.get('delta_ms',{}).get('cut_ms')),
                      '注入尾→首声差',fmt(p.get('delta_ms',{}).get('end_to_voice_ms')))
        for field,v in block['paired_delta_ms'].items():
            print(f"  候选减 C11 配对差中位数 {field} {fmt(v['median'])}，n={v['n']}")
    print('\n动态回声仅列观察。短窗可能在最终回复前结束。同连接跟进发生在排空后，未测确认中二次打断。')
    print('证据齐全仅指采集覆盖。误切、回放未命中、音频漂移和提前空闲仍须单看。')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runs', type=Path, default=ROOT/'runs')
    parser.add_argument('--recovery', type=source.tag, default='ack21-recovery')
    parser.add_argument('--barge', type=source.tag, default='ack21-barge')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--strict', action='store_true',help='缺证据返回 2，候选有异常或确认配对不足返回 1')
    args = parser.parse_args(argv)
    report = {k:paired(read(args.runs/BASE[k],k,False),read(args.runs/tag,k,True),k)
              for k,tag in [('recovery',args.recovery),('voice',args.barge)]}
    if args.json:
        print(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
    else:
        display(report)
    if args.strict:
        if not all(b['complete'] for b in report.values()):
            return 2
        if any(any(r['issues'] for r in b['trial']['rows'].values()) or
               any(b['pairs'][key]['state']!='paired' for key in ACK) for b in report.values()):
            return 1
    return 0


if __name__=='__main__':
    sys.exit(main())
