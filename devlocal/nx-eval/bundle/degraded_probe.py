#!/usr/bin/env python3
"""Degraded-audio single-turn + true barge-in full-duplex probe for NX isolated gateway.

Reads a per-case spec JSON (produced by degraded_runner.py from degraded_manifest.json)
and drives ws://127.0.0.1:18400/ws/voice with deterministic 16 kHz client PCM.

Modes:
  turn   : single degraded utterance (client-normalized 16k mono s16le or raw native
           format bytes), trailing silence, explicit EOS, collect ASR/LLM/TTS/PCM.
  bargein: long query (w04_story) -> wait trigger while assistant TTS PCM is actively
           streaming -> inject user speech/backchannel/noise/echo-loopback/client JSON
           -> settle -> optional follow-up turn on the same WS connection.

All acoustic/mic conditions are software simulations (NX has no physical mic/speaker).
Timestamps in output rows are ms relative to t_last_speech (end of query WAV pump),
matching nx_system_probe.py; injection/barge-in timings are also given rel to the
trigger / injection start.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import random
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import websockets

import wavlib

FORBIDDEN_PORTS = {8100, 8101, 8102, 8103, 8104}
SR = 16000


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def now() -> float:
    return time.perf_counter()


def ms(x: float) -> float:
    return round(float(x) * 1000.0, 1)


def rel_ms(t_abs: Optional[float], t_ref: Optional[float]) -> Optional[float]:
    if t_abs is None or t_ref is None:
        return None
    return round((float(t_abs) - float(t_ref)) * 1000.0, 1)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def s16_bytes(samples: np.ndarray) -> bytes:
    return np.asarray(samples, dtype="<i2").tobytes()


def zeros_s16(ms_dur: float, sr: int = SR) -> np.ndarray:
    n = int(round(ms_dur * sr / 1000.0))
    return np.zeros(max(0, n), dtype="<i2")


def load_wav_s16_16k(path: str) -> np.ndarray:
    arr, sr, _meta = wavlib.read_wav_any(path)
    return wavlib.to_s16_16k(arr, sr)


def load_raw_wav(path: str) -> Tuple[bytes, int, int, int]:
    data, sr, ch, bits = wavlib.read_wav_raw(path)
    return data, sr, ch, bits


async def sleep_until(t_target: float) -> None:
    while True:
        d = t_target - time.perf_counter()
        if d <= 0:
            return
        await asyncio.sleep(min(d, 0.02))


# ---------------------------------------------------------------------------
# connection state + reader
# ---------------------------------------------------------------------------
class ConnState:
    def __init__(self) -> None:
        self.events: List[Dict[str, Any]] = []
        self.pcm_chunks: List[Dict[str, Any]] = []
        self.plays: List[Dict[str, Any]] = []
        self.states: List[Dict[str, Any]] = []
        self.asr_events: List[Dict[str, Any]] = []
        self.barge_events: List[Dict[str, Any]] = []
        self.tts_clauses: List[Dict[str, Any]] = []
        self.llm_finals: List[Dict[str, Any]] = []
        self.llm_deltas: List[Dict[str, Any]] = []
        self.error_events: List[Dict[str, Any]] = []
        self.errors: List[str] = []
        self.ready_abs: Optional[float] = None
        self.ready_epoch: Optional[int] = None
        self.first_pcm_abs: Optional[float] = None
        self.first_epoch: Optional[int] = None
        self.first_sr: Optional[int] = None
        self.first_pcm_bytes: Optional[int] = None
        self.play_end_abs: Optional[float] = None
        self.last_state: Optional[str] = None
        self.last_state_t: Optional[float] = None
        self.last_activity_abs: Optional[float] = None
        self.conn_closed = False


async def reader_task(ws: Any, st: ConnState) -> None:
    try:
        while True:
            msg = await ws.recv()
            t = now()
            st.last_activity_abs = t
            if isinstance(msg, bytes):
                if len(msg) < 8:
                    st.errors.append("short_audio_frame")
                    continue
                epoch = int.from_bytes(msg[:4], "little")
                sr = int.from_bytes(msg[4:8], "little") or 24000
                body = msg[8:]
                if st.first_pcm_abs is None:
                    st.first_pcm_abs = t
                    st.first_epoch = epoch
                    st.first_sr = sr
                    st.first_pcm_bytes = len(body)
                dur_s = len(body) / 2.0 / sr
                if st.play_end_abs is None:
                    start = t + 0.02
                    end = start + dur_s
                elif st.play_end_abs < t + 0.02:
                    start = t + 0.02
                    end = start + dur_s
                else:
                    start = st.play_end_abs
                    end = start + dur_s
                st.play_end_abs = end
                ch = {
                    "t": t,
                    "epoch": epoch,
                    "sr": sr,
                    "bytes": len(body),
                    "body": body,
                }
                st.pcm_chunks.append(ch)
                st.plays.append(
                    {
                        "t_arr": t,
                        "start": start,
                        "end": end,
                        "epoch": epoch,
                        "sr": sr,
                        "body": body,
                    }
                )
                continue
            try:
                data = json.loads(msg)
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            kind = data.get("type")
            ev = {"t": t, "type": kind, "data": data}
            st.events.append(ev)
            if kind == "ready":
                st.ready_abs = t
                st.ready_epoch = data.get("epoch")
            elif kind == "state":
                st.states.append(
                    {"t": t, "state": data.get("state"), "epoch": data.get("epoch")}
                )
                st.last_state = data.get("state")
                st.last_state_t = t
            elif kind == "asr_final":
                st.asr_events.append(
                    {
                        "t": t,
                        "text": data.get("text") or "",
                        "trigger": data.get("trigger"),
                        "epoch": data.get("epoch"),
                        "asr_ms": data.get("asr_ms"),
                    }
                )
            elif kind == "barge_in":
                st.barge_events.append(
                    {"t": t, "epoch": data.get("epoch"), "reason": data.get("reason")}
                )
            elif kind == "tts_clause":
                st.tts_clauses.append(
                    {
                        "t": t,
                        "clause_idx": data.get("clause_idx"),
                        "text": data.get("text"),
                        "tts_ms": data.get("tts_ms"),
                        "audio_ms": data.get("audio_ms"),
                        "sample_rate": data.get("sample_rate"),
                        "epoch": data.get("epoch"),
                    }
                )
            elif kind == "llm_final":
                st.llm_finals.append(
                    {
                        "t": t,
                        "text": data.get("text") or "",
                        "metrics": data.get("metrics") or {},
                        "epoch": data.get("epoch"),
                    }
                )
            elif kind == "llm_delta":
                st.llm_deltas.append(
                    {
                        "t": t,
                        "delta": data.get("delta") or "",
                        "epoch": data.get("epoch"),
                    }
                )
            elif kind == "error":
                st.error_events.append(
                    {"t": t, "message": data.get("message"), "epoch": data.get("epoch")}
                )
                st.errors.append(str(data.get("message")))
    except websockets.ConnectionClosed:
        st.conn_closed = True
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # pragma: no cover
        st.errors.append(f"reader_exc:{type(exc).__name__}:{exc}")
        st.conn_closed = True


async def wait_ready(st: ConnState, timeout: float = 15.0) -> bool:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        if st.ready_abs is not None:
            return True
        if st.conn_closed:
            return False
        await asyncio.sleep(0.01)
    return False


# ---------------------------------------------------------------------------
# send / pump helpers
# ---------------------------------------------------------------------------
class Sender:
    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.lock = asyncio.Lock()

    async def send_bin(self, data: bytes) -> None:
        async with self.lock:
            await self.ws.send(data)

    async def send_json(self, obj: Dict[str, Any]) -> None:
        async with self.lock:
            await self.ws.send(json.dumps(obj, ensure_ascii=False))


async def pump_bytes(
    sender: Sender,
    data: bytes,
    bytes_per_chunk: int,
    pace_sr: float,
    pacing: Optional[Dict[str, Any]] = None,
    t0: Optional[float] = None,
) -> Dict[str, Any]:
    """Send byte stream paced at pace_sr (samples/s, 2 bytes/sample).

    Returns timing metadata: t_start, t_end, wall_s, audio_s.
    """
    pacing = pacing or {}
    profile = str(pacing.get("profile") or "normal")
    n_chunks = max(1, int(math.ceil(len(data) / float(max(1, bytes_per_chunk)))))
    chunk_dur = bytes_per_chunk / 2.0 / float(pace_sr)
    audio_s = len(data) / 2.0 / float(pace_sr)
    t0 = time.perf_counter() if t0 is None else t0
    t_start = time.perf_counter()

    rng = random.Random(int(pacing.get("seed") or 0))
    max_jitter_s = float(pacing.get("max_jitter_ms") or 0.0) / 1000.0
    stall_at_s = float(pacing.get("stall_at_ms") or 0.0) / 1000.0
    stall_s = float(pacing.get("stall_ms") or 0.0) / 1000.0
    stall_used = False
    burst_n = max(1, int(pacing.get("burst_chunks") or 1))
    last_target = t_start

    for i in range(n_chunks):
        chunk = data[i * bytes_per_chunk : (i + 1) * bytes_per_chunk]
        if not chunk:
            break
        planned = i * chunk_dur
        if profile == "burst":
            await sender.send_bin(chunk)
            if (i + 1) % burst_n == 0 or i == n_chunks - 1:
                tgt = t0 + (i + 1) * chunk_dur
                if tgt > last_target:
                    await sleep_until(tgt)
                    last_target = tgt
            continue
        extra = 0.0
        if profile in ("stall", "jitter_random") and stall_s > 0 and stall_at_s > 0:
            if not stall_used and planned + chunk_dur >= stall_at_s:
                stall_used = True
                extra += stall_s
        if profile == "jitter_random" and max_jitter_s > 0:
            # deterministic per-chunk jitter
            extra += rng.uniform(-max_jitter_s, max_jitter_s)
        tgt = t0 + planned + extra
        if tgt < last_target:
            tgt = last_target
        if tgt > time.perf_counter():
            await sleep_until(tgt)
        last_target = tgt
        await sender.send_bin(chunk)
    t_end = time.perf_counter()
    return {
        "t_start": t_start,
        "t_end": t_end,
        "wall_s": t_end - t_start,
        "audio_s": audio_s,
        "n_chunks": n_chunks,
        "profile": profile,
    }


async def pump_s16_normal(
    sender: Sender,
    samples: np.ndarray,
    chunk_samples: int = 512,
    sr: int = SR,
    pacing: Optional[Dict[str, Any]] = None,
    t0: Optional[float] = None,
) -> Dict[str, Any]:
    return await pump_bytes(
        sender,
        s16_bytes(samples),
        bytes_per_chunk=int(chunk_samples) * 2,
        pace_sr=float(sr),
        pacing=pacing,
        t0=t0,
    )


async def pump_silence_until(
    sender: Sender,
    target_abs: float,
    chunk_samples: int = 512,
) -> float:
    """Pump paced 16k silence chunks until wall clock reaches target_abs."""
    chunk_dur = chunk_samples / float(SR)
    z = zeros_s16(chunk_dur * 1000.0)
    zb = s16_bytes(z)
    t_end = time.perf_counter()
    while True:
        cur = time.perf_counter()
        if cur >= target_abs:
            break
        # don't overshoot target by a full chunk
        if cur + chunk_dur > target_abs + 0.005:
            n = int(round((target_abs - cur) * SR))
            if n > 0:
                await sender.send_bin(s16_bytes(np.zeros(n, dtype="<i2")))
            break
        await sender.send_bin(zb)
        t_end = cur + chunk_dur
        await sleep_until(t_end)
    return time.perf_counter()


def played_ms_at(t_wall: float, plays: List[Dict[str, Any]]) -> float:
    tot = 0.0
    for p in plays:
        s, e = p["start"], p["end"]
        if t_wall <= s:
            continue
        tot += (min(t_wall, e) - s)
    return tot * 1000.0


# ---------------------------------------------------------------------------
# completion waiting + finalization (single turn)
# ---------------------------------------------------------------------------
async def wait_turn_done(
    st: ConnState,
    slice_start_abs: float,
    t_eos_abs: float,
    timeout_s: float,
    quiet_no_turn_s: float = 2.5,
) -> str:
    t0 = time.perf_counter()
    while True:
        t = time.perf_counter()
        if any(f["t"] >= slice_start_abs for f in st.llm_finals):
            return "llm_final"
        new_asr = [a for a in st.asr_events if a["t"] >= slice_start_abs]
        if new_asr:
            last = new_asr[-1]
            if not last["text"].strip() and st.last_state == "idle":
                if t - last["t"] >= 0.35 and (st.last_state_t or t) >= last["t"]:
                    return "empty_asr"
        if any(e["t"] >= slice_start_abs for e in st.error_events):
            if st.last_state == "idle" or t - st.error_events[-1]["t"] > 0.5:
                return "error_event"
        new_states = [s for s in st.states if s["t"] >= slice_start_abs]
        active_seen = any(s["state"] in ("thinking", "speaking") for s in new_states)
        if not new_asr and not active_seen:
            quiet_from = max(t_eos_abs, slice_start_abs)
            if t - quiet_from >= quiet_no_turn_s and (st.last_activity_abs or t) <= t_eos_abs + 0.05:
                return "no_turn"
            if t - quiet_from >= quiet_no_turn_s and t - (st.last_activity_abs or t) >= 0.8:
                return "no_turn"
        if st.conn_closed:
            return "conn_closed"
        if t - t0 >= timeout_s:
            return "timeout"
        await asyncio.sleep(0.01)


def build_timeline(
    chunk_times_rel: List[Tuple[float, int, int]],
) -> Dict[str, Any]:
    chunks = []
    for rel, nbytes, sr in chunk_times_rel:
        chunks.append(
            {
                "rel_ms": rel,
                "bytes": nbytes,
                "sr": sr,
                "audio_ms": nbytes / 2.0 / sr * 1000.0 if sr else 0.0,
            }
        )
    chunks.sort(key=lambda c: c["rel_ms"])
    timeline: List[Dict[str, Any]] = []
    total_audio_ms = 0.0
    max_gap = 0.0
    max_underrun = 0.0
    total_underrun = 0.0
    drain_end: Optional[float] = None
    prev_arr: Optional[float] = None
    for ch in chunks:
        arr = ch["rel_ms"]
        dur = ch["audio_ms"]
        total_audio_ms += dur
        gap_prev = 0.0 if prev_arr is None else arr - prev_arr
        if prev_arr is not None:
            max_gap = max(max_gap, gap_prev)
        if drain_end is None:
            underrun = 0.0
            buffer_ms = 0.0
            drain_end = arr + dur
        elif arr > drain_end:
            underrun = arr - drain_end
            max_underrun = max(max_underrun, underrun)
            total_underrun += underrun
            drain_end = arr + dur
            buffer_ms = 0.0
        else:
            underrun = 0.0
            buffer_ms = drain_end - arr
            drain_end += dur
        timeline.append(
            {
                "rel_ms": round(arr, 1),
                "bytes": ch["bytes"],
                "audio_ms": round(dur, 1),
                "gap_prev_ms": round(gap_prev, 1),
                "buffer_before_ms": round(buffer_ms, 1),
                "underrun_ms": round(underrun, 1),
            }
        )
        prev_arr = arr
    return {
        "pcm_chunk_timeline": timeline,
        "pcm_audio_ms": round(total_audio_ms, 1),
        "max_gap_ms": round(max_gap, 1),
        "max_underrun_ms": round(max_underrun, 1),
        "total_underrun_ms": round(total_underrun, 1),
        "playback_end_rel_ms": round(drain_end, 1) if drain_end is not None else None,
    }


def collect_slice(
    st: ConnState,
    slice_start_abs: float,
    t0_abs: float,
    pcm_start_idx: int,
    ev_start_idx: int,
) -> Dict[str, Any]:
    """Collect events/chunks since indices for one turn (t0_abs = t_last_speech)."""
    chunks = st.pcm_chunks[pcm_start_idx:]
    events = st.events[ev_start_idx:]
    asr_evs = [a for a in st.asr_events if a["t"] >= slice_start_abs]
    tts = [c for c in st.tts_clauses if c["t"] >= slice_start_abs]
    finals = [f for f in st.llm_finals if f["t"] >= slice_start_abs]
    barges = [b for b in st.barge_events if b["t"] >= slice_start_abs]
    states = [s for s in st.states if s["t"] >= slice_start_abs]
    errs = [e for e in st.error_events if e["t"] >= slice_start_abs]
    deltas = [d for d in st.llm_deltas if d["t"] >= slice_start_abs]
    return {
        "chunks": chunks,
        "events": events,
        "asr_evs": asr_evs,
        "tts": tts,
        "finals": finals,
        "barges": barges,
        "states": states,
        "errs": errs,
        "deltas": deltas,
    }


def finalize_turn(
    sl: Dict[str, Any],
    t0_abs: float,
    t_eos_abs: Optional[float],
    t_done_reason: str,
    save_pcm_file: Optional[str] = None,
) -> Dict[str, Any]:
    rec: Dict[str, Any] = {}
    chunks = sl["chunks"]
    asr_evs = sl["asr_evs"]
    tts = sl["tts"]
    finals = sl["finals"]
    states = sl["states"]
    barges = sl["barges"]
    deltas = sl["deltas"]

    rec["done_reason"] = t_done_reason
    rec["t_last_speech_perf"] = round(t0_abs, 6)
    rec["t_eos_rel"] = rel_ms(t_eos_abs, t0_abs)
    rec["asr_final_count"] = len(asr_evs)
    rec["asr_final_texts"] = [
        {
            "t_ms": rel_ms(a["t"], t0_abs),
            "text": a["text"],
            "trigger": a["trigger"],
            "epoch": a.get("epoch"),
            "asr_ms": a.get("asr_ms"),
        }
        for a in asr_evs[:8]
    ]
    rec["barge_in_count"] = len(barges)
    rec["barge_in_reasons"] = [b.get("reason") for b in barges]

    if chunks:
        rec["pcm_bytes"] = sum(c["bytes"] for c in chunks)
        rec["pcm_chunks"] = len(chunks)
        rec["pcm_sha256"] = sha256_bytes(b"".join(c["body"] for c in chunks))
        rec["first_sr"] = chunks[0]["sr"]
        rec["first_pcm_bytes"] = chunks[0]["bytes"]
        rec["first_epoch"] = chunks[0]["epoch"]
        tl_in = [(ms(c["t"] - t0_abs), c["bytes"], c["sr"]) for c in chunks]
        tl = build_timeline(tl_in)
        rec.update(tl)
        if save_pcm_file:
            os.makedirs(os.path.dirname(os.path.abspath(save_pcm_file)), exist_ok=True)
            with open(save_pcm_file, "wb") as fh:
                fh.write(b"".join(c["body"] for c in chunks))
            rec["pcm_file"] = save_pcm_file
            rec["pcm_sr"] = chunks[0]["sr"]

    if asr_evs:
        last_a = asr_evs[-1]
        rec["asr_text"] = last_a["text"]
        rec["trigger"] = last_a["trigger"]
        rec["asr_ms"] = last_a.get("asr_ms")
        rec["t_asr_final_rel"] = rel_ms(last_a["t"], t0_abs)

    if finals:
        last_f = finals[-1]
        rec["llm_text"] = last_f["text"]
        rec["t_final_rel"] = rel_ms(last_f["t"], t0_abs)
        inner = last_f.get("metrics") or {}
        for k, v in inner.items():
            if k not in rec or rec.get(k) is None:
                rec[k] = v
        rec["llm_final_count"] = len(finals)
        rec["llm_final_epoch"] = last_f.get("epoch")

    rec["llm_delta_count"] = len(deltas)
    if deltas:
        rec["llm_deltas"] = "".join(d["delta"] for d in deltas)
        rec["t_delta1_rel"] = rel_ms(deltas[0]["t"], t0_abs)
    else:
        rec["llm_deltas"] = ""

    expected_asr_trigger = None
    if asr_evs:
        expected_asr_trigger = asr_evs[-1].get("trigger")
    # click-level TTFB definitions
    rec["ttfb_text_ms"] = rec.get("t_asr_final_rel")
    rec["ttfb_llm_delta_ms"] = rec.get("t_delta1_rel")
    if chunks:
        rec["ttfb_audio_ms"] = rel_ms(chunks[0]["t"], t0_abs)
        rec["client_ttfa_ms"] = rec["ttfb_audio_ms"]
        if rec.get("t_eos_rel") is not None:
            rec["first_pcm_after_eos_ms"] = round(
                rec["ttfb_audio_ms"] - rec["t_eos_rel"], 1
            )

    rec["clauses_seen"] = len(tts)
    rec["tts_clauses"] = [
        {
            "clause_idx": c.get("clause_idx"),
            "rel_ms": rel_ms(c["t"], t0_abs),
            "text": c.get("text"),
            "tts_ms": c.get("tts_ms"),
            "audio_ms": c.get("audio_ms"),
            "sample_rate": c.get("sample_rate"),
            "epoch": c.get("epoch"),
        }
        for c in tts
    ]
    if tts:
        rec["first_clause_text"] = tts[0].get("text")
        rec["t_last_tts_clause_rel"] = rel_ms(tts[-1]["t"], t0_abs)
    clause_audio_ms = sum(float(c.get("audio_ms") or 0.0) for c in tts)
    rec["clauses_audio_ms_sum"] = round(clause_audio_ms, 1)
    rec["clause_audio_mismatch_ms"] = round(
        (rec.get("pcm_audio_ms") or 0.0) - clause_audio_ms, 1
    )

    if rec.get("t_final_rel") is not None and (rec.get("pcm_audio_ms") or 0.0) > 0:
        rec["turn_rtf"] = round(rec["t_final_rel"] / rec["pcm_audio_ms"], 3)
        if rec.get("ttfb_audio_ms") is not None:
            rec["gen_after_first_pcm_rtf"] = round(
                (rec["t_final_rel"] - rec["ttfb_audio_ms"]) / rec["pcm_audio_ms"], 3
            )

    rec["state_seq"] = [
        [rel_ms(s["t"], t0_abs), s.get("state"), s.get("epoch")] for s in states[:200]
    ]
    rec["errors"] = [str(e.get("message")) for e in sl["errs"]]

    # Event log summary (sorted by time; relative ms)
    evlog = []
    for e in sl["events"]:
        kind = e.get("type")
        if kind in ("llm_delta", "state"):
            continue
        d = e.get("data") or {}
        short: Dict[str, Any] = {"t_ms": rel_ms(e["t"], t0_abs), "type": kind}
        if kind == "asr_final":
            short["text"] = (d.get("text") or "")[:80]
            short["trigger"] = d.get("trigger")
            short["epoch"] = d.get("epoch")
        elif kind == "tts_clause":
            short["clause_idx"] = d.get("clause_idx")
            short["audio_ms"] = d.get("audio_ms")
            short["text"] = (d.get("text") or "")[:40]
            short["epoch"] = d.get("epoch")
        elif kind == "llm_final":
            short["epoch"] = d.get("epoch")
            short["chars"] = len(d.get("text") or "")
        elif kind == "barge_in":
            short["reason"] = d.get("reason")
            short["epoch"] = d.get("epoch")
        elif kind == "error":
            short["message"] = d.get("message")
        elif kind == "ready":
            short["epoch"] = d.get("epoch")
        elif kind == "metrics":
            short["ttfa_ms"] = d.get("ttfa_ms")
        evlog.append(short)
    evlog.sort(key=lambda x: (x.get("t_ms") is None, x.get("t_ms") or 0.0))
    rec["event_log"] = evlog[:300]
    return rec


# ---------------------------------------------------------------------------
# turn-mode runner
# ---------------------------------------------------------------------------
async def run_turn_mode(args: argparse.Namespace, spec: Dict[str, Any]) -> Dict[str, Any]:
    uri = args.ws
    st = ConnState()
    async with websockets.connect(uri, max_size=64 * 1024 * 1024) as ws:
        sender = Sender(ws)
        rtask = asyncio.create_task(reader_task(ws, st))
        try:
            ready = await wait_ready(st, 15.0)
            if not ready:
                st.errors.append("not_ready")
                sl = collect_slice(st, time.perf_counter() - 1.0, time.perf_counter(), 0, 0)
                rec = finalize_turn(sl, time.perf_counter(), None, "not_ready", None)
                rec["error"] = "not_ready"
                return rec
            probe = spec.get("probe") or {}
            chunk_samples = int(probe.get("chunk_samples") or 512)
            trailing_ms = float(probe.get("trailing_silence_ms") or 600.0)
            explicit_eos = bool(probe.get("explicit_eos", True))
            pacing = probe.get("pacing") or {"profile": "normal"}
            timeout_s = float(args.timeout)
            save_file = (
                os.path.join(args.save_pcm_dir, f"{args.label}.pcm")
                if args.save_pcm_dir
                else None
            )
            wav_path = spec["wav"]
            raw_format = bool(probe.get("raw_format"))
            ev_start = len(st.events)
            chunk_start = len(st.pcm_chunks)
            slice_start = time.perf_counter()

            raw_meta: Dict[str, Any] = {}
            if raw_format:
                data, sr, ch, bits = load_raw_wav(wav_path)
                pace_sr = float(probe.get("raw_pace_sr") or (sr * ch))
                bpc = chunk_samples * 2 * max(1, ch)
                raw_meta = {
                    "wav_sr": sr,
                    "wav_channels": ch,
                    "wav_bits": bits,
                    "raw_pace_sr": pace_sr,
                    "bytes_per_chunk": bpc,
                    "raw_bytes": len(data),
                }
                pump_info = await pump_bytes(
                    sender, data, bytes_per_chunk=bpc, pace_sr=pace_sr, pacing=pacing
                )
            else:
                samples16 = load_wav_s16_16k(wav_path)
                pump_info = await pump_s16_normal(
                    sender,
                    samples16,
                    chunk_samples=chunk_samples,
                    pacing=pacing,
                )
            t_last_speech = time.perf_counter()
            # trailing silence paced normally at 16k
            if trailing_ms > 0:
                tr = zeros_s16(trailing_ms)
                await pump_s16_normal(sender, tr, chunk_samples=chunk_samples)
            t_eos = time.perf_counter()
            if explicit_eos:
                try:
                    await sender.send_json({"type": "end_of_speech"})
                except Exception as exc:
                    st.errors.append(f"send_eos:{exc}")
            done_reason = await wait_turn_done(st, slice_start, t_eos, timeout_s)
            # small settle to collect trailing messages
            await asyncio.sleep(0.15)
            sl = collect_slice(st, slice_start, t_last_speech, chunk_start, ev_start)
            rec = finalize_turn(sl, t_last_speech, t_eos, done_reason, save_file)
            rec["spec_info"] = {
                "wav": wav_path,
                "raw_format": raw_format,
                "pacing": pacing,
                "chunk_samples": chunk_samples,
                "trailing_silence_ms": trailing_ms,
                "explicit_eos": explicit_eos,
                "pump": {
                    "t_start_rel_ms": rel_ms(pump_info["t_start"], t_last_speech),
                    "t_end_rel_ms": rel_ms(pump_info["t_end"], t_last_speech),
                    "wall_s": round(pump_info["wall_s"], 3),
                    "audio_s": round(pump_info["audio_s"], 3),
                    "n_chunks": pump_info["n_chunks"],
                    **raw_meta,
                },
            }
            if done_reason in ("timeout", "error_event", "conn_closed"):
                rec["error"] = done_reason
            return rec
        finally:
            rtask.cancel()
            try:
                await rtask
            except (asyncio.CancelledError, Exception):
                pass


# ---------------------------------------------------------------------------
# barge-in runner
# ---------------------------------------------------------------------------
async def pump_trailing_and_eos(
    sender: Sender,
    ms_dur: float,
    chunk_samples: int,
    explicit_eos: bool,
) -> Tuple[float, Optional[float]]:
    if ms_dur > 0:
        await pump_s16_normal(sender, zeros_s16(ms_dur), chunk_samples=chunk_samples)
    t_eos = time.perf_counter()
    if explicit_eos:
        try:
            await sender.send_json({"type": "end_of_speech"})
        except Exception:
            pass
    return time.perf_counter(), t_eos


async def pump_phrase_injection(
    sender: Sender,
    phrase_s16: np.ndarray,
    chunk_samples: int,
    trailing_ms: float,
    explicit_eos: bool,
    onset_thr: float = 0.03,
) -> Dict[str, Any]:
    t_start = time.perf_counter()
    x = np.asarray(phrase_s16, dtype=np.int16)
    # estimate audio onset (first sample whose 20ms frame rms is significant)
    fl = 320
    nf = len(x) // fl
    onset_idx = 0
    if nf > 0:
        fr = x[: nf * fl].astype(np.float32).reshape(nf, fl).reshape(nf, fl)
        rms = np.sqrt(np.mean(fr * fr, axis=1))
        thr = max(300.0, float(rms.max()) * onset_thr)
        idxs = np.where(rms >= thr)[0]
        if len(idxs):
            onset_idx = int(idxs[0] * fl)
    pump_info = await pump_s16_normal(
        sender, x, chunk_samples=chunk_samples, pacing={"profile": "normal"}
    )
    t_phrase_end = time.perf_counter()
    t_after, t_eos = await pump_trailing_and_eos(
        sender, trailing_ms, chunk_samples, explicit_eos
    )
    return {
        "t_start": t_start,
        "t_onset": t_start + onset_idx / float(SR),
        "t_phrase_end": t_phrase_end,
        "t_end": time.perf_counter(),
        "audio_s": len(x) / float(SR),
        "wall_s": round(pump_info["wall_s"], 3),
    }


def echo_lookup(
    plays: List[Dict[str, Any]],
    start_wall: float,
    n_samples: int,
    gain: float,
    sr_out: int = SR,
) -> np.ndarray:
    out = np.zeros(n_samples, dtype=np.float32)
    end_wall = start_wall + n_samples / float(sr_out)
    for p in plays:
        ps, pe = p["start"], p["end"]
        if pe <= start_wall or ps >= end_wall:
            continue
        arr = p.get("_s16_16k")
        if arr is None:
            body = p["body"]
            b = np.frombuffer(body, dtype="<i2").astype(np.float32) / 32768.0
            sr_p = int(p["sr"] or 24000)
            if sr_p != sr_out:
                b = wavlib.resample_fft(b, sr_p, sr_out)
            p["_s16_16k"] = b
            arr = b
        ov_s = max(ps, start_wall)
        ov_e = min(pe, end_wall)
        if ov_e <= ov_s:
            continue
        i0 = int(round((ov_s - ps) * sr_out))
        i1 = int(round((ov_e - ps) * sr_out))
        i0 = max(0, min(len(arr), i0))
        i1 = max(0, min(len(arr), i1))
        j0 = int(round((ov_s - start_wall) * sr_out))
        j0 = max(0, min(n_samples, j0))
        m = min(i1 - i0, n_samples - j0)
        if m > 0:
            out[j0 : j0 + m] = arr[i0 : i0 + m]
    out *= gain
    return np.clip(np.round(out * 32767.0), -32768, 32767).astype("<i2")


async def pump_echo_loopback(
    sender: Sender,
    st: ConnState,
    delay_ms: float,
    gain_db: float,
    max_play_ms: float,
    chunk_samples: int,
    trailing_ms: float,
    explicit_eos: bool,
) -> Dict[str, Any]:
    delay_s = delay_ms / 1000.0
    gain = 10.0 ** (gain_db / 20.0)
    tick_s = chunk_samples / float(SR)
    n_ticks = max(1, int(math.ceil(max_play_ms / 1000.0 / tick_s)))
    t0 = time.perf_counter()
    non_silent_ticks = 0
    first_echo_energy_t: Optional[float] = None
    for k in range(n_ticks):
        target = t0 + k * tick_s
        if target > time.perf_counter():
            await sleep_until(target)
        t_send = time.perf_counter()
        seg = echo_lookup(st.plays, t_send - delay_s, chunk_samples, gain)
        if first_echo_energy_t is None and float(np.max(np.abs(seg))) > 50:
            first_echo_energy_t = t_send
            non_silent_ticks += 1
        await sender.send_bin(s16_bytes(seg))
    t_play_end = time.perf_counter()
    t_after, t_eos = await pump_trailing_and_eos(
        sender, trailing_ms, chunk_samples, explicit_eos
    )
    return {
        "t_start": t0,
        "t_onset": first_echo_energy_t,
        "t_phrase_end": t_play_end,
        "t_end": time.perf_counter(),
        "audio_s": n_ticks * tick_s,
        "wall_s": round(t_after - t0, 3),
        "delay_ms": delay_ms,
        "gain_db": gain_db,
        "max_play_ms": max_play_ms,
        "non_silent_ticks": non_silent_ticks,
    }


async def run_bargein_mode(
    args: argparse.Namespace, spec: Dict[str, Any]
) -> Dict[str, Any]:
    uri = args.ws
    st = ConnState()
    out: Dict[str, Any] = {}
    async with websockets.connect(uri, max_size=64 * 1024 * 1024) as ws:
        sender = Sender(ws)
        rtask = asyncio.create_task(reader_task(ws, st))
        try:
            if not await wait_ready(st, 15.0):
                return {"error": "not_ready", "errors": list(st.errors)}
            probe = spec.get("probe") or {}
            inj = spec.get("injection") or {}
            inj_type = str(inj.get("type") or "none")
            trigger = inj.get("trigger") or {"event": "none"}
            trig_event = str(trigger.get("event") or "none")
            chunk_samples = int(probe.get("chunk_samples") or 512)
            q_trail_ms = float(probe.get("query_trailing_silence_ms", 500.0))
            i_trail_ms = float(probe.get("inject_trailing_silence_ms", 600.0))
            q_eos = bool(probe.get("query_explicit_eos", True))
            i_eos = bool(probe.get("inject_explicit_eos", True))
            timeout_s = float(args.timeout)
            wait_timeout = max(20.0, timeout_s)

            query_wav = spec["query_wav"]
            query_s16 = load_wav_s16_16k(query_wav)

            ev_start = len(st.events)
            chunk_start = len(st.pcm_chunks)
            slice_start = time.perf_counter()

            # ---- query speech pump --------------------------------------
            await pump_s16_normal(
                sender, query_s16, chunk_samples=chunk_samples, pacing={"profile": "normal"}
            )
            t_last_speech = time.perf_counter()

            # phrase/noise file for injection
            phrase_s16: Optional[np.ndarray] = None
            phrase_text = ""
            if inj_type in ("speech", "backchannel", "noise", "client_json"):
                pinfo = inj.get("phrase_info") or {}
                pw = pinfo.get("wav")
                if pw:
                    phrase_s16 = load_wav_s16_16k(pw)
                    phrase_text = str(pinfo.get("text") or "")

            t_trigger_abs: Optional[float] = None
            t_inj_start: Optional[float] = None
            t_inj_onset: Optional[float] = None
            t_inj_end: Optional[float] = None
            t_client_json: Optional[float] = None
            trigger_status = "not_triggered"
            inj_info: Dict[str, Any] = {}

            async def do_injection(t_trig: float) -> None:
                nonlocal t_inj_start, t_inj_onset, t_inj_end, t_client_json
                if inj_type == "none":
                    return
                if inj_type == "client_json":
                    t_client_json = time.perf_counter()
                    await sender.send_json({"type": "barge_in"})
                    await asyncio.sleep(0.1)
                    if phrase_s16 is not None:
                        inf = await pump_phrase_injection(
                            sender, phrase_s16, chunk_samples, i_trail_ms, i_eos
                        )
                        t_inj_start = inf["t_start"]
                        t_inj_onset = inf["t_onset"]
                        t_inj_end = inf["t_end"]
                        inj_info.update(inf)
                    return
                if inj_type in ("speech", "backchannel"):
                    if phrase_s16 is not None:
                        inf = await pump_phrase_injection(
                            sender, phrase_s16, chunk_samples, i_trail_ms, i_eos
                        )
                        t_inj_start = inf["t_start"]
                        t_inj_onset = inf["t_onset"]
                        t_inj_end = inf["t_end"]
                        inj_info.update(inf)
                    return
                if inj_type == "noise":
                    if phrase_s16 is not None:
                        inf = await pump_phrase_injection(
                            sender,
                            phrase_s16,
                            chunk_samples,
                            i_trail_ms,
                            i_eos,
                            onset_thr=0.05,
                        )
                        t_inj_start = inf["t_start"]
                        t_inj_onset = inf["t_onset"]
                        t_inj_end = inf["t_end"]
                        inj_info.update(inf)
                    return
                if inj_type == "echo_loopback":
                    echo = inj.get("echo") or {}
                    inf = await pump_echo_loopback(
                        sender,
                        st,
                        delay_ms=float(echo.get("delay_ms", 80)),
                        gain_db=float(echo.get("gain_db", -20)),
                        max_play_ms=float(echo.get("max_play_ms", 3500)),
                        chunk_samples=chunk_samples,
                        trailing_ms=i_trail_ms,
                        explicit_eos=i_eos,
                    )
                    t_inj_start = inf["t_start"]
                    t_inj_onset = inf["t_onset"] or inf["t_start"]
                    t_inj_end = inf["t_end"]
                    inj_info.update(inf)
                    return

            def find_barge_since(t_since: Optional[float]) -> Optional[Dict[str, Any]]:
                if t_since is None:
                    return None
                for b in st.barge_events:
                    if b["t"] >= slice_start and b["t"] >= t_since - 0.05:
                        return b
                return None

            if trig_event == "after_last_speech_ms":
                at_ms = float(trigger.get("at_ms", 0.0))
                target = t_last_speech + at_ms / 1000.0
                await pump_silence_until(sender, target, chunk_samples=chunk_samples)
                t_trigger_abs = time.perf_counter()
                trigger_status = "triggered_after_last_speech"
                await do_injection(t_trigger_abs)
            elif trig_event == "none":
                t_trigger_abs = t_last_speech
                trigger_status = "no_trigger"
                # pump query trailing silence + EOS normally
                _, t_eos_q = await pump_trailing_and_eos(
                    sender, q_trail_ms, chunk_samples, q_eos
                )
                # wait for old turn to finish (control) or settle
                t_wait0 = time.perf_counter()
                while time.perf_counter() - t_wait0 < wait_timeout:
                    if any(f["t"] >= slice_start for f in st.llm_finals):
                        break
                    asr_after = [a for a in st.asr_events if a["t"] >= slice_start]
                    if (
                        asr_after
                        and not asr_after[-1]["text"].strip()
                        and st.last_state == "idle"
                    ):
                        break
                    if st.conn_closed:
                        break
                    await asyncio.sleep(0.01)
                await asyncio.sleep(0.25)
            else:
                # normal: pump query trailing silence + EOS first
                _, t_eos_q = await pump_trailing_and_eos(
                    sender, q_trail_ms, chunk_samples, q_eos
                )
                triggered = False
                target_abs: Optional[float] = None
                if trig_event == "first_pcm":
                    at_ms = float(trigger.get("at_ms", 0.0))
                    t_wait0 = time.perf_counter()
                    while time.perf_counter() - t_wait0 < 20.0:
                        if st.first_pcm_abs is not None:
                            break
                        if st.conn_closed:
                            break
                        await asyncio.sleep(0.002)
                    if st.first_pcm_abs is not None:
                        triggered = True
                        target_abs = st.first_pcm_abs + at_ms / 1000.0
                elif trig_event == "playback_ms":
                    at_ms = float(trigger.get("at_ms", 0.0))
                    t_wait0 = time.perf_counter()
                    while time.perf_counter() - t_wait0 < 30.0:
                        if st.first_pcm_abs is not None:
                            pm = played_ms_at(time.perf_counter(), st.plays)
                            if pm >= at_ms:
                                triggered = True
                                break
                            # all audio finished and played out before reaching at_ms?
                            if (
                                st.llm_finals
                                and any(f["t"] >= slice_start for f in st.llm_finals)
                                and st.play_end_abs is not None
                                and time.perf_counter() >= st.play_end_abs + 0.05
                                and pm + 5.0 < at_ms
                            ):
                                triggered = True
                                break
                        if st.conn_closed:
                            break
                        await asyncio.sleep(0.004)
                elif trig_event == "tts_clause":
                    want_idx = int(trigger.get("clause_idx", 0))
                    off_ms = float(trigger.get("offset_ms", 0.0))
                    t_wait0 = time.perf_counter()
                    while time.perf_counter() - t_wait0 < 30.0:
                        hits = [
                            c
                            for c in st.tts_clauses
                            if c["t"] >= slice_start and c.get("clause_idx") == want_idx
                        ]
                        if hits:
                            triggered = True
                            target_abs = hits[0]["t"] + off_ms / 1000.0
                            break
                        if (
                            any(f["t"] >= slice_start for f in st.llm_finals)
                            and st.play_end_abs is not None
                            and time.perf_counter() > st.play_end_abs + 0.2
                        ):
                            break
                        if st.conn_closed:
                            break
                        await asyncio.sleep(0.004)
                if triggered:
                    if target_abs is not None:
                        await sleep_until(target_abs)
                    t_trigger_abs = time.perf_counter()
                    trigger_status = "triggered"
                    await do_injection(t_trigger_abs)
                else:
                    trigger_status = "trigger_timeout"
                    st.errors.append(f"trigger_timeout:{trig_event}")
                    # let any active old turn settle before follow-up
                    t_wait_to = time.perf_counter()
                    while time.perf_counter() - t_wait_to < 15.0:
                        if any(f["t"] >= slice_start for f in st.llm_finals):
                            break
                        if time.perf_counter() - t_wait_to > 2.0 and st.last_state in ("idle", "listening"):
                            break
                        if st.conn_closed:
                            break
                        await asyncio.sleep(0.02)
                    await asyncio.sleep(0.25)

            # for non-control injection: wait for post-injection settle
            if trig_event != "none" and t_trigger_abs is not None:
                t_wait0 = time.perf_counter()
                while time.perf_counter() - t_wait0 < wait_timeout:
                    t = time.perf_counter()
                    post_finals = [f for f in st.llm_finals if f["t"] >= t_trigger_abs]
                    asr_after = [
                        a
                        for a in st.asr_events
                        if a["t"] >= (t_inj_start or t_trigger_abs) - 0.05
                    ]
                    barge_after = [
                        b for b in st.barge_events if b["t"] >= t_trigger_abs - 0.05
                    ]
                    quiet = t - (st.last_activity_abs or t)
                    # Guard against a stale pre-injection quiet interval: a
                    # long injection (e.g. "不对，等等") can leave the last WS
                    # activity >1.6 s old at t_inj_end because the post-barge
                    # ASR/state events arrive a few ms AFTER the EOS is sent.
                    # Require the quiet interval to start no earlier than
                    # t_inj_end, otherwise the follow-up races the new turn.
                    last_act = st.last_activity_abs or 0.0
                    inj_settled = (
                        t_inj_end is not None
                        and (t - max(t_inj_end, last_act)) >= 1.6
                    )
                    # any llm_final after trigger: either uninterrupted old turn completed
                    # (no barge) or injection-elicited new turn completed.
                    if post_finals:
                        await asyncio.sleep(0.25)
                        break
                    if asr_after and not asr_after[-1]["text"].strip():
                        if st.last_state == "idle" and t - asr_after[-1]["t"] >= 0.4:
                            break
                    if (
                        t_inj_end is not None
                        and t > t_inj_end
                        and (barge_after or asr_after)
                        and inj_settled
                        and st.last_state in ("idle", "listening")
                    ):
                        break
                    if (
                        t_inj_end is not None
                        and barge_after
                        and not post_finals
                        and st.last_state not in ("thinking", "speaking")
                    ):
                        # Only give up after 6s of quiet if the gateway is NOT
                        # actively producing a post-barge turn (a long reply
                        # can have >1.6s TTS clause synthesis pauses).
                        if t - max(t_inj_end, t_trigger_abs) > 6.0 and inj_settled:
                            break
                    if st.conn_closed:
                        break
                    await asyncio.sleep(0.01)
                await asyncio.sleep(0.25)

            # ---- post-hoc analysis of main phase -----------------------
            t_end_main = time.perf_counter()
            sl = collect_slice(st, slice_start, t_last_speech, chunk_start, ev_start)
            query_asr = sl["asr_evs"][0] if sl["asr_evs"] else None
            # barge events after query started
            barge_events = [
                {
                    "t_ms": rel_ms(b["t"], t_last_speech),
                    "t_from_trigger_ms": rel_ms(b["t"], t_trigger_abs),
                    "reason": b.get("reason"),
                    "epoch": b.get("epoch"),
                }
                for b in sl["barges"]
            ]
            barge_after = [b for b in sl["barges"] if t_trigger_abs is not None and b["t"] >= t_trigger_abs - 0.05]
            barge_first = barge_after[0] if barge_after else None
            first_barge_t = barge_first["t"] if barge_first else None

            old_epoch = st.first_epoch
            # PCM chunks grouped by epoch
            chunks_slice = sl["chunks"]
            epochs: List[int] = []
            by_epoch: Dict[int, List[Dict[str, Any]]] = {}
            for c in chunks_slice:
                ep = int(c["epoch"])
                if ep not in by_epoch:
                    by_epoch[ep] = []
                    epochs.append(ep)
                by_epoch[ep].append(c)

            save_dir = args.save_pcm_dir or ""
            if save_dir:
                os.makedirs(save_dir, exist_ok=True)
            pcm_segments: List[Dict[str, Any]] = []
            for ep in epochs:
                cs = by_epoch[ep]
                body = b"".join(c["body"] for c in cs)
                fn = os.path.join(save_dir, f"{args.label}_ep{ep}.pcm") if save_dir else None
                if fn:
                    with open(fn, "wb") as fh:
                        fh.write(body)
                seg_tl = build_timeline(
                    [(ms(c["t"] - cs[0]["t"]), c["bytes"], c["sr"]) for c in cs]
                )
                pcm_segments.append(
                    {
                        "epoch": ep,
                        "sr": cs[0]["sr"],
                        "chunks": len(cs),
                        "bytes": len(body),
                        "sha256": sha256_bytes(body),
                        "first_t_ms": rel_ms(cs[0]["t"], t_last_speech),
                        "last_t_ms": rel_ms(cs[-1]["t"], t_last_speech),
                        "first_t_from_trigger_ms": rel_ms(cs[0]["t"], t_trigger_abs),
                        "last_t_from_trigger_ms": rel_ms(cs[-1]["t"], t_trigger_abs),
                        "pcm_audio_ms": seg_tl["pcm_audio_ms"],
                        "max_gap_ms": seg_tl["max_gap_ms"],
                        "max_underrun_ms": seg_tl["max_underrun_ms"],
                        "total_underrun_ms": seg_tl["total_underrun_ms"],
                        "timeline": seg_tl["pcm_chunk_timeline"],
                        "file": fn,
                    }
                )

            # stale old-epoch PCM after barge event / after new epoch starts
            stale_after_barge = []
            stale_after_new_epoch = []
            new_first_pcm_t: Optional[float] = None
            if old_epoch is not None:
                other_eps = [ep for ep in epochs if ep != old_epoch]
                if other_eps:
                    new_first_pcm_t = min(
                        c["t"] for c in chunks_slice if int(c["epoch"]) != old_epoch
                    )
            old_chunks = [c for c in chunks_slice if old_epoch is not None and int(c["epoch"]) == old_epoch]
            if first_barge_t is not None:
                stale_after_barge = [c for c in old_chunks if c["t"] > first_barge_t + 1e-4]
            if new_first_pcm_t is not None:
                stale_after_new_epoch = [
                    c
                    for c in old_chunks
                    if c["t"] > new_first_pcm_t + 1e-4
                ]
            last_old_pcm_t = max((c["t"] for c in old_chunks), default=None)
            old_pcm_before_barge = [
                c for c in old_chunks if first_barge_t is None or c["t"] <= first_barge_t + 1e-4
            ]

            # post-injection ASR / LLM final epochs
            asr_after = [
                {
                    "t_ms": rel_ms(a["t"], t_last_speech),
                    "t_from_trigger_ms": rel_ms(a["t"], t_trigger_abs),
                    "text": a["text"],
                    "trigger": a["trigger"],
                    "epoch": a.get("epoch"),
                    "asr_ms": a.get("asr_ms"),
                }
                for a in sl["asr_evs"]
                if t_trigger_abs is not None and a["t"] >= t_trigger_abs - 0.05
            ]
            finals_after = [
                f for f in sl["finals"] if t_trigger_abs is not None and f["t"] >= t_trigger_abs - 0.05
            ]
            old_final = None
            new_final = None
            for f in finals_after:
                if old_epoch is not None and f.get("epoch") == old_epoch:
                    if old_final is None:
                        old_final = f
                else:
                    if new_final is None:
                        new_final = f
            any_final_after = finals_after[0] if finals_after else None

            # Build main-phase rec
            rec: Dict[str, Any] = {
                "t_last_speech_perf": round(t_last_speech, 6),
                "trigger_status": trigger_status,
                "t_trigger_rel_ms": rel_ms(t_trigger_abs, t_last_speech),
                "injection_type": inj_type,
                "trigger_event": trig_event,
                "trigger": trigger,
                "injection_phrase_text": phrase_text,
                "t_inj_start_rel_ms": rel_ms(t_inj_start, t_last_speech),
                "t_inj_onset_rel_ms": rel_ms(t_inj_onset, t_last_speech),
                "t_inj_end_rel_ms": rel_ms(t_inj_end, t_last_speech),
                "t_inj_start_from_trigger_ms": rel_ms(t_inj_start, t_trigger_abs),
                "t_inj_end_from_trigger_ms": rel_ms(t_inj_end, t_trigger_abs),
                "inj_audio_s": round(inj_info.get("audio_s", 0.0), 3),
                "inj_info": {
                    k: (round(v, 4) if isinstance(v, float) else v)
                    for k, v in inj_info.items()
                    if k
                    in (
                        "delay_ms",
                        "gain_db",
                        "max_play_ms",
                        "non_silent_ticks",
                        "wall_s",
                    )
                },
                "t_client_json_rel_ms": rel_ms(t_client_json, t_last_speech),
                "query_asr_text": query_asr["text"] if query_asr else None,
                "query_trigger": query_asr["trigger"] if query_asr else None,
                "query_asr_ms": query_asr.get("asr_ms") if query_asr else None,
                "t_query_asr_rel_ms": rel_ms(query_asr["t"], t_last_speech)
                if query_asr
                else None,
                "asr_final_count": len(sl["asr_evs"]),
                "asr_final_texts": [
                    {
                        "t_ms": rel_ms(a["t"], t_last_speech),
                        "t_from_trigger_ms": rel_ms(a["t"], t_trigger_abs),
                        "text": a["text"],
                        "trigger": a["trigger"],
                        "epoch": a.get("epoch"),
                        "asr_ms": a.get("asr_ms"),
                    }
                    for a in sl["asr_evs"][:8]
                ],
                "asr_after_inject": asr_after,
                "barge_in_count": len(sl["barges"]),
                "barge_events": barge_events,
                "barge_reasons": [b["reason"] for b in sl["barges"]],
                "barge_during_active": barge_first is not None,
                "old_epoch": old_epoch,
                "epochs_order": epochs,
                "pcm_segments": pcm_segments,
                "pcm_total_chunks": len(chunks_slice),
                "pcm_total_bytes": sum(c["bytes"] for c in chunks_slice),
                "pcm_sha256": sha256_bytes(b"".join(c["body"] for c in chunks_slice))
                if chunks_slice
                else None,
                "first_pcm_rel_ms": rel_ms(st.first_pcm_abs, t_last_speech),
                "client_ttfa_ms": rel_ms(st.first_pcm_abs, t_last_speech),
                "last_old_epoch_pcm_rel_ms": rel_ms(last_old_pcm_t, t_last_speech),
                "old_pcm_chunks_before_barge": len(old_pcm_before_barge),
                "old_pcm_bytes_before_barge": sum(c["bytes"] for c in old_pcm_before_barge),
                "old_pcm_chunks_total": len(old_chunks),
                "stale_old_epoch_chunks_after_barge_event": len(stale_after_barge),
                "stale_old_epoch_bytes_after_barge_event": sum(
                    c["bytes"] for c in stale_after_barge
                ),
                "stale_old_epoch_last_after_barge_event_ms": rel_ms(
                    max((c["t"] for c in stale_after_barge), default=None), first_barge_t
                ),
                "stale_old_epoch_chunks_after_new_epoch": len(stale_after_new_epoch),
                "new_epoch_first_pcm_rel_ms": rel_ms(new_first_pcm_t, t_last_speech),
                "new_epoch_first_pcm_from_barge_ms": rel_ms(
                    new_first_pcm_t, first_barge_t
                ),
                "llm_final_count": len(sl["finals"]),
                "old_turn_uninterrupted_final": bool(old_final is not None),
                "old_turn_llm_text": old_final["text"] if old_final else None,
                "old_turn_final_rel_ms": rel_ms(old_final["t"], t_last_speech)
                if old_final
                else None,
                "new_turn_final": bool(new_final is not None),
                "new_turn_llm_text": new_final["text"] if new_final else None,
                "new_turn_final_epoch": new_final.get("epoch") if new_final else None,
                "new_turn_final_rel_ms": rel_ms(new_final["t"], t_last_speech)
                if new_final
                else None,
                "new_turn_final_from_trigger_ms": rel_ms(
                    new_final["t"], t_trigger_abs
                )
                if new_final
                else None,
                "any_final_after_trigger": bool(any_final_after is not None),
                "tts_clauses": [
                    {
                        "clause_idx": c.get("clause_idx"),
                        "rel_ms": rel_ms(c["t"], t_last_speech),
                        "text": c.get("text"),
                        "tts_ms": c.get("tts_ms"),
                        "audio_ms": c.get("audio_ms"),
                        "sample_rate": c.get("sample_rate"),
                        "epoch": c.get("epoch"),
                    }
                    for c in sl["tts"]
                ],
                "llm_deltas_by_epoch": {},
                "errors": [str(e.get("message")) for e in sl["errs"]] + list(st.errors),
                "state_seq": [
                    [rel_ms(s["t"], t_last_speech), s.get("state"), s.get("epoch")]
                    for s in sl["states"][:200]
                ],
                "last_state_after_main": st.last_state,
                "event_log": [],
            }
            # llm deltas grouped by epoch (for duplicate prefix / partial inspection)
            by_ep_delta: Dict[int, str] = {}
            for d in sl["deltas"]:
                ep = int(d.get("epoch") if d.get("epoch") is not None else -1)
                by_ep_delta[ep] = by_ep_delta.get(ep, "") + d["delta"]
            rec["llm_deltas_by_epoch"] = {str(k): v[:600] for k, v in by_ep_delta.items()}

            # barge stop latency metrics
            if first_barge_t is not None:
                rec["barge_first_reason"] = barge_first.get("reason")
                rec["barge_first_t_rel_ms"] = rel_ms(first_barge_t, t_last_speech)
                rec["barge_stop_latency_from_trigger_ms"] = rel_ms(
                    first_barge_t, t_trigger_abs
                )
                rec["barge_stop_latency_from_inj_start_ms"] = rel_ms(
                    first_barge_t, t_inj_start
                )
                rec["barge_stop_latency_from_inj_onset_ms"] = rel_ms(
                    first_barge_t, t_inj_onset
                )
                if last_old_pcm_t is not None:
                    rec["old_pcm_last_minus_barge_ms"] = rel_ms(
                        last_old_pcm_t, first_barge_t
                    )
                if t_trigger_abs is not None and last_old_pcm_t is not None:
                    rec["audio_stop_latency_from_trigger_ms"] = rel_ms(
                        last_old_pcm_t, t_trigger_abs
                    )
                if t_client_json is not None and last_old_pcm_t is not None:
                    rec["client_json_audio_stop_latency_ms"] = rel_ms(
                        last_old_pcm_t, t_client_json
                    )
                if t_client_json is not None:
                    rec["client_json_barge_event_latency_ms"] = rel_ms(
                        first_barge_t, t_client_json
                    )
            else:
                rec["barge_first_reason"] = None
            # log summary
            evlog = []
            for e in sl["events"]:
                kind = e.get("type")
                if kind in ("llm_delta", "state"):
                    continue
                d = e.get("data") or {}
                short: Dict[str, Any] = {"t_ms": rel_ms(e["t"], t_last_speech), "type": kind}
                if kind == "asr_final":
                    short["text"] = (d.get("text") or "")[:80]
                    short["trigger"] = d.get("trigger")
                    short["epoch"] = d.get("epoch")
                elif kind == "tts_clause":
                    short["clause_idx"] = d.get("clause_idx")
                    short["audio_ms"] = d.get("audio_ms")
                    short["epoch"] = d.get("epoch")
                elif kind == "llm_final":
                    short["epoch"] = d.get("epoch")
                    short["chars"] = len(d.get("text") or "")
                elif kind == "barge_in":
                    short["reason"] = d.get("reason")
                    short["epoch"] = d.get("epoch")
                elif kind == "error":
                    short["message"] = d.get("message")
                evlog.append(short)
            evlog.sort(key=lambda x: x.get("t_ms") or 0.0)
            rec["event_log"] = evlog[:300]
            out.update(rec)

            # ---- follow-up turn on same WS -----------------------------
            fu = spec.get("followup")
            if fu:
                await asyncio.sleep(0.15)
                fu_wav = fu["wav"]
                fu_samples = load_wav_s16_16k(fu_wav)
                fu_trail = float(fu.get("trailing_silence_ms", 600.0))
                fu_eos = bool(fu.get("explicit_eos", True))
                fu_ev_start = len(st.events)
                fu_chunk_start = len(st.pcm_chunks)
                fu_slice_start = time.perf_counter()
                fu_save = (
                    os.path.join(args.save_pcm_dir, f"{args.label}_followup.pcm")
                    if args.save_pcm_dir
                    else None
                )
                await pump_s16_normal(
                    sender,
                    fu_samples,
                    chunk_samples=chunk_samples,
                    pacing={"profile": "normal"},
                )
                fu_t_last = time.perf_counter()
                fu_t_eos = fu_t_last
                if fu_trail > 0:
                    await pump_s16_normal(
                        sender, zeros_s16(fu_trail), chunk_samples=chunk_samples
                    )
                fu_t_eos = time.perf_counter()
                if fu_eos:
                    try:
                        await sender.send_json({"type": "end_of_speech"})
                    except Exception as exc:
                        st.errors.append(f"fu_send_eos:{exc}")
                fu_reason = await wait_turn_done(
                    st, fu_slice_start, fu_t_eos, min(timeout_s, 60.0)
                )
                await asyncio.sleep(0.2)
                fu_sl = collect_slice(
                    st, fu_slice_start, fu_t_last, fu_chunk_start, fu_ev_start
                )
                fu_rec = finalize_turn(fu_sl, fu_t_last, fu_t_eos, fu_reason, fu_save)
                fu_rec["followup_text_expected"] = str(fu.get("text") or "")
                fu_rec["post_state"] = st.last_state
                out["followup"] = fu_rec
            out["last_state_end"] = st.last_state
            out["errors_all"] = list(st.errors)
            if trigger_status == "trigger_timeout":
                out["error"] = "trigger_timeout"
            elif out.get("errors"):
                out["error"] = ";".join(out["errors"][:3])
            return out
        except Exception as exc:
            st.errors.append(f"probe_exc:{type(exc).__name__}:{exc}")
            out["error"] = f"probe_exc:{type(exc).__name__}:{exc}"
            out["errors_all"] = list(st.errors)
            return out
        finally:
            rtask.cancel()
            try:
                await rtask
            except (asyncio.CancelledError, Exception):
                pass


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
async def run_spec(args: argparse.Namespace, spec: Dict[str, Any]) -> Dict[str, Any]:
    mode = str(spec.get("mode") or "turn")
    if mode == "bargein":
        return await run_bargein_mode(args, spec)
    return await run_turn_mode(args, spec)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ws", default="ws://127.0.0.1:18400/ws/voice")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--json-out", required=True)
    ap.add_argument("--label", default="case")
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("--save-pcm-dir", default="")
    args = ap.parse_args()
    from urllib.parse import urlparse

    port = urlparse(args.ws).port or 80
    if port in FORBIDDEN_PORTS:
        print(f"[probe] refusing production port {port}", file=sys.stderr)
        return 2
    with open(args.spec, "r", encoding="utf-8") as fh:
        spec = json.load(fh)
    t0 = time.perf_counter()
    try:
        row = asyncio.run(run_spec(args, spec))
    except Exception as exc:
        row = {"error": f"top_exc:{type(exc).__name__}:{exc}"}
    row["label"] = args.label
    row["spec_mode"] = spec.get("mode", "turn")
    row["probe_elapsed_s"] = round(time.perf_counter() - t0, 2)
    out_dir = os.path.dirname(os.path.abspath(args.json_out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(args.json_out, "w", encoding="utf-8") as fh:
        json.dump(row, fh, ensure_ascii=False, indent=1)
    print(
        f"[probe] label={args.label} mode={row.get('spec_mode')} "
        f"asr={row.get('asr_text')!r} trigger={row.get('trigger')} "
        f"llm_chars={len(row.get('llm_text') or '')} "
        f"ttfa={row.get('client_ttfa_ms')} err={row.get('error') or '-'}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
