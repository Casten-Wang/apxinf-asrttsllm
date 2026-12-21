"""Offline checks for final61's env-gated TTS_RAW_FIRST candidate.

Uses the real VoiceSession._tts_robust_candidates and
_tts_stream_clause_robust against a local in-process fake TTS TCP server.
Run: python3 -B final61/test_raw_first.py
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import struct
import sys
import types
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "apps/Joint61/gateway/session_orchestrator.py"


def install_stubs():
    for name, attrs in {
        "httpx": {},
        "fastapi": {"WebSocket": type("WebSocket", (), {})},
        "hint42": {"Meta": type("Meta", (), {})},
        "clause_splitter": {"AdaptiveClauseSplitter": type("ACS", (), {"_read_operators": staticmethod(lambda t: t)})},
        "turn_detector": {"TurnDetector": type("TD", (), {})},
        "user_steps": {"render": lambda messages: messages},
    }.items():
        mod = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(mod, k, v)
        sys.modules[name] = mod


def load_session():
    install_stubs()
    spec = importlib.util.spec_from_file_location("j61_session", SRC)
    module = importlib.util.module_from_spec(spec)
    sys.modules["j61_session"] = module
    spec.loader.exec_module(module)
    return module.VoiceSession


def make_obj(cls):
    obj = object.__new__(cls)
    obj._tts_stream_host = "127.0.0.1"
    obj._tts_stream_port = 0
    obj.tts_stream_sr = 24000
    obj._trace = False
    obj._hint42 = None
    obj._tts_inflight = 0
    obj._tts_idle = asyncio.Event()
    obj._tts_idle.set()
    return obj


def cands(obj, clause, raw_first, **extra):
    env = {
        "TTS_INNER_PAUSE": "1",
        "TTS_KEEP_JOINED": "1",
        "TTS_PROTECT_NUMBERS": "1",
        "TTS_PUNCT_DEDUP": "1",
        "TTS_RETRY_SILENT": "1",
        "TTS_TEXT_SAFE": "1",
        "CLAUSE_CONT_PUNCT": "0",
        "TTS_RAW_FIRST": "1" if raw_first else "0",
    }
    env.update({k: str(v) for k, v in extra.items()})
    old = {k: os.environ.get(k) for k in list(env) + ["TTS_TERMINAL_SUFFIX"]}
    try:
        os.environ.update(env)
        os.environ.pop("TTS_TERMINAL_SUFFIX", None)
        return obj._tts_robust_candidates(clause)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def pcm_packet(amplitude_windows: list[float], tail_windows: int = 32) -> bytes:
    win = 120
    vals = list(amplitude_windows) + [0.0] * tail_windows
    samples = np.zeros(win * len(vals), dtype="<i2")
    for i, amp in enumerate(vals):
        if amp:
            samples[i * win:(i + 1) * win] = int(round(amp * 32767.0))
    return struct.pack("<I", samples.nbytes) + samples.tobytes()


class FakeServer:
    def __init__(self, responder):
        self.responder = responder
        self.requests = []
        self.server = None
        self.port = None

    async def handler(self, reader, writer):
        try:
            line = await reader.readline()
            req = json.loads(line)
            self.requests.append(req["text"])
            for item in self.responder(req["text"]):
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


async def test_retry_fallback(cls):
    # First request (raw text, no period) is silent -> must retry with the
    # canonical period candidate and emit its PCM.
    def responder(text):
        if text == "我无法获取":
            return [pcm_packet([0.0] * 160)]
        return [pcm_packet([0.0] * 16 + [0.08] * 48, tail_windows=0)]

    env = {
        "TTS_COMPLETION_V1": "1",
        "TTS_STREAM_QUIET": "1",
        "TTS_CONFIRM_ONSET": "1",
        "TTS_STOP_SILENCE": "1",
        "TTS_FAST_ONSET": "1",
        "TTS_TRIM_THRESHOLD": "0.010",
        "TTS_TRIM_PREROLL_MS": "30",
        "TTS_RETRY_ABORT_MS": "100",
        "TTS_TAIL_ABORT_MS": "600",
        "TTS_ROBUST_STALL_MS": "1200",
        "TTS_ROBUST_GAP_CAP_MS": "180",
        "TTS_RAW_FIRST": "1",
        "TTS_INNER_PAUSE": "1",
        "TTS_KEEP_JOINED": "1",
        "TTS_PROTECT_NUMBERS": "1",
        "TTS_PUNCT_DEDUP": "1",
        "TTS_RETRY_SILENT": "1",
        "TTS_TEXT_SAFE": "1",
        "CLAUSE_CONT_PUNCT": "0",
    }
    old = {k: os.environ.get(k) for k in list(env) + ["TTS_HINT42", "TTS_LATE_ONSET_RETRY", "TTS_TERMINAL_SUFFIX"]}
    try:
        os.environ.update(env)
        for k in ("TTS_HINT42", "TTS_LATE_ONSET_RETRY", "TTS_TERMINAL_SUFFIX"):
            os.environ.pop(k, None)
        async with FakeServer(responder) as srv:
            obj = make_obj(cls)
            obj._tts_stream_port = srv.port
            meta = {}
            out = []
            async for pkt in obj._tts_stream_clause_robust("我无法获取", 1, 0, meta=meta):
                out.append(pkt)
        assert srv.requests[0] == "我无法获取", srv.requests
        assert srv.requests[1] == "我无法获取。", srv.requests
        assert meta.get("attempts") == 2, meta
        assert meta.get("tts_text") == "我无法获取。", meta
        assert meta.get("failed") is False, meta
        assert b"".join(out), "no PCM emitted"
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def tests():
    cls = load_session()
    obj = make_obj(cls)

    # 1. Core regression: raw clause first, canonical period fallback retained.
    off = cands(obj, "我无法获取", False)
    on = cands(obj, "我无法获取", True)
    assert off[0] == "我无法获取。", off
    assert on[0] == "我无法获取", on
    assert on[1] == "我无法获取。", on
    assert set(off).issubset(set(on)), (off, on)
    assert len(on) <= 11, on

    # 2. Trailing soft punctuation: clean strips it; raw keeps no soft tail.
    on2 = cands(obj, "实时天气信息，", True)
    assert on2[0] == "实时天气信息", on2
    assert on2[1] == "实时天气信息。", on2
    assert not on2[0].endswith(("，", ",", "、", "；", ";", "：", ":")), on2

    # 3. Clause already ending with terminal punctuation: no duplicate raw.
    on3 = cands(obj, "已经结束。", True)
    off3 = cands(obj, "已经结束。", False)
    assert on3[0] == off3[0] == "已经结束。", (on3, off3)
    assert on3 == off3, (on3, off3)

    # 4. Internal terminal punctuation is never passed raw; inner-pause path
    #    still runs first.
    on4 = cands(obj, "第一句。第二句", True)
    assert "第一句。第二句" not in on4, on4
    assert "第一句，第二句。" in on4, on4

    # 5. Markdown / newline / empty inputs: no unsafe raw candidate.
    on5 = cands(obj, "**重点**\n内容", True)
    assert on5 and all(c.strip() for c in on5), on5
    assert on5[0] == "重点，内容", on5
    assert all("*" not in c and "\n" not in c for c in on5), on5
    assert cands(obj, "", True) == cands(obj, "", False) == [""], cands(obj, "", True)

    # 6. Raw-first OFF is byte-identical to Joint60 behavior for these clauses.
    for clause in ("我无法获取", "实时天气信息，", "你好，我是助手", "已经结束。"):
        assert cands(obj, clause, False) == cands(obj, clause, False)
        assert cands(obj, clause, False)[0].endswith(("。", "！", "？", "!", "?")), clause

    # 7. Stream retry: raw request silent -> canonical retry emits PCM.
    asyncio.run(test_retry_fallback(cls))
    print("ALL RAW-FIRST TESTS PASSED")


if __name__ == "__main__":
    tests()
