#!/usr/bin/env python3
"""Compare paired INT8 vs BF16 probe results and PCMs."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

SR = 24000


def load_pcm(path: Path) -> np.ndarray:
    if not path.exists():
        return np.zeros(0, dtype=np.float32)
    raw = path.read_bytes()
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


def env_rms(x: np.ndarray, win: int = 240) -> np.ndarray:
    if x.size < win:
        return np.zeros(0, dtype=np.float32)
    w = x[: x.size // win * win].reshape(-1, win)
    return np.sqrt(np.mean(w * w, axis=1))


def align_compare(int8: np.ndarray, bf16: np.ndarray) -> dict:
    out = {}
    e_i = env_rms(int8)
    e_b = env_rms(bf16)
    out["env_frames_i"] = int(e_i.size)
    out["env_frames_b"] = int(e_b.size)

    def first_active(e):
        hits = np.flatnonzero(e > 0.010)
        return int(hits[0]) if hits.size else None

    ai, ab = first_active(e_i), first_active(e_b)
    out["lead_frames_i"] = ai
    out["lead_frames_b"] = ab
    out["lead_diff_ms"] = None if ai is None or ab is None else (ai - ab) * 10
    if e_i.size == 0 or e_b.size == 0:
        out["note"] = "empty pcm"
        return out
    # Zero-lag envelope correlation on common length
    n0 = min(e_i.size, e_b.size)
    if n0 >= 2:
        a0 = e_i[:n0] - e_i[:n0].mean()
        b0 = e_b[:n0] - e_b[:n0].mean()
        den0 = np.linalg.norm(a0) * np.linalg.norm(b0)
        out["env_corr_zero"] = round(float(np.dot(a0, b0) / den0), 4) if den0 > 0 else 0.0
    else:
        out["env_corr_zero"] = 0.0
    # Normalized envelope cross-correlation with lag search, requiring at least
    # half the shorter envelope to overlap so tiny boundary overlaps cannot win.
    a = e_i - e_i.mean()
    b = e_b - e_b.mean()
    max_lag = min(100, max(0, n0 // 2))  # +/-1s, but never more than half shorter clip
    min_overlap = max(10, int(math.ceil(0.5 * n0)))
    best_corr, best_lag = -2.0, 0
    for lag in range(-max_lag, max_lag + 1):
        if lag >= 0:
            x, y = a[lag:], b
        else:
            x, y = a, b[-lag:]
        n = min(x.size, y.size)
        if n < min_overlap:
            continue
        x, y = x[:n], y[:n]
        den = np.linalg.norm(x) * np.linalg.norm(y)
        c = float(np.dot(x, y) / den) if den > 0 else 0.0
        if c > best_corr:
            best_corr, best_lag = c, lag
    out["env_corr_best"] = round(best_corr, 4) if best_corr > -2.0 else None
    out["env_lag_ms"] = best_lag * 10 if best_corr > -2.0 else None

    # Waveform correlation at zero lag and at best envelope lag (+/- 240 sample fine search)
    m0 = min(int8.size, bf16.size)
    if m0 > 0:
        den = np.linalg.norm(int8[:m0]) * np.linalg.norm(bf16[:m0])
        out["wave_corr_zero"] = round(float(np.dot(int8[:m0], bf16[:m0]) / den), 4) if den > 0 else 0.0
    else:
        out["wave_corr_zero"] = 0.0
    shift = best_lag * 240
    if shift >= 0:
        xi, xb = int8[shift:], bf16
    else:
        xi, xb = int8, bf16[-shift:]
    n = min(xi.size, xb.size)
    xi, xb = xi[:n], xb[:n]
    if n < 240:
        out["wave_corr_best"] = None
        out["wave_lag_ms_extra"] = None
        out["snr_db_raw"] = None
        out["snr_db_gainfit"] = None
        out["gain_fit"] = None
        return out
    best_wc, best_wlag = -2.0, 0
    for wl in range(-240, 241, 4):
        if wl >= 0:
            x, y = xi[wl:], xb
        else:
            x, y = xi, xb[-wl:]
        m = min(x.size, y.size)
        if m < 240:
            continue
        x, y = x[:m], y[:m]
        den = np.linalg.norm(x) * np.linalg.norm(y)
        c = float(np.dot(x, y) / den) if den > 0 else 0.0
        if c > best_wc:
            best_wc, best_wlag = c, wl
    out["wave_corr_best"] = round(best_wc, 4)
    out["wave_lag_ms_extra"] = round(best_wlag * 1000.0 / SR, 2)
    if best_wlag >= 0:
        x, y = xi[best_wlag:], xb
    else:
        x, y = xi, xb[-best_wlag:]
    m = min(x.size, y.size)
    x, y = x[:m], y[:m]
    if m > 0:
        ref_pow = float(np.sum(y * y))
        err_pow = float(np.sum((x - y) ** 2))
        out["snr_db_raw"] = round(10 * math.log10(ref_pow / max(err_pow, 1e-12)), 2) if ref_pow > 0 else None
        gain = float(np.dot(x, y) / max(np.dot(y, y), 1e-12))
        err_pow_g = float(np.sum((x - gain * y) ** 2))
        out["gain_fit"] = round(gain, 4)
        out["snr_db_gainfit"] = round(10 * math.log10(ref_pow / max(err_pow_g, 1e-12)), 2) if ref_pow > 0 else None
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--int8", type=Path, required=True)
    ap.add_argument("--bf16", type=Path, required=True)
    ap.add_argument("--int8-pcm", type=Path, required=True)
    ap.add_argument("--bf16-pcm", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    r_i = json.loads(args.int8.read_text())
    r_b = json.loads(args.bf16.read_text())
    keys = list(r_i["rows"].keys())
    rows = {}
    for k in keys:
        a = r_i["rows"][k]
        b = r_b["rows"].get(k)
        if b is None:
            continue
        cmp = align_compare(load_pcm(args.int8_pcm / f"{k}.pcm"), load_pcm(args.bf16_pcm / f"{k}.pcm"))
        rows[k] = {
            "text": a["text"],
            "int8_complete": a["complete"], "bf16_complete": b["complete"],
            "int8_trailer": a["trailer"], "bf16_trailer": b["trailer"],
            "int8_audio_ms": a["audio_ms"], "bf16_audio_ms": b["audio_ms"],
            "duration_diff_ms": round(a["audio_ms"] - b["audio_ms"], 1),
            "int8_active5_ms": a["active5_ms"], "bf16_active5_ms": b["active5_ms"],
            "active_ratio": round(a["active5_ms"] / b["active5_ms"], 3) if b["active5_ms"] else None,
            "int8_peak": a["peak"], "bf16_peak": b["peak"],
            "int8_wall_ms": a["wall_ms"], "bf16_wall_ms": b["wall_ms"],
            "int8_first_chunk_ms": a["first_chunk_ms"], "bf16_first_chunk_ms": b["first_chunk_ms"],
            "int8_chunks": a["chunks"], "bf16_chunks": b["chunks"],
            **cmp,
        }
    summary = {
        "int8_complete": sum(1 for v in r_i["rows"].values() if v["complete"]),
        "bf16_complete": sum(1 for v in r_b["rows"].values() if v["complete"]),
        "total": len(keys),
        "int8_failures": [k for k, v in r_i["rows"].items() if not v["complete"]],
        "bf16_failures": [k for k, v in r_b["rows"].items() if not v["complete"]],
        "int8_load_s": r_i.get("load_s"), "bf16_load_s": r_b.get("load_s"),
        "rows": rows,
    }
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
