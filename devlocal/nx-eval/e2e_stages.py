#!/usr/bin/env python3
"""End-to-end TTFA stage probe for the isolated NX stack (port 18400).

Sends a 16 kHz WAV at real-time pace (32 ms chunks), then 500 ms of silence and
`end_of_speech`, and records both gateway-reported stage metrics and client-side
arrival timestamps. Prints one TSV row per round + p50/p90/min summary.

    python stack/e2e_stages.py --wav data/e2e/input_zh_weather.wav \
        --ws ws://127.0.0.1:18400/ws/voice --rounds 8 --strict

All client timestamps are ms relative to `t_last_speech` (end of WAV samples),
i.e. the latency a user actually feels. Refuses production ports 8100-8104.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from typing import Any, Dict, List
from urllib.parse import urlparse

import numpy as np
import soundfile as sf
import websockets

STEP = 512  # 32 ms at 16 kHz
FORBIDDEN_PORTS = {8100, 8101, 8102, 8103, 8104}
DEFAULT_WS = "ws://127.0.0.1:18400/ws/voice"
DEFAULT_WAV = "/home/wwxq/apxopt/nx_harness/data/e2e/input_zh_weather.wav"


def load_pcm(path: str) -> np.ndarray:
    audio, sr = sf.read(path, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != 16000:
        n_out = int(len(audio) * 16000 / sr)
        audio = np.interp(
            np.linspace(0, 1, n_out, endpoint=False),
            np.linspace(0, 1, len(audio), endpoint=False),
            audio,
        ).astype(np.float32)
    return (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16)


async def one_turn(ws_url: str, pcm: np.ndarray) -> Dict[str, Any]:
    rec: Dict[str, Any] = {}
    async with websockets.connect(ws_url, max_size=32 * 1024 * 1024) as ws:
        while True:
            head = await asyncio.wait_for(ws.recv(), timeout=10.0)
            if isinstance(head, str) and json.loads(head).get("type") == "ready":
                break

        t_send0 = time_perf()

        def ms() -> float:
            return (time_perf() - t_send0) * 1000.0

        async def pump(block: np.ndarray) -> None:
            for i in range(0, len(block), STEP):
                await ws.send(block[i : i + STEP].tobytes())
                await asyncio.sleep(STEP / 16000.0)

        async def reader() -> None:
            while True:
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=60.0)
                except (asyncio.TimeoutError, websockets.ConnectionClosed):
                    return
                now = ms()
                if isinstance(msg, bytes):
                    if rec.get("t_first_pcm") is None:
                        rec["t_first_pcm"] = now
                        epoch, sr = int.from_bytes(msg[:4], "little"), int.from_bytes(msg[4:8], "little")
                        rec["first_epoch"] = epoch
                        rec["first_sr"] = sr
                        rec["first_pcm_bytes"] = len(msg) - 8
                    rec["pcm_bytes"] = rec.get("pcm_bytes", 0) + len(msg) - 8
                    rec["pcm_chunks"] = rec.get("pcm_chunks", 0) + 1
                    continue
                data = json.loads(msg)
                kind = data.get("type")
                if kind == "asr_final":
                    rec["t_asr_msg"] = now
                    rec["asr_text"] = data.get("text") or ""
                elif kind == "llm_delta":
                    rec.setdefault("t_delta1", now)
                    rec["delta_count"] = rec.get("delta_count", 0) + 1
                    d = data.get("delta") or ""
                    if d:
                        rec["llm_deltas"] = rec.get("llm_deltas", "") + d
                        rec.setdefault("llm_delta_list", []).append(d)
                elif kind == "metrics":
                    rec["t_metrics_msg"] = now
                    for k in (
                        "asr_ms",
                        "asr_wait_ms",
                        "llm_ttft_ms",
                        "first_clause_ready_ms",
                        "tts_first_ms",
                        "ttfa_ms",
                        "first_clause_text",
                    ):
                        if k in data:
                            rec[k] = data[k]
                elif kind == "tts_clause":
                    rec.setdefault("first_clause_evt_text", data.get("text"))
                    rec["clauses_evt"] = rec.get("clauses_evt", 0) + 1
                elif kind == "llm_final":
                    rec["t_final"] = now
                    rec["llm_text"] = data.get("text") or ""
                    inner = data.get("metrics") or {}
                    for k, v in inner.items():
                        if v is not None or k not in rec:
                            rec[k] = v
                    return
                elif kind == "error":
                    rec["error"] = data.get("message")
                    return

        task = asyncio.create_task(reader())
        await pump(pcm)
        t_last_speech = ms()
        await pump(np.zeros(8000, dtype=np.int16))  # 500 ms silence
        t_eos = ms()
        await ws.send(json.dumps({"type": "end_of_speech"}))
        try:
            await asyncio.wait_for(task, timeout=60.0)
        except asyncio.TimeoutError:
            rec["error"] = "timeout"

        rec["t_last_speech"] = round(t_last_speech, 1)
        rec["t_eos_explicit"] = round(t_eos, 1)
        if rec.get("t_first_pcm") is not None:
            rec["client_ttfa_ms"] = round(rec["t_first_pcm"] - t_last_speech, 1)
            rec["first_pcm_after_eos_ms"] = round(rec["t_first_pcm"] - t_eos, 1)
        for key in ("t_asr_msg", "t_delta1", "t_metrics_msg", "t_first_pcm", "t_final"):
            if rec.get(key) is not None:
                rec[key + "_rel"] = round(rec[key] - t_last_speech, 1)
        return rec


def time_perf():
    return time.perf_counter()


def pcts(vals: List[float]) -> Dict[str, float]:
    if not vals:
        return {}
    s = sorted(vals)
    p90 = s[min(len(s) - 1, int(round(0.9 * (len(s) - 1))))]
    return {
        "min": round(min(s), 1),
        "p50": round(statistics.median(s), 1),
        "p90": round(p90, 1),
        "max": round(max(s), 1),
        "n": len(s),
    }


async def main() -> int:
    ap = argparse.ArgumentParser(
        description="Isolated NX stack E2E TTFA stage probe."
    )
    ap.add_argument("--wav", default=DEFAULT_WAV)
    ap.add_argument("--ws", default=DEFAULT_WS)
    ap.add_argument("--rounds", type=int, default=8)
    ap.add_argument("--json-out", default="")
    ap.add_argument("--label", default="")
    ap.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 if any round has error / empty ASR or LLM text / no PCM",
    )
    args = ap.parse_args()

    parsed = urlparse(args.ws)
    port = parsed.port or (443 if parsed.scheme == "wss" else 80)
    if port in FORBIDDEN_PORTS:
        print(f"[e2e] refusing production port {port} (isolated gateway: 18400)", file=sys.stderr)
        return 2

    pcm = load_pcm(args.wav)
    print(
        "# label=%s input=%s dur=%.2fs rounds=%d ws=%s"
        % (args.label, args.wav, len(pcm) / 16000.0, args.rounds, args.ws),
        flush=True,
    )
    keys = [
        "client_ttfa_ms",
        "first_pcm_after_eos_ms",
        "asr_wait_ms",
        "asr_ms",
        "llm_ttft_ms",
        "first_clause_ready_ms",
        "tts_first_ms",
        "ttfa_ms",
        "clauses",
        "first_clause_text",
        "t_asr_msg_rel",
        "t_delta1_rel",
        "t_metrics_msg_rel",
        "t_first_pcm_rel",
        "t_final_rel",
        "error",
    ]
    print("run\t" + "\t".join(keys), flush=True)
    rows: List[Dict[str, Any]] = []
    for i in range(args.rounds):
        rec = await one_turn(args.ws, pcm)
        rows.append(rec)
        flat = []
        if not rec.get("first_clause_text"):
            rec["first_clause_text"] = rec.get("first_clause_evt_text") or ""
        for k in keys:
            v = rec.get(k, "")
            if isinstance(v, float):
                v = round(v, 1)
            flat.append(str(v).replace("\t", " ").replace("\n", " "))
        print("%d\t%s" % (i + 1, "\t".join(flat)), flush=True)
        await asyncio.sleep(0.4)

    print("# summary (ms)", flush=True)
    for k in (
        "client_ttfa_ms",
        "asr_wait_ms",
        "asr_ms",
        "llm_ttft_ms",
        "first_clause_ready_ms",
        "tts_first_ms",
        "ttfa_ms",
        "first_pcm_after_eos_ms",
        "t_first_pcm_rel",
        "t_delta1_rel",
        "t_metrics_msg_rel",
        "t_final_rel",
    ):
        vals = [float(r[k]) for r in rows if isinstance(r.get(k), (int, float))]
        st = pcts(vals)
        if st:
            print("# %-24s %s" % (k, st), flush=True)
    replies = [r.get("llm_text", "") for r in rows if r.get("llm_text")]
    if replies:
        print("# last_reply=%s" % replies[-1][:160], flush=True)
    asr_texts = [r.get("asr_text", "") for r in rows if r.get("asr_text")]
    if asr_texts:
        print("# last_asr_text=%s" % asr_texts[-1][:160], flush=True)

    failures: List[str] = []
    if args.strict:
        for idx, rec in enumerate(rows, 1):
            if rec.get("error"):
                failures.append(f"round{idx}:error={rec['error']}")
            if not isinstance(rec.get("client_ttfa_ms"), (int, float)):
                failures.append(f"round{idx}:missing_client_ttfa")
            if not (rec.get("asr_text") or "").strip():
                failures.append(f"round{idx}:empty_asr_text")
            if not (rec.get("llm_text") or "").strip():
                failures.append(f"round{idx}:empty_llm_text")
            if not (rec.get("pcm_bytes") or 0) > 0:
                failures.append(f"round{idx}:no_pcm")
            if rec.get("first_sr") not in (None, 24000):
                failures.append(f"round{idx}:sr={rec.get('first_sr')}")
        if failures:
            print("# STRICT_FAIL " + "; ".join(failures), flush=True)
        else:
            print("# strict=ok", flush=True)

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "label": args.label,
                    "ws": args.ws,
                    "wav": args.wav,
                    "rounds": args.rounds,
                    "strict": bool(args.strict),
                    "strict_failures": failures,
                    "rows": rows,
                },
                fh,
                ensure_ascii=False,
                indent=1,
            )
        print("# json_out=%s" % args.json_out, flush=True)
    return 1 if (args.strict and failures) else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
