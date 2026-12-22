#!/usr/bin/env python3
"""Exact numerical precision audit for MiniCPM5-2B-int8 lm_head W8A16 (zero torch/safetensors).

Reads lm_head.weight [130560, 2048] BF16 directly from model.safetensors (header + mmap),
quantizes per-vocab-row symmetric INT8 (absmax_v / 127.0, identical to weights.rs), and
computes:
  - Per-row weight SQNR (dB) (mean / p10 / min) and global weight SQNR / cosine
  - Simulated logit SQNR (dB), cosine similarity, max abs error, and top-1/top-5
    agreement across Gaussian + heavy-tailed synthetic hidden states (FP32 accum).
"""
import json
import os
import struct
import sys
from pathlib import Path
import numpy as np

MODEL = Path("/home/wwxq/models/MiniCPM5-2B-int8/model.safetensors")
OUT = Path(os.environ.get("RUN_DIR", "/home/wwxq/apxopt/results/nx_eval_953de4/runs/sota_llm")) / "lm_head_w8a16_precision.json"


def load_tensor_bf16_f32(path: Path, key: str):
    with path.open("rb") as f:
        hdr_len = struct.unpack("<Q", f.read(8))[0]
        hdr = json.loads(f.read(hdr_len).decode("utf-8"))
        info = hdr[key]
        dtype = info["dtype"]
        shape = info["shape"]
        s, e = info["data_offsets"]
        assert dtype == "BF16", f"expected BF16 got {dtype}"
        f.seek(8 + hdr_len + s)
        raw = np.fromfile(f, dtype=np.uint16, count=(e - s) // 2)
    # BF16 -> FP32 via left shift 16
    f32 = (raw.astype(np.uint32) << 16).view(np.float32).reshape(shape)
    return f32


def main():
    w = load_tensor_bf16_f32(MODEL, "lm_head.weight")  # [130560, 2048]
    vocab, hidden = w.shape
    absmax = np.max(np.abs(w), axis=1)
    scales = np.where(absmax > 0, absmax / 127.0, 1.0).astype(np.float32)

    # Chunked quantization & error accumulation (low RAM for Orin NX!)
    chunk = 8192
    sig_pow = 0.0
    err_pow = 0.0
    dot_ww = 0.0
    norm_w2 = 0.0
    norm_q2 = 0.0
    row_sqnr = []

    rng = np.random.default_rng(42)
    # 16 synthetic RMS-normed hidden states (unit variance + 4 heavy-tailed)
    X_list = []
    for i in range(16):
        x = rng.standard_normal(hidden).astype(np.float32)
        if i >= 12:
            # simulate outlier channels like post-RMSNorm LLM activations
            idx = rng.choice(hidden, size=8, replace=False)
            x[idx] *= 8.0
        x = x / (np.sqrt(np.mean(x * x)) + 1e-6)
        X_list.append(x)
    X = np.stack(X_list, axis=0)  # [16, 2048]

    logits_bf16 = np.empty((16, vocab), dtype=np.float32)
    logits_w8 = np.empty((16, vocab), dtype=np.float32)

    for v0 in range(0, vocab, chunk):
        v1 = min(vocab, v0 + chunk)
        wc = w[v0:v1]
        sc = scales[v0:v1, None]
        q = np.clip(np.rint(wc / sc), -127.0, 127.0).astype(np.int8)
        w_hat = q.astype(np.float32) * sc
        diff = wc - w_hat

        rs = np.sum(wc * wc, axis=1)
        re = np.sum(diff * diff, axis=1)
        sig_pow += float(np.sum(rs))
        err_pow += float(np.sum(re))
        dot_ww += float(np.sum(wc * w_hat))
        norm_w2 += float(np.sum(wc * wc))
        norm_q2 += float(np.sum(w_hat * w_hat))
        valid = re > 0
        sq = np.where(valid, 10.0 * np.log10(np.maximum(rs, 1e-30) / np.maximum(re, 1e-30)), 100.0)
        row_sqnr.append(sq)

        logits_bf16[:, v0:v1] = X @ wc.T
        logits_w8[:, v0:v1] = X @ w_hat.T

    row_sqnr = np.concatenate(row_sqnr)
    w_sqnr_db = 10.0 * np.log10(sig_pow / max(err_pow, 1e-30))
    w_cos = dot_ww / (np.sqrt(norm_w2) * np.sqrt(norm_q2))

    # Logit metrics across the 16 states
    l_sqnrs, l_coss, l_maxabs, top1_ok, top5_ok = [], [], [], 0, 0
    for i in range(16):
        a = logits_bf16[i]
        b = logits_w8[i]
        d = a - b
        l_sqnrs.append(float(10.0 * np.log10(np.sum(a * a) / max(np.sum(d * d), 1e-30))))
        l_coss.append(float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))))
        l_maxabs.append(float(np.max(np.abs(d))))
        t1_a = int(np.argmax(a))
        t1_b = int(np.argmax(b))
        if t1_a == t1_b:
            top1_ok += 1
        top5_b = set(np.argsort(b)[-5:].tolist())
        if t1_a in top5_b:
            top5_ok += 1

    res = {
        "shape": [vocab, hidden],
        "weight_bf16_mib": round(vocab * hidden * 2 / (1024 * 1024), 2),
        "weight_int8_mib": round(vocab * hidden / (1024 * 1024), 2),
        "scales_f32_mib": round(vocab * 4 / (1024 * 1024), 3),
        "net_ram_saved_mib": round((vocab * hidden * 2 - vocab * hidden - vocab * 4) / (1024 * 1024), 2),
        "weight_global_sqnr_db": round(float(w_sqnr_db), 2),
        "weight_cosine": round(float(w_cos), 6),
        "weight_row_sqnr_mean_db": round(float(np.mean(row_sqnr)), 2),
        "weight_row_sqnr_p10_db": round(float(np.percentile(row_sqnr, 10)), 2),
        "weight_row_sqnr_min_db": round(float(np.min(row_sqnr)), 2),
        "logit_sqnr_mean_db": round(float(np.mean(l_sqnrs)), 2),
        "logit_cosine_mean": round(float(np.mean(l_coss)), 6),
        "logit_max_abs_err_mean": round(float(np.mean(l_maxabs)), 4),
        "top1_agreement": f"{top1_ok}/16",
        "top5_recall": f"{top5_ok}/16",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
