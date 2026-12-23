#!/usr/bin/env python3
"""Self-contained Feishu 12-turn evaluator for ApxInf Voice v4.0 (Round4).

Does not depend on devlocal/nx-eval/corpus.py's historical /home/wwxq paths.
Reads metadata from devlocal/nx-eval/catalog12.json and locates tts_q00.wav..
tts_q11.wav via --audio-dir / $FEISHU12_DIR / deploy/orin-nx-v4/runtime/test_audio/feishu12.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import soundfile as sf
import websockets


DEPLOY_DIR = Path(__file__).resolve().parent
REPO_ROOT = DEPLOY_DIR.parent.parent
EVAL_ROOT = REPO_ROOT / "devlocal" / "nx-eval"
VAD_TAIL_MS = 242.5  # Conventional TTFA offset matching Feishu 12-turn benchmark


def load_pcm16(wav_path: Path) -> np.ndarray:
    x, sr = sf.read(str(wav_path), dtype="float32")
    if x.ndim > 1:
        x = x.mean(axis=1)
    if sr != 16000:
        idx = np.arange(round(len(x) * 16000 / sr)) * (sr / 16000)
        x = np.interp(idx, np.arange(len(x)), x)
    return np.clip(np.rint(x * 32768.0), -32768, 32767).astype("<i2")


def levels(x: np.ndarray, sr: int) -> np.ndarray:
    w = sr // 100
    y = x[: (len(x) // w) * w].astype(float).reshape(-1, w) / 32768.0
    return np.flatnonzero(np.mean(y * y, axis=1) > 0.01**2)


def playback(packets: List[Any]) -> Dict[str, Any]:
    if not packets:
        return {}
    sr = packets[0][2]
    assert sr == 24000 and all(p[2] == sr for p in packets)
    x = np.frombuffer(b"".join(p[3] for p in packets), "<i2")
    hits = levels(x, sr)
    onset = int(hits[0]) * 10 if len(hits) else None
    end = 0.0
    gaps: List[float] = []
    pos = 0.0
    audible = None
    timeline = []
    for t, e, _r, b in packets:
        if pos:
            gaps.append(max(0.0, t - end))
        begin = max(t, end) if pos else t
        dur = len(b) * 500.0 / sr
        if onset is not None and pos <= onset < pos + dur:
            audible = begin + onset - pos
        end = begin + dur
        pos += dur
        timeline.append([t, e, len(b)])
    return {
        "pcm_ms": packets[0][0],
        "voice_ms": audible,
        "lead_ms": onset,
        "play_end_ms": end,
        "audio_ms": pos,
        "stall_ms": sum(gaps),
        "worst_ms": max(gaps, default=0.0),
        "silence_ms": int((np.diff(hits).max() - 1) * 10) if len(hits) > 1 else None,
        "active_ms": len(hits) * 10,
        "clip": float(np.mean(np.abs(x.astype(float)) >= 32767)),
        "timeline": timeline,
    }


async def send_pcm(ws: Any, x: np.ndarray) -> tuple[float, float]:
    clock = time.monotonic
    start = clock()
    late = 0.0
    for i in range(0, len(x), 256):
        target = start + min(i + 256, len(x)) / 16000.0
        await asyncio.sleep(max(0.0, target - clock()))
        await ws.send(x[i : i + 256].tobytes())
        late = max(late, clock() - target)
    return clock(), late * 1000.0


async def run_turn(
    ws: Any, case: Dict[str, Any], wav_path: Path, out_dir: Path, tag: str
) -> Dict[str, Any]:
    clock = time.monotonic
    data = load_pcm16(wav_path)
    got_sha = hashlib.sha256(data.tobytes()).hexdigest()
    if case.get("sha256") and got_sha != case["sha256"]:
        raise RuntimeError(
            f"音频 SHA-256 不匹配 ({case['id']}): got={got_sha} expected={case['sha256']}"
        )

    ev: List[Any] = []
    pcm: List[Any] = []
    first = asyncio.Event()
    done = asyncio.Event()
    start = clock()

    async def reader() -> None:
        while True:
            v = await ws.recv()
            t = clock()
            if isinstance(v, bytes):
                e, sr = struct.unpack_from("<II", v)
                pcm.append((t, e, sr, v[8:]))
                first.set()
            else:
                obj = json.loads(v)
                ev.append((t, obj))
                if obj["type"] in ("llm_final", "error"):
                    done.set()

    task = asyncio.create_task(reader())
    last = start
    late = 0.0
    error = None
    try:
        await send_pcm(ws, np.zeros(3200, "<i2"))
        last, late = await send_pcm(ws, data)
        await send_pcm(ws, np.zeros(25600, "<i2"))
        if not first.is_set() and not done.is_set() and not any(v["type"] == "asr_final" for _, v in ev):
            for _ in range(40):
                if first.is_set() or done.is_set() or any(v["type"] == "asr_final" for _, v in ev):
                    break
                await asyncio.sleep(0.1)
            else:
                raise TimeoutError("no turn response")
        await asyncio.wait_for(done.wait(), 70.0)
        await asyncio.sleep(0.12)
    except Exception as ex:
        error = repr(ex)
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception as ex:
            error = repr(ex)

    def rel(t: float) -> float:
        return round((t - last) * 1000.0, 2)

    events = [[rel(t), v] for t, v in ev]
    trans = [v["text"] for t, v in ev if v["type"] == "asr_final"]
    finals = [(t, v) for t, v in ev if v["type"] == "llm_final"]
    fail = [v for _, v in ev if v["type"] == "error"]
    ans = finals[-1][1]["text"] if finals else ""
    epochs = list(dict.fromkeys(p[1] for p in pcm))
    record: Dict[str, Any] = {
        **case,
        "path": str(wav_path),
        "tag": tag,
        "eos": False,
        "late_ms": late,
        "events": events,
        "error": error or fail or None,
        "asr": trans,
        "reply": ans,
        "barge": sum(1 for _, v in ev if v["type"] == "barge_in"),
        "final_ms": rel(finals[-1][0]) if finals else None,
        "metrics": finals[-1][1].get("metrics") if finals else {},
        "early": any(t < last - 0.08 and v["type"] == "asr_final" for t, v in ev),
        "replies": len(finals),
        "multi_epoch": len(epochs) > 1,
    }
    if pcm:
        packets = [(rel(t), e, r, b) for t, e, r, b in pcm]
        record.update(playback([p for p in packets if p[1] == epochs[0]]))
        sf.write(
            str(out_dir / f"{tag}.wav"),
            np.frombuffer(b"".join(p[3] for p in pcm), "<i2"),
            24000,
        )
    return record


def cjk_len(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", text))


def resolve_audio_dir(explicit: str) -> Path:
    candidates: List[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    if os.environ.get("FEISHU12_DIR"):
        candidates.append(Path(os.environ["FEISHU12_DIR"]))
    runtime_dir = Path(os.environ.get("RUNTIME_DIR") or str(DEPLOY_DIR / "runtime"))
    candidates.append(runtime_dir / "test_audio" / "feishu12")
    candidates.append(EVAL_ROOT / "inputs12")
    for c in candidates:
        if c.is_dir() and (c / "tts_q00.wav").is_file():
            return c.resolve()
    raise FileNotFoundError(
        "未找到 Feishu 12 轮测试音频 (tts_q00.wav..tts_q11.wav)。"
        " 请先执行 ./deploy/orin-nx-v4/download_release_bins.sh 或设置 FEISHU12_DIR。"
    )


async def run_eval(args: argparse.Namespace) -> int:
    catalog = json.loads((EVAL_ROOT / "catalog12.json").read_text(encoding="utf-8"))
    if args.turns:
        want = {x.strip() for x in args.turns.split(",") if x.strip()}
        cases = [c for c in catalog if c["id"] in want]
    elif args.smoke:
        cases = [c for c in catalog if c["id"] in {"q00", "q02"}]
    else:
        cases = list(catalog)
    if not cases:
        raise ValueError("没有匹配的测试用例")

    audio_dir = resolve_audio_dir(args.audio_dir)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    label = ("smoke_" if args.smoke else "feishu12_") + ts
    out_dir = Path(args.out_dir) if args.out_dir else (DEPLOY_DIR / "runs" / label)
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / "voice.jsonl"

    gw_port = args.port or int(os.environ.get("PORT_GATEWAY", "18400"))
    ws_url = f"ws://{args.host}:{gw_port}/ws/voice"
    print(f"[eval] ws={ws_url} audio_dir={audio_dir} turns={[c['id'] for c in cases]}", flush=True)

    rows: List[Dict[str, Any]] = []
    async with websockets.connect(ws_url, max_size=2**25) as ws:
        ready = json.loads(await asyncio.wait_for(ws.recv(), 8.0))
        assert ready.get("type") == "ready", ready
        for c in cases:
            wav_path = audio_dir / f"tts_{c['id']}.wav"
            if not wav_path.is_file():
                raise FileNotFoundError(f"缺少测试音频: {wav_path}")
            tag = f"turns12_{c['id']}"
            r = await run_turn(ws, c, wav_path, out_dir, tag)
            rows.append(r)
            with jsonl_path.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps(r, ensure_ascii=False) + "\n")
            voice_ms = r.get("voice_ms")
            ttfa = (voice_ms + VAD_TAIL_MS) if voice_ms is not None else None
            print(
                f"  {c['id']} | asr={r['asr']} | reply={r['reply']!r} | "
                f"voice_ms={voice_ms:.1f}ms ttfa={ttfa:.1f}ms stall={r.get('stall_ms', 0):.1f}ms err={r['error']}"
                if (voice_ms is not None and ttfa is not None)
                else f"  {c['id']} | err={r['error']} | reply={r['reply']!r}",
                flush=True,
            )
            if r.get("play_end_ms") and r.get("final_ms"):
                await asyncio.sleep(max(0.0, (r["play_end_ms"] - r["final_ms"]) / 1000.0))

    # Run AGENTS.md LLM-only check
    check_py = EVAL_ROOT / "check_llm_only.py"
    chk = subprocess.run(
        [sys.executable, str(check_py), "--run", str(jsonl_path)],
        capture_output=True,
        text=True,
    )
    print(chk.stdout, end="", flush=True)
    if chk.returncode != 0:
        print(chk.stderr, file=sys.stderr, flush=True)
        return chk.returncode

    voices = [float(r["voice_ms"]) for r in rows if r.get("voice_ms") is not None]
    ttfas = [v + VAD_TAIL_MS for v in voices]
    stalls = [float(r.get("stall_ms", 0.0)) for r in rows]
    asr_ms = [float((r.get("metrics") or {}).get("asr_ms", 0.0)) for r in rows if (r.get("metrics") or {}).get("asr_ms")]
    llm_ttft = [float((r.get("metrics") or {}).get("llm_ttft_ms", 0.0)) for r in rows if (r.get("metrics") or {}).get("llm_ttft_ms")]
    synth_s = [float(r.get("final_ms", 0.0)) / 1000.0 for r in rows if r.get("final_ms") is not None]
    reply_lens = [cjk_len(r.get("reply", "")) for r in rows]

    summary = {
        "n_turns": len(rows),
        "errors": sum(1 for r in rows if r.get("error")),
        "voice_ms_mean": round(float(np.mean(voices)), 1) if voices else None,
        "voice_ms_p90": round(float(np.percentile(voices, 90)), 1) if voices else None,
        "conv_ttfa_mean_ms": round(float(np.mean(ttfas)), 1) if ttfas else None,
        "conv_ttfa_p90_ms": round(float(np.percentile(ttfas, 90)), 1) if ttfas else None,
        "stall_mean_ms": round(float(np.mean(stalls)), 1) if stalls else None,
        "stall_turns": sum(1 for s in stalls if s > 0.0),
        "synth_mean_s": round(float(np.mean(synth_s)), 2) if synth_s else None,
        "reply_len_cjk_mean": round(float(np.mean(reply_lens)), 1) if reply_lens else None,
        "asr_mean_ms": round(float(np.mean(asr_ms)), 1) if asr_ms else None,
        "llm_ttft_mean_ms": round(float(np.mean(llm_ttft)), 1) if llm_ttft else None,
        "llm_only_check": "PASS",
        "out_dir": str(out_dir),
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\n[summary]", json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return 1 if summary["errors"] else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Feishu 12-turn evaluator for ApxInf Voice v4.0")
    parser.add_argument("--smoke", action="store_true", help="只跑 q00,q02 快速冒烟验证")
    parser.add_argument("--turns", default="", help="指定逗号分隔的轮次，例如 q00,q02")
    parser.add_argument("--audio-dir", default="", help="tts_q00.wav..tts_q11.wav 所在目录")
    parser.add_argument("--out-dir", default="", help="输出目录")
    parser.add_argument("--host", default="127.0.0.1", help="Gateway 主机")
    parser.add_argument("--port", type=int, default=0, help="Gateway 端口（默认读取 PORT_GATEWAY 或 18400）")
    args = parser.parse_args()
    return asyncio.run(run_eval(args))


if __name__ == "__main__":
    raise SystemExit(main())
