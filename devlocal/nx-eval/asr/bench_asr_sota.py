#!/usr/bin/env python3
"""Single-model SOTA benchmark & exact parity gate for Qwen3-ASR-0.6B on Orin NX.

Runs isolated asr_r4 vs asr_sota sequentially in separate subprocesses:
  - 100% BF16 exact token/text parity across all 12 Feishu utterances (CER=0.0000).
  - Warm latency breakdown (stage/decode/total, P50/Mean/P90/Max, RTF/RTFx).
  - Duration sweep (1s, 2s, 3s, 5s, 10s, 30s) using real speech/concat/padding.
  - Peak RSS (VmHWM) & VRAM / MemAvail.
  - True pin-level Orin NX roofline (102.4 GB/s theoretical peak).
"""
import argparse
import json
import os
import re
import resource
import subprocess
import sys
import time
import wave
from pathlib import Path

ROOT = Path("/home/wwxq/apxopt/results/nx_eval_953de4")
PY = "/home/wwxq/Projects/users/wangchaofan/apxinf-voice/.venv/bin/python"
MODEL_DIR = "/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf"
TOKENIZER_DIR = "/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-hf"
PY_ROOT = "/home/wwxq/apxopt/results/nx_eval_953de4/apps/Joint81/python"
INPUTS12 = ROOT / "inputs12"
OUT_DIR = Path(os.environ.get("RUN_DIR", str(ROOT / "runs/sota_asr")))

ORIN_NX_PEAK_BW_GBS = 102.4
# Qwen3-ASR-0.6B decoder active BF16 bytes per decode token (from prior exact audit)
ASR_DECODE_BYTES_GB = 1.192


def read_wav_f32(path: Path):
    import struct
    with wave.open(str(path), "rb") as w:
        assert w.getnchannels() == 1 and w.getsampwidth() == 2
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    n = len(raw) // 2
    vals = struct.unpack(f"<{n}h", raw)
    return sr, [v / 32768.0 for v in vals]


def get_vmhwm_mib() -> float:
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    return 0.0


def worker(args):
    os.environ["APXINF_ASR_TIED_EMBED"] = "1"
    os.environ["APXINF_ASR_PACKED_GEMV"] = "lm_single"
    os.environ["APXINF_QWEN3ASR_OPT"] = "1"
    os.environ["APXINF_QWEN3ASR_FRONTEND_OPT"] = "1"
    os.environ["APXINF_QWEN3ASR_GRAPH"] = "1"
    os.environ["APXINF_ASR_HOST_FAST"] = "1"
    os.environ["APXINF_ASR_BF16_BIAS"] = "0"
    os.environ["APXINF_ASR_CONV1_FUSED"] = "0"
    os.environ["APXINF_QWEN3ASR_TIMING"] = "1"

    import numpy as np
    lib_dir = args.lib_dir
    sys.path.insert(0, lib_dir)
    sys.path.insert(0, PY_ROOT)
    from apxinf.policies.impls.qwen3_asr import Qwen3AsrPolicy  # type: ignore

    t_load0 = time.perf_counter()
    policy = Qwen3AsrPolicy.from_pretrained(
        MODEL_DIR,
        device="cuda:0",
        autotune=False,
        language="Chinese",
        tokenizer_dir=TOKENIZER_DIR,
    )
    runner = policy.model_runner
    load_ms = (time.perf_counter() - t_load0) * 1000.0

    wavs = sorted(INPUTS12.glob("*.wav"))
    if len(wavs) != 12:
        raise RuntimeError(f"Expected 12 wavs in {INPUTS12}, got {len(wavs)}")

    # Collect audio
    clips = []
    for p in wavs:
        sr, samples = read_wav_f32(p)
        assert sr == 16000, f"{p}: expected 16kHz got {sr}"
        arr = np.asarray(samples, dtype=np.float32)
        clips.append((p.name, arr, len(samples) / 16000.0))

    # Warmup (like live E2E)
    warmup_buf = np.zeros(1600, dtype=np.float32)
    for _ in range(3):
        runner.transcribe(warmup_buf, "Chinese", "transcribe", 1)
    # Full-shape warmup on first real clip
    policy.transcribe(clips[0][1], language="Chinese", max_new_tokens=128)

    # Pass 1: clean warm wall timings (simulating live E2E with warmup_stage interleaved!)
    turns = []
    warmup_ms_list = []
    for i, (name, arr, dur_s) in enumerate(clips):
        tw0 = time.perf_counter()
        runner.transcribe(warmup_buf, "Chinese", "transcribe", 1)
        warmup_ms_list.append(round((time.perf_counter() - tw0) * 1000.0, 2))
        t0 = time.perf_counter()
        res = policy.transcribe(arr, language="Chinese", max_new_tokens=128)
        ms = (time.perf_counter() - t0) * 1000.0
        txt = str(res["text"])
        toks = [int(x) for x in res["token_ids"]]
        turns.append({
            "name": name,
            "audio_s": round(dur_s, 3),
            "wall_ms": round(ms, 2),
            "rtf": round((ms / 1000.0) / max(dur_s, 1e-6), 4),
            "rtfx": round(dur_s / max(ms / 1000.0, 1e-6), 2),
            "n_tokens": len(toks),
            "token_ids": toks,
            "text": txt,
        })

    # Pass 2: 3 repeats per utterance (warm steady-state, no warmup_stage interleaved)
    warm_repeats = []
    for name, arr, dur_s in clips:
        policy.transcribe(arr, language="Chinese", max_new_tokens=128)
        ts = []
        for _ in range(3):
            t0 = time.perf_counter()
            policy.transcribe(arr, language="Chinese", max_new_tokens=128)
            ts.append((time.perf_counter() - t0) * 1000.0)
        warm_repeats.append({"name": name, "audio_s": round(dur_s, 3), "ms_list": [round(x, 2) for x in ts], "med_ms": round(sorted(ts)[1], 2)})

    # Pass 3: duration sweep (1s, 2s, 3s, 5s, 10s, 30s) built from looping real Feishu audio
    concat = np.concatenate([a for _, a, _ in clips])
    sweep = []
    for target_s in [1.0, 2.0, 3.0, 5.0, 10.0, 30.0]:
        n_samp = int(target_s * 16000)
        reps = (n_samp // concat.size) + 1
        buf = np.tile(concat, reps)[:n_samp].astype(np.float32, copy=False)
        # prime once, then 3 timed runs
        policy.transcribe(buf, language="Chinese", max_new_tokens=256)
        ts = []
        r = None
        for _ in range(3):
            t0 = time.perf_counter()
            r = policy.transcribe(buf, language="Chinese", max_new_tokens=256)
            ts.append((time.perf_counter() - t0) * 1000.0)
        med_ms = sorted(ts)[1]
        toks = [int(x) for x in r["token_ids"]]
        sweep.append({
            "dur_s": target_s,
            "med_ms": round(med_ms, 2),
            "rtf": round((med_ms / 1000.0) / target_s, 4),
            "rtfx": round(target_s / max(med_ms / 1000.0, 1e-6), 2),
            "n_tokens": len(toks),
        })

    # Compute summary stats
    def stats(xs):
        ys = sorted(xs)
        n = len(ys)
        return {
            "mean": round(sum(ys) / n, 2),
            "p50": round(ys[n // 2] if n % 2 == 1 else (ys[n // 2 - 1] + ys[n // 2]) / 2, 2),
            "p90": round(ys[min(n - 1, int(0.9 * (n - 1) + 0.9999))], 2),
            "max": round(ys[-1], 2),
            "min": round(ys[0], 2),
        }

    out = {
        "label": args.label,
        "lib_dir": lib_dir,
        "load_ms": round(load_ms, 1),
        "vmhwm_mib": round(get_vmhwm_mib(), 1),
        "interleaved_warmup_ms": stats(warmup_ms_list),
        "interleaved_warmup_list": warmup_ms_list,
        "e2e_pattern_ms": stats([t["wall_ms"] for t in turns]),
        "e2e_pattern_rtf_mean": round(sum(t["rtf"] for t in turns) / len(turns), 4),
        "warm_steady_ms": stats([w["med_ms"] for w in warm_repeats]),
        "turns": turns,
        "warm_repeats": warm_repeats,
        "duration_sweep": sweep,
    }
    Path(args.out_json).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_stage_decode(stderr_path: Path):
    # Matches: [qwen3-asr] samples=N stage=Xms decode=Yms total=Zms
    pat = re.compile(r"samples=(\d+)\s+stage=([0-9.]+)(ms|s|µs|ns)\s+decode=([0-9.]+)(ms|s|µs|ns)\s+total=([0-9.]+)(ms|s|µs|ns)")
    def to_ms(val, unit):
        v = float(val)
        if unit == "s":
            return v * 1000.0
        if unit == "µs":
            return v / 1000.0
        if unit == "ns":
            return v / 1e6
        return v
    rows = []
    for line in stderr_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = pat.search(line)
        if m:
            rows.append({
                "samples": int(m.group(1)),
                "stage_ms": round(to_ms(m.group(2), m.group(3)), 2),
                "decode_ms": round(to_ms(m.group(4), m.group(5)), 2),
                "total_ms": round(to_ms(m.group(6), m.group(7)), 2),
            })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--label", default="")
    ap.add_argument("--lib-dir", default="")
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()

    if args.worker:
        worker(args)
        return

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    candidates = [
        ("asr_r4", str(ROOT / "builds/asr_r4/lib")),
        ("asr_sota", str(ROOT / "builds/asr_sota/lib")),
    ]
    results = {}
    for label, lib_dir in candidates:
        out_json = OUT_DIR / f"{label}.json"
        err_log = OUT_DIR / f"{label}.stderr.log"
        print(f"=== Running {label} ({lib_dir}) ===", flush=True)
        with err_log.open("w", encoding="utf-8") as ef:
            subprocess.run(
                [PY, str(Path(__file__).resolve()), "--worker", "--label", label, "--lib-dir", lib_dir, "--out-json", str(out_json)],
                stderr=ef,
                check=True,
            )
        data = json.loads(out_json.read_text(encoding="utf-8"))
        timings = parse_stage_decode(err_log)
        # First 4 are warmup, next 12 are the live E2E pattern (alternating warmup_buf + real clip)
        real_timings = [r for r in timings if r["samples"] > 1600]
        # Skip the initial full-shape warmup (1st real)
        e2e_rows = real_timings[1:13]
        if len(e2e_rows) == 12:
            for t, r in zip(data["turns"], e2e_rows):
                exp_samples = int(round(t["audio_s"] * 16000))
                assert abs(r["samples"] - exp_samples) <= 2, (
                    f"{label} {t['name']}: timing sample mismatch {r['samples']} vs {exp_samples}"
                )
                t["stage_ms"] = r["stage_ms"]
                t["decode_ms"] = r["decode_ms"]
                t["total_ms_rust"] = r["total_ms"]
                n_dec = max(t["n_tokens"] - 1, 1)
                t["tpot_ms"] = round(r["decode_ms"] / n_dec, 2)
                t["mbu_pct_102p4"] = round((ASR_DECODE_BYTES_GB / (r["decode_ms"] / n_dec / 1000.0)) / ORIN_NX_PEAK_BW_GBS * 100.0, 1)
            data["e2e_stage_mean_ms"] = round(sum(r["stage_ms"] for r in e2e_rows) / 12, 2)
            data["e2e_decode_mean_ms"] = round(sum(r["decode_ms"] for r in e2e_rows) / 12, 2)
            tpots = [t["tpot_ms"] for t in data["turns"] if t["n_tokens"] > 1]
            if tpots:
                data["decode_tpot_mean_ms"] = round(sum(tpots) / len(tpots), 2)
                bw = ASR_DECODE_BYTES_GB / (data["decode_tpot_mean_ms"] / 1000.0)
                data["decode_bw_gbs"] = round(bw, 2)
                data["decode_mbu_pct_102p4"] = round(bw / ORIN_NX_PEAK_BW_GBS * 100.0, 1)
        out_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        results[label] = data

    # Parity check
    base = results["asr_r4"]
    cand = results["asr_sota"]
    exact_tok = 0
    exact_txt = 0
    mismatches = []
    for bt, ct in zip(base["turns"], cand["turns"]):
        ok_tok = bt["token_ids"] == ct["token_ids"]
        ok_txt = bt["text"] == ct["text"]
        if ok_tok:
            exact_tok += 1
        if ok_txt:
            exact_txt += 1
        if not (ok_tok and ok_txt):
            mismatches.append({"name": bt["name"], "base": bt["text"], "cand": ct["text"]})

    summary = {
        "parity_exact_tokens": f"{exact_tok}/12",
        "parity_exact_text": f"{exact_txt}/12",
        "mismatches": mismatches,
        "asr_r4": {
            "e2e_pattern_ms": base["e2e_pattern_ms"],
            "interleaved_warmup_ms": base.get("interleaved_warmup_ms"),
            "warm_steady_ms": base["warm_steady_ms"],
            "stage_mean_ms": base.get("e2e_stage_mean_ms"),
            "decode_mean_ms": base.get("e2e_decode_mean_ms"),
            "decode_tpot_mean_ms": base.get("decode_tpot_mean_ms"),
            "decode_bw_gbs": base.get("decode_bw_gbs"),
            "decode_mbu_pct_102p4": base.get("decode_mbu_pct_102p4"),
            "vmhwm_mib": base["vmhwm_mib"],
            "load_ms": base["load_ms"],
            "duration_sweep": base["duration_sweep"],
        },
        "asr_sota": {
            "e2e_pattern_ms": cand["e2e_pattern_ms"],
            "interleaved_warmup_ms": cand.get("interleaved_warmup_ms"),
            "warm_steady_ms": cand["warm_steady_ms"],
            "stage_mean_ms": cand.get("e2e_stage_mean_ms"),
            "decode_mean_ms": cand.get("e2e_decode_mean_ms"),
            "decode_tpot_mean_ms": cand.get("decode_tpot_mean_ms"),
            "decode_bw_gbs": cand.get("decode_bw_gbs"),
            "decode_mbu_pct_102p4": cand.get("decode_mbu_pct_102p4"),
            "vmhwm_mib": cand["vmhwm_mib"],
            "load_ms": cand["load_ms"],
            "duration_sweep": cand["duration_sweep"],
        },
    }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if exact_tok != 12 or exact_txt != 12:
        sys.exit(1)


if __name__ == "__main__":
    main()
