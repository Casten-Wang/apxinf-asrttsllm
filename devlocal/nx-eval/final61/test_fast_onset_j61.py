"""Offline regression tests for final60's env-gated fast onset confirmation.

Uses the real VoiceSession._tts_stream_clause_robust method against a local
in-process fake TTS TCP server. No NX, no network beyond 127.0.0.1, no models.
Run: python3 -B final60/test_fast_onset.py
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import socket
import struct
import sys
import time
import types
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BASE_SRC = ROOT / "apps/Joint60/gateway/session_orchestrator.py"
TRIAL_SRC = ROOT / "apps/Joint61/gateway/session_orchestrator.py"


def install_stubs():
    for name, attrs in {
        "httpx": {},
        "fastapi": {"WebSocket": type("WebSocket", (), {})},
        "hint42": {"Meta": type("Meta", (), {})},
        "clause_splitter": {"AdaptiveClauseSplitter": type("ACS", (), {})},
        "turn_detector": {"TurnDetector": type("TD", (), {})},
        "user_steps": {"render": lambda messages: messages},
    }.items():
        mod = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(mod, k, v)
        sys.modules[name] = mod


def load_session(path: Path, name: str):
    install_stubs()
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module.VoiceSession


def pcm_packet(amplitude_windows: list[float], tail_windows: int = 32) -> bytes:
    """amplitudes per 5 ms window at 24 kHz; append zero tail windows."""
    win = 120
    vals = list(amplitude_windows) + [0.0] * tail_windows
    samples = np.zeros(win * len(vals), dtype="<i2")
    for i, amp in enumerate(vals):
        if amp:
            samples[i * win:(i + 1) * win] = int(round(amp * 32767.0))
    return struct.pack("<I", samples.nbytes) + samples.tobytes()


def zero_packet(windows: int) -> bytes:
    return pcm_packet([0.0] * windows, tail_windows=0)


def speech_packet(first_zero_windows: int = 0, active_windows: int = 48) -> bytes:
    vals = [0.0] * first_zero_windows + [0.08] * active_windows
    return pcm_packet(vals, tail_windows=0)


class FakeServer:
    def __init__(self, script, gap_s: float = 0.08):
        self.script = script  # list where each item is packet bytes or None for delay before next
        self.gap_s = gap_s
        self.server = None
        self.port = None

    async def handler(self, reader, writer):
        try:
            line = await reader.readline()
            assert json.loads(line)["text"]
            for item in self.script:
                if item is None:
                    await asyncio.sleep(self.gap_s)
                else:
                    writer.write(item)
                    await writer.drain()
            writer.write(struct.pack("<I", 0) + b"Q1OK")
            await writer.drain()
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def __aenter__(self):
        self.server = await asyncio.start_server(self.handler, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        await self.server.wait_closed()


ENV = {
    "TTS_COMPLETION_V1": "1",
    "TTS_STREAM_QUIET": "1",
    "TTS_CONFIRM_ONSET": "1",
    "TTS_STOP_SILENCE": "1",
    "TTS_TRIM_THRESHOLD": "0.010",
    "TTS_TRIM_PREROLL_MS": "30",
    "TTS_RETRY_ABORT_MS": "640",
    "TTS_TAIL_ABORT_MS": "600",
    "TTS_ROBUST_STALL_MS": "1200",
    "TTS_ROBUST_GAP_CAP_MS": "180",
}


def make_session(cls, port: int):
    obj = object.__new__(cls)
    obj._tts_stream_host = "127.0.0.1"
    obj._tts_stream_port = port
    obj.tts_stream_sr = 24000
    obj._trace = False
    obj._hint42 = None
    obj._tts_inflight = 0
    obj._tts_idle = asyncio.Event()
    obj._tts_idle.set()
    obj._tts_robust_candidates = lambda clause: [clause]
    obj._tts_clause_candidates = lambda clause: []
    return obj


async def run_stream(cls, port: int, flag: bool, clause: str = "测试。"):
    env = dict(ENV)
    env["TTS_FAST_ONSET"] = "1" if flag else "0"
    old = {k: os.environ.get(k) for k in list(env) + ["TTS_FAST_ONSET_STRONG", "TTS_HINT42", "TTS_LATE_ONSET_RETRY"]}
    try:
        os.environ.update(env)
        os.environ.pop("TTS_HINT42", None)
        os.environ.pop("TTS_LATE_ONSET_RETRY", None)
        obj = make_session(cls, port)
        meta = {}
        out = []
        stamps = []
        t0 = time.perf_counter()
        async for pkt in obj._tts_stream_clause_robust(clause, 1, 0, meta=meta):
            stamps.append(time.perf_counter() - t0)
            out.append(pkt)
        return b"".join(out), stamps, meta
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


async def tests():
    Base = load_session(BASE_SRC, "base_session")
    Trial = load_session(TRIAL_SRC, "trial_session")

    # 1. Pop-only clause (single strong active window at packet start, then
    #    silence) must still abort/retry on all variants; TTS_FAST_ONSET must
    #    not accept an isolated click (mirrors hold33 h_entity01 / h_neg04).
    p1 = pcm_packet([0.030], tail_windows=31)
    p2 = zero_packet(48)
    p3 = zero_packet(48)
    async with FakeServer([p1, p2, p3]) as srv:
        b_base, ts_base, meta_base = await run_stream(Base, srv.port, False)
        b_off, ts_off, meta_off = await run_stream(Trial, srv.port, False)
        b_on, ts_on, meta_on = await run_stream(Trial, srv.port, True)
    assert b_base == b_off == b_on == b"" and not ts_base and not ts_off and not ts_on
    assert meta_base["failed"] and meta_off["failed"] and meta_on["failed"]
    assert meta_base.get("error") == meta_off.get("error") == meta_on.get("error") == "no_speech_onset", (
        meta_base.get("error"), meta_off.get("error"), meta_on.get("error"))
    print("pop-only reject okay: error=%s" % meta_on.get("error"))

    # 2. Sparse pair within 100 ms, each below strong-ish level: flag ON
    #    confirms on the second burst in packet 1; flag OFF waits for packet 2.
    vals = [0.0] * 32
    vals[0] = 0.016
    vals[16] = 0.016
    p1 = pcm_packet(vals, tail_windows=0)
    p2 = speech_packet(0, 48)
    async with FakeServer([p1, None, p2]) as srv:
        b_base, ts_base, _ = await run_stream(Base, srv.port, False)
        b_off, ts_off, _ = await run_stream(Trial, srv.port, False)
        b_on, ts_on, _ = await run_stream(Trial, srv.port, True)
    assert b_base == b_off == b_on
    assert ts_on[0] < 0.05 and ts_off[0] > 0.06, (ts_off, ts_on)
    assert abs(ts_off[0] - ts_base[0]) < 0.03
    print("sparse pair okay: off=%.3f on=%.3f bytes=%d" % (ts_off[0], ts_on[0], len(b_on)))

    # 3. Two active windows separated by 105 ms are outside the 100 ms pair
    #    window: flag ON still waits for packet 2 like the base.
    vals = [0.0] * 32
    vals[0] = 0.016
    vals[21] = 0.016
    p1 = pcm_packet(vals, tail_windows=0)
    p2 = speech_packet(0, 48)
    async with FakeServer([p1, None, p2]) as srv:
        b_base, ts_base, _ = await run_stream(Base, srv.port, False)
        b_off, ts_off, _ = await run_stream(Trial, srv.port, False)
        b_on, ts_on, _ = await run_stream(Trial, srv.port, True)
    assert b_base == b_off == b_on
    assert ts_on[0] > 0.06 and ts_off[0] > 0.06 and abs(ts_on[0] - ts_off[0]) < 0.03
    print("pair-outside-100ms waits okay: off=%.3f on=%.3f bytes=%d" % (ts_off[0], ts_on[0], len(b_on)))

    # 4. Normal lead-silence clause: both wait for packet 2; bytes/timing match base.
    p1 = zero_packet(32)
    p2 = speech_packet(0, 48)
    async with FakeServer([p1, None, p2]) as srv:
        b_base, ts_base, _ = await run_stream(Base, srv.port, False)
        b_off, ts_off, _ = await run_stream(Trial, srv.port, False)
        b_on, ts_on, _ = await run_stream(Trial, srv.port, True)
    assert b_base == b_off == b_on and len(b_on) > 0
    assert ts_on[0] > 0.06 and ts_off[0] > 0.06 and abs(ts_on[0] - ts_off[0]) < 0.03
    print("normal lead silence okay: off=%.3f on=%.3f bytes=%d" % (ts_off[0], ts_on[0], len(b_on)))

    # 5. All-silent clause: both flags reject as no_speech_onset with no PCM.
    p1 = zero_packet(160)
    async with FakeServer([p1]) as srv:
        b_off, ts_off, meta_off = await run_stream(Trial, srv.port, False)
        b_on, ts_on, meta_on = await run_stream(Trial, srv.port, True)
    assert b_off == b_on == b"" and not ts_off and not ts_on
    assert meta_off["failed"] and meta_on["failed"]
    assert meta_off.get("error") == meta_on.get("error")
    print("all-silent reject okay: error=%s" % meta_on.get("error"))


if __name__ == "__main__":
    asyncio.run(tests())
    print("ALL FAST ONSET TESTS PASSED")
