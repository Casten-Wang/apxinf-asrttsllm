#!/usr/bin/env python3
"""Official same-board Orin NX single-model TTS SOTA benchmark & quality gate.

Compares serially (one process at a time — strict OOM safety on 16GB NX):
  1. tts_r4_vp17_base       (builds/tts_r4/lib, vp_17, default 0.9/0.9, j81e 33 clauses)
  2. tts_sota_bf16_f02      (builds/tts_sota/lib, vp_f02_clean_pad80, PERSIST_KV4=1, PRED_W8A16=0, PRED=0, T=0.55, K=30, merged 14 clauses)
  3. tts_sota_w8a16_f02     (builds/tts_sota/lib, vp_f02_clean_pad80, PERSIST_KV4=1, PRED_W8A16=1, PRED=0, T=0.55, K=30, merged 14 clauses)

Then runs ASR readback CER in a SEPARATE subprocess using builds/asr_sota/lib
(so TTS and ASR are never resident simultaneously during single-model eval).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import wave
from pathlib import Path
import time
import numpy as np

ROOT = Path("/home/wwxq/apxopt/results/nx_eval_953de4")
PY = "/home/wwxq/Projects/users/wangchaofan/apxinf-voice/.venv/bin/python"
TTS_MODEL_DIR = "/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8"
VP_17 = "/home/wwxq/.nx16g/vp_17"
VP_F02 = str(ROOT / "builds/vp_f02_clean_pad80")
ASR_LIB = str(ROOT / "builds/asr_sota/lib")
ASR_MODEL = "/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf"
ASR_TOK = "/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-hf"
ASR_PY_ROOT = str(ROOT / "apps/Joint81/python")
OUT_DIR = Path(os.environ.get("RUN_DIR", str(ROOT / "runs/sota_tts")))

ORIN_NX_PEAK_BW_GBS = 102.4

# Exact j81e 12 Feishu replies (merged 14 clauses vs exact 33 clauses)
REPLIES_MERGED = [
    ["今天天气晴朗，公园里空气清新，是个很好的散步时机。", "建议带上水壶和防晒用品，注意保持水分和防晒哦。"],
    ["推荐《小王子》，这本书能让人平静下来，适合睡前阅读。"],
    ["一加一等于二，这是数学的基本规则。"],
    ["杭州有很多好玩的景点，比如西湖、灵隐寺和龙井村。"],
    ["保持规律作息、减少睡前屏幕时间、营造舒适睡眠环境，这些方法有助于改善睡眠质量。"],
    ["为什么小鸟飞不起来？", "因为它没有翅膀。"],
    ["我是MiniCPM系列模型，由面壁智能和OpenBMB开源社区开发。"],
    ["夏天吃西瓜最好，因为它清凉解暑，还能补充水分。"],
    ["多听多说，多读多写，坚持每天练习，效果会更好。"],
    ["周末在家可以看书、看电影、做家务或者学习新技能，保持生活充实。"],
    ["您刚才问的是今天适合去公园散步吗，这个问题。"],
    ["不客气，再见！"],
]

REPLIES_J81E_CLAUSES = [
    ["今天天气晴朗。", "公园里空气清新，", "是个很好的散步时机。", "建议带上水壶和防晒用品，", "注意保持水分和防晒哦！"],
    ["推荐《小王子》。", "这本书能让人平静下来，", "适合睡前阅读。"],
    ["一加一等于二，", "这是数学的基本规则。"],
    ["杭州有很多好玩的景点，", "比如西湖、灵隐寺和龙井村。"],
    ["保持规律作息、", "减少睡前屏幕时间、", "营造舒适睡眠环境，", "这些方法有助于改善睡眠质量。"],
    ["为什么小鸟飞不起来？", "因为它没有翅膀。"],
    ["我是MiniCPM系列模型，", "由面壁智能（ModelBest）", "和OpenBMB开源社区开发。"],
    ["夏天吃西瓜最好，", "因为它清凉解暑，", "还能补充水分。"],
    ["多听多说，", "多读多写，", "坚持每天练习，", "效果会更好。"],
    ["周末在家可以看书、", "看电影、做家务或者学习新技能，", "保持生活充实。"],
    ["您刚才问的是", "“今天适合去公园散步吗？”", "这个问题。"],
    ["不客气，", "再见！"],
]


def norm_zh(s: str) -> str:
    return re.sub(r"[\s，。！？、；：“”‘’（）()《》,.!?;:\"'`\-—]+", "", s).lower()


def levenshtein(a: str, b: str) -> int:
    m, n = len(a), len(b)
    dp = list(range(n + 1))
    for i in range(1, m + 1):
        prev, dp[0] = dp[0], i
        for j in range(1, n + 1):
            cur = dp[j]
            cost = 0 if a[i - 1] == b[j - 1] else 1
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + cost)
            prev = cur
    return dp[n]


def get_vmhwm_mib() -> float:
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    return 0.0


def save_wav(path: Path, pcm_i16: np.ndarray, sr: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm_i16.astype("<i2").tobytes())


def parse_timing_log(log_path: Path):
    rows = []
    for line in log_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if "pred=" not in line or "frames=" not in line:
            continue
        try:
            m = {k: float(re.search(k + r"=([0-9.]+)", line).group(1))
                 for k in ("prefill", "decode", "codec", "frames", "pred", "talker", "first_chunk", "first_frame")}
            if m["frames"] > 0:
                rows.append(m)
        except Exception:
            continue
    if len(rows) > 1:
        rows = rows[1:]  # drop warmup
    if not rows:
        return {}
    tot_f = sum(r["frames"] for r in rows)
    return {
        "clauses_parsed": len(rows),
        "total_frames": int(tot_f),
        "talker_ms_per_frame": round(sum(r["talker"] for r in rows) / tot_f, 2),
        "predictor_ms_per_frame": round(sum(r["pred"] for r in rows) / tot_f, 2),
        "codec_ms_per_frame": round(sum(r["codec"] for r in rows) / tot_f, 2),
        "total_decode_ms_per_frame": round(sum(r["decode"] for r in rows) / tot_f, 2),
        "first_chunk_mean_ms_rust": round(sum(r["first_chunk"] for r in rows) / len(rows), 2),
    }


def tts_worker(args):
    cfg = json.loads(args.cfg_json)
    os.environ["APXINF_QWEN3TTS_CODEC_BUCKETS"] = "4,16,28"
    os.environ["APXINF_QWEN3TTS_CODEC_OVERLAP"] = "0"
    os.environ["APXINF_QWEN3TTS_CODEC_SHARED_BUCKET"] = "28"
    os.environ["APXINF_QWEN3TTS_MAX_WINDOW"] = "3"
    os.environ["APXINF_QWEN3TTS_PREFILL_BUCKET"] = "16"
    os.environ["APXINF_QWEN3TTS_STREAM_FRAMES"] = "1"
    os.environ["APXINF_TTS_BF16_GRID"] = "8"
    os.environ["APXINF_TTS_I8_GRID"] = "32"
    os.environ["APXINF_TTS_PREFILL_GRAPH_BUCKETS"] = "4"
    os.environ["APXINF_QWEN3TTS_TIMING"] = "1"
    for k, v in cfg["env"].items():
        os.environ[k] = str(v)

    sys.path.insert(0, cfg["lib_dir"])
    import apxinf_py  # type: ignore

    t0 = time.perf_counter()
    runner = apxinf_py.SpeechRunner.from_pretrained(TTS_MODEL_DIR, device="cuda:0", model_name="cuda_qwen3_tts")
    sr = int(runner.sample_rate)
    # Warmup streaming path
    runner.speak_stream("你好，我是你的语音助手。", lambda _c: None, max_seconds=8.0)
    load_s = round(time.perf_counter() - t0, 2)

    out_wav_dir = OUT_DIR / cfg["label"] / "wavs"
    out_wav_dir.mkdir(parents=True, exist_ok=True)
    clauses_set = REPLIES_MERGED if cfg["mode"] == "merged" else REPLIES_J81E_CLAUSES

    turn_rows = []
    eos_ok = 0
    eos_total = 0
    tot_audio_s = 0.0
    tot_wav_s = 0.0
    tot_wall_ms = 0.0
    first_chunk_ms_list = []

    for q_idx, clauses in enumerate(clauses_set):
        pcm_parts = []
        clause_stats = []
        turn_wall = 0.0
        turn_synth_s = 0.0
        for c_idx, text in enumerate(clauses):
            chunks = []
            t_c0 = time.perf_counter()
            first_ms = None
            def sink(ch):
                nonlocal first_ms
                arr_f = np.asarray(ch, dtype=np.float32)
                if arr_f.size > 0:
                    if first_ms is None:
                        first_ms = (time.perf_counter() - t_c0) * 1000.0
                    arr = np.round(np.clip(arr_f, -1.0, 1.0) * 32767.0).astype(np.int16)
                    chunks.append(arr.copy())
            budget = max(4.0, min(16.0, len(text) * 0.45 + 3.0))
            res = runner.speak_stream(text, sink, max_seconds=budget)
            c_wall = (time.perf_counter() - t_c0) * 1000.0
            stop = str(res) if res is not None else ""
            is_eos = ("eos" in stop.lower()) or (stop.strip().lower() in ("true", "1"))
            if isinstance(res, dict):
                if "complete" in res:
                    is_eos = bool(res["complete"])
                    stop = "eos" if is_eos else "max_seconds"
                else:
                    stop = str(res.get("stopped_reason", res.get("stop_reason", "")))
                    is_eos = ("eos" in stop.lower())
            elif hasattr(res, "complete"):
                is_eos = bool(getattr(res, "complete"))
                stop = "eos" if is_eos else "max_seconds"
            elif hasattr(res, "stopped_reason"):
                stop = str(getattr(res, "stopped_reason"))
                is_eos = ("eos" in stop.lower())
            eos_total += 1
            if is_eos:
                eos_ok += 1
            pcm_c = np.concatenate(chunks) if chunks else np.empty(0, dtype=np.int16)
            dur_c = pcm_c.size / sr
            if c_idx == 0 and first_ms is not None:
                first_chunk_ms_list.append(first_ms)
            turn_wall += c_wall
            turn_synth_s += dur_c
            pcm_parts.append(pcm_c)
            if c_idx < len(clauses) - 1:
                pcm_parts.append(np.zeros(int(sr * 0.08), dtype=np.int16))
            clause_stats.append({
                "text": text,
                "wall_ms": round(c_wall, 1),
                "first_chunk_ms": round(first_ms, 1) if first_ms is not None else None,
                "audio_s": round(dur_c, 3),
                "eos": is_eos,
                "stopped_reason": stop,
            })
        full_pcm = np.concatenate(pcm_parts) if pcm_parts else np.empty(0, dtype=np.int16)
        wav_path = out_wav_dir / f"q{q_idx:02d}.wav"
        save_wav(wav_path, full_pcm, sr)
        turn_wav_s = full_pcm.size / sr
        tot_audio_s += turn_synth_s
        tot_wav_s += turn_wav_s
        tot_wall_ms += turn_wall
        turn_rows.append({
            "q": f"q{q_idx:02d}",
            "ref_text": "".join(clauses),
            "audio_s": round(turn_synth_s, 3),
            "wav_audio_s": round(turn_wav_s, 3),
            "wall_ms": round(turn_wall, 1),
            "rtf": round((turn_wall / 1000.0) / max(turn_synth_s, 1e-6), 4),
            "clauses": clause_stats,
        })

    import statistics
    out = {
        "label": cfg["label"],
        "mode": cfg["mode"],
        "sr": sr,
        "load_s": load_s,
        "vmhwm_mib": round(get_vmhwm_mib(), 1),
        "eos_rate": f"{eos_ok}/{eos_total}",
        "eos_pct": round(100.0 * eos_ok / max(eos_total, 1), 2),
        "first_chunk_mean_ms": round(sum(first_chunk_ms_list) / max(len(first_chunk_ms_list), 1), 1),
        "first_chunk_p50_ms": round(statistics.median(first_chunk_ms_list), 1) if first_chunk_ms_list else 0.0,
        "total_audio_s": round(tot_audio_s, 2),
        "total_wav_audio_s": round(tot_wav_s, 2),
        "total_wall_s": round(tot_wall_ms / 1000.0, 2),
        "overall_rtf": round((tot_wall_ms / 1000.0) / max(tot_audio_s, 1e-6), 4),
        "overall_rtfx": round(tot_audio_s / max(tot_wall_ms / 1000.0, 1e-6), 2),
        "turns": turn_rows,
    }
    Path(args.out_json).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


def asr_cer_worker(args):
    os.environ["APXINF_ASR_TIED_EMBED"] = "1"
    os.environ["APXINF_ASR_PACKED_GEMV"] = "lm_single"
    os.environ["APXINF_QWEN3ASR_OPT"] = "1"
    os.environ["APXINF_QWEN3ASR_FRONTEND_OPT"] = "1"
    os.environ["APXINF_QWEN3ASR_GRAPH"] = "1"
    os.environ["APXINF_ASR_HOST_FAST"] = "1"
    sys.path.insert(0, ASR_LIB)
    sys.path.insert(0, ASR_PY_ROOT)
    from apxinf.policies.impls.qwen3_asr import Qwen3AsrPolicy  # type: ignore

    policy = Qwen3AsrPolicy.from_pretrained(ASR_MODEL, device="cuda:0", autotune=False, language="Chinese", tokenizer_dir=ASR_TOK)
    policy.transcribe(np.zeros(1600, dtype=np.float32), language="Chinese", max_new_tokens=1)

    labels = json.loads(args.labels_json)
    out = {}
    for label in labels:
        meta = json.loads((OUT_DIR / label / "result.json").read_text(encoding="utf-8"))
        tot_ed, tot_ref = 0, 0
        per_q = []
        for t in meta["turns"]:
            wav_path = OUT_DIR / label / "wavs" / f"{t['q']}.wav"
            with wave.open(str(wav_path), "rb") as w:
                sr = w.getframerate()
                raw = w.readframes(w.getnframes())
            pcm = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            # Resample 24k -> 16k linearly (exact 2:3 ratio, zero scipy dep)
            if sr != 16000:
                n_out = int(round(pcm.size * 16000.0 / sr))
                xp = np.linspace(0, pcm.size - 1, num=pcm.size, dtype=np.float32)
                x_new = np.linspace(0, pcm.size - 1, num=n_out, dtype=np.float32)
                pcm = np.interp(x_new, xp, pcm).astype(np.float32)
            res = policy.transcribe(pcm, language="Chinese", max_new_tokens=160)
            hyp = str(res["text"])
            nr = norm_zh(t["ref_text"])
            nh = norm_zh(hyp)
            ed = levenshtein(nr, nh)
            tot_ed += ed
            tot_ref += len(nr)
            per_q.append({"q": t["q"], "ref": t["ref_text"], "hyp": hyp, "ed": ed, "ref_len": len(nr)})
        cer = round(tot_ed / max(tot_ref, 1), 4)
        meta["asr_cer"] = cer
        meta["asr_ed_total"] = f"{tot_ed}/{tot_ref}"
        meta["asr_per_q"] = per_q
        (OUT_DIR / label / "result.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        out[label] = {"asr_cer": cer, "asr_ed_total": f"{tot_ed}/{tot_ref}"}
    print(json.dumps(out, ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tts-worker", action="store_true")
    ap.add_argument("--asr-worker", action="store_true")
    ap.add_argument("--cfg-json", default="")
    ap.add_argument("--out-json", default="")
    ap.add_argument("--labels-json", default="")
    args = ap.parse_args()
    if args.tts_worker:
        tts_worker(args)
        return
    if args.asr_worker:
        asr_cer_worker(args)
        return

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    configs = [
        {
            "label": "tts_r4_vp17_base",
            "lib_dir": str(ROOT / "builds/tts_r4/lib"),
            "mode": "j81e",
            "env": {
                "APXINF_QWEN3TTS_VOICEPACK": VP_17,
                "APXINF_TTS_BF16_PERSIST_KV4": "0",
                "APXINF_TTS_PRED_W8A16": "0",
                "APXINF_QWEN3TTS_SAMPLE": "1",
                "APXINF_QWEN3TTS_PREDICTOR_SAMPLE": "1",
                "APXINF_QWEN3TTS_SAMPLE_TEMPERATURE": "0.9",
                "APXINF_QWEN3TTS_SAMPLE_TOP_K": "50",
            },
        },
        {
            "label": "tts_sota_bf16_f02",
            "lib_dir": str(ROOT / "builds/tts_sota/lib"),
            "mode": "merged",
            "env": {
                "APXINF_QWEN3TTS_VOICEPACK": VP_F02,
                "APXINF_TTS_BF16_PERSIST_KV4": "1",
                "APXINF_TTS_PRED_W8A16": "0",
                "APXINF_QWEN3TTS_SAMPLE": "1",
                "APXINF_QWEN3TTS_PREDICTOR_SAMPLE": "0",
                "APXINF_QWEN3TTS_SAMPLE_TEMPERATURE": "0.55",
                "APXINF_QWEN3TTS_SAMPLE_TOP_K": "30",
                "APXINF_QWEN3TTS_SAMPLE_SEED": "1234",
            },
        },
        {
            "label": "tts_sota_w8a16_f02",
            "lib_dir": str(ROOT / "builds/tts_sota/lib"),
            "mode": "merged",
            "env": {
                "APXINF_QWEN3TTS_VOICEPACK": VP_F02,
                "APXINF_TTS_BF16_PERSIST_KV4": "1",
                "APXINF_TTS_PRED_W8A16": "1",
                "APXINF_QWEN3TTS_SAMPLE": "1",
                "APXINF_QWEN3TTS_PREDICTOR_SAMPLE": "0",
                "APXINF_QWEN3TTS_SAMPLE_TEMPERATURE": "0.55",
                "APXINF_QWEN3TTS_SAMPLE_TOP_K": "30",
                "APXINF_QWEN3TTS_SAMPLE_SEED": "1234",
            },
        },
    ]

    for cfg in configs:
        cdir = OUT_DIR / cfg["label"]
        cdir.mkdir(parents=True, exist_ok=True)
        out_json = cdir / "result.json"
        err_log = cdir / "stderr.log"
        print(f"=== Running {cfg['label']} ===", flush=True)
        with err_log.open("w", encoding="utf-8") as ef:
            subprocess.run(
                [PY, str(Path(__file__).resolve()), "--tts-worker", "--cfg-json", json.dumps(cfg), "--out-json", str(out_json)],
                stderr=ef,
                check=True,
            )
        meta = json.loads(out_json.read_text(encoding="utf-8"))
        tstats = parse_timing_log(err_log)
        meta["frame_timing"] = tstats
        out_json.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # Separate subprocess for same-board ASR CER
    labels = [c["label"] for c in configs]
    print("=== Running same-board asr_sota CER readback ===", flush=True)
    subprocess.run(
        [PY, str(Path(__file__).resolve()), "--asr-worker", "--labels-json", json.dumps(labels)],
        check=True,
    )

    summary = {}
    for label in labels:
        d = json.loads((OUT_DIR / label / "result.json").read_text(encoding="utf-8"))
        summary[label] = {
            "eos_rate": d["eos_rate"],
            "asr_cer": d.get("asr_cer"),
            "asr_ed_total": d.get("asr_ed_total"),
            "first_chunk_mean_ms": d["first_chunk_mean_ms"],
            "first_chunk_p50_ms": d["first_chunk_p50_ms"],
            "total_audio_s": d["total_audio_s"],
            "total_wall_s": d["total_wall_s"],
            "overall_rtf": d["overall_rtf"],
            "overall_rtfx": d["overall_rtfx"],
            "vmhwm_mib": d["vmhwm_mib"],
            "frame_timing": d.get("frame_timing"),
        }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
