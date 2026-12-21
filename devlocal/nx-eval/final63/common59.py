#!/usr/bin/env python3
"""Read-only common-25 cross-check (F32/B/C11 vs J59) using the frozen system50/clock method."""
import argparse, csv, json, math, statistics, sys
from pathlib import Path as P
from collections import Counter

sys.dont_write_bytecode = True
ROOT = P(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import voice_report
import listening14
from readback import score
from final47.clock import Evidence, Inputs, analyze_row, check, sha
from integration32.recognition35 import norm

RUNS = {
    'B': ('warm14B-common', 'rb27B'),
    'C11': ('warm17C-common', 'rb17C'),
    'F32': ('cycle32-common', 'rb32F'),
    'J59': ('joint59-common', 'rbJ59common'),
}
DEPS = [__file__, 'voice_report.py', 'listening14.py', 'readback/readback.py', 'final47/clock.py',
        'integration32/recognition35.py', 'assess.py', 'bundle/wavlib.py']


def arm_rows(ev, inputs, arm, out):
    run_name, rb_name = RUNS[arm]
    root = P('runs') / run_name
    check((root / 'voice.jsonl').is_file(), f'missing {root}')
    rb = [P('runs') / rb_name] if (P('runs') / rb_name / 'readback.jsonl').is_file() else []
    result, tables = voice_report.collect([(arm, root)], P('catalog.json'), P('inputs15/tails.json'), 100, 0)
    for src, digest in result['sha256'].items():
        ev.add(src, digest)
    rows = tables['rows']
    csv_path = out / (arm + '.csv')
    score.save_csv(csv_path, rows, list(dict.fromkeys(k for row in rows for k in row)))
    listen, _ = listening14.collect(csv_path, rb)
    with csv_path.open(encoding='utf-8-sig') as f:
        records = list(csv.DictReader(f))
    raw = ev.lines(root / 'voice.jsonl')
    check(len(rows) == len(records) == len(listen) == len(raw) == 25, f'{arm} rows')
    notices, checks = set(), []
    for r, c, l, v in zip(rows, records, listen, raw):
        a = analyze_row(ev, inputs, 'common', c, l, notices)
        check(a['id'] == v['id'] and a['source'].endswith(f'voice.jsonl#L{len(checks)+1}'), f'{arm} order {a["id"]}')
        a.update(asr=v['asr'], reply=v['reply'], ref=v['ref'], heard=l['heard'], edits=l['edits'],
                 readback=l['readback'], audio=l['audio'], input_exact=(len(v['asr']) == 1 and norm(v['asr'][0]) == norm(v['ref'])),
                 pcm_ms=(v.get('metrics') or {}).get('pcm_ms'), metrics=v.get('metrics') or {})
        checks.append(a)
    return checks


def summarize(rows):
    main = [r for r in rows if not r['warmup']]
    times = sorted(r['actual']['ms'] for r in main if r['actual']['ms'] is not None)
    file_times = sorted(r['file']['ms'] for r in main if r['file']['ms'] is not None)
    def q(t):
        return (statistics.median(t) if t else None, t[math.ceil(.95 * len(t)) - 1] if t else None)
    p50, p95 = q(times)
    f50, f95 = q(file_times)
    scored = [r for r in main if r['readback'] == 'ok']
    return dict(
        n=len(main), measured=len(times), missing=len(main) - len(times),
        p50=p50, p95=p95, file_p50=f50, file_p95=f95,
        le350=sum(r['actual']['le350'] for r in main),
        le1000=sum(r['actual']['le1000'] for r in main),
        play=sum(r['actual']['playback'] for r in main),
        joint350=sum(r['actual']['joint350'] for r in main),
        joint1000=sum(r['actual']['joint1000'] for r in main),
        long=sum((r['max_stall_ms'] or 0) > 300 for r in main),
        strict=sum(r['strict'] for r in main), observed=sum(r['observed'] for r in main),
        input_exact=sum(r['input_exact'] for r in main),
        readback_scored=len(scored),
        readback_exact=sum(r['edits'] == 0 for r in scored),
        readback_edits=sum(r['edits'] or 0 for r in scored),
        readback_cer=round(sum(r['edits'] or 0 for r in scored) / max(1, sum(len(r['reply']) for r in scored)), 6),
        played_ids=[r['id'] for r in main if r['actual']['playback']],
        excluded=dict(Counter(x for r in main for x in r['playback_exclusions'])),
        long_ids=[r['id'] for r in main if (r['max_stall_ms'] or 0) > 300],
        missing_ids=[r['id'] for r in main if r['actual']['ms'] is None],
        read_fail_ids=[r['id'] for r in scored if r['edits']],
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument('out', type=P)
    p.add_argument('--arms', nargs='+', default=['B', 'C11', 'F32', 'J59'])
    a = p.parse_args()
    out = a.out.resolve()
    check(out.parent == ROOT / 'reports' or out.parent == ROOT / 'final63', f'out {out}')
    if out.exists():
        raise SystemExit(f'out exists: {out}')
    out.mkdir(parents=True)
    ev = Evidence()
    for f in DEPS:
        ev.add(f)
    ev.add('catalog.json'); ev.add('inputs15/tails.json'); ev.add('inputs15/index.json'); ev.add('asr/manifest.jsonl')
    inputs = Inputs(ev)
    grouped, summary = {}, {}
    for arm in a.arms:
        rows = arm_rows(ev, inputs, arm, out)
        grouped[arm] = rows
        summary[arm] = summarize(rows)
        ev.add(out / (arm + '.csv'))
    if 'F32' in grouped:
        base = {r['id']: r for r in grouped['F32']}
        for arm, rows in grouped.items():
            if arm == 'F32':
                continue
            for r in rows:
                b = base[r['id']]
                r['delta_ms'] = None if r['actual']['ms'] is None or b['actual']['ms'] is None else round(r['actual']['ms'] - b['actual']['ms'], 2)
                r['changed'] = {k: r[k] != b[k] for k in ('asr', 'reply', 'pcm_sha256', 'sha256', 'eos')}
        summary['J59_vs_F32'] = dict(
            faster=[r['id'] for r in grouped['J59'] if r.get('delta_ms') is not None and r['delta_ms'] < 0],
            slower=[r['id'] for r in grouped['J59'] if r.get('delta_ms') is not None and r['delta_ms'] > 0],
            delta_median=statistics.median([r['delta_ms'] for r in grouped['J59'] if r.get('delta_ms') is not None]),
            play_gain=[r['id'] for r in grouped['J59'] if r['actual']['playback'] and not base[r['id']]['actual']['playback']],
            play_loss=[r['id'] for r in grouped['J59'] if not r['actual']['playback'] and base[r['id']]['actual']['playback']],
            joint_gain=[r['id'] for r in grouped['J59'] if r['actual']['joint1000'] and not base[r['id']]['actual']['joint1000']],
            joint_loss=[r['id'] for r in grouped['J59'] if not r['actual']['joint1000'] and base[r['id']]['actual']['joint1000']],
            reply_changed=[r['id'] for r in grouped['J59'] if r['reply'] != base[r['id']]['reply']],
            asr_changed=[r['id'] for r in grouped['J59'] if r['asr'] != base[r['id']]['asr']],
            pcm_changed=[r['id'] for r in grouped['J59'] if r['pcm_sha256'] != base[r['id']]['pcm_sha256']],
            read_exact_gain=[r['id'] for r in grouped['J59'] if r['edits'] == 0 and base[r['id']]['edits'] != 0],
            read_exact_loss=[r['id'] for r in grouped['J59'] if r['edits'] != 0 and base[r['id']]['edits'] == 0],
        )
    def fmt(x):
        return '—' if x is None else f'{x:.1f}'
    md = ['# Joint59 vs F32/B/C11 · 25 条常规输入（只读离线复算）', '',
          '口径与 `reports/system50Clock` 一致：输入末音 → 客户端持续出声；playback=播放合格；joint1000=播放合格且 ≤1000 ms。`readback` 为 Qwen3-ASR 回读（J59 来自新 `rbJ59common`）。', '',
          '|版本|计分|可测|P50 / P95 ms|≤350 / ≤1000|播放合格|联合 350 / 1000|长断流|转写精确|回读可比 / 精确|回读编辑|',
          '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for arm in a.arms:
        s = summary[arm]
        md.append(f"|{arm}|{s['n']}|{s['measured']}|{fmt(s['p50'])} / {fmt(s['p95'])}|{s['le350']} / {s['le1000']}|{s['play']}|{s['joint350']} / {s['joint1000']}|{s['long']}|{s['input_exact']}/25|{s['readback_scored']} / {s['readback_exact']}|{s['readback_edits']}|")
    if 'J59_vs_F32' in summary:
        d = summary['J59_vs_F32']
        md += ['', '## J59 相对 F32 的逐条变化', '',
               f"- 更快 / 更慢：{len(d['faster'])} / {len(d['slower'])} 条；逐条差中位数 {fmt(d['delta_median'])} ms",
               f"- 播放合格新增 / 丢失：{', '.join(d['play_gain']) or '无'} / {', '.join(d['play_loss']) or '无'}",
               f"- 限时（≤1 s）新增 / 丢失：{', '.join(d['joint_gain']) or '无'} / {', '.join(d['joint_loss']) or '无'}",
               f"- 回读精确新增 / 丢失：{', '.join(d['read_exact_gain']) or '无'} / {', '.join(d['read_exact_loss']) or '无'}",
               f"- 回复变化：{', '.join(d['reply_changed']) or '无'}",
               f"- 转写变化：{', '.join(d['asr_changed']) or '无'}；PCM 变化 {len(d['pcm_changed'])} 条",
               '', '## 逐条（F32 / J59）', '',
               '|输入|F32 首声|J59 首声|差 ms|F32 播放/限时|J59 播放/限时|F32 最长断流|J59 最长断流|F32 回读编辑|J59 回读编辑|',
               '|---|---:|---:|---:|---|---|---:|---:|---:|---:|']
        b = {r['id']: r for r in grouped['F32']}
        for r in grouped['J59']:
            x = b[r['id']]
            md.append(f"|{r['id']}|{fmt(x['actual']['ms'])}|{fmt(r['actual']['ms'])}|{fmt(r.get('delta_ms'))}|{int(x['actual']['playback'])} / {int(x['actual']['joint1000'])}|{int(r['actual']['playback'])} / {int(r['actual']['joint1000'])}|{fmt(x['max_stall_ms'])}|{fmt(r['max_stall_ms'])}|{x['edits'] if x['edits'] is not None else '—'}|{r['edits'] if r['edits'] is not None else '—'}|")
    (out / 'report.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    def save(name, data):
        with (out / name).open('x', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=1, allow_nan=False)
            f.write('\n')
    save('summary.json', summary)
    save('rows.json', [r for arm in a.arms for r in grouped[arm]])
    for f in ('summary.json', 'rows.json', 'report.md'):
        ev.add(out / f)
    save('checksums.json', ev.hashes)
    print('\n'.join(md[:10]))


if __name__ == '__main__':
    main()
