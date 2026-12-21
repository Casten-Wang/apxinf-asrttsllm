#!/usr/bin/env python3
"""TTS-only probe for candidate onset/leading-silence on the NX worker.

Run through guard.py with parts=tts, e.g.:
  ./nx.sh run J61 tts-probe1 tts 'final66/tts_candidates.py'

The worker protocol is one JSON line, then [u32 len][int16 pcm]*n,
then len=0 + 4-byte trailer (Q1OK/Q1NO/Q1ER/Q1ST).
"""
from __future__ import annotations

import json
import os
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

CASES = [
    # q00 clause0: known period failure in J60
    ("q00_c0_period", "今天天气晴朗。"),
    ("q00_c0_raw", "今天天气晴朗"),
    ("q00_c0_bang", "今天天气晴朗！"),
    ("q00_c0_comma_period", "今天天气晴朗，。"),
    ("q00_c0_period_comma_period", "今天天气晴朗。，。"),
    # q00 clause1
    ("q00_c1_period", "公园里空气清新。"),
    ("q00_c1_raw", "公园里空气清新"),
    ("q00_c1_bang", "公园里空气清新！"),
    # q02 local calc
    ("q02_period", "等于二。"),
    ("q02_bang", "等于二！"),
    ("q02_comma_period", "等于二，。"),
    ("q02_period_comma_period", "等于二。，。"),
    ("q02_raw", "等于二"),
    ("q02_bang_period", "等于二！。"),
    # q04 clause1
    ("q04_c1_period", "避免睡前使用电子设备。"),
    ("q04_c1_raw", "避免睡前使用电子设备"),
    ("q04_c1_bang", "避免睡前使用电子设备！"),
    ("q04_c1_comma_period", "避免睡前使用电子设备，。"),
    # q10 clause0
    ("q10_c0_period", "您刚才问。"),
    ("q10_c0_raw", "您刚才问"),
    ("q10_c0_bang", "您刚才问！"),
    # q11 clause0
    ("q11_c0_period", "不客气。"),
    ("q11_c0_raw", "不客气"),
    ("q11_c0_bang", "不客气！"),
    # Other short clauses that did NOT retry in J60: check raw vs period
    ("short_keep_period", "保持规律作息。"),
    ("short_keep_raw", "保持规律作息"),
    ("short_hz_period", "杭州有很多好。"),
    ("short_hz_raw", "杭州有很多好"),
    ("short_book_period", "可以看书。"),
    ("short_book_raw", "可以看书"),
    ("short_multi_period", "多听多说。"),
    ("short_multi_raw", "多听多说"),
    ("short_step_period", "第一步。"),
    ("short_step_raw", "第一步"),
    ("short_ok_period", "好的。"),
    ("short_ok_raw", "好的"),
    ("short_new_period", "刚才新增。"),
    ("short_new_raw", "刚才新增"),
    # sanity
    ("sanity_hello", "你好。"),
]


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
    try:
        req = {
            "text": text,
            "stop_silence_v1": [THRESHOLD, ABORT_MS, STALL_MS],
            "completion_v1": True,
        }
        conn.sendall((json.dumps(req, ensure_ascii=False) + "\n").encode())
        frames = []
        first_frame_ms = None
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

    pcm = np.frombuffer(b"".join(d for _, d in frames), dtype="<i2")
    win = 120  # 5 ms at 24 kHz
    nwin = pcm.size // win
    lead_ms = None
    first_voice_arrival_ms = None
    if nwin:
        arr = pcm[: nwin * win].astype(np.float32).reshape(-1, win) / 32768.0
        rms = np.sqrt(np.mean(arr * arr, axis=1))
        hits = np.flatnonzero(rms > THRESHOLD)
        if hits.size:
            lead_ms = int(hits[0]) * 5
            # arrival of the frame containing the first active window
            sample_pos = int(hits[0]) * win
            pos = 0
            for t, d in frames:
                n = len(d) // 2
                if pos <= sample_pos < pos + n:
                    first_voice_arrival_ms = t
                    break
                pos += n
    return {
        "text": text,
        "trailer": trailer,
        "chunks": len(frames),
        "audio_ms": round(pcm.size / SR * 1000.0, 1),
        "first_frame_ms": round(first_frame_ms, 1) if first_frame_ms is not None else None,
        "first_voice_arrival_ms": round(first_voice_arrival_ms, 1) if first_voice_arrival_ms is not None else None,
        "lead_silence_ms": lead_ms,
        "total_ms": round(total_ms, 1),
    }


def main() -> None:
    out = Path(os.environ.get("RUN_DIR", ".")) / "probe.jsonl"
    rows = []
    # one short warm request (startup already did a long warm pass)
    warm = measure("你好。")
    print("WARM", json.dumps(warm, ensure_ascii=False), flush=True)
    for name, text in CASES:
        try:
            r = measure(text)
        except Exception as exc:  # noqa: BLE001
            r = {"text": text, "error": repr(exc)}
        r["name"] = name
        rows.append(r)
        print(json.dumps(r, ensure_ascii=False), flush=True)
        with out.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
