#!/usr/bin/env python3
"""Same-board Orin NX INT8 A/B matrix for official Qwen-TTS clone_1 voicepacks.

Strictly serial (one subprocess per arm, zero concurrent GPU residency on 16GB NX).
Measures across the exact 25 E2E clauses from r4d:
  - Native EOS completion rate (must be 25/25)
  - First-chunk latency & overall RTF (synth-only)
  - Upgraded 100 ms subharmonic-corrected F0 & 16-band timbre drift (audit_voice_quality.py)
  - Same-board asr_sota readback CER on all 12 stitched turns (verifies crisp "晴朗" etc.)
Saves 24 kHz PCM16 WAVs per arm under OUT_DIR/<label>/wavs/q*.wav for direct ear listening.
"""
from __future__ import annotations

import argparse
import json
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
OUT_DIR = Path(os.environ.get("RUN_DIR", str(ROOT / "runs/qwen_vp_ablation")))

# Exact 12 turns from r4d/voice.jsonl (25 clauses)
TURNS_PERIOD = [
    ["今天天气晴朗。", "公园里空气清新，是个很好的散步时机。", "建议带上水壶和防晒用品，注意保持水分和防晒哦！"],
    ["推荐《小王子》。", "这本书能帮你平静心情，适合睡前阅读。"],
    ["一加一等于二。", "这是数学的基本规则。"],
    ["杭州有很多好玩的景点。", "比如西湖、灵隐寺和龙井村。"],
    ["保持规律作息。", "睡前避免电子设备，可以尝试深呼吸放松。"],
    ["为什么小鸟飞不起来？", "因为它没有翅膀。"],
    ["我是MiniCPM系列模型。", "由面壁智能（ModelBest）和OpenBMB开源社区开发。"],
    ["夏天吃西瓜最好。", "因为它能解暑降温，还能补充水分。"],
    ["学习英语可以多听多说。", "多看英文材料，保持每天练习的习惯。"],
    ["周末在家可以看书。", "听音乐或者做手工，这些活动能让你放松心情。"],
    ["刚才你问的是，今天适合去公园散步吗？", "这个问题。"],
    ["不客气。", "再见！"],
]

TURNS_COMMA = [
    ["今天天气晴朗，", "公园里空气清新，是个很好的散步时机。", "建议带上水壶和防晒用品，注意保持水分和防晒哦！"],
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
    ["不客气，", "再见！"],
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

    turns = TURNS_COMMA if cfg.get("comma") else TURNS_PERIOD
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
    consec_no_eos = 0
    aborted = False

    for ti, clauses in enumerate(turns):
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
        "comma": bool(cfg.get("comma")),
        "eos_ok": eos_ok,
        "tot_clauses": tot_clauses,
        "eos_rate": f"{eos_ok}/{tot_clauses}",
        "first_chunk_mean_ms": round(float(np.mean(first_chunks)), 1) if first_chunks else None,
        "mean_lead_sil_ms": round(float(np.mean(lead_sils)), 1) if lead_sils else None,
        "max_lead_sil_ms": round(float(np.max(lead_sils)), 1) if lead_sils else None,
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
            with wave.open(t["wav"], "rb") as wf:
                sr = wf.getframerate()
                x = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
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
        "APXINF_QWEN3TTS_CODEC_BUCKETS": "4,16,28",
        "APXINF_QWEN3TTS_CODEC_OVERLAP": "0",
        "APXINF_QWEN3TTS_CODEC_SHARED_BUCKET": "28",
        "APXINF_QWEN3TTS_MAX_WINDOW": "3",
        "APXINF_QWEN3TTS_PREFILL_BUCKET": "16",
        "APXINF_QWEN3TTS_STREAM_FRAMES": "1",
        "APXINF_TTS_BF16_GRID": "8",
        "APXINF_TTS_BF16_PERSIST_KV4": "1",
        "APXINF_TTS_I8_GRID": "32",
        "APXINF_TTS_PRED_W8A16": "0",
        "APXINF_TTS_PREFILL_GRAPH_BUCKETS": "4",
        "APXINF_QWEN3TTS_PREDICTOR_SAMPLE": "0",
        "APXINF_QWEN3TTS_SAMPLE_SEED": "1234",
        "APXINF_QWEN3TTS_SAMPLE_REPETITION": "1.05",
    }

    vp_pad560 = str(ROOT / "builds/vp_qwen_clone1_pad560")
    vp_pad640 = str(ROOT / "builds/vp_qwen_clone1_pad640")
    vp_comma240 = str(ROOT / "builds/vp_qwen_clone1_comma240")

    arms = [
        {"label": "pad560_t080_k45", "vp": vp_pad560, "comma": True,
         "env": {**common, "APXINF_QWEN3TTS_SAMPLE": "1", "APXINF_QWEN3TTS_SAMPLE_TOP_K": "45", "APXINF_QWEN3TTS_SAMPLE_TEMPERATURE": "0.80", "APXINF_QWEN3TTS_TURN_CONTINUE": "0"}},
        {"label": "pad640_t085_k50", "vp": vp_pad640, "comma": True,
         "env": {**common, "APXINF_QWEN3TTS_SAMPLE": "1", "APXINF_QWEN3TTS_SAMPLE_TOP_K": "50", "APXINF_QWEN3TTS_SAMPLE_TEMPERATURE": "0.85", "APXINF_QWEN3TTS_TURN_CONTINUE": "0"}},
        {"label": "comma240_t080_k45", "vp": vp_comma240, "comma": True,
         "env": {**common, "APXINF_QWEN3TTS_SAMPLE": "1", "APXINF_QWEN3TTS_SAMPLE_TOP_K": "45", "APXINF_QWEN3TTS_SAMPLE_TEMPERATURE": "0.80", "APXINF_QWEN3TTS_TURN_CONTINUE": "0"}},
        {"label": "pad640_t085_k50_cont", "vp": vp_pad640, "comma": True,
         "env": {**common, "APXINF_QWEN3TTS_SAMPLE": "1", "APXINF_QWEN3TTS_SAMPLE_TOP_K": "50", "APXINF_QWEN3TTS_SAMPLE_TEMPERATURE": "0.85", "APXINF_QWEN3TTS_TURN_CONTINUE": "1"}},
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

    # Audit every arm using audit_voice_quality.py
    summary = {}
    audit_py = str(ROOT / "tts/audit_voice_quality.py")
    for label in labels:
        d = json.loads((OUT_DIR / label / "result.json").read_text(encoding="utf-8"))
        aud_rc = subprocess.run(
            [sys.executable, audit_py, "--json", str(OUT_DIR / label / "wavs")],
            capture_output=True, text=True,
        )
        # Fallback if audit script expects wav paths directly
        if aud_rc.returncode != 0:
            wavs = sorted(str(p) for p in (OUT_DIR / label / "wavs").glob("q*.wav"))
            aud_rc = subprocess.run([sys.executable, audit_py, *wavs], capture_output=True, text=True)
        summary[label] = {
            "eos_rate": d["eos_rate"],
            "first_chunk_mean_ms": d["first_chunk_mean_ms"],
            "mean_lead_sil_ms": d.get("mean_lead_sil_ms"),
            "max_lead_sil_ms": d.get("max_lead_sil_ms"),
            "total_audio_s": d.get("total_audio_s"),
            "overall_rtf": d["overall_rtf"],
            "asr_cer": d.get("asr_cer"),
            "asr_ed_total": d.get("asr_ed_total"),
            "q00_hyp": d.get("q00_hyp"),
            "audit_tail": "\n".join(aud_rc.stdout.strip().splitlines()[-3:]),
        }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
