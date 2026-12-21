#!/usr/bin/env python3
"""Generate the TTS flow diagram.

One label + one number per node. The chain is the *code* path, not a
guessed serving topology: AR emits codes, codec turns codes into PCM.

  docs/diagrams/tts-flow.svg     rendered preview
  docs/diagrams/tts-flow.drawio  editable (draw.io / diagrams.net)
"""

import pathlib
import xml.sax.saxutils as sx

OUT = pathlib.Path(__file__).resolve().parents[3] / "docs" / "diagrams"

W, H = 1220, 380
BW, BH, GAP, X0, Y0 = 150, 84, 20, 40, 78

BLUE = ("#dae8fc", "#6c8ebf")
ORANGE = ("#ffe6cc", "#d79b00")
RED = ("#f8cecc", "#b85450")
GREEN = ("#d5e8d4", "#82b366")

NODES = [
    ("网关", "分句", ORANGE, False),
    ("frontend", "7 ms", BLUE, False),
    ("prefill", "27 ms", BLUE, False),
    ("AR 循环", "36 ms/帧", BLUE, False),
    ("codec · 准备", "1000 ms", RED, True),
    ("codec · 卷积", "400 ms", BLUE, False),
    ("PCM", "24 kHz", GREEN, False),
]

BAR = [("前级 400", 400, ORANGE), ("", 27, BLUE),
       ("AR 8 帧 288", 288, BLUE), ("codec 1000", 1000, RED)]

ROW_W = len(NODES) * BW + (len(NODES) - 1) * GAP

CAPTION = "codec 的输入是 codes[16, N]，N = 一次攒批的帧数：现在 N=8（首包只等到 640 ms 音频），改成 N=1 就是逐帧流式。"

FONT = "-apple-system,'PingFang SC','Hiragino Sans GB',sans-serif"


def esc(t):
    return sx.escape(t, {'"': "&quot;"})


def geom(i):
    return X0 + i * (BW + GAP), Y0


def svg():
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
           f'viewBox="0 0 {W} {H}" font-family="{FONT}">',
           f'<rect width="{W}" height="{H}" fill="#fff"/>',
           f'<text x="{X0}" y="44" font-size="17" font-weight="600" fill="#111">'
           f'Qwen3-TTS 首包链路</text>',
           f'<text x="{X0}" y="63" font-size="12" fill="#777">'
           f'一句话 40 帧 = 3.2 s 音频 · 红框是优化目标</text>']

    for i, (title, metric, (fill, stroke), emph) in enumerate(NODES):
        x, y = geom(i)
        out.append(f'<rect x="{x}" y="{y}" width="{BW}" height="{BH}" rx="7" '
                   f'fill="{fill}" stroke="{stroke}" stroke-width="{2 if emph else 1.2}"/>')
        out.append(f'<text x="{x + BW / 2}" y="{y + 36}" text-anchor="middle" font-size="14" '
                   f'font-weight="{600 if emph else 500}" fill="#1a1a1a">{esc(title)}</text>')
        mcol = "#b85450" if emph else "#666666"
        out.append(f'<text x="{x + BW / 2}" y="{y + 58}" text-anchor="middle" font-size="12" '
                   f'fill="{mcol}" font-weight="{600 if emph else 400}">{esc(metric)}</text>')
        if i:
            px, _ = geom(i - 1)
            out.append(f'<line x1="{px + BW + 1}" y1="{y + BH / 2}" x2="{x - 7}" '
                       f'y2="{y + BH / 2}" stroke="#4a5568" stroke-width="1.4"/>')
            out.append(f'<path d="M{x - 8},{y + BH / 2 - 4} L{x - 1},{y + BH / 2} '
                       f'L{x - 8},{y + BH / 2 + 4} Z" fill="#4a5568"/>')

    out.append(f'<text x="{X0}" y="{Y0 + BH + 34}" font-size="12" fill="#555">'
               f'{esc(CAPTION)}</text>')

    # ---- stacked bar
    by, bh = 216, 44
    total = sum(ms for _, ms, _ in BAR)
    scale = ROW_W / total
    out.append(f'<text x="{X0}" y="{by - 12}" font-size="13" font-weight="600" fill="#111">'
               f'首包 ≈{total} ms 的构成</text>')

    x = X0
    for label, ms, (fill, stroke) in BAR:
        w = ms * scale
        out.append(f'<rect x="{x:.1f}" y="{by}" width="{w:.1f}" height="{bh}" fill="{fill}" '
                   f'stroke="{stroke}" stroke-width="1"/>')
        if label and w > 90:
            out.append(f'<text x="{x + w / 2:.1f}" y="{by + bh / 2 + 5}" text-anchor="middle" '
                       f'font-size="12" fill="#1a1a1a">{esc(label)}</text>')
        elif ms < 100:
            out.append(f'<text x="{x + w / 2:.1f}" y="{by + bh + 16}" text-anchor="middle" '
                       f'font-size="11" fill="#666">{ms}</text>')
            out.append(f'<line x1="{x + w / 2:.1f}" y1="{by + bh}" x2="{x + w / 2:.1f}" '
                       f'y2="{by + bh + 8}" stroke="#999" stroke-dasharray="2 2"/>')
        x += w

    ty = by + bh + 62
    out.append(f'<text x="{X0}" y="{ty}" font-size="13" fill="#1a1a1a">'
               f'#1 codec 接 ExecutionSession，捕获一次后只 replay '
               f'<tspan fill="#b85450" font-weight="600">−900</tspan>'
               f'　#2 攒批 8 → 1 帧 <tspan fill="#b85450" font-weight="600">−200</tspan>'
               f'　fp16 <tspan fill="#b85450" font-weight="600">−86</tspan></text>')
    out.append(f'<text x="{X0}" y="{ty + 26}" font-size="13" fill="#1a1a1a">'
               f'首包 1742 → <tspan font-weight="600">550 ms</tspan>　'
               f'TTFA 1978 → <tspan font-weight="600">786 ms</tspan></text>')
    out.append('</svg>')
    return "\n".join(out)


def drawio():
    cells, nid = [], [2]

    def nxt():
        nid[0] += 1
        return f"c{nid[0]}"

    def label(v, x, y, w, h, style):
        i = nxt()
        cells.append(f'<mxCell id="{i}" value="{esc(v)}" style="{style}" vertex="1" parent="1">'
                     f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        return i

    ids = []
    for idx, (title, metric, (fill, stroke), emph) in enumerate(NODES):
        x, y = geom(idx)
        st = (f"rounded=1;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={stroke};"
              f"strokeWidth={2 if emph else 1};fontSize=13;")
        val = (f"<b>{title}</b><br><font color=\"{'#B85450' if emph else '#666666'}\">"
               f"{metric}</font>")
        ids.append(label(val, x, y, BW, BH, st))

    for a, b in zip(ids, ids[1:]):
        i = nxt()
        cells.append(f'<mxCell id="{i}" style="edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;'
                     f'strokeColor=#4A5568;endArrow=block;" edge="1" parent="1" source="{a}" '
                     f'target="{b}"><mxGeometry relative="1" as="geometry"/></mxCell>')

    label(CAPTION, X0, 176, ROW_W, 30,
          "text;html=1;align=left;verticalAlign=middle;fontSize=12;fontColor=#555555;")
    label("首包 ≈1715：前级 400 · prefill 27 · AR 8 帧 288 · "
          "codec 准备 1000（57%）", X0, 216, ROW_W, 44,
          "text;html=1;align=left;verticalAlign=middle;fontSize=13;")
    label("首包 1742 → <b>550 ms</b>，TTFA 1978 → <b>786 ms</b>", X0, 300, ROW_W, 40,
          "rounded=0;whiteSpace=wrap;html=1;fillColor=#FFF2CC;strokeColor=#D6B656;"
          "align=left;verticalAlign=middle;fontSize=13;spacingLeft=10;")

    return ('<mxfile host="app.diagrams.net" modified="2026-12-10T00:00:00.000Z" agent="apxinf" '
            'version="24.0.0">\n'
            '  <diagram id="tts-flow" name="TTS 首包链路">\n'
            '    <mxGraphModel dx="1200" dy="800" grid="1" gridSize="10" guides="1" tooltips="1" '
            'connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="1180" '
            'pageHeight="420" math="0" shadow="0">\n'
            '      <root>\n        <mxCell id="0"/>\n        <mxCell id="1" parent="0"/>\n'
            + "\n".join("        " + c for c in cells) +
            '\n      </root>\n    </mxGraphModel>\n  </diagram>\n</mxfile>\n')


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "tts-flow.svg").write_text(svg(), encoding="utf-8")
    (OUT / "tts-flow.drawio").write_text(drawio(), encoding="utf-8")
    print("wrote", OUT / "tts-flow.svg")
    print("wrote", OUT / "tts-flow.drawio")
