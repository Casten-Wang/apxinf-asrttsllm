"""Read-only comparison of the two archived interruption protocols. Inputs must be under runs/."""
from pathlib import Path
import argparse
import json
import re
import statistics
import sys
import wave

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from quality_review.interactions15 import compare as cp
from quality_review import interrupt_review as ir

DEFAULT = ['C11=warm16C-barge', 'C11=matchC13-recovery']
KINDS = ('voice','recovery')


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def frame_count(sec):
    # Gateway prints len(audio_s16)/16000 with two decimal places. A hop is 16 ms.
    n = round(float(sec)/.016)
    return n if f'{n*.016:.2f}'==sec else None


def align_logs(lines, expected, path):
    """Align by serial WS order only when every ASR trigger agrees, otherwise abstain."""
    sessions = []
    for i,line in enumerate(lines,1):
        if 'WebSocket /ws/voice' in line and '[accepted]' in line:
            sessions.append([])
        match = re.search(r'\[gw\] turn_end lag=([0-9.]+)ms trigger=(\S+) speech=([0-9.]+)s',line)
        if match:
            if not sessions:
                return None
            lag, trigger, sec = match.groups()
            sessions[-1].append(dict(trigger=trigger, lag_ms=float(lag), speech_s=float(sec),
                                     frames=frame_count(sec), log=cp.uri(path,i)))
    return sessions if [[e['trigger'] for e in s] for s in sessions]==expected else None


def norm(r, kind):
    if kind=='voice':
        return ([dict(e, at_ms=t) for t,e in r['events']],
                [dict(at_ms=t, epoch=ep, nbytes=n) for t,ep,n in r['timeline']])
    return r['events'],r['timeline']


def pcm_chunks(folder, kind, r, packets):
    pieces = []
    if kind=='voice':
        paths = {None:folder/(cp.tag(r['tag'])+'.wav')}
    else:
        paths = {ep:folder/f"recovery_{r['id']}_epoch{ep}.wav" for ep in {p['epoch'] for p in packets}}
    offsets = {k:0 for k in paths}
    blobs = {}
    for k,path in paths.items():
        with wave.open(str(path)) as f:
            blobs[k] = f.readframes(f.getnframes())
    for p in packets:
        key = None if kind=='voice' else p['epoch']
        i = offsets[key]
        offsets[key] += p['nbytes']
        pieces.append((p['epoch'],p['at_ms']-r['inject_ms'],blobs[key][i:offsets[key]]))
    check(all(offsets[k]==len(blob) for k,blob in blobs.items()), 'PCM size mismatch')
    return pieces


def snapshot(chunks, epoch, end=float('inf')):
    chosen = [(t,b) for e,t,b in chunks if e==epoch and t<=end]
    blob = b''.join(b for t,b in chosen)
    return dict(duration_ms=len(blob)/48, sha256=ir.sha(blob) if blob else None,
                first_ms=chosen[0][0] if chosen else None, last_ms=chosen[-1][0] if chosen else None,
                packets=len(chosen))


def row_data(folder, kind, r, v, logs):
    events, packets = norm(r,kind)
    chunks = pcm_chunks(folder,kind,r,packets)
    t0 = r['inject_ms']
    story_ep = packets[0]['epoch']
    key = r['id']
    data = dict(id=key, evidence=v['evidence'], source=v['source'], injection=v['injection'],
                cut=v['cut'], cut_ms=v['cut_ms'], correct=v['correct'], problems=v['problems'],
                active=v['active'], stale=v.get('stale'), old_delta=v.get('old_delta_count'),
                old_final=v.get('old_final_count'), review=v['review'], story=snapshot(chunks,story_ep),
                story_pcm_to_inject_ms=t0-packets[0]['at_ms'], state=v['state'])
    if kind=='voice':
        data['nominal_end_ms']=r['inject_sec']*1000+2170 if v['cut'] else None
    else:
        data.update(follow_ok=v.get('follow_verified'), response_ok=v.get('response_verified'))
    if v['cut']:
        boundary = r.get('follow_order',float('inf'))
        cut, = [e for e in events if e['type']=='barge_in' and e.get('reason')=='speech_barge_in'
                and t0<=e['at_ms'] and e.get('order',0)<=boundary]
        check(abs(cut['at_ms']-t0-v['cut_ms'])<.011, key+' timing mismatch')
        all_asr = [e for e in events if e['type']=='asr_final']
        nxt = [e for e in events if e['at_ms']>=cut['at_ms'] and e.get('epoch',0)>cut['epoch']
               and e.get('order',0)<=boundary]
        epochs = {e['epoch'] for e in nxt if e['type'] in ('asr_final','llm_delta','llm_final','tts_clause')}
        epochs.update(p['epoch'] for p in packets if p['epoch']>cut['epoch'] and p.get('order',0)<=boundary)
        check(len(epochs)<=1, key+' ambiguous successor')
        ep = next(iter(epochs),None)
        nxt = [e for e in nxt if e['epoch']==ep]
        asr = [e for e in nxt if e['type']=='asr_final']
        final = [e for e in nxt if e['type']=='llm_final']
        check(len(asr)<=1 and len(final)<=1,key+' duplicate final')
        deltas = [[e['at_ms']-t0,e['delta']] for e in nxt if e['type']=='llm_delta']
        clauses = [[e['at_ms']-t0,e.get('text'),e.get('tail_cut'),e.get('failed')] for e in nxt if e['type']=='tts_clause']
        data.update(successor_epoch=ep, asr=asr[0]['text'] if asr else None,
                    asr_ms=asr[0]['at_ms']-t0 if asr else None,
                    endpoint_log=logs[all_asr.index(asr[0])] if asr and logs else None,
                    successor=snapshot(chunks,ep), deltas=deltas, text=''.join(x for t,x in deltas),
                    clauses=clauses, final=final[0]['text'] if final else None,
                    final_ms=final[0]['at_ms']-t0 if final else None,
                    source_type=final[0].get('reply_source') if final else None,
                    action=final[0].get('barge_action') if final else None)
    else:
        data['continued_story']=[e['text'] for e in events if e.get('epoch')==story_ep and e['type']=='llm_final']
    return data,chunks


def archive(folder, kind):
    hashes = {}
    b = cp.read_batch(folder,kind,hashes)
    check(b.get('collector_match') and not b['metadata_errors'] and not b['extra'],str(folder)+' missing or invalid collector/metadata')
    check(sorted(v['id'] for v in b['records'])==sorted(ir.EXPECTED[kind]),str(folder)+' missing/duplicate rows')
    check(all(not v['invalid'] and not v['media_errors'] and v['active'] and type(v.get('correct')) is bool
              for v in b['records']),str(folder)+' invalid input or media')
    env = cp.load_record((folder/'env.json').read_bytes())
    manifest = cp.load_record((folder/'sha.json').read_bytes())
    gateway, = [h for f,h in manifest.items() if f.endswith('/apps/'+b['app']+'/gateway/session_orchestrator.py')]
    if any(cmd.startswith('paced14/voice.py ') for cmd in b['commands']):
        check(any(f.endswith('/paced14/voice.py') and h==ir.sha((ROOT/'paced14/voice.py').read_bytes()) for f,h in manifest.items()),'paced collector changed')
    lines = (folder/(kind+'.jsonl')).read_bytes().splitlines()
    raw = [cp.load_record(lines[v['line']-1]) for v in b['records']]
    log = folder/'gw.log'
    expected = [[e.get('trigger') for e in norm(r,kind)[0] if e['type']=='asr_final'] for r in raw]
    sessions = align_logs(log.read_text().splitlines(),expected,log) if log.is_file() and not b['excluded'] else None
    rows, pcm = {},{}
    for i,(r,v) in enumerate(zip(raw,b['records'])):
        rows[v['id']],pcm[v['id']] = row_data(folder,kind,r,v,sessions[i] if sessions else None)
    pos = [r for k,r in rows.items() if k in ir.POS and r['cut']]
    stats = dict(positive_cuts=len(pos), positive_p50_ms=statistics.median(r['cut_ms'] for r in pos) if pos else None,
                 correct=sum(r['correct'] for r in rows.values()), planned=len(rows),
                 false_cuts=[k for k,r in rows.items() if k not in ir.POS and r['cut']],
                 missing_finals=[k for k,r in rows.items() if r['cut'] and not r['final']])
    lead = 3200 if kind=='voice' else 3072
    story_samples = round(ir.CAT[ir.STORY]['sec']*16000)
    if kind=='recovery':
        check(all(r['stages']['lead']['bytes']==lead*2 and r['stages']['story']['bytes']==story_samples*2 for r in raw),'unexpected lead/story')
    return dict(name=b['name'], app=b['app'], commands=b['commands'], gateway=gateway, settings=b['settings'],
                env_without_paths=ir.sha(json.dumps({k:v for k,v in env.items() if k not in ('RUN_DIR','LLM_PID_FILE')},sort_keys=True).encode()),
                manifest=ir.sha(json.dumps(manifest,sort_keys=True).encode()), hashes=hashes, diagnostics=b['diagnostics'],
                log_alignment='serial_order_and_asr_triggers' if sessions else None,
                lead_samples=lead, story_samples=story_samples, phase_samples=(lead+story_samples)%256,
                rows=rows, stats=stats),pcm


def pair(short, long, short_pcm, long_pcm):
    check(short['id']==long['id'] and short['id'] in ir.POS and short['source']==long['source'] and
          short['injection']==long['injection'] and short['source'] and short['injection'], 'unpaired inputs')
    # Both archives have a verified original-story packet as the first packet.
    def story(p):
        return b''.join(b for e,t,b in p if e==p[0][0])
    a,b = story(short_pcm),story(long_pcm)
    n = min(len(a),len(b))
    result = dict(story_common_ms=n/48, same_story_prefix=bool(n) and a[:n]==b[:n],
                  both_cut=short['cut'] and long['cut'])
    if not result['both_cut']:
        return result
    end = short['nominal_end_ms']
    replay = snapshot(long_pcm,long['successor_epoch'],end)
    short_view = snapshot(short_pcm,short['successor_epoch'],end)
    result.update(delta_cut_ms=long['cut_ms']-short['cut_ms'], horizon_ms=end,
                  recovery_pcm_by_horizon=replay, short_pcm_by_horizon=short_view,
                  recovery_final_by_horizon=long['final_ms'] is not None and long['final_ms']<=end,
                  same_pcm_by_horizon=bool(short_view['sha256']) and short_view['sha256']==replay['sha256'],
                  same_delta_by_horizon=''.join(x for t,x in short['deltas'] if t<=end)==''.join(x for t,x in long['deltas'] if t<=end))
    x,y = short['endpoint_log'],long['endpoint_log']
    if x and y and x['frames'] and y['frames']:
        result.update(buffer_short_minus_recovery_ms=(x['frames']-y['frames'])*16, same_trigger=x['trigger']==y['trigger'])
    return result


def collect(specs):
    versions, blobs = {},{}
    for spec in specs:
        label,folder,kind = cp.parse(spec,ROOT/'runs')
        check(kind in KINDS and kind not in versions.setdefault(label,{}),'one input per version/protocol')
        versions[label][kind],blobs[label,kind]=archive(folder,kind)
    for label,v in versions.items():
        if all(k in v for k in KINDS):
            a,b = v['voice'],v['recovery']
            check(a['gateway']==b['gateway'] and a['env_without_paths']==b['env_without_paths'],label+' gateway or environment mismatch, use separate labels')
            v['paired']={k:pair(a['rows'][k],b['rows'][k],blobs[label,'voice'][k],blobs[label,'recovery'][k]) for k in ir.POS}
    return versions


def report(data):
    out=['# 打断逐例复算','','所有时长以毫秒计。短窗和恢复分别汇总，判定仅指是否按计划切断。通知和新轮 PCM 相对注入计时。未见终稿不推断失败或成功。']
    for label,v in data.items():
        for k in KINDS:
            if k not in v:
                continue
            a=v[k]
            s=a['stats']
            out.extend(['',f"## {label} · {a['name']}",'',f"判定符合 {s['correct']}/{s['planned']}，正例切断 {s['positive_cuts']}/4，已切正例中位 {cp.ms(s['positive_p50_ms'])} ms。网关事件按顺序和全部 ASR 触发核对{ '成功' if a['log_alignment'] else '缺证' }，声学及语义诊断记录 {len(a['diagnostics'])} 条。",'',
                        '| 注入 | 判定 | 通知 | 旧包残留数 | 接续 ASR | 缓冲帧数 | 首个新包 | 新音频总长 | 终稿 |',
                        '|---|---|---:|---:|---|---:|---:|---:|---|'])
            for key,r in a['rows'].items():
                log=r.get('endpoint_log')
                frames=f"[{log['frames']}]({log['log']})" if log and log['frames'] else '—'
                verdict=('切断' if r['correct'] else '误切') if r['cut'] else ('保持' if r['correct'] else '漏切')
                pcm=r.get('successor',{})
                final=cp.safe_text(r['final']) if r.get('final') else '未见' if r['cut'] else '原故事' if r['continued_story'] else '未见原稿'
                out.append(f"| [{cp.LABELS[key]}]({r['evidence']}) | {verdict} | {cp.ms(r['cut_ms'])} | {r['stale'] if r['cut'] else '—'} | {cp.safe_text(r.get('asr') or '—')} | {frames} | {cp.ms(pcm.get('first_ms'))} | {cp.ms(pcm.get('duration_ms'))} | {final} |")
        if 'paired' in v:
            out.extend(['',f'## {label} · 同输入四项','', '通知差取恢复减短窗，缓冲差取短窗减恢复。截窗以短窗注入音频时长加 2170 ms 估算。仅对收到两次打断通知的样本比较接续。', '',
                        '| 注入 | 通知差 | 缓冲差 | 旧声共同前缀相同 | 截窗时刻 | 恢复截窗新音频 | 同窗 PCM 相同 | 同窗增量相同 | 恢复截窗有终稿 |',
                        '|---|---:|---:|---|---:|---:|---|---|---|'])
            for key,r in v['paired'].items():
                out.append(f"| {cp.LABELS[key]} | {cp.ms(r.get('delta_cut_ms'))} | {cp.ms(r.get('buffer_short_minus_recovery_ms'))} | {cp.yes(r['same_story_prefix'])} | {cp.ms(r.get('horizon_ms'))} | {cp.ms(r.get('recovery_pcm_by_horizon',{}).get('duration_ms'))} | {cp.yes(r.get('same_pcm_by_horizon'))} | {cp.yes(r.get('same_delta_by_horizon'))} | {cp.yes(r.get('recovery_final_by_horizon'))} |")
    for kind in KINDS:
        labels=[label for label,v in data.items() if kind in v]
        if len(labels)<2:
            continue
        out.extend(['',f'## {cp.TITLES[kind]}同协议逐例比较','',
                    '仅在故事及静态注入哈希相同、两侧均切断时列出相对第一组的通知差。动态回声各自生成。', '',
                    '| 注入 | '+' | '.join(labels)+' |', '|---|'+'---|'*len(labels)])
        for key in ir.EXPECTED[kind]:
            rows=[data[label][kind]['rows'][key] for label in labels]
            cols=[]
            for i,r in enumerate(rows):
                text=('切断 ' if r['correct'] else '误切 ')+cp.ms(r['cut_ms']) if r['cut'] else ('保持' if r['correct'] else '漏切')
                if i and key!='echo' and r['cut'] and rows[0]['cut']:
                    matched=all(r[k] and r[k]==rows[0][k] for k in ('source','injection'))
                    text+=f" ({r['cut_ms']-rows[0]['cut_ms']:+.2f})" if matched else ' 输入不匹配'
                cols.append(f"[{text}]({r['evidence']})")
            out.append('| '+cp.LABELS[key]+' | '+' | '.join(cols)+' |')
    return '\n'.join(out)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('specs',nargs='*',help='VERSION=runs/ARCHIVE')
    parser.add_argument('--out', default='review', help='report stem, output stays here')
    args=parser.parse_args()
    name=cp.tag(args.out)
    check(name.lower()!='readme','reserved output')
    data=collect(args.specs or DEFAULT)
    for ext,text in [('md',report(data)),('json',json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+'\n')]:
        target=HERE/(name+'.'+ext)
        check(not target.is_symlink(),'symlink output')
        target.write_text(text)
        print(target)


if __name__=='__main__':
    main()
