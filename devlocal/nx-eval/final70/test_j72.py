#!/usr/bin/env python3
"""Offline unit/static checks for Joint72 pacing, prebuffer, playout and worker."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps" / "Joint72"
sys.path.insert(0, str(APP / "gateway"))

import pacing  # noqa: E402


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("ok:", msg)


def test_prebuffer():
    sr = 24000
    ms = lambda n: b"\x00" * (int(sr * n / 1000) * 2)
    # Legacy mode: 150 ms amount threshold releases a 160 ms chunk immediately.
    p = pacing.JitterPrebuffer(sr, jitter_target_ms=0, legacy_prebuffer_ms=150)
    check(p.add(ms(160), 0, sr, 10.0), "legacy 160ms >= 150ms threshold releases immediately")
    check(p.pop() == ms(160), "legacy pop returns chunk")
    # Adaptive mode: first 160ms chunk at t=10; target 185 => 25ms wait.
    p = pacing.JitterPrebuffer(sr, jitter_target_ms=185, legacy_prebuffer_ms=150)
    check(not p.add(ms(160), 0, sr, 10.0), "adaptive 160ms chunk not immediately ready")
    dl = p.deadline(10.0)
    check(abs(dl - 10.025) < 1e-6, f"adaptive deadline is t0+25ms ({dl})")
    check(not p.ready(10.024), "adaptive waits until 185ms reserve")
    check(p.ready(10.025), "adaptive releases at 185ms reserve")
    # A second small chunk joining a burst releases immediately once >=185.
    p = pacing.JitterPrebuffer(sr, jitter_target_ms=185, legacy_prebuffer_ms=150)
    check(not p.add(ms(120), 0, sr, 10.0), "burst 120ms waits")
    check(p.add(ms(95), 0, sr, 10.001), "burst 120+95>=185 releases at +1ms")
    # Adaptive fixes legacy 150ms wait on 125ms first yield: waits only 60ms.
    p = pacing.JitterPrebuffer(sr, jitter_target_ms=185, legacy_prebuffer_ms=150)
    check(not p.add(ms(125), 0, sr, 20.0), "125ms first yield waits")
    check(abs(p.deadline(20.0) - 20.060) < 1e-6, "125ms yield waits 60ms not 125ms")
    # Legacy on same 125ms must wait for next chunk (not ready).
    p = pacing.JitterPrebuffer(sr, jitter_target_ms=0, legacy_prebuffer_ms=150)
    check(not p.add(ms(125), 0, sr, 20.0), "legacy 125ms waits")
    check(not p.ready(20.5), "legacy stays unready without more PCM")
    # Clause change flushes.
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
    lead = t.add(b"\x00" * int(24000 * 2 * 0.160), 24000, 2, 101.01)
    check(abs(lead - 160.0) < 1e-6, "epoch change resets playout reference")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_worker_silence_limit():
    mod = load_module("q3_j68", APP / "workers" / "qwen3_tts_server.py")
    sr = 24000
    win = 120
    loud = [int(0.05 * 32767)] * win
    quiet = [0] * win
    import numpy as np

    def pcm(acts):
        arr = []
        for a in acts:
            arr.extend(loud if a else quiet)
        return np.asarray(arr, dtype=np.int16)

    # Legacy mode preserves first-active behavior.
    lim = mod.SilenceLimit(0.01, 440, 1200, confirm=False, fast=False)
    lim.observe(pcm([True] + [False] * 87))
    check(lim.voiced, "legacy one active window latches voiced")
    # Mirror mode: single isolated click never confirms; abort at 440 ms.
    lim = mod.SilenceLimit(0.01, 440, 1200, confirm=True, fast=True)
    try:
        lim.observe(pcm([True] + [False] * 87))
        raise AssertionError("one click + 87 silent windows must raise no-onset")
    except mod.GatewayCut as exc:
        check(str(exc) == "no-onset", "mirror single click aborts as no-onset at 440ms")
    # Mirror mode: 2 active windows within 20 confirms (fast onset).
    lim = mod.SilenceLimit(0.01, 440, 1200, confirm=True, fast=True)
    acts = [False] * 10 + [True, True] + [False] * 10
    lim.observe(pcm(acts))
    check(lim.confirmed and lim.voiced, "mirror 2 active in 20 confirms fast onset")
    # After confirmation, tail silence uses stall_ms (1200ms), not abort_ms.
    lim = mod.SilenceLimit(0.01, 440, 1200, confirm=True, fast=True)
    lim.observe(pcm([True, True] + [False] * 80))
    check(lim.voiced, "confirmed stream survives 400ms trailing silence")
    try:
        lim.observe(pcm([False] * 160))
        raise AssertionError("confirmed stall must raise after 1200ms")
    except mod.GatewayCut as exc:
        check(str(exc) == "stall", "mirror confirmed tail stalls at stall_ms")
    # 4-of-10 confirmation without fast.
    lim = mod.SilenceLimit(0.01, 440, 1200, confirm=True, fast=False)
    lim.observe(pcm([True, False, True, False, True, False, True]))
    check(lim.confirmed, "mirror 4 active in last 10 confirms")


def test_worker_late_confirm():
    mod = load_module("q3_j70", APP / "workers" / "qwen3_tts_server.py")
    import numpy as np
    sr = 24000
    win = 120
    loud = [int(0.05 * 32767)] * win
    quiet = [0] * win
    def pcm(acts):
        return np.array([x for a in acts for x in (loud if a else quiet)], dtype="<i2")
    # 440 ms (88 windows) boundary crossed inside the last packet, with an
    # active window in the same packet: worker must match the gateway and
    # confirm instead of aborting mid-packet and dropping the clause.
    lim = mod.SilenceLimit(0.01, 440, 1200, confirm=True, fast=True)
    acts = [False] * 79 + [True] + [False] * 9 + [True] + [False] * 5
    lim.observe(pcm(acts))
    check(lim.confirmed and lim.voiced, "late active window in same packet confirms after 440ms")
    # No active window in the packet still aborts at packet end.
    lim = mod.SilenceLimit(0.01, 440, 1200, confirm=True, fast=True)
    try:
        lim.observe(pcm([False] * 96))
        raise AssertionError("silent packet past 440ms must abort")
    except mod.GatewayCut as exc:
        check(str(exc) == "no-onset", "silent packet still aborts no-onset")


def test_static():
    compile((APP / "gateway" / "session_orchestrator.py").read_text(), "session_orchestrator.py", "exec")
    compile((APP / "gateway" / "pacing.py").read_text(), "pacing.py", "exec")
    compile((APP / "workers" / "qwen3_tts_server.py").read_text(), "qwen3_tts_server.py", "exec")
    src = (APP / "gateway" / "session_orchestrator.py").read_text()
    check("self._calc = None" in src and "self._no_tool = None" in src,
          "LLM-only hard-disable retained")
    check('request["onset_confirm_v1"]' in src, "gateway passes onset confirmation to worker")
    check('os.environ.get("TTS_PACE_SILENCE")' in src, "paced silence env gate present")
    check('EDGE_TTS_JITTER_TARGET_MS' in src and 'LLM_RESUME_LEAD_MS' in src,
          "jitter and lead-resume env knobs present")
    check('LLM_LOOKAHEAD_CLAUSE' in src, "lookahead clause env gate present")
    import json
    cfg = json.loads((ROOT / "J72.json").read_text())
    check(cfg.get("APP_VARIANT") == "Joint72", "J72 APP_VARIANT Joint72")
    check(cfg.get("GW_LOCAL_CALC") == "0" and cfg.get("GW_NO_TOOL_REPLY") == "0",
          "J72 keeps GW_LOCAL_CALC=0 / GW_NO_TOOL_REPLY=0")
    check(cfg.get("TTS_LIB_DIR") == "/home/wwxq/apxopt/libs/tts_sample",
          "J72 points to validated tts_sample lib")
    check(cfg.get("EDGE_TTS_JITTER_TARGET_MS") == "185", "J72 jitter target 185ms")
    check(cfg.get("LLM_LOOKAHEAD_CLAUSE") == "0", "J72 lookahead disabled")
    check(cfg.get("LLM_RESUME_LEAD_MS") == "0", "J72 resume lead off")
    check(cfg.get("TTS_PACE_SILENCE") == "1" and cfg.get("TTS_PACE_CADENCE_MS") == "180",
          "J72 paced silence enabled cadence 180ms")
    check(cfg.get("TTS_RETRY_ABORT_MS") == "600", "J72 retry abort 600ms covers late onset")
    check(cfg.get("APXINF_QWEN3TTS_STREAM_FRAMES") == "1", "J72 stream frames 1")
    check(cfg.get("TTS_ROBUST_GAP_CAP_MS", "180") == "180", "J72 gap cap 180ms")
    check("not confirm_onset and lead_ms >= abort_ms" in src,
          "J72 packet-boundary abort mirror retained")


if __name__ == "__main__":
    test_prebuffer()
    test_playout()
    test_worker_silence_limit()
    test_worker_late_confirm()
    test_static()
    print("ALL JOINT72 UNIT/STATIC CHECKS PASSED")
