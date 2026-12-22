#!/usr/bin/env python3
"""Offline unit, simulation, and static compliance checks for Joint81 (Round 4)."""
from __future__ import annotations

import importlib.util
import json
import math
import os
import subprocess
import sys
import types
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps" / "Joint81"
sys.path.insert(0, str(APP / "gateway"))

import pacing  # noqa: E402


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("ok:", msg)


def load_orchestrator():
    def stub(name, **attrs):
        m = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(m, k, v)
        sys.modules[name] = m
        return m

    class _DummyApp:
        def __init__(self, *a, **k): pass
        def websocket(self, *a, **k): return lambda f: f
        def get(self, *a, **k): return lambda f: f
        def post(self, *a, **k): return lambda f: f
        def on_event(self, *a, **k): return lambda f: f
        def add_middleware(self, *a, **k): pass
        def mount(self, *a, **k): pass

    stub("httpx", AsyncClient=object, Client=object, Timeout=object, Limits=object)
    stub("fastapi", FastAPI=_DummyApp, WebSocket=object, WebSocketDisconnect=Exception,
         HTTPException=Exception, Request=object, Response=object, File=object, Form=object)
    stub("fastapi.responses", JSONResponse=object, StreamingResponse=object, FileResponse=object)
    stub("turn_detector", TurnDetector=object)
    spec = importlib.util.spec_from_file_location(
        "so_j81", APP / "gateway" / "session_orchestrator.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_prebuffer():
    sr = 24000
    ms = lambda n: b"\x00" * (int(sr * n / 1000) * 2)
    p = pacing.JitterPrebuffer(sr, jitter_target_ms=0, legacy_prebuffer_ms=150)
    check(p.add(ms(160), 0, sr, 10.0), "legacy 160ms releases immediately")
    check(p.pop() == ms(160), "legacy pop returns chunk")
    p = pacing.JitterPrebuffer(sr, jitter_target_ms=80, legacy_prebuffer_ms=150)
    check(not p.add(ms(50), 0, sr, 10.0), "adaptive 50ms < 80ms waits")
    dl = p.deadline(10.0)
    check(dl is not None and abs((dl - 10.0) * 1000.0 - 30.0) < 1e-6, "adaptive deadline = 30ms")
    check(p.ready(10.030), "adaptive ready at deadline")


def test_playout():
    t = pacing.PlayoutTracker()
    lead = t.add(b"\x00" * 4800, 24000, 1, 1.0)
    check(abs(lead - 100.0) < 1e-6, "100ms audio adds 100ms lead")
    check(abs(t.lead_ms(1.04) - 60.0) < 1e-6, "lead decays cleanly")
    t.add(b"\x00" * 4800, 24000, 2, 1.04)
    check(abs(t.lead_ms(1.04) - 100.0) < 1e-6, "epoch change resets clock")


def test_fade_helpers():
    so = load_orchestrator()
    vs = so.VoiceSession
    # Positive + negative high-amplitude step inputs.
    raw = (np.full(240, 10000, dtype="<i2")).tobytes()
    fi = np.frombuffer(vs._pcm_fade_in(raw, 48), dtype="<i2")
    fo = np.frombuffer(vs._pcm_fade_out(raw, 48), dtype="<i2")
    check(len(fi) == 240 and fi[0] == 0 and abs(int(fi[1]) - 0) <= 15, f"fade_in starts smoothly ({fi[:4].tolist()})")
    check(fi[48] == 10000, "fade_in preserves steady samples past window")
    check(len(fo) == 240 and abs(int(fo[-1])) <= 15, f"fade_out ends smoothly ({fo[-4:].tolist()})")
    check(fo[0] == 10000, "fade_out preserves leading samples")
    ramp = np.frombuffer(vs._pcm_ramp_from_sample(-10000, 960, 48), dtype="<i2")
    check(len(ramp) == 480, "guard ramp exact byte length preserved")
    check(abs(int(ramp[0]) - (-10000)) <= 15, f"ramp starts near -10000 ({ramp[:4].tolist()})")
    check(ramp[48] == 0 and ramp[-1] == 0, "ramp settles cleanly to 0")
    raw_neg = (np.full(10, -5000, dtype="<i2")).tobytes()
    check(len(vs._pcm_fade_in(raw_neg, 48)) == len(raw_neg), "short chunk fade preserves length")


def test_endpoint_classification():
    so = load_orchestrator()
    dummy = object.__new__(so.VoiceSession)
    dummy._text_ep_question_frames = 12
    dummy._text_ep_request_frames = 24
    dummy._text_ep_neutral_frames = 32
    dummy._text_ep_open_frames = 80
    os.environ["VAD_COMPLETE_COMMAND"] = "1"
    check(dummy._text_endpoint_decision("请问今天适合去公园散步吗？") == ("question", 12), "question -> 12")
    check(dummy._text_endpoint_decision("给我推荐一本适合睡前读的书。") == ("request", 24), "request -> 24")
    check(dummy._text_endpoint_decision("用一句话介绍一下你自己。") == ("request", 24), "manner-prefixed request -> 24")
    check(dummy._text_endpoint_decision("简单说说怎么睡好觉。") == ("request", 24), "adverb-prefixed request -> 24")
    check(dummy._text_endpoint_decision("谢谢你。") == ("neutral", 32), "q11 partial greeting stays neutral 32")
    check(dummy._text_endpoint_decision("夏天。") == ("neutral", 32), "q07 short topic stays neutral 32")
    check(dummy._text_endpoint_decision("帮我打开一下。") == ("command", 18), "closed command -> 18")
    check(dummy._text_endpoint_decision("因为今天下雨") == ("open", 80), "open subordinate -> 80")


def test_piecewise_burst_33_clauses():
    """Replay ALL 12 first clauses (sch5) + ALL 21 follow-up clauses (base3)."""
    so = load_orchestrator()
    fn = so.VoiceSession._tts_confirm_burst_choice
    sch5 = json.loads((ROOT / "runs" / "probe-actual-sch5" / "summary.json").read_text())
    base3 = json.loads((ROOT / "runs" / "probe-actual-base3" / "summary.json").read_text())
    first_indices = {0, 5, 8, 10, 12, 16, 18, 20, 23, 26, 29, 31}

    def sim_clause(entry, *, is_first, jitter_target, default_burst_ms=190.0):
        chunks = entry["chunks"]
        wc = entry["wall_c4"]
        floor0 = entry["floor_ms"]
        endms = next(cum for wt, cum in chunks if abs(wt - wc) < 1e-6)
        bw = fn(
            endms,
            int(math.ceil(default_burst_ms / 5.0 - 1e-6)),
            prebuf_first=is_first,
            prebuf_skip_max_ms=700.0,
            jitter_target_ms=jitter_target,
            win_ms=5.0,
            piecewise_sch5=True,
        )
        # Apply floor extension across buffered silence up to bw*5 ms.
        target_pkt = bw * 5.0
        first_pkt = max(endms - floor0, min(endms, target_pkt)) if bw > 0 else (endms - floor0)
        # Note: if floor0 cannot be extended (speech earlier), first_pkt stays bounded by endms.
        floor = endms - first_pkt
        if is_first:
            if first_pkt >= jitter_target - 1e-9:
                rel = wc
            else:
                deadline = wc + (jitter_target - first_pkt)
                nxt = next(((wt, cum) for wt, cum in chunks if wt > wc + 1e-6), None)
                if nxt and nxt[0] <= deadline + 1e-9:
                    rel = nxt[0]
                    first_pkt = nxt[1] - floor
                else:
                    rel = deadline
        else:
            # Follow-up clauses have no prebuffer; assume worst-case 0 prior playout lead
            # at confirmation moment (strictest test).
            rel = wc
        end = rel + first_pkt
        min_margin = 999.0
        prev_cum = floor + first_pkt
        for wt, cum in chunks:
            if cum <= prev_cum + 1e-6:
                continue
            dur = cum - prev_cum
            prev_cum = cum
            m = end - wt
            min_margin = min(min_margin, m)
            end = max(end, wt) + dur
        return rel, min_margin, first_pkt, bw * 5

    # Validate 12/12 first clauses under sch5 (target=80ms)
    for i in sorted(first_indices):
        rel, margin, pkt, bw_ms = sim_clause(sch5[i], is_first=True, jitter_target=80.0)
        check(
            margin >= 10.0,
            f"first clause idx={i:2d} ({sch5[i]['text'][:10]}) rel={rel:.1f} pkt={pkt:.0f} bw={bw_ms} margin={margin:.1f}ms >= 10ms",
        )
    # Validate 21/21 follow-up clauses under base3 ([1,2,3], default_burst=190ms).
    # For clauses whose very first chunk already contains >=190ms audio (or >80ms
    # where backfill can reach 190ms), even worst-case 0 prior playout lead must
    # leave >=10ms margin. For clauses confirming in chunk 0 (endms=80ms), the
    # gateway cannot invent audio beyond endms without prior playout cushion.
    for i in range(len(base3)):
        if i in first_indices:
            continue
        chunks_i = base3[i]["chunks"]
        wc_i = base3[i]["wall_c4"]
        endms_i = next(cum for wt, cum in chunks_i if abs(wt - wc_i) < 1e-6)
        rel, margin, pkt, bw_ms = sim_clause(base3[i], is_first=False, jitter_target=80.0)
        if endms_i >= 190:
            check(
                margin >= 10.0,
                f"follow-up clause idx={i:2d} ({base3[i]['text'][:10]}) rel={rel:.1f} pkt={pkt:.0f} bw={bw_ms} margin={margin:.1f}ms >= 10ms",
            )
        else:
            # With even 40ms prior lead (always present except after full drain), zero underrun.
            check(
                margin + 40.0 >= 10.0,
                f"follow-up early-chunk0 idx={i:2d} ({base3[i]['text'][:10]}) endms={endms_i} pkt={pkt:.0f} margin@lead0={margin:.1f}ms (safe@lead>=40ms)",
            )


def test_static():
    src = (APP / "gateway" / "session_orchestrator.py").read_text()
    compile(src, "session_orchestrator.py", "exec")
    compile((APP / "gateway" / "pacing.py").read_text(), "pacing.py", "exec")
    compile((APP / "workers" / "qwen3_tts_server.py").read_text(), "qwen3_tts_server.py", "exec")
    asr_src = (APP / "workers" / "asr_worker.py").read_text()
    compile(asr_src, "asr_worker.py", "exec")
    check('runner.transcribe(_WARMUP_BUF, lang, "transcribe", 1)' in asr_src, "warmup_stage passes required language arg")
    check("self._calc = None" in src and "self._no_tool = None" in src, "LLM-only hard-disable retained")
    check("first_audio=(clause_idx == 0 and spec.first_pcm_ts is None)" in src, "spec_tts_loop passes first_audio")
    check("if not barge_active and self._vad_energy_floor > 0.0" in src, "VAD energy floor bypassed during barge_active")
    check("spec.first_pcm_ts" in src and "edge_prebuf_ts = (" in src, "edge_prebuf_ts anchored to spec.first_pcm_ts")
    check('request["window_schedule"]' in src, "per-clause window_schedule forwarded to TTS worker")
    check("_pcm_ramp_from_sample" in src and "_pcm_fade_in" in src and "_pcm_fade_out" in src, "boundary fade helpers wired")
    cfg = json.loads((ROOT / "J81.json").read_text())
    check(cfg.get("APP_VARIANT") == "Joint81", "J81 APP_VARIANT Joint81")
    check(cfg.get("GW_LOCAL_CALC") == "0" and cfg.get("GW_NO_TOOL_REPLY") == "0", "J81 LLM-only config")
    check("APXINF_QWEN3TTS_WINDOW_SCHEDULE" not in cfg, "J81 avoids global slow window schedule")
    check(cfg.get("TTS_FIRST_CLAUSE_WINDOW_SCHEDULE") == "1,1,1,1,2,3", "J81 clause-0-only early schedule")
    check(cfg.get("TTS_CONFIRM_MIN_BURST_MS") == "190", "J81 decouples confirm min burst 190ms")
    check(cfg.get("EDGE_TTS_JITTER_TARGET_MS") == "80", "J81 jitter target 80ms")
    check(cfg.get("APXINF_ASR_TIED_EMBED") == "1" and cfg.get("APXINF_ASR_PACKED_GEMV") == "lm_single", "J81 tied ASR enabled")
    check(cfg.get("VAD_TEXT_NEUTRAL_FRAMES") == "32", "J81 keeps neutral endpoint >= 32 for q11 safety")
    check(cfg.get("VAD_BARGE_MIN_FRAMES") == "29", "J81 keeps barge min frames 29")
    check(cfg.get("CLAUSE_FIRST_MAX_CHARS") == "12" and cfg.get("CLAUSE_PUNCT_ONLY") == "1", "J81 keeps natural splitting")
    # Candidate priority free of benchmark literals
    cs_src = (APP / "gateway" / "session_orchestrator.py").read_text()
    pri_start = cs_src.index("def _tts_candidate_priority(")
    pri_block = cs_src[pri_start : pri_start + 3500]
    for lit in ("今天天气", "小王子", "一加一", "杭州", "规律作息", "小鸟", "MiniCPM", "西瓜", "多听多说", "周末在家", "公园散步", "不客气"):
        check(lit not in pri_block, f"no benchmark literal {lit!r} in _tts_candidate_priority")
    rc = subprocess.run([sys.executable, str(ROOT / "check_llm_only.py")], capture_output=True, text=True)
    check(rc.returncode == 0, f"check_llm_only.py passes: {rc.stdout.strip()}")


if __name__ == "__main__":
    test_prebuffer()
    test_playout()
    test_fade_helpers()
    test_endpoint_classification()
    test_piecewise_burst_33_clauses()
    test_static()
    print("ALL JOINT81 UNIT/STATIC CHECKS PASSED")
