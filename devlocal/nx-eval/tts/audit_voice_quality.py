#!/usr/bin/env python3
"""Pure NumPy + stdlib acoustic continuity & quality auditor for 24 kHz mono WAVs.

Measures per-island (voiced speech segments separated by >=80ms silence):
  - F0 median / P10 / P90 / min / max (autocorrelation on 50-480 Hz)
  - Inter-island |ΔF0| jump (max and mean)
  - Spectral centroid (Hz) & high-freq ratio (>3.5 kHz)
  - Clipping count (|sample| >= 32767)
  - Zero-pad boundary step jump (max |Δs| across >=1ms zero runs)
  - Overall duration & active speech ratio
"""
import argparse
import json
import math
import wave
from pathlib import Path
import numpy as np


def load_wav(path: Path):
    with wave.open(str(path), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        raw = w.readframes(w.getnframes())
    assert ch == 1 and sw == 2, f"{path}: expected mono int16, got ch={ch} sw={sw}"
    i16 = np.frombuffer(raw, dtype="<i2").astype(np.int32)
    f32 = i16.astype(np.float32) / 32768.0
    return sr, i16, f32


def estimate_f0_frames(sig: np.ndarray, sr: int, win_ms=40, hop_ms=10, fmin=55, fmax=480):
    win = int(sr * win_ms / 1000)
    hop = int(sr * hop_ms / 1000)
    lag_min = max(1, int(sr / fmax))
    lag_max = min(win - 2, int(sr / fmin))
    if sig.size < win:
        return np.array([]), np.array([]), np.array([])
    hann = np.hanning(win).astype(np.float32)
    f0s, rms_list, cents = [], [], []
    freqs = np.fft.rfftfreq(win, 1.0 / sr)
    for start in range(0, sig.size - win + 1, hop):
        frame = sig[start:start + win]
        rms = float(np.sqrt(np.mean(frame * frame)))
        rms_list.append(rms)
        if rms < 0.015:
            f0s.append(0.0)
            cents.append(0.0)
            continue
        x = (frame - frame.mean()) * hann
        spec = np.abs(np.fft.rfft(x))
        s_sum = float(spec.sum())
        cents.append(float((freqs * spec).sum() / s_sum) if s_sum > 1e-8 else 0.0)
        # FFT autocorrelation
        nfft = 1 << int(math.ceil(math.log2(win * 2)))
        ft = np.fft.rfft(x, nfft)
        ac = np.fft.irfft(ft * np.conj(ft), nfft)[:lag_max + 1]
        if ac[0] <= 1e-9:
            f0s.append(0.0)
            continue
        ac = ac / ac[0]
        seg = ac[lag_min:lag_max + 1]
        # Prefer first strong peak (>= 0.45 and >= 0.85 * global max) to reduce octave errors
        gmax = float(seg.max())
        if gmax < 0.35:
            f0s.append(0.0)
            continue
        best = lag_min + int(np.argmax(seg))
        thr = max(0.45, 0.85 * gmax)
        for i in range(1, seg.size - 1):
            if seg[i] >= thr and seg[i] >= seg[i - 1] and seg[i] >= seg[i + 1]:
                best = lag_min + i
                break
        # Parabolic interpolation
        if lag_min < best < lag_max:
            a, b, c = ac[best - 1], ac[best], ac[best + 1]
            den = a - 2 * b + c
            delta = 0.5 * (a - c) / den if abs(den) > 1e-9 else 0.0
            best_f = best + float(np.clip(delta, -0.5, 0.5))
        else:
            best_f = float(best)
        f0s.append(sr / best_f)
    return np.array(f0s), np.array(rms_list), np.array(cents)


def max_zero_pad_jump(i16: np.ndarray, sr: int) -> int:
    min_run = max(1, int(sr * 0.001))
    zeros = (i16 == 0)
    n = i16.size
    best = 0
    i = 0
    while i < n:
        if zeros[i]:
            j = i
            while j < n and zeros[j]:
                j += 1
            if (j - i) >= min_run:
                if i > 0:
                    best = max(best, abs(int(i16[i - 1])))
                if j < n:
                    best = max(best, abs(int(i16[j])))
            i = j
        else:
            i += 1
    return best


def non_overlapping_rms(sig: np.ndarray, sr: int, hop_ms=10) -> np.ndarray:
    hop = max(1, int(sr * hop_ms / 1000))
    n = sig.size // hop
    if n <= 0:
        return np.array([])
    frames = sig[: n * hop].reshape(n, hop)
    return np.sqrt(np.mean(frames * frames, axis=1))


def find_islands(rms: np.ndarray, hop_ms=10, thresh=0.015, gap_ms=80):
    active = rms >= thresh
    min_gap = max(1, gap_ms // hop_ms)
    islands = []
    i = 0
    n = active.size
    while i < n:
        if not active[i]:
            i += 1
            continue
        start = i
        last_act = i
        while i < n:
            if active[i]:
                last_act = i
                i += 1
            elif i - last_act >= min_gap:
                break
            else:
                i += 1
        if last_act - start >= 8:  # >=80 ms
            islands.append((start, last_act + 1))
    return islands


def analyze_file(path: Path):
    sr, i16, f32 = load_wav(path)
    dur_s = f32.size / sr
    clips = int(np.sum(np.abs(i16) >= 32767))
    pad_jmp = max_zero_pad_jump(i16, sr)
    f0s, rms, cents = estimate_f0_frames(f32, sr)
    voiced = f0s[f0s > 0]
    vc = cents[f0s > 0]
    rms_10ms = non_overlapping_rms(f32, sr, hop_ms=10)
    # Match lengths cleanly: 10 ms non-overlapping frames cover the whole signal without
    # the 40 ms F0 window smearing >=80 ms inter-clause silence gaps.
    islands = find_islands(rms_10ms, hop_ms=10, thresh=0.015, gap_ms=80)
    isl_stats = []
    for (s, e) in islands:
        sub_f0 = f0s[s:e]
        sub_f0 = sub_f0[sub_f0 > 0]
        sub_c = cents[s:e]
        sub_c = sub_c[sub_c > 0]
        if sub_f0.size < 3:
            continue
        isl_stats.append({
            "t0_s": round(s * 0.01, 2),
            "t1_s": round(e * 0.01, 2),
            "f0_med": round(float(np.median(sub_f0)), 1),
            "f0_p90": round(float(np.percentile(sub_f0, 90)), 1),
            "cent_med": round(float(np.median(sub_c)), 1) if sub_c.size else 0.0,
        })
    df0 = [abs(isl_stats[k]["f0_med"] - isl_stats[k - 1]["f0_med"]) for k in range(1, len(isl_stats))]
    return {
        "file": path.name,
        "sr": sr,
        "dur_s": round(dur_s, 3),
        "clips": clips,
        "max_pad_jmp": pad_jmp,
        "f0_med": round(float(np.median(voiced)), 1) if voiced.size else 0.0,
        "f0_p10": round(float(np.percentile(voiced, 10)), 1) if voiced.size else 0.0,
        "f0_p90": round(float(np.percentile(voiced, 90)), 1) if voiced.size else 0.0,
        "f0_max": round(float(voiced.max()), 1) if voiced.size else 0.0,
        "f0_iqr": round(float(np.percentile(voiced, 75) - np.percentile(voiced, 25)), 1) if voiced.size else 0.0,
        "cent_med": round(float(np.median(vc)), 1) if vc.size else 0.0,
        "cent_p90": round(float(np.percentile(vc, 90)), 1) if vc.size else 0.0,
        "n_islands": len(isl_stats),
        "island_df0_max": round(max(df0), 1) if df0 else 0.0,
        "island_df0_mean": round(sum(df0) / len(df0), 1) if df0 else 0.0,
        "islands": isl_stats,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    rows = []
    for raw in args.paths:
        p = Path(raw)
        if p.is_dir():
            for f in sorted(p.glob("*.wav")):
                rows.append(analyze_file(f))
        elif p.exists():
            rows.append(analyze_file(p))
    all_df0 = [
        abs(r["islands"][k]["f0_med"] - r["islands"][k - 1]["f0_med"])
        for r in rows
        for k in range(1, len(r["islands"]))
    ]
    summary = {
        "n_files": len(rows),
        "clips_total": sum(r["clips"] for r in rows),
        "max_pad_jmp": max((r["max_pad_jmp"] for r in rows), default=0),
        "f0_med_mean": round(sum(r["f0_med"] for r in rows if r["f0_med"] > 0) / max(1, sum(1 for r in rows if r["f0_med"] > 0)), 1),
        "f0_p90_max": max((r["f0_p90"] for r in rows), default=0.0),
        "f0_p90_mean": round(sum(r["f0_p90"] for r in rows if r["f0_p90"] > 0) / max(1, sum(1 for r in rows if r["f0_p90"] > 0)), 1),
        "island_df0_max": max((r["island_df0_max"] for r in rows), default=0.0),
        "island_df0_mean": round(sum(all_df0) / len(all_df0), 1) if all_df0 else 0.0,
        "files": rows,
    }
    if args.json:
        Path(args.json).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in rows:
        flag = " [HIGH-P90]" if r["f0_p90"] >= 240 else ""
        flag += " [JUMP]" if r["island_df0_max"] >= 45 else ""
        print(f"{r['file']:24s} dur={r['dur_s']:5.2f}s F0={r['f0_med']:5.1f} (p10={r['f0_p10']:5.1f},p90={r['f0_p90']:5.1f}) IQR={r['f0_iqr']:4.1f} dF0max={r['island_df0_max']:4.1f} clips={r['clips']} padjmp={r['max_pad_jmp']}{flag}")
    print(f"SUMMARY: n={summary['n_files']} clips={summary['clips_total']} padjmp={summary['max_pad_jmp']} F0_med_mean={summary['f0_med_mean']} F0_p90_mean={summary['f0_p90_mean']} F0_p90_max={summary['f0_p90_max']} dF0_max={summary['island_df0_max']}")


if __name__ == "__main__":
    main()
