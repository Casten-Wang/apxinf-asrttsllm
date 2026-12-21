#!/usr/bin/env python3
"""ASR + objective audio metrics for probe_variants summary.json + raw PCMs."""
from __future__ import annotations
import argparse, json, math, re, sys, time
from pathlib import Path
import numpy as np
from scipy.signal import resample_poly

SO = "/home/wwxq/.nx16g/asr06cb"
PYROOT = "/home/wwxq/apxopt/nx_stack/app/python"
for p in (SO, PYROOT):
    if p and p not in sys.path:
        sys.path.insert(0, p)

def norm(s: str) -> str:
    s = s.strip().lower()
    return re.sub(r"[\s，。？！、：；,.?!:;\"'“”‘’（）()…\-—~·《》<>【】\[\]]+", "", s)

def edit_distance(a, b):
    if len(a) < len(b): a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]

def metrics(x):
    n = int(x.size)
    if n == 0:
        return {"audio_ms": 0.0, "active_ratio": 0.0, "peak": 0.0, "clip_frac": 0.0, "lead5_ms": None, "trail5_ms": None, "max_internal_silence_ms": None}
    win = 120
    w = x[: n // win * win].reshape(-1, win)
    rms = np.sqrt(np.mean(w * w, axis=1))
    hits = np.flatnonzero(rms > 0.010)
    active = int(len(hits) * 5)
    peak = float(np.max(np.abs(x)))
    clip = float(np.mean(np.abs(x) >= 0.999))
    lead = int(hits[0] * 5) if hits.size else None
    trail = int((len(rms) - 1 - hits[-1]) * 5) if hits.size else None
    max_gap = 0
    if hits.size >= 2:
        gaps = np.diff(hits) - 1
        max_gap = int(gaps.max() * 5) if gaps.size else 0
    return {"audio_ms": round(n * 1000.0 / 24000.0, 1), "active_ratio": round(active / max(1, n * 1000.0 / 24000.0), 3),
            "peak": round(peak, 4), "clip_frac": round(clip, 6), "lead5_ms": lead, "trail5_ms": trail, "max_internal_silence_ms": max_gap}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", required=True)
    ap.add_argument("--pcm-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--asr-model", default="/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf")
    ap.add_argument("--tokenizer", default="/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-hf")
    args = ap.parse_args()
    from apxinf.policies.impls.qwen3_asr import Qwen3AsrPolicy
    t0 = time.perf_counter()
    pol = Qwen3AsrPolicy.from_pretrained(args.asr_model, language="Chinese", tokenizer_dir=args.tokenizer)
    print(f"[asr] loaded in {time.perf_counter()-t0:.1f}s", flush=True)
    rows = json.loads(Path(args.summary).read_text())
    out = []
    for r in rows:
        i = r["i"]
        p = Path(args.pcm_dir) / f"raw_{i:02d}.pcm"
        raw = p.read_bytes()
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        x16 = resample_poly(x, 2, 3).astype(np.float32) if x.size else x
        try:
            res = pol.transcribe(x16)
            hyp = (res.get("text") or "").strip()
            err = None
        except Exception as e:
            hyp, err = "", repr(e)
        ref = norm(r["text"]); h = norm(hyp)
        ed = edit_distance(h, ref)
        cer = (ed / len(ref)) if ref else 0.0
        row = {"i": i, "text": r["text"], "complete": r.get("complete", r.get("status") == "Q1OK"), "status": r.get("status"),
               "wall_ms": r.get("wall_ms"), "lead10": r.get("lead10"), "conf_4of10": r.get("conf_4of10"),
               "wall_c4": r.get("wall_c4"), "floor_ms": r.get("floor_ms"), "runs_ge100": r.get("runs_ge100"),
               "cer": round(cer, 4), "hyp": hyp, "asr_error": err, **metrics(x)}
        out.append(row)
        print(f"[{i:2d}] complete={row['complete']} cer={row['cer']:.3f} act={row['active_ratio']:.2f} lead5={row['lead5_ms']} trail5={row['trail5_ms']} maxgap={row['max_internal_silence_ms']} clip={row['clip_frac']} text={r['text']!r} hyp={hyp!r}", flush=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    ok = sum(1 for r in out if r["complete"])
    errs = sum(1 for r in out if r["asr_error"])
    exact = sum(1 for r in out if r["cer"] == 0.0)
    print(json.dumps({"n": len(out), "complete": ok, "asr_errors": errs, "exact": exact,
                      "cer_mean": round(float(np.mean([r["cer"] for r in out])), 4),
                      "clip_max": max(r["clip_frac"] for r in out),
                      "peak_max": max(r["peak"] for r in out)}, indent=1))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
