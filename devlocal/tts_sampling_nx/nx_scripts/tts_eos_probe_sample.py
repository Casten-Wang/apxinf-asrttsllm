#!/usr/bin/env python3
"""Direct TTS EOS/completion probe for INT8 vs BF16 (original Base) models on Orin1.

Runs the native Qwen3-TTS worker on an isolated port, sends each sentence with
completion_v1, records trailer Q1OK/Q1NO, PCM, frames, active audio, first-chunk
latency and wall time.  Run under `flock -o -w 3600 /home/wwxq/apxopt/gpu_gate.lock`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

WORKER = "/home/wwxq/apxopt/results/nx_eval_953de4/tts_sample_eval/qwen3_tts_server.py"
PY = "/home/wwxq/Projects/users/wangchaofan/apxinf-voice/.venv/bin/python"
LIB_DIR = os.environ.get("PROBE_LIB_DIR", "/home/wwxq/apxopt/w_tts/lib_final")
CUDA_LIB = "/usr/local/cuda/targets/aarch64-linux/lib"
VOICEPACK = "/home/wwxq/.nx16g/vp_17"

TEXTS = {
    "h_story01": "傍晚，守塔人照例擦亮了玻璃，等到浓雾渐渐散去，他才发现最后一艘渔船已经悄悄靠岸了。",
    "h_entity01": "重庆的嘉陵江大桥上亮起了路灯。",
    "h_daily02": "你能帮我把晾干的毛巾收进来吗？",
    "h_story02": "奶奶每年都会把桂花晒干，装进带盖的瓷罐，等到冬天包汤圆的时候，再取出一小勺拌进馅里。",
    "h_pause02": "柜子里有三样东西：一把尺子、一卷胶带，还有一枚纽扣。",
    "h_story03": "那只小刺猬在篱笆旁转了好几圈，终于从落叶底下钻了过去，背上还挂着半片金黄的枫叶。",
    "h_pause03": "“谁把伞拿走了？”妹妹问。“是我！”哥哥从楼上探出头来。",
    "h_pause04": "听，雨停了……屋檐下还有水滴落下来的声音。",
    "h_neg04": "除了标着红点的那盒，其余的都不用冷藏。",
    "h_num02": "末班渡轮将在 18:42 离港。",
    "h_short03": "慢点！",
    # 12 Feishu turn texts (from devlocal/nx-eval/runs/t12-j67/voice.jsonl `ref`)
    "f_q00": "请问今天适合去公园散步吗？",
    "f_q01": "给我推荐一本适合睡前读的书。",
    "f_q02": "一加一等于几？",
    "f_q03": "杭州有什么好玩的地方？",
    "f_q04": "怎么才能睡个好觉？",
    "f_q05": "讲一个很短的笑话吧。",
    "f_q06": "用一句话介绍一下你自己。",
    "f_q07": "夏天吃什么水果比较好？",
    "f_q08": "学习英语有什么好方法？",
    "f_q09": "周末在家可以做些什么？",
    "f_q10": "刚才我问的第一个问题是什么？",
    "f_q11": "谢谢你，再见。",
    # short phrases
    "s_baoqian": "抱歉",
    "s_baoqian_c": "抱歉，",
    "s_haode_c": "好的，",
    "s_wufa": "我无法获取",
    "s_tianqi": "今天天气不错。",
}


def read_exact(conn: socket.socket, size: int) -> bytes:
    buf = bytearray()
    while len(buf) < size:
        part = conn.recv(size - len(buf))
        if not part:
            raise EOFError("worker closed")
        buf.extend(part)
    return bytes(buf)


def measure(pcm: bytes):
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    # 5 ms windows (120 samples at 24 kHz), matching fault17.
    win = 120
    w = x[: len(x) // win * win].reshape(-1, win)
    rms = np.sqrt(np.mean(w * w, axis=1))
    hits = np.flatnonzero(rms > 0.010)
    return {
        "samples": int(len(x)),
        "frames": int(len(x) // 1920),
        "audio_ms": round(len(x) * 1000.0 / 24000.0, 1),
        "active5_ms": int(len(hits) * 5),
        "active10_ms": int(np.sum(np.sqrt(np.mean(x[: len(x) // 240 * 240].reshape(-1, 240) ** 2, axis=1)) > 0.010) * 10),
        "lead5_ms": int(hits[0] * 5) if hits.size else None,
        "peak": int(np.max(np.abs(np.frombuffer(pcm, dtype="<i2")))) if len(pcm) else 0,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--port", type=int, default=8214)
    ap.add_argument("--keys", default=",".join(TEXTS))
    ap.add_argument("--max-window", default="3")
    ap.add_argument("--buckets", default="4,16,48")
    ap.add_argument("--shared-bucket", default="48")
    ap.add_argument("--stream-frames", default="2")
    ap.add_argument("--prefill-bucket", default="")
    ap.add_argument("--load-timeout", type=float, default=600.0)
    ap.add_argument("--req-timeout", type=float, default=600.0)
    ap.add_argument("--extra", action="append", default=[])
    args = ap.parse_args()
    keys = args.keys.split(",")
    outdir = args.out.parent
    outdir.mkdir(parents=True, exist_ok=True)
    log_path = outdir / f"{args.tag}.log"
    pcm_dir = outdir / f"{args.tag}_pcm"
    pcm_dir.mkdir(exist_ok=True)

    env = {k: v for k, v in os.environ.items() if not k.startswith(("APXINF_", "QWEN3_TTS_", "TTS_"))}
    env.update({
        "LD_LIBRARY_PATH": CUDA_LIB + ":" + os.getenv("LD_LIBRARY_PATH", ""),
        "QWEN3_TTS_LIB_DIR": LIB_DIR,
        "APXINF_TTS_MODEL_DIR": args.model_dir,
        "QWEN3_TTS_MODEL_DIR": args.model_dir,
        "APXINF_QWEN3TTS_VOICEPACK": VOICEPACK,
        "QWEN3_TTS_HOST": "127.0.0.1",
        "QWEN3_TTS_PORT": str(args.port),
        "TTS_COMPLETION_V1": "1",
        "TTS_STOP_SILENCE": "0",
        "QWEN3_TTS_REUSE_PCM": "1",
        "APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS": "1",
        "APXINF_TTS_PREFILL_GRAPH_BUCKETS": "2",
        "APXINF_QWEN3TTS_CODEC_BUCKETS": args.buckets,
        "APXINF_QWEN3TTS_CODEC_GRAPHS": "3",
        "APXINF_QWEN3TTS_CODEC_SHARED_BUCKET": args.shared_bucket,
        "APXINF_QWEN3TTS_CODEC_OVERLAP": "0",
        "APXINF_QWEN3TTS_MAX_WINDOW": args.max_window,
        "APXINF_QWEN3TTS_STREAM_FRAMES": args.stream_frames,
        "APXINF_QWEN3TTS_TIMING": "1",
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    if args.prefill_bucket:
        env["APXINF_QWEN3TTS_PREFILL_BUCKET"] = args.prefill_bucket
    for item in args.extra:
        k, _, v = item.partition("=")
        env[k] = v

    log = log_path.open("wb")
    t0 = time.monotonic()
    proc = subprocess.Popen([PY, WORKER], env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        ready = False
        while time.monotonic() - t0 < args.load_timeout:
            if proc.poll() is not None:
                log.flush()
                tail = log_path.read_text(errors="ignore")[-4000:]
                print(f"[probe] worker exited early rc={proc.returncode}\n--- log tail ---\n{tail}\n--- end ---", flush=True)
                raise RuntimeError(f"worker exited early rc={proc.returncode}")
            if "listening on" in log_path.read_text(errors="ignore"):
                ready = True
                break
            time.sleep(0.2)
        if not ready:
            log.flush()
            tail = log_path.read_text(errors="ignore")[-4000:]
            print(f"[probe] worker not ready after {args.load_timeout}s\n--- log tail ---\n{tail}\n--- end ---", flush=True)
            raise TimeoutError("worker not ready")
        load_s = round(time.monotonic() - t0, 2)
        print(f"[probe] {args.tag} ready in {load_s}s", flush=True)
        rows = {}
        for key in keys:
            text = TEXTS[key]
            start = time.monotonic()
            first_chunk_ms = None
            last_chunk_ms = None
            frames = []
            error = None
            try:
                with socket.create_connection(("127.0.0.1", args.port), timeout=args.req_timeout) as conn:
                    conn.settimeout(args.req_timeout)
                    conn.sendall((json.dumps({"text": text, "completion_v1": True}, ensure_ascii=False) + "\n").encode())
                    while True:
                        size, = struct.unpack("<I", read_exact(conn, 4))
                        if size == 0:
                            break
                        frames.append(read_exact(conn, size))
                        now = (time.monotonic() - start) * 1000.0
                        if first_chunk_ms is None:
                            first_chunk_ms = round(now, 1)
                        last_chunk_ms = round(now, 1)
                    trailer = read_exact(conn, 4)
            except Exception as exc:
                error = repr(exc)
                trailer = b""
            elapsed = time.monotonic() - start
            pcm = b"".join(frames)
            (pcm_dir / f"{key}.pcm").write_bytes(pcm)
            m = measure(pcm)
            m.update(key=key, text=text, trailer=trailer.decode("ascii", "replace"),
                     complete=(trailer == b"Q1OK"), wall_ms=round(elapsed * 1000.0, 1),
                     chunks=len(frames), first_chunk_ms=first_chunk_ms,
                     last_chunk_ms=last_chunk_ms,
                     pcm_sha256=hashlib.sha256(pcm).hexdigest())
            if error:
                m["error"] = error
            rows[key] = m
            print(f"{args.tag} {key} complete={m['complete']} trailer={m['trailer']} "
                  f"frames={m['frames']} audio={m['audio_ms']}ms active5={m['active5_ms']} "
                  f"chunks={m['chunks']} first={m['first_chunk_ms']} wall={m['wall_ms']}", flush=True)
        result = {
            "tag": args.tag, "model_dir": args.model_dir, "load_s": load_s,
            "env": {k: v for k, v in env.items() if k.startswith(("APXINF_", "QWEN3_TTS_", "TTS_"))},
            "rows": rows,
        }
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print(f"wrote {args.out}", flush=True)
        return 0
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        log.close()


if __name__ == "__main__":
    raise SystemExit(main())
