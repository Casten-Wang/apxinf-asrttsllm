#!/usr/bin/env python3
"""本地复算 integration32 快照。例：python3 -B audit42/correct.py reports/turn41 reports/checkTurn"""
import argparse
import csv
import hashlib
import json
import math
import re
import statistics
import sys
import wave
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bundle.wavlib import read_wav_any

SPECIAL = {'barge', 'recovery', 'wire'}
CLOCKS = ('file', 'actual', 'reference')


def check(test, message):
    if not test:
        raise ValueError(f'核验失败 · {message}')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def local(p):
    return str(Path(p).resolve().relative_to(ROOT))


@lru_cache(None)
def digest(name):
    return sha(Path(name).read_bytes())


class Evidence:
    def __init__(self):
        self.hashes = {}

    def add(self, path, expected=None):
        name = local(path)
        value = digest(name)
        check(expected is None or value == expected, f'SHA-256 {name}')
        self.hashes[name] = value
        return value

    def read(self, path):
        self.add(path)
        return json.loads(Path(path).read_bytes())

    @lru_cache(None)
    def lines(self, path):
        self.add(path)
        return [json.loads(line) for line in Path(path).read_bytes().splitlines()]

    def validate(self, root):
        sizes = {}
        for name in ('proof.json', 'sha256.json'):
            manifest = self.read(root/name)
            check(manifest, name)
            for p, expected in manifest.items():
                self.add(p, expected)
            sizes[name] = len(manifest)
            if name == 'proof.json':
                self.covered = {local(p) for p in manifest}
        return sizes

    def covered_path(self, path):
        check(local(path) in self.covered, f'快照未覆盖 {path}')
        return path


def active(x, size, threshold=.01):
    p = x[:len(x)//size*size].astype(float).reshape(-1, size)
    return np.flatnonzero(np.sum(p*p, axis=1) > size*(32768*threshold)**2).tolist()


def tail(x, threshold=.01):
    hits = active(x, 160, threshold)
    return len(x)/16-(hits[-1]+1)*10 if hits else None


class Inputs:
    def __init__(self, ev):
        self.ev = ev
        self.index = ev.read('inputs15/index.json')
        self.manifest = {r['id']: r for r in ev.lines('asr/manifest.jsonl')}
        ev.add('bundle/wavlib.py')

    @lru_cache(None)
    def pcm(self, key):
        m = self.index[key]
        self.ev.add(m['local'], m['wav_sha256'])
        x, sr, _ = read_wav_any(m['local'])
        if sr != 16000:
            x = np.interp(np.arange(round(len(x)*16000/sr))*sr/16000, np.arange(len(x)), x)
        x = np.clip(np.rint(x*32768), -32768, 32767).astype('<i2')
        check(sha(x.tobytes()) == m['sha256'] and len(x)/16000 == m['sec'], f'注入 PCM {key}')
        return x

    def reconstruct(self, key):
        """Return a reconstruction and time-mapped clean PCM, never use text matching alone."""
        m = self.manifest.get(key)
        if m and re.fullmatch(r'noise\d+|mixed|lp\d+|gap\d+', m['condition']):
            ref = m['base_id']+'_clean'
            if ref not in self.index or ref not in self.manifest:
                return None
            c = self.manifest[ref]
            check(all(m[k] == c[k] for k in ('base_id', 'source_sha256', 'speaker', 'text'))
                  and c['condition'] == 'clean' and m['sha256'] == self.index[key]['wav_sha256']
                  and c['sha256'] == self.index[ref]['wav_sha256'], f'同源清单 {key}')
            y = self.pcm(ref).astype(float)
            z = y/c['gain']
            v = m['params']
            if set(v)-{'cutoff_hz', 'gap_ms', 'at_sample', 'snr_db', 'seed'}:
                return None
            if 'cutoff_hz' in v:
                h = np.sinc(np.arange(-128, 129)*2*v['cutoff_hz']/16000)*np.kaiser(257, 8.6)
                z = np.convolve(z, h/h.sum(), 'same')
            if 'gap_ms' in v:
                silence = np.zeros(v['gap_ms']*16)
                y = np.insert(y, v['at_sample'], silence)
                z = np.insert(z, v['at_sample'], silence)
            if 'snr_db' in v:
                noise = np.random.default_rng(v['seed']).standard_normal(len(z))
                noise -= noise.mean()
                z += noise*np.sqrt(np.mean(z*z)/np.mean(noise*noise))*10**(-v['snr_db']/20)
            return ref, m['condition'], v, y, z*m['gain']
        if self.index[key]['group'] != 'degraded':
            return None
        for kind, pattern in [('gain', r'gain_m(\d+)db_(.+)'), ('clip', r'clip_hard(\d+)db_(.+)'),
                              ('echo', r'echo_delay(\d+)ms_(\d+)db_(.+)'), ('gap', r'gap_(\d+)ms_at(\d+)ms_(.+)')]:
            match = re.fullmatch(pattern, key)
            if not match:
                continue
            *values, base = match.groups()
            ref = 'clean_'+base
            if ref not in self.index:
                return None
            y = self.pcm(ref).astype(float)
            a = int(values[0])
            if kind == 'gain':
                z = y*10**(-a/20)
            elif kind == 'clip':
                z = np.clip(y*10**(a/20), -32768, 32767)
            elif kind == 'echo':
                z = np.pad(y, (0, a*16))+np.pad(y, (a*16, 0))*10**(-int(values[1])/20)
                y = np.pad(y, (0, a*16))
            else:
                y = z = np.insert(y, int(values[1])*16, np.zeros(a*16))
            return ref, kind, values, y, z
        return None

    @lru_cache(None)
    def measure(self, key):
        x = self.pcm(key)
        actual = tail(x)
        result = dict(input_tail_ms=actual, reference_tail_ms=actual, clean_id=None,
                      input_tail_005_ms=tail(x, .005), input_tail_015_ms=tail(x, .015),
                      alignment='未验证退化映射，沿用输入' if self.index[key]['group']=='degraded' else '沿用输入')
        pair = self.reconstruct(key)
        if pair is not None:
            ref, kind, params, y, z = pair
            check(self.index[ref]['ref'] == self.index[key]['ref'], f'对照文字 {key}')
            check(len(y) == len(z) == len(x), f'对照长度 {key}')
            err = float(np.max(np.abs(x-z)))
            if err <= 1.01:
                result.update(clean_id=ref, alignment=kind, params=params, max_error_lsb=err,
                              reference_tail_ms=tail(y), clean_sha256=self.index[ref]['sha256'])
            else:
                result.update(alignment='逐样本误差过大，沿用输入', max_error_lsb=err)
        return result


def onsets(bins, offset, gaps):
    """Times in integer units of 1/1200 ms. The third bin must finish before a break."""
    def clock(i):
        return (offset+12000*i+sum(dt for p, dt in gaps if p <= 240*i))/1200
    old = new = None
    for a, c in zip(bins, bins[2:]):
        if c-a > 4:
            continue
        if old is None and clock(c)-clock(a) <= 40.001:
            old = clock(a)
        if not any(240*a < p < 240*(c+1) for p, dt in gaps):
            new = clock(a)
            break
    return old, new


def close(a, b):
    return a is b if a is None or b is None else abs(float(a)-float(b)) < .001


def replay(ev, r, v):
    path = Path(r['source_path'])/(v['tag']+'.wav')
    ev.add(path)
    with wave.open(str(path), 'rb') as w:
        check(w.getparams()[:3] == (1, 2, 24000), path)
        pcm = w.readframes(w.getnframes())
    check(sha(pcm) == r['pcm_sha256'], f'输出 PCM {path}')
    bins = active(np.frombuffer(pcm, '<i2'), 240)
    check(bins and len({e for _, e, _ in v['timeline']}) == 1, path)
    end = None
    pos, gaps = 0, []
    for t, epoch, n in v['timeline']:
        check(n > 0 and n%2 == 0, path)
        t = round(t*1200)
        if end is None or t > end:
            if end is None:
                offset = t+24000
            else:
                gaps.append((pos, t+24000-end))
            end = t+24000
        end += 25*n
        pos += n//2
    check(pos*2 == len(pcm), f'包长 {path}')
    old, new = onsets(bins, offset, gaps)
    # Keep the frozen gap statistic independent of the new onset condition.
    stalls = [dt/1200 for p, dt in gaps if 240*bins[0] < p <= 240*bins[-1]]
    worst = max(stalls, default=0)
    for key, val in dict(web_sustained_ms=old, web_max_stall_ms=worst, web_underrun_ms=sum(stalls),
                         web_end_ms=end/1200, pcm_ms=v['timeline'][0][0]).items():
        check(close(val, r[key] or None), f'{path} {key} {val} / {r[key]}')
    return old, new, worst, [[p, dt/1200] for p, dt in gaps]


def plus(a, b):
    return None if a is None or b is None else a+b


def scored(ms, eligible):
    valid = ms is not None and math.isfinite(ms) and ms >= 0
    ok = valid and eligible
    return dict(ms=ms if valid else None, playback=ok,
                le350=valid and ms <= 350, le1000=valid and ms <= 1000,
                joint350=ok and ms <= 350, joint1000=ok and ms <= 1000)


def identity(item):
    return item['id'], item['sha256'], item['eos']


def analyze_row(ev, inputs, scene, r, l, notices):
    source = Path(r['source_path'])/'voice.jsonl'
    n = int(r['source_line'])
    ev.add(source, r['source_voice_sha256'])
    check(n > 0, source)
    v = ev.lines(source)[n-1]
    key = r['id']
    location = f'{source}#{n} {key}'
    check((r['label'], key, r['sha256'], r['performance'], r['eos'], source.parent.name, n) ==
          (l['arm'], l['id'], l['sha256'], str(l['strict']), str(l['eos']), l['source'], l['line']), location)
    check(identity(v) == identity(l) and v['tag'] == r['tag'] and v['reply'] == l['reply'] and
          inputs.index[key]['sha256'] == v['sha256'], location)
    a = inputs.measure(key)
    check(close(a['input_tail_ms'], r['tail_ms'] or None), f'{location} 输入末音')
    old = onset = worst = None
    breaks = []
    if l['observed']:
        check(l['pcm_sha256'] == r['pcm_sha256'], location)
        old, onset, worst, breaks = replay(ev, r, v)
        check(close(old, l['web_sustained_ms']) and close(worst, l['web_max_stall_ms'])
              and close(plus(old, a['input_tail_ms']), l['speech_to_sustained_ms']), location)
    reasons = []
    for failed, reason in [(not l['observed'], '不可观测'), (not l['strict'], '技术或历史失败'),
                           (l['failed'], '分句失败'), (l['tail'], '截尾'), (l['fault'] != 'none', '故障'),
                           ('�' in l['reply'], '替换字符'), (worst is not None and worst > 300, '长断流'),
                           (l['observed'] and onset is None, '无完整持续窗')]:
        if failed:
            reasons.append(reason)
    prior = json.loads(r.get('prior') or '[]')
    history = r.get('history_commit') or (v.get('metrics') or {}).get('history_status')
    missing = bool({'compromised', 'unverified_history'} & set(l['exclusions']) or r.get('compromised') == 'True')
    notice = history == 'user_with_audio_notice'
    prefix = (l['arm'], l['group'])
    after = any(prefix+tuple(item) in notices for item in prior)
    if notice:
        notices.add(prefix+(key, l['eos'], l['sha256']))
    return dict(scene=scene, arm=l['arm'], id=key, eos=l['eos'], sha256=l['sha256'], group=l['group'],
                warmup=r['warmup']=='True', source=source.resolve().as_uri()+f'#L{n}',
                source_voice_sha256=r['source_voice_sha256'], pcm_sha256=r['pcm_sha256'] or None,
                observed=l['observed'], strict=l['strict'], exclusions=l['exclusions'],
                history_missing=missing, history_commit=history, notice=notice, after_notice=after,
                readback=l['readback'], heard=l['heard'] is not None, valid_pass=r['failed']=='False',
                playback_exclusions=reasons, max_stall_ms=worst, gaps_sample_ms=breaks,
                original_file_ms=old, onset_changed=not close(old, onset), **a,
                file=scored(onset, not reasons), actual=scored(plus(onset, a['input_tail_ms']), not reasons),
                reference=scored(plus(onset, a['reference_tail_ms']), not reasons),
                threshold005=scored(plus(onset, a['input_tail_005_ms']), not reasons),
                threshold015=scored(plus(onset, a['input_tail_015_ms']), not reasons))


def stats(rows, clock):
    items = [r[clock] for r in rows]
    times = sorted(x['ms'] for x in items if x['ms'] is not None)
    n = len(times)
    counts = {k:sum(x[k] for x in items) for k in ('le350','le1000','playback','joint350','joint1000')}
    return dict(n=n, missing=len(rows)-n, p50_ms=round(statistics.median(times), 3) if n else None,
                p95_ms=round(times[math.ceil(.95*n)-1], 3) if n else None, **counts)


def summarize(rows):
    main = [r for r in rows if not r['warmup']]
    counts = {k:sum(x[k] for x in main) for k in ('observed', 'strict', 'valid_pass', 'history_missing',
              'notice', 'after_notice', 'onset_changed', 'heard')}
    verified = [r for r in main if r['clean_id']]
    return dict(planned=len(rows), warmup=len(rows)-len(main), n=len(main), **counts,
                no_input_tail=sum(x['input_tail_ms'] is None for x in main),
                no_full_bin=sum(x['observed'] and x['file']['ms'] is None for x in main),
                readback=dict(Counter(x['readback'] for x in main)),
                aligned_count=len(verified), aligned_types=dict(Counter(x['alignment'] for x in verified)),
                aligned_only={k:stats(verified,k) for k in ('actual','reference')},
                **{k:stats(main,k) for k in CLOCKS+('threshold005','threshold015')})


def table(p):
    with p.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def analyze(ev, root, selected):
    proof = ev.validate(root)
    plan = ev.read(ev.covered_path(root/'plan.json'))['scenarios']
    results = ev.read(ev.covered_path(root/'results.json'))
    check(not selected or set(selected) <= plan.keys(), f'可选场景 {list(plan)}')
    scenes = [s for s in plan if not selected or s in selected]
    skipped = [s for s in scenes if s in SPECIAL]
    ordinary = [s for s in scenes if s not in SPECIAL]
    summary = dict(snapshot=local(root), verified_files=proof, skipped=skipped,
                   unselected=[s for s in plan if s not in scenes], groups={})
    rows = []
    if not ordinary:
        return summary, rows
    joint = ev.read(ev.covered_path(root/'joint/rows.json'))
    inputs = Inputs(ev)
    for s in ordinary:
        folder = root/s
        raw = table(ev.covered_path(folder/'rows.csv'))
        listening = ev.read(ev.covered_path(folder/'listening.json'))
        coverage = table(ev.covered_path(folder/'coverage.csv'))
        check(len(raw) == len(listening) and {r['label'] for r in raw} == set(plan[s]) == set(joint[s]), s)
        notices = set()
        grouped = {arm:[] for arm in plan[s]}
        for r, l in zip(raw, listening):
            item = analyze_row(ev, inputs, s, r, l, notices)
            grouped[item['arm']].append(item)
            rows.append(item)
        summary['groups'][s] = {}
        for arm, rr in grouped.items():
            batches = [b for b in coverage if b['label'] == arm]
            h = results[s]['health'][arm]
            check(sum(int(b['planned']) for b in batches) == h['planned'] == len(rr) and
                  all(int(b['covered']) == int(b['planned']) for b in batches), f'{s}/{arm} 覆盖')
            baseline = {identity(z):z for z in joint[s][arm]}
            g = summarize(rr)
            check(g['n'] == len(baseline) == len(joint[s][arm]) == h['main']['total'] and
                  g['strict'] == h['main']['strict'] and g['observed'] == h['main']['observed'], f'{s}/{arm} 分母')
            for item in rr:
                if item['warmup']:
                    continue
                orig = baseline.pop(identity(item))
                check(item['strict'] == orig['strict'] and item['observed'] == orig['observed'] and
                      item['source'] == orig['source'], item['source'])
                if item['observed']:
                    check(close(plus(item['original_file_ms'], item['input_tail_ms']), orig['ms']), item['source'])
                item['original_joint'] = {k:orig[k] for k in ('ms','stage','ok','within')}
            summary['groups'][s][arm] = g
    return summary, rows


def report(summary, rows, out):
    groups = [(s, a, g) for s, arms in summary['groups'].items() for a, g in arms.items()]
    def fmt(t):
        return '—' if t is None else f'{t:.2f}'
    def pair(x):
        return f"{fmt(x['p50_ms'])} / {fmt(x['p95_ms'])}"
    def link(name):
        return f'[{name}]({(out/name).resolve().as_uri()})'
    lines = [f"# {Path(summary['snapshot']).name} · 从输入末音到持续出声", '',
             ' · '.join(link(k) for k in ('rows.json', 'summary.json', 'checksums.json')), '',
             '单位为毫秒。每个场景和版本分别计数，同一批次可能出现在多个快照中，不能累加。']
    if summary['skipped']:
        lines += ['', '以下场景没有通用首响口径，已跳过 '+ '、'.join(summary['skipped'])+'。']
    if summary['unselected']:
        lines += ['', '本次未选 '+ '、'.join(summary['unselected'])+'。']
    if not groups:
        return '\n'.join(lines+['', '本次没有可复算的常规出声场景。', ''])
    lines += ['', '## 实际输入末音', '',
              '全部计分轮均进入达标分母，含缺测、技术失败及历史未验证。分位数只计可测轮，P50 取中位数，P95 取升序第 ⌈0.95n⌉ 项。纯时延只检查时间，联合达标还要求播放合格。斜线两侧的达标数分别对应 ≤350 和 ≤1000 ms。', '',
              '|场景|版本|计分|可测|不可测|P50 / P95|纯时延 350 / 1000|播放合格|联合 350 / 1000|',
              '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    def metric(s, a, g, k):
        t = g[k]
        return (f"|{s}|{a}|{g['n']}|{t['n']}|{t['missing']}|{pair(t)}|{t['le350']} / {t['le1000']}|"
                f"{t['playback']}|{t['joint350']} / {t['joint1000']}|")
    lines += [metric(s,a,g,'actual') for s,a,g in groups]
    lines += ['', '## 覆盖、历史与回读', '',
              '计划包含建历史轮。计分轮中，历史缺失或未验证按原记录的 compromised 和 unverified_history 去重。音频异常提示属于明确提交的占位内容，另列其后同一会话中引用该轮的次数。回读只统计快照内有转写的轮数，不能据此判断语义正确。', '',
              '|场景|版本|计划|建历史|可观测|技术及历史有效|历史缺失或未验证|提示占位|后续引用|有回读|输入无活动窗|',
              '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for s,a,g in groups:
        lines.append(f'|{s}|{a}|'+ '|'.join(str(g[k]) for k in ('planned','warmup','observed','strict',
                     'history_missing','notice','after_notice','heard','no_input_tail'))+'|')
    aligned = [(s,a,g) for s,a,g in groups if g['aligned_count']]
    if aligned:
        lines += ['', '## 对齐干净原音的补充参考', '',
                  '仅替换能由干净对照重建退化波形的输入，其他轮沿用实际输入末音，计分分母不变。逐样本最大误差须 ≤1.01 个 PCM 量化单位。混合退化按清单插回静音，回声用直达声末音并保留文件长度。对照仅修正时间起点，不能恢复缺失的回答或历史。', '',
                  '|场景|版本|计分|可测|不可测|P50 / P95|纯时延 350 / 1000|播放合格|联合 350 / 1000|',
                  '|---|---|---:|---:|---:|---:|---:|---:|---:|']
        lines += [metric(s,a,g,'reference') for s,a,g in aligned]+['']
        for s,a,g in aligned:
            kinds = '、'.join(f'{k} × {v}' for k,v in g['aligned_types'].items())
            lines.append(f"- {s} / {a} 已核对 {g['aligned_count']}/{g['n']} 条，含 {kinds}。")
        changed = [r for r in rows if not r['warmup'] and r['clean_id'] and any(
            r['actual'][k] != r['reference'][k] for k in ('le350','le1000','playback'))]
        if changed:
            lines += ['', '下列样本的可测达标情况或播放判定因参考末音而改变。', '',
                      '|场景|版本|输入|实际|对齐|联合 ≤1000 变化|','|---|---|---|---:|---:|---:|']
            for r in changed:
                x,y = r['actual'],r['reference']
                lines.append(f"|{r['scene']}|{r['arm']}|[{r['id']}]({r['source']})|{fmt(x['ms'])}|{fmt(y['ms'])}|{int(x['joint1000'])} → {int(y['joint1000'])}|")
    lines += ['', '## 发送结束对照与阈值敏感性', '',
              '发送结束至持续出声的时延未加输入尾段。右列只调整输入活动阈值，保持输出阈值为 1%。', '',
              '|场景|版本|发送结束可测|P50 / P95|纯时延 ≤350|联合 ≤1000（输入 0.5% / 1% / 1.5%）|',
              '|---|---|---:|---:|---:|---:|']
    for s,a,g in groups:
        t = g['file']
        sensitivity = ' / '.join(str(g[k]['joint1000']) for k in ('threshold005','actual','threshold015'))
        lines.append(f"|{s}|{a}|{t['n']}|{pair(t)}|{t['le350']}|{sensitivity}|")
    changed = [r for r in rows if not r['warmup'] and r['onset_changed']]
    lines += ['', f'完整窗检查改变了 {len(changed)} 个计分轮的持续出声时刻。']
    for r in changed:
        lines.append(f"- {r['scene']} / {r['arm']} [{r['id']}]({r['source']}) 从发送结束算起为 {fmt(r['original_file_ms'])} → {fmt(r['file']['ms'])} ms。")
    lines += ['', '## 如何解读', '',
              '- 输入按 16 kHz 注入 PCM 的完整 10 ms 窗计算，末个 RMS 超过满幅 1% 的窗结束后至文件末尾的时长加回首响。无活动窗记缺测。噪声和弱音可能使该估计偏移。',
              '- 输出按 24 kHz 原始 PCM 格点模拟网页队列，开播与断流重启各缓冲 20 ms。50 ms 内需有三个活动窗，第一窗起点至第三窗终点之间不允许断流。没有完整组合记缺测。',
              '- 播放合格要求可观测、技术及历史有效、计时可测、无分句失败或截尾、无故障和替换字符，且首末活动窗起点之间单次断流不超过 300 ms。沿用快照的技术和历史标记。',
              '- 这些值来自本地回放估计，未测量麦克风端真实讲话终点、扬声器延迟或答案语义。1000 ms 是探索性观察点。', '']
    return '\n'.join(lines)


def save(path, data):
    with path.open('x', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write('\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path, help='已有快照目录')
    parser.add_argument('output', type=Path, help='新的输出目录，不覆盖已有目录')
    parser.add_argument('--scenes', nargs='+', help='只复算指定场景，如 --scenes common turns')
    args = parser.parse_args()
    if Path.cwd().resolve() != ROOT:
        parser.error('请在 nx-eval 根目录运行')
    root, out = args.snapshot.resolve(), args.output.resolve()
    if out.exists() or root in out.parents or ROOT not in out.parents:
        parser.error('输出须是 nx-eval 内、快照外的全新目录')
    ev = Evidence()
    ev.add(__file__)
    summary, rows = analyze(ev, root, args.scenes)
    text = report(summary, rows, out)
    out.mkdir(parents=True, exist_ok=False)
    save(out/'summary.json', summary)
    save(out/'rows.json', rows)
    (out/'report.md').write_text(text, encoding='utf-8')
    for name in ('summary.json','rows.json','report.md'):
        ev.add(out/name)
    save(out/'checksums.json', dict(sorted(ev.hashes.items())))
    print(f"已核验 {len(ev.hashes)} 个文件，复算 {len(rows)} 轮（含建历史），报告见 {local(out/'report.md')}")


if __name__ == '__main__':
    main()
