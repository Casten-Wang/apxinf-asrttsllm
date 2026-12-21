#!/usr/bin/env python3
"""Edge/protocol/soak client probe library for the isolated NX stack.

Reuses the metric definitions of /tmp/suite2/bundle/nx_system_probe.py and
run_p1_ab.simulate_playback_from_probe (client-visible TTFA, PCM gap/underrun,
clause audio accounting, replay arrival margins).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import statistics
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import soundfile as sf
import websockets
from websockets.exceptions import ConnectionClosed

DEFAULT_WS = "ws://127.0.0.1:18400/ws/voice"
FORBIDDEN_PORTS = {8100, 8101, 8102, 8103, 8104}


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
        "mean": round(sum(s) / len(s), 1),
        "n": len(s),
    }


def load_pcm(path: str) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Same client-side handling as nx_system_probe.load_pcm()."""
    info = sf.info(path)
    audio, sr = sf.read(path, dtype="float32")
    orig_sr, orig_ch = int(sr), int(info.channels)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != 16000:
        n_out = int(len(audio) * 16000 / sr)
        audio = np.interp(
            np.linspace(0, 1, n_out, endpoint=False),
            np.linspace(0, 1, len(audio), endpoint=False),
            audio,
        ).astype(np.float32)
    pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16)
    meta = {
        "orig_sr": orig_sr,
        "orig_channels": orig_ch,
        "orig_frames": int(info.frames),
        "orig_duration_s": round(info.frames / max(1, orig_sr), 3),
        "client_pcm_samples": int(len(pcm)),
    }
    return pcm, meta


def simulate_playback_from_probe(row: Dict[str, Any]) -> Dict[str, Any]:
    """Exact copy of run_p1_ab.simulate_playback_from_probe (compact)."""
    timeline = row.get("pcm_chunk_timeline") or []
    chunks: List[Dict[str, Any]] = []
    for ch in timeline:
        if not isinstance(ch, dict):
            continue
        sr = int(ch.get("sr") or row.get("first_sr") or 24000)
        nbytes = int(ch.get("bytes") or 0)
        chunks.append({"t_rel_ms": float(ch.get("rel_ms") or 0.0), "n": max(0, nbytes // 2), "sr": sr})
    # Note: probe timeline rows omit sr; recover from first_sr (all 24 kHz here).
    sr0 = int(row.get("first_sr") or 24000)
    for ch in chunks:
        ch["sr"] = sr0
    clause_n_samples: List[int] = []
    for c in row.get("tts_clauses") or []:
        if not isinstance(c, dict):
            continue
        ams = c.get("audio_ms")
        if ams is None:
            continue
        csr = int(c.get("sample_rate") or sr0 or 24000)
        try:
            clause_n_samples.append(int(round(float(ams) * csr / 1000.0)))
        except Exception:
            continue
    if not chunks:
        return {"n_chunks": 0, "n_gaps": 0, "n_gaps_ge_50": 0, "n_items_with_gaps": 0,
                "min_arrival_margin_ms": None, "clause_margins": []}
    gaps: List[float] = []
    play_end: Optional[float] = None
    chunk_play: List[Tuple[float, float, float]] = []
    for ch in chunks:
        arr = float(ch["t_rel_ms"])
        dur = ch["n"] / max(1, int(ch["sr"])) * 1000.0
        if play_end is None:
            start = arr + 20.0
        elif play_end < arr:
            gaps.append((arr + 20.0) - play_end)
            start = arr + 20.0
        else:
            start = play_end
        end = start + dur
        play_end = end
        chunk_play.append((arr, start, end))
    clause_margins: List[Dict[str, Any]] = []
    if clause_n_samples:
        bounds: List[Tuple[int, int]] = []
        cur = 0
        for n in clause_n_samples:
            bounds.append((cur, cur + n))
            cur += n
        chunk_starts: List[int] = []
        cur = 0
        for ch in chunks:
            chunk_starts.append(cur)
            cur += int(ch["n"])
        first_arrs: List[Optional[float]] = []
        last_ends: List[Optional[float]] = []
        for cs, ce in bounds:
            idxs = [k for k, st in enumerate(chunk_starts) if cs <= st < ce]
            if idxs:
                first_arrs.append(chunk_play[idxs[0]][0])
                last_ends.append(chunk_play[idxs[-1]][2])
            else:
                first_arrs.append(None)
                last_ends.append(None)
        for ci in range(1, len(bounds)):
            pe, na = last_ends[ci - 1], first_arrs[ci]
            if pe is not None and na is not None:
                clause_margins.append({
                    "clause": ci,
                    "prev_play_end_ms": round(pe, 1),
                    "next_first_arrival_ms": round(na, 1),
                    "arrival_margin_ms": round(pe - na, 1),
                })
    margins = [float(m["arrival_margin_ms"]) for m in clause_margins]
    return {
        "n_chunks": len(chunks),
        "n_gaps": len(gaps),
        "n_gaps_ge_50": sum(1 for g in gaps if g >= 50.0),
        "n_items_with_gaps": 1 if gaps else 0,
        "min_arrival_margin_ms": round(min(margins), 1) if margins else None,
        "n_clause_margins": len(margins),
        "clause_margins": clause_margins,
    }


def _finalize_turn(rec: Dict[str, Any]) -> Dict[str, Any]:
    t0 = rec.get("_t_last_speech_abs")
    rec.pop("_t_send0_abs", None)
    rec.pop("_t_last_speech_abs", None)
    t_eos_abs = rec.pop("_t_eos_abs", t0)
    if t0 is None:
        rec["error"] = rec.get("error") or "no_t_last_speech"
        return rec

    def rel(key_abs: str, key_rel: str) -> None:
        v = rec.get(key_abs)
        if v is not None:
            rec[key_rel] = round((v - t0) * 1000.0, 1)

    rel("t_asr_final_abs", "t_asr_final_rel")
    rel("t_delta1_abs", "t_delta1_rel")
    rel("t_metrics_abs", "t_metrics_rel")
    rel("t_first_pcm_abs", "t_first_pcm_rel")
    rel("t_final_abs", "t_final_rel")
    rec["t_eos_rel"] = round((t_eos_abs - t0) * 1000.0, 1) if t_eos_abs is not None else None
    rec["ttfb_text_ms"] = rec.get("t_asr_final_rel")
    rec["ttfb_llm_delta_ms"] = rec.get("t_delta1_rel")
    rec["ttfb_audio_ms"] = rec.get("t_first_pcm_rel")
    rec["client_ttfa_ms"] = rec.get("t_first_pcm_rel")
    if rec.get("t_first_pcm_rel") is not None and rec.get("t_eos_rel") is not None:
        rec["first_pcm_after_eos_ms"] = round(rec["t_first_pcm_rel"] - rec["t_eos_rel"], 1)
    delta_rel = [round((t - t0) * 1000.0, 1) for t in rec.get("t_delta_abs", [])]
    rec["llm_delta_times_rel_ms"] = delta_rel[:64]
    if len(delta_rel) >= 2:
        rec["llm_delta1_2_gap_ms"] = round(delta_rel[1] - delta_rel[0], 1)
        gaps = [delta_rel[i] - delta_rel[i - 1] for i in range(1, len(delta_rel))]
        rec["llm_delta_max_gap_ms"] = round(max(gaps), 1)
        rec["llm_delta_p50_gap_ms"] = round(statistics.median(gaps), 1)

    chunks: List[Dict[str, Any]] = []
    for meta in rec.get("pcm_chunks_meta", []):
        sr = int(meta.get("sr") or rec.get("first_sr") or 24000)
        nbytes = int(meta.get("bytes") or 0)
        chunks.append({
            "rel_ms": (meta["t_abs"] - t0) * 1000.0,
            "bytes": nbytes,
            "sr": sr,
            "audio_ms": nbytes / 2.0 / sr * 1000.0 if sr else 0.0,
        })
    chunks.sort(key=lambda c: c["rel_ms"])
    total_audio_ms = 0.0
    max_gap = 0.0
    max_underrun = 0.0
    total_underrun = 0.0
    drain_end: Optional[float] = None
    prev_arr: Optional[float] = None
    timeline: List[Dict[str, Any]] = []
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
        timeline.append({
            "rel_ms": round(arr, 1),
            "bytes": ch["bytes"],
            "sr": ch["sr"],
            "audio_ms": round(dur, 1),
            "gap_prev_ms": round(gap_prev, 1),
            "buffer_before_ms": round(buffer_ms, 1),
            "underrun_ms": round(underrun, 1),
        })
        prev_arr = arr
    rec["pcm_chunk_timeline"] = timeline
    rec["pcm_audio_ms"] = round(total_audio_ms, 1)
    rec["max_gap_ms"] = round(max_gap, 1)
    rec["max_underrun_ms"] = round(max_underrun, 1)
    rec["total_underrun_ms"] = round(total_underrun, 1)
    if drain_end is not None:
        rec["playback_end_rel_ms"] = round(drain_end, 1)
        if rec.get("t_final_rel") is not None:
            rec["final_minus_playback_end_ms"] = round(rec["t_final_rel"] - drain_end, 1)
    if rec.get("t_final_rel") is not None and total_audio_ms > 0:
        rec["turn_rtf"] = round(rec["t_final_rel"] / total_audio_ms, 3)

    clauses = rec.get("tts_clauses") or []
    rec["clauses_seen"] = len(clauses)
    clause_audio_ms = sum(float(c.get("audio_ms") or 0.0) for c in clauses)
    rec["clauses_audio_ms_sum"] = round(clause_audio_ms, 1)
    if clauses:
        rec["tts_clauses_rel"] = [
            {
                "clause_idx": c.get("clause_idx"),
                "rel_ms": round((c["t_abs"] - t0) * 1000.0, 1),
                "text": c.get("text"),
                "tts_ms": c.get("tts_ms"),
                "audio_ms": c.get("audio_ms"),
                "sample_rate": c.get("sample_rate"),
            }
            for c in clauses
        ]
        rec["tts_clauses"] = rec.pop("tts_clauses_rel")
    rec["clause_audio_mismatch_ms"] = round((rec.get("pcm_audio_ms") or 0.0) - clause_audio_ms, 1)

    rec["llm_text_sha256"] = hashlib.sha256((rec.get("llm_text") or "").encode("utf-8")).hexdigest()
    rec["asr_text_sha256"] = hashlib.sha256((rec.get("asr_text") or "").encode("utf-8")).hexdigest()
    rec["pcm_sha256"] = rec.get("pcm_sha256") or ""
    rec["llm_deltas_match_text"] = (rec.get("llm_deltas") or "").strip() == (rec.get("llm_text") or "").strip()
    for k in (
        "pcm_chunks_meta", "t_delta_abs", "t_asr_final_abs", "t_delta1_abs",
        "t_metrics_abs", "t_first_pcm_abs", "t_final_abs", "t_error_abs",
    ):
        rec.pop(k, None)
    rp = simulate_playback_from_probe(rec)
    rec["replay_n_gaps"] = rp.get("n_gaps")
    rec["replay_n_gaps_ge_50"] = rp.get("n_gaps_ge_50")
    rec["replay_n_items_with_gaps"] = rp.get("n_items_with_gaps")
    rec["min_arrival_margin_ms"] = rp.get("min_arrival_margin_ms")
    rec["n_clause_margins"] = rp.get("n_clause_margins")
    rec["clause_margins"] = rp.get("clause_margins")
    return rec


async def probe_turn(
    ws: Any,
    pcm: np.ndarray,
    *,
    chunk_samples: int = 512,
    chunk_bytes: Optional[int] = None,
    chunk_pattern: Optional[List[int]] = None,
    pace: bool = True,
    trailing_silence_ms: float = 1500.0,
    explicit_eos: bool = True,
    timeout: float = 90.0,
    quiet_timeout: float = 3.0,
    expect_turn: bool = True,
    save_pcm: bool = False,
    label: str = "",
) -> Dict[str, Any]:
    """Run one turn on an already-connected WS. Returns finalized rec."""
    rec: Dict[str, Any] = {
        "label": label,
        "pcm_chunks_meta": [],
        "t_delta_abs": [],
        "tts_clauses": [],
        "asr_final_count": 0,
        "asr_final_texts": [],
        "barge_in_count": 0,
        "barge_in_reasons": [],
        "state_seq": [],
        "msg_type_counts": {},
    }
    t_send0 = time.perf_counter()
    rec["_t_send0_abs"] = t_send0
    pcm_hash = hashlib.sha256()
    pcm_store = bytearray() if save_pcm else None
    done = False
    reader_timeout = max(timeout, 5.0)

    async def reader() -> None:
        nonlocal done
        while not done:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=reader_timeout)
            except asyncio.TimeoutError:
                rec["error"] = rec.get("error") or "reader_timeout"
                return
            except asyncio.CancelledError:
                return
            except ConnectionClosed as exc:
                rec["error"] = rec.get("error") or f"connection_closed:{getattr(exc, 'code', None)}"
                rec["closed"] = True
                return
            except Exception as exc:
                rec["error"] = rec.get("error") or f"reader_exc:{exc!r}"
                rec["closed"] = True
                return
            now = time.perf_counter()
            if isinstance(msg, bytes):
                if len(msg) < 8:
                    rec["error"] = "short_audio_frame"
                    continue
                epoch = int.from_bytes(msg[:4], "little")
                sr = int.from_bytes(msg[4:8], "little")
                body = msg[8:]
                if rec.get("t_first_pcm_abs") is None:
                    rec["t_first_pcm_abs"] = now
                    rec["first_epoch"] = epoch
                    rec["first_sr"] = sr
                    rec["first_pcm_bytes"] = len(body)
                rec["pcm_bytes"] = rec.get("pcm_bytes", 0) + len(body)
                rec["pcm_chunks"] = rec.get("pcm_chunks", 0) + 1
                pcm_hash.update(body)
                if pcm_store is not None:
                    pcm_store.extend(body)
                rec["pcm_chunks_meta"].append({"t_abs": now, "bytes": len(body), "sr": sr})
                continue
            try:
                data = json.loads(msg)
            except Exception:
                rec["error"] = "server_bad_json"
                continue
            if not isinstance(data, dict):
                rec["error"] = "server_non_dict_json"
                continue
            kind = data.get("type")
            cnt = rec["msg_type_counts"]
            cnt[kind] = cnt.get(kind, 0) + 1
            if kind == "asr_final":
                rec["t_asr_final_abs"] = now
                rec["asr_text"] = data.get("text") or ""
                rec["asr_ms"] = data.get("asr_ms")
                rec["trigger"] = data.get("trigger")
                rec["asr_final_count"] = int(rec.get("asr_final_count", 0)) + 1
                rec["asr_final_texts"].append({
                    "t_ms": round((now - rec["_t_send0_abs"]) * 1000.0, 1),
                    "text": data.get("text") or "",
                    "trigger": data.get("trigger"),
                })
            elif kind == "state":
                seq = rec["state_seq"]
                if len(seq) < 200:
                    seq.append([round((now - rec["_t_send0_abs"]) * 1000.0, 1),
                                data.get("state"), data.get("epoch")])
            elif kind == "barge_in":
                rec["barge_in_count"] = int(rec.get("barge_in_count", 0)) + 1
                rec["barge_in_reasons"].append(data.get("reason"))
            elif kind == "llm_delta":
                rec["t_delta_abs"].append(now)
                if rec.get("t_delta1_abs") is None:
                    rec["t_delta1_abs"] = now
                d = data.get("delta") or ""
                rec["delta_count"] = rec.get("delta_count", 0) + 1
                if d:
                    rec["llm_deltas"] = rec.get("llm_deltas", "") + d
            elif kind == "metrics":
                rec["t_metrics_abs"] = now
                for k, v in data.items():
                    if k != "type" and (k not in rec or rec.get(k) is None):
                        rec[k] = v
            elif kind == "tts_clause":
                rec["tts_clauses"].append({
                    "t_abs": now,
                    "clause_idx": data.get("clause_idx"),
                    "text": data.get("text"),
                    "tts_ms": data.get("tts_ms"),
                    "audio_ms": data.get("audio_ms"),
                    "sample_rate": data.get("sample_rate"),
                })
                if rec.get("first_clause_text") is None:
                    rec["first_clause_text"] = data.get("text")
            elif kind == "llm_final":
                rec["t_final_abs"] = now
                rec["llm_text"] = data.get("text") or ""
                rec["final_received"] = True
                inner = data.get("metrics") or {}
                for k, v in inner.items():
                    if k not in rec or rec.get(k) is None:
                        rec[k] = v
                done = True
                return
            elif kind == "error":
                rec["error"] = data.get("message") or "server_error"
                rec["t_error_abs"] = now
                done = True
                return

    async def pump_samples(block: np.ndarray) -> None:
        step = int(chunk_samples)
        for i in range(0, len(block), step):
            await ws.send(block[i : i + step].tobytes())
            if pace:
                await asyncio.sleep(step / 16000.0)

    async def pump_bytes(raw: bytes) -> None:
        pos = 0
        pat = chunk_pattern
        pi = 0
        while pos < len(raw):
            if pat:
                n = int(pat[pi % len(pat)])
                pi += 1
            else:
                n = int(chunk_bytes or 512)
            piece = raw[pos : pos + n]
            pos += len(piece)
            await ws.send(piece)
            if pace:
                await asyncio.sleep(max(1, len(piece)) / 2.0 / 16000.0)

    task = asyncio.create_task(reader())
    if chunk_bytes is not None or chunk_pattern is not None:
        await pump_bytes(pcm.tobytes())
    else:
        await pump_samples(pcm)
    t_last_speech_abs = time.perf_counter()
    rec["_t_last_speech_abs"] = t_last_speech_abs
    trailing = int(round(trailing_silence_ms * 16.0))
    if trailing > 0:
        await pump_samples(np.zeros(trailing, dtype=np.int16))
    t_eos_abs = time.perf_counter()
    rec["_t_eos_abs"] = t_eos_abs
    if explicit_eos and not done:
        try:
            await ws.send(json.dumps({"type": "end_of_speech"}))
        except Exception as exc:
            rec["error"] = f"send_eos:{exc}"
    wait_s = float(timeout) if expect_turn else float(quiet_timeout)
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=wait_s)
    except asyncio.TimeoutError:
        if not expect_turn:
            rec["no_turn"] = True
            if rec.get("asr_final_count", 0) or rec.get("pcm_bytes", 0) or rec.get("delta_count", 0):
                rec["unexpected_activity"] = True
        else:
            rec["error"] = rec.get("error") or "turn_timeout"
        task.cancel()
        try:
            await task
        except BaseException:
            pass
    except Exception:
        pass
    if not rec.get("final_received"):
        rec["no_turn"] = True
    else:
        rec["no_turn"] = False
    rec["pcm_sha256"] = pcm_hash.hexdigest()
    if pcm_store is not None:
        rec["_pcm_bytes_store"] = bytes(pcm_store)
    if not rec.get("llm_deltas"):
        rec["llm_deltas"] = ""
    if not rec.get("llm_text"):
        rec["llm_text"] = ""
    if not rec.get("asr_text"):
        rec["asr_text"] = ""
    return _finalize_turn(rec)
