#!/usr/bin/env python3
"""Local 24 kHz direct TTS diagnostics. Never runs a model or an ASR request.

python3 -B tts/readback_report.py --out reports/mandarin --rb runs/rbMandarin runs/langA runs/langB
python3 -B tts/readback_report.py --out reports/probes runs/ttsB runs/ttsA runs/sweepT23
"""
import argparse
import ast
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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'readback'))
from extra.pcm_compare import compare, load, silence
from readback import norm, score  # Recalculate against verified PCM and exact input text.

GROUPS = ('普通话', '数字与日期', '数字与英文混读', '英文与缩写')
METHOD = [
    '按原始测试清单逐轮计数，缺录、校验失败、未读回均保留。相同音频的重复轮次不构成独立语料。',
    '24 kHz 单声道 PCM16 按 5 毫秒窗计算 RMS，超过 0.010 记为活跃。首个活跃窗可能只是瞬态。持续起点要求 50 毫秒内至少 6 个活跃窗。',
    '句内连续低能量 80 至不足 600 毫秒列为停顿候选，600 毫秒起单列，1200 毫秒起标为长静音。首尾另计。低能量可能包括清辅音，不能断言停顿是否自然。',
    '首包、传输欠载和总耗时来自直连工作进程的原始时序。欠载按收到首包立即播放估算，不含网关、扬声器或播放端预缓冲。加权 RTF 为总耗时除以总音频时长。',
    '逐项对照参考组同键、完全相同文本的第 0 轮。完全一致指 PCM 逐样本相同。等长差异的信噪比只描述波形偏差。没有可配对的参考时留空。',
    '字数按 NFKC、大小写折叠、去空白和标点后统计。CER 为总编辑数除以总参考字数，只统计通过校验的读回。数字读法、同音字和英文拼读会影响结果。',
    '读回缺句、连续缺字、复读、无结束标记均提示复听。模型报告结束不保证读完，读回一致也不能证明音质、重音或自然度。',
]


def group(key, text):
    number = key in {'digits', 'date', 'currency', 'numbers', 'decimal', 'command'} or any(c.isdigit() for c in text)
    latin = bool(re.search('[a-z]', norm(text)))
    return GROUPS[2 if number and latin else 3 if latin else 1 if number else 0]


def readbacks(paths, notes):
    index = defaultdict(list)
    for path in paths:
        src = path if path.suffix == '.jsonl' else path / 'readback.jsonl'
        if not src.is_file():
            notes.append(f'未找到读回记录 {src}，该来源不参与评分。')
            continue
        for i, line in enumerate(src.read_text(encoding='utf8').splitlines(), 1):
            if not line.strip(): continue
            item = json.loads(line)
            if item.get('kind') == 'tts':
                index[Path(item['run']).name, item['tag']].append((f'{src}#{i}', item))
    if not paths: notes.append('未提供读回数据。所有读回字段留空，不能据此判断是否读全。')
    return index


def attach_readback(row, index):
    rows = index.get((row['run'], row['tag']), [])
    row.update(rb_status='missing', heard=None, hyp_chars=None, cer=None, edits=None)
    if not rows: return
    if len(rows) != 1:
        row['rb_status'] = 'ambiguous'
        row['flags'].append('重复读回记录')
        return
    row['rb_source'], item = rows[0]
    row['rb_status'] = item.get('status', 'unknown')
    row['rb_error'] = item.get('error') or item.get('excluded') or None
    if row['rb_status'] != 'ok' or item.get('excluded'):
        if item.get('excluded'): row['rb_status'] = 'excluded'
        row['flags'].append('读回未通过')
        return
    chunks = item.get('chunks') or []
    heard = item.get('heard')
    if (not row['valid'] or item.get('ref') != row['text'] or item.get('pcm_sha256') != row['sha256']
            or item.get('round') != row['round'] or item.get('group') != row['key']
            or not isinstance(heard, str) or not chunks
            or ''.join(c.get('text', '') for c in chunks) != heard
            or [c.get('start_sample') for c in chunks] + [row['samples']] != [0] + [c.get('end_sample') for c in chunks]
            or any(c['end_sample'] <= c['start_sample'] for c in chunks)):
        row['rb_status'] = 'mismatch'
        row['flags'].append('读回身份或分片不匹配')
        return
    report = score(row['text'], heard)
    if not report:
        row['rb_status'] = 'no_reference_chars'
        return
    row.update(report, heard=heard, rb_chunks=len(chunks),
               rb_non_eos=sum(c.get('stopped_reason') != 'eos' for c in chunks))
    for k, label in [('missing_sentences', '疑似缺句'), ('dropped_spans', '连续缺字'),
                     ('repeated_sentences', '疑似重复句'), ('repeated_phrases', '疑似复读'),
                     ('rb_non_eos', '读回分片未正常结束')]:
        if row[k]: row['flags'].append(label)
    if not row['hyp_chars']: row['flags'].append('读回为空')


def acoustic(samples, record):
    stats = silence(samples)
    frames = samples[:len(samples)//120*120].astype(np.float32).reshape(-1, 120) / 32768
    hits = np.flatnonzero(np.sqrt(np.mean(frames*frames, axis=1)).astype(float) > .010)
    gaps = [(int(a+1)*5, int(b-a-1)*5) for a,b in zip(hits, hits[1:]) if b-a-1 >= 16]
    sustained = next((int(a)*5 for a,b in zip(hits, hits[5:]) if b-a < 10), None)
    sizes = record['packet_samples']
    arrivals = record['arrivals_ms']
    total = record['total_ms']
    if (not sizes or sum(sizes) != len(samples) or min(sizes) <= 0 or len(arrivals) != len(sizes)
            or not all(math.isfinite(t) for t in [*arrivals, total])
            or not 0 <= arrivals[0] <= arrivals[-1] <= total or sorted(arrivals) != arrivals):
        raise ValueError('分包样本数或时序不符')
    ends = np.cumsum(sizes)
    first_active = None if not hits.size else arrivals[int(np.searchsorted(ends, (hits[0]+1)*120))]
    stall = max(0., float(np.max(np.asarray(arrivals) - arrivals[0] - np.r_[0, ends[:-1]]/24)))
    duration = len(samples)/24
    return dict(**stats, audio_ms=duration, samples=len(samples), first_ms=arrivals[0], first_active5_ms=first_active,
                sustained_ms=sustained, first_active10_ms=record.get('active_packet_ms'), total_ms=total,
                stall_ms=stall, rtf=total/duration, clip_fraction=float(np.mean(np.abs(samples.astype(np.int32)) >= 32767)),
                pauses_ms=gaps, pauses_80_599=sum(d < 600 for _,d in gaps),
                pauses_600_1199=sum(600 <= d < 1200 for _,d in gaps), pauses_1200=sum(d >= 1200 for _,d in gaps))


def worker_log(path, data, notes):
    # Do not shift entries after an error, a warmup request, or an omitted log line.
    log = path / 'tts.log'
    text = log.read_text(errors='replace').rsplit('[q3tts] listening on ', 1)[-1] if log.is_file() else ''
    status = re.findall(r'^\[q3tts\] text=(.+?) chunks=(\d+) .*? complete=(True|False)\s*$', text, re.M)
    timings = [dict((k, float(v)) for k,v in re.findall(r'(\w+)=([\d.]+)', line))
               for line in text.splitlines() if line.startswith('[qwen3-tts] prompt=')]
    rows = data['rows']
    if (len(status) != len(rows) or any(ast.literal_eval(s[0]) != data['texts'][r['key']][:24]
            or int(s[1]) != len(r.get('packet_samples', [])) for s,r in zip(status, rows))):
        notes.append(f'{path.name} 的工作日志与清单无法逐条匹配，结束状态和分项耗时留空。')
        return {}
    if len(timings) != len(rows):
        notes.append(f'{path.name} 缺少逐条计时，分项耗时留空。')
        timings = [None] * len(rows)
    return {(r['key'], r['round']): (s[2] == 'True', timing) for r,s,timing in zip(rows, status, timings)}


def analyze(path, reference, index, notes):
    data = json.loads((path / 'results.json').read_text(encoding='utf8'))
    records = defaultdict(list)
    for r in data['rows']: records[r['key'], r['round']].append(r)
    logs = worker_log(path, data, notes)
    rows = []
    local_ref = {}
    for i in range(data['rounds']):
        for key, text in data['texts'].items():
            tag = f'{key}_{i}'
            if Path(tag).name != tag: raise ValueError('不合法的样本名')
            matches = records.pop((key, i), [])
            row = dict(run=path.name, key=key, round=i, tag=tag, group=group(key, text), text=text,
                       ref_chars=len(norm(text)), flags=[], valid=False, exact=None, complete=None,
                       ref_delta_ms=None, wave_snr_db=None)
            rows.append(row)
            try:
                if len(matches) != 1: raise ValueError('清单缺录或重复')
                record = matches[0]
                pcm = path / 'pcm' / (tag + '.pcm')
                x = load(pcm)
                digest = hashlib.sha256(x.tobytes()).hexdigest()
                if digest != record['sha256'] or len(x) != record['samples']: raise ValueError('PCM 哈希或长度不符')
                row.update(acoustic(x, record), valid=True, sha256=digest, pcm=str(pcm))
            except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
                row['flags'].append(f'音频未校验通过 {exc}')
                attach_readback(row, index)
                continue
            row['complete'], row['cost'] = logs.get((key,i), (None, None))
            row['ms_per_char'] = row['audio_ms']/row['ref_chars'] if row['ref_chars'] else None
            flags = row['flags']
            if row['complete'] is False: flags.append('合成未正常结束')
            if not row['active_ms']: flags.append('全段无活跃窗')
            elif row['active_ms'] < 100: flags.append('活跃不足100毫秒')
            if row['active_ms'] and row['sustained_ms'] is None: flags.append('无持续活跃段')
            if (row['lead_ms'] or 0) >= 640: flags.append('起音偏迟')
            if (row['tail_ms'] or 0) >= 1200: flags.append('尾部长静音')
            if row['pauses_1200']: flags.append('句内长静音')
            if row['clip_fraction'] > .001: flags.append('削波超过0.1%')
            if reference is None:
                if i == 0: local_ref[key, text] = x
                ref = local_ref.get((key, text))
            else: ref = reference.get((key, text))
            if ref is not None:
                row.update(compare(ref, x), ref_delta_ms=(len(x)-len(ref))/24)
                if len(ref) == len(x) and not row['exact'] and np.any(ref):
                    a = ref.astype(float)
                    row['wave_snr_db'] = 10*math.log10(float(np.sum(a*a))/float(np.sum((a-x)**2)))
            attach_readback(row, index)
    if records: raise ValueError(f'{path.name} 清单包含未声明的键或轮次 {list(records)}')
    return rows, data.get('issues', []), local_ref


def summarize(rows):
    audio = [r for r in rows if r['valid']]
    rb = [r for r in rows if r['rb_status'] == 'ok']
    chars = sum(r['ref_chars'] for r in rb)
    edits = sum(r['edits'] for r in rb)
    duration = sum(r['audio_ms'] for r in audio)
    costs = [r['cost'] for r in audio if r.get('cost')]
    frames = sum(c.get('frames', 0) for c in costs)
    def med(k):
        values = [r[k] for r in audio if r.get(k) is not None]
        return median(values) if values else None
    return dict(expected=len(rows), valid=len(audio), unique_pcm=len({r['sha256'] for r in audio}),
                complete=sum(r['complete'] is True for r in audio), known_eos=sum(r['complete'] is not None for r in audio),
                silent=sum(not r['active_ms'] for r in audio), long_inner=sum(bool(r['pauses_1200']) for r in audio),
                long_tail=sum((r['tail_ms'] or 0) >= 1200 for r in audio),
                reference_n=sum(r['exact'] is not None for r in audio), exact=sum(r['exact'] is True for r in audio),
                length_changed=sum(r['ref_delta_ms'] not in (None, 0) for r in audio),
                scored=len(rb), rb_status=Counter(r['rb_status'] for r in rows), reported_flags=sum(bool(r['flags']) for r in rows),
                rb_exact=sum(r['edits'] == 0 for r in rb), ref_chars=chars, edits=edits, cer=edits/chars if chars else None,
                median_first_ms=med('first_ms'), median_first_active5_ms=med('first_active5_ms'),
                weighted_rtf=sum(r['total_ms'] for r in audio)/duration if duration else None,
                ms_per_frame={k:sum(c[k] for c in costs)/frames for k in ('pred','talker','codec','decode')
                              if frames and all(k in c and 'frames' in c for c in costs)})


def markdown(report):
    def fmt(x, digits=0): return '—' if x is None else f'{x:.{digits}f}'
    def pct(x): return '—' if x is None else f'{x:.1%}'
    def frac(a,b): return f'{a}/{b}' if b else '—'
    def esc(x): return str(x).replace('|', r'\|').replace('\r','').replace('\n',' ').replace('<','&lt;')
    lines = ['# 固定文本合成与读回核验', '', f"参考组为 **{esc(report['reference'])}**。每行对应一次直连合成，原音未经过网关重试、静音裁剪或分句。", '']
    def table(header, body):
        lines.extend(['| ' + ' | '.join(map(esc, cells)) + ' |' for cells in [header, ['---']*len(header), *body]])
        lines.append('')
    for note in report['notes']: lines.append('> ' + esc(note))
    lines.extend(['', '## 样本覆盖和波形对照', ''])
    table(['运行','音频有效/计划','不同录音','正常结束/状态已知','无活跃窗','句内/尾部长静音','波形相同/可配对','时长变化数','读回有效/计划','待复核'],
          [(name,frac(s['valid'],s['expected']),s['unique_pcm'],frac(s['complete'],s['known_eos']),s['silent'],
            f"{s['long_inner']}/{s['long_tail']}",frac(s['exact'],s['reference_n']),s['length_changed'],frac(s['scored'],s['expected']),s['reported_flags'])
           for name,s in report['runs'].items()])
    lines.extend(['## 传输和合成耗时', '', '首包与活跃窗到包取中位数，单位为毫秒。分项按生成帧数加权，单位为毫秒/帧。分项可能重叠。', ''])
    table(['运行','首包','首个活跃窗到包','加权 RTF','预测器','主模型','编解码','解码总计'],
          [(name,fmt(s['median_first_ms'],1),fmt(s['median_first_active5_ms'],1),fmt(s['weighted_rtf'],3),
            *(fmt(s['ms_per_frame'].get(k),2) for k in ('pred','talker','codec','decode'))) for name,s in report['runs'].items()])
    for g in GROUPS:
        rows = [r for r in report['rows'] if r['group'] == g]
        if not rows: continue
        lines.extend([f'## {g}', ''])
        table(['运行','读回有效/计划','归一化全句相同/已读回','编辑数/参考字数','读回 CER'],
              [(name,frac(s['scored'],s['expected']),frac(s['rb_exact'],s['scored']),frac(s['edits'],s['ref_chars']),pct(s['cer']))
               for name,buckets in report['groups'].items() for s in [buckets[g]] if s['expected']])
        lines.extend(['逐句对照的时长均为毫秒。低能量段按前导、句内最长、尾部排列。停顿数仅计 80 至不足 600 毫秒的句内候选。', ''])
        body = []
        for r in sorted(rows, key=lambda r: (r['key'],r['round'])):
            heard = (r['heard'] or '（空）') if r['rb_status'] == 'ok' else {'missing':'未读回','error':'读回失败',
                     'ambiguous':'记录重复','excluded':'已排除','mismatch':'校验失败','dry_run':'仅校验'}.get(r['rb_status'], '不可用')
            drift = '—' if r['exact'] is None else '相同' if r['exact'] else ('等长有差异' if not r['ref_delta_ms'] else f"{r['ref_delta_ms']:+.1f}")
            body.append((r['run'], r['tag'], r['text'], heard, f"{r['ref_chars']}/{fmt(r['hyp_chars'])}", pct(r['cer']),
                         fmt(r.get('audio_ms')),fmt(r.get('ms_per_char'),1),fmt(r.get('active_ms')),
                         '/'.join(fmt(r.get(k)) for k in ('lead_ms','max_inner_ms','tail_ms')),fmt(r.get('pauses_80_599')),
                         fmt(r.get('stall_ms')),drift,'、'.join(r['flags']) or '—'))
        table(['运行','样本','原文','读回','原/回字数','CER','时长','每字','活跃','首/内/尾','停顿数','欠载','参考波形或时长差','复核线索'],body)
    lines.extend(['## 统计口径与限制', '', *['- '+s for s in report['method']]])
    return '\n'.join(lines)+'\n'


def export(folder, report):
    folder.mkdir(parents=True, exist_ok=True)
    stem = folder / 'readback_report'
    paths = [stem.with_suffix(s) for s in ('.md','.json','.csv')]
    if any(p.exists() for p in paths): raise FileExistsError('请使用未生成过同名报告的输出目录')
    md = markdown(report)
    payload = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    def cell(x):
        if isinstance(x, (list,dict)): return json.dumps(x, ensure_ascii=False)
        if isinstance(x, str) and x.lstrip().startswith(('=', '+', '-', '@')): return "'"+x
        return x
    with paths[0].open('x', encoding='utf8') as f: f.write(md)
    with paths[1].open('x', encoding='utf8') as f: f.write(payload+'\n')
    with paths[2].open('x', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in report['rows'] for k in r)))
        w.writeheader()
        for row in report['rows']: w.writerow({k:cell(v) for k,v in row.items()})
    print(paths[0])


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument('runs', type=Path, nargs='+')
    cli.add_argument('--out', required=True, type=Path, help='输出目录')
    cli.add_argument('--ref', type=Path, help='默认取第一组相同键且原文相同的第 0 轮')
    cli.add_argument('--rb', type=Path, action='append', default=[], help='可重复提供读回目录或 JSONL 路径')
    args = cli.parse_args()
    base = args.ref or args.runs[0]
    runs = [base] + [p for p in args.runs if p.resolve() != base.resolve()]
    if len(set(p.name for p in runs)) != len(runs): cli.error('输入目录须有不同的运行名')
    report = dict(reference=base.name, method=METHOD, notes=[], runs={}, groups={}, issues={}, rows=[])
    notes = report['notes']
    index = readbacks(args.rb, notes)
    reference = None
    for path in runs:
        rows, issues, ref = analyze(path, reference, index, notes)
        if not rows: cli.error(f'{path} 清单为空')
        if reference is None: reference = ref
        name = path.name
        report['rows'].extend(rows)
        report['issues'][name] = issues
        s = report['runs'][name] = summarize(rows)
        report['groups'][name] = {g:summarize([r for r in rows if r['group'] == g]) for g in GROUPS}
        if issues: notes.append(f'{name} 的原始探针报告 {len(issues)} 条提示，详见 JSON 的 issues 字段。')
        if s['reference_n'] < s['valid']: notes.append(f"{name} 有 {s['valid'] - s['reference_n']} 条有效音频缺少同文本参考。")
        if args.rb and s['scored'] < s['expected']: notes.append(f"{name} 有 {s['expected'] - s['scored']} 条未取得有效读回。")
        print(name, 'audio', s['valid'], '/', s['expected'], 'rb', s['scored'], 'exact', s['exact'], '/', s['reference_n'], 'flags', s['reported_flags'])
    export(args.out, report)


if __name__ == '__main__':
    main()
