#!/usr/bin/env python3
"""Same-board Orin NX BF16 ablation for f02 voicepack + punctuation fixes.

Strictly serial (one subprocess per arm, zero concurrent GPU residency on 16GB NX).
Evaluates the exact 25 E2E clauses from r4d with BOTH TTS_PRESERVE_COMMA=1 and
TTS_SOFTEN_BANG=1 across 4 arms:
  1. f02_raw_bf16_t055     (vp_f02_nat,           T=0.55, TOP_K=30)
  2. f02_pad80_bf16_t055   (vp_f02_clean_pad80,   T=0.55, TOP_K=30)
  3. f02_pad80_bf16_t065   (vp_f02_clean_pad80,   T=0.65, TOP_K=35)
  4. f02_comma80_bf16_t055 (vp_f02_clean_comma80, T=0.55, TOP_K=30)

Measures per arm:
  - Native EOS completion rate (x/25)
  - First-chunk latency mean & overall RTF (synth-only)
  - Mean/max leading-silence ms
  - q00 100 ms max F0 (100-350 Hz voiced windows, first-strong-peak autocorrelation)
  - Same-board asr_sota readback CER on all 12 stitched turns (x/278)
Saves 12 stitched 24 kHz PCM16 WAVs per arm under OUT_DIR/<label>/wavs/q00..q11.wav
and writes OUT_DIR/summary.json.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path("/home/wwxq/apxopt/results/nx_eval_953de4")
PY = "/home/wwxq/Projects/users/wangchaofan/apxinf-voice/.venv/bin/python"
TTS_MODEL_DIR = "/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8"
TTS_LIB = str(ROOT / "builds/tts_sota/lib")
ASR_LIB = str(ROOT / "builds/asr_sota/lib")
ASR_MODEL = "/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf"
ASR_TOK = "/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-hf"
ASR_PY_ROOT = str(ROOT / "apps/Joint81/python")
OUT_DIR = Path(os.environ.get("RUN_DIR", str(ROOT / "runs/f02_fix_ablation")))

# Exact 12 turns (25 clauses) from r4d/voice.jsonl with TTS_PRESERVE_COMMA=1
# ("今天天气晴朗，", "不客气，") AND TTS_SOFTEN_BANG=1 ("...防晒哦。", "再见。").
TURNS_SOFT = [
    ["今天天气晴朗，", "公园里空气清新，是个很好的散步时机。", "建议带上水壶和防晒用品，注意保持水分和防晒哦。"],
    ["推荐《小王子》，", "这本书能帮你平静心情，适合睡前阅读。"],
    ["一加一等于二，", "这是数学的基本规则。"],
    ["杭州有很多好玩的景点，", "比如西湖、灵隐寺和龙井村。"],
    ["保持规律作息，", "睡前避免电子设备，可以尝试深呼吸放松。"],
    ["为什么小鸟飞不起来？", "因为它没有翅膀。"],
    ["我是MiniCPM系列模型，", "由面壁智能（ModelBest）和OpenBMB开源社区开发。"],
    ["夏天吃西瓜最好，", "因为它能解暑降温，还能补充水分。"],
    ["学习英语可以多听多说，", "多看英文材料，保持每天练习的习惯。"],
    ["周末在家可以看书，", "听音乐或者做手工，这些活动能让你放松心情。"],
    ["刚才你问的是，今天适合去公园散步吗？", "这个问题。"],
    ["不客气，", "再见。"],
]


def save_wav(path: Path, samples: np.ndarray, sr: int = 24000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    i16 = (pcm * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(i16.tobytes())


def load_wav_f32(path: Path) -> tuple[int, np.ndarray]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    return sr, x


def norm_zh(text: str) -> str:
    return re.sub(r"[\s，。！？；：、,.!?;:\"'“”‘’（）()《》【】\[\]\-—…]+", "", text).lower()


def edit_dist(a: str, b: str) -> int:
    dp = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev = dp[0]
        dp[0] = i
        for j, cb in enumerate(b, 1):
            cur = dp[j]
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + (ca != cb))
            prev = cur
    return dp[-1]


def budget_s(text: str) -> float:
    return min(20.0, 1.0 + 0.6 * len(text.strip()))


def win100_f0_100_350(sig: np.ndarray, sr: int) -> dict:
    """100 ms voiced-window F0 scan (100-350 Hz) via first-strong-peak autocorrelation."""
    step = max(1, int(0.10 * sr))
    lo = max(1, int(math.ceil(sr / 350.0)))
    hi = min(step - 2, int(sr / 100.0))
    if sig.size < step or lo >= hi:
        return {"max_f0_hz": 0.0, "med_f0_hz": 0.0, "voiced_windows": 0}
    fvals: list[float] = []
    for i in range(0, sig.size - step + 1, step):
        seg = sig[i:i + step]
        rms = float(np.sqrt(np.mean(seg * seg)))
        if rms <= 0.02:
            continue
        s0 = seg - float(np.mean(seg))
        nfft = 1 << int(math.ceil(math.log2(step * 2)))
        ft = np.fft.rfft(s0, nfft)
        ac = np.fft.irfft(ft * np.conj(ft), nfft)[:step]
        if ac[0] <= 1e-9:
            continue
        ac = ac / ac[0]
        seg_ac = ac[lo:hi + 1]
        gmax = float(seg_ac.max())
        if gmax <= 0.40:
            continue
        thr = max(0.45, 0.85 * gmax)
        best = lo + int(np.argmax(seg_ac))
        for idx in range(lo + 1, hi):
            if ac[idx] >= thr and ac[idx] >= ac[idx - 1] and ac[idx] >= ac[idx + 1]:
                best = idx
                break
        f0 = sr / float(best)
        if 100.0 <= f0 <= 350.0:
            fvals.append(f0)
    if not fvals:
        return {"max_f0_hz": 0.0, "med_f0_hz": 0.0, "voiced_windows": 0}
    arr = np.asarray(fvals, dtype=np.float32)
    return {
        "max_f0_hz": round(float(np.max(arr)), 1),
        "med_f0_hz": round(float(np.median(arr)), 1),
        "voiced_windows": int(arr.size),
    }


def run_tts_worker(cfg: dict, out_json: Path) -> None:
    os.environ.update(cfg["env"])
    os.environ["APXINF_QWEN3TTS_VOICEPACK"] = cfg["vp"]
    sys.path.insert(0, TTS_LIB)
    import apxinf_py

    runner = apxinf_py.SpeechRunner.from_pretrained(
        TTS_MODEL_DIR, device="cuda:0", model_name="cuda_qwen3_tts"
    )
    os.environ.pop("APXINF_QWEN3TTS_REQ_CONTINUE", None)
    runner.speak_stream(
        "你好，我是你的语音助手，很高兴为你提供帮助。",
        lambda _c: None,
        max_seconds=budget_s("你好，我是你的语音助手，很高兴为你提供帮助。"),
    )

    use_cont = cfg["env"].get("APXINF_QWEN3TTS_TURN_CONTINUE") == "1"
    wav_dir = out_json.parent / "wavs"
    wav_dir.mkdir(parents=True, exist_ok=True)
    results = []
    eos_ok = 0
    tot_clauses = 0
    tot_wall = 0.0
    tot_audio = 0.0
    first_chunks = []
    lead_sils = []
    q00_f0 = {"max_f0_hz": 0.0, "med_f0_hz": 0.0, "voiced_windows": 0}
    consec_no_eos = 0
    aborted = False

    for ti, clauses in enumerate(TURNS_SOFT):
        if aborted:
            break
        turn_pcm = []
        turn_meta = []
        for ci, text in enumerate(clauses):
            if use_cont and ci > 0:
                os.environ["APXINF_QWEN3TTS_REQ_CONTINUE"] = "1"
            else:
                os.environ.pop("APXINF_QWEN3TTS_REQ_CONTINUE", None)
            if ci == 0:
                os.environ["APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE"] = "1,1,1,1,2,3"
            else:
                os.environ["APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE"] = "default"
            chunks = []
            stamps = []
            t0 = time.perf_counter()

            def sink(arr):
                stamps.append((time.perf_counter() - t0) * 1000.0)
                chunks.append(np.asarray(arr, dtype=np.float32).copy())

            info = runner.speak_stream(text, sink, max_seconds=budget_s(text))
            wall = time.perf_counter() - t0
            os.environ.pop("APXINF_QWEN3TTS_REQ_CONTINUE", None)
            os.environ.pop("APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE", None)

            audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
            dur = len(audio) / 24000.0
            # Leading silence: first 10 ms frame with RMS > 0.015
            hop = 240
            n_hop = len(audio) // hop
            lead_ms = dur * 1000.0
            for hi in range(n_hop):
                seg = audio[hi * hop:(hi + 1) * hop]
                if float(np.sqrt(np.mean(seg * seg))) > 0.015:
                    lead_ms = hi * 10.0
                    break
            lead_sils.append(lead_ms)
            ok = bool(info.get("complete"))
            eos_ok += int(ok)
            consec_no_eos = 0 if ok else consec_no_eos + 1
            tot_clauses += 1
            tot_wall += wall
            tot_audio += dur
            if consec_no_eos >= 4:
                aborted = True
                break
            if ci == 0 and stamps:
                first_chunks.append(stamps[0])
            turn_pcm.append(audio)
            turn_meta.append({
                "clause": ci,
                "text": text,
                "complete": ok,
                "dur_s": round(dur, 3),
                "lead_sil_ms": round(lead_ms, 1),
                "wall_s": round(wall, 3),
                "first_ms": round(stamps[0], 1) if stamps else None,
            })
        if not turn_pcm:
            continue
        # Stitch turn with small 40 ms gap (no silence-trimming) for clean listening
        gap = np.zeros(int(0.04 * 24000), dtype=np.float32)
        parts = []
        for idx, seg in enumerate(turn_pcm):
            if idx > 0:
                parts.append(gap)
            parts.append(seg)
        full = np.concatenate(parts)
        wav_path = wav_dir / f"q{ti:02d}.wav"
        save_wav(wav_path, full, 24000)
        if ti == 0:
            q00_f0 = win100_f0_100_350(full, 24000)
        results.append({
            "turn": f"q{ti:02d}",
            "ref_text": "".join(clauses),
            "wav": str(wav_path),
            "dur_s": round(len(full) / 24000.0, 3),
            "clauses": turn_meta,
        })

    out = {
        "label": cfg["label"],
        "vp": cfg["vp"],
        "env_overrides": {
            "APXINF_QWEN3TTS_SAMPLE_TEMPERATURE": cfg["env"].get("APXINF_QWEN3TTS_SAMPLE_TEMPERATURE"),
            "APXINF_QWEN3TTS_SAMPLE_TOP_K": cfg["env"].get("APXINF_QWEN3TTS_SAMPLE_TOP_K"),
        },
        "eos_ok": eos_ok,
        "tot_clauses": tot_clauses,
        "eos_rate": f"{eos_ok}/{tot_clauses}",
        "first_chunk_mean_ms": round(float(np.mean(first_chunks)), 1) if first_chunks else None,
        "mean_lead_sil_ms": round(float(np.mean(lead_sils)), 1) if lead_sils else None,
        "max_lead_sil_ms": round(float(np.max(lead_sils)), 1) if lead_sils else None,
        "q00_win100_f0_max_hz": q00_f0["max_f0_hz"],
        "q00_win100_f0_med_hz": q00_f0["med_f0_hz"],
        "q00_win100_voiced_windows": q00_f0["voiced_windows"],
        "total_audio_s": round(tot_audio, 2),
        "total_wall_s": round(tot_wall, 2),
        "overall_rtf": round(tot_wall / max(tot_audio, 1e-6), 4),
        "turns": results,
    }
    out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


def run_asr_worker(labels: list[str]) -> None:
    os.environ["APXINF_ASR_TIED_EMBED"] = "1"
    os.environ["APXINF_ASR_PACKED_GEMV"] = "lm_single"
    os.environ["APXINF_QWEN3ASR_OPT"] = "1"
    os.environ["APXINF_QWEN3ASR_FRONTEND_OPT"] = "1"
    os.environ["APXINF_QWEN3ASR_GRAPH"] = "1"
    os.environ["APXINF_ASR_HOST_FAST"] = "1"
    sys.path.insert(0, ASR_LIB)
    sys.path.insert(0, ASR_PY_ROOT)
    from apxinf.policies.impls.qwen3_asr import Qwen3AsrPolicy  # type: ignore

    policy = Qwen3AsrPolicy.from_pretrained(
        ASR_MODEL, device="cuda:0", autotune=False, language="Chinese", tokenizer_dir=ASR_TOK
    )
    policy.transcribe(np.zeros(1600, dtype=np.float32), language="Chinese", max_new_tokens=1)

    for label in labels:
        rpath = OUT_DIR / label / "result.json"
        d = json.loads(rpath.read_text(encoding="utf-8"))
        ed_tot = 0
        ref_tot = 0
        q00_hyp = ""
        for t in d["turns"]:
            sr, x = load_wav_f32(Path(t["wav"]))
            if sr != 16000:
                n_out = int(round(x.size * 16000.0 / sr))
                xp = np.linspace(0, x.size - 1, num=x.size, dtype=np.float32)
                x_new = np.linspace(0, x.size - 1, num=n_out, dtype=np.float32)
                x = np.interp(x_new, xp, x).astype(np.float32)
            out = policy.transcribe(x, language="Chinese", max_new_tokens=160)
            hyp = str(out["text"])
            t["hyp"] = hyp
            rn = norm_zh(t["ref_text"])
            hn = norm_zh(hyp)
            ed = edit_dist(rn, hn)
            t["ed"] = ed
            t["ref_len"] = len(rn)
            ed_tot += ed
            ref_tot += len(rn)
            if t["turn"] == "q00":
                q00_hyp = hyp
        d["asr_ed_total"] = f"{ed_tot}/{ref_tot}"
        d["asr_cer"] = round(ed_tot / max(ref_tot, 1), 4)
        d["q00_hyp"] = q00_hyp
        rpath.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--tts-worker", action="store_true")
    p.add_argument("--asr-worker", action="store_true")
    p.add_argument("--cfg-json", default="")
    p.add_argument("--out-json", default="")
    p.add_argument("--labels-json", default="")
    args = p.parse_args()

    if args.tts_worker:
        run_tts_worker(json.loads(args.cfg_json), Path(args.out_json))
        return
    if args.asr_worker:
        run_asr_worker(json.loads(args.labels_json))
        return

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    common = {
        "APXINF_TTS_PRED_W8A16": "0",
        "APXINF_QWEN3TTS_PREDICTOR_SAMPLE": "0",
        "APXINF_TTS_BF16_PERSIST_KV4": "1",
        "APXINF_QWEN3TTS_SAMPLE": "1",
        "APXINF_QWEN3TTS_SAMPLE_SEED": "1234",
        "APXINF_QWEN3TTS_CODEC_BUCKETS": "4,16,28",
        "APXINF_QWEN3TTS_CODEC_OVERLAP": "0",
        "APXINF_QWEN3TTS_CODEC_SHARED_BUCKET": "28",
        "APXINF_QWEN3TTS_MAX_WINDOW": "3",
        "APXINF_QWEN3TTS_PREFILL_BUCKET": "16",
        "APXINF_QWEN3TTS_STREAM_FRAMES": "1",
        "APXINF_TTS_BF16_GRID": "8",
        "APXINF_TTS_I8_GRID": "32",
        "APXINF_TTS_PREFILL_GRAPH_BUCKETS": "4",
        "APXINF_QWEN3TTS_TURN_CONTINUE": "0",
        "APXINF_QWEN3TTS_TIMING": "1",
    }

    vp_raw = str(ROOT / "builds/vp_f02_nat")
    vp_pad80 = str(ROOT / "builds/vp_f02_clean_pad80")
    vp_comma80 = str(ROOT / "builds/vp_f02_clean_comma80")

    arms = [
        {
            "label": "f02_raw_bf16_t055",
            "vp": vp_raw,
            "env": {**common, "APXINF_QWEN3TTS_SAMPLE_TEMPERATURE": "0.55", "APXINF_QWEN3TTS_SAMPLE_TOP_K": "30"},
        },
        {
            "label": "f02_pad80_bf16_t055",
            "vp": vp_pad80,
            "env": {**common, "APXINF_QWEN3TTS_SAMPLE_TEMPERATURE": "0.55", "APXINF_QWEN3TTS_SAMPLE_TOP_K": "30"},
        },
        {
            "label": "f02_pad80_bf16_t065",
            "vp": vp_pad80,
            "env": {**common, "APXINF_QWEN3TTS_SAMPLE_TEMPERATURE": "0.65", "APXINF_QWEN3TTS_SAMPLE_TOP_K": "35"},
        },
        {
            "label": "f02_comma80_bf16_t055",
            "vp": vp_comma80,
            "env": {**common, "APXINF_QWEN3TTS_SAMPLE_TEMPERATURE": "0.55", "APXINF_QWEN3TTS_SAMPLE_TOP_K": "30"},
        },
    ]

    for arm in arms:
        adir = OUT_DIR / arm["label"]
        adir.mkdir(parents=True, exist_ok=True)
        out_json = adir / "result.json"
        err_log = adir / "stderr.log"
        print(f"=== Running {arm['label']} ===", flush=True)
        with err_log.open("w", encoding="utf-8") as ef:
            subprocess.run(
                [PY, str(Path(__file__).resolve()), "--tts-worker",
                 "--cfg-json", json.dumps(arm), "--out-json", str(out_json)],
                stderr=ef,
                check=True,
            )

    labels = [a["label"] for a in arms]
    print("=== Running same-board asr_sota CER readback ===", flush=True)
    subprocess.run(
        [PY, str(Path(__file__).resolve()), "--asr-worker", "--labels-json", json.dumps(labels)],
        check=True,
    )

    summary = {}
    for label in labels:
        d = json.loads((OUT_DIR / label / "result.json").read_text(encoding="utf-8"))
        q00_wav = OUT_DIR / label / "wavs" / "q00.wav"
        q00_f0 = win100_f0_100_350(*load_wav_f32(q00_wav)[::-1]) if q00_wav.exists() else {
            "max_f0_hz": 0.0, "med_f0_hz": 0.0, "voiced_windows": 0
        }
        summary[label] = {
            "vp": d["vp"],
            "eos_rate": d["eos_rate"],
            "asr_ed_total": d.get("asr_ed_total"),
            "asr_cer": d.get("asr_cer"),
            "first_chunk_mean_ms": d["first_chunk_mean_ms"],
            "mean_lead_sil_ms": d.get("mean_lead_sil_ms"),
            "max_lead_sil_ms": d.get("max_lead_sil_ms"),
            "q00_win100_f0_max_hz": q00_f0["max_f0_hz"],
            "q00_win100_f0_med_hz": q00_f0["med_f0_hz"],
            "q00_win100_voiced_windows": q00_f0["voiced_windows"],
            "total_audio_s": d.get("total_audio_s"),
            "overall_rtf": d["overall_rtf"],
            "q00_hyp": d.get("q00_hyp"),
        }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
