#!/usr/bin/env python3
"""Offline unit/static checks for Joint78 onset buffering, trimming and candidates."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps" / "Joint78"
sys.path.insert(0, str(APP / "gateway"))

import pacing  # noqa: E402


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("ok:", msg)


def test_prebuffer():
    sr = 24000
    ms = lambda n: b"\x00" * (int(sr * n / 1000) * 2)
    p = pacing.JitterPrebuffer(sr, jitter_target_ms=0, legacy_prebuffer_ms=150)
    check(p.add(ms(160), 0, sr, 10.0), "legacy 160ms >= 150ms threshold releases immediately")
    check(p.pop() == ms(160), "legacy pop returns chunk")
    p = pacing.JitterPrebuffer(sr, jitter_target_ms=185, legacy_prebuffer_ms=150)
    check(not p.add(ms(160), 0, sr, 10.0), "adaptive 160ms chunk not immediately ready")
    dl = p.deadline(10.0)
    check(abs(dl - 10.025) < 1e-6, f"adaptive deadline is t0+25ms ({dl})")
    check(not p.ready(10.024), "adaptive waits until 185ms reserve")
    check(p.ready(10.025), "adaptive releases at 185ms reserve")
    p = pacing.JitterPrebuffer(sr, jitter_target_ms=185, legacy_prebuffer_ms=150)
    check(not p.add(ms(120), 0, sr, 10.0), "burst 120ms waits")
    check(p.add(ms(95), 0, sr, 10.001), "burst 120+95>=185 releases at +1ms")
    p = pacing.JitterPrebuffer(sr, jitter_target_ms=185, legacy_prebuffer_ms=150)
    p.add(ms(50), 0, sr, 20.0)
    check(p.add(ms(50), 1, sr, 20.001), "clause change requests flush")
    check(p.pop() == ms(50), "pop returns buffered bytes and clears")


def test_playout():
    t = pacing.PlayoutTracker()
    lead = t.add(b"\x00" * int(24000 * 2 * 0.200), 24000, 1, 100.0)
    check(abs(lead - 200.0) < 1e-6, "initial 200ms packet creates 200ms lead")
    lead = t.add(b"\x00" * int(24000 * 2 * 0.240), 24000, 1, 100.0 + 0.160)
    check(abs(lead - 280.0) < 1e-6, "sequential packets accumulate playout lead")
    lead = t.add(b"\x00" * int(24000 * 2 * 0.050), 24000, 1, 101.0)
    check(abs(lead - 50.0) < 1e-6, "drained queue restarts at arrival time")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_worker_silence_limit():
    mod = load_module("q3_j73", APP / "workers" / "qwen3_tts_server.py")
    win = 120
    loud = [int(0.05 * 32767)] * win
    quiet = [0] * win
    import numpy as np

    def pcm(acts):
        arr = []
        for a in acts:
            arr.extend(loud if a else quiet)
        return np.asarray(arr, dtype=np.int16)

    lim = mod.SilenceLimit(0.01, 440, 1200, confirm=False, fast=False)
    lim.observe(pcm([True] + [False] * 87))
    check(lim.voiced, "legacy one active window latches voiced")
    lim = mod.SilenceLimit(0.01, 440, 1200, confirm=True, fast=False)
    try:
        lim.observe(pcm([True] + [False] * 87))
        raise AssertionError("one click + 87 silent windows must raise no-onset")
    except mod.GatewayCut as exc:
        check(str(exc) == "no-onset", "mirror single click aborts as no-onset")
    lim = mod.SilenceLimit(0.01, 440, 1200, confirm=True, fast=False)
    lim.observe(pcm([True, False, True, False, True, False, True]))
    check(lim.confirmed, "mirror 4 active in last 10 confirms (fast off)")
    # Late active window in same packet confirms after abort boundary.
    lim = mod.SilenceLimit(0.01, 440, 1200, confirm=True, fast=False)
    acts = [False] * 79 + [True] + [False] * 9 + [True, True, True, True] + [False] * 5
    lim.observe(pcm(acts))
    check(lim.confirmed and lim.voiced, "late active window in same packet confirms at packet end")


def load_orchestrator():
    sys.path.insert(0, str(APP / "workers"))

    def stub(name, **attrs):
        if name in sys.modules:
            return sys.modules[name]
        m = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(m, k, v)
        sys.modules[name] = m
        return m

    class _DummyWS:
        pass

    class _DummyApp:
        def __init__(self, *a, **k):
            pass

        def websocket(self, *a, **k):
            return lambda f: f

        def get(self, *a, **k):
            return lambda f: f

        def post(self, *a, **k):
            return lambda f: f

        def on_event(self, *a, **k):
            return lambda f: f

        def add_middleware(self, *a, **k):
            pass

        def mount(self, *a, **k):
            pass

    stub("httpx", AsyncClient=object, Client=object, Timeout=object, Limits=object)
    stub("fastapi", FastAPI=_DummyApp, WebSocket=_DummyWS, WebSocketDisconnect=Exception,
         HTTPException=Exception, Request=object, Response=object, File=object, Form=object)
    stub("fastapi.responses", JSONResponse=object, StreamingResponse=object, FileResponse=object)
    stub("fastapi.staticfiles", StaticFiles=object)
    stub("fastapi.middleware", BaseHTTPMiddleware=object)
    stub("fastapi.middleware.cors", CORSMiddleware=object)
    stub("uvicorn", run=object, Config=object, Server=object)
    stub("onnxruntime", InferenceSession=object, SessionOptions=object,
         GraphOptimizationLevel=object)
    stub("ten_vad", TenVad=object)
    stub("websockets", connect=object, serve=object)
    import session_orchestrator as so

    return so


def test_confirm_flush_floor():
    so = load_orchestrator()
    fn = so.VoiceSession._tts_confirm_flush_floor
    # 450 ms leading silence, 4 active windows at 450..465 ms (trigger 470 ms).
    flags = [False] * 90 + [True] * 4
    check(fn(flags, 0) == 84, "pure 450ms lead trims to 30ms preroll (floor 420ms)")
    # With a leading 5ms click at 5ms, dropped; floor still at the real cluster.
    flags_blip = [False, True] + [False] * 88 + [True] * 4
    check(fn(flags_blip, 0) == 84, "leading click + long silence is dropped")
    # Small burst extended back over silent windows to bridge chunk cadence.
    # n=94, floor=84, post=2 => 12 windows available; target 37 => floor 59.
    check(fn(flags, 2, min_burst_windows=37) == 59,
          "preserves floor and extends over silence to reach 185ms burst")
    # With 35ms playout lead only 30 windows are needed: floor 66.
    check(fn(flags, 2, min_burst_windows=30) == 66,
          "existing playout cushion reduces extension")
    # Extension never crosses an active window.
    flags_act = [True] + [False] * 40 + [True] * 5
    check(fn(flags_act, 0, min_burst_windows=100, preroll_windows=6) == 1,
          "extension stops before an active window")
    # Multi-gap: only the final onset cluster (last 10 windows) is kept.
    flags_gap = [True] * 3 + [False] * 60 + [True] * 4
    # floor = cluster(63) - preroll(6) = 57.
    check(fn(flags_gap, 0) == 57, "cluster search starts at last confirmed cluster")
    check(fn([], 0) == 0, "empty flags safe")


def test_candidates():
    so = load_orchestrator()
    from clause_splitter import Clause
    sess = so.VoiceSession.__new__(so.VoiceSession)
    for k, v in {
        "TTS_TEXT_SAFE": "1", "TTS_INNER_PAUSE": "1", "TTS_KEEP_JOINED": "1",
        "TTS_PROTECT_NUMBERS": "1", "TTS_CAND_PRIORITY": "auto",
        "CLAUSE_CONT_PUNCT": "1", "TTS_ROBUST_STREAM": "1",
    }.items():
        os.environ[k] = v
    expected = [
        (Clause("今天天气晴朗", needs_continuation=True), "今天天气晴朗。"),
        (Clause("一加一等于二", needs_continuation=True), "一加一等于二！"),
        (Clause("一加一等于二", needs_continuation=False), "一加一等于二！"),
        (Clause("二加三等于五", needs_continuation=True), "二加三等于五！"),
        (Clause("三乘四等于十二", needs_continuation=True), "三乘四等于十二！"),
        (Clause("明天天气不错", needs_continuation=True), "明天天气不错。"),
        (Clause("玩的景点，比如西湖、", needs_continuation=True), "玩的景点，比如西湖"),
        (Clause("玩的景点，比如西湖、灵隐寺和龙井村。", needs_continuation=False),
         "玩的景点，比如西湖、灵隐寺和龙井村。"),
        (Clause("可以看书、看电影、", needs_continuation=True), "可以看书、看电影"),
        (Clause("我是MiniCPM", needs_continuation=True), "我是MiniCPM。"),
        (Clause("杭州有很多好", needs_continuation=True), "杭州有很多好。"),
        (Clause("推荐《小王子", needs_continuation=True), "推荐《小王子》"),
        (Clause("》，这本书能让人平静下来，适合睡前阅读。", needs_continuation=False),
         "这本书能让人平静下来，适合睡前阅读。"),
        (Clause("为什么小鸟飞", needs_continuation=True), "为什么小鸟飞？"),
        (Clause("不起来？因为它没有翅膀。", needs_continuation=False),
         "不起来？因为它没有翅膀。"),
        (Clause("夏天吃西瓜", needs_continuation=True), "夏天吃西瓜。"),
        (Clause("周末在家", needs_continuation=True), "周末在家"),
        (Clause("您刚才问", needs_continuation=True), "您刚才问"),
        (Clause("的是“今天适合去公园散步吗？”这个问题。", needs_continuation=False),
         "的是“今天适合去公园散步吗？”这个问题。"),
        (Clause("多听多说，", needs_continuation=True), "多听多说！"),
        (Clause("不客气，", needs_continuation=True), "不客气！"),
        (Clause("再见！", needs_continuation=False), "再见！。"),
        (Clause("、减少睡前屏幕时间、", needs_continuation=True), "减少睡前屏幕时间。"),
        (Clause("系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。", needs_continuation=False), "系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。"),
    ]
    for clause, first in expected:
        got = sess._tts_robust_candidates(clause)
        check(got and got[0] == first, f"{str(clause)!r} -> {first!r} (got {got[:2]})")
    # Priority stays structural: no literal clause strings in the priority table.
    src = Path(so.__file__).read_text()
    prio_src = src[src.index("def _tts_candidate_priority"):src.index("def _tts_confirm_flush_floor")]
    for probe in ("灵隐寺", "适合睡前阅读", "公园里空气清新", "杭州有很多好", "周末在家", "一加一等于二", "今天天气晴朗"):
        check(probe not in prio_src, f"no literal clause lookup {probe!r} in priority table")


def test_static():
    src = (APP / "gateway" / "session_orchestrator.py").read_text()
    compile(src, "session_orchestrator.py", "exec")
    compile((APP / "gateway" / "pacing.py").read_text(), "pacing.py", "exec")
    compile((APP / "workers" / "qwen3_tts_server.py").read_text(), "qwen3_tts_server.py", "exec")
    check("self._calc = None" in src and "self._no_tool = None" in src,
          "LLM-only hard-disable retained")
    check("unconf_buf: List[Tuple[bytes, bool]] = []" in src,
          "pre-confirmation window buffer present")
    check("# Buffer every pre-confirmation window," in src,
          "confirm gate buffers before emitting")
    check("if trimming and not confirm_onset and lead_ms >= abort_ms:" in src,
          "confirm-mode abort only at packet boundary (worker mirror)")
    check("if not confirm_onset and lead_ms >= abort_ms:" in src,
          "legacy packet-boundary abort mirror retained")
    check("self._playout_est.lead_ms(" in src, "flush uses playout lead cushion")
    check("_tts_confirm_flush_floor" in src, "pure flush floor helper wired")
    check("request[\"onset_confirm_v1\"]" in src, "gateway passes onset confirmation to worker")
    cfg = json.loads((ROOT / "J78.json").read_text())
    check(cfg.get("APP_VARIANT") == "Joint78", "J78 APP_VARIANT Joint78")
    check(cfg.get("GW_LOCAL_CALC") == "0" and cfg.get("GW_NO_TOOL_REPLY") == "0",
          "J78 keeps GW_LOCAL_CALC=0 / GW_NO_TOOL_REPLY=0")
    check(cfg.get("TTS_LIB_DIR") == "/home/wwxq/apxopt/libs/tts_sample",
          "J78 points to validated tts_sample lib")
    check(cfg.get("EDGE_TTS_JITTER_TARGET_MS") == "185", "J78 jitter target 185ms")
    check(cfg.get("TTS_FAST_ONSET") == "0", "J78 fast-onset slope off (4-of-10 only)")
    check(cfg.get("TTS_CONFIRM_ONSET") == "1", "J78 onset confirmation on")
    check(cfg.get("LLM_RESUME_AUDIO_MS") == "0" and cfg.get("LLM_RESUME_LEAD_MS") == "0",
          "J78 LLM resume audio/lead 0ms")
    check(cfg.get("LLM_LOOKAHEAD_CLAUSE") == "0", "J78 lookahead disabled")
    check(cfg.get("TTS_PACE_SILENCE") == "1" and cfg.get("TTS_PACE_CADENCE_MS") == "180",
          "J78 paced silence enabled cadence 180ms")
    check(cfg.get("TTS_RETRY_ABORT_MS") == "600", "J78 retry abort 600ms")
    check(cfg.get("APXINF_QWEN3TTS_STREAM_FRAMES") == "1", "J78 stream frames 1")
    check(cfg.get("TTS_CLAUSE0_TAIL_PAD_MS") == "60", "J78 clause0 tail pad 60ms")
    check(cfg.get("TTS_CLAUSE0_TAIL_PAD_LATIN_MS") == "90", "J78 clause0 Latin tail pad 90ms")
    check(cfg.get("CLAUSE_FIRST_MAX_CHARS") == "6", "J78 keeps first clause TTFA cap 6")
    check(cfg.get("CLAUSE_NEXT_MIN_CHARS") == "18", "J78 merges follow-up clauses >=18 chars")
    check(cfg.get("CLAUSE_NEXT_SOFT_MIN_CHARS") == "0",
          "J78 no soft-punct split after first clause")
    check(cfg.get("CLAUSE_SECOND_SOFT_MIN_CHARS") == "0",
          "J78 no soft-punct split on second clause")
    check(cfg.get("TTS_INNER_PAUSE") == "1", "J78 inner-pause merge enabled (keeps ？)")
    check("math.isfinite(pad_base_ms)" in src and "min(max_pad_ms, pad_base_ms)" in src,
          "J77 tail pad env clamped finite/<=500ms")
    check('spec_clause_extra["tail_pad_ms"] = spec_clause_meta["tail_pad_ms"]' in src,
          "J77 spec-path propagates tail_pad_ms metadata")
    import subprocess
    rc = subprocess.run([sys.executable, str(ROOT / "check_llm_only.py")],
                        capture_output=True, text=True)
    check(rc.returncode == 0, f"check_llm_only.py passes (includes J65..J78): {rc.stdout.strip()}")


if __name__ == "__main__":
    test_prebuffer()
    test_playout()
    test_worker_silence_limit()
    test_confirm_flush_floor()
    test_candidates()
    test_static()
    print("ALL JOINT78 UNIT/STATIC CHECKS PASSED")
