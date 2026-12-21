#!/usr/bin/env python3
"""Offline objective audio checks on raw 24 kHz s16le TTS PCM output."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import time
import urllib.request
from typing import Any, Dict, List, Optional

import numpy as np

_PUNCT_RE = re.compile(r"[\s，。！？、；：,.!?;:\"'“”‘’（）()《》<>—\-~·…]+")


def norm_text(s: str) -> str:
    return _PUNCT_RE.sub("", (s or "")).lower()


def edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (0 if ca == cb else 1))
        prev = cur
    return prev[-1]


def cer(hyp: str, ref: Optional[str]) -> Optional[float]:
    if not ref:
        return None
    r, h = norm_text(ref), norm_text(hyp)
    if not r:
        return None
    return round(edit_distance(r, h) / len(r), 4)


def pcts(vals: List[float]) -> Dict[str, float]:
    if not vals:
        return {}
    s = sorted(vals)
    return {
        "min": round(min(s), 2), "p50": round(float(np.median(s)), 2),
        "p90": round(s[min(len(s) - 1, int(round(0.9 * (len(s) - 1))))], 2),
        "max": round(max(s), 2), "mean": round(sum(s) / len(s), 2), "n": len(s),
    }


def dup_prefix_heuristic(text: str) -> Dict[str, Any]:
    norm = norm_text(text)
    for k in range(2, min(15, len(norm) // 2) + 1):
        if norm[:k] == norm[k : 2 * k]:
            return {"dup_prefix": True, "period_chars": k, "prefix": norm[:k]}
    return {"dup_prefix": False, "period_chars": 0, "prefix": ""}


def asr_roundtrip(pcm: np.ndarray, sr: int, asr_url: str, timeout: float = 60.0) -> Dict[str, Any]:
    if len(pcm) < 2:
        return {"error": "empty"}
    # resample to 16k (linear interp, same as client probe) then s16le raw body
    n_out = int(len(pcm) * 16000 / sr)
    x = pcm.astype(np.float32) / 32768.0
    y = np.interp(
        np.linspace(0, 1, n_out, endpoint=False),
        np.linspace(0, 1, len(x), endpoint=False),
        x,
    ).astype(np.float32)
    body = (np.clip(y, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
    url = asr_url.rstrip("/") + "/transcribe_pcm?sample_rate=16000&format=s16le"
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/octet-stream"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            d = json.loads(resp.read())
        d["roundtrip_http_ms"] = round((time.time() - t0) * 1000.0, 1)
        return d
    except Exception as exc:
        return {"error": repr(exc)}


def analyze_pcm(path: str, sr: int = 24000, expected_text: Optional[str] = None,
                asr_url: Optional[str] = None, label: Optional[str] = None,
                category: Optional[str] = None, run_asr: bool = True) -> Dict[str, Any]:
    raw = open(path, "rb").read()
    out: Dict[str, Any] = {
        "path": path,
        "label": label or os.path.basename(path),
        "category": category,
        "bytes": len(raw),
        "format": {"expected_sr": sr, "even_bytes": len(raw) % 2 == 0,
                   "nonempty": len(raw) > 0, "s16le_mono": True},
    }
    if len(raw) < 2 or len(raw) % 2 != 0:
        out["error"] = "odd_or_empty_pcm"
        if len(raw) >= 2:
            raw = raw[: len(raw) - (len(raw) % 2)]
        else:
            return out
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32)
    n = len(x)
    out["samples"] = n
    out["duration_s"] = round(n / sr, 3)
    peak = float(np.max(np.abs(x))) if n else 0.0
    out["peak_abs"] = peak
    out["peak_dbfs"] = round(20.0 * math.log10(peak / 32768.0), 2) if peak > 0 else None
    clip = int(np.sum(np.abs(x) >= 32767))
    out["clip_samples"] = clip
    out["clip_frac"] = round(clip / max(1, n), 6)
    rms = float(np.sqrt(np.mean(x * x))) if n else 0.0
    out["rms_dbfs"] = round(20.0 * math.log10(rms / 32768.0), 2) if rms > 0 else None
    out["dc_offset"] = round(float(np.mean(x)) / 32768.0, 6)
    # 20 ms frame silence analysis
    fl = int(0.020 * sr)
    nf = n // fl
    if nf > 0:
        frames = x[: nf * fl].reshape(nf, fl)
        frms = np.sqrt(np.mean(frames * frames, axis=1))
        fdb = 20.0 * np.log10(np.maximum(frms, 1e-9) / 32768.0)
        silent = fdb < -45.0
        out["silence_ratio"] = round(float(np.mean(silent)), 4)
        nz = np.where(~silent)[0]
        if len(nz):
            out["leading_silence_ms"] = int(nz[0] * 20)
            out["trailing_silence_ms"] = int((nf - 1 - nz[-1]) * 20)
            internal: List[float] = []
            run = 0
            for k in range(int(nz[0]), int(nz[-1]) + 1):
                if silent[k]:
                    run += 1
                else:
                    if run > 0:
                        internal.append(run * 20.0)
                        run = 0
            out["internal_pauses_ms"] = pcts(internal)
            out["internal_gap_count_ge_100ms"] = sum(1 for g in internal if g >= 100)
            out["internal_gap_count_ge_300ms"] = sum(1 for g in internal if g >= 300)
            out["internal_gap_count_ge_500ms"] = sum(1 for g in internal if g >= 500)
        else:
            out["leading_silence_ms"] = int(nf * 20)
            out["trailing_silence_ms"] = 0
            out["all_silent"] = True
    # roundtrip ASR + expected text checks
    if run_asr and asr_url:
        asr = asr_roundtrip(x.astype(np.int16), sr, asr_url)
        out["asr_roundtrip"] = asr
        if asr.get("text") is not None:
            out["dup_prefix"] = dup_prefix_heuristic(asr.get("text") or "")
            if expected_text:
                out["expected_text"] = expected_text
                out["asr_cer"] = cer(asr.get("text") or "", expected_text)
                out["asr_exact_norm"] = norm_text(asr.get("text") or "") == norm_text(expected_text)
            else:
                out["dup_prefix"] = dup_prefix_heuristic(asr.get("text") or "")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--items-json", required=True)
    ap.add_argument("--asr-url", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-asr", action="store_true")
    ap.add_argument("--sr", type=int, default=24000)
    args = ap.parse_args()
    with open(args.items_json, "r", encoding="utf-8") as fh:
        items = json.load(fh)
    rows = []
    for it in items:
        p = it["path"]
        if not os.path.exists(p):
            rows.append({"label": it.get("label", p), "path": p, "error": "missing_file"})
            continue
        r = analyze_pcm(
            p, sr=args.sr, expected_text=it.get("expected_text"),
            asr_url=args.asr_url or None, label=it.get("label"),
            category=it.get("category"), run_asr=not args.no_asr,
        )
        rows.append(r)
        print(f"[audio] {r['label']:45s} dur={r.get('duration_s')} "
              f"peak={r.get('peak_dbfs')} clip={r.get('clip_frac')} "
              f"dc={r.get('dc_offset')} sil={r.get('silence_ratio')} "
              f"tail={r.get('trailing_silence_ms')} "
              f"gaps={r.get('internal_pauses_ms')} "
              f"dup={r.get('dup_prefix', {}).get('dup_prefix')} "
              f"cer={r.get('asr_cer')} asr={(r.get('asr_roundtrip') or {}).get('text')!r}", flush=True)
    out = {"n": len(rows), "sr": args.sr, "asr_url": args.asr_url, "rows": rows}
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print(f"[audio] wrote {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
