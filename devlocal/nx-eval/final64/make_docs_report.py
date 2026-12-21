#!/usr/bin/env python3
"""Render the standalone Chinese A-vs-C report from verified cFinalAC outputs."""
import argparse, json, math, statistics, sys
from pathlib import Path as P
sys.dont_write_bytecode = True
ROOT = P(__file__).resolve().parents[1]
WORK = ROOT.parents[1]
SCENES = ['common', 'turns', 'hard', 'controls', 'meeting']
SCENE_ZH = {'common': '常规 25', 'turns': '连续对话 24', 'hard': '困难 44', 'controls': '按键结束 8', 'meeting': '会议口语 9'}

def load(p): return json.loads(P(p).read_text(encoding='utf-8'))
def fmt(x, nd=1): return '—' if x is None else f'{x:.{nd}f}'
def link(p, text=None):
    p = P(p)
    if not p.is_absolute():
        p = ROOT / p
    return f'[{text or p.name}]({p.resolve().as_uri()})'

def extract_section(md, start, end):
    i = md.find(start)
    if i < 0:
        return ''
    j = md.find(end, i + len(start))
    return md[i:j].rstrip() if j >= 0 else md[i:].rstrip()

def section_body(md, start, end):
    sec = extract_section(md, start, end)
    lines = sec.splitlines()
    if lines and lines[0].startswith('## '):
        lines = lines[1:]
    return '\n'.join(lines).strip()

def row_table(overall, arms):
    lines = ['| 版本 | 首声 P50 / P95 ms | 可计时/110 | 长断流 | 累计断流 s | 播放合格 | 合格且 ≤1s | 合格且 ≤350ms | 纯 ≤350 / ≤1000 | 回读精确/可比 | 输入转写精确/可评 |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for a in arms:
        g = overall[a]
        lines.append(f"| {a} | {fmt(g['p50'])} / {fmt(g['p95'])} | {g['measured']}/{g['n']} | {g['long']} | {g['stall_s']:.2f} | {g['play']} | {g['joint1000']} | {g['joint350']} | {g['le350']} / {g['le1000']} | {g['rb_exact']}/{g['rb_scored']} | {g['asr_exact']}/{g['asr_n']} |")
    return '\n'.join(lines)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ac', type=P, default=ROOT / 'reports/cFinalAC')
    ap.add_argument('--snap', type=P, default=ROOT / 'reports/cFinal')
    ap.add_argument('--out', type=P, default=ROOT.parents[1] / 'docs/REPORT-2026-1221-NX-A-vs-C.md')
    a = ap.parse_args()
    ac, snap = a.ac.resolve(), a.snap.resolve()
    summary = load(ac / 'summary.json')
    results = load(snap / 'results.json')
    report_md = (ac / 'report.md').read_text(encoding='utf-8')
    arm = summary['c_arm']
    arms = ['Ah', arm, 'B', 'F32']
    ov = summary['overall']
    c = ov[arm]
    ah, b, f32 = ov['Ah'], ov['B'], ov['F32']
    cmp_ah = summary['comparisons']['Ah']
    cmp_f32 = summary['comparisons']['F32']
    cut = summary.get('cutC60') or {}

    # Load per-scene detail sections from the generated AC report and reuse them cleanly.
    sec_issues = section_body(report_md, '## 5. C 的剩余问题', '\n## 6. ')
    sec_cut = section_body(report_md, '## 6. 打断/取消测试', '\n## 7. ')
    sec_res = section_body(report_md, '## 7. 资源、温度与安全门禁', '\n## 8. ')
    sec_issues = '\n'.join(l.replace('### 5.', '### 7.') for l in sec_issues.splitlines()).strip()

    # Per-scene table
    scene_lines = ['| 场景 | 版本 | 可计时/计分 | 首声 P50 / P95 ms | 纯 ≤350 / ≤1000 | 播放合格 | 合格且 ≤1s | 长断流 | 累计断流 s | 回读精确/可比 | 输入转写精确/可评 |',
                   '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for s in SCENES:
        for name in arms:
            g = summary['scenes'][s][name]
            scene_lines.append(f"| {SCENE_ZH[s]} | {name} | {g['measured']}/{g['n']} | {fmt(g['p50'])} / {fmt(g['p95'])} | {g['le350']} / {g['le1000']} | {g['play']} | {g['joint1000']} | {g['long']} | {g['stall_s']:.2f} | {g['rb_exact']}/{g['rb_scored']} | {g['asr_exact']}/{g['asr_n']} |")
    scene_table = '\n'.join(scene_lines)

    # Timing table
    timing_lines = ['| 版本 | 可计轮 | 识别文本 | 首文本 | 首包 | 持续出声 | 网关 TTFA | LLM TTFT | 首句就绪 | TTS 首块 |',
                    '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name in arms:
        t = ov[name]['timing']
        timing_lines.append(f"| {name} | {t.get('n',0)} | {fmt(t.get('asr_final_ms'))} | {fmt(t.get('delta_ms'))} | {fmt(t.get('pcm_ms'))} | {fmt(t.get('web_sustained_ms'))} | {fmt(t.get('ttfa_ms'))} | {fmt(t.get('llm_ttft_ms'))} | {fmt(t.get('first_clause_ready_ms'))} | {fmt(t.get('tts_first_ms'))} |")
    timing_table = '\n'.join(timing_lines)

    # C resource rows only (plus compact references)
    res_lines = ['| 场景 | C 有效/计划 | 通过 | 最低可用 MiB | 最高温 °C | 最大新增交换 MiB | 平均/峰值 W |',
                 '|---|---:|---:|---:|---:|---:|---:|']
    for s in SCENES:
        h = results.get(s, {}).get('health', {}).get(arm)
        if h:
            res_lines.append(f"| {SCENE_ZH[s]} | {h.get('valid')}/{h.get('planned')} | {h.get('passed')} | {fmt(h.get('min_MiB'))} | {fmt(h.get('max_C'))} | {fmt(h.get('extra_swap_MiB'), 2)} | {fmt(h.get('mean_W'))} / {fmt(h.get('peak_W'))} |")
    cut_h = results.get('cut', {}).get('health', {}).get(arm) or {}
    # cut run is diagnostic, report JSON is authoritative; keep a line if results has no cut health.

    def cmp_line(name, cm):
        base = cm['measured'][name]
        return (f"- **C vs {name}**（同场景同输入 {cm['keys']} 条）：可计时 {base} → {cm['measured']['C']}；"
                f"播放合格新增/丢失 **{len(cm['play_gain'])}/{len(cm['play_loss'])}**；"
                f"合格且 ≤1s 新增/丢失 **{len(cm['joint_gain'])}/{len(cm['joint_loss'])}**；"
                f"两侧均可计时中 C 更快/更慢 **{cm['faster']}/{cm['slower']}**，配对差中位数 **{fmt(cm['median_delta_ms'])} ms**；"
                f"回读精确新增/丢失 {len(cm['rb_gain'])}/{len(cm['rb_loss'])}；转写精确新增/丢失 {len(cm['asr_gain'])}/{len(cm['asr_loss'])}。")

    # Honest verdict derived from metrics.
    sota_ok = (c['measured'] == 110 and c['play'] == 110 and c['joint350'] == 110 and c['long'] == 0 and c['stall_s'] == 0)
    if sota_ok:
        verdict = '按本矩阵的硬指标（全部 110 可计时、全部播放合格、全部 ≤350 ms、无长断流、无累计断流），C 达到本测试口径的全量 SOTA。'
    else:
        blockers = []
        if c['measured'] < 110: blockers.append(f"可计时仅 {c['measured']}/110")
        if c['play'] < 110: blockers.append(f"播放合格 {c['play']}/110")
        if c['joint350'] < 110: blockers.append(f"合格且 ≤350 ms 为 {c['joint350']}/110")
        if c['long'] > 0: blockers.append(f"仍有 {c['long']} 条长断流")
        if c['stall_s'] > 0: blockers.append(f"累计断流 {c['stall_s']:.2f} s")
        if c['rb_scored'] and c['rb_exact'] < c['rb_scored']: blockers.append(f"回读精确 {c['rb_exact']}/{c['rb_scored']}")
        if c['asr_n'] and c['asr_exact'] < c['asr_n']: blockers.append(f"输入转写精确 {c['asr_exact']}/{c['asr_n']}")
        verdict = ('按本报告的全量 110 矩阵，C（Joint60）是当前已测最完整、综合指标最好的统一组合候选，'
                   '但 **不能宣称整机 SOTA**：' + '、'.join(blockers) + '。')

    c_health = [results.get(s, {}).get('health', {}).get(arm) for s in SCENES]
    min_mem = min([h['min_MiB'] for h in c_health if h] or [float('nan')])
    max_t = max([h['max_C'] for h in c_health if h] or [float('nan')])
    max_swap = max([h['extra_swap_MiB'] for h in c_health if h] or [float('nan')])

    md = f'''# Orin NX 端到端语音助手 A / C 对照测试报告（2026-12-21）

> 设备：Jetson Orin NX 16 GB（MAXN_SUPER）· 单设备、单用户、流式三模型（Qwen3-ASR-0.6B / MiniCPM5-2B INT8 / Qwen3-TTS-12Hz-1.7B INT8）· 五场景 110 个计分输入（常规 25 + 连续对话 24 + 困难 44 + 按键结束 8 + 会议口语 9）。
>
> 最终候选 **C = Joint60**（配置 {link(ROOT/'J60.json', 'J60.json')}，SHA256 `16d65ad9f1c192f888e4efde532846355d322b0d7646d29007c60134ea2eb573`；应用 `apps/Joint60`）。C 是在 Joint59 上仅新增 `TTS_FAST_ONSET=1` 的窄改进；`CLAUSE_FIRST_MAX_CHARS=5` 消融臂 C61 已在原板实测中被否决（多轮 P50/P95 963.5/1937.9 ms、联合限时 13/24，均差于 J60 且出现词中切分，见 {link(ROOT/'final64/C_DEFINITION.md', 'C 定义')}）。

## 0. 结论摘要

{verdict}

- **全量 C 实测：** 可计时 **{c['measured']}/110**，首声 P50/P95 **{fmt(c['p50'])}/{fmt(c['p95'])} ms**，播放合格 **{c['play']}/110**，合格且 ≤1 s **{c['joint1000']}/110**，合格且 ≤350 ms **{c['joint350']}/110**，长断流 **{c['long']}** 条，累计断流 **{c['stall_s']:.2f} s**；回读精确 **{c['rb_exact']}/{c['rb_scored']}**；输入转写精确 **{c['asr_exact']}/{c['asr_n']}**。
- **A 侧限制：** 原始 A 三模型同时驻留时可用内存降至约 2140 MiB，触发 NX 内存保护，无法完成 110 条整机矩阵。本报告中的 **Ah 是 A 侧代理**（A 网关/LLM/TTS + B ASR，并调整容量/编解码桶），必须与原始 A 分开引用。A 历史 6 条网关日志中位 TTFA 887.5 ms 是不同口径、不同测试音频的历史参考，**不能**与末音首声直接相减。
- **参考版本：** B（生产基线）：可计时 {b['measured']}/110，P50/P95 {fmt(b['p50'])}/{fmt(b['p95'])} ms，播放合格 {b['play']}/110，合格且 ≤1 s {b['joint1000']}/110，长断流 {b['long']}，累计断流 {b['stall_s']:.2f} s。F32（上一轮候选）：可计时 {f32['measured']}/110，P50/P95 {fmt(f32['p50'])}/{fmt(f32['p95'])} ms，播放合格 {f32['play']}/110，合格且 ≤1 s {f32['joint1000']}/110，长断流 {f32['long']}，累计断流 {f32['stall_s']:.2f} s。Ah 代理：可计时 {ah['measured']}/110，P50/P95 {fmt(ah['p50'])}/{fmt(ah['p95'])} ms，播放合格 {ah['play']}/110。
- **350 ms 口径纠正：** 上周 `ab3` 的 **351.9 ms 是真实用户首声**（`client_ttfa_ms = t_first_pcm - t_last_speech`），不是网关 TTFA；但它是旧配置、旧音频（1.081 s 语音 + 固定 500 ms 尾静音 + `explicit_eos`）、旧端点和旧回复下的单问结果。当前全量测试默认 1.6 s 尾静音、自动文本端点（`text_question` 约 `sil=21~22`）以及当前鲁棒门控，共同把首声推到约 0.9 s；不能把旧值直接与当前末音口径相减，也不能为追 350 ms 无条件回退已由全面测试证明必要的安全/停顿/噪声保护。
- **资源安全：** C 五个整机批次均通过 guard 与快照准入（最低可用 ≥{min_mem:.0f} MiB > 2400 MiB、峰温 ≤{max_t:.2f} °C < 84 °C、最大新增交换 ≤{max_swap:.2f} MiB < 32 MiB，全部进程回收）。打断/取消 `cutC60`：markers={cut.get('markers')}，发送→确认 **{fmt(cut.get('ack_ms'))} ms**，前 17 段完整、后续追问首声 {fmt(cut.get('follow_voice_ms'))} ms。

## 1. 版本定义、血缘与 A 代理说明

| 版本 | 定义与来源 | 在本报告中的角色 |
|---|---|---|
| A（原始） | 12 月 15 日备份还原的三执行文件与关键应用；三模型同驻触发内存保护（约 2140 MiB），110 条整机矩阵缺失 | 目标对照；仅保留受阻事实与历史 TTFA 参考，不与末音口径混算 |
| Ah | A 网关/LLM/TTS + B ASR，调整容量和编解码桶；行为/时延与原始 A 有差异 | **A 侧可完成五场景的代理**；报告所有 “A vs C” 以 Ah 明确标注 |
| B | 生产基线（已优化基线） | 现网主参照 |
| F32 | 上一轮综合优化候选（Edge28 等；沿用 B 对话风格） | 上一轮综合候选参照 |
| **C = Joint60** | F32 + H42 + U48 + Q45 + S47 + L56 + List57 + `TTS_FAST_ONSET=1`（`J60.json` / `apps/Joint60`） | **本次最终候选** |
| C61（否决） | J60 + `CLAUSE_FIRST_MAX_CHARS=5`；实测多轮 P50/P95 963.5/1937.9 ms、联合限时 13/24、出现词中切分 | 消融失败证据；不进入 C |

C 相对 J59 仅新增 `TTS_FAST_ONSET=1`（默认 OFF）：在原有 10 窗 4 活动确认之外，若最近 20 个 5 ms 窗内已有 ≥2 个活动窗则提前放行已缓冲首声；单孤立 click 仍拒绝；输出 PCM 字节与 trim 不变。离线 `final60/test_fast_onset.py` 5/5 通过，`final60/replay_confirm.py` 38 有效行 0 字节不一致、0 结果不一致、0 静音误接受。详见 {link(ROOT/'final60/REPORT.md', 'final60 报告')} 与 {link(ROOT/'final64/C_DEFINITION.md', 'C 定义与选择依据')}。

## 2. 测试口径与指标定义

- **输入集合：** 110 条 = 常规 25 + 连续对话计分 24（两段各 14 轮，前 2 轮建历史不计分）+ 困难 44 + 按键结束控制 8 + 会议口语 9。每版每场景在同机隔离端口串行运行，进程按批次重启，安全门禁不放宽。
- **首声（用户感知）：** `final47/clock.py` 以输入文件最后一个活动语音采样为起点，加回输入尾部静音，至客户端持续可听（活动 10 ms 窗、50 ms 内至少 3 个完整活动窗且不跨断流）的耗时；主表 `actual.ms`。分位数为全部场景合并的逐条实测值，缺测不进入分位数但仍计入 110 分母。
- **长断流：** 单轮 `max_stall_ms > 300 ms` 的输入数；**累计断流 s** = 可计时轮 `web_underrun_ms` 之和（来自快照 `rows.csv`，按 `(label,id)` 关联），不是 `max_stall_ms` 之和。
- **播放合格：** 技术/历史有效、可观测、持续出声、无失败分句/截尾、无替换字符、计时非负且最长单次断流 ≤300 ms；“合格且 ≤1 s / ≤350 ms”另要求对应首声时限；另有纯时延 ≤350 / ≤1000 列。
- **回读：** 仅统计有归档回读证明且可评分的轮次；会议 9 条未归档回读，故所有版本会议回读分母为 0，Ah 无新版回读记 0/0。编辑数来自 `snapshot/<scene>/readback_proof.json` 的 `scored/reply_score.edits`。
- **输入转写：** `integration32/recognition35.py` 同口径重算（NFKC 归一、忽略标点空白），完全一致/可评条数。
- **阶段诊断：** 快照 `rows.csv` 中 `asr_final_ms`（识别定稿）、`delta_ms`（定稿到客户端首包附加）、`pcm_ms`（文件末到首包）、`web_sustained_ms`（文件末到持续出声）、`ttfa_ms`（网关 ASR 文本→首 PCM）、`llm_ttft_ms`、`first_clause_ready_ms`、`tts_first_ms`。客户端分段从输入文件结束起算，`web_sustained_ms + 文件尾静音 ≈ 表 1 末音首声`；网关内部阶段口径不同，不直接相加。
- **A 侧声明：** 原始 A 无法完成整机矩阵；本报告所有 “A” 数据均指 **Ah 代理**，不得表述为原始 A 的实测提升倍数。

## 3. 全量 110 条总表（A 对照 C，并列出 B / F32 参考）

{row_table(ov, arms)}

注：`回读精确/可比` 中 Ah 无新版回读归档记 0/0；会议无回读归档，四个版本的回读分母均只覆盖其余 101 个可归档输入中状态 ok 的轮次。`输入转写精确/可评` 分母均为 110（来自对应各版运行 `voice.jsonl`）。

## 4. 分场景对照

{scene_table}

## 5. C 相对 Ah / F32 的逐条变化

{cmp_line('Ah', cmp_ah)}

{cmp_line('F32', cmp_f32)}

补充（逐条方向与明细）：

- C vs Ah 播放合格新增：{('、'.join(f"{s}/{i}" for s, i in cmp_ah['play_gain']) or '无')}；丢失：{('、'.join(f"{s}/{i}" for s, i in cmp_ah['play_loss']) or '无')}。
- C vs F32 播放合格新增：{('、'.join(f"{s}/{i}" for s, i in cmp_f32['play_gain']) or '无')}；丢失：{('、'.join(f"{s}/{i}" for s, i in cmp_f32['play_loss']) or '无')}。
- C vs F32 合格且 ≤1 s 新增：{('、'.join(f"{s}/{i}" for s, i in cmp_f32['joint_gain']) or '无')}；丢失：{('、'.join(f"{s}/{i}" for s, i in cmp_f32['joint_loss']) or '无')}。
- C vs Ah 合格且 ≤1 s 新增：{('、'.join(f"{s}/{i}" for s, i in cmp_ah['joint_gain']) or '无')}；丢失：{('、'.join(f"{s}/{i}" for s, i in cmp_ah['joint_loss']) or '无')}。
- C vs Ah 最慢退步：{('、'.join(f"{s}/{i} {d:+.1f} ms" for (s, i), d in cmp_ah['top_slower']) or '无')}。
- C vs F32 最慢退步：{('、'.join(f"{s}/{i} {d:+.1f} ms" for (s, i), d in cmp_f32['top_slower']) or '无')}。

完整逐条变化、每个输入 ID 及源记录见 {link(ac/'report.md', 'cFinalAC 详细报告')} 与 {link(ac/'summary.json', 'summary.json')}。

## 6. 首声分阶段诊断与 350 ms 差距

{timing_table}

- 当前 C 的首声中位数仍约 **{fmt(c['p50'])} ms**，明显高于 350 ms。核心结构与历史拆账一致：① **端点等待**：`VAD_TEXT_ENDPOINT=1` 需等 provisional ASR 返回后分类，短问实际在 `sil=21~22`（约 345–360 ms）才触发 `text_question`，`turn_end` 较 ab3 的约 132 ms 增加约 200+ ms；② **ASR 耗时**：当前约 214–240 ms（ab3 为 141.85 ms）；③ **LLM/首句**：TTFT 约 95 ms、首句就绪约 210 ms（ab3 为 44.67/74.17 ms）；④ **TTS 首块**：鲁棒流式确认 + 前导/重试使首块约 323–325 ms（ab3 为 143.78 ms；`TTS_FAST_ONSET` 仅对稀疏双活动窗提前约 240 ms 子集生效）；⑤ **输入尾部**：当前测试默认 1.6 s 尾静音 + 自动端点，ab3 为 500 ms 固定尾静音 + `explicit_eos`。因此，整机 350 ms 需要同栈 ASR 提速、端点/投机重新平衡与 TTS predictor/首块优化的组合，而不是回退安全开关。
- **为什么优化点被改成现在这样：** 2026-12-17 suite2 25 条中固定 12 帧 hangover 导致 9/25 误切，启用 `VAD_TEXT_ENDPOINT=1` 后 25/25 逐字一致、CER 0、误切 0；后续又暴露 TTS 静音/标点重试、回声/附和误打断、长输入误切等真实缺陷。当前保留 `VAD_TEXT_ENDPOINT=1`、取消/否定/噪声/回声/trim/retry/stop 等保护；cap5 消融（C61）因词中切分和指标退步被否决。
- **目标可达性：** C 的全量 `合格且 ≤350 ms = {c['joint350']}/110`，`纯 ≤350 ms = {c['le350']}/110`。在 350 ms 起声这一项上仍未达标，诚实结论是“未达成整机 SOTA”。

## 7. C 的剩余问题（逐项实证）

{sec_issues}

## 8. 打断/取消测试（cutC60）

{sec_cut}

## 9. 资源、温度与安全门禁

以下为快照各版本资源门禁表（来自 {link(snap/'results.json', 'cFinal/results.json')}）：

{sec_res}

- C 全量五批次最低可用 ≥{min_mem:.0f} MiB、峰温 ≤{max_t:.2f} °C、最大新增交换 ≤{max_swap:.2f} MiB，全部通过 guard 与快照准入（>2400 MiB / <84 °C / <32 MiB）并回收全部子进程。
- 原始 A 受阻与 C61 被否均是实测结论，未覆盖旧标签/旧报告；失败证据保留在 `runs/`、`reports/` 与相关日志中。

## 10. 局限与结论

1. **不能宣称全量 SOTA：** 即使 C 在播放合格/限时/断流/回读等方面优于 Ah/B/F32 中的多数指标，`合格且 ≤350 ms` 仍为 **{c['joint350']}/110**，且仍有 {c['long']} 条长断流、{c['stall_s']:.2f} s 累计断流、{110 - c['measured']} 条不可计时；应如实标注为“当前最佳统一候选”，而不是 SOTA。
2. **A 原始数据缺失：** A 原始三模型同驻触发内存保护；Ah 是代理，不是 A 本体。A 历史 887.5 ms 网关 TTFA 与当前末音首声不可相减。
3. **离线回放模型：** 本报告首声/断流由离线 PCM 回放与客户端收包时间重建，不含实体麦克风末端检测、声卡/扬声器延迟、浏览器调度和人工听感；噪声可能掩盖人声末点。回读/ASR 仅自动筛查，不替代人工盲听与语义评判。
4. **后续优先级：** ① 350 ms 专项：同栈 ASR 214→约 142 ms 归因、`EDGE_TTS_PREBUFFER_MS=0` 门控实验（已知增断流风险）、TTS predictor（约占解码 57%）与首块优化，并保留全部安全/否定/停顿/噪声保护；② 清理剩余长断流、回读编辑与 ASR 错误；③ 人工盲听、真实麦克风/扬声器端到端与数小时热/内存稳定性。

## 11. 证据文件与复现命令

- 候选定义：{link(ROOT/'final64/C_DEFINITION.md', 'C_DEFINITION.md')} · {link(ROOT/'J60.json', 'J60.json')} · {link(ROOT/'apps/Joint60', 'apps/Joint60')} · {link(ROOT/'final60/REPORT.md', 'final60 报告')}
- 全量验证快照：{link(snap/'index.md', 'reports/cFinal/index.md')} · {link(snap/'results.json', 'results.json')} · {link(snap/'proof.json', 'proof.json')} · {link(snap/'plan.json', 'plan.json')}
- 时钟复算：{link(ROOT/'reports/cFinalClock/report.md', 'cFinalClock/report.md')} · {link(ROOT/'reports/cFinalClock/rows.json', 'rows.json')} · {link(ROOT/'reports/cFinalClock/checksums.json', 'checksums.json')}
- 转写合并：{link(ROOT/'reports/cFinalASR/report.md', 'cFinalASR/report.md')} · {link(ROOT/'reports/cFinalASR/rows.json', 'rows.json')}
- A/C 报告与校验：{link(ac/'report.md', 'cFinalAC/report.md')} · {link(ac/'summary.json', 'summary.json')} · {link(ac/'checksums.json', 'checksums.json')}
- 关键运行：{link(ROOT/'runs/joint60-common/voice.jsonl', 'joint60-common')} · {link(ROOT/'runs/joint60-hard/voice.jsonl', 'joint60-hard')} · {link(ROOT/'runs/joint60-controls/voice.jsonl', 'joint60-controls')} · {link(ROOT/'runs/joint60-turns/voice.jsonl', 'joint60-turns')} · {link(ROOT/'runs/meetingJ60/voice.jsonl', 'meetingJ60')} · {link(ROOT/'runs/rbJ60full/readback_summary.json', 'rbJ60full')} · {link(ROOT/'runs/cutC60/cancel.json', 'cutC60/cancel.json')}
- 核心命令（在 `devlocal/nx-eval` 下执行）：
  1. `bash final64/run_c_chain.sh`（NX 串行全量 C 五场景 + 回读 + cutC60；guard 拒绝或失败不绕过）
  2. `python3 -B final64/make_snapshot.py --arm J60 --prefix joint60 --meeting meetingJ60 --fit fitJ60 --readback rbJ60full --out reports/cFinal`
  3. `python3 -B final47/clock.py reports/cFinal reports/cFinalClock --scenes common turns hard controls meeting`
  4. `python3 -B integration32/recognition35.py reports/cFinal reports/cFinalASR`
  5. `python3 -B final64/ac_report.py --snapshot reports/cFinal --clock reports/cFinalClock --asr reports/cFinalASR --out reports/cFinalAC --c-arm J60 --c-title 'C（Joint60）' --c-config J60.json`
  6. `python3 -B final64/make_docs_report.py`
'''
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(md, encoding='utf-8')
    print('wrote', a.out)

if __name__ == '__main__':
    main()
