#!/usr/bin/env python3
"""Offline unit & static compliance checks for Round4 (第四轮优化)."""
from __future__ import annotations

import ast
import asyncio
import json
import os
import re
import struct
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps" / "Round4"
CFG_PATH = ROOT / "R4.json"


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("ok:", msg)


def main():
    cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
    check(cfg["APP_VARIANT"] == "Round4", "APP_VARIANT is Round4")
    check(cfg["GW_LOCAL_CALC"] == "0" and cfg["GW_NO_TOOL_REPLY"] == "0", "LLM-only enforced in R4.json")
    check(cfg["ASR_SO_DIR"].endswith("builds/asr_sota/lib"), "ASR wired to asr_sota")
    check(cfg["LLM_BIN"].endswith("builds/llm_sota/apxinf-llm-server"), "LLM wired to llm_sota")
    check(cfg["TTS_LIB_DIR"].endswith("builds/tts_sota/lib"), "TTS wired to tts_sota")
    check(cfg["TTS_VOICEPACK"].endswith("builds/vp_f02_clean_pad80"), "Voicepack wired to vp_f02_clean_pad80")
    check(cfg["APXINF_TTS_PRED_W8A16"] == "0", "Code Predictor kept 100% BF16 (W8A16 OFF)")
    check(cfg.get("TTS_PRESERVE_COMMA") == "1", "Comma-cut Clause-0 preservation enabled")
    check(cfg.get("TTS_SOFTEN_BANG") == "1", "Exclamation softening for TTS prosody enabled")
    check(cfg["APXINF_QWEN3TTS_SAMPLE_TEMPERATURE"] == "0.55" and cfg["APXINF_QWEN3TTS_SAMPLE_TOP_K"] == "30", "Talker sampling tuned to T=0.55, TOP_K=30")
    check(cfg["CLAUSE_SECOND_BANG"] == "0", "CLAUSE_SECOND_BANG disabled")
    check(cfg["CLAUSE_FIRST_MAX_CHARS"] == "12", "Fast TTFA first clause cap preserved")
    check(int(cfg["CLAUSE_NEXT_MIN_CHARS"]) >= 18 and int(cfg["CLAUSE_NEXT_SOFT_MIN_CHARS"]) >= 20, "Follow-up clauses merged")
    sec_soft = int(cfg.get("CLAUSE_SECOND_SOFT_MIN_CHARS", "0"))
    check(sec_soft == 0 or sec_soft >= int(cfg["CLAUSE_NEXT_SOFT_MIN_CHARS"]), f"CLAUSE_SECOND_SOFT_MIN_CHARS={sec_soft} does not invert Clause-1 merge")
    check(cfg["TTS_FIRST_CLAUSE_WINDOW_SCHEDULE"] == "1,1,1,1,2,3", "Clause-0 window schedule preserved")
    check(cfg["TTS_UNDERRUN_GUARD_LEAD_MS"] == "6", "Underrun guard lead tuned to 6ms")
    check(int(cfg["VAD_SPEC_TURN_MIN_SILENCE"]) >= 6, f"VAD_SPEC_TURN_MIN_SILENCE={cfg['VAD_SPEC_TURN_MIN_SILENCE']} >= 6 (guards plosive closures)")
    check(cfg["APXINF_QWEN3TTS_PREDICTOR_SAMPLE"] == "0", "Predictor deterministic argmax enabled")
    check(cfg["APXINF_TTS_BF16_PERSIST_KV4"] == "1", "PERSIST_KV4 enabled")
    # Zero 4-bit anywhere in config
    raw = CFG_PATH.read_text(encoding="utf-8").lower()
    for bad in (r"\bint4\b", r"\bfp4\b", r"\bnvfp4\b", r"\bq4_"):
        check(re.search(bad, raw) is None, f"no 4-bit flag {bad!r} in R4.json")
    # Syntax + compile checks
    gw = (APP / "gateway" / "session_orchestrator.py").read_text(encoding="utf-8")
    cs_src = (APP / "gateway" / "clause_splitter.py").read_text(encoding="utf-8")
    compile(gw, "session_orchestrator.py", "exec")
    compile(cs_src, "clause_splitter.py", "exec")
    compile((APP / "gateway" / "pacing.py").read_text(encoding="utf-8"), "pacing.py", "exec")
    compile((APP / "workers" / "qwen3_tts_server.py").read_text(encoding="utf-8"), "qwen3_tts_server.py", "exec")
    compile((APP / "workers" / "asr_worker.py").read_text(encoding="utf-8"), "asr_worker.py", "exec")
    check("self._calc = None" in gw and "self._no_tool = None" in gw, "LLM-only hard-disable retained in Round4")
    check("self._warmup_inflight" in gw, "Single-flight ASR warmup guard present")
    check("is_guard: bool = False" in gw and "guard_padded" in gw and "self._pcm_fade_in(pcm, fade_samples)" in gw, "Post-guard PCM fade-in present")

    # Functional check 1: AdaptiveClauseSplitter under R4.json respects strong stop >= eff_min
    cs_ns: dict = {}
    exec(compile(cs_src, "clause_splitter.py", "exec"), cs_ns)
    env_override = {k: str(v) for k, v in cfg.items() if k.startswith("CLAUSE_")}
    with patch.dict(os.environ, env_override, clear=False):
        sp = cs_ns["AdaptiveClauseSplitter"](
            first_min_chars=4,
            first_max_chars=int(cfg["CLAUSE_FIRST_MAX_CHARS"]),
            next_min_chars=int(cfg["CLAUSE_NEXT_MIN_CHARS"]),
            punct_only=(cfg["CLAUSE_PUNCT_ONLY"] == "1"),
            hard_extra=int(cfg["CLAUSE_HARD_EXTRA"]),
        )
        out = []
        for piece in ["今天天气晴朗，", "是个好时机。", "不过出门前，", "记得带上水壶和防晒用品。"]:
            out.extend(sp.feed(piece))
        rem = sp.flush()
        if rem:
            out.append(rem)
    check(not any(c.endswith("不过出门前，") for c in out), f"clause splitter avoids mid-sentence comma split: {out}")

    # Functional check 1b: TTS_PRESERVE_COMMA=1 & TTS_SOFTEN_BANG=1 candidate priority
    cand_methods = {}
    for node in ast.walk(ast.parse(gw)):
        if isinstance(node, ast.FunctionDef) and node.name in (
            "_tts_clause_base",
            "_tts_robust_clean_text",
            "_tts_candidate_priority",
            "_tts_robust_candidates",
            "_tts_clause_candidates",
        ):
            node.decorator_list = []
            cand_methods[node.name] = node
    cand_ns: dict = {
        "os": os,
        "re": re,
        "List": list,
        "Dict": dict,
        "AdaptiveClauseSplitter": cs_ns["AdaptiveClauseSplitter"],
    }
    exec(compile(ast.Module(body=list(cand_methods.values()), type_ignores=[]), "cand_helpers", "exec"), cand_ns)
    class DummyCand:
        _tts_clause_base = staticmethod(lambda s: str(s).strip())
        _tts_robust_clean_text = staticmethod(cand_ns["_tts_robust_clean_text"])
        _tts_candidate_priority = staticmethod(cand_ns["_tts_candidate_priority"])
        _tts_clause_candidates = staticmethod(lambda s: [])
        _tts_robust_candidates = cand_ns["_tts_robust_candidates"]
    dc = DummyCand()
    with patch.dict(os.environ, {
        "TTS_PRESERVE_COMMA": "1",
        "TTS_SOFTEN_BANG": "1",
        "TTS_INNER_PAUSE": "1",
        "TTS_KEEP_JOINED": "1",
        "TTS_CAND_PRIORITY": "auto",
        "TTS_PROTECT_NUMBERS": "1",
    }, clear=False):
        check(dc._tts_robust_candidates("今天天气晴朗，")[0] == "今天天气晴朗，", "TTS_PRESERVE_COMMA=1 keeps Clause-0 comma")
        check(dc._tts_robust_candidates("建议带上水壶和防晒用品，注意保持水分和防晒哦！")[0] == "建议带上水壶和防晒用品，注意保持水分和防晒哦。", "TTS_SOFTEN_BANG=1 softens trailing bang on long clause")
        bye_cands = dc._tts_robust_candidates("再见！")
        check(bye_cands[0] == "再见。" and "再见！" in bye_cands, f"TTS_SOFTEN_BANG=1 softens '再见！' with fallback: {bye_cands[:3]}")
    with patch.dict(os.environ, {"TTS_SOFTEN_BANG": "0", "TTS_CAND_PRIORITY": "auto"}, clear=False):
        check(dc._tts_robust_candidates("再见！")[0] == "再见！", "TTS_SOFTEN_BANG=0 preserves '再见！'")

    # Functional check 2: Execute real emit_pcm_now closure AST across guard -> empty -> 1-byte -> odd-length loud PCM
    tree = ast.parse(gw)
    methods = {}
    emit_node = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in ("_pcm_fade_in", "_pcm_ramp_from_sample"):
            node.decorator_list = []
            methods[node.name] = node
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "emit_pcm_now":
            emit_node = node
    check(emit_node is not None, "emit_pcm_now found in session_orchestrator.py")
    ns: dict = {}
    exec(compile(ast.Module(body=list(methods.values()), type_ignores=[]), "pcm_helpers", "exec"), {"np": np}, ns)

    sent_audio: list[bytes] = []

    class DummySelf:
        _pcm_fade_in = staticmethod(ns["_pcm_fade_in"])
        _pcm_ramp_from_sample = staticmethod(ns["_pcm_ramp_from_sample"])

        def _set_state_nowait(self, _s):
            pass

        async def send_audio(self, pcm, _sr, _ep, _idx):
            sent_audio.append(pcm)
            return True

        async def send_json(self, _obj):
            pass

    wrapper = ast.parse(
        "async def run_emit(self, fade_samples, gpkt, loud_odd):\n"
        "    speaking_sent = True\n"
        "    last_pcm_idx = 0\n"
        "    last_pcm_sr = 24000\n"
        "    last_sent_sample = 6000\n"
        "    guard_padded = False\n"
        "    epoch = 1\n"
        "    metrics = {'ttfa_ms': 100.0}\n"
        "    spec = type('S', (), {'llm_ttft_ms': 40.0, 'tts_first_ms': 90.0, 'tts_start0_ts': 0.0, 'adopted_ts': 0.0, 'first_clause_ready_ts': 0.0, 'first_pcm_text': ''})()\n"
        "    edge_prebuf_ts = None\n"
        "    t_turn_end = 0.0\n"
        "    asr_ms = 100.0\n"
        "    await emit_pcm_now(gpkt, 0, 24000, is_guard=True)\n"
        "    await emit_pcm_now(b'', 0, 24000)\n"
        "    await emit_pcm_now(b'\\x01', 0, 24000)\n"
        "    await emit_pcm_now(loud_odd, 0, 24000)\n"
        "    return guard_padded\n"
    )
    wrapper.body[0].body.insert(11, emit_node)
    ast.fix_missing_locations(wrapper)
    exec_ns = {"struct": struct, "time": __import__("time")}
    exec(compile(wrapper, "emit_test", "exec"), exec_ns)
    gpkt = ns["_pcm_ramp_from_sample"](6000, 960, 48)
    loud_odd = struct.pack("<96h", *([5951] * 96)) + b"\x7f"
    gp_after = asyncio.run(exec_ns["run_emit"](DummySelf(), 48, gpkt, loud_odd))
    check(len(sent_audio) == 2, f"0/1-byte packets suppressed (sent={len(sent_audio)})")
    check(not gp_after, "guard_padded cleared after real PCM resume")
    last_g = struct.unpack_from("<h", sent_audio[0], len(sent_audio[0]) - 2)[0]
    first_r = struct.unpack_from("<h", sent_audio[1], 0)[0]
    jmp = abs(first_r - last_g)
    check(jmp < 100 and len(sent_audio[1]) % 2 == 0, f"post-guard empty+1B+odd fade-in jump={jmp} < 100, even len={len(sent_audio[1])}")

    # Check LLM-only script across repo and prior runs
    rc = subprocess.run([sys.executable, str(ROOT / "check_llm_only.py")], capture_output=True, text=True)
    check(rc.returncode == 0, f"check_llm_only.py passed: {rc.stdout.strip()}")
    print("ALL ROUND4 OFFLINE CHECKS PASSED")


if __name__ == "__main__":
    main()
