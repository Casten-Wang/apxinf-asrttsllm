"""Offline, hash-bound recovery audit. No sockets, board access or inference."""
from pathlib import Path
import hashlib
import json
import math
import statistics
import sys
import wave

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from quality_review.interactions15 import compare
from quality_review import interrupt_review as ir

BATCHES = {
    'B': ('refB-recovery', 'B', 'dfb5335349d75861256f16803ab4792d1034eff26e6fa14417c03ec167bdfd07',
          '356c96891db7e6dc22dbf0c1b9014233b8f4858cbd96de4632e1da71d5a37a62'),
    'C11': ('matchC13-recovery', 'Interrupt', 'aa96de204e95967e03865a73edfef3c17eb266c587c0158c4f5209ecd5b3db5a',
            'baeb5a0d662248e6daacc6782c6d9a2ce6f6a4faac701ba154c01be456a5aacd'),
}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def same(a, b):
    check(abs(a-b) < 1e-5, f'timeline disagreement {a} vs {b}')


def pcm(folder, row, suffix, rate):
    name = f"recovery_{row['id']}_{suffix}.wav"
    with wave.open(str(folder / name), 'rb') as f:
        check((f.getnchannels(), f.getsampwidth(), f.getframerate()) == (1, 2, rate), name)
        raw = f.readframes(f.getnframes())
    check(hashlib.sha256(raw).hexdigest() == row['files'][name], name)
    return np.frombuffer(raw, '<i2')


def hits(x):
    blocks = x[:len(x)//160*160].astype(float).reshape(-1, 160)
    return np.flatnonzero((blocks**2).mean(axis=1) > (32768*.01)**2)


def islands(h):
    return [[int(g[0])*10, int(g[-1]+1)*10] for g in np.split(h, np.flatnonzero(np.diff(h)>5)+1) if len(g)]


def old_audio(row, audio, event, injected):
    """Play the old PCM only through the notification. Reconstruct queue before clipping."""
    t0, t1 = row['inject_ms'], event['at_ms']
    times = t0 + np.arange(math.floor((t1-t0)/10)*160)/16
    old = np.zeros(len(times))
    head, discarded, count, last_end, last_rx = 0., 0., 0, 0., 0.
    for p in row['timeline']:
        if p['epoch'] != row['story_epoch']:
            continue
        n = p['nbytes']//2
        data = audio[count:count+n]
        count += n  # WAV includes rejected packets too.
        if not p['accepted'] or p['order'] >= event['order']:
            continue
        last_rx = p['at_ms']
        begin = last_rx + 20 if head < last_rx else head
        head = begin + n/24
        same(begin, p['begin_ms'])
        same(max(begin, min(head, t1)), p['end_ms'])
        discarded += max(0, head-max(begin, t1))
        end = min(head, t1)
        if begin < end:
            last_end = end
            mask = (times >= begin) & (times < end)
            old[mask] = np.interp((times[mask]-begin)*24, np.arange(n), data)
    check(count == len(audio), 'old PCM count')
    same(discarded, event['cancelled_queue_ms'])
    same(discarded, row['cancelled_queue_ms'])
    same(t1-t0, row['cut_ms'])
    active = hits(np.rint(old))
    offset = row['stages']['injection']['start_ms']-t0
    user = np.zeros_like(times)
    mask = (times-t0 >= offset) & (times-t0 < offset+len(injected)/16)
    user[mask] = np.interp((times[mask]-t0-offset)*16, np.arange(len(injected)), injected)
    return dict(last_old_arrival_ms=last_rx-t0, old_play_end_ms=last_end-t0,
                old_active_ms=10*len(active), old_last_active_end_ms=int(active[-1]+1)*10 if len(active) else None,
                double_active_ms=10*len(np.intersect1d(active, hits(np.rint(user)))),
                drained_before_notice_ms=t1-last_end, discarded_ms=discarded)


def reply(row, field, origin):
    resp = row[field]
    events = [e for e in row['events'] if e.get('epoch') == resp['epoch']]
    asr, = [e for e in events if e['type']=='asr_final']
    final, = [e for e in events if e['type']=='llm_final']
    clauses = [e for e in events if e['type']=='tts_clause']
    delta = ''.join(e['delta'] for e in events if e['type']=='llm_delta')
    check(final['text']==resp['reply'] and asr['text']==resp['asr'], 'reply mismatch')
    packets = [p for p in row['timeline'] if p['accepted'] and p['epoch']==resp['epoch']]
    onset = next(p['onset_ms'] for p in packets if p['onset_ms'] is not None)
    first = packets[0]['at_ms']
    same(asr['at_ms']-origin, resp['asr_ms'])
    same(first-origin, resp['pcm_ms'])
    same(onset-origin, resp['onset_ms'])
    metrics = final.get('metrics', {})
    return dict(asr=asr['text'], trigger=asr['trigger'], text=final['text'], epoch=resp['epoch'],
                end_to_asr_ms=asr['at_ms']-origin, asr_to_pcm_ms=first-asr['at_ms'],
                end_to_pcm_ms=first-origin, pcm_to_onset_ms=onset-first, end_to_onset_ms=onset-origin,
                packet_ms=[p['nbytes']/48 for p in packets],
                pcm_hash=row['files'][f"recovery_{row['id']}_epoch{resp['epoch']}.wav"],
                source=final.get('reply_source'), action=final.get('barge_action'),
                llm_generated=final.get('llm_generated'), spec_adopt=metrics.get('spec_adopt'),
                tts_first_ms=metrics.get('tts_first_ms'), tts_prebuffer_ms=metrics.get('tts_prebuffer_ms'),
                replacement='�' in final['text'], delta_matches=delta==final['text'],
                tts_replacement=any('�' in e['text'] for e in clauses),
                tts_tail_cut=sum(bool(e.get('tail_cut')) for e in clauses),
                tts_failed=sum(bool(e.get('failed')) for e in clauses), clauses=[e['text'] for e in clauses])


def audit(folder, r, v):
    key = r['id']
    check(v['id']==key and not v['invalid'] and not v['media_errors'] and v['active']
          and v['follow_verified'] and v['response_verified'], key)
    for k in ('w04_story','w00_weather') + ((key,) if key!='echo' else ()):
        check(r['input_hashes'][k]==ir.CAT[k]['sha256'], k)
    injection = pcm(folder, r, 'inject', 16000)
    check(r['input_hashes']['injection']==r['files'][f'recovery_{key}_inject.wav'], key)
    if key!='echo':
        check(r['input_hashes']['injection']==r['input_hashes'][key], key)
    energy = islands(hits(injection))
    cuts = [e for e in r['events'] if e['type']=='barge_in' and e['reason']=='speech_barge_in'
            and r['inject_order'] < e['order'] <= r['follow_order']]
    check(len(cuts)==int(v['cut']) and not v['extra_cuts'], 'cut mismatch')
    data = dict(id=key, line=v['line'], positive=key.startswith('p_'), cut=bool(cuts),
                structural_pass=r['passed'], input_hashes=r['input_hashes'], energy_ms=energy,
                cut_ms=r.get('cut_ms'), max_late_ms=r['stages']['injection']['max_late_ms'],
                inject_after_onset_ms=r['inject_after_onset_ms'], queued_at_inject_ms=r['queued_at_inject_ms'],
                stale_pcm=v.get('stale'), stale_delta=v.get('old_delta_count'), stale_final=v.get('old_final_count'),
                response_kind='successor' if cuts else 'original_story',
                response=reply(r,'response',r['inject_end_ms'] if cuts else r['story_end_ms']),
                follow=reply(r,'follow',r['follow_end_ms']))
    if cuts:
        e = cuts[0]
        for field in ('stale_pcm', 'stale_delta', 'stale_final'):
            check(type(data[field]) is int, 'missing '+field)
        check(data['stale_pcm']==sum(p['order']>e['order'] and p['epoch']<e['epoch']
                                     for p in r['timeline']), 'stale PCM mismatch')
        data.update(old_audio(r, pcm(folder, r, f"epoch{r['story_epoch']}", 24000), e, injection))
        data['island_start_to_notice_ms'] = [e['at_ms']-r['stages']['injection']['start_ms']-a for a,b in energy]
        data['notice_to_successor_onset_ms'] = r['inject_end_ms']+data['response']['end_to_onset_ms']-e['at_ms']
    return data


def batch(label):
    name, app, digest, gateway = BATCHES[label]
    folder = ROOT/'runs'/name
    source = (folder/'recovery.jsonl').read_bytes()
    check(hashlib.sha256(source).hexdigest()==digest, name)
    sha = json.loads((folder/'sha.json').read_text())
    suffix = f'apps/{app}/gateway/session_orchestrator.py'
    check([value for k,value in sha.items() if k.endswith('/'+suffix)]==[gateway] and
          hashlib.sha256((ROOT/suffix).read_bytes()).hexdigest()==gateway, suffix)
    checked = compare.read_batch(folder,'recovery',{})
    check(not checked['metadata_errors'] and checked['collector_match'] and not checked['extra'] and checked['app']==app, name)
    rows = [json.loads(line) for line in source.splitlines()]
    check(sorted(r['id'] for r in rows)==sorted(ir.EXPECTED['recovery']), name)
    records = {v['id']: v for v in checked['records']}
    out = [audit(folder, r, records[r['id']]) for r in rows]
    return dict(batch=name, sha256=digest, gateway_sha256=gateway, settings=checked['settings'], rows=out)


def stats(values):
    return dict(n=len(values), p50=statistics.median(values), p95=sorted(values)[math.ceil(.95*len(values))-1])


def main():
    data = {label:batch(label) for label in BATCHES}
    for label,b in data.items():
        rows = b['rows']
        pos = [r for r in rows if r['positive'] and r['cut']]
        b['stats'] = dict(passed=sum(r['structural_pass'] for r in rows),
                          missed=sum(r['positive'] and not r['cut'] for r in rows),
                          false_cuts=sum(not r['positive'] and r['cut'] for r in rows),
                          positive_cut_ms=stats([r['cut_ms'] for r in pos]),
                          follow_onset_ms=stats([r['follow']['end_to_onset_ms'] for r in rows]))
        print(label, b['stats'])
        for r in rows:
            print(r['id'], *[round(r[k],2) for k in ('cut_ms','old_play_end_ms','old_active_ms','old_last_active_end_ms','double_active_ms','discarded_ms') if r['cut']],
                  [(r[f]['tts_tail_cut'],r[f]['replacement'],r[f]['delta_matches']) for f in ('response','follow')])
    b = {r['id']:r for r in data['B']['rows']}
    deltas = {}
    for r in data['C11']['rows']:
        key = r['id']
        if key=='echo':
            continue
        check(r['input_hashes']==b[key]['input_hashes'], 'unpaired '+key)
        if r['positive'] and r['cut'] and b[key]['cut']:
            deltas[key] = r['cut_ms']-b[key]['cut_ms']
    data['paired_positive_cut_C11_minus_B_ms'] = dict(by_case=deltas, stats=stats(list(deltas.values())))
    print(data['paired_positive_cut_C11_minus_B_ms'])
    (HERE/'audit.json').write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+'\n')


if __name__=='__main__':
    main()
