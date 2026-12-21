#!/usr/bin/env python3
"""TTS-only candidate matrix probe with gateway onset-confirmation simulation.

Run via:
  ./nx.sh run J61 tts-matrix1 tts 'final66/tts_matrix.py'

Reads final66/clauses12.json (list of raw clause strings), derives TTS-safe
variants, requests each from the worker, and records:
  - trailer / audio duration
  - first active 5 ms window (lead_silence_ms)
  - gateway-confirm arrival time (fast_onset + confirm_onset rules)
  - whether the gateway would abort with no onset at 640 ms
"""
from __future__ import annotations

import json
import os
import re
import socket
import struct
import time
from pathlib import Path

import numpy as np

HOST = os.environ.get("QWEN3_TTS_HOST", "127.0.0.1")
PORT = int(os.environ.get("QWEN3_TTS_PORT", "18404"))
SR = 24000
THRESHOLD = 0.010
ABORT_MS = float(os.environ.get("TTS_RETRY_ABORT_MS", "640"))
STALL_MS = float(os.environ.get("TTS_ROBUST_STALL_MS", "1200"))
WIN = 120  # 5 ms at 24 kHz
WIN_BYTES = WIN * 2


def clean_clause(clause: str, *, ensure_period: bool = True) -> str:
    t = str(clause or "")
    if not t:
        return t
    if ">" in t or "*" in t:
        t = t.replace(">", "").replace("*", "")
    t = t.replace("\ufffd", "，")
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"\s*\n+\s*", "，", t)
    t = re.sub(r"[*_`#>]+", "", t)
    t = re.sub(r"^\s*(?:[-*•·](?!\d|\.\d)|\d+\s*(?:\.(?!\d)|[、)）]))\s*", "", t)
    t = re.sub(r"[ \t\u3000]+", " ", t)
    t = re.sub(r"\s*([，,、；;：:。！？!?])\s*", r"\1", t).strip()
    t = re.sub(r"^[，,、；;：:\s]+", "", t)
    t = re.sub(r"[，,、；;：:\s]+$", "", t)
    t = re.sub(r"([。！？!?])(?:[。！？!?，,、；;：:]+)+$", r"\1", t)
    if not t:
        return ""
    if ensure_period and t[-1] not in "。！？!?.":
        t += "。"
    return t


def variants(raw: str):
    clean = clean_clause(raw)
    raw_form = clean_clause(raw, ensure_period=False)
    if not clean:
        return []
    if clean[-1] in "。！？!?":
        core = clean.rstrip("。！？!?")
    else:
        core = clean
    out = []
    for name, text in [
        ("period", clean),
        ("raw", raw_form),
        ("bang", core + "！"),
        ("period_comma_period", core + "。，。"),
        ("bang_period", core + "！。"),
    ]:
        if text and text not in [x[1] for x in out]:
            out.append((name, text))
    return out


def recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError(f"wanted {n}, got {len(buf)}")
        buf.extend(chunk)
    return bytes(buf)


def measure(text: str) -> dict:
    t0 = time.perf_counter()
    conn = socket.create_connection((HOST, PORT), timeout=10.0)
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    conn.settimeout(30.0)
    frames = []
    first_frame_ms = None
    try:
        req = {
            "text": text,
            "stop_silence_v1": [THRESHOLD, ABORT_MS, STALL_MS],
            "completion_v1": True,
        }
        conn.sendall((json.dumps(req, ensure_ascii=False) + "\n").encode())
        while True:
            (length,) = struct.unpack("<I", recv_exact(conn, 4))
            t = (time.perf_counter() - t0) * 1000.0
            if length == 0:
                trailer = recv_exact(conn, 4).decode("ascii", "replace")
                break
            data = recv_exact(conn, length)
            if first_frame_ms is None:
                first_frame_ms = t
            frames.append((t, data))
        total_ms = (time.perf_counter() - t0) * 1000.0
    finally:
        conn.close()

    # Gateway simulation: 5 ms windows, trimming, confirm_onset + fast_onset.
    rem = bytearray()
    onset_windows = []
    checked_windows = 0
    confirmed = False
    lead_ms = None
    confirm_arrival_ms = None
    confirm_audio_ms = None
    gateway_no_onset = False
    all_pcm = bytearray()
    sim_done = False
    for t, data in frames:
        all_pcm.extend(data)
        if sim_done:
            continue
        rem.extend(data)
        nwin = len(rem) // WIN_BYTES
        if nwin <= 0:
            continue
        chunk = bytes(rem[: nwin * WIN_BYTES])
        del rem[: nwin * WIN_BYTES]
        arr = np.frombuffer(chunk, dtype="<i2").astype(np.float32).reshape(nwin, WIN) / 32768.0
        rms = np.sqrt(np.mean(arr * arr, axis=1))
        for wi in range(nwin):
            checked_windows += 1
            act = bool(rms[wi] > THRESHOLD)
            if lead_ms is None and act:
                lead_ms = (checked_windows - 1) * 5
            if not confirmed:
                onset_windows.append(act)
                while len(onset_windows) > 20:
                    onset_windows.pop(0)
                confirmed = sum(onset_windows[-10:]) >= 4
                if not confirmed and act:
                    confirmed = sum(onset_windows[-20:]) >= 2
                if confirmed:
                    confirm_arrival_ms = t
                    confirm_audio_ms = checked_windows * 5
                    sim_done = True
                    break
            if not confirmed and checked_windows * 5 >= ABORT_MS:
                gateway_no_onset = True
                sim_done = True
                break

    pcm = np.frombuffer(bytes(all_pcm), dtype="<i2")
    return {
        "text": text,
        "trailer": trailer,
        "chunks": len(frames),
        "audio_ms": round(pcm.size / SR * 1000.0, 1),
        "first_frame_ms": round(first_frame_ms, 1) if first_frame_ms is not None else None,
        "lead_silence_ms": lead_ms,
        "confirm_arrival_ms": round(confirm_arrival_ms, 1) if confirm_arrival_ms is not None else None,
        "confirm_audio_ms": confirm_audio_ms,
        "gateway_no_onset": gateway_no_onset,
        "total_ms": round(total_ms, 1),
    }


def main() -> None:
    root = Path(os.environ.get("RUN_DIR", "."))
    clauses = json.loads(Path("final66/clauses12.json").read_text())
    out = root / "matrix.jsonl"
    rows = []
    # warm request (known no-onset but warms socket)
    print("WARM", json.dumps(measure("你好。"), ensure_ascii=False), flush=True)
    for ci, raw in enumerate(clauses):
        vs = variants(raw)
        for vname, text in vs:
            try:
                r = measure(text)
            except Exception as exc:  # noqa: BLE001
                r = {"text": text, "error": repr(exc)}
            r.update({"clause_idx": ci, "raw": raw, "variant": vname})
            rows.append(r)
            print(json.dumps(r, ensure_ascii=False), flush=True)
            with out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    # summary: best confirmed variant per clause
    print("\n=== SUMMARY ===", flush=True)
    for ci, raw in enumerate(clauses):
        rs = [r for r in rows if r["clause_idx"] == ci]
        good = [r for r in rs if r.get("confirm_arrival_ms") is not None and not r.get("gateway_no_onset") and r.get("trailer") == "Q1OK"]
        good.sort(key=lambda r: r["confirm_arrival_ms"])
        best = good[0] if good else None
        print(
            ci,
            repr(raw),
            "BEST:",
            (best["variant"], best["text"], best["confirm_arrival_ms"], best["lead_silence_ms"])
            if best else None,
            "ALL:",
            [(r["variant"], r.get("trailer"), r.get("confirm_arrival_ms"), r.get("lead_silence_ms")) for r in rs],
            flush=True,
        )


if __name__ == "__main__":
    main()
