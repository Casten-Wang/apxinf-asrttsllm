#!/usr/bin/env python3
"""Generate NX voice-pipeline timeline SVG/HTML figures from NX-measured cell JSON.

Data source: /tmp/ab3/timeline_extract.json (extracted from NX run
20261217T064500Z_ab3 warm rows, cells default_p1_AB_B_i1 / default_p1_AB_A_i0).
Outputs: docs/assets/nx_timeline_optimized.html / .png, nx_timeline_baseline.html / .png
"""
import json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = json.load(open(os.environ.get("NX_TIMELINE_JSON", "/tmp/ab3/timeline_extract.json")))

COL = {
    "asr": "#2bb3a3",
    "llm": "#8b5cf6",
    "llm2": "#a78bfa",
    "tts": "#3b82f6",
    "tts2": "#60a5fa",
    "pre": "#bfdbfe",
    "text_fill": "#eff6ff",
    "text_stroke": "#93c5fd",
    "text_col": "#1e3a8a",
    "play": "#22c55e",
    "pause_fill": "#f6f4fd",
    "pause_stroke": "#b9aee6",
    "grid": "#eceff4",
    "grid2": "#dfe4ec",
    "text": "#1f2937",
    "sub": "#5b6472",
    "red": "#e11d48",
}

W, H = 1400, 790
PX0, PX1 = 118, 1340          # plot x range
ROW = {"asr": 172, "llm": 262, "tts": 362, "text": 456, "play": 552}
BAR_H = {"asr": 30, "llm": 30, "tts": 36, "text": 34, "play": 36}
Y_TOP, Y_BOT = 112, 626


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def est_w(s, size):
    w = 0.0
    for ch in s:
        w += size if ord(ch) > 0x2E80 else 0.56 * size
    return w


def svg_text(x, y, s, size=13, fill=None, weight=400, anchor="start", cls=""):
    fill = fill or COL["text"]
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
            f'font-weight="{weight}" text-anchor="{anchor}" class="{cls}">{esc(s)}</text>')


def wrap_text(s, max_w, size):
    """Wrap to max 2 lines at punctuation / any char if needed."""
    if est_w(s, size) <= max_w:
        return [s]
    # split at punctuation into pieces
    pieces, cur = [], ""
    for ch in s:
        cur += ch
        if ch in "，。；！？":
            pieces.append(cur)
            cur = ""
    if cur:
        pieces.append(cur)
    lines, line = [], ""
    for p in pieces:
        if line and est_w(line + p, size) > max_w:
            lines.append(line)
            line = p
        else:
            line += p
    if line:
        lines.append(line)
    if len(lines) == 1:
        return lines
    # try 2 lines; split longest piece by chars if still too wide
    out = []
    for ln in lines:
        if est_w(ln, size) <= max_w:
            out.append(ln)
        else:
            half = max(1, len(ln) // 2)
            out.append(ln[:half])
            out.append(ln[half:])
    return out[:3]


def build(variant):
    x = DATA[variant]
    opt = variant == "B"
    xmax = 10.5 if opt else 12.2
    sx = (PX1 - PX0) / xmax

    def X(ms):
        return PX0 + ms / 1000.0 * sx

    parts = []
    parts.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">')
    parts.append(f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>')
    parts.append(f'<rect x="18" y="16" width="{W-36}" height="{H-32}" rx="16" fill="#ffffff" stroke="#e3e7ee" stroke-width="1.5"/>')

    # title / subtitle
    if opt:
        title = "一轮语音对话的时间线（NX 优化后，第 2 轮）"
        sub = "输入 1.08 秒语音 “今天天气怎么样？” → 回复 6 句（28 token / 45 音频块）、共 9.76 秒语音（Orin NX 16GB，2026-12-17 实测）"
    else:
        title = "一轮语音对话的时间线（NX 基线，第 2 轮）"
        sub = "输入 1.08 秒语音 “今天天气怎么样？” → 回复 3 句（28 token / 18 音频块）、共 10.32 秒语音（Orin NX 16GB，2026-12-17 实测）"
    parts.append(svg_text(46, 58, title, size=24, weight=700))
    parts.append(svg_text(46, 84, sub, size=14, fill=COL["sub"]))

    # grid
    for sec in range(0, int(xmax) + 1):
        gx = X(sec * 1000)
        major = sec % 2 == 0
        parts.append(f'<line x1="{gx:.1f}" y1="{Y_TOP}" x2="{gx:.1f}" y2="{Y_BOT}" '
                     f'stroke="{COL["grid2"] if major else COL["grid"]}" stroke-width="{1.2 if major else 1}"/>')
    parts.append(f'<line x1="{PX0}" y1="{Y_BOT}" x2="{PX1}" y2="{Y_BOT}" stroke="#cfd6e0" stroke-width="1"/>')
    for sec in range(0, int(xmax) + 1, 2):
        gx = X(sec * 1000)
        parts.append(svg_text(gx, Y_BOT + 22, str(sec), size=12, fill=COL["sub"], anchor="middle"))
    parts.append(svg_text(PX1, Y_BOT + 22, "秒", size=12, fill=COL["sub"], anchor="end"))

    # lane labels
    for key, label in [("asr", "ASR"), ("llm", "LLM"), ("tts", "TTS"), ("text", "文本"), ("play", "播放")]:
        parts.append(svg_text(PX0 - 22, ROW[key] + 6, label, size=17, weight=700, anchor="end"))

    clauses = x["tts_clauses"]
    tl = x["pcm_chunk_timeline"]

    # ---------- ASR ----------
    y = ROW["asr"]
    h = BAR_H["asr"]
    asr_end = x["ttfb_text_ms"]
    parts.append(f'<rect x="{X(0):.1f}" y="{y - h/2:.1f}" width="{max(10, X(asr_end) - X(0)):.1f}" height="{h}" rx="7" fill="{COL["asr"]}"/>')
    if opt:
        asr_lab = (f"ASR 文本到达 {asr_end/1000:.2f} s（识别 {x['asr_ms']:.1f} ms、等待 {x['asr_wait_ms']:.1f} ms；"
                   f"VAD 静音 12 帧≈192 ms 确认，第 2 帧启动识别、第 8 帧影子启动 LLM）")
    else:
        asr_lab = (f"ASR 文本到达 {asr_end/1000:.2f} s（识别 {x['asr_ms']:.1f} ms、等待 {x['asr_wait_ms']:.1f} ms；"
                   f"VAD 静音 12 帧≈192 ms 确认，第 2 帧启动识别）")
    parts.append(svg_text(X(asr_end) + 14, y + 5, asr_lab, size=12.5, fill="#1f7f75"))

    # ---------- LLM (token blocks) ----------
    y = ROW["llm"]
    h = BAR_H["llm"]
    deltas = x["llm_delta_times_rel_ms"]
    ntok = len(deltas)
    if opt:
        groups = []
        for t in deltas:
            if not groups or t - groups[-1][-1] > 300:
                groups.append([t])
            else:
                groups[-1].append(t)
        counts = [len(g) for g in groups]
        # token blocks: each token gets equal share of its group's [first,last] span
        gi = 0
        for g in groups:
            n = len(g)
            ga, gb = g[0], g[-1] + 4.0
            span = gb - ga
            bw = span / n
            for k in range(n):
                a = ga + k * bw
                b = a + bw
                bx = X(a) + 0.6
                wd = max(1.8, X(b) - X(a) - 1.2)
                parts.append(f'<rect x="{bx:.1f}" y="{y - h/2:.1f}" width="{wd:.1f}" height="{h}" rx="2" '
                             f'fill="{COL["llm"] if (gi + k) % 2 == 0 else COL["llm2"]}"/>')
            gi += 1
        # pause boxes between groups and to t_final
        pause_total = 0.0
        for i, g in enumerate(groups):
            a = g[-1] + 4.0
            b = groups[i + 1][0] if i + 1 < len(groups) else x["t_final_rel"]
            pause_total += (groups[i + 1][0] - g[-1]) if i + 1 < len(groups) else (x["t_final_rel"] - g[-1])
            if b - a > 80:
                parts.append(f'<rect x="{X(a):.1f}" y="{y - h/2:.1f}" width="{X(b) - X(a):.1f}" height="{h}" rx="7" '
                             f'fill="{COL["pause_fill"]}" stroke="{COL["pause_stroke"]}" stroke-width="1.3" stroke-dasharray="5 4"/>')
                parts.append(svg_text((X(a) + X(b)) / 2, y + 4.5, "暂停", size=11.5, fill="#7c6bb8", anchor="middle"))
        llm_ann = (f"LLM 逐 token {ntok} 块（{'/'.join(str(c) for c in counts)}）：首 token {x['ttfb_llm_delta_ms']/1000:.3f} s"
                   f"（启动后 {x['llm_ttft_ms']/1000:.3f} s），每句写完即暂停")
        llm_right = f"暂停至 {x['t_final_rel']/1000:.2f} s（共 {pause_total/1000:.2f} s）"
    else:
        a0 = deltas[0] - 2.0
        a1 = deltas[-1] + 6.0
        bw = (a1 - a0) / ntok
        for k in range(ntok):
            a = a0 + k * bw
            b = a + bw
            parts.append(f'<rect x="{X(a) + 0.5:.1f}" y="{y - h/2:.1f}" width="{max(1.8, X(b) - X(a) - 1.0):.1f}" '
                         f'height="{h}" rx="2" fill="{COL["llm"] if k % 2 == 0 else COL["llm2"]}"/>')
        llm_ann = (f"LLM 逐 token {ntok} 块：首 token {x['ttfb_llm_delta_ms']/1000:.3f} s"
                   f"（启动后 {x['llm_ttft_ms']/1000:.3f} s），生成与句1 合成并行")
        llm_right = f"最后 token {deltas[-1]/1000:.2f} s"
    parts.append(svg_text(X(0) - 2, y - h/2 - 12, llm_ann, size=12.5, fill="#6d4fd0"))
    parts.append(svg_text(X(x["t_final_rel"]) + 12, y + 5, llm_right, size=12, fill="#6d4fd0"))

    # ---------- TTS (streaming chunk blocks) ----------
    y = ROW["tts"]
    h = BAR_H["tts"]
    tts_total = sum(c["tts_ms"] for c in clauses)
    # assign chunks to clauses by arrival within [start-1, end+2]
    clause_chunks = [[] for _ in clauses]
    for ch in tl:
        t = ch["rel_ms"]
        placed = False
        for i, c in enumerate(clauses):
            s, e = c["rel_ms"] - c["tts_ms"], c["rel_ms"]
            if s - 1 <= t <= e + 2:
                clause_chunks[i].append(ch)
                placed = True
                break
        if not placed:
            # fallback: nearest clause end
            i = min(range(len(clauses)), key=lambda j: abs(t - clauses[j]["rel_ms"]))
            clause_chunks[i].append(ch)
    chunk_counts = [len(cc) for cc in clause_chunks]
    gci = 0
    for i, c in enumerate(clauses):
        cs, ce = c["rel_ms"] - c["tts_ms"], c["rel_ms"]
        cc = clause_chunks[i]
        if cc:
            first_arr = cc[0]["rel_ms"]
            if first_arr - cs > 8:
                parts.append(f'<rect x="{X(cs) + 0.8:.1f}" y="{y - h/2:.1f}" width="{max(1.5, X(first_arr) - X(cs) - 1.6):.1f}" '
                             f'height="{h}" rx="3" fill="{COL["pre"]}"/>')
            for j, ch in enumerate(cc):
                a = ch["rel_ms"]
                b = cc[j + 1]["rel_ms"] if j + 1 < len(cc) else ce
                bx = X(a) + 0.7
                wd = max(1.8, X(b) - X(a) - 1.4)
                parts.append(f'<rect x="{bx:.1f}" y="{y - h/2:.1f}" width="{wd:.1f}" height="{h}" rx="3" '
                             f'fill="{COL["tts"] if gci % 2 == 0 else COL["tts2"]}"/>')
                gci += 1
    if opt:
        tts_ann = (f"TTS 流式 {x['pcm_chunks']} 块（首块 2 帧=160 ms，后续 3 帧=240 ms）；"
                   f"{len(clauses)} 句合计合成 {tts_total/1000:.2f} s（每句合成时 LLM 暂停）")
    else:
        tts_ann = (f"TTS 流式 {x['pcm_chunks']} 块（窗口 1/2/4/8/16 帧，最大 1.28 s/块）；"
                   f"{len(clauses)} 句合计合成 {tts_total/1000:.2f} s（与 LLM 争 GPU）")
    parts.append(svg_text(X(0) - 2, y - h/2 - 12, tts_ann, size=12.5, fill="#2f66cf"))

    # ---------- Playback simulation (per clause) ----------
    # clause playback wall spans (for text lane)
    clause_play_spans = []
    cur = None
    for i, cc in enumerate(clause_chunks):
        if not cc:
            clause_play_spans.append((None, None))
            continue
        start = cc[0]["rel_ms"] if cur is None else max(cc[0]["rel_ms"], cur)
        if cur is None:
            cur = start
        for ch in cc:
            a, d = ch["rel_ms"], ch["audio_ms"]
            if a > cur + 1e-6:
                cur = a
            cur += d
        clause_play_spans.append((start, cur))

    # ---------- 文本 lane ----------
    y = ROW["text"]
    h = BAR_H["text"]
    circled = "①②③④⑤⑥⑦⑧⑨"
    for i, c in enumerate(clauses):
        s, e = clause_play_spans[i]
        if s is None:
            continue
        bx, bw = X(s) + 0.5, X(e) - X(s) - 1.0
        parts.append(f'<rect x="{bx:.1f}" y="{y - h/2:.1f}" width="{bw:.1f}" height="{h}" rx="7" '
                     f'fill="{COL["text_fill"]}" stroke="{COL["text_stroke"]}" stroke-width="1.1"/>')
        label = f"{circled[i]} {c['text']}"
        size = 12
        lines = wrap_text(label, bw - 12, size)
        if len(lines) == 1:
            parts.append(svg_text(bx + bw / 2, y + 4.5, lines[0], size=size, fill=COL["text_col"], anchor="middle"))
        else:
            size = 10.5
            lines = wrap_text(label, bw - 8, size)
            y0 = y - (len(lines) - 1) * 6.0 + 3.5
            for li, ln in enumerate(lines):
                parts.append(svg_text(bx + bw / 2, y0 + li * 12.5, ln, size=size, fill=COL["text_col"], anchor="middle"))

    # ---------- Playback lane ----------
    y = ROW["play"]
    h = BAR_H["play"]
    # continuous segments from chunk timeline (for baseline gaps)
    segs, stalls = [], []
    cur = None
    seg_start = None
    for ch in tl:
        a, d = ch["rel_ms"], ch["audio_ms"]
        if cur is None:
            cur, seg_start = a, a
        elif a > cur + 1e-6:
            stalls.append((cur, a - cur))
            segs.append((seg_start, cur))
            cur = a
            seg_start = a
        cur += d
    segs.append((seg_start, cur))
    if opt:
        acc = tl[0]["rel_ms"]
        for i, c in enumerate(clauses):
            e = acc + c["audio_ms"]
            bx, bw = X(acc), X(e) - X(acc)
            parts.append(f'<rect x="{bx:.1f}" y="{y - h/2:.1f}" width="{bw:.1f}" height="{h}" rx="8" fill="{COL["play"]}"/>')
            parts.append(svg_text(bx + bw / 2, y + 5, f"句{i+1} {c['audio_ms']/1000:.2f}s", size=12.5, fill="#ffffff", weight=700, anchor="middle"))
            acc = e
        tx = X(tl[0]["rel_ms"])
        parts.append(f'<line x1="{tx:.1f}" y1="{ROW["tts"] + BAR_H["tts"]/2 + 4:.1f}" x2="{tx:.1f}" y2="{y + h/2 + 4:.1f}" '
                     f'stroke="{COL["red"]}" stroke-width="1.8" stroke-dasharray="5 4"/>')
        pill_w = 208
        parts.append(f'<rect x="{tx + 10:.1f}" y="{y - h/2 - 36:.1f}" width="{pill_w}" height="26" rx="13" fill="{COL["red"]}"/>')
        parts.append(svg_text(tx + 10 + pill_w / 2, y - h/2 - 18.5,
                              f"首段语音 {x['client_ttfa_ms']/1000:.2f} s（网关 {x['ttfa_ms']/1000:.2f} s）",
                              size=12, fill="#ffffff", weight=700, anchor="middle"))
        note = "0 处停顿：6 句音频首尾相接；合成领先播放 2.0 s"
    else:
        for (s, e) in segs:
            bx, bw = X(s) + 0.5, X(e) - X(s) - 1.0
            parts.append(f'<rect x="{bx:.1f}" y="{y - h/2:.1f}" width="{bw:.1f}" height="{h}" rx="8" fill="{COL["play"]}"/>')
            if bw > 80:
                parts.append(svg_text(bx + bw / 2, y + 5, f"{bw/sx:.2f}s", size=12, fill="#ffffff", weight=700, anchor="middle"))
        for (a, d) in stalls:
            if d >= 20:
                parts.append(f'<line x1="{X(a):.1f}" y1="{y - h/2 - 4:.1f}" x2="{X(a):.1f}" y2="{y + h/2 + 4:.1f}" stroke="#ef4444" stroke-width="2"/>')
        k = 0
        for (a, d) in stalls:
            if d >= 20:
                ly2 = y + h/2 + (16 if k % 2 == 0 else 31)
                parts.append(svg_text(X(a) + 4, ly2, f"停顿 {d/1000:.2f} s", size=11, fill="#dc2626", weight=700))
                k += 1
        tx = X(tl[0]["rel_ms"])
        parts.append(f'<line x1="{tx:.1f}" y1="{ROW["tts"] + BAR_H["tts"]/2 + 4:.1f}" x2="{tx:.1f}" y2="{y + h/2 + 4:.1f}" '
                     f'stroke="{COL["red"]}" stroke-width="1.8" stroke-dasharray="5 4"/>')
        pill_w = 152
        parts.append(f'<rect x="{tx + 10:.1f}" y="{y - h/2 - 36:.1f}" width="{pill_w}" height="26" rx="13" fill="{COL["red"]}"/>')
        parts.append(svg_text(tx + 10 + pill_w / 2, y - h/2 - 18.5,
                              f"首段语音 {x['client_ttfa_ms']/1000:.2f} s", size=12, fill="#ffffff", weight=700, anchor="middle"))
        note = (f"3 处可闻停顿（0.16 / 0.33 / 0.32 s），累计欠载 {x['total_underrun_ms']/1000:.2f} s；"
                f"播放拖到 {x['playback_end_rel_ms']/1000:.2f} s")

    # ---------- legend ----------
    ly = 682
    items = [("asr", "ASR", COL["asr"]), ("llm", "LLM 生成（逐 token）", COL["llm"]),
             ("tts", "TTS 合成（流式块）", COL["tts"]), ("play", "播放", COL["play"])]
    lx = 60
    for key, lab, col in items:
        parts.append(f'<rect x="{lx}" y="{ly - 11}" width="22" height="14" rx="4" fill="{col}"/>')
        parts.append(svg_text(lx + 30, ly + 1, lab, size=13, fill=COL["sub"]))
        lx += 30 + est_w(lab, 13) + 34
    if opt:
        parts.append(f'<rect x="{lx:.0f}" y="{ly - 11}" width="22" height="14" rx="4" fill="{COL["pause_fill"]}" '
                     f'stroke="{COL["pause_stroke"]}" stroke-dasharray="4 3"/>')
        parts.append(svg_text(lx + 30, ly + 1, "LLM 暂停（SIGSTOP）", size=13, fill=COL["sub"]))

    # note + footnote (own lines)
    parts.append(svg_text(60, 718, note, size=13, fill="#374151", weight=600))
    parts.append(svg_text(60, 748,
                          "数据来源：Orin NX 16GB 实测（2026-12-17，P1 投机轮 AB 三轮 warm 第 2 轮；网关/探针时间戳对齐语音结束时刻）",
                          size=11, fill="#8a93a2"))

    parts.append("</svg>")
    return "".join(parts)


def wrap_html(svg):
    return ("<!doctype html><html><head><meta charset='utf-8'><style>"
            "html,body{margin:0;padding:0;background:#fff;font-family:'PingFang SC','Hiragino Sans GB','Heiti SC',sans-serif;}"
            "svg text{font-family:'PingFang SC','Hiragino Sans GB','Heiti SC',sans-serif;}"
            "</style></head><body>" + svg + "</body></html>")


def render(name):
    html_path = os.path.join(HERE, f"{name}.html")
    png_path = os.path.join(HERE, f"{name}.png")
    svg = build("B" if "optimized" in name else "A")
    open(html_path, "w").write(wrap_html(svg))
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    cmd = [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
           f"--window-size={W},{H}", "--force-device-scale-factor=2",
           f"--screenshot={png_path}", f"file://{html_path}"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if r.returncode != 0 or not os.path.exists(png_path):
        print(r.stderr[-800:], file=sys.stderr)
        raise SystemExit(1)
    print("wrote", png_path, os.path.getsize(png_path))


if __name__ == "__main__":
    render("nx_timeline_optimized")
    render("nx_timeline_baseline")
