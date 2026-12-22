#!/usr/bin/env python3
"""Analyze Feishu 12-turn runs: 8 main-table metrics + per-turn & WAV diagnostics."""
import json
import os
import re
import sys
import unicodedata
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
TAILS = [340, 190, 190, 230, 100, 180, 270, 320, 150, 250, 180, 510]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").casefold()
    return re.sub(r"[\s\W_]+", "", s)


def cjk_len(s: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", s or ""))


def analyze_run(label: str):
    rdir = ROOT / "runs" / label
    rows = [json.loads(l) for l in (rdir / "voice.jsonl").read_text().splitlines() if l.strip()]
    assert len(rows) == 12, f"{label}: expected 12 rows, got {len(rows)}"
    ttfas, totals, stalls, worsts, asr_ms, llm_ttft, rlens, rcjks = [], [], [], [], [], [], [], []
    guards, sils, clips, jumps, zero_jumps = [], [], [], [], []
    kv_hits = 0
    asr_ok = 0
    splits = 0
    errors = 0
    compromised = 0
    barges = 0
    multi_ep = 0

    print(f"\n==================== {label} ====================")
    print("turn |   TTFA | voice | ep_est | asr_ms | llm_tt | kv | spec_ld | tts_1st | prebuf | lead | stall | guard | sil | max_jmp | z_jmp | reply")
    for i, r in enumerate(rows):
        m = r.get("metrics") or {}
        tail = TAILS[i]
        ttfa = r["voice_ms"] + tail
        total_s = (r["timeline"][-1][0] + tail) / 1000.0
        stall = float(r.get("stall_ms") or 0.0)
        worst = float(r.get("worst_ms") or 0.0)
        guard = float(m.get("underrun_guard_ms") or 0.0)
        sil = int(r.get("silence_ms") or 0)
        a_ms = float(m.get("asr_ms") or 0.0)
        l_ms = float(m.get("llm_ttft_ms") or 0.0)
        lu = m.get("llm_usage") or {}
        kv = bool(lu.get("kv_hit"))
        if i > 0 and kv:
            kv_hits += 1
        ep_est = (r["pcm_ms"] + tail) - float(m.get("ttfa_ms") or 0.0)
        asr_list = r.get("asr") or []
        if len(asr_list) != 1:
            splits += 1
        if norm("".join(asr_list)) == norm(r.get("ref") or ""):
            asr_ok += 1
        if r.get("error"):
            errors += 1
        if r.get("compromised"):
            compromised += 1
        if r.get("barge"):
            barges += 1
        if r.get("multi_epoch"):
            multi_ep += 1

        # WAV boundary sample jump audit
        wav_path = rdir / f"turns12_q{i:02d}.wav"
        max_j = 0
        max_zj = 0
        clip = float(r.get("clip") or 0.0)
        if wav_path.exists():
            with wave.open(str(wav_path), "rb") as wf:
                x = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2")
            pos = 0
            tl = r.get("timeline") or []
            for pi, (_t, _ep, nb) in enumerate(tl):
                ns = nb // 2
                prev_nb = tl[pi - 1][2] if pi > 0 else 0
                if 0 < pos < len(x):
                    j = abs(int(x[pos]) - int(x[pos - 1]))
                    if j > max_j:
                        max_j = j
                    if nb in (960, 2880, 4320) or prev_nb in (960, 2880, 4320):
                        if j > max_zj:
                            max_zj = j
                pos += ns
        ttfas.append(ttfa)
        totals.append(total_s)
        stalls.append(stall)
        worsts.append(worst)
        guards.append(guard)
        sils.append(sil)
        asr_ms.append(a_ms)
        llm_ttft.append(l_ms)
        rlens.append(len(norm(r.get("reply") or "")))
        rcjks.append(cjk_len(r.get("reply") or ""))
        clips.append(clip)
        jumps.append(max_j)
        zero_jumps.append(max_zj)
        print(
            f"{r['id']:4s} | {ttfa:6.1f} | {r['voice_ms']:5.1f} | {ep_est:6.1f} | {a_ms:6.1f} | {l_ms:6.1f} | "
            f"{'Y' if kv else 'N':2s} | {float(m.get('spec_lead_ms') or 0):7.1f} | {float(m.get('tts_first_ms') or 0):7.1f} | "
            f"{float(m.get('tts_prebuffer_ms') or 0):6.1f} | {float(r.get('lead_ms') or 0):4.0f} | {stall:5.1f} | "
            f"{guard:5.0f} | {sil:3d} | {max_j:7d} | {max_zj:5d} | {(r.get('reply') or '')[:18]}"
        )

    # Min MemAvailable during voice12.py
    mem_voice = []
    mem_all = []
    mem_path = rdir / "memory.tsv"
    if mem_path.exists():
        for line in mem_path.read_text().splitlines()[1:]:
            parts = line.split("\t")
            if len(parts) >= 4:
                mib = int(parts[1]) / 1024.0
                mem_all.append(mib)
                if parts[3] == "voice12.py":
                    mem_voice.append(mib)
    # Native TTS completion from tts.log
    tts_log = (rdir / "tts.log").read_text(errors="ignore") if (rdir / "tts.log").exists() else ""
    tts_ok = len(re.findall(r"complete=True", tts_log))
    tts_no = len(re.findall(r"complete=False", tts_log))
    tts_stops = len(re.findall(r"gateway stop=", tts_log))
    print("-" * 135)
    print(f"TTFA (conv)    : {sum(ttfas)/12:.1f} / {max(ttfas):.1f} ms  (voice_ms mean={sum(r['voice_ms'] for r in rows)/12:.1f} ms)")
    print(f"Playout stall  : {sum(stalls)/12000:.3f} / {max(worsts)/1000:.3f} s  ({sum(1 for s in stalls if s>0)}/12 turns)")
    print(f"Underrun guard : total={sum(guards):.0f} ms  ({sum(1 for g in guards if g>0)}/12 turns)  | max WAV sil={max(sils)} ms")
    print(f"Total synth    : {sum(totals)/12:.2f} s  | Reply len={sum(rlens)/12:.1f} ({sum(rcjks)/12:.1f} CJK)")
    print(f"ASR mean       : {sum(asr_ms)/12:.1f} ms  | LLM TTFT mean={sum(llm_ttft)/12:.1f} ms (kv_hit={kv_hits}/11)")
    if mem_voice:
        print(f"MemAvail voice : {min(mem_voice)/1024:.2f} GiB ({min(mem_voice):.0f} MiB)  | full-run min={min(mem_all):.0f} MiB")
    print(f"Functional     : err={errors} comp={compromised} barge={barges} multi_ep={multi_ep} asr_ok={asr_ok}/12 splits={splits} clip_max={max(clips):.6f}")
    print(f"Native TTS     : complete=True={tts_ok} complete=False={tts_no} stops={tts_stops} | max_pkt_jmp={max(jumps)} max_pad_jmp={max(zero_jumps)} int16")
    print(f"q10 reply      : {rows[10]['reply']!r}")
    print(f"q06 reply      : {rows[6]['reply']!r}")


if __name__ == "__main__":
    for lbl in sys.argv[1:]:
        analyze_run(lbl)
