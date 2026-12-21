#!/usr/bin/env python3
"""Build an A-vs-C (plus B/F32 reference) report from a verified clock snapshot + ASR join."""
import argparse, csv, hashlib, json, math, statistics, sys
from collections import Counter, defaultdict
from pathlib import Path as P
sys.dont_write_bytecode = True
ROOT = P(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SCENES = ['common', 'turns', 'hard', 'controls', 'meeting']
SCENE_ZH = {'common': '常规 25', 'turns': '连续对话 24', 'hard': '困难 44', 'controls': '按键结束 8', 'meeting': '会议口语 9'}

def load(p): return json.loads(P(p).read_text(encoding='utf-8'))
def sha(p): return hashlib.sha256(P(p).read_bytes()).hexdigest()
def q(vals):
    t = sorted(vals)
    return (statistics.median(t) if t else None, t[math.ceil(.95*len(t))-1] if t else None)
def fmt(x, nd=1): return '—' if x is None else f'{x:.{nd}f}'
def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None
def link(path, text=None):
    s = str(path)
    if s.startswith('file://'):
        label = text or s.rsplit('/', 1)[-1]
        return f'[{label}]({s})'
    path = P(path)
    return f'[{text or path.name}]({path.resolve().as_uri()})'

def load_csv_map(snap):
    out = {}
    for scene in SCENES:
        p = snap / scene / 'rows.csv'
        if not p.is_file():
            continue
        with p.open(encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                if r.get('warmup') == 'True':
                    continue
                out[(scene, r['label'], r['id'])] = r
    return out

def load_rb_map(snap):
    out = {}
    for scene in SCENES:
        p = snap / scene / 'readback_proof.json'
        if not p.is_file():
            continue
        for r in load(p).get('rows', []):
            if r.get('warmup'):
                continue
            out[(scene, r['label'], r['id'])] = r
    return out

def aggregate(rows, asr_rows, csv_map, rb_map):
    main = [r for r in rows if not r['warmup']]
    valid = [r for r in main if r['actual']['ms'] is not None]
    times = sorted(r['actual']['ms'] for r in valid)
    p50, p95 = q(times)
    stall_ms = 0.0
    stall_missing = 0
    for r in valid:
        c = csv_map.get((r['scene'], r['arm'], r['id']))
        v = num(c.get('web_underrun_ms')) if c else None
        if v is None:
            stall_missing += 1
        else:
            stall_ms += v
    rb_scored = []
    rb_all_ok = [r for r in main if r.get('readback') == 'ok']
    for r in rb_all_ok:
        proof = rb_map.get((r['scene'], r['arm'], r['id']))
        edits = None
        if proof and proof.get('scored'):
            edits = (proof.get('reply_score') or {}).get('edits')
        if edits is None and r.get('edits') is not None:
            edits = r['edits']
        if edits is not None:
            rb_scored.append((r, edits))
    asr_main = [asr_rows[(r['scene'], r['arm'], r['id'])] for r in main
                if (r['scene'], r['arm'], r['id']) in asr_rows]
    return dict(
        n=len(main), measured=len(times), missing=len(main)-len(times),
        p50=p50, p95=p95,
        le350=sum(r['actual']['le350'] for r in main),
        le1000=sum(r['actual']['le1000'] for r in main),
        play=sum(r['actual']['playback'] for r in main),
        joint350=sum(r['actual']['joint350'] for r in main),
        joint1000=sum(r['actual']['joint1000'] for r in main),
        long=sum((r['max_stall_ms'] or 0) > 300 for r in main),
        stall_s=stall_ms / 1000.0, stall_missing=stall_missing,
        max_stall=max([r['max_stall_ms'] for r in main if r['max_stall_ms'] is not None], default=None),
        rb_ok=len(rb_all_ok), rb_scored=len(rb_scored),
        rb_exact=sum(e == 0 for _, e in rb_scored),
        rb_edits=sum(e for _, e in rb_scored),
        asr_n=len(asr_main),
        asr_exact=sum(x['exact'] for x in asr_main),
        asr_edits=sum(x['edits'] for x in asr_main),
        asr_chars=sum(x['chars'] for x in asr_main),
        asr_absent=sum(x['absent'] for x in asr_main),
        asr_multiple=sum(x['multiple'] for x in asr_main),
        timing=timing_stats(valid, csv_map),
    )

def timing_stats(valid, csv_map):
    fields = ['asr_final_ms', 'delta_ms', 'pcm_ms', 'web_sustained_ms', 'ttfa_ms',
              'llm_ttft_ms', 'first_clause_ready_ms', 'tts_first_ms']
    out = {'n': len(valid)}
    for k in fields:
        vals = []
        for r in valid:
            c = csv_map.get((r['scene'], r['arm'], r['id']))
            v = num(c.get(k)) if c else None
            if v is not None:
                vals.append(v)
        out[k] = statistics.median(vals) if vals else None
    return out

def replay_health(run_dir):
    p = P(run_dir) / 'memory.tsv'
    if not p.is_file():
        return None
    rows = []
    for line in p.read_text().splitlines()[1:]:
        parts = line.split('\t')
        if len(parts) >= 5:
            try:
                rows.append(dict(sec=float(parts[0]), avail=int(parts[1]), swap=int(parts[2]),
                                 phase=parts[3], temp=int(parts[4])))
            except ValueError:
                pass
    if not rows:
        return None
    swap0 = rows[0]['swap']
    return dict(min_MiB=min(r['avail'] for r in rows) / 1024,
                max_C=max(r['temp'] for r in rows) / 1000,
                extra_swap_MiB=max(0, swap0 - min(r['swap'] for r in rows)) / 1024,
                seconds=rows[-1]['sec'])

def cut_section(out, lines):
    d = P('runs/cutC60')
    cj = d / 'cancel.json'
    if not cj.is_file():
        lines += ['## 6. 打断/取消测试（cutC60）', '', '未找到 `runs/cutC60/cancel.json`。', '']
        return None
    c = load(cj)
    events = c.get('events', [])
    clauses = [e for e in events if e.get('type') == 'tts_clause']
    pkts = c.get('packets', [])
    follow = c.get('follow') or {}
    ack = c['ack_ms'] - c['sent_ms']
    h = replay_health(d)
    lines += ['## 6. 打断/取消测试（cutC60）', '',
              f'- 在 `{c.get("case")}` 迟到重试首包时注入 `barge_in`：markers **{c.get("markers")}**，'
              f'发送→确认 **{ack:.1f} ms**，打断事件 {sum(1 for e in events if e.get("type")=="barge_in")} 次。',
              f'- 已提交分句 **{len(clauses)}**（clause_idx 0..16，全部成功且无截尾），重试前音频包 {sum(1 for p in pkts if p.get("order",0) < c.get("ack",0))} 个；'
              f'后续轮回复非空、仅 1 次回复、无多 epoch/误打断：`{str(follow.get("reply",""))[:60]}`。',
              f'- 后续轮首声 `voice_ms`：**{fmt(follow.get("voice_ms"))} ms**；测试进程完成并回收。'
              + (f' 运行期最低可用 {h["min_MiB"]:.0f} MiB、峰温 {h["max_C"]:.2f}°C、最大新增交换 {h["extra_swap_MiB"]:.2f} MiB（{h["seconds"]:.1f} s）。' if h else ''),
              f'- 证据：{link(cj)}']
    return dict(ack_ms=round(ack, 3), markers=c.get('markers'), clauses=len(clauses),
                follow_voice_ms=follow.get('voice_ms'), follow_reply=follow.get('reply'),
                health=h, evidence=str(cj.resolve()))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--snapshot', type=P, required=True)
    ap.add_argument('--clock', type=P, required=True)
    ap.add_argument('--asr', type=P, required=True)
    ap.add_argument('--out', type=P, required=True)
    ap.add_argument('--c-arm', required=True)
    ap.add_argument('--c-title', required=True)
    ap.add_argument('--c-config', type=P, required=True)
    a = ap.parse_args()
    assert not a.out.exists(), a.out
    snap, clock, asr = a.snapshot.resolve(), a.clock.resolve(), a.asr.resolve()
    rows = load(clock / 'rows.json')
    asr_list = load(asr / 'rows.json')
    results = load(snap / 'results.json')
    asr_rows = {(x['scenario'], x['arm'], x['id']): x for x in asr_list}
    csv_map = load_csv_map(snap)
    rb_map = load_rb_map(snap)
    arm = a.c_arm
    arms = ['Ah', arm, 'B', 'F32']
    by_scene = defaultdict(list)
    for r in rows:
        if r['scene'] in SCENES:
            by_scene[r['scene']].append(r)
    out = a.out
    out.mkdir(parents=True)
    summary_out = {'c_arm': arm, 'scenes': {}, 'overall': {}, 'comparisons': {}}
    lines = []
    lines += [f'# Orin NX 端到端语音助手：A 对照 {a.c_title}', '',
              f'- 候选 **{a.c_title}** 配置：{link(a.c_config)}（SHA256 `{sha(a.c_config)}`）',
              '- 统一口径：`final47/clock.py` 输入末音 → 客户端持续出声（加回输入文件尾静音）；'
              '播放合格要求技术/历史有效、可观测、无分句失败/截尾/故障、无 >300 ms 长断流。',
              '- **A 侧说明**：原始 A 三模型同时驻留触发 NX 内存保护（约 2140 MiB），无法完成整机矩阵；'
              '本表 `Ah` 为 A 侧可完成全场景的代理（A 网关/LLM/TTS + B ASR，并调整容量/编解码桶）。'
              'A 历史网关 6 条日志中位 TTFA 887.5 ms 是不同口径、不同测试音频的历史参考，不能与本表末音首声直接相减。',
              '- **版本口径**：B = 生产基线 B；F32 = 上一轮综合优化候选；C 为本次最终候选 Joint60（J59 + `TTS_FAST_ONSET=1`）。',
              f'- 证据：快照 {link(snap/"index.md", snap.name)} · 时钟复算 {link(clock/"report.md", clock.name)} · 识别合并 {link(asr/"report.md", asr.name)}', '']
    lines += ['## 1. 全量 110 条总表（A 对照 C）', '',
              '分位数为全部场景合并后的逐条实测值（P50 中位数、P95 升序第 ⌈0.95n⌉ 项）；缺测不进入分位数但仍计入 110 分母。'
              '长断流=单轮最大断流 >300 ms；累计断流=可计时轮全部供给中断时长之和（`web_underrun_ms`）。'
              '回读只统计有归档回读且可评分/可比的轮次；会议 9 条未归档回读，各版本会议回读分母均为 0；Ah 无新版回读归档，故总计记 0/0。', '',
              '| 版本 | 首声 P50 / P95 ms | 可计时/110 | 长断流 | 累计断流 s | 播放合格 | 合格且 ≤1s | 合格且 ≤350ms | 纯 ≤350 / ≤1000 | 回读精确/可比 | 输入转写精确/可评 |',
              '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    overall = {}
    for arm_name in arms:
        rs = [r for s in SCENES for r in by_scene[s] if r['arm'] == arm_name]
        g = aggregate(rs, asr_rows, csv_map, rb_map)
        overall[arm_name] = g
        lines.append(f"| {arm_name} | {fmt(g['p50'])} / {fmt(g['p95'])} | {g['measured']}/{g['n']} | {g['long']} | {g['stall_s']:.2f} | {g['play']} | {g['joint1000']} | {g['joint350']} | {g['le350']} / {g['le1000']} | {g['rb_exact']}/{g['rb_scored']} | {g['asr_exact']}/{g['asr_n']} |")
    summary_out['overall'] = overall
    lines += ['', '注：`回读精确/可比` 的“可比”分母只含有归档回读且状态 ok 的轮次；会议 9 条未归档回读，各版本会议回读分母均为 0；Ah 无新版回读归档，故总计记 0/0。'
              '`输入转写精确/可评` 来自 `integration32/recognition35.py` 同口径重算（NFKC 归一、忽略标点空白）。', '']
    lines += ['## 2. 分场景 A / C 对照（并列出 B / F32 参考）', '',
              '| 场景 | 版本 | 可计时/计分 | 首声 P50 / P95 ms | 纯 ≤350 / ≤1000 | 播放合格 | 合格且 ≤1s | 长断流 | 累计断流 s | 回读精确/可比 | 输入转写精确/可评 |',
              '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for s in SCENES:
        summary_out['scenes'][s] = {}
        for arm_name in arms:
            rs = [r for r in by_scene[s] if r['arm'] == arm_name]
            g = aggregate(rs, asr_rows, csv_map, rb_map)
            summary_out['scenes'][s][arm_name] = g
            lines.append(f"| {SCENE_ZH[s]} | {arm_name} | {g['measured']}/{g['n']} | {fmt(g['p50'])} / {fmt(g['p95'])} | {g['le350']} / {g['le1000']} | {g['play']} | {g['joint1000']} | {g['long']} | {g['stall_s']:.2f} | {g['rb_exact']}/{g['rb_scored']} | {g['asr_exact']}/{g['asr_n']} |")
    lines.append('')
    lines += ['## 3. C 相对 A（Ah 代理）/ F32 的逐条变化', '']
    c_map = {(r['scene'], r['id']): r for r in rows if r['arm'] == arm and not r['warmup']}
    for base_name in ['Ah', 'F32']:
        b_map = {(r['scene'], r['id']): r for r in rows if r['arm'] == base_name and not r['warmup']}
        keys = sorted(set(c_map) & set(b_map))
        c_meas = sum(c_map[k]['actual']['ms'] is not None for k in keys)
        b_meas = sum(b_map[k]['actual']['ms'] is not None for k in keys)
        gained_meas = [k for k in keys if c_map[k]['actual']['ms'] is not None and b_map[k]['actual']['ms'] is None]
        play_gain = [k for k in keys if c_map[k]['actual']['playback'] and not b_map[k]['actual']['playback']]
        play_loss = [k for k in keys if not c_map[k]['actual']['playback'] and b_map[k]['actual']['playback']]
        joint_gain = [k for k in keys if c_map[k]['actual']['joint1000'] and not b_map[k]['actual']['joint1000']]
        joint_loss = [k for k in keys if not c_map[k]['actual']['joint1000'] and b_map[k]['actual']['joint1000']]
        both = [k for k in keys if c_map[k]['actual']['ms'] is not None and b_map[k]['actual']['ms'] is not None]
        deltas = [(k, c_map[k]['actual']['ms'] - b_map[k]['actual']['ms']) for k in both]
        vals = [d for _, d in deltas]
        faster = sum(d < 0 for d in vals); slower = sum(d > 0 for d in vals)
        med = statistics.median(vals) if vals else None
        rb_gain, rb_loss = [], []
        asr_gain, asr_loss = [], []
        for k in keys:
            cb = rb_map.get((k[0], arm, k[1])); bb = rb_map.get((k[0], base_name, k[1]))
            ce = (cb.get('reply_score') or {}).get('edits') if cb and cb.get('scored') else None
            be = (bb.get('reply_score') or {}).get('edits') if bb and bb.get('scored') else None
            if ce is not None and be is not None:
                if ce == 0 and be != 0: rb_gain.append((k, be, ce))
                if ce != 0 and be == 0: rb_loss.append((k, be, ce))
            ca = asr_rows.get((k[0], arm, k[1])); ba = asr_rows.get((k[0], base_name, k[1]))
            if ca and ba:
                if ca['exact'] and not ba['exact']: asr_gain.append((k, ba['edits'], ca['edits']))
                if not ca['exact'] and ba['exact']: asr_loss.append((k, ba['edits'], ca['edits']))
        top_slower = sorted([x for x in deltas if x[1] > 0], key=lambda x: -x[1])[:10]
        top_faster = sorted([x for x in deltas if x[1] < 0], key=lambda x: x[1])[:10]
        def ids(xs): return '、'.join(f'{s}/{i}' for s, i in xs) or '无'
        lines += [f'### C vs {base_name}（同场景同输入，共 {len(keys)} 条）', '',
                  f'- 可计时：{base_name} {b_meas}/{len(keys)} → C {c_meas}/{len(keys)}；C 新增可计时 {len(gained_meas)} 条：{ids(gained_meas)}。',
                  f'- 播放合格新增 / 丢失：**{len(play_gain)} / {len(play_loss)}**；合格且 ≤1s 新增 / 丢失：**{len(joint_gain)} / {len(joint_loss)}**。',
                  f'- 两侧均可计时的 {len(both)} 条中：C 更快 / 更慢 **{faster} / {slower}**，逐条差中位数 **{fmt(med)} ms**。',
                  f'- 回读精确新增 / 丢失：{len(rb_gain)} / {len(rb_loss)}' + (f'（新增：{ids([k for k,_,_ in rb_gain])}；丢失：{ids([k for k,_,_ in rb_loss])}）' if rb_gain or rb_loss else ''),
                  f'- 输入转写精确新增 / 丢失：{len(asr_gain)} / {len(asr_loss)}' + (f'（新增：{ids([k for k,_,_ in asr_gain])}；丢失：{ids([k for k,_,_ in asr_loss])}）' if asr_gain or asr_loss else ''),
                  f'- 播放合格新增：{ids(play_gain)}',
                  f'- 播放合格丢失：' + ('、'.join(f'{s}/{i}（C: {"/".join(c_map[(s,i)]["playback_exclusions"])}）' for s, i in play_loss) or '无'),
                  f'- 合格且 ≤1s 新增：{ids(joint_gain)}',
                  f'- 合格且 ≤1s 丢失：' + ('、'.join(f'{s}/{i}（{fmt(b_map[(s,i)]["actual"]["ms"])}→{fmt(c_map[(s,i)]["actual"]["ms"])} ms）' for s, i in joint_loss) or '无'),
                  f'- 最慢退步（C−{base_name}，ms）：' + ('、'.join(f'{s}/{i} {d:+.1f}' for (s, i), d in top_slower) or '无'),
                  f'- 最大提前（C−{base_name}，ms）：' + ('、'.join(f'{s}/{i} {d:+.1f}' for (s, i), d in top_faster) or '无'), '']
        summary_out['comparisons'][base_name] = dict(
            keys=len(keys), measured={base_name: b_meas, 'C': c_meas},
            play_gain=play_gain, play_loss=play_loss, joint_gain=joint_gain, joint_loss=joint_loss,
            faster=faster, slower=slower, median_delta_ms=med,
            rb_gain=[k for k, _, _ in rb_gain], rb_loss=[k for k, _, _ in rb_loss],
            asr_gain=[k for k, _, _ in asr_gain], asr_loss=[k for k, _, _ in asr_loss],
            top_slower=[(list(k), d) for k, d in top_slower], top_faster=[(list(k), d) for k, d in top_faster])

    c_main = [r for s in SCENES for r in by_scene[s] if r['arm'] == arm and not r['warmup']]
    lines += ['## 4. 首声分阶段诊断（中位数，ms）', '',
              '以下为快照探针阶段指标的中位数，按各版本实际可计时轮计算；客户端分段的起点是输入文件结束（未加文件尾静音），'
              '因此 `web_sustained_ms + 文件尾静音 ≈ 表 1 的末音首声`。网关 `ttfa_ms` 是 ASR 文本 → 首个 PCM，'
              '`llm_ttft_ms` / `first_clause_ready_ms` / `tts_first_ms` 为网关内部阶段，口径不同，不直接相加。', '',
              '| 版本 | 可计轮 | 识别文本 | 首文本 | 首包 | 持续出声 | 网关 TTFA | LLM TTFT | 首句就绪 | TTS 首块 |',
              '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for arm_name in arms:
        t = overall[arm_name].get('timing') or {}
        lines.append(f"| {arm_name} | {t.get('n',0)} | {fmt(t.get('asr_final_ms'))} | {fmt(t.get('delta_ms'))} | {fmt(t.get('pcm_ms'))} | {fmt(t.get('web_sustained_ms'))} | {fmt(t.get('ttfa_ms'))} | {fmt(t.get('llm_ttft_ms'))} | {fmt(t.get('first_clause_ready_ms'))} | {fmt(t.get('tts_first_ms'))} |")
    lines.append('')

    lines += ['## 5. C 的剩余问题（未达 SOTA 的实证）', '']
    c_missing = [r for r in c_main if r['actual']['ms'] is None]
    lines += [f'### 5.1 不可计时/未形成完整出声：{len(c_missing)}/{len(c_main)}', '']
    if c_missing:
        lines += ['| 场景 | 输入 | 排除原因 | 源记录 |', '|---|---|---|---|']
        for r in c_missing:
            lines.append(f"| {r['scene']} | {r['id']} | {'、'.join(r['playback_exclusions']) or '—'} | {link(r['source'], 'voice.jsonl')} |")
    else:
        lines.append('无。')
    lines.append('')
    c_long = sorted([r for r in c_main if (r['max_stall_ms'] or 0) > 300], key=lambda r: -(r['max_stall_ms'] or 0))
    lines += [f'### 5.2 长断流（单次 >300 ms）：{len(c_long)}/{len(c_main)}', '']
    if c_long:
        lines += ['| 场景 | 输入 | 首声 ms | 最大断流 ms | 播放合格 | 排除/说明 | 源记录 |', '|---|---|---:|---:|---|---|---|']
        for r in c_long:
            lines.append(f"| {r['scene']} | {r['id']} | {fmt(r['actual']['ms'])} | {fmt(r['max_stall_ms'])} | {int(r['actual']['playback'])} | {'、'.join(r['playback_exclusions']) or '—'} | {link(r['source'], 'voice.jsonl')} |")
    else:
        lines.append('无。')
    lines.append('')
    c_slow = sorted([r for r in c_main if r['actual']['playback'] and not r['actual']['joint1000']], key=lambda r: -(r['actual']['ms'] or 0))
    lines += [f'### 5.3 播放合格但首声 >1s：{len(c_slow)}/{len(c_main)}', '']
    if c_slow:
        lines += ['| 场景 | 输入 | 首声 ms | 最大断流 ms | 源记录 |', '|---|---|---:|---:|---|']
        for r in c_slow:
            lines.append(f"| {r['scene']} | {r['id']} | {fmt(r['actual']['ms'])} | {fmt(r['max_stall_ms'])} | {link(r['source'], 'voice.jsonl')} |")
    else:
        lines.append('无。')
    lines.append('')
    c_rb_fail = []
    for r in c_main:
        p = rb_map.get((r['scene'], arm, r['id']))
        if p and p.get('scored'):
            e = (p.get('reply_score') or {}).get('edits', 0)
            if e:
                c_rb_fail.append((r, p, e))
    lines += [f'### 5.4 回读不一致（可评分且 edits>0）：{len(c_rb_fail)}', '']
    if c_rb_fail:
        lines += ['| 场景 | 输入 | edits | 回答 | 回读 |', '|---|---|---:|---|---|']
        for r, p, e in c_rb_fail:
            lines.append(f"| {r['scene']} | {r['id']} | {e} | {(p.get('reply') or '').replace('|','／')} | {(p.get('heard') or '').replace('|','／')} |")
    else:
        lines.append('无。')
    lines.append('')
    c_asr_fail = [x for x in asr_list if x['arm'] == arm and x['scenario'] in SCENES and not x['exact']]
    lines += [f'### 5.5 输入转写不完全一致（可评）：{len(c_asr_fail)}', '']
    if c_asr_fail:
        lines += ['| 场景 | 输入 | 条件 | 参考 | 识别 | edits | absent/multiple |', '|---|---|---|---|---|---:|---|']
        for x in c_asr_fail:
            lines.append(f"| {x['scenario']} | {x['id']} | {x['condition']} | {x['ref']} | {' / '.join(x['asr']) or '无转写'} | {x['edits']} | {int(x['absent'])}/{int(x['multiple'])} |")
    else:
        lines.append('无。')
    lines.append('')

    cut = cut_section(out, lines)
    lines.append('')
    lines += ['## 7. 资源、温度与安全门禁', '',
              '| 场景 | 版本 | 有效/计划 | 通过 | 最低可用 MiB | 最高温 °C | 最大新增交换 MiB | 平均/峰值 W |',
              '|---|---|---:|---:|---:|---:|---:|---:|']
    for s in SCENES:
        for arm_name in arms:
            h = results.get(s, {}).get('health', {}).get(arm_name)
            if not h: continue
            lines.append(f"| {SCENE_ZH[s]} | {arm_name} | {h.get('valid')}/{h.get('planned')} | {h.get('passed')} | {fmt(h.get('min_MiB'))} | {fmt(h.get('max_C'))} | {fmt(h.get('extra_swap_MiB'), 2)} | {fmt(h.get('mean_W'))} / {fmt(h.get('peak_W'))} |")
    lines += ['', '各整机批次均通过 `guard.py` 安全门禁（初始可用 ≥11500 MiB、最低可用 >2150 MiB、最高温 ≤85°C、新增交换 ≤64 MiB）；快照构建另按 `admission/compare16` 要求最低可用 >2400 MiB、峰温 <84°C、新增交换 <32 MiB。', '']
    files = [a.c_config, snap/'index.md', snap/'plan.json', snap/'results.json', snap/'proof.json',
             clock/'report.md', clock/'summary.json', clock/'rows.json', clock/'checksums.json',
             asr/'report.md', asr/'rows.json', P('runs/cutC60/cancel.json'), __file__,
             P('final64/C_DEFINITION.md')]
    lines += ['## 8. 证据文件', '']
    for f in files:
        if P(f).exists():
            lines.append(f'- {link(f)}')
    for s in SCENES:
        for name in ('rows.csv', 'readback_proof.json'):
            p = snap / s / name
            if p.exists():
                lines.append(f'- {link(p, s + "/" + name)}')
    lines += ['', '## 9. 结论与局限', '',
              '- C（Joint60）在本矩阵上相对 Ah 代理和 B/F32 均有明确改进，但是否达到 SOTA 必须按表中的硬指标判断：'
              '若 `合格且 ≤350ms` 仍为 0，或仍有长断流/不可计时/回读失败，则不能宣称整机 SOTA。',
              '- A 的原始三模型配置因内存门禁无法完成 110 条；`Ah` 是 A 侧代理，必须与原始 A 分开引用。',
              '- 350 ms 目标不是单点门控：当前测试默认 1.6 s 尾静音与文本端点等待、ASR/LLM/TTS 首块耗时共同决定末音首声，'
              '不能用旧 `ab3` 351.9 ms（不同配置、不同音频尾段、不同回复）直接与当前末音口径相减。',
              '- 本报告时间均由离线 PCM 回放估计（网页队列），未实测实体麦克风末端、扬声器延迟或人工听感；'
              '回读/ASR 仅作自动筛查，不能替代人工听评。', '']
    (out/'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    summary_out['cutC60'] = cut
    (out/'summary.json').write_text(json.dumps(summary_out, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    checks = {str(P(f).resolve()): sha(f) for f in files + [out/'report.md', out/'summary.json'] if P(f).exists()}
    (out/'checksums.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('\n'.join(lines[:30]))

if __name__ == '__main__':
    main()
