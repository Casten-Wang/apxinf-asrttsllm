"""Offline audit of clause_eval.py runs. No network calls or model loading.

python3 -B tts/clauses_audit/audit.py --out NEW_FOLDER --mode dev \
  --rb runs/rbGateway02 --rb runs/rbGwA03 runs/gwAdev03 runs/gwBdev02 runs/gwZdev02
python3 -B tts/clauses_audit/audit.py --out NEW_FOLDER --mode holdout \
  --rb runs/rbGwHold06 runs/gwHold06A runs/gwHold06B runs/gwHold06Z23
"""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from hashlib import sha256
from itertools import combinations
import json
import math
from pathlib import Path
import sys
from unittest.mock import patch

import numpy as np

HERE = Path(__file__).resolve().parent
TTS, ROOT = HERE.parent, HERE.parents[1]
sys.path[:0] = [str(HERE), str(TTS), str(ROOT)]
import clause_eval
import heldout
import playout
import tts_probe
from readback import readback as decoder
# The standalone TTS module imports readback.py by basename. playout imports
# readback.score as a package. Keep both original implementations unmodified.
with patch.dict(sys.modules, readback=decoder):
    import readback_report as rb
from render import markdown

METRICS = ('first_ms', 'first_active5_ms', 'raw_voice_ms', 'raw_sustained_ms',
           'web_voice_ms', 'web_sustained_ms', 'raw_sustained5_ms', 'web_sustained5_ms',
           'raw_all_stall_ms', 'web_all_stall_ms', 'raw_underrun_ms', 'web_underrun_ms',
           'web_quiet_ms', 'total_ms', 'audio_ms', 'rtf')


def require(condition, description):
    if not condition:
        raise ValueError(description)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def scheduled(x, rec, delay):
    timeline = [(ms, 1, n * 2) for ms, n in zip(rec['arrivals_ms'], rec['packet_samples'])]
    spans, gaps, head = playout.schedule(timeline, delay)
    ends = [b for a, b, t in spans]

    def played(pos):
        a, _, start = spans[bisect_right(ends, pos)]
        return start + (pos - a) / 24

    # Same 10 ms criterion as playout.calculate, and the analogous 5 ms one.
    result = dict(end_ms=head, all_stall_ms=sum(g for _, g in gaps), all_stalls=len(gaps), gaps=gaps)
    for window, need, suffix in ((10, 3, ''), (5, 6, '5')):
        width = 24 * window
        frames = x[:len(x)//width*width].reshape(-1, width)
        if window == 10:
            hits = np.flatnonzero(np.mean((frames.astype(float)/32768)**2, axis=1) > .01**2).tolist()
        else:
            p = frames.astype(np.float32)/32768
            hits = np.flatnonzero(np.sqrt(np.mean(p*p, axis=1)).astype(float) > .01).tolist()
        starts = [played(i * width) for i in hits]
        result['voice' + suffix + '_ms'] = starts[0] if starts else None
        result['sustained' + suffix + '_ms'] = next((a for a, b in zip(starts, starts[need-1:])
                                                    if b - a <= 50 - window + .001), None)
        if not suffix and hits:
            inside = [g for pos, g in gaps if hits[0]*width < pos <= hits[-1]*width]
            result.update(underrun_ms=sum(inside), stalls=len(inside), max_stall_ms=max(inside, default=0),
                          stalls_100=sum(g > 100 for g in inside), stalls_300=sum(g > 300 for g in inside),
                          quiet_ms=max([0.] + [b-a-10 for a,b in zip(starts, starts[1:])]))
    return result


def validate(pcm, rec):
    data = pcm.read_bytes()
    x = np.frombuffer(data, '<i2')
    require(type(rec['samples']) is int and len(x) == rec['samples'] and sha256(data).hexdigest() == rec['sha256'],
            'PCM 样本数或 SHA256 不符')
    sizes, at, total = rec['packet_samples'], rec['arrivals_ms'], rec['total_ms']
    require(isinstance(sizes, list) and isinstance(at, list) and len(at) == len(sizes)
            and all(type(n) is int and n > 0 for n in sizes) and sum(sizes) == len(x), '分包长度不符')
    require(all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in [*at, total])
            and at == sorted(at) and (not at or at[-1] <= total), '分包时序不符')
    if not sizes:
        absent = set(tts_probe.METRICS).difference({'total_ms'}) | {'rms', 'clip_fraction'}
        require(all(rec[k] is None for k in absent)
                and rec['active_ms'] == rec['audio_ms'] == 0, '空输出计量不符')
        return x, dict(active5_ms=0, active10_ms=0, audio_ms=0, total_ms=total)
    packets, offset = [], 0
    for size in sizes:
        packets.append(data[offset:offset+2*size])
        offset += 2*size
    measured = tts_probe.measure(packets, at, total)
    for k in (*tts_probe.METRICS, 'audio_ms', 'active_ms', 'rms', 'clip_fraction'):
        a, b = rec[k], measured[k]
        require((a is None and b is None) or (type(a) in (float, int) and b is not None
                and math.isclose(a, b, abs_tol=1e-6, rel_tol=1e-5)), f'原记录与重算不符 {k}')
    values = rb.acoustic(x, rec)
    values.update(active10_ms=measured['active_ms'], active5_ms=values.pop('active_ms'),
                  pcm_sustained5_ms=values.pop('sustained_ms'), pcm_lead5_ms=values.pop('lead_ms'))
    for name, delay in [('raw', 0), ('web', 20)]:
        values.update({name + '_' + k: v for k,v in scheduled(x, rec, delay).items()})
    require(math.isclose(values['raw_all_stall_ms'], measured['stall_ms'], abs_tol=1e-5), '立即排播断流不符')
    return x, values


def attach(row, index, x):
    # Keep errors, duplicate records and unverified transcripts auditable.
    candidates = index.get((row['run'], row['tag']), [])
    row['readbacks'] = [dict(source=src, status=r.get('status'), error=r.get('error'),
                             excluded=r.get('excluded'), heard=r.get('heard')) for src,r in candidates]
    try:
        rb.attach_readback(row, index)
        if row['rb_status'] == 'ok':
            item = candidates[0][1]
            require(not item.get('error'), '状态 ok 但有回读错误')
            for k, v in [('expected_sha256', row['sha256']), ('expected_bytes', len(x)*2)]:
                require(k not in item or item[k] == v, f'回读 {k} 不符')
            for chunk in item['chunks']:
                a, b = chunk['start_sample'], chunk['end_sample']
                require(type(a) is int and type(b) is int and isinstance(chunk.get('text'), str), '回读分片字段不符')
                if 'asr_input_sha256' in chunk or 'samples_16k' in chunk:
                    raw = decoder.resample(x[a:b])
                    require(chunk.get('asr_input_sha256') == sha256(raw).hexdigest()
                            and chunk.get('samples_16k') == len(raw)//2, '回读重采样校验失败')
            if row['rb_non_eos']:
                row['rb_status'] = 'non_eos'
            if 'score' in item and item['score'] != rb.score(row['text'], row['heard']):
                row['flags'].append('回读附带评分不符，已按原文重算')
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        row.update(rb_status='mismatch', rb_error=str(exc))
        row['flags'].append('读回校验失败')
    # An authenticated empty recording is a known omission even if the ASR
    # rejected it. A missing file, failed ASR or unknown recording is not.
    heard = None
    if row['valid'] and row['silent']:
        heard = ''
        row['score_basis'] = 'silent_deletion' if row['samples'] else 'empty_pcm_deletion'
        if row.get('heard') and rb.norm(row['heard']):
            row['flags'].append('无活跃音频却被回读成文字，疑似误识别')
    elif row['valid'] and row['silent'] is None and row.get('heard'):
        row['score_basis'] = 'unknown'
        row['flags'].append('音频过短但回读有文字，需复听')
    elif row['rb_status'] == 'ok':
        heard = row['heard']
        row['score_basis'] = 'transcript' if rb.norm(heard) else 'blank_asr_deletion'
    else:
        row['score_basis'] = 'unknown'
    for label, field in [('literal', 'text'), ('spoken', 'spoken')]:
        result = rb.score(row[field], heard) if heard is not None else None
        row[label + '_score'] = result
        if result and result['edits']:
            row['flags'].append(('字面' if label == 'literal' else '预定读法') + '有差异')
    # The native scorer only uses literal text. Store the two explicit scores.
    for k in rb.score(row['text'], ''):
        row.pop(k, None)


def inspect(root, mode, index, notes):
    texts, refs = clause_eval.corpus(mode)
    groups = heldout.mapping(heldout.frozen(), 'category') if mode == 'holdout' else {}
    source, refpath = root/'results.json', root/'references.json'
    rows, records, issues = [], defaultdict(list), defaultdict(list)
    if source.is_file():
        data = json.loads(source.read_bytes())
        require(data.get('scope') == 'gateway_clause' and data['mode'] == mode and data['rounds'] == 1,
                f'{root} 模式、类型或轮数不符')
        require(list(data['texts'].items()) == list(texts.items()) and json.loads(refpath.read_bytes()) == refs,
                f'{root} 固定语料、顺序或读法变更')
        for i, r in enumerate(data['rows']):
            require(r['key'] in texts and r['round'] == 0, f'{root} 未声明的键或轮次')
            records[r['key']].append((i, r))
        for key, msg in data['issues']:
            require(key in texts, f'{root} 未声明的问题条目')
            issues[key].append(msg)
        if [r['key'] for r in data['rows']] != list(texts)[:len(data['rows'])]:
            notes.append(f'{root.name} 录制顺序或条数与计划不一致，按唯一键对齐。')
    else:
        notes.append(f'{root.name} 无结果清单，保留全部计划项。')
    for key, text in texts.items():
        tag = key + '_0'
        path = root/'pcm'/(tag+'.pcm')
        row = dict(run=root.name, key=key, tag=tag, round=0, group=groups.get(key, rb.group(key,text)),
                   text=text, spoken=refs[key], source=str(source), pcm=str(path), recorded=len(records[key]),
                   flags=list(issues[key]), valid=False, silent=None, status='missing', failed=None,
                   tail_cut=None, retries=None, eligible=False, observed_failure=None)
        rows.append(row)
        x = None
        if len(records[key]) == 1:
            i, r = records[key][0]
            meta = r.get('gateway')
            if not isinstance(meta, dict):
                meta = {}
                row['flags'].append('网关元数据缺失或格式不符')
            row.update(row_index=i, gateway=meta, metadata=r.get('metadata'), sha256=r.get('sha256'),
                       samples=r.get('samples'), status='invalid')
            if r.get('metadata') is True:
                for field in ('failed', 'tail_cut'):
                    if type(meta.get(field)) is bool:
                        row[field] = meta[field]
                if type(meta.get('attempts')) is int and meta['attempts'] >= 1:
                    row['retries'] = meta['attempts'] - 1
            row['meta_known'] = all(row[k] is not None for k in ('failed', 'tail_cut', 'retries'))
            if not row['meta_known']:
                row['flags'].append('网关状态不全或不支持')
            if meta.get('transport_error') or meta.get('error'):
                row['flags'].append(str(meta.get('transport_error') or meta['error']))
            if row['failed']:
                row['flags'].append('网关失败')
            if row['tail_cut']:
                row['flags'].append('截尾')
            if row['retries']:
                row['flags'].append('重试')
            try:
                x, metrics = validate(path, r)
                row.update(metrics, valid=True)
                silent = not row['active5_ms'] and not row['active10_ms']
                if len(x) < 120 and x.any():
                    silent = None
                    row['flags'].append('非零音频短于 5 ms，无法判定无声')
                bad = bool(issues[key] or row['active10_ms'] < 100 or row['failed'] or row['tail_cut']
                           or meta.get('transport_error') or meta.get('error') or row.get('raw_sustained_ms') is None)
                row.update(silent=silent, status='empty' if not len(x) else 'silent' if silent else
                           'fault' if bad else 'observed' if row['meta_known'] else 'unknown_meta',
                           observed_failure=bad, eligible=not bad)
                if not len(x):
                    row['flags'].append('空 PCM')
                elif silent:
                    row['flags'].append('无活跃窗')
                elif row['active10_ms'] < 100:
                    row['flags'].append('活跃不足 100 ms')
                if row.get('raw_sustained_ms') is None:
                    row['flags'].append('无持续首响')
                if row.get('web_stalls_300'):
                    row['flags'].append('排播断流超过 300 ms')
                if row.get('pauses_1200'):
                    row['flags'].append('句内长静音')
            except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
                row['flags'].append(f'PCM 或时间校验失败 {exc}')
        else:
            row['status'] = 'duplicate' if records[key] else 'missing'
            row['flags'].append('重复记录' if records[key] else '缺录')
        attach(row, index, x)
    return rows


def scores(rows, label):
    field = 'text' if label == 'literal' else 'spoken'
    data = [r[label + '_score'] for r in rows if r[label + '_score'] is not None]
    totals = {k:sum(d[k] for d in data) for k in ('edits','ref_chars','substitutions','insertions','deletions')}
    ratio = totals['edits']/totals['ref_chars'] if totals['ref_chars'] else None
    return dict(**totals, n=len(data), expected=len(rows), exact=sum(s['edits'] == 0 for s in data),
                planned_chars=sum(len(rb.norm(r[field])) for r in rows), observed_cer=ratio,
                full_cer=ratio if len(data) == len(rows) else None)


def summarize(rows):
    valid = [r for r in rows if r['valid']]
    perf = [r for r in rows if r['eligible']]
    def counts(field):
        values = [r[field] for r in rows if r.get(field) is not None]
        return dict(n=len(values), positive=sum(bool(v) for v in values), total=sum(values))
    return dict(expected=len(rows), records=sum(r['recorded'] == 1 for r in rows),
                valid=len(valid), eligible=len(perf), nonempty=sum(bool(r['samples']) for r in valid),
                metadata_known=sum(bool(r.get('meta_known')) for r in rows),
                status=Counter(r['status'] for r in rows), rb_status=Counter(r['rb_status'] for r in rows),
                basis=Counter(r['score_basis'] for r in rows),
                events={key:counts(key) for key in ('silent','failed','retries','tail_cut','observed_failure',
                        'web_stalls','web_stalls_100','web_stalls_300','raw_stalls','raw_stalls_300','pauses_1200')},
                literal=scores(rows,'literal'), spoken=scores(rows,'spoken'),
                timing={k: playout.stats(r.get(k) for r in perf) for k in METRICS},
                all_timing={k: playout.stats(r.get(k) for r in valid) for k in METRICS})


def paired(left, right):
    require([(r['key'],r['text'],r['spoken']) for r in left] == [(r['key'],r['text'],r['spoken']) for r in right],
            '配对语料不一致')
    pairs = []
    for a,b in zip(left,right):
        timing = a['eligible'] and b['eligible']
        same = a['sha256'] == b['sha256'] if a['valid'] and b['valid'] else None
        pair = dict(left=a['run'], right=b['run'], key=a['key'], group=a['group'],
                    left_status=a['status'], right_status=b['status'], exact_pcm=same,
                    left_rb=a['rb_status'], right_rb=b['rb_status'], eligible=timing,
                    scored=a['spoken_score'] is not None and b['spoken_score'] is not None)
        for k in METRICS:
            pair[k] = b[k]-a[k] if timing and a.get(k) is not None and b.get(k) is not None else None
        for label in ('literal', 'spoken'):
            key = label + '_score'
            pair[label + '_edit_delta'] = b[key]['edits']-a[key]['edits'] if pair['scored'] else None
        pairs.append(pair)
    results = dict(left=left[0]['run'], right=right[0]['run'], expected=len(pairs),
                   eligible=sum(p['eligible'] for p in pairs), same=sum(p['exact_pcm'] is True for p in pairs),
                   checked=sum(p['exact_pcm'] is not None for p in pairs),
                   delta={k:playout.stats(p[k] for p in pairs) for k in METRICS})
    for label in ('literal','spoken'):
        a,b = (scores([r for r,p in zip(rows,pairs) if p['scored']],label) for rows in (left,right))
        results[label] = dict(n=a['n'], ref_chars=a['ref_chars'], left=a['observed_cer'], right=b['observed_cer'],
                              delta=(b['observed_cer']-a['observed_cer']) if a['n'] else None)
    return results, pairs


def audit(roots, mode, paths):
    roots = [p.resolve() for p in roots]
    require(roots and len({p.name for p in roots}) == len(roots), '需要不同目录名，避免回读身份冲突')
    paths = [p.resolve() for p in paths]
    if not mode:
        mode = next((json.loads((p/'results.json').read_bytes())['mode'] for p in roots if (p/'results.json').is_file()), None)
    require(mode in ('dev', 'holdout'), '无结果时须指定 --mode')
    notes = []
    files = [Path(__file__), HERE/'render.py', ROOT/'playout.py', ROOT/'readback/score.py', ROOT/'readback/readback.py',
             TTS/'extra/pcm_compare.py', *(TTS/(f+'.py') for f in ('clause_eval','mandarin','heldout','tts_probe','readback_report')),
             *(p if p.suffix == '.jsonl' else p/'readback.jsonl' for p in paths),
             *(p/f for p in roots for f in ('results.json','references.json','invocation.json','env.json','sha.json'))]
    digests = {str(p):digest(p) for p in files if p.is_file()}
    index = rb.readbacks(paths, notes)
    runs = {root.name:inspect(root, mode, index, notes) for root in roots}
    for (name,tag), items in index.items():
        if name in runs and tag not in {r['tag'] for r in runs[name]}:
            notes.append(f'{name} 未声明的回读标签 {tag}，共 {len(items)} 条。')
    pairs, details = [], []
    for a,b in combinations(runs.values(),2):
        info, matched = paired(a,b)
        pairs.append(info)
        details.extend(matched)
    groups = {name:{g:summarize([r for r in rows if r['group']==g]) for g in dict.fromkeys(r['group'] for r in rows)}
              for name,rows in runs.items()}
    require(digests == {str(p):digest(p) for p in files if p.is_file()}, '审计期间输入记录变化，请重跑')
    return dict(mode=mode, samples_per_second=24000, web_delay_ms=20, holdout_pin=heldout.PIN if mode=='holdout' else None,
                notes=notes, sha256=digests,
                runs={name:summarize(rows) for name,rows in runs.items()}, groups=groups, pairs=pairs,
                rows=[r for rows in runs.values() for r in rows], pair_rows=details)


def save(report, out):
    content = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)
    md = markdown(report)
    out.mkdir(parents=True, exist_ok=False)
    (out/'audit.json').write_text(content+'\n', encoding='utf8')
    (out/'audit.md').write_text(md, encoding='utf8')
    for field in ('rows','pair_rows'):
        records = report[field]
        if not records:
            continue
        with (out/(field+'.csv')).open('x', encoding='utf-8-sig', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in records for k in r)))
            writer.writeheader()
            for row in records:
                writer.writerow({k:json.dumps(v, ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in row.items()})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('runs', nargs='+', type=Path)
    ap.add_argument('--mode', choices=('dev','holdout'))
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--rb', action='append', default=[], type=Path)
    args = ap.parse_args()
    report = audit(args.runs, args.mode, args.rb)
    save(report, args.out)
    for name, s in report['runs'].items():
        print(name, s['status'], s['rb_status'], 'spoken full CER', s['spoken']['full_cer'])
    print(args.out/'audit.md')


if __name__ == '__main__':
    main()
