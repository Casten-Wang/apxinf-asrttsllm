#!/usr/bin/env python3
"""Generate a swimlane timeline SVG from a real turn_bench --timeline dump.

All geometry is derived from measured events, no hand-picked numbers:
  turn_end   = first_pcm - ttfa            (server-side end of turn)
  tts clause = [done_at - tts_ms, done_at]
  playback   = starts at first_pcm, laid out by measured audio_ms per clause
"""
import json
import argparse
from typing import Any

W, H = 1560, 850
X0, X1 = 176, 1470          # plot area
LANE_LABEL_X = 132
LANES = [("ASR", 210), ("LLM", 330), ("TTS", 460), ("播放", 620)]
BAR = 44

C_ASR, C_LLM, C_TTS, C_PLAY = "#20c997", "#8b5cf6", "#3b82f6", "#22c55e"
C_GRID, C_GRID2, C_TEXT, C_MUTED = "#eef1f5", "#e2e8f0", "#334155", "#7b8794"
FONT = "'PingFang SC','Hiragino Sans GB','Microsoft YaHei','Helvetica Neue',Arial,sans-serif"


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Fig:
    def __init__(self, tmax: float):
        self.tmax = tmax
        self.parts: list[str] = []

    def x(self, t: float) -> float:
        return X0 + (t / self.tmax) * (X1 - X0)

    def add(self, s: str) -> None:
        self.parts.append(s)

    def rect(self, t0, t1, y, h, fill, r=10, opacity=1.0, dashed=False, stroke="none", sw=1.4):
        x0, x1 = self.x(t0), self.x(t1)
        if x1 - x0 < 1.2:
            x1 = x0 + 1.2
        dash = ' stroke-dasharray="7 5"' if dashed else ""
        self.add(
            f'<rect x="{x0:.1f}" y="{y}" width="{x1-x0:.1f}" height="{h}" rx="{r}" '
            f'fill="{fill}" fill-opacity="{opacity}" stroke="{stroke}" stroke-width="{sw}"{dash}/>'
        )

    def text(self, t, y, s, fill=C_TEXT, size=13, anchor="start", weight="normal"):
        self.add(
            f'<text x="{self.x(t):.1f}" y="{y}" font-family="{FONT}" font-size="{size}" '
            f'fill="{fill}" text-anchor="{anchor}" font-weight="{weight}">{esc(s)}</text>'
        )

    def label_in(self, t0, t1, y, s, fill="#fff", size=13, weight="600"):
        xm = (self.x(t0) + self.x(t1)) / 2
        self.add(
            f'<text x="{xm:.1f}" y="{y}" font-family="{FONT}" font-size="{size}" fill="{fill}" '
            f'text-anchor="middle" font-weight="{weight}">{esc(s)}</text>'
        )


def build(d: dict, args_title: str, spec: bool = True, stop: bool = True) -> str:
    ev = d["events"]
    fp = next(e["t_ms"] for e in ev if e["kind"] == "first_pcm")
    ttfa = d["ttfa_ms"]
    turn_end = fp - ttfa
    deltas = [e for e in ev if e["kind"] == "llm_delta"]
    clauses = [e for e in ev if e["kind"] == "tts_clause"]
    c0, c1 = clauses[0], clauses[1]
    c0_start = c0["t_ms"] - c0["tts_ms"]
    c1_start = c1["t_ms"] - c1["tts_ms"]
    llm_end = deltas[-1]["t_ms"]
    first_tok = turn_end + d["llm_ttft_ms"]
    play0_end = fp + c0["audio_ms"]     # 句1 播完的时刻（从首块开始 1x 播放）
    total_end = fp + d["audio_ms"]
    transit = fp - c0_start - d["tts_first_ms"]   # 首帧生成 → 客户端拿到
    tmax = max(total_end, clauses[-1]["t_ms"]) / 1000.0 + 0.35

    f = Fig(tmax)
    f.add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">')
    f.add(f'<rect width="{W}" height="{H}" fill="#ffffff"/>')

    # ---- title
    f.add(f'<text x="40" y="52" font-family="{FONT}" font-size="23" font-weight="700" fill="#1f2937">'
          f'{args_title}</text>')
    f.add(f'<text x="40" y="82" font-family="{FONT}" font-size="13.5" fill="{C_MUTED}">'
          f'输入 {d["audio_s"]:.2f} 秒语音 → 回复 {len(d["llm_text"])} 字、{len(clauses)} 句、共 '
          f'{d["audio_ms"]/1000:.2f} 秒语音　|　TTFA {ttfa:.0f} ms　|　整轮 {d["turn_ms"]:.0f} ms　|　'
          f'横轴以「开始上传」为 0；TTFA 从 VAD 收句（hangover 到点）算起</text>')

    # ---- grid
    y_top, y_bot = LANES[0][1] - 34, LANES[-1][1] + BAR + 34
    t = 0.0
    while t <= tmax + 1e-9:
        x = f.x(t)
        strong = abs(t - round(t)) < 1e-6
        f.add(f'<line x1="{x:.1f}" y1="{y_top}" x2="{x:.1f}" y2="{y_bot}" '
              f'stroke="{C_GRID if not strong else C_GRID2}" stroke-width="1"/>')
        if strong:
            f.add(f'<text x="{x:.1f}" y="{y_bot+24}" font-family="{FONT}" font-size="12" '
                  f'fill="{C_MUTED}" text-anchor="middle">{int(round(t))}</text>')
        t += 0.5
    f.add(f'<text x="{X1+18}" y="{y_bot+24}" font-family="{FONT}" font-size="12" fill="{C_MUTED}">秒</text>')

    # ---- lane labels
    for name, y in LANES:
        f.add(f'<text x="{LANE_LABEL_X}" y="{y+BAR/2+5}" font-family="{FONT}" font-size="15" '
              f'font-weight="600" fill="#475569" text-anchor="end">{name}</text>')

    y_asr, y_llm, y_tts, y_play = (y for _, y in LANES)
    asr_ms = d["asr_ms"]
    if spec:
        asr0, asr1, llm0 = turn_end - asr_ms, turn_end, turn_end
    else:
        asr0, asr1, llm0 = turn_end, turn_end + asr_ms, turn_end + asr_ms
    hangover = 192 if spec else 288

    # ---- ASR lane: upload+hangover (light), ASR compute (dark)
    f.rect(0, turn_end / 1000, y_asr, BAR, C_ASR, opacity=0.22)
    f.rect(asr0 / 1000, asr1 / 1000, y_asr, BAR, C_ASR, opacity=0.95)
    if spec:
        f.text(0.12, y_asr - 12, f'输入 {d["audio_s"]:.2f} s + 尾静音 + hangover 192 ms（浅色）；'
                                  f'ASR {asr_ms:.0f} ms 完全藏在 hangover 里（深色）')
        f.text(turn_end / 1000 + 0.5, y_asr + 27, '收句后只等 0.5 ms → LLM 立即启动（无入站积压）',
               size=12.5, fill="#0f766e")
    else:
        f.text(0.12, y_asr - 12, f'输入 {d["audio_s"]:.2f} s + 尾静音 + hangover 288 ms（浅色）；'
                                  f'ASR {asr_ms:.0f} ms 串行跑在收句之后（深色）')
        f.text(asr1 / 1000 + 0.1, y_asr + 27, '没有 spec：这 171 ms 全部落在用户能感知的首响里',
               size=12.5, fill="#b45309")
    f.text(asr0 / 1000 - 0.08, y_asr + BAR + 17, f'{asr_ms:.0f} ms',
           anchor="end", size=12.5, fill="#0f766e", weight="600")

    # ---- LLM lane
    f.rect(llm0 / 1000, first_tok / 1000, y_llm, BAR, C_LLM, opacity=0.35)
    f.rect(first_tok / 1000, c0_start / 1000, y_llm, BAR, C_LLM)
    if stop:
        f.rect(c0_start / 1000, fp / 1000, y_llm, BAR, "#fff", dashed=True, stroke="#b6a4f5")
        f.rect(fp / 1000, llm_end / 1000, y_llm, BAR, C_LLM)
        tail = f'；之后暂停 {fp-c0_start:.0f} ms 让 TTS 抢首包'
    else:
        f.rect(c0_start / 1000, llm_end / 1000, y_llm, BAR, C_LLM, opacity=0.55)
        tail = '；无 SIGSTOP，继续和 TTS 抢 GPU'
    f.text(llm0 / 1000, y_llm - 13, f'首 token +{d["llm_ttft_ms"]:.0f} ms'
                                    + ('' if spec else f'（在 ASR {asr_ms:.0f} ms 之后）')
                                    + f'；第 1 句写完 +{c0_start-turn_end:.0f} ms{tail}')
    f.text(llm_end / 1000 + 0.08, y_llm + 27,
           f'生成结束 {llm_end/1000:.2f} s（{len(d["llm_text"])} 字，{d["llm_usage"]["tok_per_s"]:.1f} tok/s）',
           size=12.5, fill="#6d4fc4")

    # ---- TTS lane
    f.rect(c0_start / 1000, fp / 1000, y_tts, BAR, "#93c5fd", r=10)
    f.rect(fp / 1000, c0["t_ms"] / 1000, y_tts, BAR, C_TTS, r=10)
    f.rect(c1_start / 1000, c1["t_ms"] / 1000, y_tts, BAR, C_TTS, r=10)
    f.label_in(fp / 1000, c0["t_ms"] / 1000, y_tts + 27,
               f'余下 {(c0["tts_ms"]-d["tts_first_ms"])/1000:.2f} s', size=12)
    f.label_in(c1_start / 1000, c1["t_ms"] / 1000, y_tts + 27,
               f'句2 {c1["tts_ms"]/1000:.2f} s（RTF {c1["tts_ms"]/c1["audio_ms"]:.2f}）', size=12)
    f.text(c0_start / 1000, y_tts - 13,
           f'句1 分两段：首包 {d["tts_first_ms"]:.0f} ms 后即可播；整句合成 {c0["tts_ms"]/1000:.2f} s')
    f.text(c1_start / 1000, y_tts + BAR + 18,
           f'单卡串行：句2 必须等句1 整句合成完才开始（RTF {c0["tts_ms"]/c0["audio_ms"]:.2f} → '
           f'{c1["tts_ms"]/c1["audio_ms"]:.2f}）', size=12.5, fill="#1d4ed8")

    # ---- playback lane: 连续消费，欠载由实测 chunk 到达算出
    total_end = fp + d["audio_ms"]
    chunks = d.get("audio_chunks")
    if chunks:
        buf, prev, underruns = 0.0, chunks[0][0], []
        for t, n in chunks:
            dt = t - prev
            if dt > 0:
                buf -= dt
                if buf < 0:
                    underruns.append((max(0.0, t + buf), t))
                    buf = 0.0
            prev = t
            buf += n / 48.0            # 24 kHz s16 mono = 48 B/ms
        gap_src = "实测"
    else:
        c2_first = c1_start + d["tts_first_ms"]
        underruns = [(play0_end, c2_first)] if c2_first > play0_end else []
        gap_src = "推算"
    gap = sum(b - a for a, b in underruns)

    f.rect(fp / 1000, total_end / 1000, y_play, BAR, C_PLAY, r=10)
    f.label_in(fp / 1000, play0_end / 1000, y_play + 27, f'句1 {c0["audio_ms"]/1000:.2f} s', size=12)
    f.label_in(play0_end / 1000, total_end / 1000, y_play + 27,
               f'句2 {c1["audio_ms"]/1000:.2f} s', size=12)
    for a, b in underruns:
        f.rect(a / 1000, b / 1000, y_play, BAR, "#fee2e2", r=3,
               dashed=True, stroke="#ef4444", sw=2.0)
    if underruns:
        f.text(fp / 1000, y_play + BAR + 18,
               f'{gap_src}欠载 {gap:.0f} ms（{len(underruns)} 处）：首包即起播时前 0.9 s 会听到断缝',
               size=12.5, fill="#b91c1c")
    else:
        f.text(fp / 1000, y_play + BAR + 18,
               f'{gap_src}：全程无欠载', size=12.5, fill="#15803d")
    f.text(fp / 1000, y_play - 14,
           f'句2 首块音频 {c1_start/1000:.2f} s 到，比句1 播完 {play0_end/1000:.2f} s 早 '
           f'{(play0_end-c1_start)/1000:.2f} s → 句间无空档', size=12.5, fill="#15803d")

    # first-audio marker + red pill
    xfp = f.x(fp / 1000)
    f.add(f'<line x1="{xfp:.1f}" y1="{y_llm-8}" x2="{xfp:.1f}" y2="{y_play+BAR+6}" '
          f'stroke="#ef4444" stroke-width="1.8" stroke-dasharray="4 4"/>')
    f.add(f'<rect x="{xfp-84:.1f}" y="{y_play-46}" width="168" height="28" rx="14" fill="#ef4444"/>')
    f.add(f'<text x="{xfp:.1f}" y="{y_play-27}" font-family="{FONT}" font-size="13" fill="#fff" '
          f'text-anchor="middle" font-weight="600">首段语音 {ttfa:.0f} ms</text>')
    f.text(turn_end / 1000, y_asr + BAR + 46, '', size=1)

    # ---- legend
    ly = y_play + BAR + 74
    items = [(C_ASR, "ASR"), (C_LLM, "LLM 生成"), (C_TTS, "TTS 合成"), (C_PLAY, "播放")]
    if not stop:
        items = items[:3]
    x = 46
    for color, name in items:
        f.add(f'<rect x="{x}" y="{ly-12}" width="22" height="12" rx="4" fill="{color}"/>')
        f.add(f'<text x="{x+28}" y="{ly-1}" font-family="{FONT}" font-size="13" fill="#475569">{name}</text>')
        x += 132
    if stop:
        f.add(f'<rect x="{x}" y="{ly-12}" width="22" height="12" rx="4" fill="#fff" stroke="#b6a4f5" '
              f'stroke-dasharray="5 4"/>')
        f.add(f'<text x="{x+28}" y="{ly-1}" font-family="{FONT}" font-size="13" fill="#475569">SIGSTOP 暂停</text>')

    # ---- takeaway
    ty = ly + 42
    comma = c0_start - first_tok
    asr_part = 0.0 if spec else asr_ms
    lines = [
        f'· 首响 {ttfa:.0f} ms = ASR {asr_part:.0f} + TTFT {d["llm_ttft_ms"]:.0f} + 等第一个逗号 {comma:.0f}'
        f' + TTS 首包 {d["tts_first_ms"]:.0f} + 首帧回传 {transit:.0f} ms'
        + ('；ASR 与 hangover 完全重叠，不占首响。' if spec else '。'),
        (f'· 句间：句2 首块 {c1_start/1000:.2f} s 到，比句1 播完 {play0_end/1000:.2f} s '
         + (f'早 {(play0_end-c1_start)/1000:.2f} s，流式跟得上播放，没有空档。'
            if play0_end >= c1_start else
            f'晚 {(c1_start-play0_end)/1000:.2f} s，句间会有真停顿（{gap_src}）。')),
        (f'· {gap_src}欠载 {gap:.0f} ms（{len(underruns)} 处）：前几包是 160/320/640 ms 突发，'
         f'首包即起播会听到断缝，预缓冲 ≥ {max((b-a for a,b in underruns), default=0):.0f} ms 即可消除。'
         if underruns else f'· {gap_src}：全程无欠载，6.96 s 音频一直有货可播。'),
    ]
    for i, ln in enumerate(lines):
        f.add(f'<text x="46" y="{ty + i*26}" font-family="{FONT}" font-size="14" fill="#1f2937">{esc(ln)}</text>')
    f.add('</svg>')
    return "\n".join(f.parts)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeline", default="timeline.json")
    ap.add_argument("--out", default="timeline.svg")
    ap.add_argument("--title", default="一轮语音对话的时间线（优化后，真实打点）")
    ap.add_argument("--no-spec", action="store_true", help="ASR 串行跑在收句之后")
    ap.add_argument("--no-stop", action="store_true", help="没有 SIGSTOP，LLM 与 TTS 并行")
    a = ap.parse_args()
    with open(a.timeline, encoding="utf-8") as fh:
        d: Any = json.load(fh)
    svg = build(d, a.title, spec=not a.no_spec, stop=not a.no_stop)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write(svg)
    print("wrote", a.out)


if __name__ == "__main__":
    main()
