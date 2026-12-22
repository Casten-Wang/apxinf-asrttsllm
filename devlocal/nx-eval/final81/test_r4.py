#!/usr/bin/env python3
"""Offline unit & static compliance checks for Round4 (第四轮优化)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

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
    check(cfg["TTS_VOICEPACK"].endswith("builds/vp_f02_nat"), "Voicepack wired to vp_f02_nat")
    check(cfg["CLAUSE_SECOND_BANG"] == "0", "CLAUSE_SECOND_BANG disabled")
    check(cfg["CLAUSE_FIRST_MAX_CHARS"] == "12", "Fast TTFA first clause cap preserved")
    check(int(cfg["CLAUSE_NEXT_MIN_CHARS"]) >= 18 and int(cfg["CLAUSE_NEXT_SOFT_MIN_CHARS"]) >= 20, "Follow-up clauses merged")
    check(cfg["TTS_FIRST_CLAUSE_WINDOW_SCHEDULE"] == "1,1,1,1,2,3", "Clause-0 window schedule preserved")
    check(cfg["TTS_UNDERRUN_GUARD_LEAD_MS"] == "6", "Underrun guard lead tuned to 6ms")
    check(cfg["APXINF_QWEN3TTS_PREDICTOR_SAMPLE"] == "0", "Predictor deterministic argmax enabled")
    check(cfg["APXINF_TTS_BF16_PERSIST_KV4"] == "1", "PERSIST_KV4 enabled")
    # Zero 4-bit anywhere in config
    import re
    raw = CFG_PATH.read_text(encoding="utf-8").lower()
    for bad in (r"\bint4\b", r"\bfp4\b", r"\bnvfp4\b", r"\bq4_"):
        check(re.search(bad, raw) is None, f"no 4-bit flag {bad!r} in R4.json")
    # Syntax + hard-disabled routes
    gw = (APP / "gateway" / "session_orchestrator.py").read_text(encoding="utf-8")
    compile(gw, "session_orchestrator.py", "exec")
    compile((APP / "gateway" / "pacing.py").read_text(encoding="utf-8"), "pacing.py", "exec")
    compile((APP / "workers" / "qwen3_tts_server.py").read_text(encoding="utf-8"), "qwen3_tts_server.py", "exec")
    compile((APP / "workers" / "asr_worker.py").read_text(encoding="utf-8"), "asr_worker.py", "exec")
    check("self._calc = None" in gw and "self._no_tool = None" in gw, "LLM-only hard-disable retained in Round4")
    check("self._warmup_inflight" in gw, "Single-flight ASR warmup guard present")
    check("is_guard: bool = False" in gw and "guard_padded" in gw and "self._pcm_fade_in(pcm, fade_samples)" in gw, "Post-guard PCM fade-in present")
    # Functional check: ramp-down guard packet followed by _pcm_fade_in on a loud resume yields smooth boundary
    import struct
    import numpy as np
    ns = {}
    import ast
    tree = ast.parse(gw)
    methods = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in ("_pcm_fade_in", "_pcm_ramp_from_sample"):
            node.decorator_list = []
            methods[node.name] = node
    mod = ast.Module(body=list(methods.values()), type_ignores=[])
    exec(compile(mod, "pcm_helpers", "exec"), {"np": np}, ns)
    gpkt = ns["_pcm_ramp_from_sample"](6000, 960, 48)
    loud = struct.pack("<96h", *([5951] * 96))
    resumed = ns["_pcm_fade_in"](loud, 48)
    last_g = struct.unpack_from("<h", gpkt, len(gpkt) - 2)[0]
    first_r = struct.unpack_from("<h", resumed, 0)[0]
    jmp = abs(first_r - last_g)
    check(jmp < 100, f"post-guard fade-in jump={jmp} < 100 (was 5951)")
    rc = subprocess.run([sys.executable, str(ROOT / "check_llm_only.py")], capture_output=True, text=True)
    check(rc.returncode == 0, f"check_llm_only.py passed: {rc.stdout.strip()}")
    print("ALL ROUND4 OFFLINE CHECKS PASSED")


if __name__ == "__main__":
    main()
