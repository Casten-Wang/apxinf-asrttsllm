#!/usr/bin/env python3
"""Chunked readback ASR for >30 s TTS outputs (Qwen3-ASR per-request limit).

Splits each 24 kHz s16le PCM at the quietest 100 ms window near the target
boundary (default 18 s chunks -> under 30 s per request), resamples to 16 kHz,
POSTs each chunk to /transcribe_pcm, concatenates texts and computes CER
against expected llm_text.
"""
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
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1,
                         prev[j - 1] + (0 if ca == cb else 1))
        prev = cur
    return prev[-1]


def cer(hyp: str, ref: Optional[str]) -> Optional[float]:
    if not ref:
        return None
    r, h = norm_text(ref), norm_text(hyp)
    if not r:
        return None
    return round(edit_distance(r, h) / len(r), 4)


def resample_to_16k(pcm: np.ndarray, sr: int) -> np.ndarray:
    if sr == 16000:
        return pcm.astype(np.float32)
    n_out = max(1, int(len(pcm) * 16000 / sr))
    x = pcm.astype(np.float32) / 32768.0
    y = np.interp(
        np.linspace(0, 1, n_out, endpoint=False),
        np.linspace(0, 1, len(x), endpoint=False),
        x,
    ).astype(np.float32)
    return np.clip(y, -1.0, 1.0) * 32767.0


def choose_split(x16: np.ndarray, pos: int, sr: int = 16000) -> int:
    """Choose quietest 100 ms window center within +/-2.5 s of target pos."""
    win = int(0.10 * sr)
    rad = int(2.5 * sr)
    lo = max(win, pos - rad)
    hi = min(len(x16) - win, pos + rad)
    if hi <= lo:
        return max(win, min(pos, len(x16) - win))
    # frame RMS over 50 ms hop to keep this cheap
    hop = int(0.05 * sr)
    best_pos = pos
    best_rms = None
    spans = []
    for p in range(lo, hi + 1, hop):
        seg = x16[p - win // 2: p + win // 2]
        if len(seg) < win:
            continue
        spans.append(p)
        # compute RMS
    if spans:
        arr = np.stack([x16[p - win // 2: p + win // 2] for p in spans], axis=0)
        rms = np.sqrt(np.mean(arr * arr, axis=1))
        k = int(np.argmin(rms))
        best_pos = spans[k]
    return max(1, min(best_pos, len(x16) - 1))


def chunk_bounds(x16: np.ndarray, chunk_s: float = 18.0) -> List[tuple]:
    n = len(x16)
    max_len = int(chunk_s * 16000)
    bounds = []
    start = 0
    while start < n:
        if n - start <= max_len:
            bounds.append((start, n))
            break
        target = choose_split(x16, start + max_len, 16000)
        if target <= start:
            target = min(n, start + max_len)
        bounds.append((start, target))
        start = target
    return bounds


def post_chunk(pcm16: np.ndarray, asr_url: str, timeout: float = 120.0) -> Dict[str, Any]:
    body = np.clip(pcm16, -32768, 32767).astype("<i2").tobytes()
    url = asr_url.rstrip("/") + "/transcribe_pcm?sample_rate=16000&format=s16le"
    req = urllib.request.Request(url, data=body,
                                 headers={"Content-Type": "application/octet-stream"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            d = json.loads(resp.read())
        d["http_ms"] = round((time.time() - t0) * 1000.0, 1)
        d["bytes"] = len(body)
        return d
    except Exception as exc:
        return {"error": repr(exc), "bytes": len(body)}


def process_item(item: Dict[str, Any], asr_url: str, chunk_s: float) -> Dict[str, Any]:
    path = item["path"]
    raw = open(path, "rb").read()
    pcm = np.frombuffer(raw[: len(raw) - (len(raw) % 2)], dtype="<i2")
    dur_s = round(len(pcm) / 24000.0, 3)
    x16 = resample_to_16k(pcm, 24000).astype(np.float32)
    bounds = chunk_bounds(x16, chunk_s)
    chunks = []
    texts = []
    for i, (a, b) in enumerate(bounds):
        seg = x16[a:b]
        seg_s = round(len(seg) / 16000.0, 3)
        r = post_chunk(seg, asr_url)
        txt = (r.get("text") or "").strip() if not r.get("error") else ""
        texts.append(txt)
        chunks.append({
            "idx": i,
            "start_s": round(a / 16000.0, 3),
            "end_s": round(b / 16000.0, 3),
            "duration_s": seg_s,
            "text": txt,
            "error": r.get("error"),
            "http_ms": r.get("http_ms"),
        })
        print(f"[chunk-asr] {item.get('label')} chunk{i} {chunks[-1]['start_s']}-"
              f"{chunks[-1]['end_s']}s ({seg_s}s) err={r.get('error')} text={txt!r}",
              flush=True)
    full_text = "".join(texts)
    out = {
        "label": item.get("label"),
        "path": path,
        "duration_s": dur_s,
        "chunk_seconds": chunk_s,
        "n_chunks": len(bounds),
        "chunks": chunks,
        "text": full_text,
        "expected_text": item.get("expected_text"),
        "cer": cer(full_text, item.get("expected_text")),
        "exact_norm": (norm_text(full_text) == norm_text(item.get("expected_text") or "")
                       if item.get("expected_text") else None),
    }
    print(f"[chunk-asr] {out['label']} dur={dur_s}s chunks={len(bounds)} "
          f"cer={out['cer']} exact={out['exact_norm']} text={full_text!r}", flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--items-json", required=True)
    ap.add_argument("--asr-url", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--chunk-seconds", type=float, default=18.0)
    args = ap.parse_args()
    with open(args.items_json, "r", encoding="utf-8") as fh:
        items = json.load(fh)
    rows = [process_item(it, args.asr_url, args.chunk_seconds) for it in items]
    out = {"asr_url": args.asr_url, "chunk_seconds": args.chunk_seconds, "rows": rows}
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print(f"[chunk-asr] wrote {args.out} n={len(rows)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
