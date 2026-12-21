#!/usr/bin/env python3
"""Per-turn diagnostics for a Feishu-12 run: TTFA, stall, gaps, clauses, retries."""
import json, sys, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def main(label):
    run = ROOT / 'runs' / label
    rows = [json.loads(l) for l in (run / 'voice.jsonl').read_text().splitlines() if l.strip()]
    gw = (run / 'gw.log').read_text().splitlines() if (run / 'gw.log').exists() else []
    retries = [l for l in gw if 'gw-tts' in l and ('retry' in l or 'FAILED' in l or 'late-retry' in l)]
    print(f"=== {label} retries: {len(retries)}")
    for l in retries:
        print('  ', l)
    print(f"{'id':>3} {'ttfa':>7} {'voice':>7} {'stall':>7} {'worst':>7} {'tts1':>7} {'llmT':>6} {'c1r':>6} {'asr':>5} {'reply':>3} | gaps(ms @pkt) | clauses(tts/audio/att)")
    for r in rows:
        m = r.get('metrics') or {}
        tl = r.get('timeline') or []
        gaps = []
        pos = 0.0
        for i, (t, e, n) in enumerate(tl):
            dur = n / 48.0
            if i:
                gap = max(0.0, t - pos)
                if gap > 0.5:
                    gaps.append(f"pkt{i}={gap:.0f}")
            begin = max(t, pos) if i else t
            pos = begin + dur
        clauses = []
        for t, ev in r.get('events') or []:
            if ev.get('type') == 'tts_clause':
                clauses.append(f"{ev.get('tts_ms', 0):.0f}/{ev.get('audio_ms', 0):.0f}/{ev.get('attempts', 0)}")
        print(f"{r.get('id',''):>3} {m.get('ttfa_ms', float('nan')):7.1f} {r.get('voice_ms', 0):7.1f} "
              f"{r.get('stall_ms') or 0:7.1f} {r.get('worst_ms') or 0:7.1f} {m.get('tts_first_ms', float('nan')):7.1f} "
              f"{m.get('llm_ttft_ms', float('nan')) if m.get('llm_ttft_ms') is not None else -1:6.1f} "
              f"{m.get('first_clause_ready_ms', float('nan')):6.1f} {len(r.get('asr') or []):5d} {len(r.get('reply') or ''):3d} | "
              f"{','.join(gaps):32s} | {' '.join(clauses)}")

if __name__ == '__main__':
    for lab in sys.argv[1:]:
        main(lab)
