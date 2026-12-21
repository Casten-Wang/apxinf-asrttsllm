"""End-to-end voice pipeline benchmark over the gateway WebSocket.

Sends one fixed 16 kHz mono WAV at real-time pace (32 ms of audio per 32 ms of
wall clock), then 500 ms of silence and `end_of_speech`, and prints one TSV row
per round.

    python bench/turn_bench.py --wav bench/input_zh_weather.wav --rounds 10
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from typing import Any, Dict

import numpy as np
import soundfile as sf
import websockets

STEP = 512  # 32 ms at 16 kHz


def load_pcm(path: str) -> np.ndarray:
    audio, sr = sf.read(path, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != 16000:
        n_out = int(len(audio) * 16000 / sr)
        x_old = np.linspace(0, 1, len(audio), endpoint=False)
        x_new = np.linspace(0, 1, n_out, endpoint=False)
        audio = np.interp(x_new, x_old, audio).astype(np.float32)
    return (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16)


async def one_turn(ws_url: str, pcm: np.ndarray) -> Dict[str, Any]:
    async with websockets.connect(ws_url, max_size=32 * 1024 * 1024) as ws:
        await ws.recv()  # {"type": "ready"}
        t_send0 = time.perf_counter()
        for i in range(0, len(pcm), STEP):
            await ws.send(pcm[i : i + STEP].tobytes())
            await asyncio.sleep(STEP / 16000.0)
        silence = np.zeros(8000, dtype=np.int16)  # 500 ms
        for i in range(0, len(silence), STEP):
            await ws.send(silence[i : i + STEP].tobytes())
            await asyncio.sleep(STEP / 16000.0)
        t_end = time.perf_counter()
        await ws.send(json.dumps({"type": "end_of_speech"}))

        metrics: Dict[str, Any] = {}
        first_audio_ms = None
        audio_bytes = 0
        llm_text = ""
        while True:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=120.0)
            except asyncio.TimeoutError:
                metrics["error"] = "timeout"
                break
            if isinstance(msg, bytes):
                if first_audio_ms is None:
                    first_audio_ms = (time.perf_counter() - t_end) * 1000.0
                audio_bytes += len(msg) - 8
                continue
            data = json.loads(msg)
            kind = data.get("type")
            if kind == "metrics":
                metrics.update({k: v for k, v in data.items() if k != "type"})
                if first_audio_ms is not None:
                    metrics["client_ttfa_ms"] = round(first_audio_ms, 2)
            elif kind == "llm_delta":
                llm_text += data.get("delta") or ""
            elif kind == "llm_final":
                inner = data.get("metrics") or {}
                for k, v in inner.items():
                    if v is not None or k not in metrics:
                        metrics[k] = v
                llm_text = data.get("text") or llm_text
                metrics["llm_text"] = llm_text
                metrics["audio_ms"] = round(audio_bytes / 48.0, 1)
                metrics["turn_ms"] = round((time.perf_counter() - t_end) * 1000.0, 1)
                if first_audio_ms is not None:
                    metrics["client_ttfa_ms"] = round(first_audio_ms, 2)
                break
            elif kind == "error":
                metrics["error"] = data.get("message")
                break
        metrics["send_s"] = round(time.perf_counter() - t_send0, 2)
        return metrics


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", required=True)
    ap.add_argument("--ws", default="ws://127.0.0.1:8100/ws/voice")
    ap.add_argument("--rounds", type=int, default=10)
    args = ap.parse_args()

    pcm = load_pcm(args.wav)
    dur = len(pcm) / 16000.0
    print("# input=%s dur=%.2fs rounds=%d" % (args.wav, dur, args.rounds), flush=True)
    keys = [
        "asr_ms",
        "llm_ttft_ms",
        "tts_first_ms",
        "ttfa_ms",
        "client_ttfa_ms",
        "clauses",
        "audio_ms",
        "turn_ms",
        "error",
    ]
    print("run\t" + "\t".join(keys), flush=True)
    rows = []
    for i in range(args.rounds):
        m = await one_turn(args.ws, pcm)
        rows.append(m)
        print(
            "%d\t%s" % (i + 1, "\t".join(str(m.get(k, "")) for k in keys)),
            flush=True,
        )
        await asyncio.sleep(0.5)
    good = [
        r["ttfa_ms"] for r in rows if isinstance(r.get("ttfa_ms"), (int, float))
    ]
    if good:
        print(
            "# ttfa p50=%.1f min=%.1f max=%.1f n=%d"
            % (float(np.median(good)), min(good), max(good), len(good)),
            flush=True,
        )
    if rows and rows[-1].get("llm_text"):
        print("# last_reply=%s" % rows[-1]["llm_text"][:100], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
