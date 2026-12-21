"""Offline replay of hold33F32 TTS PCM through the onset-confirm gate.

Reads only existing logs (runs/hold33F32/results.json + pcm/*.pcm); writes
nothing except stdout. Compares baseline TTS_CONFIRM_ONSET with final60's
TTS_FAST_ONSET rule on the exact recorded packets and arrival times.

Run: python3 -B final60/replay_confirm.py
"""
from __future__ import annotations

import hashlib
import json
import statistics
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "runs/hold33F32"
THRESHOLD = 0.010
PREROLL_WIN = 6          # TTS_TRIM_PREROLL_MS=30
ABORT_MS = 640.0         # TTS_RETRY_ABORT_MS
STALL_MS = 1200.0
GAP_CAP_MS = 180.0       # TTS_ROBUST_GAP_CAP_MS
WIN_MS = 5.0
SR = 24000
WIN = int(round(SR * WIN_MS / 1000.0))
WIN_BYTES = WIN * 2
CAP_WIN = int(round(GAP_CAP_MS / WIN_MS))


def simulate(pcm: bytes, packet_samples: list[int], arrivals_ms: list[float], mode: str):
    """Return (bytes_emitted, first_yield_ms, error). mode: base|first|fast."""
    pos = 0
    lead_ms = 0.0
    checked = 0
    onset_windows: list[bool] = []
    confirmed = False
    trimming = True
    pending_win: list[bytes] = []
    pending_onset: list[bytes] = []
    held_sil = bytearray()
    tail_sil_ms = 0.0
    emitted = False
    out_all = bytearray()
    first_yield_ms = None
    error = None

    for p_idx, (ps, t_ms) in enumerate(zip(packet_samples, arrivals_ms)):
        body = pcm[pos:pos + ps * 2]
        pos += ps * 2
        nwin = len(body) // WIN_BYTES
        rms = np.sqrt(np.mean(
            (np.frombuffer(body, dtype="<i2").astype(np.float32).reshape(nwin, WIN)
             * (1.0 / 32768.0)) ** 2,
            axis=1,
        ))
        out = bytearray()
        tail_aborted = False
        for wi in range(nwin):
            w = body[wi * WIN_BYTES:(wi + 1) * WIN_BYTES]
            act = bool(float(rms[wi]) > THRESHOLD)
            if not confirmed:
                checked += 1
                onset_windows.append(act)
                keep = 10 if mode == "base" else 20
                while len(onset_windows) > keep:
                    onset_windows.pop(0)
                confirmed = sum(onset_windows[-10:]) >= 4
                if mode == "first" and not confirmed and act:
                    confirmed = True
                if mode == "fast" and not confirmed and act:
                    confirmed = sum(onset_windows[-20:]) >= 2
            if trimming:
                if not act:
                    lead_ms += WIN_MS
                    pending_win.append(w)
                    if len(pending_win) > PREROLL_WIN:
                        pending_win.pop(0)
                    if lead_ms >= ABORT_MS:
                        break
                else:
                    for pw in pending_win:
                        out.extend(pw)
                    pending_win.clear()
                    out.extend(w)
                    trimming = False
            else:
                if act:
                    if held_sil:
                        out.extend(held_sil)
                        held_sil.clear()
                    out.extend(w)
                    tail_sil_ms = 0.0
                else:
                    tail_sil_ms += WIN_MS
                    if tail_sil_ms >= STALL_MS:
                        tail_aborted = True
                        break
                    if tail_sil_ms <= CAP_WIN * WIN_MS:
                        out.extend(w)
                    elif len(held_sil) < CAP_WIN * WIN_BYTES:
                        held_sil.extend(w)
        if not emitted:
            if out:
                pending_onset.append(bytes(out))
            if not confirmed:
                if tail_aborted or checked * WIN_MS >= ABORT_MS:
                    break
                continue
            emitted = True
            first_yield_ms = t_ms
            for pkt in pending_onset:
                out_all.extend(pkt)
            pending_onset.clear()
        elif out:
            first_yield_ms = t_ms if first_yield_ms is None else first_yield_ms
            out_all.extend(out)
        if tail_aborted:
            break
        if trimming and lead_ms >= ABORT_MS:
            break

    if not emitted:
        error = "no_speech_onset" if not confirmed else "other"
    return bytes(out_all), first_yield_ms, error


def main() -> int:
    res = json.loads((RUN / "results.json").read_text())
    blobs = {}
    for fn in (RUN / "pcm").iterdir():
        b = fn.read_bytes()
        blobs[hashlib.sha256(b).hexdigest()] = (fn.name, b)

    rows = []
    for r in res["rows"]:
        fn, pcm = blobs[r["sha256"]]
        b_base, t_base, e_base = simulate(pcm, r["packet_samples"], r["arrivals_ms"], "base")
        b_first, t_first, e_first = simulate(pcm, r["packet_samples"], r["arrivals_ms"], "first")
        b_fast, t_fast, e_fast = simulate(pcm, r["packet_samples"], r["arrivals_ms"], "fast")
        rows.append({
            "key": r["key"], "file": fn,
            "base": (t_base, e_base, len(b_base), b_base),
            "first": (t_first, e_first, len(b_first), b_first),
            "fast": (t_fast, e_fast, len(b_fast), b_fast),
        })

    silent = [x for x in rows if x["base"][1] is not None]
    valid = [x for x in rows if x["base"][1] is None]
    bad_bytes = [x["key"] for x in valid if x["base"][3] != x["fast"][3]]
    bad_fail = [x["key"] for x in rows if x["base"][1] != x["fast"][1]]
    false_accept = [x["key"] for x in silent if x["fast"][1] is None]
    print("rows=%d valid=%d silent=%d bytes_mismatch=%d outcome_mismatch=%d silent_false_accept=%d" % (
        len(rows), len(valid), len(silent), len(bad_bytes), len(bad_fail), len(false_accept)))
    for mode in ("first", "fast"):
        diffs = []
        affected = []
        for x in valid:
            tb = x["base"][0]
            tm = x[mode][0]
            if tb is not None and tm is not None and tb - tm > 1.0:
                diffs.append(tb - tm)
                affected.append((x["key"], tb - tm, tm, tb))
        diffs_s = sorted(diffs)
        print("%s: affected=%d/%d sum_ms=%.1f median_ms=%.1f max_ms=%.1f" % (
            mode, len(diffs), len(valid), sum(diffs),
            statistics.median(diffs) if diffs else 0.0,
            max(diffs) if diffs else 0.0))
        if mode == "fast":
            for key, d, tm, tb in sorted(affected, key=lambda z: z[1], reverse=True):
                print("  %-16s saved=%6.1f ms (fast=%.1f base=%.1f)" % (key, d, tm, tb))
    if bad_bytes or bad_fail or false_accept:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
