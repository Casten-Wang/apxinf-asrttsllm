#!/usr/bin/env python3
"""Targeted NX isolated-stack E2E A/B runner for P1 speculative-turn patch.

Standalone (Python stdlib only; calls the existing NX venv for probe/workers).

Variants (default main: A,B):
  A = PATCH0 base: app_base + gateway_session_orchestrator.patch +
      asr_worker_raw_pcm.patch, all experimental toggles OFF (clean copy)
  B = A + gateway_spec_turn.patch + env
      VAD_SPEC_TURN=1 VAD_SPEC_TURN_MIN_SILENCE=8 SPEC_PCM_MAX_BYTES=96000
      SPEC_MAX_CLAUSES=1 VAD_SPEC_ASR_FRAMES=2
  C (disabled by default; interaction-only / UNREACHABLE under P1) =
      B + env VAD_DYNAMIC_FINALIZE=1 VAD_DYNAMIC_GUARD_FRAMES=8
      (P1 launch occurs after dynamic finalize return => zero spec launches;
      requires --allow-c-interaction explicit acknowledgment)
  D (optional) = B + model-env combo:
      LLM APXINF_LLM_WARM_BUCKETS=1 (optional APXINF_GEMV_W8=16 via CLI),
      TTS APXINF_TTS_PREFILL_GRAPH_BUCKETS=2 (grid envs only via CLI and only
      if an explicit TTS all-4 incl. med PCM/SHA exactness check passes in-run;
      otherwise falls back to BUCKETS2-only before timing)

Safety:
  * Never touches production ports 8100-8104 or production app/processes.
  * Never reads/modifies the live isolated app (/home/wwxq/apxopt/nx_stack/app),
    /home/wwxq/apxopt/results/nx_system/final, or
    /home/wwxq/apxopt/results/nx_system/proposals.
  * Work is staged under a NEW directory:
      /home/wwxq/apxopt/results/nx_system/final_v2/runs/<UTC>/work/
  * --execute / --smoke-only require NX_SYSTEM_UNDER_LOCK=1 (nx_locked.sh).
  * Dry-run is the default (no service/GPU work, no NX writes).
  * Upload from the local workstation with --stage-remote (tar + scp); it
    copies the local clean app_base (default /tmp/nx_app_copy/app) and patches
    into the new NX work dir without ever reading the live app.

Typical usage (from local Mac, after the queued jobs finish):
  python3 /tmp/nx_e2e_p1/run_p1_ab.py --stage-remote \
      --patch-spec-turn /tmp/nx_e2e_p1/gateway_spec_turn.patch
  # then on NX inside nx_locked.sh (see RUN_P1.md):
  ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh 'cd <work>/bundle && \
    NX_SYSTEM_UNDER_LOCK=1 LLM_BIN=/home/wwxq/apxopt/libs/llm/apxinf-llm-server-r2f \
    APXINF_LLM_WARM_BUCKETS=1 APXINF_TTS_PREFILL_GRAPH_BUCKETS=2 \
    python3 run_p1_ab.py --execute --run-id <UTC>'"
"""
from __future__ import annotations

import argparse
import atexit
import csv
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Paths / constants (isolated NX only)
# ---------------------------------------------------------------------------
APXOPT = "/home/wwxq/apxopt"
RESULTS_DIR = f"{APXOPT}/results/nx_system"
DEFAULT_FINAL_DIR = f"{RESULTS_DIR}/final_v2"
HARNESS_DIR = f"{APXOPT}/nx_harness"
STACK_DIR = f"{HARNESS_DIR}/stack"
LIVE_APP = f"{APXOPT}/nx_stack/app"
PROPOSALS_DIR = f"{RESULTS_DIR}/proposals"
DEFAULT_NX_STACK_PY = (
    "/home/wwxq/Projects/users/wangchaofan/apxinf-voice/.venv/bin/python"
)
SYSMON_PATH = f"{APXOPT}/results/nx_asr/scripts/nx_sysmon.py"
MEM_LEDGER_PATH = f"{STACK_DIR}/mem_ledger.py"
E2E_WAV = f"{HARNESS_DIR}/data/e2e/input_zh_weather.wav"
ASR_WAV_2S = f"{HARNESS_DIR}/data/asr/wavs/w_2s.wav"
RUN_ID_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_.-]*$")

def valid_run_id(run_id: str) -> bool:
    s = str(run_id or "")
    if not s or s in (".", "..") or s.startswith("."):
        return False
    if "/" in s or "\\" in s:
        return False
    return bool(RUN_ID_RE.match(s))

FORBIDDEN_PORTS = {8100, 8101, 8102, 8103, 8104}
ISOLATED_PORTS = {
    "PORT_GATEWAY": 18400,
    "PORT_ASR": 18401,
    "PORT_LLM": 18402,
    "PORT_TTS_HTTP": 18403,
    "PORT_TTS": 18404,
}
FORBIDDEN_OUTPUT_PREFIXES = [
    f"{RESULTS_DIR}/final",
    f"{RESULTS_DIR}/proposals",
    f"{APXOPT}/nx_stack/app",
    f"{APXOPT}/nx_harness",
    "/home/wwxq/Projects/users/wangchaofan/apxinf-voice",
]

MALLOC_DEFAULTS = {
    "MALLOC_MMAP_THRESHOLD_": "131072",
    "MALLOC_TRIM_THRESHOLD_": "131072",
    "MALLOC_ARENA_MAX": "2",
}

GATEWAY_DEFAULTS = {
    "VAD_HANGOVER_FRAMES": "12",
    "CLAUSE_FIRST_MIN_CHARS": "3",
    "CLAUSE_FIRST_MAX_CHARS": "5",
    "CLAUSE_HARD_EXTRA": "8",
    "CLAUSE_AVOID_DANGLING": "1",
    "LLM_STOP_DURING_TTS": "1",
}

TTS_SERVER_DEFAULTS = {
    "APXINF_QWEN3TTS_STREAM_FRAMES": "1",
    "APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS": "1",
    "APXINF_TTS_PREFILL_GRAPH_BUCKETS": "1",
    "APXINF_QWEN3TTS_CODEC_BUCKETS": "4,16,48",
    "APXINF_QWEN3TTS_MAX_WINDOW": "16",
    "APXINF_QWEN3TTS_CODEC_GRAPHS": "3",
    "APXINF_QWEN3TTS_CODEC_SHARED_BUCKET": "48",
    "APXINF_QWEN3TTS_CODEC_OVERLAP": "0",
    "APXINF_QWEN3TTS_TIMING": "1",
}

CONFIG_KEYS = [
    "NX_STACK_PY",
    "LLM_BIN",
    "LLM_MODEL_DIR",
    "TTS_LIB_DIR",
    "TTS_MODEL_DIR",
    "TTS_VOICEPACK",
    "ASR_SO_DIR",
    "ASR_MODEL_DIR",
    "ASR_TOKENIZER_DIR",
    "SMART_TURN_ONNX",
    "PORT_GATEWAY",
    "PORT_ASR",
    "PORT_LLM",
    "PORT_TTS_HTTP",
    "PORT_TTS",
    "APXINF_MINICPM5_PREFILL_PLAN_CACHE",
    "APXINF_LLM_WARM_BUCKETS",
    "APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS",
    "APXINF_TTS_PREFILL_GRAPH_BUCKETS",
    "APXINF_QWEN3TTS_CODEC_BUCKETS",
    "APXINF_QWEN3TTS_MAX_WINDOW",
    "APXINF_QWEN3TTS_CODEC_GRAPHS",
    "APXINF_QWEN3TTS_CODEC_SHARED_BUCKET",
    "APXINF_QWEN3TTS_CODEC_OVERLAP",
    "APXINF_QWEN3TTS_CODEC_OVERLAP_HORIZON",
    "APXINF_QWEN3TTS_STREAM_FRAMES",
    "APXINF_QWEN3TTS_TIMING",
    "APXINF_QWEN3TTS_PREFILL_BUCKET",
    "APXINF_ASR_CONV1_FUSED",
    "APXINF_ASR_BF16_BIAS",
    "APXINF_QWEN3ASR_OPT",
]

# Experimental arm env vars are stripped from inherited env so every variant
# explicitly defines its toggles (prevents accidental leakage from caller).
ARM_ENV_KEYS = [
    "GW_TRACE",
    "ASR_RAW_PCM",
    "VAD_SPEC_TURN",
    "VAD_SPEC_TURN_MIN_SILENCE",
    "SPEC_PCM_MAX_BYTES",
    "SPEC_MAX_CLAUSES",
    "VAD_DYNAMIC_FINALIZE",
    "VAD_DYNAMIC_GUARD_FRAMES",
    "GW_CLAUSE_BEFORE_DELTA",
    "LLM_STOP_ONLY_FIRST",
    "GW_LLM_TEMPERATURE",
    "GW_LLM_TOP_K",
    "GW_LLM_TOP_P",
    "GW_LLM_REPETITION_PENALTY",
    "VAD_SPEC_ASR_FRAMES",
    "VAD_HANGOVER_FRAMES",
    "VAD_ONSET_FRAMES",
    "VAD_EARLY_TURN",
    "VAD_EARLY_TURN_P",
    "CLAUSE_FIRST_MIN_CHARS",
    "CLAUSE_FIRST_MAX_CHARS",
    "CLAUSE_HARD_EXTRA",
    "CLAUSE_AVOID_DANGLING",
    "LLM_STOP_DURING_TTS",
    "APXINF_QWEN3TTS_MAX_WINDOW",
    "APXINF_QWEN3TTS_STREAM_FRAMES",
    "APXINF_QWEN3TTS_CODEC_OVERLAP",
    "APXINF_QWEN3TTS_CODEC_OVERLAP_HORIZON",
    "APXINF_QWEN3TTS_PREFILL_BUCKET",
    "APXINF_LLM_OVERLAP_NEXT_FWD",
    "APXINF_LLM_PROFILE",
]

PROBE_METRICS = [
    "client_ttfa_ms",
    "ttfb_text_ms",
    "ttfb_llm_delta_ms",
    "ttfb_audio_ms",
    "ttfa_ms",
    "asr_wait_ms",
    "asr_ms",
    "llm_ttft_ms",
    "first_clause_ready_ms",
    "tts_first_ms",
    "max_gap_ms",
    "max_underrun_ms",
    "total_underrun_ms",
    "pcm_audio_ms",
    "playback_end_rel_ms",
    "t_final_rel",
    "turn_rtf",
    "turn_end_rel_est",
    "first_pcm_after_eos_ms",
    "llm_delta1_2_gap_ms",
    "llm_delta1_3_gap_ms",
    "clause_wait_after_delta1_ms",
]

KEY_DELTA_METRICS = [
    "client_ttfa_ms",
    "ttfb_text_ms",
    "ttfb_llm_delta_ms",
    "ttfb_audio_ms",
    "ttfa_ms",
    "asr_wait_ms",
    "asr_ms",
    "llm_ttft_ms",
    "first_clause_ready_ms",
    "tts_first_ms",
    "max_gap_ms",
    "max_underrun_ms",
    "total_underrun_ms",
    "playback_end_rel_ms",
    "t_final_rel",
    "turn_rtf",
    "replay_max_gap_ms",
    "replay_total_gaps_ms",
    "replay_n_gaps",
    "replay_n_gaps_ge_50",
    "min_arrival_margin_ms",
    "replay_play_end_ms",
]

SPEC_TURN_ENV_V2 = {
    "VAD_SPEC_TURN": "1",
    "VAD_SPEC_TURN_MIN_SILENCE": "8",
    "SPEC_PCM_MAX_BYTES": "96000",
    "SPEC_MAX_CLAUSES": "1",
    "VAD_SPEC_ASR_FRAMES": "2",
}

BUILTIN_VARIANTS: Dict[str, Dict[str, Any]] = {
    "A": {
        "id": "A",
        "patches": ["base"],
        "env": {},
        "llm_env": {},
        "tts_env": {},
        "desc": (
            "PATCH0 base: app_base + gateway_session_orchestrator.patch + "
            "asr_worker_raw_pcm.patch; all toggles OFF"
        ),
    },
    "B": {
        "id": "B",
        "patches": ["base", "spec_turn"],
        "env": dict(SPEC_TURN_ENV_V2),
        "llm_env": {},
        "tts_env": {},
        "desc": (
            "A + gateway_spec_turn.patch + VAD_SPEC_TURN=1 "
            "VAD_SPEC_TURN_MIN_SILENCE=8 SPEC_PCM_MAX_BYTES=96000 SPEC_MAX_CLAUSES=1"
        ),
    },
    "C": {
        "id": "C",
        "patches": ["base", "spec_turn"],
        "env": dict(
            SPEC_TURN_ENV_V2,
            VAD_DYNAMIC_FINALIZE="1",
            VAD_DYNAMIC_GUARD_FRAMES="8",
        ),
        "llm_env": {},
        "tts_env": {},
        "disabled_by_default": True,
        "needs_ack": "--allow-c-interaction",
        "interaction_only": True,
        "unreachable_under_p1": True,
        "desc": (
            "INTERACTION-ONLY / UNREACHABLE under P1: B + VAD_DYNAMIC_FINALIZE=1 "
            "VAD_DYNAMIC_GUARD_FRAMES=8 (dynamic finalize expects ==1; P1 launch "
            "happens after dynamic return => zero spec launches; requires "
            "--allow-c-interaction explicit ack; NOT a main arm)"
        ),
    },
    "D": {
        "id": "D",
        "patches": ["base", "spec_turn"],
        "env": dict(SPEC_TURN_ENV_V2),
        # Optional model-env combo on top of B. Only verified names are
        # seeded here. Grid overrides (APXINF_TTS_I8_GRID /
        # APXINF_TTS_BF16_GRID) are never hardcoded: pass them explicitly via
        # --variant-tts-env and the runner will require an in-run all-4
        # (short/med/long/xlong incl. med) PCM/SHA exactness check before
        # timing, falling back to BUCKETS2-only if it fails.
        "llm_env": {
            "APXINF_LLM_WARM_BUCKETS": "1",
        },
        "tts_env": {
            "APXINF_TTS_PREFILL_GRAPH_BUCKETS": "2",
        },
        "desc": (
            "B + model-env combo (LLM APXINF_LLM_WARM_BUCKETS=1; "
            "TTS APXINF_TTS_PREFILL_GRAPH_BUCKETS=2; optional "
            "APXINF_GEMV_W8=16 and TTS grid envs via CLI only, grids gated "
            "by in-run all-4 incl. med exactness check)"
        ),
    },
    "E": {
        "id": "E",
        "patches": ["base", "spec_turn", "text_endpoint"],
        "env": dict(SPEC_TURN_ENV_V2, VAD_TEXT_ENDPOINT="1"),
        "llm_env": {},
        "tts_env": {},
        "desc": (
            "B + gateway_text_endpoint.patch (env-gated VAD_TEXT_ENDPOINT=1: "
            "question fast 192ms / request & neutral 768ms / open 1280ms, waits for "
            "provisional ASR before fixed-hangover cut)"
        ),
    },
}
DEFAULT_VARIANTS = "A,B"

# Runtime-resolved input paths (set by resolve_input_paths / main; local
# dry-run can point at local copies without touching NX paths).
_PROBE_PATH = None
_SYSMON_PATH = None
_MEM_LEDGER_PATH = None

# ---------------------------------------------------------------------------
# Logging / small helpers
# ---------------------------------------------------------------------------
_LOG_PATH: Optional[str] = None


def emit(msg: str = "") -> None:
    text = str(msg)
    print(text, flush=True)
    if _LOG_PATH:
        try:
            with open(_LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(text + "\n")
        except Exception:
            pass


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def md5_file(path: str) -> Optional[str]:
    try:
        h = hashlib.md5()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def sha256_file(path: str) -> Optional[str]:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def manifest_sha(root: str) -> Optional[str]:
    try:
        h = hashlib.sha256()
        entries: List[Tuple[str, str]] = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(
                d for d in dirnames if d not in ("__pycache__", ".git")
            )
            for fn in sorted(filenames):
                if fn.endswith(".pyc") or fn.endswith(".pyo"):
                    continue
                fp = os.path.join(dirpath, fn)
                if not os.path.isfile(fp):
                    continue
                rel = os.path.relpath(fp, root)
                entries.append((rel, md5_file(fp) or ""))
        for rel, digest in sorted(entries):
            h.update(f"{rel}\t{digest}\n".encode("utf-8"))
        return h.hexdigest()
    except Exception:
        return None


def file_hashes(root: str, subdirs: Optional[List[str]] = None) -> Dict[str, str]:
    out: Dict[str, str] = {}
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(
                d for d in dirnames if d not in ("__pycache__", ".git")
            )
            for fn in sorted(filenames):
                if fn.endswith((".pyc", ".pyo")):
                    continue
                fp = os.path.join(dirpath, fn)
                if not os.path.isfile(fp):
                    continue
                rel = os.path.relpath(fp, root)
                if subdirs:
                    top = rel.split(os.sep)[0]
                    if top not in subdirs:
                        continue
                out[rel] = md5_file(fp) or ""
    except Exception:
        pass
    return out


def read_json(path: str) -> Optional[Any]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def write_json(path: str, obj: Any) -> None:
    out_dir = os.path.dirname(os.path.abspath(path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_text_tail(path: str, max_lines: int = 40) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        return "".join(lines[-max_lines:])
    except Exception:
        return ""


def run_capture(
    cmd: List[str],
    env: Optional[Dict[str, str]] = None,
    cwd: Optional[str] = None,
    timeout: float = 120.0,
    input_text: Optional[str] = None,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    try:
        r = subprocess.run(
            cmd,
            env=env,
            cwd=cwd,
            input=input_text,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
        return {
            "cmd": cmd,
            "rc": r.returncode,
            "stdout": r.stdout or "",
            "stderr": r.stderr or "",
            "elapsed_s": round(time.perf_counter() - t0, 3),
            "timed_out": False,
        }
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        err = exc.stderr if isinstance(exc.stderr, str) else ""
        return {
            "cmd": cmd,
            "rc": -9,
            "stdout": out or "",
            "stderr": (err or "") + f"\n[run_p1_ab] timeout after {timeout}s",
            "elapsed_s": round(time.perf_counter() - t0, 3),
            "timed_out": True,
        }
    except Exception as exc:
        return {
            "cmd": cmd,
            "rc": -1,
            "stdout": "",
            "stderr": f"{type(exc).__name__}: {exc}",
            "elapsed_s": round(time.perf_counter() - t0, 3),
            "timed_out": False,
        }


def pcts(vals: List[float]) -> Dict[str, Any]:
    if not vals:
        return {}
    s = sorted(float(v) for v in vals)
    n = len(s)
    p90 = s[min(n - 1, int(round(0.9 * (n - 1))))]
    out = {
        "min": round(s[0], 1),
        "p50": round(statistics.median(s), 1),
        "p90": round(p90, 1),
        "max": round(s[-1], 1),
        "mean": round(sum(s) / n, 1),
        "n": n,
    }
    # No p99 on small n: p99 is only inferential at n >= 200 (plan v2).
    if n >= 200:
        out["p99"] = round(s[min(n - 1, int(round(0.99 * (n - 1))))], 1)
    else:
        out["p99_note"] = "not reported: n<200 (p90+max only)"
    return out


def paired_stats(diffs: List[float]) -> Dict[str, Any]:
    if not diffs:
        return {}
    s = sorted(float(d) for d in diffs)
    n = len(s)
    return {
        "diffs": [round(x, 1) for x in diffs],
        "n": n,
        "median": round(statistics.median(s), 1),
        "mean": round(sum(s) / n, 1),
        "min": round(s[0], 1),
        "max": round(s[-1], 1),
        "p50": round(statistics.median(s), 1),
        "p90": round(s[min(n - 1, int(round(0.9 * (n - 1))))], 1),
        "wins_arm": sum(1 for x in diffs if x < 0),  # lower-is-better metrics
        "losses_arm": sum(1 for x in diffs if x > 0),
        "ties": sum(1 for x in diffs if x == 0),
    }


def parse_kv_env_arg(values: Optional[List[str]]) -> Dict[str, str]:
    """Parse repeatable --extra-llm-env/--extra-tts-env args.

    Accepts:
      K=V
      K=V,K2=V2
      K=V;K2=V2
      '{"K": "V"}'
    """
    out: Dict[str, str] = {}
    for raw in values or []:
        s = str(raw).strip()
        if not s:
            continue
        if s.startswith("{"):
            obj = json.loads(s)
            if not isinstance(obj, dict):
                raise ValueError(f"JSON env arg must be object: {s!r}")
            for k, v in obj.items():
                out[str(k)] = str(v)
            continue
        for tok in re.split(r"[,;]+", s):
            tok = tok.strip()
            if not tok:
                continue
            if "=" not in tok:
                raise ValueError(
                    f"env arg must be K=V (or JSON object): {tok!r}"
                )
            k, v = tok.split("=", 1)
            out[k.strip()] = v.strip()
    return out


# ---------------------------------------------------------------------------
# Path / port safety helpers
# ---------------------------------------------------------------------------
def norm_abs(path: str) -> str:
    return os.path.abspath(os.path.expanduser(str(path)))


def is_under(path: str, prefix: str) -> bool:
    p = os.path.normpath(norm_abs(path))
    q = os.path.normpath(norm_abs(prefix))
    return p == q or p.startswith(q + os.sep)


def validate_output_path(path: str, what: str = "output path") -> Optional[str]:
    p = norm_abs(path)
    if not p.startswith(APXOPT + "/"):
        return f"{what} must be under {APXOPT}/ (got {p})"
    for bad in FORBIDDEN_OUTPUT_PREFIXES:
        if is_under(p, bad):
            return f"{what} refuses forbidden path prefix {bad}: {p}"
    return None


def validate_final_dir(final_dir: str) -> Optional[str]:
    err = validate_output_path(final_dir, "final-dir")
    if err:
        return err
    p = norm_abs(final_dir)
    if not (p == DEFAULT_FINAL_DIR or is_under(p, DEFAULT_FINAL_DIR)):
        return (
            f"final-dir must be {DEFAULT_FINAL_DIR} (or a subdir of it), "
            f"got {p}"
        )
    return None


def is_port_free(port: int, host: str = "127.0.0.1") -> bool:
    if port in FORBIDDEN_PORTS:
        return False
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, int(port)))
        return True
    except OSError:
        return False
    finally:
        s.close()


def is_port_strict_free(port: int, host: str = "127.0.0.1") -> bool:
    """Bind WITHOUT SO_REUSEADDR, matching start_stack.sh preflight (detects TIME_WAIT)."""
    if port in FORBIDDEN_PORTS:
        return False
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((host, int(port)))
        return True
    except OSError:
        return False
    finally:
        s.close()


def wait_ports_strict_free(
    ports, timeout: float = 90.0, host: str = "127.0.0.1"
) -> Dict[str, Any]:
    """Wait until all ports bind without SO_REUSEADDR (TIME_WAIT drain)."""
    plist = [int(p) for p in ports]
    t0 = time.perf_counter()
    deadline = t0 + max(0.0, float(timeout))
    while True:
        busy = [p for p in plist if not is_port_strict_free(p, host)]
        if not busy:
            break
        if time.perf_counter() >= deadline:
            break
        time.sleep(0.2)
    elapsed = round(time.perf_counter() - t0, 2)
    busy = [p for p in plist if not is_port_strict_free(p, host)]
    return {"ok": not busy, "busy": busy, "elapsed_s": elapsed}


def port_connectable(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    if port in FORBIDDEN_PORTS:
        return False
    try:
        s = socket.create_connection((host, int(port)), timeout=timeout)
        s.close()
        return True
    except Exception:
        return False


def listening_ports_proc() -> Optional[set]:
    """Return local listening TCP ports from /proc/net/tcp{,6} if available."""
    ports = set()
    found_file = False
    for path in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                found_file = True
                next(fh, None)
                for ln in fh:
                    parts = ln.split()
                    if len(parts) < 4:
                        continue
                    if parts[3] != "0A":  # LISTEN
                        continue
                    local = parts[1]
                    try:
                        port_hex = local.rsplit(":", 1)[1]
                        ports.add(int(port_hex, 16))
                    except Exception:
                        continue
        except Exception:
            continue
    return ports if found_file else None


def production_detected() -> Dict[str, Any]:
    """Read-only check for the production voice stack (never touches it)."""
    reasons: List[str] = []
    lp = listening_ports_proc()
    if lp:
        hit = sorted(p for p in lp if p in FORBIDDEN_PORTS)
        if hit:
            reasons.append(f"production ports listening: {hit}")
    else:
        for p in sorted(FORBIDDEN_PORTS):
            if port_connectable(p, timeout=0.2):
                reasons.append(f"production port connectable: {p}")
    prod_patterns = [
        r"/home/wwxq/Projects/users/wangchaofan/apxinf-voice/gateway/app\.py",
        r"/home/wwxq/Projects/users/wangchaofan/apxinf-voice/workers/",
        r"/home/wwxq/Projects/users/wangchaofan/apxinf-voice/python/",
        r"\bRT_PORT=810[0-4]\b",
        r"--port\s+810[0-4]\b",
    ]
    try:
        me = os.getpid()
        for ent in os.listdir("/proc"):
            if not ent.isdigit():
                continue
            pid = int(ent)
            if pid == me:
                continue
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as fh:
                    cmd = fh.read().replace(b"\x00", b" ").decode(
                        "utf-8", errors="replace"
                    )
            except Exception:
                continue
            if not cmd:
                continue
            for pat in prod_patterns:
                if re.search(pat, cmd):
                    reasons.append(f"production-like process pid={pid}: {cmd[:160]}")
                    break
    except Exception:
        pass
    return {"detected": bool(reasons), "reasons": reasons[:10]}


def read_meminfo() -> Dict[str, int]:
    keys = {
        "MemTotal": "mem_total_kb",
        "MemFree": "mem_free_kb",
        "MemAvailable": "mem_avail_kb",
        "Cached": "cached_kb",
        "SwapTotal": "swap_total_kb",
        "SwapFree": "swap_free_kb",
    }
    out: Dict[str, int] = {}
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) >= 2:
                    k = parts[0].rstrip(":")
                    if k in keys:
                        try:
                            out[keys[k]] = int(parts[1])
                        except Exception:
                            pass
    except Exception:
        pass
    if "swap_total_kb" in out and "swap_free_kb" in out:
        out["swap_used_kb"] = out["swap_total_kb"] - out["swap_free_kb"]
    return out


EXPERIMENTAL_ENV_PATTERNS = (
    re.compile(r"^APXINF_TTS_.*_GRID$"),
    re.compile(r"^APXINF_GEMV_"),
    re.compile(r"^APXINF_TTS_GRID"),
    re.compile(r"^APXINF_LLM_(OVERLAP_NEXT_FWD|PROFILE)$"),
)

def strip_arm_env(env: Dict[str, str]) -> Dict[str, str]:
    e = dict(env)
    for k in ARM_ENV_KEYS:
        e.pop(k, None)
    for k in list(e.keys()):
        if any(p.match(str(k)) for p in EXPERIMENTAL_ENV_PATTERNS):
            e.pop(k, None)
    return e


# ---------------------------------------------------------------------------
# Config resolution (reuses harness config.env semantics)
# ---------------------------------------------------------------------------
def resolve_config(raw_env: Dict[str, str]) -> Dict[str, Any]:
    env = dict(raw_env)
    env.setdefault("NX_STACK_PY", DEFAULT_NX_STACK_PY)
    cfg_path = os.path.join(STACK_DIR, "config.env")
    cfg: Dict[str, Any] = {}
    if os.path.isfile(cfg_path):
        dump_code = (
            "import json, os\n"
            "keys = json.loads(os.environ['_NX_CFG_KEYS'])\n"
            "print(json.dumps({k: os.environ.get(k, '') for k in keys}, ensure_ascii=False))\n"
        )
        env["_NX_CFG_FILE"] = cfg_path
        env["_NX_CFG_DUMP_PY"] = sys.executable
        env["_NX_CFG_KEYS"] = json.dumps(CONFIG_KEYS)
        bash_script = 'source "$_NX_CFG_FILE"\nexec "$_NX_CFG_DUMP_PY" -\n'
        try:
            r = subprocess.run(
                ["bash", "-c", bash_script],
                input=dump_code,
                text=True,
                capture_output=True,
                env=env,
                timeout=20,
            )
            if r.returncode == 0:
                for line in reversed(r.stdout.splitlines()):
                    line = line.strip()
                    if line.startswith("{"):
                        try:
                            cfg = json.loads(line)
                            break
                        except Exception:
                            pass
        except Exception:
            cfg = {}
    if not cfg:
        # Local dry-run / missing config.env: simulate harness defaults.
        cfg = {k: "" for k in CONFIG_KEYS}
        for k, d in ISOLATED_PORTS.items():
            cfg[k] = str(env.get(k, d))
        cfg["NX_STACK_PY"] = env.get("NX_STACK_PY", DEFAULT_NX_STACK_PY)
        cfg["LLM_BIN"] = env.get("LLM_BIN", "")
        cfg["TTS_LIB_DIR"] = env.get("TTS_LIB_DIR", f"{APXOPT}/libs/tts")
        cfg["ASR_SO_DIR"] = env.get("ASR_SO_DIR", f"{APXOPT}/libs/asr")
        cfg["LLM_MODEL_DIR"] = env.get("LLM_MODEL_DIR", "/home/wwxq/models/MiniCPM5-2B-int8")
        cfg["TTS_MODEL_DIR"] = env.get(
            "TTS_MODEL_DIR", "/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8"
        )
        cfg["TTS_VOICEPACK"] = env.get("TTS_VOICEPACK", "/home/wwxq/.nx16g/vp_17")
        cfg["ASR_MODEL_DIR"] = env.get("ASR_MODEL_DIR", "")
        cfg["ASR_TOKENIZER_DIR"] = env.get("ASR_TOKENIZER_DIR", "")
        cfg["SMART_TURN_ONNX"] = env.get("SMART_TURN_ONNX", "")
    for k in CONFIG_KEYS:
        cfg.setdefault(k, "")
    if not cfg.get("LLM_BIN"):
        candidates = [
            f"{APXOPT}/libs/llm/apxinf-llm-server-r2f",
            f"{APXOPT}/libs/llm/apxinf-llm-server",
            f"{APXOPT}/libs/llm/apxinf-llm-server-r2e",
        ]
        resolved = candidates[0]
        for cand in candidates:
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                resolved = cand
                break
        cfg["LLM_BIN"] = resolved
    cfg["NX_STACK_PY"] = (
        cfg.get("NX_STACK_PY") or env.get("NX_STACK_PY") or DEFAULT_NX_STACK_PY
    )
    for key, default_port in ISOLATED_PORTS.items():
        val = cfg.get(key)
        try:
            port = int(val) if str(val).strip() else default_port
        except Exception:
            raise RuntimeError(f"invalid port config {key}={val!r}")
        if port in FORBIDDEN_PORTS:
            raise RuntimeError(f"refusing production port {port} for {key}")
        if port != default_port:
            raise RuntimeError(
                f"refusing non-isolated port {key}={port}; required isolated "
                f"mapping {ISOLATED_PORTS}"
            )
        cfg[key] = str(port)
    port_values = [int(cfg[k]) for k in ISOLATED_PORTS]
    if len(set(port_values)) != len(port_values):
        raise RuntimeError(f"port collision in resolved config: {port_values}")
    for k, d in MALLOC_DEFAULTS.items():
        if not cfg.get(k):
            cfg[k] = env.get(k) or d
    for k, d in GATEWAY_DEFAULTS.items():
        if not cfg.get(k):
            cfg[k] = env.get(k) or d
    for k, d in TTS_SERVER_DEFAULTS.items():
        if not cfg.get(k):
            cfg[k] = d
    return cfg


def cli_env_overrides(args: argparse.Namespace) -> Dict[str, str]:
    m: Dict[str, str] = {}
    mapping = [
        ("llm_bin", "LLM_BIN"),
        ("tts_lib_dir", "TTS_LIB_DIR"),
        ("asr_so_dir", "ASR_SO_DIR"),
        ("llm_model_dir", "LLM_MODEL_DIR"),
        ("tts_model_dir", "TTS_MODEL_DIR"),
        ("tts_voicepack", "TTS_VOICEPACK"),
        ("smart_turn_onnx", "SMART_TURN_ONNX"),
        ("nx_stack_py", "NX_STACK_PY"),
    ]
    for attr, key in mapping:
        val = getattr(args, attr, None)
        if val:
            m[key] = str(val)
    return m


# ---------------------------------------------------------------------------
# Variants / sampling plans
# ---------------------------------------------------------------------------
def resolve_variants(
    variants_arg: str,
    variant_env_args: Optional[List[str]] = None,
    variant_patches_args: Optional[List[str]] = None,
    variant_llm_env_args: Optional[List[str]] = None,
    variant_tts_env_args: Optional[List[str]] = None,
    allow_c_interaction: bool = False,
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    raw = (variants_arg or DEFAULT_VARIANTS).strip()
    if raw in ("", "default"):
        raw = DEFAULT_VARIANTS
    ids: List[str] = []
    for tok in raw.split(","):
        t = tok.strip().upper()
        if t and t not in ids:
            ids.append(t)
    if not ids:
        return [], "no variants selected"
    if "A" not in ids:
        return [], "variant A (PATCH0 baseline) is required for paired deltas"
    if "C" in ids and not allow_c_interaction:
        return [], (
            "variant C is interaction-only / UNREACHABLE under P1 "
            "(VAD_DYNAMIC_FINALIZE=1 returns before P1 launch => zero spec "
            "launches); disabled by default, pass --allow-c-interaction to "
            "explicitly acknowledge; main arms are A,B"
        )
    variants: List[Dict[str, Any]] = []
    for vid in ids:
        if vid not in BUILTIN_VARIANTS:
            return [], (
                f"unknown variant {vid!r}; known: "
                + ",".join(sorted(BUILTIN_VARIANTS))
            )
        base = json.loads(json.dumps(BUILTIN_VARIANTS[vid]))
        variants.append(base)
    by_id = {v["id"]: v for v in variants}

    def _expand_sel(sel: str) -> List[str]:
        out: List[str] = []
        for part in re.split(r"[/+,]", sel.strip().upper()):
            if part:
                out.append(part)
        return out

    # --variant-env 'B:FOO=1,bar=2' / 'A/B:LLM_STOP_DURING_TTS=0'
    for opt_name, raw_list, field in (
        ("--variant-env", variant_env_args, "env"),
        ("--variant-llm-env", variant_llm_env_args, "llm_env"),
        ("--variant-tts-env", variant_tts_env_args, "tts_env"),
    ):
        for raw_env in raw_list or []:
            s = raw_env.strip()
            if not s:
                continue
            if ":" not in s:
                return [], f"{opt_name} must be ID:KEY=VAL[,KEY=VAL]: {s!r}"
            vid_sel, rest = s.split(":", 1)
            sel_ids = _expand_sel(vid_sel)
            if not sel_ids:
                return [], f"{opt_name} empty variant selector: {s!r}"
            for vid in sel_ids:
                if vid not in by_id:
                    return [], f"{opt_name} references unselected/unknown variant {vid!r}"
            try:
                envd = parse_kv_env_arg([rest])
            except Exception as exc:
                return [], f"{opt_name} parse error: {exc}"
            for vid in sel_ids:
                by_id[vid].setdefault(field, {}).update(envd)
    # --variant-patches 'D:base,spec_turn' / 'A/B:base'
    for raw_p in variant_patches_args or []:
        s = raw_p.strip()
        if not s:
            continue
        if ":" not in s:
            return [], f"--variant-patches must be ID:PATCH[,PATCH]: {s!r}"
        vid_sel, rest = s.split(":", 1)
        sel_ids = _expand_sel(vid_sel)
        if not sel_ids:
            return [], f"--variant-patches empty variant selector: {s!r}"
        pl = [x.strip() for x in rest.split(",") if x.strip()]
        if not pl:
            return [], f"--variant-patches empty patch list for {vid_sel}"
        for vid in sel_ids:
            if vid not in by_id:
                return [], f"--variant-patches references unselected/unknown variant {vid!r}"
            by_id[vid]["patches"] = pl
    # Recompute desc from final env for clarity.
    for v in variants:
        extra = {k: vv for k, vv in v.items() if k not in ("id", "desc")}
        v["effective_overrides"] = extra
    return variants, None


def build_sampling_plans(args: argparse.Namespace) -> List[Dict[str, Any]]:
    if args.llm_temperature is not None:
        val = str(args.llm_temperature).strip()
        label = "temp" + val.replace("-", "m").replace(".", "p")
        return [{"id": label, "env": {"GW_LLM_TEMPERATURE": val}}]
    mode = args.sampling
    plans: List[Dict[str, Any]] = []
    if mode in ("both", "default"):
        plans.append({"id": "default", "env": {}})
    if mode in ("both", "greedy"):
        plans.append({"id": "greedy", "env": {"GW_LLM_TEMPERATURE": "0"}})
    return plans


# ---------------------------------------------------------------------------
# Patch application / staged variant apps
# ---------------------------------------------------------------------------
def apply_patch_to_dir(patch_path: str, dst_dir: str, dry_run: bool = False) -> Dict[str, Any]:
    try:
        with open(patch_path, "r", encoding="utf-8") as fh:
            patch_text = fh.read()
    except Exception as exc:
        return {
            "patch": patch_path,
            "rc": -1,
            "ok": False,
            "stdout": "",
            "stderr": f"cannot read patch: {exc}",
        }
    cmd = ["patch", "-p1", "--batch"]
    if dry_run:
        cmd.append("--dry-run")
    else:
        cmd.extend(["--forward", "--no-backup-if-mismatch"])
    cmd.extend(["-d", dst_dir])
    r = run_capture(cmd, input_text=patch_text, timeout=60.0)
    return {
        "patch": patch_path,
        "patch_sha256": sha256_file(patch_path),
        "rc": r["rc"],
        "ok": r["rc"] == 0,
        "stdout": (r["stdout"] or "").strip(),
        "stderr": (r["stderr"] or "").strip(),
    }


def patch_targets(patch_path: str) -> List[str]:
    out: List[str] = []
    try:
        with open(patch_path, "r", encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                if ln.startswith("+++ "):
                    p = ln[4:].strip().split("\t")[0]
                    if p.startswith("b/"):
                        p = p[2:]
                    out.append(p)
    except Exception:
        pass
    return sorted(set(out))


def py_compile_targets(py_exe: str, app_dir: str, targets: List[str]) -> Dict[str, Any]:
    files: List[str] = []
    seen = set()
    for t in targets:
        fp = os.path.join(app_dir, t)
        if fp not in seen and os.path.isfile(fp):
            files.append(fp)
            seen.add(fp)
    # Always syntax-check gateway orchestrator/app and worker entrypoints.
    for rel in (
        "gateway/session_orchestrator.py",
        "gateway/app.py",
        "gateway/turn_detector.py",
        "gateway/clause_splitter.py",
        "workers/asr_worker.py",
        "workers/qwen3_tts_server.py",
    ):
        fp = os.path.join(app_dir, rel)
        if fp not in seen and os.path.isfile(fp):
            files.append(fp)
            seen.add(fp)
    if not files:
        return {"rc": -1, "ok": False, "stderr": "no py files found to compile", "files": []}
    r = run_capture([py_exe, "-m", "py_compile"] + files, timeout=60.0)
    return {
        "rc": r["rc"],
        "ok": r["rc"] == 0,
        "files": files,
        "stderr": (r["stderr"] or r["stdout"] or "").strip()[:1000],
        "elapsed_s": r["elapsed_s"],
    }


def prepare_variant_apps(
    work_dir: str,
    base_app_src: str,
    patches: Dict[str, str],
    variants: List[Dict[str, Any]],
    py_exe: str,
) -> Dict[str, Any]:
    """Create work/apps/app_<V> from a clean app_base copy + variant patches."""
    apps_root = os.path.join(work_dir, "apps")
    os.makedirs(apps_root, exist_ok=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")
    out: Dict[str, Any] = {"apps_root": apps_root, "variants": {}}
    for v in variants:
        vid = v["id"]
        dst = os.path.join(apps_root, f"app_{vid}")
        if os.path.exists(dst):
            shutil.rmtree(dst)
        shutil.copytree(base_app_src, dst, symlinks=True, ignore=ignore)
        apps: List[Dict[str, Any]] = []
        target_files: List[str] = []
        ok = True
        for pname in v["patches"]:
            if pname == "base":
                seq = [
                    ("gateway_session_orchestrator", patches.get("gateway")),
                    ("asr_worker_raw_pcm", patches.get("asr")),
                ]
            elif pname == "spec_turn":
                seq = [("gateway_spec_turn", patches.get("spec_turn"))]
            else:
                seq = [(pname, patches.get(pname))]
            for label, pth in seq:
                if not pth or not os.path.isfile(pth):
                    apps.append(
                        {
                            "name": label,
                            "patch": pth,
                            "ok": False,
                            "rc": -1,
                            "stderr": "patch file missing",
                        }
                    )
                    ok = False
                    continue
                target_files.extend(patch_targets(pth))
                res = apply_patch_to_dir(pth, dst)
                res["name"] = label
                apps.append(res)
                if not res["ok"]:
                    ok = False
        comp = py_compile_targets(py_exe, dst, target_files)
        out["variants"][vid] = {
            "id": vid,
            "path": dst,
            "patches": apps,
            "patch_ok": ok,
            "py_compile": comp,
            "ok": bool(ok and comp.get("ok")),
            "hashes": file_hashes(dst),
            "manifest_sha": manifest_sha(dst),
            "env": dict(v.get("env") or {}),
            "llm_env": dict(v.get("llm_env") or {}),
            "tts_env": dict(v.get("tts_env") or {}),
        }
        if not out["variants"][vid]["ok"]:
            out["ok"] = False
            out.setdefault("errors", []).append(
                f"staging failed for variant {vid}: "
                f"patch_ok={ok} compile={comp.get('rc')} {comp.get('stderr')}"
            )
    # File differences relative to variant A (which files change per variant)
    a_hashes = out["variants"].get("A", {}).get("hashes") or {}
    for vid, info in out["variants"].items():
        h = info.get("hashes") or {}
        diff_files = sorted(
            set(h.keys()).union(a_hashes.keys())
            - {k for k in set(h.keys()).intersection(a_hashes.keys()) if h[k] == a_hashes[k]}
        )
        info["diff_vs_A"] = diff_files
    out["ok"] = all(v.get("ok") for v in out["variants"].values())
    return out


# ---------------------------------------------------------------------------
# Log parsers
# ---------------------------------------------------------------------------
_TTFA_RE = re.compile(
    r"\[gw\]\s+ttfa=(?P<ttfa>-?[0-9.]+).*?"
    r"asr_wait=(?P<asr_wait>-?[0-9.]+).*?"
    r"asr_ms=(?P<asr_ms>-?[0-9.]+).*?"
    r"llm_ttft=(?P<llm_ttft>-?[0-9.]+).*?"
    r"first_clause_ready=(?P<first_clause_ready>-?[0-9.]+).*?"
    r"tts_first=(?P<tts_first>-?[0-9.]+)"
    r"(?:.*?clause=(?P<clause>.*))?$"
)
_ASR_SPEC_RE = re.compile(
    r"\[gw\]\s+asr\s+spec=(?P<spec>\w+)\s+wait=(?P<wait>[0-9.]+)ms\s+used=(?P<used>\w+)"
)
_KV_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_.-]*)=([^\s]+)")

_ADOPT_WASTE_KEYWORDS = {
    "adopt": r"adopt",
    "waste": r"waste",
    "drop": r"\b(?:drop|dropped)\b",
    "discard": r"discard",
    "discarded": r"discard",
    "fallback": r"fallback",
    "stale": r"stale",
    "premature": r"premature",
    "spec_ready": r"spec_ready",
    "spec_used": r"spec_used",
    "used_spec": r"used_spec",
    "spec_hit": r"spec_hit|spec-hit",
    "spec_miss": r"spec_miss|spec-miss",
    "dynamic": r"dynamic",
    "reuse": r"\breuse",
}


def parse_gateway_log(text: str) -> Dict[str, Any]:
    lines = text.splitlines()
    trace = [ln for ln in lines if "[gw-trace]" in ln]
    gw_lines = [ln for ln in lines if "[gw]" in ln]
    err = [
        ln
        for ln in lines
        if re.search(
            r"\bERROR\b|Traceback \(most recent call last\)|Unhandled exception",
            ln,
        )
    ]
    ttfa_rows: List[Dict[str, Any]] = []
    asr_spec_rows: List[Dict[str, Any]] = []
    turn_end_lines: List[str] = []
    adopt_lines: List[str] = []
    waste_lines: List[str] = []
    fallback_lines: List[str] = []
    kw_counts: Dict[str, int] = {}
    kv_counts: Dict[str, Dict[str, int]] = {}
    samples: List[str] = []

    for ln in lines:
        is_gw = "[gw]" in ln or "[gw-trace]" in ln
        if not is_gw:
            continue
        m = _TTFA_RE.search(ln)
        if m:
            d = m.groupdict()
            rec = {}
            for k in ("ttfa", "asr_wait", "asr_ms", "llm_ttft", "first_clause_ready", "tts_first"):
                try:
                    rec[k] = float(d[k])
                except Exception:
                    rec[k] = None
            rec["clause"] = (d.get("clause") or "").strip()
            ttfa_rows.append(rec)
        m2 = _ASR_SPEC_RE.search(ln)
        if m2:
            d = m2.groupdict()
            asr_spec_rows.append(
                {
                    "spec": str(d.get("spec")),
                    "wait_ms": float(d.get("wait") or 0.0),
                    "used": str(d.get("used")),
                }
            )
        if "[gw] turn_end" in ln:
            turn_end_lines.append(ln)
        low = ln.lower()
        matched_kw = False
        for kw, pat in _ADOPT_WASTE_KEYWORDS.items():
            if re.search(pat, low):
                kw_counts[kw] = kw_counts.get(kw, 0) + 1
                matched_kw = True
        if matched_kw:
            # speculative-turn related lines are the interesting ones
            if "spec" in low or "adopt" in low or "waste" in low or "turn_end" in low or "ttfa=" in low or "asr" in low:
                if len(samples) < 30:
                    samples.append(ln[:300])
            if re.search(r"adopt", low):
                adopt_lines.append(ln[:300])
            if re.search(r"waste|drop|discard|stale|premature|spec_miss|spec-miss", low):
                waste_lines.append(ln[:300])
            if "fallback" in low:
                fallback_lines.append(ln[:300])
        for k, v in _KV_RE.findall(ln):
            kl = k.lower()
            if any(s in kl for s in ("spec", "adopt", "waste", "dynamic", "stale", "drop", "fallback")):
                per = kv_counts.setdefault(k, {})
                per[v] = per.get(v, 0) + 1

    ttfa_vals = [r["ttfa"] for r in ttfa_rows if isinstance(r.get("ttfa"), (int, float))]
    return {
        "lines": len(lines),
        "gw_lines": len(gw_lines),
        "trace_lines": len(trace),
        "trace_sample": trace[:20],
        "error_lines": len(err),
        "error_sample": [x[:240] for x in err[:5]],
        "ttfa_count": len(ttfa_rows),
        "ttfa_rows": ttfa_rows,
        "ttfa_stats": pcts(ttfa_vals),
        "asr_spec_rows": asr_spec_rows,
        "asr_spec_count": len(asr_spec_rows),
        "asr_spec_true": sum(1 for r in asr_spec_rows if r["spec"].lower() == "true"),
        "asr_spec_used_true": sum(1 for r in asr_spec_rows if r["used"].lower() == "true"),
        "turn_end_count": len(turn_end_lines),
        "turn_end_samples": turn_end_lines[:10],
        "adopt_waste": {
            "counts": kw_counts,
            "kv_counts": kv_counts,
            "adopt_lines_count": len(adopt_lines),
            "waste_lines_count": len(waste_lines),
            "fallback_lines_count": len(fallback_lines),
            "samples": samples,
            "adopt_samples": adopt_lines[:10],
            "waste_samples": waste_lines[:10],
        },
    }


def parse_tts_log(text: str) -> Dict[str, Any]:
    lines = text.splitlines()
    no_eos = [ln for ln in lines if "no eos" in ln.lower() or "no_eos" in ln.lower()]
    incomplete = [ln for ln in lines if re.search(r"complete\s*=\s*false", ln, re.I)]
    complete = [ln for ln in lines if re.search(r"complete\s*=\s*true", ln, re.I)]
    q3 = [ln for ln in lines if "[q3tts]" in ln]
    err = [
        ln
        for ln in lines
        if re.search(r"\bERROR\b|Traceback \(most recent call last\)|Unhandled exception", ln)
    ]
    return {
        "lines": len(lines),
        "q3tts_lines": len(q3),
        "no_eos_warnings": len(no_eos),
        "incomplete": len(incomplete),
        "complete_true": len(complete),
        "error_lines": len(err),
        "error_sample": [x[:240] for x in err[:5]],
        "no_eos_samples": [x[:240] for x in no_eos[:3]],
        "incomplete_samples": [x[:240] for x in incomplete[:3]],
        "parseable": bool(complete or incomplete or no_eos or q3),
    }


def merge_adopt_waste(target: Dict[str, Any], gw: Dict[str, Any]) -> None:
    aw = gw.get("adopt_waste") or {}
    tc = target.setdefault("counts", {})
    for k, v in (aw.get("counts") or {}).items():
        tc[k] = tc.get(k, 0) + int(v)
    for k, v in (aw.get("kv_counts") or {}).items():
        tk = target.setdefault("kv_counts", {}).setdefault(k, {})
        for vv, nn in (v or {}).items():
            tk[vv] = tk.get(vv, 0) + int(nn)
    for key in ("adopt_lines_count", "waste_lines_count", "fallback_lines_count"):
        target[key] = target.get(key, 0) + int(aw.get(key) or 0)
    target["ttfa_count"] = target.get("ttfa_count", 0) + int(gw.get("ttfa_count") or 0)
    target["asr_spec_count"] = target.get("asr_spec_count", 0) + int(
        gw.get("asr_spec_count") or 0
    )
    target["asr_spec_true"] = target.get("asr_spec_true", 0) + int(
        gw.get("asr_spec_true") or 0
    )
    target["asr_spec_used_true"] = target.get("asr_spec_used_true", 0) + int(
        gw.get("asr_spec_used_true") or 0
    )
    tts = target.setdefault("ttfa_stats_vals", [])
    tts.extend(
        [float(r["ttfa"]) for r in (gw.get("ttfa_rows") or []) if isinstance(r.get("ttfa"), (int, float))]
    )
    for key in ("samples", "adopt_samples", "waste_samples"):
        arr = target.setdefault(key, [])
        for s in aw.get(key) or []:
            if len(arr) < 60:
                arr.append(s)


def finalize_adopt_waste(aw: Dict[str, Any]) -> Dict[str, Any]:
    vals = aw.pop("ttfa_stats_vals", [])
    if vals:
        aw["ttfa_stats"] = pcts(vals)
    return aw


# ---------------------------------------------------------------------------
# sysmon + clock stats
# ---------------------------------------------------------------------------
def parse_sysmon_csv(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for raw in reader:
                if not raw or not raw.get("t_perf"):
                    continue
                try:
                    t_perf = float(raw["t_perf"])
                except Exception:
                    continue
                rec: Dict[str, Any] = {"t_perf": t_perf}
                for k in ("wall", "gpu_freq_mhz"):
                    v = raw.get(k)
                    try:
                        rec[k] = float(v) if v not in (None, "") else None
                    except Exception:
                        rec[k] = None
                for k in (
                    "gpu_temp_mc",
                    "tj_temp_mc",
                    "cpu_temp_mc",
                    "max_temp_mc",
                    "mem_avail_kb",
                    "mem_free_kb",
                    "swap_total_kb",
                    "swap_free_kb",
                    "swap_used_kb",
                    "rss_kb",
                    "hwm_kb",
                    "vm_size_kb",
                ):
                    v = raw.get(k)
                    try:
                        rec[k] = int(float(v)) if v not in (None, "") else None
                    except Exception:
                        rec[k] = None
                rows.append(rec)
    except Exception:
        pass
    return rows


def start_sysmon(csv_path: str, interval: float, max_seconds: float) -> subprocess.Popen:
    sysmon_py = _SYSMON_PATH or SYSMON_PATH
    out_dir = os.path.dirname(os.path.abspath(csv_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    try:
        os.remove(csv_path)
    except FileNotFoundError:
        pass
    err_path = csv_path + ".err"
    err_fh = open(err_path, "w", encoding="utf-8")
    cmd = [
        sys.executable,
        sysmon_py,
        "--out",
        csv_path,
        "--interval",
        str(interval),
        "--max-seconds",
        str(max_seconds),
        "--pid",
        str(os.getpid()),
    ]
    proc = subprocess.Popen(
        cmd, stdout=subprocess.DEVNULL, stderr=err_fh, stdin=subprocess.DEVNULL, close_fds=True
    )
    err_fh.close()
    deadline = time.perf_counter() + 5.0
    while time.perf_counter() < deadline:
        if proc.poll() is not None:
            break
        try:
            with open(csv_path, "r", encoding="utf-8") as fh:
                if sum(1 for _ in fh) >= 2:
                    break
        except Exception:
            pass
        time.sleep(0.01)
    return proc


def stop_sysmon(proc: Optional[subprocess.Popen], timeout: float = 3.0) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=timeout)
    except Exception:
        pass


def clock_stats_window(
    rows: List[Dict[str, Any]],
    t0: float,
    t1: float,
    median_gate_mhz: float,
    min_gate_mhz: float,
) -> Tuple[Dict[str, Any], List[float]]:
    sel = [r for r in rows if r["t_perf"] is not None and t0 <= r["t_perf"] <= t1]
    freqs = [r["gpu_freq_mhz"] for r in sel if r.get("gpu_freq_mhz") is not None]
    out: Dict[str, Any] = {
        "t0_perf": round(t0, 3),
        "t1_perf": round(t1, 3),
        "samples": len(sel),
        "freq_samples": len(freqs),
    }
    if freqs:
        med = statistics.median(freqs)
        mn = min(freqs)
        mx = max(freqs)
        sf = sorted(freqs)
        p10 = sf[min(len(sf) - 1, int(0.10 * (len(sf) - 1)))]
        out.update(
            {
                "median_mhz": round(med, 3),
                "min_mhz": round(mn, 3),
                "max_mhz": round(mx, 3),
                "median_ghz": round(med / 1000.0, 4),
                "min_ghz": round(mn / 1000.0, 4),
                "p10_mhz": round(p10, 3),
                "gate_ok": bool(med >= median_gate_mhz and p10 >= min_gate_mhz),
            }
        )
    else:
        out["gate_ok"] = False
    for key, out_key, mode in (
        ("mem_avail_kb", "mem_avail_kb_min", "min"),
        ("swap_used_kb", "swap_used_kb_max", "max"),
        ("max_temp_mc", "max_temp_mc_max", "max"),
    ):
        vals = [r[key] for r in sel if r.get(key) is not None]
        if vals:
            out[out_key] = min(vals) if mode == "min" else max(vals)
    return out, freqs


def pooled_clock_stats(
    freqs: List[float], median_gate_mhz: float, min_gate_mhz: float
) -> Dict[str, Any]:
    if not freqs:
        return {"samples": 0, "freq_samples": 0, "gate_ok": False}
    med = statistics.median(freqs)
    mn = min(freqs)
    mx = max(freqs)
    sf = sorted(freqs)
    p10 = sf[min(len(sf) - 1, int(0.10 * (len(sf) - 1)))]
    return {
        "freq_samples": len(freqs),
        "median_mhz": round(med, 3),
        "min_mhz": round(mn, 3),
        "max_mhz": round(mx, 3),
        "median_ghz": round(med / 1000.0, 4),
        "min_ghz": round(mn / 1000.0, 4),
        "p10_mhz": round(p10, 3),
                "gate_ok": bool(med >= median_gate_mhz and p10 >= min_gate_mhz),
    }


def build_clock_stats(
    sysmon_rows: List[Dict[str, Any]],
    probe_rows: List[Dict[str, Any]],
    t_start: float,
    t_end: float,
    args: argparse.Namespace,
    sysmon_csv: str,
) -> Dict[str, Any]:
    med_gate = float(args.clock_median_ghz) * 1000.0
    min_gate = float(args.clock_min_ghz) * 1000.0
    full, full_freqs = clock_stats_window(sysmon_rows, t_start, t_end, med_gate, min_gate)
    full["note"] = (
        "full probe process window incl. pre-speech idle (GPU idle clock is low); "
        "primary clock gate uses per-turn active window excluding initial ramp"
    )
    row_stats: List[Dict[str, Any]] = []
    active_freqs: List[float] = []
    ramp_s = float(args.clock_ramp_exclude_ms) / 1000.0
    for idx, row in enumerate(probe_rows or []):
        ts = row.get("t_last_speech_perf")
        tf = row.get("t_final_perf")
        if isinstance(ts, (int, float)) and isinstance(tf, (int, float)) and tf > ts:
            turn_w, _turn_freqs = clock_stats_window(sysmon_rows, float(ts), float(tf), med_gate, min_gate)
            t0a = float(ts) + ramp_s
            if t0a >= float(tf):
                t0a = float(ts)
            act, freqs = clock_stats_window(sysmon_rows, t0a, float(tf), med_gate, min_gate)
            active_freqs.extend(freqs)
            row_stats.append(
                {
                    "turn": row.get("turn", idx + 1),
                    "t_last_speech_perf": round(float(ts), 6),
                    "t_final_perf": round(float(tf), 6),
                    "turn_window": turn_w,
                    "active_window": act,
                }
            )
        else:
            row_stats.append({"turn": row.get("turn", idx + 1), "warning": "missing_perf_timestamps"})
    if active_freqs:
        pooled = pooled_clock_stats(active_freqs, med_gate, min_gate)
        pooled["fallback_full_probe"] = False
    else:
        active_freqs = list(full_freqs)
        pooled = pooled_clock_stats(active_freqs, med_gate, min_gate)
        pooled["fallback_full_probe"] = True
    mem_vals = [r["mem_avail_kb"] for r in sysmon_rows if r.get("mem_avail_kb") is not None]
    swap_vals = [r["swap_used_kb"] for r in sysmon_rows if r.get("swap_used_kb") is not None]
    temp_vals = [r["max_temp_mc"] for r in sysmon_rows if r.get("max_temp_mc") is not None]
    rss_vals = [r["rss_kb"] for r in sysmon_rows if r.get("rss_kb") is not None]
    hwm_vals = [r["hwm_kb"] for r in sysmon_rows if r.get("hwm_kb") is not None]
    return {
        "sysmon_csv": sysmon_csv,
        "interval_s": float(args.sysmon_interval),
        "ramp_exclude_ms": float(args.clock_ramp_exclude_ms),
        "full_probe": full,
        "rows": row_stats,
        "pooled_active": pooled,
        "min_mem_avail_kb": min(mem_vals) if mem_vals else None,
        "max_swap_used_kb": max(swap_vals) if swap_vals else None,
        "swap_first_kb": swap_vals[0] if swap_vals else None,
        "swap_last_kb": swap_vals[-1] if swap_vals else None,
        "max_temp_c_max": round(max(temp_vals) / 1000.0, 2) if temp_vals else None,
        "max_orch_rss_kb": max(rss_vals) if rss_vals else None,
        "max_orch_hwm_kb": max(hwm_vals) if hwm_vals else None,
        "_active_freqs": active_freqs,
        "_all_freqs": [r["gpu_freq_mhz"] for r in sysmon_rows if r.get("gpu_freq_mhz") is not None],
    }

# ---------------------------------------------------------------------------
# Isolated stack manager (detached children like start_stack.sh; verified kill)
# ---------------------------------------------------------------------------
class StackError(RuntimeError):
    pass


def _pid_alive(pid: int) -> bool:
    try:
        if not os.path.isdir(f"/proc/{pid}"):
            return False
        # Treat zombies as dead.
        try:
            with open(f"/proc/{pid}/stat", "r", encoding="utf-8", errors="replace") as fh:
                st = fh.read()
            rp = st.rfind(")")
            if rp >= 0:
                rest = st[rp + 2 :].split()
                if rest and rest[0] == "Z":
                    return False
        except Exception:
            pass
        return True
    except Exception:
        return False


def _read_pid(path: str) -> Optional[int]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            txt = fh.read().strip()
        return int(txt) if txt.isdigit() else None
    except Exception:
        return None


def _proc_cmdline(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            return fh.read().replace(b"\x00", b" ").decode("utf-8", "replace").strip()
    except Exception:
        return ""


def _service_expected_substring(
    service: str, app_dir: str, ports: Optional[Dict[str, str]] = None
) -> str:
    if service == "gateway":
        return os.path.join(app_dir, "gateway", "app.py")
    if service == "tts":
        return os.path.join(app_dir, "workers", "qwen3_tts_server.py")
    if service == "asr":
        return os.path.join(app_dir, "workers", "asr_worker.py")
    if service == "llm":
        port = (ports or {}).get("PORT_LLM", str(ISOLATED_PORTS["PORT_LLM"]))
        return f"--port {port}"
    raise StackError(f"unknown service {service}")


def verify_isolated_pid(
    service: str, pid: int, app_dir: str, ports: Optional[Dict[str, str]] = None
) -> Tuple[bool, str]:
    cmd = _proc_cmdline(pid)
    if not cmd:
        return False, "empty cmdline"
    if service == "llm":
        if "apxinf-llm-server" not in cmd:
            return False, f"not llm-server: {cmd[:160]}"
        port = (ports or {}).get("PORT_LLM", str(ISOLATED_PORTS["PORT_LLM"]))
        if f"--port {port}" not in cmd:
            return False, f"llm port mismatch (expected {port}): {cmd[:160]}"
        if "/home/wwxq/apxopt/" not in cmd:
            return False, f"llm not under axpopt: {cmd[:160]}"
        if any(p in cmd for p in ("8100", "8101", "8102", "8103", "8104")):
            # avoid false positive on model dir; check port token explicitly
            if re.search(r"--port\s+810[0-4]\b", cmd):
                return False, f"refusing production llm port: {cmd[:160]}"
        return True, cmd
    expected = _service_expected_substring(service, app_dir, ports)
    if expected not in cmd:
        return False, f"cmdline mismatch (expected {expected!r}): {cmd[:160]}"
    return True, cmd


def stop_pid_verified(
    service: str,
    pid: int,
    app_dir: str,
    ports: Optional[Dict[str, str]] = None,
    timeout: float = 20.0,
) -> Dict[str, Any]:
    if pid <= 0:
        return {"service": service, "pid": pid, "stopped": True, "skipped": "invalid_pid"}
    if not _pid_alive(pid):
        return {"service": service, "pid": pid, "stopped": True, "was_dead": True}
    ok, why = verify_isolated_pid(service, pid, app_dir, ports)
    if not ok:
        return {
            "service": service,
            "pid": pid,
            "stopped": False,
            "refused": True,
            "reason": why,
        }
    t0 = time.time()
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    deadline = t0 + timeout
    while time.time() < deadline:
        if not _pid_alive(pid):
            break
        time.sleep(0.1)
    if _pid_alive(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        deadline = time.time() + 3.0
        while time.time() < deadline and _pid_alive(pid):
            time.sleep(0.1)
    return {
        "service": service,
        "pid": pid,
        "stopped": not _pid_alive(pid),
        "elapsed_s": round(time.time() - t0, 2),
    }


def cleanup_stack_pids(
    stack_run_dir: str,
    service_app_dir: Dict[str, str],
    ports: Dict[str, str],
    quiet: bool = True,
) -> Dict[str, Any]:
    results: Dict[str, Any] = {}
    for service in ("gateway", "asr", "tts", "llm"):
        pf = os.path.join(stack_run_dir, f"{service}.pid")
        pid = _read_pid(pf)
        if pid is None:
            continue
        app_dir = service_app_dir.get(service) or service_app_dir.get("gateway") or ""
        res = stop_pid_verified(service, pid, app_dir, ports)
        results[service] = res
        if not quiet:
            emit(f"[p1_ab] cleanup {service} pid={pid} -> {res}")
        if res.get("stopped") or res.get("was_dead") or res.get("skipped"):
            try:
                os.remove(pf)
            except FileNotFoundError:
                pass
    return results


def ports_status(ports: Dict[str, Any]) -> Dict[str, bool]:
    out: Dict[str, bool] = {}
    for k, v in ports.items():
        try:
            p = int(v)
        except Exception:
            continue
        out[k] = is_port_free(p)
    return out


class StackManager:
    def __init__(
        self,
        cfg: Dict[str, Any],
        base_env: Dict[str, str],
        args: argparse.Namespace,
        stack_run_dir: str,
    ):
        self.cfg = cfg
        self.base_env = base_env
        self.args = args
        self.stack_run_dir = stack_run_dir
        self.log_dir = os.path.join(stack_run_dir, "logs")
        self.pid_dir = stack_run_dir
        self.log_offsets: Dict[str, int] = {"gateway": 0, "tts": 0, "llm": 0, "asr": 0}
        self.service_app_dir: Dict[str, str] = {}
        self.gateway_key: Optional[Tuple[str, Tuple[Tuple[str, str], ...]]] = None
        self.tts_key: Optional[Tuple[str, Tuple[Tuple[str, str], ...]]] = None
        self.llm_key: Optional[Tuple[str, Tuple[Tuple[str, str], ...]]] = None
        self.asr_key: Optional[Tuple[str, Tuple[Tuple[str, str], ...]]] = None
        self.events: List[Dict[str, Any]] = []
        self.runtime_path = os.path.join(os.path.dirname(stack_run_dir), "runtime.json")

    # -- env / paths --------------------------------------------------------
    def make_env(
        self,
        overrides: Optional[Dict[str, str]] = None,
        extra: Optional[Dict[str, str]] = None,
    ) -> Dict[str, str]:
        env = dict(self.base_env)
        for k, v in self.cfg.items():
            if isinstance(v, str) and v != "":
                env[k] = v
        for k, v in (overrides or {}).items():
            env[str(k)] = str(v)
        for k, v in (extra or {}).items():
            env[str(k)] = str(v)
        return env

    def port(self, key: str) -> int:
        return int(self.cfg[key])

    def pid_file(self, service: str) -> str:
        return os.path.join(self.pid_dir, f"{service}.pid")

    def log_path(self, service: str) -> str:
        return os.path.join(self.log_dir, f"{service}.log")

    def persist_runtime(self) -> None:
        try:
            write_json(
                self.runtime_path,
                {
                    "ts": utc_iso(),
                    "stack_run_dir": self.stack_run_dir,
                    "service_app_dir": dict(self.service_app_dir),
                    "ports": {k: str(self.cfg[k]) for k in ISOLATED_PORTS},
                },
            )
        except Exception:
            pass

    def _spawn_detached(self, cmd: List[str], env: Dict[str, str], log_path: str) -> int:
        os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
        bash_script = (
            'log="$1"; shift\n'
            'nohup "$@" > "$log" 2>&1 < /dev/null &\n'
            'echo "$!"\n'
        )
        r = run_capture(
            ["bash", "-c", bash_script, "bash", log_path] + cmd,
            env=env,
            cwd=HARNESS_DIR if os.path.isdir(HARNESS_DIR) else "/",
            timeout=15.0,
        )
        if r["rc"] != 0:
            raise StackError(
                f"failed to spawn {cmd[0]} {cmd[-1]}: {r['stderr'] or r['stdout']}"
            )
        pid = None
        for line in reversed(r["stdout"].splitlines()):
            line = line.strip()
            if line.isdigit():
                pid = int(line)
                break
        if pid is None:
            raise StackError(f"could not parse child pid from spawn output: {r['stdout']!r}")
        time.sleep(0.1)
        return pid

    def _wait_http_health(
        self, kind: str, port: int, timeout: float, pid: int, log_path: str
    ) -> Dict[str, Any]:
        t0 = time.time()
        url = f"http://127.0.0.1:{port}/health"
        last_err = ""
        while time.time() - t0 < timeout:
            if pid > 0 and not _pid_alive(pid):
                raise StackError(
                    f"{kind} pid {pid} exited during startup; log tail:\n"
                    + read_text_tail(log_path, 40)
                )
            try:
                with urllib.request.urlopen(url, timeout=1.0) as resp:
                    d = json.loads(resp.read().decode("utf-8", errors="replace"))
                if kind == "gateway":
                    ok = (
                        d.get("gateway") == "ok"
                        and (d.get("asr") or {}).get("status") == "ok"
                        and (d.get("llm") or {}).get("status") == "ok"
                        and (d.get("tts") or {}).get("status") == "ok"
                    )
                else:
                    ok = d.get("status") == "ok"
                if ok:
                    return {"elapsed_s": round(time.time() - t0, 2), "health": d}
                last_err = f"health not ok: {d}"
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
            time.sleep(0.25)
        raise StackError(
            f"{kind} health timeout after {timeout}s ({last_err}); log tail:\n"
            + read_text_tail(log_path, 40)
        )

    def _wait_log_line(
        self, log_path: str, needle: str, timeout: float, pid: int, name: str
    ) -> float:
        t0 = time.time()
        while time.time() - t0 < timeout:
            if pid > 0 and not _pid_alive(pid):
                raise StackError(
                    f"{name} pid {pid} exited during startup; log tail:\n"
                    + read_text_tail(log_path, 40)
                )
            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
                    if needle in fh.read():
                        return round(time.time() - t0, 2)
            except Exception:
                pass
            time.sleep(0.25)
        raise StackError(
            f"timeout after {timeout}s waiting for {needle!r} in {log_path}; log tail:\n"
            + read_text_tail(log_path, 40)
        )

    # -- full stack ---------------------------------------------------------
    def start_stack(self, app_dir: str, label: str) -> Dict[str, Any]:
        os.makedirs(self.pid_dir, exist_ok=True)
        os.makedirs(self.log_dir, exist_ok=True)
        overrides = {
            "NX_STACK_APP": app_dir,
            "NX_STACK_RUN_DIR": self.pid_dir,
            "NX_STACK_LOG_DIR": self.log_dir,
        }
        env = self.make_env(overrides=overrides)
        # start_stack.sh preflights with a strict bind (no SO_REUSEADDR), so a
        # preceding job's TIME_WAIT sockets on isolated ports can make it fail
        # with rc=2.  Wait up to 90s for strict bindability before launching.
        wait_ports = [int(self.cfg[k]) for k in ("PORT_GATEWAY", "PORT_ASR", "PORT_LLM", "PORT_TTS")]
        pw = wait_ports_strict_free(wait_ports, timeout=90.0)
        if not pw["ok"]:
            raise StackError(
                f"isolated ports not strictly bindable after {pw['elapsed_s']}s "
                f"before start_stack({label}): busy={pw['busy']}"
            )
        if pw["elapsed_s"] >= 0.05:
            emit(f"[p1_ab] waited {pw['elapsed_s']}s for strict-bindable ports {wait_ports} before start_stack")
        out_path = os.path.join(self.log_dir, "start_stack.out")
        cmd = [os.path.join(STACK_DIR, "start_stack.sh")]
        t0 = time.perf_counter()
        with open(out_path, "wb") as out:
            proc = subprocess.Popen(
                cmd,
                env=env,
                cwd=HARNESS_DIR if os.path.isdir(HARNESS_DIR) else "/",
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                rc = proc.wait(timeout=1800)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
                self.stop_all(quiet=True)
                raise StackError(
                    f"start_stack timed out for {label}; output tail:\n"
                    + read_text_tail(out_path, 60)
                )
        elapsed = round(time.perf_counter() - t0, 2)
        out_text = ""
        try:
            with open(out_path, "r", encoding="utf-8", errors="replace") as fh:
                out_text = fh.read()
        except Exception:
            pass
        if rc != 0:
            raise StackError(
                f"start_stack failed for {label} rc={rc}:\n{out_text[-2000:]}"
            )
        self.service_app_dir = {
            "gateway": app_dir,
            "asr": app_dir,
            "tts": app_dir,
            "llm": app_dir,
        }
        self.log_offsets = {"gateway": 0, "tts": 0, "llm": 0, "asr": 0}
        self.gateway_key = (app_dir, tuple(sorted({}.items())))
        self.tts_key = (app_dir, tuple(sorted({}.items())))
        self.llm_key = (app_dir, tuple(sorted({}.items())))
        self.asr_key = (app_dir, tuple(sorted({}.items())))
        self.events.append(
            {"ts": utc_iso(), "event": "start_stack", "label": label, "elapsed_s": elapsed}
        )
        self.persist_runtime()
        return {"label": label, "rc": rc, "elapsed_s": elapsed, "output": out_text}

    def stop_service(
        self, service: str, timeout: float = 20.0, quiet: bool = False
    ) -> Dict[str, Any]:
        pf = self.pid_file(service)
        pid = _read_pid(pf)
        if pid is None:
            try:
                os.remove(pf)
            except FileNotFoundError:
                pass
            return {"service": service, "pid": None, "stopped": True}
        app_dir = self.service_app_dir.get(service) or self.service_app_dir.get("gateway") or ""
        ports = {k: str(self.cfg[k]) for k in ISOLATED_PORTS}
        res = stop_pid_verified(service, pid, app_dir, ports, timeout=timeout)
        try:
            os.remove(pf)
        except FileNotFoundError:
            pass
        if service == "gateway":
            deadline = time.time() + 5.0
            while time.time() < deadline and not is_port_free(self.port("PORT_GATEWAY")):
                time.sleep(0.1)
        elif service == "tts":
            deadline = time.time() + 5.0
            while time.time() < deadline and not is_port_free(self.port("PORT_TTS")):
                time.sleep(0.1)
        if not quiet:
            emit(f"[p1_ab] stop {service} -> {res}")
        return res

    def stop_all(self, quiet: bool = False) -> Dict[str, Any]:
        results: Dict[str, Any] = {}
        for service in ("gateway", "asr", "tts", "llm"):
            try:
                results[service] = self.stop_service(service, quiet=quiet)
            except Exception as exc:
                results[service] = {"service": service, "error": str(exc), "stopped": False}
        ports = {k: self.cfg[k] for k in ISOLATED_PORTS if k != "PORT_TTS_HTTP"}
        deadline = time.time() + 10.0
        while time.time() < deadline:
            if all(is_port_free(int(p)) for p in ports.values()):
                break
            time.sleep(0.2)
        results["ports_free"] = {k: is_port_free(int(p)) for k, p in ports.items()}
        results["ts"] = utc_iso()
        all_verified_stopped = True
        for svc in ("gateway", "asr", "tts", "llm"):
            v = results.get(svc) or {}
            if not (v.get("stopped") or v.get("was_dead") or v.get("skipped")):
                all_verified_stopped = False
                break
        results["all_verified_stopped"] = bool(all_verified_stopped)
        if all_verified_stopped:
            try:
                os.remove(self.runtime_path)
            except FileNotFoundError:
                pass
        if not quiet:
            emit(f"[p1_ab] stop_all ports_free={results['ports_free']} all_verified_stopped={all_verified_stopped}")
        return results

    # -- workers ------------------------------------------------------------
    def start_gateway(self, extra: Dict[str, str], app_dir: str) -> Dict[str, Any]:
        os.makedirs(self.log_dir, exist_ok=True)
        log_path = self.log_path("gateway")
        overrides = {
            "PYTHONPATH": os.path.join(app_dir, "gateway"),
            "RT_HOST": "127.0.0.1",
            "RT_PORT": self.cfg["PORT_GATEWAY"],
            "ASR_URL": f"http://127.0.0.1:{self.cfg['PORT_ASR']}",
            "LLM_URL": f"http://127.0.0.1:{self.cfg['PORT_LLM']}",
            "TTS_URL": f"http://127.0.0.1:{self.cfg['PORT_TTS_HTTP']}",
            "TTS_STREAM_ADDR": f"127.0.0.1:{self.cfg['PORT_TTS']}",
            "TTS_STREAM_SR": "24000",
            "VAD_HANGOVER_FRAMES": self.cfg.get("VAD_HANGOVER_FRAMES", "12"),
            "CLAUSE_FIRST_MIN_CHARS": self.cfg.get("CLAUSE_FIRST_MIN_CHARS", "3"),
            "CLAUSE_FIRST_MAX_CHARS": self.cfg.get("CLAUSE_FIRST_MAX_CHARS", "5"),
            "CLAUSE_HARD_EXTRA": self.cfg.get("CLAUSE_HARD_EXTRA", "8"),
            "CLAUSE_AVOID_DANGLING": self.cfg.get("CLAUSE_AVOID_DANGLING", "1"),
            "LLM_STOP_DURING_TTS": self.cfg.get("LLM_STOP_DURING_TTS", "1"),
            "LLM_PID_FILE": os.path.join(self.pid_dir, "llm.pid"),
            "SMART_TURN_ONNX": self.cfg.get("SMART_TURN_ONNX", ""),
            # Advisory path for P1 metrics JSONL (patch may honor it; runner
            # also parses gateway logs and scans *.jsonl in stack_run_dir).
            "GW_METRICS_JSONL": os.path.join(self.pid_dir, "gateway_metrics.jsonl"),
            "P1_METRICS_JSONL": os.path.join(self.pid_dir, "gateway_metrics.jsonl"),
        }
        env = self.make_env(overrides=overrides, extra=extra)
        pid = self._spawn_detached(
            [self.cfg["NX_STACK_PY"], os.path.join(app_dir, "gateway", "app.py")],
            env=env,
            log_path=log_path,
        )
        with open(self.pid_file("gateway"), "w", encoding="utf-8") as fh:
            fh.write(f"{pid}\n")
        self.log_offsets["gateway"] = 0
        self.service_app_dir["gateway"] = app_dir
        t0 = time.perf_counter()
        health = self._wait_http_health(
            "gateway", self.port("PORT_GATEWAY"), 180.0, pid, log_path
        )
        self.gateway_key = (app_dir, tuple(sorted((extra or {}).items())))
        self.events.append(
            {
                "ts": utc_iso(),
                "event": "start_gateway",
                "pid": pid,
                "app_dir": app_dir,
                "extra": dict(extra or {}),
                "ready_s": round(time.perf_counter() - t0, 2),
            }
        )
        self.persist_runtime()
        return {
            "service": "gateway",
            "pid": pid,
            "ready_s": round(time.perf_counter() - t0, 2),
            "health": health,
        }

    def start_tts(self, extra: Dict[str, str], app_dir: str) -> Dict[str, Any]:
        os.makedirs(self.log_dir, exist_ok=True)
        base_ld = self.base_env.get("LD_LIBRARY_PATH", "")
        tts_ld = self.cfg["TTS_LIB_DIR"] + ((":" + base_ld) if base_ld else "")
        overrides = {
            "QWEN3_TTS_LIB_DIR": self.cfg["TTS_LIB_DIR"],
            "APXINF_TTS_MODEL_DIR": self.cfg["TTS_MODEL_DIR"],
            "APXINF_QWEN3TTS_VOICEPACK": self.cfg["TTS_VOICEPACK"],
            "APXINF_QWEN3TTS_STREAM_FRAMES": self.cfg.get(
                "APXINF_QWEN3TTS_STREAM_FRAMES", "1"
            ),
            "APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS": self.cfg.get(
                "APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS", "1"
            ),
            "APXINF_TTS_PREFILL_GRAPH_BUCKETS": self.cfg.get(
                "APXINF_TTS_PREFILL_GRAPH_BUCKETS", "1"
            ),
            "APXINF_QWEN3TTS_CODEC_BUCKETS": self.cfg.get(
                "APXINF_QWEN3TTS_CODEC_BUCKETS", "4,16,48"
            ),
            "APXINF_QWEN3TTS_MAX_WINDOW": self.cfg.get(
                "APXINF_QWEN3TTS_MAX_WINDOW", "16"
            ),
            "APXINF_QWEN3TTS_CODEC_GRAPHS": self.cfg.get(
                "APXINF_QWEN3TTS_CODEC_GRAPHS", "3"
            ),
            "APXINF_QWEN3TTS_CODEC_SHARED_BUCKET": self.cfg.get(
                "APXINF_QWEN3TTS_CODEC_SHARED_BUCKET", "48"
            ),
            "APXINF_QWEN3TTS_CODEC_OVERLAP": self.cfg.get(
                "APXINF_QWEN3TTS_CODEC_OVERLAP", "0"
            ),
            "APXINF_QWEN3TTS_TIMING": self.cfg.get("APXINF_QWEN3TTS_TIMING", "1"),
            "QWEN3_TTS_HOST": "127.0.0.1",
            "QWEN3_TTS_PORT": self.cfg["PORT_TTS"],
            "LD_LIBRARY_PATH": tts_ld,
        }
        env = self.make_env(overrides=overrides, extra=extra)
        log_path = self.log_path("tts")
        pid = self._spawn_detached(
            [
                self.cfg["NX_STACK_PY"],
                os.path.join(app_dir, "workers", "qwen3_tts_server.py"),
            ],
            env=env,
            log_path=log_path,
        )
        with open(self.pid_file("tts"), "w", encoding="utf-8") as fh:
            fh.write(f"{pid}\n")
        self.log_offsets["tts"] = 0
        self.service_app_dir["tts"] = app_dir
        t0 = time.perf_counter()
        wait_s = self._wait_log_line(log_path, "listening on", 900.0, pid, "tts")
        deadline = time.time() + 5.0
        ok_tcp = False
        while time.time() < deadline:
            if port_connectable(self.port("PORT_TTS")):
                ok_tcp = True
                break
            if not _pid_alive(pid):
                break
            time.sleep(0.1)
        if not ok_tcp:
            raise StackError(
                f"tts pid {pid} not accepting TCP on {self.cfg['PORT_TTS']}; log tail:\n"
                + read_text_tail(log_path, 40)
            )
        self.tts_key = (app_dir, tuple(sorted((extra or {}).items())))
        self.events.append(
            {
                "ts": utc_iso(),
                "event": "start_tts",
                "pid": pid,
                "app_dir": app_dir,
                "extra": dict(extra or {}),
                "ready_s": round(time.perf_counter() - t0, 2),
            }
        )
        self.persist_runtime()
        return {
            "service": "tts",
            "pid": pid,
            "ready_s": round(time.perf_counter() - t0, 2),
            "log_wait_s": wait_s,
        }

    def restart_gateway(self, extra: Dict[str, str], app_dir: str) -> Dict[str, Any]:
        t0 = time.perf_counter()
        last_exc: Optional[BaseException] = None
        stop: Dict[str, Any] = {}
        for attempt in range(1, 4):
            stop = self.stop_service("gateway", quiet=True)
            # Wait until port is strictly bindable and no old socket accepts.
            deadline = time.time() + 8.0
            while time.time() < deadline:
                if is_port_free(self.port("PORT_GATEWAY")) and not port_connectable(
                    self.port("PORT_GATEWAY"), timeout=0.08
                ):
                    break
                time.sleep(0.15)
            try:
                info = self.start_gateway(extra, app_dir)
                info["stop"] = stop
                info["restart_attempt"] = attempt
                info["restart_s"] = round(time.perf_counter() - t0, 2)
                return info
            except StackError as exc:
                last_exc = exc
                # Retry on bind/TIME_WAIT/startup race only.
                if attempt < 3:
                    time.sleep(0.8 * attempt)
                    continue
                raise
        raise StackError(f"gateway restart failed: {last_exc}")

    def restart_tts(self, extra: Dict[str, str], app_dir: str) -> Dict[str, Any]:
        t0 = time.perf_counter()
        stop = self.stop_service("tts", quiet=True)
        info = self.start_tts(extra, app_dir)
        info["stop"] = stop
        info["restart_s"] = round(time.perf_counter() - t0, 2)
        return info

    def start_llm(self, extra: Dict[str, str], app_dir: str) -> Dict[str, Any]:
        os.makedirs(self.log_dir, exist_ok=True)
        log_path = self.log_path("llm")
        llm_bin = self.cfg["LLM_BIN"]
        base_ld = self.base_env.get("LD_LIBRARY_PATH", "")
        llm_ld = os.path.dirname(llm_bin) + ((":" + base_ld) if base_ld else "")
        overrides = {
            "LD_LIBRARY_PATH": llm_ld,
            "APXINF_MINICPM5_PREFILL_PLAN_CACHE": self.cfg.get(
                "APXINF_MINICPM5_PREFILL_PLAN_CACHE", "1"
            )
            or "1",
            "APXINF_LLM_WARM_BUCKETS": self.cfg.get(
                "APXINF_LLM_WARM_BUCKETS", "0"
            )
            or "0",
        }
        env = self.make_env(overrides=overrides, extra=extra)
        cmd = [
            llm_bin,
            "--model",
            self.cfg["LLM_MODEL_DIR"],
            "--precision",
            "w8a8",
            "--host",
            "127.0.0.1",
            "--port",
            self.cfg["PORT_LLM"],
        ]
        pid = self._spawn_detached(cmd, env=env, log_path=log_path)
        with open(self.pid_file("llm"), "w", encoding="utf-8") as fh:
            fh.write(f"{pid}\n")
        self.log_offsets["llm"] = 0
        self.service_app_dir["llm"] = app_dir
        t0 = time.perf_counter()
        timeout = float(
            self.base_env.get("STACK_LLM_START_TIMEOUT")
            or self.cfg.get("STACK_LLM_START_TIMEOUT")
            or 480
        )
        health = self._wait_http_health(
            "llm", self.port("PORT_LLM"), timeout, pid, log_path
        )
        self.llm_key = (app_dir, tuple(sorted((extra or {}).items())))
        self.events.append(
            {
                "ts": utc_iso(),
                "event": "start_llm",
                "pid": pid,
                "app_dir": app_dir,
                "extra": dict(extra or {}),
                "ready_s": round(time.perf_counter() - t0, 2),
            }
        )
        self.persist_runtime()
        return {
            "service": "llm",
            "pid": pid,
            "ready_s": round(time.perf_counter() - t0, 2),
            "health": health,
        }

    def restart_llm(self, extra: Dict[str, str], app_dir: str) -> Dict[str, Any]:
        t0 = time.perf_counter()
        stop = self.stop_service("llm", quiet=True)
        info = self.start_llm(extra, app_dir)
        info["stop"] = stop
        info["restart_s"] = round(time.perf_counter() - t0, 2)
        return info

    def start_asr(self, extra: Dict[str, str], app_dir: str) -> Dict[str, Any]:
        os.makedirs(self.log_dir, exist_ok=True)
        log_path = self.log_path("asr")
        base_ld = self.base_env.get("LD_LIBRARY_PATH", "")
        asr_ld = self.cfg["ASR_SO_DIR"] + ((":" + base_ld) if base_ld else "")
        overrides = {
            "ASR_ENGINE": "qwen3_asr",
            "APXINF_ASR_MODEL_DIR": self.cfg["ASR_MODEL_DIR"],
            "QWEN3_ASR_SO_DIR": self.cfg["ASR_SO_DIR"],
            "QWEN3_ASR_PY_ROOT": os.path.join(app_dir, "python"),
            "QWEN3_ASR_TOKENIZER_DIR": self.cfg["ASR_TOKENIZER_DIR"],
            "QWEN3_ASR_LANGUAGE": "Chinese",
            "APXINF_QWEN3ASR_OPT": self.cfg.get("APXINF_QWEN3ASR_OPT", "1") or "1",
            "APXINF_ASR_CONV1_FUSED": self.cfg.get("APXINF_ASR_CONV1_FUSED", "0")
            or "0",
            "APXINF_ASR_BF16_BIAS": self.cfg.get("APXINF_ASR_BF16_BIAS", "0")
            or "0",
            "ASR_HOST": "127.0.0.1",
            "ASR_PORT": self.cfg["PORT_ASR"],
            "LD_LIBRARY_PATH": asr_ld,
        }
        env = self.make_env(overrides=overrides, extra=extra)
        cmd = [
            self.cfg["NX_STACK_PY"],
            os.path.join(app_dir, "workers", "asr_worker.py"),
        ]
        pid = self._spawn_detached(cmd, env=env, log_path=log_path)
        with open(self.pid_file("asr"), "w", encoding="utf-8") as fh:
            fh.write(f"{pid}\n")
        self.log_offsets["asr"] = 0
        self.service_app_dir["asr"] = app_dir
        t0 = time.perf_counter()
        timeout = float(
            self.base_env.get("STACK_ASR_START_TIMEOUT")
            or self.cfg.get("STACK_ASR_START_TIMEOUT")
            or 600
        )
        health = self._wait_http_health(
            "asr", self.port("PORT_ASR"), timeout, pid, log_path
        )
        self.asr_key = (app_dir, tuple(sorted((extra or {}).items())))
        self.events.append(
            {
                "ts": utc_iso(),
                "event": "start_asr",
                "pid": pid,
                "app_dir": app_dir,
                "extra": dict(extra or {}),
                "ready_s": round(time.perf_counter() - t0, 2),
            }
        )
        self.persist_runtime()
        return {
            "service": "asr",
            "pid": pid,
            "ready_s": round(time.perf_counter() - t0, 2),
            "health": health,
        }

    def restart_asr(self, extra: Dict[str, str], app_dir: str) -> Dict[str, Any]:
        t0 = time.perf_counter()
        stop = self.stop_service("asr", quiet=True)
        info = self.start_asr(extra, app_dir)
        info["stop"] = stop
        info["restart_s"] = round(time.perf_counter() - t0, 2)
        return info

    # -- logs / health ------------------------------------------------------
    def read_log_delta(self, service: str) -> str:
        path = self.log_path(service)
        offset = int(self.log_offsets.get(service, 0))
        try:
            size = os.path.getsize(path)
            if size < offset:
                offset = 0
            with open(path, "rb") as fh:
                fh.seek(offset)
                data = fh.read()
            self.log_offsets[service] = offset + len(data)
            return data.decode("utf-8", errors="replace")
        except FileNotFoundError:
            return ""

    def peek_log_delta(self, service: str) -> str:
        path = self.log_path(service)
        offset = int(self.log_offsets.get(service, 0))
        try:
            size = os.path.getsize(path)
            if size < offset:
                offset = 0
            with open(path, "rb") as fh:
                fh.seek(offset)
                data = fh.read()
            return data.decode("utf-8", errors="replace")
        except FileNotFoundError:
            return ""

    def gateway_health(self) -> Optional[Any]:
        port = self.port("PORT_GATEWAY")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=3.0) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception:
            return None

    def require_healthy(self) -> Dict[str, Any]:
        d = self.gateway_health()
        if not (
            isinstance(d, dict)
            and d.get("gateway") == "ok"
            and (d.get("asr") or {}).get("status") == "ok"
            and (d.get("llm") or {}).get("status") == "ok"
            and (d.get("tts") or {}).get("status") == "ok"
        ):
            raise StackError(f"isolated gateway health not ok: {d!r}")
        return d

    def tts_soft_clean_check(self) -> Dict[str, Any]:
        """Soft TTS cleanliness check without restarting the worker."""
        pf = self.pid_file("tts")
        pid = _read_pid(pf)
        alive = bool(pid is not None and _pid_alive(pid))
        tcp_ok = port_connectable(self.port("PORT_TTS"))
        delta = self.peek_log_delta("tts")
        err_lines = [
            ln
            for ln in delta.splitlines()
            if re.search(r"\bERROR\b|Traceback \(most recent call last\)|Unhandled exception", ln)
        ]
        return {
            "pid": pid,
            "pid_alive": alive,
            "tcp_ok": tcp_ok,
            "pending_log_error_lines": len(err_lines),
            "clean": bool(alive and tcp_ok and not err_lines),
        }


# ---------------------------------------------------------------------------
# mem_ledger snapshots
# ---------------------------------------------------------------------------
def mem_snapshot(
    nx_py: str,
    stack_run_dir: str,
    tsv: str,
    label: str,
    log_path: str,
    timeout: float = 60.0,
) -> Dict[str, Any]:
    cmd = [
        nx_py,
        _MEM_LEDGER_PATH or MEM_LEDGER_PATH,
        "--run-dir",
        stack_run_dir,
        "--out",
        tsv,
        "--label",
        label,
        "--once",
    ]
    r = run_capture(cmd, timeout=timeout)
    try:
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(f"\n=== {utc_iso()} label={label} rc={r['rc']} ===\n")
            fh.write(r["stdout"])
            if r["stderr"]:
                fh.write("\n[stderr]\n" + r["stderr"])
    except Exception:
        pass
    return {
        "label": label,
        "rc": r["rc"],
        "elapsed_s": r["elapsed_s"],
        "stdout": r["stdout"],
        "stderr": r["stderr"],
    }


def parse_mem_ledger_tsv(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    int_cols = {
        "pid",
        "alive",
        "rss_kb",
        "hwm_kb",
        "vsize_kb",
        "pss_kb",
        "private_dirty_kb",
        "swap_pss_kb",
        "nvmap_handles",
    }
    float_cols = {
        "nvmap_mib",
        "mem_total_mb",
        "mem_free_mb",
        "mem_available_mb",
        "cached_mb",
        "swap_free_mb",
    }
    try:
        with open(path, "r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            for raw in reader:
                if not raw:
                    continue
                rec: Dict[str, Any] = dict(raw)
                for k in int_cols:
                    if k in rec and rec[k] not in (None, ""):
                        try:
                            rec[k] = int(float(rec[k]))
                        except Exception:
                            pass
                for k in float_cols:
                    if k in rec and rec[k] not in (None, ""):
                        try:
                            rec[k] = float(rec[k])
                        except Exception:
                            pass
                rows.append(rec)
    except Exception:
        pass
    return rows


# ===========================================================================
# Replay continuity (analyze_acceptance.py-equivalent; NOT produced-consumed)
# ===========================================================================
def simulate_playback_from_probe(row: Dict[str, Any]) -> Dict[str, Any]:
    """Replicate bench/acceptance/analyze_acceptance.py simulate_playback().

    Uses probe pcm_chunk_timeline (arrival rel_ms, bytes -> n samples, sr) and
    tts_clauses audio_ms -> cumulative sample bounds. First chunk starts at
    arr+20ms; if play_end < arr the schedule jumps to arr+20ms and records a
    gap. clause arrival_margin_ms = prev_play_end - next_first_arrival_ms.
    """
    timeline = row.get("pcm_chunk_timeline") or []
    chunks: List[Dict[str, Any]] = []
    for ch in timeline:
        if not isinstance(ch, dict):
            continue
        sr = int(ch.get("sr") or row.get("first_sr") or 24000)
        nbytes = int(ch.get("bytes") or 0)
        chunks.append(
            {
                "t_rel_ms": float(ch.get("rel_ms") or 0.0),
                "n": max(0, nbytes // 2),
                "sr": sr,
            }
        )
    sr0 = int(row.get("first_sr") or 24000)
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
        return {
            "n_chunks": 0,
            "total_gaps_ms": 0.0,
            "max_gap_ms": 0.0,
            "n_gaps": 0,
            "n_gaps_ge_30": 0,
            "n_gaps_ge_50": 0,
            "n_gaps_ge_100": 0,
            "n_items_with_gaps": 0,
            "playback_end_ms": 0.0,
            "first_chunk_arrival_ms": None,
            "first_play_start_ms": None,
            "clause_margins": [],
            "min_arrival_margin_ms": None,
            "n_clause_margins": 0,
        }
    gaps: List[float] = []
    play_end: Optional[float] = None
    chunk_play: List[Tuple[float, float, float]] = []
    for ch in chunks:
        arr = float(ch["t_rel_ms"])
        dur = ch["n"] / max(1, int(ch["sr"])) * 1000.0
        if play_end is None:
            start = arr + 20.0
        elif play_end < arr:
            gap = (arr + 20.0) - play_end
            gaps.append(gap)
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
        last_play_ends: List[Optional[float]] = []
        for ci, (cs, ce) in enumerate(bounds):
            idxs = [k for k, st in enumerate(chunk_starts) if cs <= st < ce]
            if idxs:
                first_arrs.append(chunk_play[idxs[0]][0])
                last_play_ends.append(chunk_play[idxs[-1]][2])
            else:
                first_arrs.append(None)
                last_play_ends.append(None)
        for ci in range(1, len(bounds)):
            prev_end = last_play_ends[ci - 1]
            next_arr = first_arrs[ci]
            if prev_end is not None and next_arr is not None:
                clause_margins.append(
                    {
                        "clause": ci,
                        "prev_play_end_ms": round(prev_end, 1),
                        "next_first_arrival_ms": round(next_arr, 1),
                        "arrival_margin_ms": round(prev_end - next_arr, 1),
                    }
                )
    margins = [float(m["arrival_margin_ms"]) for m in clause_margins]
    return {
        "n_chunks": len(chunks),
        "total_gaps_ms": round(sum(gaps), 1),
        "max_gap_ms": round(max(gaps), 1) if gaps else 0.0,
        "n_gaps": len(gaps),
        "n_gaps_ge_30": sum(1 for g in gaps if g >= 30.0),
        "n_gaps_ge_50": sum(1 for g in gaps if g >= 50.0),
        "n_gaps_ge_100": sum(1 for g in gaps if g >= 100.0),
        "n_items_with_gaps": 1 if gaps else 0,
        "playback_end_ms": round(play_end, 1) if play_end is not None else 0.0,
        "first_chunk_arrival_ms": round(chunk_play[0][0], 1),
        "first_play_start_ms": round(chunk_play[0][1], 1),
        "clause_margins": clause_margins,
        "min_arrival_margin_ms": round(min(margins), 1) if margins else None,
        "n_clause_margins": len(margins),
    }


def enrich_probe_row(
    row: Dict[str, Any],
    meta: Dict[str, Any],
    env_txt: str,
    eligible: bool,
) -> Dict[str, Any]:
    """Build one flat metrics JSONL record for a probe turn."""
    rp = simulate_playback_from_probe(row)
    out: Dict[str, Any] = {
        "variant": meta.get("variant"),
        "sampling": meta.get("sampling"),
        "pair": meta.get("pair"),
        "order": meta.get("order"),
        "order_idx": meta.get("order_idx"),
        "cell_id": meta.get("cell_id"),
        "role": meta.get("role"),  # cold / warmup / warm / multiturn
        "turn": row.get("turn"),
        "wav": row.get("wav"),
        "env_txt": env_txt,
        "eligible": bool(eligible),
        "trigger": row.get("trigger"),
        "trigger_group": classify_trigger_group(row.get("trigger")),
        "error": row.get("error"),
        "asr_text": row.get("asr_text"),
        "llm_text": row.get("llm_text"),
        "first_clause_text": row.get("first_clause_text"),
        "asr_text_sha256": row.get("asr_text_sha256"),
        "llm_text_sha256": row.get("llm_text_sha256"),
        "pcm_sha256": row.get("pcm_sha256"),
        "pcm_bytes": row.get("pcm_bytes"),
        "pcm_chunks": row.get("pcm_chunks"),
        "clauses_seen": row.get("clauses_seen"),
        "strict_failures": None,
        "t_send0_perf": row.get("t_send0_perf"),
        "t_last_speech_perf": row.get("t_last_speech_perf"),
        "t_eos_perf": row.get("t_eos_perf"),
        "t_final_perf": row.get("t_final_perf"),
        "replay_n_chunks": rp["n_chunks"],
        "replay_n_gaps": rp["n_gaps"],
        "replay_total_gaps_ms": rp["total_gaps_ms"],
        "replay_max_gap_ms": rp["max_gap_ms"],
        "replay_n_gaps_ge_30": rp["n_gaps_ge_30"],
        "replay_n_gaps_ge_50": rp["n_gaps_ge_50"],
        "replay_n_gaps_ge_100": rp["n_gaps_ge_100"],
        "n_items_with_gaps": rp["n_items_with_gaps"],
        "min_arrival_margin_ms": rp["min_arrival_margin_ms"],
        "n_clause_margins": rp["n_clause_margins"],
        "replay_play_end_ms": rp["playback_end_ms"],
        "replay_first_chunk_arrival_ms": rp["first_chunk_arrival_ms"],
        "replay_clause_margins": rp["clause_margins"],
        "play_end_crosscheck_diff_ms": (
            round(rp["playback_end_ms"] - float(row["playback_end_rel_ms"]), 1)
            if isinstance(row.get("playback_end_rel_ms"), (int, float))
            else None
        ),
    }
    for k in PROBE_METRICS:
        if k in row:
            out[k] = row.get(k)
    # Keep any extra hash/token/history fields exposed by probe or gateway.
    for k, v in row.items():
        if k in out:
            continue
        kl = k.lower()
        if k in (
            "first_sr",
            "gen_after_first_pcm_rtf",
            "clause_audio_mismatch_ms",
            "llm_deltas_match_text",
            "delta_count",
            "llm_delta_p50_gap_ms",
            "llm_delta_max_gap_ms",
        ) or (any(s in kl for s in ("token", "prompt", "history")) and "sha" in kl):
            out[k] = v
    return out


def classify_trigger_group(trigger: Any) -> str:
    t = str(trigger or "").strip().lower()
    if not t:
        return "unknown"
    if any(x in t for x in ("strong", "terminal", "endpoint")):
        return "strong_terminal"
    if "request" in t:
        return "request"
    if any(x in t for x in ("declarative", "statement", "smart_turn")):
        return "declarative"
    if "spec_ready" in t:
        return "spec_ready"
    if "vad_hangover" in t or "hangover" in t:
        return "vad_hangover"
    if "explicit_eos" in t:
        return "explicit_eos"
    if "max_speech" in t:
        return "max_speech_len"
    if "max_wait" in t or "timeout" in t:
        return "max_wait_timeout"
    return t.split("(")[0][:40] or "other"


# ===========================================================================
# Speculative-turn (P1) adopt/waste extraction (JSONL + log lines + k=v)
# ===========================================================================
def _json_objects_in_line(line: str) -> List[Dict[str, Any]]:
    objs: List[Dict[str, Any]] = []
    dec = json.JSONDecoder()
    idx = 0
    while True:
        pos = line.find("{", idx)
        if pos < 0:
            break
        try:
            obj, end = dec.raw_decode(line[pos:])
            if isinstance(obj, dict):
                objs.append(obj)
            idx = pos + max(1, end)
        except Exception:
            idx = pos + 1
    return objs


def _flatten_obj(obj: Any, prefix: str = "") -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if not isinstance(obj, dict):
        return out
    for k, v in obj.items():
        kk = f"{prefix}{k}" if prefix else str(k)
        if isinstance(v, dict) and len(prefix) < 24:
            out.update(_flatten_obj(v, kk + "."))
        else:
            out[kk] = v
    return out


EXACT_SPEC_KEYS = {
    "spec_attempted",
    "spec_adopt",
    "spec_discard",
    "spec_state",
    "spec_waste_ms",
    "spec_lead_ms",
    "spec_launch_ts",
    "spec_launch_perf",
    "spec_adopt_ts",
    "spec_adopt_perf",
}


def _truthy_val(v: Any) -> bool:
    return _exact01(v) == 1


def _exact01(v: Any) -> Optional[int]:
    """Accept exactly 0/1 or bool (also canonical string forms); reject rates/floats."""
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, int):
        return v if v in (0, 1) else None
    if isinstance(v, float):
        return int(v) if v in (0.0, 1.0) else None
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("1", "true", "yes", "on"):
            return 1
        if s in ("0", "false", "no", "off"):
            return 0
    return None


def _num_val(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip().strip("'\""))
        except Exception:
            return None
    return None


def _spec_empty() -> Dict[str, Any]:
    return {
        "triggered": False,
        "adopted": False,
        "discarded": False,
        "waste_ms": [],
        "launch_ts": [],
        "adopt_ts": [],
        "event": None,
    }


def _spec_from_exact_mapping(m: Dict[str, Any]) -> Dict[str, Any]:
    """Exact-key-only P1 spec mapping (no substring/alias matching).

    Exact keys emitted by gateway_spec_turn.patch:
      spec_attempted (1 trigger), spec_adopt (0/1), spec_discard (0/1),
      spec_state (S1..S4), spec_waste_ms, spec_launch_ts/perf, spec_adopt_ts/perf.
    spec_adopt_rate / perf / ts / aliases are NEVER interpreted as flags.
    Waste is recorded ONLY for discarded rows (adopted 0.0 waste ignored).
    """
    res = _spec_empty()
    if "spec_attempted" in m:
        if _exact01(m.get("spec_attempted")) == 1:
            res["triggered"] = True
    if "spec_adopt" in m:
        a = _exact01(m.get("spec_adopt"))
        if a is not None:
            res["triggered"] = True
            if a == 1:
                res["adopted"] = True
            else:
                res["discarded"] = True
    if "spec_discard" in m:
        d = _exact01(m.get("spec_discard"))
        if d == 1:
            res["triggered"] = True
            res["discarded"] = True
    if "spec_state" in m:
        sv = str(m.get("spec_state") or "").strip().upper()
        if sv in ("S1", "S2", "SPEC_RUNNING", "SPEC_READY"):
            res["triggered"] = True
        elif sv in ("S3", "ADOPTED", "S3_ADOPTED"):
            res["triggered"] = True
            res["adopted"] = True
        elif sv in ("S4", "DISCARD", "DISCARDING", "S4_DISCARDING"):
            res["triggered"] = True
            res["discarded"] = True
    # Timestamps are passive metadata only; they NEVER set adopt/discard/trigger.
    for kk in ("spec_launch_ts", "spec_launch_perf"):
        if kk in m:
            n = _num_val(m.get(kk))
            if n is not None and n > 0:
                res["launch_ts"].append(n)
    for kk in ("spec_adopt_ts", "spec_adopt_perf"):
        if kk in m:
            n = _num_val(m.get(kk))
            if n is not None and n > 0:
                res["adopt_ts"].append(n)
    if "spec_waste_ms" in m:
        n = _num_val(m.get("spec_waste_ms"))
        # Waste only from discarded rows (adopted rows carry 0.0; never append).
        if res["discarded"] and n is not None and n >= 0:
            res["waste_ms"].append(float(n))
    if "spec_lead_ms" in m:
        n = _num_val(m.get("spec_lead_ms"))
        if n is not None and n > 0:
            res["event"] = f"spec_lead_ms={round(n, 2)}"
    return res


def _spec_exact_leaves(obj: Dict[str, Any]) -> Dict[str, Any]:
    flat = _flatten_obj(obj)
    out: Dict[str, Any] = {}
    for k, v in flat.items():
        leaf = str(k).split(".")[-1].lower()
        if leaf in EXACT_SPEC_KEYS:
            out[leaf] = v
    return out


def _spec_from_dict(obj: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(obj, dict):
        return _spec_empty()
    leaves = _spec_exact_leaves(obj)
    if not leaves:
        return _spec_empty()
    return _spec_from_exact_mapping(leaves)


def _spec_has_event(ev: Dict[str, Any]) -> bool:
    return bool(
        ev.get("triggered")
        or ev.get("adopted")
        or ev.get("discarded")
        or ev.get("waste_ms")
    )


def _merge_spec_event(dst: Dict[str, Any], ev: Dict[str, Any]) -> None:
    dst["triggered"] = bool(dst.get("triggered") or ev.get("triggered"))
    dst["adopted"] = bool(dst.get("adopted") or ev.get("adopted"))
    dst["discarded"] = bool(dst.get("discarded") or ev.get("discarded"))
    dst["waste_ms"].extend(ev.get("waste_ms") or [])
    dst["launch_ts"].extend(ev.get("launch_ts") or [])
    dst["adopt_ts"].extend(ev.get("adopt_ts") or [])
    if ev.get("event") and not dst.get("event"):
        dst["event"] = ev.get("event")


def extract_spec_from_text(text: str) -> Dict[str, Any]:
    """Extract P1 speculative-turn events from gateway logs (exact keys only).

    Log fallback only (prefer JSONL per turn seq when available). Gateway log
    line: `... spec_adopt=1|0 spec_lead_ms=... spec_waste_ms=...`.
    spec_adopt=0 marks triggered+discarded and records spec_waste_ms once.
    """
    triggered = 0
    adopted = 0
    discarded = 0
    waste_ms: List[float] = []
    launch_ts: List[float] = []
    adopt_ts: List[float] = []
    records: List[Dict[str, Any]] = []
    sources: List[str] = []
    for ln in text.splitlines():
        low = ln.lower()
        if not any(w in low for w in ("spec_", "spec ", "adopt", "waste", "discard")):
            continue
        line_ev = _spec_empty()
        had_json = False
        for obj in _json_objects_in_line(ln):
            ev = _spec_from_dict(obj)
            if _spec_has_event(ev):
                had_json = True
                _merge_spec_event(line_ev, ev)
                records.append({"line": ln[:400], "parsed": ev, "source": "json_in_log"})
        if not had_json:
            kv: Dict[str, str] = {}
            for k, v in _KV_RE.findall(ln):
                kl = k.strip().lower()
                if kl in EXACT_SPEC_KEYS:
                    kv[kl] = v.strip().strip("'\",")
            if kv:
                ev2 = _spec_from_exact_mapping(kv)
                if _spec_has_event(ev2):
                    _merge_spec_event(line_ev, ev2)
        if _spec_has_event(line_ev):
            if line_ev["triggered"]:
                triggered += 1
            if line_ev["adopted"]:
                adopted += 1
            if line_ev["discarded"]:
                discarded += 1
            waste_ms.extend(line_ev["waste_ms"])
            launch_ts.extend(line_ev["launch_ts"])
            adopt_ts.extend(line_ev["adopt_ts"])
            if not had_json:
                records.append(
                    {
                        "line": ln[:400],
                        "parsed": {k: v for k, v in line_ev.items() if v},
                        "source": "gateway_log",
                    }
                )
    return {
        "triggered": triggered,
        "adopted": adopted,
        "discarded": discarded,
        "waste_ms": waste_ms,
        "launch_ts": launch_ts,
        "adopt_ts": adopt_ts,
        "records": records[:100],
        "record_count": len(records),
        "sources": sources or (["gateway_log"] if triggered or adopted or discarded or waste_ms else []),
        "available": bool(triggered > 0 or adopted > 0 or discarded > 0 or waste_ms),
    }


def extract_spec_from_json_records(recs: List[Dict[str, Any]]) -> Dict[str, Any]:
    triggered = 0
    adopted = 0
    discarded = 0
    waste_ms: List[float] = []
    launch_ts: List[float] = []
    adopt_ts: List[float] = []
    records: List[Dict[str, Any]] = []
    turn_map: Dict[str, Dict[str, Any]] = {}
    seen: set = set()
    dup_skipped = 0
    for obj in recs:
        if not isinstance(obj, dict):
            continue
        ev = _spec_from_dict(obj)
        if not _spec_has_event(ev):
            continue
        # Deduplicate per turn seq (preferred), then turn index, else exact raw row.
        dk = None
        if "seq" in obj and obj.get("seq") is not None:
            dk = ("seq", str(obj.get("seq")))
        else:
            for tk in ("turn", "turn_idx", "turn_index", "local_turn", "turn_no"):
                if tk in obj and obj.get(tk) is not None:
                    dk = ("turn", str(obj.get(tk)))
                    break
        if dk is None:
            dk = ("raw", json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str))
        if dk in seen:
            dup_skipped += 1
            continue
        seen.add(dk)
        if ev["triggered"]:
            triggered += 1
        if ev["adopted"]:
            adopted += 1
        if ev["discarded"]:
            discarded += 1
        waste_ms.extend(ev["waste_ms"])
        launch_ts.extend(ev["launch_ts"])
        adopt_ts.extend(ev["adopt_ts"])
        records.append({"record": obj, "parsed": ev})
        for tk in ("turn", "turn_idx", "turn_index", "local_turn", "turn_no"):
            if tk in obj:
                turn_map[str(obj[tk])] = {
                    "adopted": bool(ev["adopted"]),
                    "discarded": bool(ev["discarded"]),
                    "triggered": bool(ev["triggered"]),
                    "waste_ms": ev["waste_ms"],
                    "seq": obj.get("seq"),
                }
                break
    return {
        "triggered": triggered,
        "adopted": adopted,
        "discarded": discarded,
        "waste_ms": waste_ms,
        "launch_ts": launch_ts,
        "adopt_ts": adopt_ts,
        "records": records[:100],
        "record_count": len(records),
        "duplicates_skipped": dup_skipped,
        "turn_map": turn_map,
        "sources": ["jsonl"] if records else [],
        "available": bool(triggered > 0 or adopted > 0 or discarded > 0 or waste_ms),
    }


def merge_spec_summaries(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "triggered": 0,
        "adopted": 0,
        "discarded": 0,
        "waste_ms": [],
        "launch_ts": [],
        "adopt_ts": [],
        "records": [],
        "turn_map": {},
        "sources": [],
        "available": False,
    }
    seen_src = set()
    for it in items or []:
        if not isinstance(it, dict):
            continue
        out["triggered"] += int(it.get("triggered") or 0)
        out["adopted"] += int(it.get("adopted") or 0)
        out["discarded"] += int(it.get("discarded") or 0)
        out["waste_ms"].extend(float(x) for x in (it.get("waste_ms") or []))
        out["launch_ts"].extend(float(x) for x in (it.get("launch_ts") or []))
        out["adopt_ts"].extend(float(x) for x in (it.get("adopt_ts") or []))
        if len(out["records"]) < 100:
            out["records"].extend((it.get("records") or [])[: 100 - len(out["records"])])
        out["turn_map"].update(it.get("turn_map") or {})
        for s in it.get("sources") or []:
            if s not in seen_src:
                seen_src.add(s)
                out["sources"].append(s)
        if it.get("available"):
            out["available"] = True
    return out


def finalize_spec_summary(spec: Dict[str, Any]) -> Dict[str, Any]:
    s = dict(spec)
    w = [float(x) for x in (s.get("waste_ms") or [])]
    trig = int(s.get("triggered") or 0)
    adopted = int(s.get("adopted") or 0)
    s["waste_ms_n"] = len(w)
    s["waste_ms_pcts"] = pcts(w) if w else {}
    s["waste_ms_p90"] = (pcts(w).get("p90") if w else None)
    s["adopt_rate"] = round(adopted / trig, 4) if trig > 0 else None
    s["adopt_rate_denominator"] = "triggered"
    s["waste_ms"] = [round(x, 2) for x in w[:200]]
    return s


# ===========================================================================
# Env.txt + metrics JSONL writers
# ===========================================================================
def build_env_text(env: Dict[str, str], header: str = "") -> str:
    prefixes = (
        "VAD",
        "CLAUSE",
        "LLM",
        "SMART",
        "TTS",
        "GW",
        "SPEC",
        "ASR",
        "APXINF",
        "NX_STACK",
        "PORT",
        "MALLOC",
        "QWEN3",
        "STACK_",
    )
    keys = [
        k
        for k in env.keys()
        if str(k).startswith(prefixes) or str(k) in ("LLM_BIN",)
    ]
    lines = []
    if header:
        for h in header.splitlines():
            lines.append("# " + h.replace("\n", " "))
    for k in sorted(keys):
        v = str(env.get(k, "")).replace("\n", "\\n")
        lines.append(f"{k}={v}")
    if not keys:
        lines.append("# (no matching env keys)")
    return "\n".join(lines) + "\n"


def write_env_txt(path: str, env: Dict[str, str], header: str = "") -> Dict[str, Any]:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    text = build_env_text(env, header=header)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)
    return {"path": path, "bytes": len(text.encode("utf-8")), "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def env_txt_eligible(path: str) -> bool:
    """Eligible only if env.txt exists, non-empty, and has >=1 KEY=VALUE line (not header-only)."""
    try:
        if not (os.path.isfile(path) and os.path.getsize(path) > 0):
            return False
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                s = ln.strip()
                if not s or s.startswith("#"):
                    continue
                if "=" in s and s.split("=", 1)[0].strip():
                    return True
        return False
    except Exception:
        return False


class MetricsWriter:
    def __init__(self, path: str, run_id: str):
        self.path = path
        self.run_id = run_id
        self.seq = 0
        self.rows: List[Dict[str, Any]] = []
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(self.path, "w", encoding="utf-8"):
            pass

    def append(self, rec: Dict[str, Any]) -> Dict[str, Any]:
        self.seq += 1
        out = {"seq": self.seq, "run_id": self.run_id, "ts": utc_iso()}
        out.update(rec)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(out, ensure_ascii=False) + "\n")
        self.rows.append(out)
        return out


# ===========================================================================
# TTS exactness check (raw TCP protocol on isolated TTS stream port)
# ===========================================================================
DEFAULT_TTS_EXACT_TEXTS = {
    "short": "你好。",
    "med": "今天北京天气晴朗，气温大约二十度。",
    "long": "请帮我查询一下明天上海的天气预报，看看需不需要带伞。",
    "xlong": (
        "根据最新的气象预报，未来三天华北地区将有一次明显的降温过程，"
        "部分地区还会伴有小雨和四级左右的偏北风，请大家注意及时增添衣物并做好出行安排。"
    ),
}
TTS_GRID_KEYS = ("APXINF_TTS_I8_GRID", "APXINF_TTS_BF16_GRID")


def _recv_exact(sock: socket.socket, n: int) -> Optional[bytes]:
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except socket.timeout:
            return None
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def tts_synthesize(port: int, text: str, timeout: float = 120.0) -> Dict[str, Any]:
    import struct

    t0 = time.perf_counter()
    pcm = bytearray()
    frames = 0
    first_ms = None
    err = None
    s = None
    try:
        s = socket.create_connection(("127.0.0.1", int(port)), timeout=5.0)
        s.settimeout(timeout)
        s.sendall((json.dumps({"text": text}, ensure_ascii=False) + "\n").encode("utf-8"))
        while True:
            hdr = _recv_exact(s, 4)
            if hdr is None:
                if not pcm:
                    err = "empty_or_header_eof"
                break
            (ln,) = struct.unpack("<I", hdr)
            if ln == 0:
                break
            if ln > 50_000_000:
                err = f"frame_too_large:{ln}"
                break
            data = _recv_exact(s, ln)
            if data is None:
                err = "payload_eof"
                break
            if first_ms is None:
                first_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            pcm.extend(data)
            frames += 1
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            if s is not None:
                s.close()
        except Exception:
            pass
    raw = bytes(pcm)
    return {
        "text": text,
        "pcm": raw,
        "pcm_sha256": hashlib.sha256(raw).hexdigest(),
        "pcm_bytes": len(raw),
        "frames": frames,
        "first_ms": first_ms,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "error": err,
    }


def load_tts_exact_texts(args: argparse.Namespace) -> Tuple[Dict[str, str], Optional[str]]:
    path = getattr(args, "tts_exact_texts_file", None)
    if not path:
        return dict(DEFAULT_TTS_EXACT_TEXTS), None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            obj = json.load(fh)
    except Exception as exc:
        return {}, f"cannot read --tts-exact-texts-file {path}: {exc}"
    if isinstance(obj, list):
        labels = ["short", "med", "long", "xlong"]
        if len(obj) != 4:
            return {}, f"tts exact texts list must have 4 entries (short/med/long/xlong), got {len(obj)}"
        return {labels[i]: str(obj[i]) for i in range(4)}, None
    if isinstance(obj, dict):
        need = ["short", "med", "long", "xlong"]
        missing = [k for k in need if k not in obj or not str(obj[k]).strip()]
        if missing:
            return {}, f"tts exact texts dict missing/empty labels: {missing}"
        return {k: str(obj[k]) for k in need}, None
    return {}, "tts exact texts JSON must be a list of 4 strings or dict with short/med/long/xlong"


def has_tts_grid_env(tts_env: Dict[str, str]) -> bool:
    for k in tts_env or {}:
        ku = str(k).upper()
        if ku in TTS_GRID_KEYS or "TTS_I8_GRID" in ku or "TTS_BF16_GRID" in ku:
            return True
    return False


def run_tts_grid_exactness_check(
    cm: StackManager,
    args: argparse.Namespace,
    ctx: Dict[str, Any],
    baseline_app_dir: str,
    baseline_extra: Dict[str, str],
    candidate_app_dir: str,
    candidate_extra: Dict[str, str],
    label: str,
) -> Dict[str, Any]:
    """In-run all-4 (short/med/long/xlong incl. med) PCM/SHA exactness check.

    Baseline TTS config is synthesized first, then candidate (grid) config.
    Requires byte-identical PCM and equal sha256 for all 4 texts. On any
    mismatch/error the caller falls back to BUCKETS2-only before timing.
    """
    texts, terr = load_tts_exact_texts(args)
    arts = os.path.join(ctx["art_dir"], "tts_exact_check", label)
    os.makedirs(arts, exist_ok=True)
    result: Dict[str, Any] = {
        "label": label,
        "ts": utc_iso(),
        "baseline_app_dir": baseline_app_dir,
        "baseline_extra": baseline_extra,
        "candidate_app_dir": candidate_app_dir,
        "candidate_extra": candidate_extra,
        "texts": {},
        "passed": False,
    }
    if terr:
        result["error"] = terr
        return result
    # Ensure baseline TTS
    cur_tts_extra = dict(cm.tts_key[1]) if cm.tts_key else {}
    cur_tts_app = cm.service_app_dir.get("tts") or ""
    base_tuple = tuple(sorted((baseline_extra or {}).items()))
    baseline_code = md5_file(os.path.join(baseline_app_dir, "workers", "qwen3_tts_server.py"))
    cur_code = md5_file(os.path.join(cur_tts_app, "workers", "qwen3_tts_server.py")) if cur_tts_app else None
    if cur_tts_extra != tuple(sorted(baseline_extra or {})) or (
        baseline_code and cur_code and baseline_code != cur_code
    ):
        emit(f"[p1_ab] tts exact-check: restarting TTS -> baseline extra={baseline_extra}")
        cm.restart_tts(dict(baseline_extra or {}), baseline_app_dir)
        cur_tts_app = baseline_app_dir
        cur_tts_extra = dict(baseline_extra or {})
    port = int(cm.cfg["PORT_TTS"])
    baseline: Dict[str, Dict[str, Any]] = {}
    for name, text in texts.items():
        r = tts_synthesize(port, text, timeout=float(args.timeout))
        fn = os.path.join(arts, f"baseline_{name}.pcm")
        with open(fn, "wb") as fh:
            fh.write(r["pcm"])
        baseline[name] = {
            "pcm_sha256": r["pcm_sha256"],
            "pcm_bytes": r["pcm_bytes"],
            "frames": r["frames"],
            "first_ms": r["first_ms"],
            "error": r["error"],
            "pcm_file": fn,
        }
    # Switch to candidate TTS config
    emit(f"[p1_ab] tts exact-check: restarting TTS -> candidate extra={candidate_extra}")
    cm.restart_tts(dict(candidate_extra or {}), candidate_app_dir)
    all_ok = True
    for name, text in texts.items():
        r = tts_synthesize(port, text, timeout=float(args.timeout))
        fn = os.path.join(arts, f"candidate_{name}.pcm")
        with open(fn, "wb") as fh:
            fh.write(r["pcm"])
        b = baseline[name]
        exact = (
            r["error"] is None
            and b.get("error") is None
            and r["pcm_sha256"] == b["pcm_sha256"]
            and r["pcm_bytes"] == b["pcm_bytes"]
            and r["pcm_bytes"] > 0
        )
        if not exact:
            all_ok = False
        result["texts"][name] = {
            "text": text,
            "baseline": b,
            "candidate": {
                "pcm_sha256": r["pcm_sha256"],
                "pcm_bytes": r["pcm_bytes"],
                "frames": r["frames"],
                "first_ms": r["first_ms"],
                "error": r["error"],
                "pcm_file": fn,
            },
            "exact": bool(exact),
        }
    result["passed"] = bool(all_ok and all(result["texts"][k]["exact"] for k in ("short", "med", "long", "xlong")))
    result["med_explicitly_checked"] = True
    write_json(os.path.join(arts, "result.json"), result)
    return result


# ===========================================================================
# Variant switching (stack started once; gateway restart per cell; worker
# restarts only when model env / worker code changes; TTS clean check)
# ===========================================================================
def effective_worker_extra(cfg: Dict[str, Any], variant_env: Dict[str, str]) -> Dict[str, str]:
    """Return only env overrides that differ from base stack config values."""
    out: Dict[str, str] = {}
    for k, v in (variant_env or {}).items():
        base = cfg.get(k)
        if base is not None and str(base) == str(v):
            continue
        out[str(k)] = str(v)
    return out


def _worker_hash(app_dir: str, rel: str) -> Optional[str]:
    return md5_file(os.path.join(app_dir, rel))


def switch_variant(
    cm: StackManager,
    variant: Dict[str, Any],
    app_info: Dict[str, Any],
    plan_env: Dict[str, str],
    args: argparse.Namespace,
    ctx: Dict[str, Any],
    fresh_gateway: bool = True,
) -> Dict[str, Any]:
    res: Dict[str, Any] = {
        "variant": variant["id"],
        "events": [],
        "tts_exact_check": None,
        "tts_grid_fallback": False,
        "tts_clean_before": None,
        "tts_clean_after": None,
    }
    app_dir = app_info["path"]
    # --- TTS env / code ---
    tts_extra = effective_worker_extra(cm.cfg, variant.get("tts_env") or {})
    tts_app = app_dir
    # Grid overrides require explicit in-run all-4 exactness check incl. med.
    if has_tts_grid_env(tts_extra):
        check_key = json.dumps(tts_extra, sort_keys=True)
        cache = ctx.setdefault("tts_grid_checks", {})
        if check_key not in cache:
            a_info = ctx["apps_info"]["A"]
            a_variant = ctx["variant_by_id"]["A"]
            base_extra = effective_worker_extra(cm.cfg, a_variant.get("tts_env") or {})
            # Baseline TTS is prefill buckets=2-only (strip grid keys if any).
            base_extra_nogrid = {
                k: v for k, v in base_extra.items() if not has_tts_grid_env({k: v})
            }
            chk = run_tts_grid_exactness_check(
                cm,
                args,
                ctx,
                baseline_app_dir=a_info["path"],
                baseline_extra=base_extra_nogrid,
                candidate_app_dir=app_dir,
                candidate_extra=tts_extra,
                label=f"grid_{variant['id']}_{len(cache) + 1}",
            )
            cache[check_key] = chk
        chk = cache[check_key]
        res["tts_exact_check"] = chk
        if not chk.get("passed"):
            if getattr(args, "tts_grid_fallback", True):
                res["tts_grid_fallback"] = True
                res["events"].append(
                    {
                        "event": "tts_grid_fallback_to_buckets2",
                        "reason": "in-run all-4 incl. med exactness check failed",
                        "check": chk,
                    }
                )
                emit(
                    f"[p1_ab] WARNING variant {variant['id']}: TTS grid exactness check failed "
                    f"-> falling back to PREFILL_GRAPH_BUCKETS=2 only (no grid overrides)"
                )
                tts_extra = {
                    k: v
                    for k, v in tts_extra.items()
                    if not has_tts_grid_env({k: v})
                }
            else:
                raise StackError(
                    f"variant {variant['id']} TTS grid exactness check failed and fallback disabled"
                )
    res["tts_extra"] = dict(tts_extra)
    # Soft clean check on existing TTS before switching.
    clean_before = cm.tts_soft_clean_check()
    res["tts_clean_before"] = clean_before
    cur_tts_extra = tuple(sorted(cm.tts_key[1])) if cm.tts_key else ()
    want_tts_extra = tuple(sorted(tts_extra.items()))
    cur_tts_app = cm.service_app_dir.get("tts") or ""
    cur_tts_code = _worker_hash(cur_tts_app, "workers/qwen3_tts_server.py") if cur_tts_app else None
    want_tts_code = _worker_hash(app_dir, "workers/qwen3_tts_server.py")
    need_tts_restart = bool(
        cur_tts_extra != want_tts_extra
        or (cur_tts_code and want_tts_code and cur_tts_code != want_tts_code)
        or not clean_before.get("clean")
        or getattr(args, "restart_tts_between_variants", False)
    )
    if need_tts_restart:
        t0 = time.perf_counter()
        info = cm.restart_tts(tts_extra, tts_app)
        res["events"].append(
            {
                "event": "restart_tts",
                "elapsed_s": round(time.perf_counter() - t0, 2),
                "extra": tts_extra,
                "info": {k: v for k, v in info.items() if k in ("pid", "ready_s", "restart_s")},
            }
        )
    else:
        res["events"].append({"event": "reuse_tts"})
    # --- LLM env ---
    llm_extra = effective_worker_extra(cm.cfg, variant.get("llm_env") or {})
    res["llm_extra"] = dict(llm_extra)
    cur_llm_extra = tuple(sorted(cm.llm_key[1])) if cm.llm_key else ()
    want_llm_extra = tuple(sorted(llm_extra.items()))
    if cur_llm_extra != want_llm_extra:
        t0 = time.perf_counter()
        info = cm.restart_llm(llm_extra, app_dir)
        res["events"].append(
            {
                "event": "restart_llm",
                "elapsed_s": round(time.perf_counter() - t0, 2),
                "extra": llm_extra,
                "info": {k: v for k, v in info.items() if k in ("pid", "ready_s", "restart_s")},
            }
        )
    else:
        res["events"].append({"event": "reuse_llm"})
    # --- ASR code hash (env is fixed) ---
    cur_asr_app = cm.service_app_dir.get("asr") or ""
    cur_asr_code = _worker_hash(cur_asr_app, "workers/asr_worker.py") if cur_asr_app else None
    want_asr_code = _worker_hash(app_dir, "workers/asr_worker.py")
    if cur_asr_code and want_asr_code and cur_asr_code != want_asr_code:
        t0 = time.perf_counter()
        info = cm.restart_asr({}, app_dir)
        res["events"].append(
            {
                "event": "restart_asr",
                "elapsed_s": round(time.perf_counter() - t0, 2),
                "info": {k: v for k, v in info.items() if k in ("pid", "ready_s", "restart_s")},
            }
        )
    # --- Gateway (gateway-only env/code changes; restart per cell for clean state)
    gw_extra = dict(variant.get("env") or {})
    gw_extra.update(plan_env or {})
    res["gateway_extra"] = dict(gw_extra)
    gw_key = (app_dir, tuple(sorted(gw_extra.items())))
    need_gw_restart = bool(
        fresh_gateway
        or cm.gateway_key != gw_key
        or int(ctx.get("probes_run", 0)) > 0
    )
    if need_gw_restart:
        t0 = time.perf_counter()
        info = cm.restart_gateway(gw_extra, app_dir)
        res["events"].append(
            {
                "event": "restart_gateway",
                "elapsed_s": round(time.perf_counter() - t0, 2),
                "extra": gw_extra,
                "info": {k: v for k, v in info.items() if k in ("pid", "ready_s", "restart_s")},
            }
        )
    else:
        res["events"].append({"event": "reuse_gateway"})
    # Log offset reset for gateway already done in start_gateway; reset tts
    # offset at cell start so TTS delta covers this cell only.
    try:
        sz = os.path.getsize(cm.log_path("tts"))
        cm.log_offsets["tts"] = sz
    except Exception:
        cm.log_offsets["tts"] = 0
    clean_after = cm.tts_soft_clean_check()
    res["tts_clean_after"] = clean_after
    health = cm.require_healthy()
    res["health"] = health
    cm.events.append({"ts": utc_iso(), "event": "switch_variant", "variant": variant["id"], "events": [e.get("event") for e in res["events"]]})
    return res


# ===========================================================================
# Input path / config / preflight helpers
# ===========================================================================
def resolve_input_paths(args: argparse.Namespace) -> Dict[str, Any]:
    script_dir = os.path.dirname(os.path.abspath(__file__))
    out: Dict[str, Any] = {"script_dir": script_dir, "blockers": [], "warnings": []}

    def pick(explicit: Optional[str], candidates: List[Optional[str]], what: str, required: bool = True) -> Optional[str]:
        if explicit:
            if os.path.exists(explicit):
                return os.path.abspath(explicit)
            out["blockers"].append(f"{what} explicit path missing: {explicit}")
            return None
        for c in candidates:
            if c and os.path.exists(c):
                return os.path.abspath(c)
        if required:
            out["blockers"].append(
                f"{what} not found (tried: {[c for c in candidates if c]})"
            )
        return None

    # Local/staged candidates only. NEVER fall back to live /home/.../nx_stack/app.
    out["base_app"] = pick(
        getattr(args, "base_app", None),
        [
            os.path.join(script_dir, "app_base"),
            "/tmp/nx_app_copy/app",
        ],
        "clean app_base",
    )
    out["patch_gateway"] = pick(
        getattr(args, "patch_gateway", None),
        [
            os.path.join(script_dir, "patches", "gateway_session_orchestrator.patch"),
            "/tmp/nx_app_copy/gateway_session_orchestrator.patch",
        ],
        "gateway_session_orchestrator.patch",
    )
    out["patch_asr"] = pick(
        getattr(args, "patch_asr", None),
        [
            os.path.join(script_dir, "patches", "asr_worker_raw_pcm.patch"),
            "/tmp/nx_app_copy/asr_worker_raw_pcm.patch",
        ],
        "asr_worker_raw_pcm.patch",
    )
    out["patch_spec_turn"] = pick(
        getattr(args, "patch_spec_turn", None),
        [
            os.path.join(script_dir, "patches", "gateway_spec_turn.patch"),
            "/tmp/nx_e2e_p1/gateway_spec_turn.patch",
        ],
        "gateway_spec_turn.patch",
        required=False,
    )
    out["patch_llm_hold"] = pick(
        getattr(args, "patch_llm_hold", None),
        [
            os.path.join(script_dir, "patches", "gateway_llm_hold.patch"),
            "/tmp/nx_e2e_p1/gateway_llm_hold.patch",
        ],
        "gateway_llm_hold.patch",
        required=False,
    )
    out["patch_clause_split"] = pick(
        getattr(args, "patch_clause_split", None),
        [
            os.path.join(script_dir, "patches", "gateway_clause_split.patch"),
            "/tmp/nx_e2e_p1/gateway_clause_split.patch",
        ],
        "gateway_clause_split.patch",
        required=False,
    )
    out["patch_text_endpoint"] = pick(
        getattr(args, "patch_text_endpoint", None),
        [
            os.path.join(script_dir, "patches", "gateway_text_endpoint.patch"),
            "/tmp/nx_e2e_p1/gateway_text_endpoint.patch",
        ],
        "gateway_text_endpoint.patch",
        required=False,
    )
    out["probe"] = pick(
        getattr(args, "probe", None),
        [
            os.path.join(script_dir, "nx_system_probe.py"),
            "/tmp/nx_app_copy/nx_system_probe.py",
        ],
        "nx_system_probe.py",
    )
    out["sysmon"] = pick(
        getattr(args, "sysmon", None),
        [
            os.path.join(script_dir, "nx_sysmon.py"),
            os.path.join(script_dir, "nx_readonly", "nx_sysmon.py"),
            SYSMON_PATH,
        ],
        "nx_sysmon.py",
    )
    out["mem_ledger"] = pick(
        getattr(args, "mem_ledger", None),
        [
            os.path.join(script_dir, "mem_ledger.py"),
            os.path.join(script_dir, "nx_readonly", "mem_ledger.py"),
            MEM_LEDGER_PATH,
        ],
        "mem_ledger.py",
    )
    # wavs
    wavs = list(getattr(args, "wav", None) or [])
    if not wavs:
        wavs = [E2E_WAV]
    out["wavs"] = wavs
    mt_wav = getattr(args, "multi_turn_wav", None) or ASR_WAV_2S
    out["multi_turn_wav"] = mt_wav
    return out


def resolve_wavs_for_execute(input_paths: Dict[str, Any], args: argparse.Namespace, is_local_dry: bool) -> Tuple[List[str], List[str]]:
    errs: List[str] = []
    warns: List[str] = []
    wavs = list(input_paths["wavs"])
    for w in wavs:
        if not os.path.isfile(w):
            if is_local_dry:
                warns.append(f"wav missing locally (dry-run warning): {w}")
            else:
                errs.append(f"wav file missing: {w}")
    if args.multi_turn:
        mw = input_paths["multi_turn_wav"]
        if not os.path.isfile(mw):
            if is_local_dry:
                warns.append(f"multi-turn wav missing locally (dry-run): {mw}")
            else:
                errs.append(f"multi-turn wav missing: {mw}")
    return wavs, errs, warns


def build_cfg_and_env(args: argparse.Namespace) -> Tuple[Dict[str, Any], Dict[str, str], Dict[str, str], Dict[str, str]]:
    raw_env = dict(os.environ)
    raw_env.update(cli_env_overrides(args))
    extra_llm = parse_kv_env_arg(getattr(args, "extra_llm_env", None))
    extra_tts = parse_kv_env_arg(getattr(args, "extra_tts_env", None))
    raw_env.update(extra_llm)
    raw_env.update(extra_tts)
    cfg = resolve_config(raw_env)
    for k, v in extra_llm.items():
        cfg[k] = str(v)
    for k, v in extra_tts.items():
        cfg[k] = str(v)
    # Ensure deterministic model defaults expected by caller wrapper.
    if not extra_llm and "APXINF_LLM_WARM_BUCKETS" not in raw_env:
        cfg["APXINF_LLM_WARM_BUCKETS"] = cfg.get("APXINF_LLM_WARM_BUCKETS") or "1"
    return cfg, raw_env, extra_llm, extra_tts


def preflight(
    args: argparse.Namespace,
    cfg: Dict[str, Any],
    input_paths: Dict[str, Any],
    variants: List[Dict[str, Any]],
    mode: str,
) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    checks: Dict[str, Any] = {}
    on_nx = os.path.isdir(APXOPT)
    execute_like = mode in ("execute", "smoke")
    # Inputs
    for k in (
        "base_app",
        "patch_gateway",
        "patch_asr",
        "probe",
        "sysmon",
        "mem_ledger",
    ):
        if not input_paths.get(k):
            errors.append(f"missing input: {k}")
    if input_paths.get("base_app"):
        base = input_paths["base_app"]
        for rel in (
            "gateway/app.py",
            "gateway/session_orchestrator.py",
            "gateway/turn_detector.py",
            "workers/asr_worker.py",
            "workers/qwen3_tts_server.py",
            "python/apxinf/policies/impls/qwen3_asr.py",
        ):
            if not os.path.exists(os.path.join(base, rel)):
                errors.append(f"app_base missing required file: {rel} ({base})")
    # Spec patch needed if any selected variant includes it
    need_spec = any("spec_turn" in (v.get("patches") or []) for v in variants)
    if need_spec and not input_paths.get("patch_spec_turn"):
        errors.append(
            "gateway_spec_turn.patch missing (needed by selected variants; supply --patch-spec-turn or stage bundle)"
        )
    # Env / lock
    if execute_like:
        if os.environ.get("NX_SYSTEM_UNDER_LOCK") != "1":
            errors.append("NX_SYSTEM_UNDER_LOCK=1 is required (run inside nx_locked.sh)")
        checks["on_nx"] = on_nx
        if not on_nx:
            errors.append(f"execute mode requires NX workspace {APXOPT}")
        for f in (
            os.path.join(STACK_DIR, "start_stack.sh"),
            os.path.join(STACK_DIR, "config.env"),
        ):
            if not os.path.isfile(f):
                errors.append(f"stack harness file missing: {f}")
        nx_py = cfg.get("NX_STACK_PY") or ""
        if not (os.path.isfile(nx_py) and os.access(nx_py, os.X_OK)):
            errors.append(f"NX_STACK_PY missing/not executable: {nx_py}")
        # Production detection is READ-ONLY and NEVER blocks: NX production stack
        # is expected live on 8100-8104; record snapshot as WARN only. We never
        # touch/kill/read it; only our isolated 18400-18404 ports must be free.
        prod = production_detected()
        checks["production"] = prod
        if prod.get("detected"):
            warnings.append(
                "production-like stack detected (expected; read-only snapshot, NOT blocking): "
                + "; ".join(prod.get("reasons") or [])
            )
        ports: Dict[str, Any] = {}
        for k, p in ISOLATED_PORTS.items():
            free = is_port_free(int(p))
            ports[k] = {"port": int(p), "free": free}
            if not free:
                errors.append(f"isolated port busy: {k}={p} (refusing preflight)")
        checks["ports"] = ports
        # cfg values
        cfg_check = {
            "LLM_BIN": cfg.get("LLM_BIN"),
            "LLM_MODEL_DIR": cfg.get("LLM_MODEL_DIR"),
            "TTS_LIB_DIR": cfg.get("TTS_LIB_DIR"),
            "TTS_MODEL_DIR": cfg.get("TTS_MODEL_DIR"),
            "TTS_VOICEPACK": cfg.get("TTS_VOICEPACK"),
            "ASR_SO_DIR": cfg.get("ASR_SO_DIR"),
            "ASR_MODEL_DIR": cfg.get("ASR_MODEL_DIR"),
            "ASR_TOKENIZER_DIR": cfg.get("ASR_TOKENIZER_DIR"),
            "SMART_TURN_ONNX": cfg.get("SMART_TURN_ONNX"),
        }
        checks["cfg"] = cfg_check
        if not (os.path.isfile(str(cfg.get("LLM_BIN") or "")) and os.access(str(cfg.get("LLM_BIN")), os.X_OK)):
            errors.append(f"LLM_BIN missing/not executable: {cfg.get('LLM_BIN')}")
        for key, is_dir in (
            ("LLM_MODEL_DIR", True),
            ("TTS_MODEL_DIR", True),
            ("TTS_VOICEPACK", True),
            ("ASR_MODEL_DIR", True),
        ):
            if not os.path.isdir(str(cfg.get(key) or "")):
                errors.append(f"{key} dir missing: {cfg.get(key)}")
        for key, rel in (
            ("TTS_LIB_DIR", "apxinf_py.so"),
            ("ASR_SO_DIR", "apxinf_py.so"),
            ("ASR_TOKENIZER_DIR", "tokenizer.json"),
        ):
            fp = os.path.join(str(cfg.get(key) or ""), rel)
            if not os.path.isfile(fp):
                errors.append(f"{key} missing {rel}: {fp}")
        sm = str(cfg.get("SMART_TURN_ONNX") or "")
        if not (sm and os.access(sm, os.R_OK)):
            errors.append(f"SMART_TURN_ONNX missing/unreadable: {sm}")
        # Run dir / final dir guards
        ferr = validate_final_dir(args.final_dir)
        if ferr:
            errors.append(ferr)
        if not valid_run_id(str(args.run_id or "")):
            errors.append(f"invalid run-id: {args.run_id!r}")
    else:
        # Dry-run: if on NX still do read-only port/prod checks and report.
        if on_nx:
            prod = production_detected()
            checks["production"] = prod
            if prod.get("detected"):
                warnings.append("production-like stack detected (dry-run warning): " + "; ".join(prod.get("reasons") or []))
            ports = {}
            for k, p in ISOLATED_PORTS.items():
                free = is_port_free(int(p))
                ports[k] = {"port": int(p), "free": free}
                if not free:
                    warnings.append(f"isolated port busy (dry-run warning): {k}={p}")
            checks["ports"] = ports
        else:
            warnings.append("local dry-run: NX production/port/storage checks skipped (not on NX)")
    # wavs
    wavs, werrs, wwarns = resolve_wavs_for_execute(input_paths, args, is_local_dry=not execute_like)
    errors.extend(werrs)
    warnings.extend(wwarns)
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
        "wavs": wavs,
    }


# ===========================================================================
# Gateway metrics JSONL ingest (if new patch writes a file)
# ===========================================================================
def ingest_gateway_jsonl(ctx: Dict[str, Any], cell_dir: str, label: str) -> Dict[str, Any]:
    sink = os.path.join(ctx["run_dir"], "gateway_metrics.jsonl")
    cell_sink = os.path.join(cell_dir, f"{label}_gateway_metrics.jsonl")
    offsets = ctx.setdefault("gateway_jsonl_offsets", {})
    roots = [ctx.get("stack_run_dir") or "", ctx.get("work_dir") or ""]
    skip_prefix = os.path.abspath(os.path.join(ctx["run_dir"], "cells"))
    files: List[str] = []
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            if os.path.abspath(dirpath).startswith(os.path.join(ctx["work_dir"], "apps")):
                dirnames[:] = []
                continue
            if os.path.abspath(dirpath).startswith(skip_prefix):
                dirnames[:] = []
                continue
            for fn in filenames:
                if not fn.endswith(".jsonl"):
                    continue
                p = os.path.join(dirpath, fn)
                if os.path.abspath(p) in (
                    os.path.abspath(ctx["metrics_path"]),
                    os.path.abspath(sink),
                ):
                    continue
                files.append(p)
    recs: List[Dict[str, Any]] = []
    raw_lines: List[str] = []
    for p in sorted(set(files)):
        try:
            size = os.path.getsize(p)
        except Exception:
            continue
        off = int(offsets.get(p, 0))
        if size < off:
            off = 0
        try:
            with open(p, "rb") as fh:
                fh.seek(off)
                data = fh.read()
            offsets[p] = off + len(data)
        except Exception:
            continue
        for ln in data.decode("utf-8", errors="replace").splitlines():
            s = ln.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except Exception:
                continue
            if isinstance(obj, dict):
                recs.append(obj)
                raw_lines.append(s)
    if raw_lines:
        for dst in (sink, cell_sink):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "a", encoding="utf-8") as fh:
                for s in raw_lines:
                    fh.write(s + "\n")
    return {"records": recs, "count": len(recs), "files": sorted(set(files))}


# ===========================================================================
# Probe execution (cold/warm/smoke/multiturn)
# ===========================================================================
def run_probe(
    cm: StackManager,
    args: argparse.Namespace,
    ctx: Dict[str, Any],
    *,
    label: str,
    cell_dir: str,
    meta: Dict[str, Any],
    role: str,
    wavs: List[str],
    rounds: int,
    warmup: int,
    per_conn: int,
    json_out: str,
    log_out: str,
    save_pcm_dir: str,
) -> Dict[str, Any]:
    os.makedirs(os.path.dirname(os.path.abspath(json_out)), exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(log_out)), exist_ok=True)
    os.makedirs(save_pcm_dir, exist_ok=True)
    cm.require_healthy()
    sysmon_csv = (
        json_out[:-5] + ".sysmon.csv"
        if json_out.endswith(".json")
        else json_out + ".sysmon.csv"
    )
    max_seconds = max(60.0, 60.0 + rounds * (float(args.timeout) + 30.0))
    sysmon_proc = start_sysmon(
        sysmon_csv, interval=float(args.sysmon_interval), max_seconds=max_seconds
    )
    probe_cmd = [
        cm.cfg["NX_STACK_PY"],
        _PROBE_PATH or "/tmp/nx_app_copy/nx_system_probe.py",
        "--ws",
        f"ws://127.0.0.1:{cm.cfg['PORT_GATEWAY']}/ws/voice",
        "--rounds",
        str(rounds),
        "--warmup",
        str(warmup),
        "--per-conn",
        str(per_conn),
        "--timeout",
        str(args.timeout),
        "--strict",
        "--label",
        label,
        "--json-out",
        json_out,
        "--save-pcm-dir",
        save_pcm_dir,
    ]
    for w in wavs:
        probe_cmd.extend(["--wav", w])
    _probe_trailing = os.environ.get("PROBE_TRAILING_SILENCE_MS", "").strip()
    if _probe_trailing:
        probe_cmd.extend(["--trailing-silence-ms", _probe_trailing])
    if os.environ.get("PROBE_NO_EXPLICIT_EOS", "0") == "1":
        probe_cmd.append("--no-explicit-eos")
    env = dict(cm.base_env)
    env["NX_STACK_PY"] = cm.cfg["NX_STACK_PY"]
    t_start = time.perf_counter()
    timed_out = False
    rc = -1
    with open(log_out, "wb") as lf:
        proc = subprocess.Popen(
            probe_cmd,
            env=env,
            cwd=HARNESS_DIR if os.path.isdir(HARNESS_DIR) else "/",
            stdin=subprocess.DEVNULL,
            stdout=lf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            try:
                rc = proc.wait(timeout=max_seconds + 30.0)
            except subprocess.TimeoutExpired:
                timed_out = True
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
                rc = -9
        except BaseException:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:
                pass
            stop_sysmon(sysmon_proc)
            raise
    t_end = time.perf_counter()
    stop_sysmon(sysmon_proc)
    time.sleep(0.12)
    probe_json = read_json(json_out)
    probe_rows = (probe_json or {}).get("rows") or []
    if not isinstance(probe_rows, list):
        probe_rows = []
    strict_failures = (probe_json or {}).get("strict_failures") or []
    sysmon_rows = parse_sysmon_csv(sysmon_csv)
    clock = build_clock_stats(
        sysmon_rows, probe_rows, t_start, t_end, args, sysmon_csv
    )
    # Log deltas (gateway + tts) captured since previous offset
    gw_text = cm.read_log_delta("gateway")
    tts_text = cm.read_log_delta("tts")
    gw_log_path = os.path.join(cell_dir, "logs", f"{label}_gateway_delta.log")
    tts_log_path = os.path.join(cell_dir, "logs", f"{label}_tts_delta.log")
    os.makedirs(os.path.dirname(gw_log_path), exist_ok=True)
    with open(gw_log_path, "w", encoding="utf-8") as fh:
        fh.write(gw_text)
    with open(tts_log_path, "w", encoding="utf-8") as fh:
        fh.write(tts_text)
    gw_log = parse_gateway_log(gw_text)
    tts_log = parse_tts_log(tts_text)
    spec_log = extract_spec_from_text(gw_text)
    spec_log["sources"] = ["gateway_log"]
    ingest = ingest_gateway_jsonl(ctx, cell_dir, label)
    spec_jsonl = extract_spec_from_json_records(ingest["records"])
    if spec_jsonl.get("available"):
        spec_used = spec_jsonl
    else:
        spec_used = spec_log
    # Build metric rows
    eligible = bool(meta.get("eligible", env_txt_eligible(meta.get("env_txt") or "")))
    metric_rows: List[Dict[str, Any]] = []
    for idx, row in enumerate(probe_rows):
        tno = int(row.get("turn") or (idx + 1))
        if role == "warm":
            rrole = "warmup" if (warmup and tno <= warmup) else "warm"
        elif role == "cold":
            rrole = "cold"
        elif role == "smoke":
            rrole = "smoke"
        else:
            rrole = role
        m = dict(meta)
        m["role"] = rrole
        m["eligible"] = eligible
        rec = enrich_probe_row(row, m, meta.get("env_txt") or "", eligible)
        rec["strict_failures"] = strict_failures if idx == 0 else None
        rec["probe_label"] = label
        metric_rows.append(rec)
        ctx["metrics_writer"].append(rec)
    ctx["probes_run"] = int(ctx.get("probes_run", 0)) + 1
    return {
        "label": label,
        "role": role,
        "rc": rc,
        "timed_out": timed_out,
        "wall_s": round(t_end - t_start, 2),
        "json_out": json_out,
        "log_out": log_out,
        "sysmon_csv": sysmon_csv,
        "save_pcm_dir": save_pcm_dir,
        "rounds": rounds,
        "warmup": warmup,
        "per_conn": per_conn,
        "strict_failures": strict_failures,
        "probe_summary": (probe_json or {}).get("summary") or {},
        "probe_quality": (probe_json or {}).get("quality") or {},
        "rows_raw_count": len(probe_rows),
        "metric_rows": metric_rows,
        "clock": clock,
        "gateway_log": gw_log,
        "tts_log": tts_log,
        "spec": {
            "used": finalize_spec_summary(spec_used),
            "log": finalize_spec_summary(spec_log),
            "jsonl": finalize_spec_summary(spec_jsonl),
            "jsonl_ingest_count": ingest["count"],
            "jsonl_files": ingest["files"],
        },
        "log_tail": read_text_tail(log_out, 30) if (rc != 0 or probe_json is None) else "",
    }


# ===========================================================================
# Summary / statistics / gates
# ===========================================================================
ALL_METRIC_KEYS = sorted(
    set(
        PROBE_METRICS
        + KEY_DELTA_METRICS
        + [
            "replay_n_chunks",
            "replay_n_gaps",
            "replay_total_gaps_ms",
            "replay_max_gap_ms",
            "replay_n_gaps_ge_30",
            "replay_n_gaps_ge_50",
            "replay_n_gaps_ge_100",
            "n_items_with_gaps",
            "min_arrival_margin_ms",
            "n_clause_margins",
            "replay_play_end_ms",
            "play_end_crosscheck_diff_ms",
            "gen_after_first_pcm_rtf",
            "llm_delta_p50_gap_ms",
            "llm_delta_max_gap_ms",
            "pcm_bytes",
            "pcm_chunks",
            "clauses_seen",
            "clause_audio_mismatch_ms",
        ]
    )
)


def num_vals(rows: List[Dict[str, Any]], key: str) -> List[float]:
    out: List[float] = []
    for r in rows:
        v = r.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append(float(v))
    return out


def agg_metric_pcts(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in ALL_METRIC_KEYS:
        vals = num_vals(rows, k)
        if vals:
            out[k] = pcts(vals)
    return out


def aggregate_replay(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    n_turns = len(rows)
    n_items_with_gaps = sum(1 for r in rows if int(r.get("n_items_with_gaps") or 0) > 0)
    n_gaps = sum(int(r.get("replay_n_gaps") or 0) for r in rows)
    n_ge_30 = sum(int(r.get("replay_n_gaps_ge_30") or 0) for r in rows)
    n_ge_50 = sum(int(r.get("replay_n_gaps_ge_50") or 0) for r in rows)
    n_ge_100 = sum(int(r.get("replay_n_gaps_ge_100") or 0) for r in rows)
    total_gaps = sum(float(r.get("replay_total_gaps_ms") or 0.0) for r in rows)
    max_gaps = num_vals(rows, "replay_max_gap_ms")
    all_margins: List[float] = []
    for r in rows:
        for m in r.get("replay_clause_margins") or []:
            if isinstance(m, dict) and isinstance(m.get("arrival_margin_ms"), (int, float)):
                all_margins.append(float(m["arrival_margin_ms"]))
    min_margin = round(min(all_margins), 1) if all_margins else None
    cross = [abs(float(r["play_end_crosscheck_diff_ms"])) for r in rows if isinstance(r.get("play_end_crosscheck_diff_ms"), (int, float))]
    return {
        "N": n_turns,
        "n_items_with_gaps": n_items_with_gaps,
        "n_gaps": n_gaps,
        "n_gaps_ge_30": n_ge_30,
        "n_gaps_ge_50": n_ge_50,
        "n_gaps_ge_100": n_ge_100,
        "total_gaps_ms": round(total_gaps, 1),
        "max_gap_ms": round(max(max_gaps), 1) if max_gaps else 0.0,
        "min_arrival_margin_ms": min_margin,
        "n_clause_margins": len(all_margins),
        "arrival_margin_ms_pcts": pcts(all_margins) if all_margins else {},
        "play_end_crosscheck_max_abs_diff_ms": round(max(cross), 1) if cross else None,
        "play_end_note": "play_end only cross-validation; acceptance uses replay gaps/arrival_margin",
        "n_ge_200_note": ("N>=200" if n_turns >= 200 else f"N={n_turns}<200: exploratory; no p99/p99 gate, report p50/p90/max honestly"),
        "tail_sample_ok": bool(n_turns >= 200),
    }


def replay_gates(agg: Dict[str, Any], baseline_agg: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    margin = agg.get("min_arrival_margin_ms")
    base_margin = (baseline_agg or {}).get("min_arrival_margin_ms")
    ge80 = bool(margin is not None and float(margin) >= 80.0)
    nonneg_no_worse = bool(
        margin is not None
        and float(margin) >= 0.0
        and (base_margin is None or float(margin) >= float(base_margin) - 0.5)
    )
    evaluable = margin is not None
    no_gaps = bool(agg.get("n_items_with_gaps") == 0 and agg.get("n_gaps_ge_50") == 0)
    if not evaluable:
        status = "not_evaluable"
        pass_ = bool(no_gaps) if agg.get("n_items_with_gaps") == 0 and agg.get("n_gaps_ge_50") == 0 else False
        note = "no multi-clause arrival_margin samples in replay (single-clause turns or missing clauses); report honestly"
    else:
        pass_ = bool(no_gaps and (ge80 or nonneg_no_worse))
        status = "pass" if pass_ else "fail"
        note = "min_arrival_margin>=+80ms" if ge80 else "min_arrival_margin>=0 and no worse than baseline A"
    return {
        "status": status,
        "pass": bool(pass_),
        "n_items_with_gaps_zero": bool(agg.get("n_items_with_gaps") == 0),
        "n_gaps_ge_50_zero": bool(agg.get("n_gaps_ge_50") == 0),
        "min_arrival_margin_ge_80": bool(ge80),
        "min_arrival_margin_nonneg_no_worse_than_A": bool(nonneg_no_worse),
        "min_arrival_margin_ms": margin,
        "baseline_A_min_arrival_margin_ms": base_margin,
        "N": agg.get("N"),
        "N_ge_200_ok": bool(agg.get("tail_sample_ok")),
        "no_new_produced_minus_consumed_metric": True,
        "note": note,
    }


def aggregate_spec(cells: List[Dict[str, Any]], sampling: str, variant: str) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    jsonl_ingest = 0
    per_cell = []
    for c in cells:
        if c.get("sampling") != sampling or c.get("variant") != variant:
            continue
        sp = c.get("spec") or {}
        if sp:
            items.append(sp)
        for p in ("cold", "warm", "smoke", "multiturn"):
            pr = c.get(p)
            if isinstance(pr, dict):
                js = pr.get("spec") or {}
                if isinstance(js, dict):
                    jsonl_ingest += int(js.get("jsonl_ingest_count") or 0)
        per_cell.append(
            {
                "cell_id": c.get("cell_id"),
                "pair": c.get("pair"),
                "triggered": (sp or {}).get("triggered"),
                "adopted": (sp or {}).get("adopted"),
                "adopt_rate": (sp or {}).get("adopt_rate"),
                "waste_ms_p90": (sp or {}).get("waste_ms_p90"),
                "sources": (sp or {}).get("sources"),
            }
        )
    merged = finalize_spec_summary(merge_spec_summaries(items))
    merged["jsonl_ingest_count"] = jsonl_ingest
    merged["per_cell"] = per_cell
    if int(merged.get("triggered") or 0) == 0 and not merged.get("available"):
        merged["available"] = False
        merged["note"] = (
            "no explicit P1 spec adopt/launch/waste events found in gateway log/JSONL "
            "(cannot infer adopt_rate from ASR spec lines; failing honestly)"
        )
    else:
        merged["available"] = True
    return merged


def spec_gate(spec: Dict[str, Any], variant: Dict[str, Any]) -> Dict[str, Any]:
    v_enabled = str((variant.get("env") or {}).get("VAD_SPEC_TURN", "0")) not in ("0", "", "false", "False")
    if not v_enabled:
        return {
            "status": "not_applicable",
            "pass": True,
            "detail": "VAD_SPEC_TURN not enabled for this variant",
        }
    trig = int(spec.get("triggered") or 0)
    adopted = int(spec.get("adopted") or 0)
    rate = spec.get("adopt_rate")
    waste_p90 = spec.get("waste_ms_p90")
    available = bool(spec.get("available"))
    rate_ok = bool(rate is not None and float(rate) >= 0.8)
    # No discard => no wasted speculative work; waste_ms is only recorded on
    # discard, so p90=None with discarded==0 is a PASS, not a failure.
    discarded = int(spec.get("discarded") or 0)
    waste_n = int(spec.get("waste_ms_n") or 0)
    if trig > 0 and discarded == 0 and waste_n == 0:
        waste_ok = True
        waste_note = "no discards (adopted all triggered turns); waste_ms n/a"
    else:
        waste_ok = bool(waste_p90 is not None and float(waste_p90) <= 300.0)
        waste_note = None
    pass_ = bool(available and trig > 0 and rate_ok and waste_ok)
    reasons = []
    if not available:
        reasons.append("no explicit spec metrics parsed (run without env.txt/metrics ineligible; check patch logging keys)")
    if trig <= 0:
        reasons.append("spec_triggered=0")
    if not rate_ok:
        reasons.append(f"spec_adopt_rate={rate} (need >=0.8, adopted={adopted}/triggered={trig})")
    if not waste_ok:
        reasons.append(f"spec_waste_ms p90={waste_p90} (need <=300ms; n={spec.get('waste_ms_n')})")
    return {
        "status": "pass" if pass_ else "fail",
        "pass": bool(pass_),
        "adopt_rate": rate,
        "adopt_rate_ok": rate_ok,
        "adopt_rate_denominator": "triggered_turns",
        "triggered": trig,
        "adopted": adopted,
        "discarded": spec.get("discarded"),
        "spec_waste_ms_p90": waste_p90,
        "spec_waste_ms_pcts": spec.get("waste_ms_pcts"),
        "waste_ok": waste_ok,
        "waste_note": waste_note,
        "launch_timestamps_n": len(spec.get("launch_ts") or []),
        "adopt_timestamps_n": len(spec.get("adopt_ts") or []),
        "reasons": reasons,
    }


def cell_keys(cells: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {c.get("cell_id"): c for c in cells}


def role_rows(
    cells: List[Dict[str, Any]],
    sampling: str,
    variant: str,
    roles: Tuple[str, ...],
    require_eligible: bool = True,
    exclude_errors: bool = True,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for c in cells:
        if c.get("sampling") != sampling or c.get("variant") != variant:
            continue
        for r in c.get("rows") or []:
            if r.get("role") not in roles:
                continue
            if require_eligible and not r.get("eligible"):
                continue
            if exclude_errors and r.get("error"):
                continue
            out.append(r)
    return out


def compute_exactness(
    cells: List[Dict[str, Any]],
    sampling: str,
    variants: List[Dict[str, Any]],
    plan: Dict[str, Any],
) -> Dict[str, Any]:
    deterministic = bool(
        str(plan.get("env", {}).get("GW_LLM_TEMPERATURE", "")).strip() in ("0", "0.0")
        or plan.get("id") == "greedy"
    )
    # Build per-variant row maps from eligible cells
    maps: Dict[str, Dict[Tuple[Any, ...], Dict[str, Any]]] = {}
    for v in variants:
        vid = v["id"]
        m: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
        for c in cells:
            if c.get("sampling") != sampling or c.get("variant") != vid:
                continue
            for r in c.get("rows") or []:
                if not r.get("eligible") or r.get("error"):
                    continue
                role = r.get("role")
                stream = "cold" if role == "cold" else ("multiturn" if role == "multiturn" else ("smoke" if role == "smoke" else "warm"))
                wav = os.path.basename(str(r.get("wav") or ""))
                key = (c.get("pair"), stream, r.get("turn"), wav)
                m[key] = r
        maps[vid] = m
    a_map = maps.get("A") or {}
    per_variant: Dict[str, Any] = {}
    all_hard_ok = True
    for v in variants:
        vid = v["id"]
        if vid == "A":
            continue
        v_map = maps.get(vid) or {}
        common = sorted(set(a_map.keys()).intersection(v_map.keys()))
        unmatched = sorted(set(a_map.keys()).symmetric_difference(v_map.keys()))
        asr_mis = llm_mis = fc_mis = pcm_mis = 0
        pcm_same_n = pcm_same_mis = 0
        token_fields_compared = token_fields_mis = 0
        token_fields_available = False
        mismatches: List[Dict[str, Any]] = []
        for k in common:
            a = a_map[k]
            b = v_map[k]
            asr_ok = (a.get("asr_text") == b.get("asr_text")) and (
                a.get("asr_text_sha256") == b.get("asr_text_sha256")
            )
            llm_ok = (a.get("llm_text") == b.get("llm_text")) and (
                a.get("llm_text_sha256") == b.get("llm_text_sha256")
            )
            fc_ok = a.get("first_clause_text") == b.get("first_clause_text")
            pcm_ok = a.get("pcm_sha256") == b.get("pcm_sha256") and bool(a.get("pcm_sha256"))
            same_text = bool(asr_ok and llm_ok and fc_ok)
            if not asr_ok:
                asr_mis += 1
            if not llm_ok:
                llm_mis += 1
            if not fc_ok:
                fc_mis += 1
            if not pcm_ok:
                pcm_mis += 1
            if same_text:
                pcm_same_n += 1
                if not pcm_ok:
                    pcm_same_mis += 1
            # Optional token/prompt/history sha fields if gateway/probe exposes them
            for kk in sorted(set(a.keys()).intersection(b.keys())):
                kl = kk.lower()
                if ("token" in kl or "prompt" in kl or "history" in kl) and "sha" in kl:
                    av, bv = a.get(kk), b.get(kk)
                    if av is not None and bv is not None:
                        token_fields_available = True
                        token_fields_compared += 1
                        if av != bv:
                            token_fields_mis += 1
            if not (same_text and pcm_ok) and len(mismatches) < 12:
                mismatches.append(
                    {
                        "key": list(k),
                        "asr_exact": asr_ok,
                        "llm_exact": llm_ok,
                        "first_clause_exact": fc_ok,
                        "pcm_exact": pcm_ok,
                        "base": {
                            "asr": (a.get("asr_text") or "")[:80],
                            "llm": (a.get("llm_text") or "")[:80],
                            "pcm_sha256": a.get("pcm_sha256"),
                        },
                        "variant": {
                            "asr": (b.get("asr_text") or "")[:80],
                            "llm": (b.get("llm_text") or "")[:80],
                            "pcm_sha256": b.get("pcm_sha256"),
                        },
                    }
                )
        strict_exact = bool(
            len(common) > 0
            and not unmatched
            and asr_mis == 0
            and llm_mis == 0
            and fc_mis == 0
            and pcm_mis == 0
            and token_fields_mis == 0
        )
        # Canonical/text validity + same-turn invariants (esp. for sampled plan)
        vrows = list(v_map.values())
        inv_text_pcm_bad = 0
        inv_hash_mismatch = 0
        for rr in vrows:
            asr_t = str(rr.get("asr_text") or "")
            llm_t = str(rr.get("llm_text") or "")
            has_pcm = bool(rr.get("pcm_sha256")) or int(rr.get("pcm_bytes") or 0) > 0
            if not asr_t.strip() or not llm_t.strip() or not has_pcm:
                inv_text_pcm_bad += 1
            if rr.get("asr_text_sha256") and rr.get("asr_text_sha256") != hashlib.sha256(asr_t.encode("utf-8")).hexdigest():
                inv_hash_mismatch += 1
            if rr.get("llm_text_sha256") and rr.get("llm_text_sha256") != hashlib.sha256(llm_t.encode("utf-8")).hexdigest():
                inv_hash_mismatch += 1
        validity = {
            "rows": len(vrows),
            "empty_text_or_missing_pcm": inv_text_pcm_bad,
            "same_turn_hash_invariants_mismatch": inv_hash_mismatch,
            "pass": bool(len(vrows) > 0 and inv_text_pcm_bad == 0 and inv_hash_mismatch == 0),
        }
        if deterministic:
            # Greedy (GW_LLM_TEMPERATURE=0) is the deterministic exactness gate.
            hard_pass = bool(
                len(common) > 0
                and not unmatched
                and asr_mis == 0
                and llm_mis == 0
                and fc_mis == 0
                and pcm_mis == 0
                and token_fields_mis == 0
                and validity["pass"]
            )
            if not hard_pass:
                all_hard_ok = False
            status = "pass" if hard_pass else "fail"
        else:
            # Default sampled (temp 0.7) is stochastic: cross-run LLM text/PCM
            # equality is ADVISORY only. Report canonical/text validity +
            # same-turn invariants; never falsely fail the exactness gate.
            hard_pass = True
            status = "advisory" if validity["pass"] else "advisory_invalid"
        per_variant[vid] = {
            "deterministic_greedy": deterministic,
            "advisory_only": not deterministic,
            "matched_rows": len(common),
            "unmatched_rows": len(unmatched),
            "unmatched_sample": [list(x) for x in unmatched[:8]],
            "asr_exact": int(len(common) - asr_mis),
            "asr_mismatch": asr_mis,
            "llm_exact": int(len(common) - llm_mis),
            "llm_mismatch": llm_mis,
            "first_clause_exact": int(len(common) - fc_mis),
            "first_clause_mismatch": fc_mis,
            "pcm_exact": int(len(common) - pcm_mis),
            "pcm_mismatch": pcm_mis,
            "pcm_compared_when_same_text": pcm_same_n,
            "pcm_mismatch_when_same_text": pcm_same_mis,
            "token_history_sha_available": token_fields_available,
            "token_history_sha_compared": token_fields_compared,
            "token_history_sha_mismatch": token_fields_mis,
            "token_history_sha_note": (
                "compared gateway/probe token/prompt/history sha fields"
                if token_fields_available
                else "no token/prompt/history sha fields exposed; asr/llm text sha + pcm sha used for transcript/token exactness proxy"
            ),
            "validity": validity,
            "strict_exact": strict_exact,
            "strict_exact_enforced": bool(deterministic),
            "hard_pass": hard_pass,
            "status": status,
            "sampling_note": (
                "deterministic greedy control (GW_LLM_TEMPERATURE=0): strict ASR/LLM/first-clause/PCM-bytes sha256 equality enforced vs A"
                if deterministic
                else "default sampling (temp 0.7): stochastic; cross-run LLM/PCM equality advisory only, validity + same-turn invariants reported; exactness hard gate applies to greedy plan"
            ),
            "mismatches_sample": mismatches,
        }
    return {
        "deterministic_greedy": deterministic,
        "enforced": deterministic,
        "variants": per_variant,
        "hard_pass_all_variants": bool(all_hard_ok) if deterministic else True,
        "adopt_path_note": "rows with same key/text compared across all turns incl. adopted spec turns; strict adopt exactness = PCM sha + transcript/token sha equality vs A on greedy control",
    }


def compute_trigger_groups(
    cells: List[Dict[str, Any]], sampling: str, variants: List[Dict[str, Any]]
) -> Dict[str, Any]:
    out: Dict[str, Any] = {"variants": {}, "strong_terminal_no_regression": {}}
    base_groups: Dict[str, Any] = {}
    for v in variants:
        vid = v["id"]
        rows = role_rows(cells, sampling, vid, ("warm",))
        groups: Dict[str, Any] = {}
        exact_triggers: Dict[str, int] = {}
        for r in rows:
            g = r.get("trigger_group") or "unknown"
            t = str(r.get("trigger") or "unknown")
            exact_triggers[t] = exact_triggers.get(t, 0) + 1
            groups.setdefault(g, []).append(r)
        gstats = {}
        for g, rs in sorted(groups.items()):
            vals = num_vals(rs, "client_ttfa_ms")
            gstats[g] = {
                "n": len(rs),
                "client_ttfa_ms": pcts(vals) if vals else {},
                "trigger_raw_counts": {},
            }
            raw: Dict[str, int] = {}
            for r in rs:
                t = str(r.get("trigger") or "unknown")
                raw[t] = raw.get(t, 0) + 1
            gstats[g]["trigger_raw_counts"] = raw
        out["variants"][vid] = {
            "groups": gstats,
            "actual_triggers": exact_triggers,
            "n_warm_measured": len(rows),
        }
        if vid == "A":
            base_groups = gstats
    for v in variants:
        vid = v["id"]
        if vid == "A":
            continue
        cg = out["variants"][vid]["groups"]
        st = None
        if "strong_terminal" in cg and "strong_terminal" in base_groups:
            a_st = (base_groups.get("strong_terminal") or {}).get("client_ttfa_ms") or {}
            v_st = (cg.get("strong_terminal") or {}).get("client_ttfa_ms") or {}
            if a_st and v_st:
                dp50 = round(float(v_st["p50"]) - float(a_st["p50"]), 1)
                dp90 = round(float(v_st["p90"]) - float(a_st["p90"]), 1)
                tol50 = max(5.0, 0.02 * abs(float(a_st["p50"])))
                tol90 = max(5.0, 0.02 * abs(float(a_st["p90"])))
                st = {
                    "status": "pass" if (dp50 <= tol50 and dp90 <= tol90) else "fail",
                    "pass": bool(dp50 <= tol50 and dp90 <= tol90),
                    "delta_p50_ms": dp50,
                    "delta_p90_ms": dp90,
                    "tolerance_ms_p50": round(tol50, 1),
                    "tolerance_ms_p90": round(tol90, 1),
                    "base_n": (base_groups.get("strong_terminal") or {}).get("n"),
                    "variant_n": (cg.get("strong_terminal") or {}).get("n"),
                    "note": "strong_terminal group exists in both A and variant",
                }
        if st is None:
            present = sorted(
                set((out["variants"].get("A", {}).get("groups") or {}).keys())
                | set(cg.keys())
            )
            st = {
                "status": "not_evaluable",
                "pass": None,
                "note": (
                    "no strong-terminal trigger group present in NX probe rows "
                    "(gap counts/other groups still reported honestly)"
                ),
                "groups_present": present,
            }
        out["strong_terminal_no_regression"][vid] = st
    return out


def pair_agg_value(rows: List[Dict[str, Any]], metric: str) -> Optional[float]:
    vals = num_vals(rows, metric)
    if not vals:
        return None
    if metric in ("min_arrival_margin_ms",):
        return round(min(vals), 1)
    if metric in ("max_gap_ms", "replay_max_gap_ms", "replay_total_gaps_ms"):
        return round(max(vals), 1)
    return round(statistics.median(vals), 1)


def compute_paired_deltas(
    cells: List[Dict[str, Any]],
    sampling: str,
    variants: List[Dict[str, Any]],
) -> Dict[str, Any]:
    metrics = [
        "client_ttfa_ms",
        "ttfb_text_ms",
        "ttfb_llm_delta_ms",
        "ttfb_audio_ms",
        "ttfa_ms",
        "asr_wait_ms",
        "asr_ms",
        "llm_ttft_ms",
        "first_clause_ready_ms",
        "tts_first_ms",
        "t_final_rel",
        "turn_rtf",
        "playback_end_rel_ms",
        "max_gap_ms",
        "max_underrun_ms",  # kept only as legacy probe field (not gate)
        "total_underrun_ms",
        "replay_n_gaps",
        "replay_n_gaps_ge_50",
        "replay_max_gap_ms",
        "replay_total_gaps_ms",
        "min_arrival_margin_ms",
    ]
    pairs = sorted({int(c.get("pair") or 0) for c in cells if c.get("sampling") == sampling and c.get("pair")})
    out: Dict[str, Any] = {}
    for v in variants:
        vid = v["id"]
        if vid == "A":
            continue
        res: Dict[str, Any] = {"vs": "A", "metrics": {}, "pair_count": len(pairs)}
        for metric in metrics:
            diffs: List[float] = []
            pair_vals: List[Dict[str, Any]] = []
            for pair in pairs:
                a_rows = [
                    r
                    for c in cells
                    if c.get("sampling") == sampling and c.get("pair") == pair and c.get("variant") == "A"
                    for r in (c.get("rows") or [])
                    if r.get("role") == "warm" and r.get("eligible") and not r.get("error")
                ]
                v_rows = [
                    r
                    for c in cells
                    if c.get("sampling") == sampling and c.get("pair") == pair and c.get("variant") == vid
                    for r in (c.get("rows") or [])
                    if r.get("role") == "warm" and r.get("eligible") and not r.get("error")
                ]
                av = pair_agg_value(a_rows, metric)
                vv = pair_agg_value(v_rows, metric)
                if av is not None and vv is not None:
                    d = round(vv - av, 1)
                    diffs.append(d)
                    pair_vals.append({"pair": pair, "A": av, vid: vv, "diff": d})
            if diffs:
                ps = paired_stats(diffs)
                ps["pair_values"] = pair_vals
                res["metrics"][metric] = ps
        out[vid] = res
    return out


def summarize_mem_ledger_rows(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    services: Dict[str, Any] = {}
    system = None
    for r in rows:
        svc = str(r.get("service") or r.get("name") or "")
        if svc in ("system", "host") or "mem_available_mb" in r and not svc:
            system = r
        if svc:
            services[svc] = {
                "pid": r.get("pid"),
                "alive": r.get("alive"),
                "rss_kb": r.get("rss_kb"),
                "hwm_kb": r.get("hwm_kb"),
                "pss_kb": r.get("pss_kb"),
                "private_dirty_kb": r.get("private_dirty_kb"),
                "swap_pss_kb": r.get("swap_pss_kb"),
                "nvmap_mib": r.get("nvmap_mib"),
            }
    rss_vals = [int(v["rss_kb"]) for v in services.values() if isinstance(v.get("rss_kb"), (int, float))]
    hwm_vals = [int(v["hwm_kb"]) for v in services.values() if isinstance(v.get("hwm_kb"), (int, float))]
    pss_vals = [int(v["pss_kb"]) for v in services.values() if isinstance(v.get("pss_kb"), (int, float))]
    return {
        "n_rows": len(rows),
        "services": services,
        "system": system,
        "sum_rss_kb": sum(rss_vals) if rss_vals else None,
        "sum_hwm_kb": sum(hwm_vals) if hwm_vals else None,
        "sum_pss_kb": sum(pss_vals) if pss_vals else None,
        "per_service_hwm_max_kb": max(hwm_vals) if hwm_vals else None,
        "note": "RSS/HWM/PSS from mem_ledger.tsv service rows; HWM is per-service VmHWM (do not sum as footprint)",
    }


def build_summary(
    args: argparse.Namespace,
    ctx: Dict[str, Any],
    *,
    run_id: str,
    run_dir: str,
    work_dir: str,
    final_dir: str,
    variants: List[Dict[str, Any]],
    apps_info: Dict[str, Any],
    sampling_plans: List[Dict[str, Any]],
    cells: List[Dict[str, Any]],
    mem_snaps: List[Dict[str, Any]],
    preflight_res: Dict[str, Any],
    startup_info: Dict[str, Any],
    cleanup_info: Dict[str, Any],
    exceptions: List[str],
) -> Dict[str, Any]:
    variant_ids = [v["id"] for v in variants]
    cfg_sum = ctx.get("cfg") or {}

    def _eff_worker(v: Dict[str, Any], field: str) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for k, val in (v.get(field) or {}).items():
            base = cfg_sum.get(k)
            if base is not None and str(base) == str(val):
                continue
            out[str(k)] = str(val)
        return out

    matched_vals = {}
    for v in variants:
        matched_vals[v["id"]] = str(
            (v.get("env") or {}).get(
                "LLM_STOP_DURING_TTS", cfg_sum.get("LLM_STOP_DURING_TTS", "1")
            )
        )
    _matched = len(set(matched_vals.values())) == 1
    _mval = next(iter(set(matched_vals.values()))) if _matched else None
    matched_policy = {
        "LLM_STOP_DURING_TTS": {
            "per_variant": matched_vals,
            "matched": bool(_matched),
            "value": _mval,
            "label": (
                f"matched-policy (LLM_STOP_DURING_TTS={_mval})"
                if _matched
                else f"UNMATCHED-policy (LLM_STOP_DURING_TTS={matched_vals})"
            ),
        },
        "note": "Planned A/B matched-policy uses --variant-env A/B:LLM_STOP_DURING_TTS=0; recorded in cell env.txt + gateway switch events",
    }
    noop_warnings: List[str] = []
    b_var = next((v for v in variants if v["id"] == "B"), None)
    if b_var is not None:
        b_key = (
            json.dumps(_eff_worker(b_var, "llm_env"), sort_keys=True),
            json.dumps(_eff_worker(b_var, "tts_env"), sort_keys=True),
        )
        for v in variants:
            if v["id"] in ("A", "B"):
                continue
            v_key = (
                json.dumps(_eff_worker(v, "llm_env"), sort_keys=True),
                json.dumps(_eff_worker(v, "tts_env"), sort_keys=True),
            )
            if v_key == b_key:
                noop_warnings.append(
                    f"variant {v['id']} is a no-op vs B: effective model env equals B "
                    f"(base cfg already has wrapper/global values; llm_env={_eff_worker(v, 'llm_env')} "
                    f"tts_env={_eff_worker(v, 'tts_env')})"
                )
    probe_failures: List[str] = []
    for c in cells:
        for pkey in ("cold", "warm", "smoke", "multiturn"):
            pr = c.get(pkey)
            if not isinstance(pr, dict):
                continue
            lab = f"{c.get('cell_id')}/{pkey}"
            if pr.get("timed_out") or int(pr.get("rc") if pr.get("rc") is not None else 0) != 0:
                probe_failures.append(f"{lab}: probe rc={pr.get('rc')} timed_out={pr.get('timed_out')}")
            if pr.get("strict_failures"):
                probe_failures.append(f"{lab}: strict_failures={pr.get('strict_failures')[:3]}")
            if pkey in ("cold", "warm", "smoke") and not pr.get("metric_rows"):
                probe_failures.append(f"{lab}: no metric_rows")
    probe_health = {"pass": not probe_failures, "failures": probe_failures}
    greedy_cells = []
    has_greedy_plan = any(
        str((pl.get("env") or {}).get("GW_LLM_TEMPERATURE", "")).strip() in ("0", "0.0")
        for pl in sampling_plans
    )
    greedy_ids = {
        str(pl.get("id"))
        for pl in sampling_plans
        if str((pl.get("env") or {}).get("GW_LLM_TEMPERATURE", "")).strip() in ("0", "0.0")
    }
    for c in cells:
        if str(c.get("sampling") or "") not in greedy_ids:
            continue
        gw_extra = {}
        for ev in (c.get("switch") or {}).get("events", []):
            if ev.get("event") == "restart_gateway":
                gw_extra = ev.get("extra") or {}
        gw_ok = str(gw_extra.get("GW_LLM_TEMPERATURE")) == "0"
        env_ok = False
        try:
            with open(c.get("env_txt") or "", "r", encoding="utf-8", errors="replace") as fh:
                env_ok = any(ln.strip() == "GW_LLM_TEMPERATURE=0" for ln in fh)
        except Exception:
            env_ok = False
        greedy_cells.append(
            {
                "cell_id": c.get("cell_id"),
                "gateway_extra_has_temp0": gw_ok,
                "env_txt_has_temp0": env_ok,
                "ok": bool(gw_ok and env_ok),
            }
        )
    greedy_env_check = {
        "greedy_plan_present": bool(has_greedy_plan),
        "cells": greedy_cells,
        "pass": bool((not has_greedy_plan) or (greedy_cells and all(x["ok"] for x in greedy_cells))),
        "note": "greedy plan GW_LLM_TEMPERATURE=0 must be passed to gateway restart extra and recorded in cell env.txt",
    }
    summary: Dict[str, Any] = {
        "run_id": run_id,
        "ts": utc_iso(),
        "mode": "smoke" if args.smoke_only else "execute",
        "run_dir": run_dir,
        "work_dir": work_dir,
        "final_dir": final_dir,
        "metrics_jsonl": ctx.get("metrics_path"),
        "metrics_rows": ctx["metrics_writer"].seq,
        "env_eligibility": {
            "requirement": "every run/cell must have non-empty env.txt; ineligible rows excluded from A/B stats",
            "ineligible_cells": [c.get("cell_id") for c in cells if not c.get("eligible")],
            "all_cells_eligible": all(bool(c.get("eligible")) for c in cells) if cells else False,
            "run_env_txt": os.path.join(run_dir, "env.txt"),
        },
        "variants": {
            v["id"]: {
                "desc": v.get("desc"),
                "patches": v.get("patches"),
                "env": v.get("env"),
                "llm_env": v.get("llm_env"),
                "tts_env": v.get("tts_env"),
                "app_dir": apps_info.get(v["id"], {}).get("path"),
                "manifest_sha": apps_info.get(v["id"], {}).get("manifest_sha"),
                "diff_vs_A": apps_info.get(v["id"], {}).get("diff_vs_A"),
            }
            for v in variants
        },
        "patches": {
            "gateway": {"path": ctx.get("patch_gateway"), "sha256": sha256_file(ctx.get("patch_gateway") or "")},
            "asr": {"path": ctx.get("patch_asr"), "sha256": sha256_file(ctx.get("patch_asr") or "")},
            "spec_turn": {"path": ctx.get("patch_spec_turn"), "sha256": sha256_file(ctx.get("patch_spec_turn") or "")},
        },
        "args": {
            "pairs": args.pairs,
            "warm_rounds": args.warm_rounds,
            "warmup": args.warmup,
            "sampling": args.sampling,
            "llm_temperature": args.llm_temperature,
            "wavs": ctx.get("wavs"),
            "extra_llm_env": ctx.get("extra_llm_env"),
            "extra_tts_env": ctx.get("extra_tts_env"),
            "clock_median_ghz": args.clock_median_ghz,
            "clock_min_ghz": args.clock_min_ghz,
            "mem_avail_min_mib": args.mem_avail_min_mib,
            "swap_growth_tolerance_kb": args.swap_growth_tolerance_kb,
        },
        "matched_policy": matched_policy,
        "variant_noop_warnings": noop_warnings,
        "probe_health": probe_health,
        "greedy_env_check": greedy_env_check,
        "preflight": preflight_res,
        "startup": startup_info,
        "cleanup": cleanup_info,
        "exceptions": exceptions,
        "cells": [
            {
                "cell_id": c.get("cell_id"),
                "sampling": c.get("sampling"),
                "pair": c.get("pair"),
                "variant": c.get("variant"),
                "order": c.get("order"),
                "order_idx": c.get("order_idx"),
                "env_txt": c.get("env_txt"),
                "eligible": c.get("eligible"),
                "switch_events": [
                    {k: v for k, v in e.items() if k in ("event", "elapsed_s", "extra", "variant")}
                    for e in (c.get("switch") or {}).get("events", [])
                ],
                "tts_exact_check": (c.get("switch") or {}).get("tts_exact_check"),
                "tts_grid_fallback": bool((c.get("switch") or {}).get("tts_grid_fallback")),
                "spec_used": (c.get("spec") or {}),
                "cold_wall_s": (c.get("cold") or {}).get("wall_s"),
                "warm_wall_s": (c.get("warm") or {}).get("wall_s"),
            }
            for c in cells
        ],
        "mem_ledger_snapshots": [
            {
                "label": s.get("label"),
                "ts": s.get("ts"),
                "rc": s.get("rc"),
                "summary": s.get("summary"),
            }
            for s in mem_snaps
        ],
    }
    # Clock/memory pooled across entire run
    all_active_freqs: List[float] = []
    all_mem_avail: List[int] = []
    all_swap_used: List[int] = []
    for c in cells:
        for p in ("cold", "warm", "smoke", "multiturn"):
            pr = c.get(p)
            if not isinstance(pr, dict):
                continue
            clk = pr.get("clock") or {}
            all_active_freqs.extend(clk.get("_active_freqs") or [])
            if isinstance(clk.get("min_mem_avail_kb"), (int, float)):
                all_mem_avail.append(int(clk["min_mem_avail_kb"]))
            if isinstance(clk.get("max_swap_used_kb"), (int, float)):
                all_swap_used.append(int(clk["max_swap_used_kb"]))
    med_gate = float(args.clock_median_ghz) * 1000.0
    min_gate = float(args.clock_min_ghz) * 1000.0
    pooled_clk = pooled_clock_stats(all_active_freqs, med_gate, min_gate)
    pre_swap = (preflight_res.get("checks", {}).get("preflight_mem") or {}).get("swap_used_kb")
    if pre_swap is None:
        pre_swap = ctx.get("preflight_swap_used_kb")
    max_swap = max(all_swap_used) if all_swap_used else None
    swap_growth = (int(max_swap) - int(pre_swap)) if (max_swap is not None and pre_swap is not None) else None
    min_mem_kb = min(all_mem_avail) if all_mem_avail else None
    min_mem_mib = round(min_mem_kb / 1024.0, 1) if min_mem_kb is not None else None
    # mem_ledger system MemAvailable
    ledger_mem_min_mib = None
    ledger_swap_max_mib = None
    for s in mem_snaps:
        sm = (s.get("summary") or {}).get("system") or {}
        ma = sm.get("mem_available_mb")
        if isinstance(ma, (int, float)):
            ledger_mem_min_mib = ma if ledger_mem_min_mib is None else min(ledger_mem_min_mib, ma)
        sf = sm.get("swap_free_mb")
        if isinstance(sf, (int, float)):
            ledger_swap_max_mib = sf if ledger_swap_max_mib is None else min(ledger_swap_max_mib, sf)
    mem_gate_pass = bool(
        min_mem_kb is not None
        and float(min_mem_kb) >= float(args.mem_avail_min_mib) * 1024.0
        and swap_growth is not None
        and int(swap_growth) <= int(args.swap_growth_tolerance_kb)
    )
    summary["clock_gate"] = {
        "median_gate_ghz": args.clock_median_ghz,
        "min_gate_ghz": args.clock_min_ghz,
        "pooled_active": pooled_clk,
        "pass": bool(pooled_clk.get("gate_ok")),
        "note": "active window per row [t_last_speech+ramp_exclude, t_final]; median>=1.170GHz, min>=1.160GHz",
    }
    summary["memory"] = {
        "mem_avail_min_kb": min_mem_kb,
        "mem_avail_min_mib": min_mem_mib,
        "mem_avail_min_gate_mib": args.mem_avail_min_mib,
        "pass": mem_gate_pass,
        "preflight_swap_used_kb": pre_swap,
        "max_sysmon_swap_used_kb": max_swap,
        "swap_growth_kb": swap_growth,
        "swap_growth_tolerance_kb": args.swap_growth_tolerance_kb,
        "swap_pass": bool(swap_growth is not None and int(swap_growth) <= int(args.swap_growth_tolerance_kb)),
        "ledger_mem_available_min_mib": ledger_mem_min_mib,
        "ledger_swap_free_min_mib": ledger_swap_max_mib,
        "mem_ledger_steady_and_after_alternating": [
            s.get("label") for s in mem_snaps
        ],
        "note": "MemAvailable floor 2048 MiB (worst-case/alternating), swap growth <=1024 kB",
    }
    # Per-sampling stats
    by_sampling: Dict[str, Any] = {}
    for plan in sampling_plans:
        sid = plan["id"]
        p_env = plan.get("env") or {}
        samples: Dict[str, Any] = {"variants": {}, "paired_deltas": {}, "exactness": {}, "trigger_groups": {}}
        baseline_replay = None
        for v in variants:
            vid = v["id"]
            warm_rows = role_rows(cells, sid, vid, ("warm",))
            cold_rows = role_rows(cells, sid, vid, ("cold",))
            smoke_rows = role_rows(cells, sid, vid, ("smoke",))
            meas_rows = warm_rows if warm_rows else (smoke_rows if smoke_rows else cold_rows)
            m_pcts = agg_metric_pcts(meas_rows)
            replay = aggregate_replay(meas_rows)
            rep_gates = replay_gates(replay, baseline_replay)
            if vid == "A":
                baseline_replay = replay
            spec = aggregate_spec(cells, sid, vid)
            spec_g = spec_gate(spec, v)
            samples["variants"][vid] = {
                "n_measured": len(meas_rows),
                "n_warm_measured": len(warm_rows),
                "n_cold": len(cold_rows),
                "n_smoke": len(smoke_rows),
                "warmup_excluded": args.warmup if not args.smoke_only else 0,
                "pcts": m_pcts,
                "replay": replay,
                "replay_gates": rep_gates,
                "spec": spec,
                "spec_gate": spec_g,
                "ineligible_rows_excluded": len(
                    [
                        r
                        for c in cells
                        if c.get("sampling") == sid and c.get("variant") == vid
                        for r in (c.get("rows") or [])
                        if not r.get("eligible")
                    ]
                ),
            }
        samples["paired_deltas"] = compute_paired_deltas(cells, sid, variants)
        samples["exactness"] = compute_exactness(cells, sid, variants, plan)
        samples["trigger_groups"] = compute_trigger_groups(cells, sid, variants)
        # Per-sampling clock/mem deltas
        sfreqs: List[float] = []
        sminmem: List[int] = []
        sswap: List[int] = []
        for c in cells:
            if c.get("sampling") != sid:
                continue
            for p in ("cold", "warm", "smoke", "multiturn"):
                pr = c.get(p)
                if not isinstance(pr, dict):
                    continue
                clk = pr.get("clock") or {}
                sfreqs.extend(clk.get("_active_freqs") or [])
                if isinstance(clk.get("min_mem_avail_kb"), (int, float)):
                    sminmem.append(int(clk["min_mem_avail_kb"]))
                if isinstance(clk.get("max_swap_used_kb"), (int, float)):
                    sswap.append(int(clk["max_swap_used_kb"]))
        samples["clock"] = {
            "pooled_active": pooled_clock_stats(sfreqs, med_gate, min_gate),
            "pass": bool(pooled_clock_stats(sfreqs, med_gate, min_gate).get("gate_ok")),
        }
        samples["memory"] = {
            "mem_avail_min_kb": min(sminmem) if sminmem else None,
            "swap_max_used_kb": max(sswap) if sswap else None,
        }
        by_sampling[sid] = samples
    summary["by_sampling"] = by_sampling
    # Overall gates
    hard_failures: List[str] = []
    not_evaluable: List[str] = []
    warnings_list: List[str] = list(preflight_res.get("warnings") or [])
    warnings_list.extend(noop_warnings)
    if exceptions:
        hard_failures.append(f"exceptions: {exceptions[:3]}")
    if not probe_health["pass"]:
        hard_failures.append("probe/strict failures: " + "; ".join(probe_health["failures"][:5]))
    if not greedy_env_check["pass"]:
        hard_failures.append(
            "greedy GW_LLM_TEMPERATURE=0 not passed/recorded for all greedy cells: "
            + str([c for c in greedy_env_check["cells"] if not c["ok"]][:5])
        )
    if not summary["env_eligibility"]["all_cells_eligible"]:
        hard_failures.append("one or more cells missing env.txt (ineligible)")
    if not summary["clock_gate"]["pass"]:
        hard_failures.append(f"clock gate failed: {summary['clock_gate']['pooled_active']}")
    if not summary["memory"]["pass"]:
        hard_failures.append(f"memory gate failed: mem_avail_min_mib={min_mem_mib}, swap_growth_kb={swap_growth}")
    if swap_growth is None:
        hard_failures.append("missing swap reading (preflight/sysmon swap_used_kb unavailable; not passing)")
    elif not summary["memory"]["swap_pass"]:
        hard_failures.append(f"swap growth {swap_growth} kB > tolerance {args.swap_growth_tolerance_kb} kB")
    for sid, s in by_sampling.items():
        ex = s["exactness"]
        if not ex.get("hard_pass_all_variants"):
            hard_failures.append(f"{sid}: exactness hard gate failed")
        for vid, vd in s["variants"].items():
            rg = vd["replay_gates"]
            if rg["status"] == "fail":
                hard_failures.append(f"{sid}/{vid}: replay gate failed: {rg.get('note')}")
            elif rg["status"] == "not_evaluable":
                not_evaluable.append(f"{sid}/{vid}: min_arrival_margin not evaluable (no multi-clause margins)")
            sg = vd["spec_gate"]
            if sg["status"] == "fail":
                hard_failures.append(f"{sid}/{vid}: spec gate failed: {'; '.join(sg.get('reasons') or [])}")
            tg = s["trigger_groups"]["strong_terminal_no_regression"].get(vid) or {}
            if tg.get("status") == "not_evaluable":
                not_evaluable.append(f"{sid}/{vid}: strong_terminal_no_regression not evaluable (group absent)")
            elif tg.get("status") == "fail":
                hard_failures.append(f"{sid}/{vid}: strong_terminal group regression: {tg}")
    summary["gates"] = {
        "overall_pass": not hard_failures,
        "hard_failures": hard_failures,
        "not_evaluable": not_evaluable,
        "warnings": warnings_list,
    }
    return summary


def _fmt_pct(d: Dict[str, Any]) -> str:
    if not d:
        return "n/a"
    return f"n={d.get('n')} p50={d.get('p50')} p90={d.get('p90')} mean={d.get('mean')} min={d.get('min')} max={d.get('max')}"


def render_summary_md(summary: Dict[str, Any]) -> str:
    lines: List[str] = []
    add = lines.append
    add(f"# NX P1 A/B Summary — run `{summary.get('run_id')}`")
    add("")
    add(f"- ts: {summary.get('ts')}  mode: `{summary.get('mode')}`")
    add(f"- run_dir: `{summary.get('run_dir')}`")
    add(f"- work_dir: `{summary.get('work_dir')}`")
    add(f"- metrics.jsonl: `{summary.get('metrics_jsonl')}` ({summary.get('metrics_rows')} rows, monotonic seq + env.txt per run)")
    mp = (summary.get("matched_policy") or {}).get("LLM_STOP_DURING_TTS") or {}
    add(f"- policy: {mp.get('label')} per_variant={mp.get('per_variant')}")
    gec = summary.get("greedy_env_check") or {}
    add(f"- greedy_env_check: pass={gec.get('pass')} plan_present={gec.get('greedy_plan_present')} cells={gec.get('cells')}")
    add(f"- probe_health: pass={(summary.get('probe_health') or {}).get('pass')} failures={(summary.get('probe_health') or {}).get('failures')}")
    add("")
    g = summary.get("gates") or {}
    add("## Gates")
    add(f"- overall_pass: **{g.get('overall_pass')}**")
    for x in g.get("hard_failures") or []:
        add(f"  - FAIL: {x}")
    for x in g.get("not_evaluable") or []:
        add(f"  - NOT_EVALUABLE: {x}")
    for x in g.get("warnings") or []:
        add(f"  - WARN: {x}")
    add("")
    clk = summary.get("clock_gate") or {}
    mem = summary.get("memory") or {}
    add("## Clock / Memory")
    add(f"- clock gate: pass={clk.get('pass')} pooled={clk.get('pooled_active')}")
    add(f"- memory: pass={mem.get('pass')} MemAvailable min={mem.get('mem_avail_min_mib')} MiB (gate {mem.get('mem_avail_min_gate_mib')} MiB) swap_growth={mem.get('swap_growth_kb')} kB (tol {mem.get('swap_growth_tolerance_kb')} kB) swap_pass={mem.get('swap_pass')}")
    add(f"- mem_ledger snapshots: {mem.get('mem_ledger_steady_and_after_alternating')}")
    for s in summary.get("mem_ledger_snapshots") or []:
        sm = s.get("summary") or {}
        add(f"  - {s.get('label')} rc={s.get('rc')} sys={sm.get('system')} sum_rss_kb={sm.get('sum_rss_kb')} sum_hwm_kb={sm.get('sum_hwm_kb')} sum_pss_kb={sm.get('sum_pss_kb')}")
    add("")
    add("## Variants")
    for vid, v in (summary.get("variants") or {}).items():
        add(f"- **{vid}**: {v.get('desc')}")
        add(f"  - patches={v.get('patches')} gateway_env={v.get('env')} llm_env={v.get('llm_env')} tts_env={v.get('tts_env')}")
        add(f"  - app={v.get('app_dir')} manifest_sha={v.get('manifest_sha')} diff_vs_A={v.get('diff_vs_A')}")
    add("")
    for sid, s in (summary.get("by_sampling") or {}).items():
        add(f"## Sampling `{sid}`")
        add("")
        add("### Per-variant warm measured metrics")
        add("| variant | n | client_ttfa p50/p90/mean | ttfb_text p50/p90 | ttfb_llm_delta p50/p90 | first_clause p50/p90 | tts_first p50/p90 | t_final p50/p90 | replay gaps | min_arrival_margin | spec adopt_rate | spec waste p90 | exactness |")
        add("|---|---:|---|---|---|---|---|---|---|---|---|---|---|")
        for vid, vd in (s.get("variants") or {}).items():
            p = vd.get("pcts") or {}
            def _pq(k: str) -> str:
                d = p.get(k) or {}
                if not d:
                    return "n/a"
                return f"{d.get('p50')}/{d.get('p90')}/{d.get('mean')}" if k == "client_ttfa_ms" else f"{d.get('p50')}/{d.get('p90')}"
            rp = vd.get("replay") or {}
            rg = vd.get("replay_gates") or {}
            sg = vd.get("spec_gate") or {}
            sp = vd.get("spec") or {}
            ex = ((s.get("exactness") or {}).get("variants") or {}).get(vid) or {}
            add(
                f"| {vid} | {vd.get('n_measured')} | {_pq('client_ttfa_ms')} | {_pq('ttfb_text_ms')} | {_pq('ttfb_llm_delta_ms')} | {_pq('first_clause_ready_ms')} | {_pq('tts_first_ms')} | {_pq('t_final_rel')} | "
                f"n_items_with_gaps={rp.get('n_items_with_gaps')} n_ge50={rp.get('n_gaps_ge_50')} max={rp.get('max_gap_ms')} | {rp.get('min_arrival_margin_ms')} ({rg.get('status')}) | "
                f"{sp.get('adopt_rate')} ({sg.get('status')}) | {sp.get('waste_ms_p90')} | {ex.get('status','n/a')} |"
            )
        add("")
        add("### Paired deltas (variant - A, alternating AB/BA pairs, pair-median diffs)")
        for vid, pd in (s.get("paired_deltas") or {}).items():
            add(f"- **{vid}-A** (pairs={pd.get('pair_count')}):")
            for metric in ("client_ttfa_ms", "ttfb_text_ms", "ttfb_llm_delta_ms", "first_clause_ready_ms", "tts_first_ms", "t_final_rel", "max_gap_ms", "min_arrival_margin_ms", "replay_n_gaps", "replay_n_gaps_ge_50"):
                st = (pd.get("metrics") or {}).get(metric)
                if st:
                    add(f"  - `{metric}`: median={st.get('median')} mean={st.get('mean')} wins={st.get('wins_arm')} losses={st.get('losses_arm')} diffs={st.get('diffs')}")
        add("")
        add("### Replay (analyze_acceptance-equivalent; no produced-consumed metric)")
        for vid, vd in (s.get("variants") or {}).items():
            rp = vd.get("replay") or {}
            rg = vd.get("replay_gates") or {}
            add(f"- **{vid}** N={rp.get('N')} n_items_with_gaps={rp.get('n_items_with_gaps')} n_gaps_ge_30/50/100={rp.get('n_gaps_ge_30')}/{rp.get('n_gaps_ge_50')}/{rp.get('n_gaps_ge_100')} max_gap_ms={rp.get('max_gap_ms')} min_arrival_margin_ms={rp.get('min_arrival_margin_ms')} margins_pcts={rp.get('arrival_margin_ms_pcts')} play_end_crosscheck_max_abs_diff={rp.get('play_end_crosscheck_max_abs_diff_ms')} gate={rg.get('status')} {rp.get('n_ge_200_note')}")
        add("")
        add("### Spec adopt/waste (per-turn JSONL seq + gateway log/JSONL; env.txt eligible)")
        for vid, vd in (s.get("variants") or {}).items():
            sp = vd.get("spec") or {}
            sg = vd.get("spec_gate") or {}
            add(f"- **{vid}**: triggered={sp.get('triggered')} adopted={sp.get('adopted')} discarded={sp.get('discarded')} adopt_rate={sp.get('adopt_rate')} waste_ms_pcts={sp.get('waste_ms_pcts')} sources={sp.get('sources')} jsonl_ingest={sp.get('jsonl_ingest_count')} gate={sg.get('status')} reasons={sg.get('reasons')}")
        add("")
        add("### Exactness (variant vs A, all matched rows incl. cold/warmup/warm)")
        exall = s.get("exactness") or {}
        add(f"- deterministic_greedy={exall.get('deterministic_greedy')} hard_pass_all={exall.get('hard_pass_all_variants')}")
        for vid, ex in (exall.get("variants") or {}).items():
            add(f"- **{vid}**: matched={ex.get('matched_rows')} unmatched={ex.get('unmatched_rows')} asr_mismatch={ex.get('asr_mismatch')} llm_mismatch={ex.get('llm_mismatch')} first_clause_mismatch={ex.get('first_clause_mismatch')} pcm_mismatch={ex.get('pcm_mismatch')} pcm_same_text_mismatch={ex.get('pcm_mismatch_when_same_text')} strict_exact={ex.get('strict_exact')} status={ex.get('status')} note={ex.get('sampling_note')}")
            if ex.get("token_history_sha_note"):
                add(f"  - token/history: {ex.get('token_history_sha_note')} compared={ex.get('token_history_sha_compared')} mismatch={ex.get('token_history_sha_mismatch')}")
            for mm in (ex.get("mismatches_sample") or [])[:3]:
                add(f"  - mismatch {mm.get('key')}: asr={mm.get('asr_exact')} llm={mm.get('llm_exact')} pcm={mm.get('pcm_exact')}")
        add("")
        add("### Trigger groups (client_ttfa_ms by trigger)")
        for vid, tg in ((s.get("trigger_groups") or {}).get("variants") or {}).items():
            add(f"- **{vid}** actual_triggers={tg.get('actual_triggers')}")
            for gname, gd in (tg.get("groups") or {}).items():
                add(f"  - {gname}: n={gd.get('n')} client_ttfa={gd.get('client_ttfa_ms')} raw={gd.get('trigger_raw_counts')}")
        for vid, st in ((s.get("trigger_groups") or {}).get("strong_terminal_no_regression") or {}).items():
            add(f"- strong_terminal_no_regression {vid}: {st}")
        add("")
    add("## Cells")
    add("| cell_id | sampling | pair | variant | order | eligible | env.txt | switch events |")
    add("|---|---|---:|---|---|---|---|---|")
    for c in summary.get("cells") or []:
        add(f"| {c.get('cell_id')} | {c.get('sampling')} | {c.get('pair')} | {c.get('variant')} | {c.get('order')} | {c.get('eligible')} | {c.get('env_txt')} | {[e.get('event') for e in c.get('switch_events') or []]} |")
    add("")
    add("## Cleanup")
    add(f"- {summary.get('cleanup')}")
    add("")
    return "\n".join(lines) + "\n"


# ===========================================================================
# Cell env writing + memory snapshot helper
# ===========================================================================
def write_cell_env(
    ctx: Dict[str, Any],
    cm: StackManager,
    cell_dir: str,
    cell_id: str,
    variant: Dict[str, Any],
    plan: Dict[str, Any],
    switch: Dict[str, Any],
    meta_extra: Dict[str, Any],
) -> Dict[str, Any]:
    env = cm.make_env()
    env["P1_VARIANT"] = variant["id"]
    env["P1_SAMPLING"] = plan.get("id") or ""
    for k, v in (variant.get("env") or {}).items():
        env[str(k)] = str(v)
    for k, v in (plan.get("env") or {}).items():
        env[str(k)] = str(v)
    for k, v in (variant.get("llm_env") or {}).items():
        env[str(k)] = str(v)
    for k, v in (variant.get("tts_env") or {}).items():
        env[str(k)] = str(v)
    for k, v in (switch.get("gateway_extra") or {}).items():
        env[str(k)] = str(v)
    env["P1_ENV_CELL_ID"] = cell_id
    header = (
        f"run_id={ctx.get('run_id')} cell_id={cell_id} variant={variant['id']} "
        f"sampling={plan.get('id')} ts={utc_iso()}\n"
        + "\n".join(f"{k}={v}" for k, v in sorted(meta_extra.items()))
    )
    cell_env_txt = os.path.join(cell_dir, "env.txt")
    info = write_env_txt(cell_env_txt, env, header=header)
    # Extra copy under run_dir/env/<cell>.txt and run_dir/env.txt (first cell)
    copy_dir = os.path.join(ctx["run_dir"], "env")
    os.makedirs(copy_dir, exist_ok=True)
    write_env_txt(os.path.join(copy_dir, f"{cell_id}.txt"), env, header=header)
    run_env = os.path.join(ctx["run_dir"], "env.txt")
    if not os.path.isfile(run_env):
        write_env_txt(run_env, env, header=f"run_id={ctx.get('run_id')} first_cell={cell_id} ts={utc_iso()}")
    info["env"] = {k: env[k] for k in sorted(env.keys()) if k not in ("PWD",)}
    return info


def do_mem_snapshot(ctx: Dict[str, Any], cm: StackManager, label: str) -> Dict[str, Any]:
    arts = os.path.join(ctx["run_dir"], "artifacts")
    os.makedirs(arts, exist_ok=True)
    tsv = os.path.join(arts, "mem_ledger.tsv")
    log = os.path.join(arts, "mem_ledger.log")
    r = mem_snapshot(cm.cfg["NX_STACK_PY"], ctx["stack_run_dir"], tsv, label, log)
    rows = parse_mem_ledger_tsv(tsv)
    label_rows = [x for x in rows if str(x.get("label", label)) == label] or rows
    rec = {
        "label": label,
        "ts": utc_iso(),
        "rc": r.get("rc"),
        "elapsed_s": r.get("elapsed_s"),
        "summary": summarize_mem_ledger_rows(label_rows),
        "raw_stdout_tail": (r.get("stdout") or "")[-500:],
        "stderr_tail": (r.get("stderr") or "")[-300:],
    }
    ctx.setdefault("mem_snaps", []).append(rec)
    return rec


def sanitize_probe_result_for_json(res: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(res)
    clk = dict(out.get("clock") or {})
    clk.pop("_active_freqs", None)
    clk.pop("_all_freqs", None)
    out["clock"] = clk
    out.pop("metric_rows", None)
    return out


# ===========================================================================
# Execute / smoke / dry-run / stage-remote / cleanup
# ===========================================================================
def runtime_estimate(args: argparse.Namespace, variants: List[Dict[str, Any]], plans: List[Dict[str, Any]]) -> Dict[str, Any]:
    n_smoke = len(variants)
    n_cells_full = len(variants) * len(plans) * args.pairs
    turns_full = n_cells_full * (1 + args.warmup + args.warm_rounds)
    # rough per-turn estimate 4-8s (weather wav + LLM/TTS reply)
    lo_min = 1.5 + n_cells_full * (2.0 + (1 + args.warmup + args.warm_rounds) * 4.0) / 60.0
    hi_min = 2.5 + n_cells_full * (3.0 + (1 + args.warmup + args.warm_rounds) * 8.0) / 60.0
    model_restart = any(
        (v.get("llm_env") or {}) or (v.get("tts_env") or {}) for v in variants
        if v["id"] in ("D",) or any(k for k in (v.get("llm_env") or {}))
    )
    if model_restart:
        lo_min += 0.5
        hi_min += 2.0
    return {
        "smoke_turns": n_smoke if args.smoke_only else None,
        "full_cells": None if args.smoke_only else n_cells_full,
        "full_turns_est": None if args.smoke_only else turns_full,
        "full_runtime_estimate_min": None if args.smoke_only else [round(lo_min, 1), round(hi_min, 1)],
        "smoke_runtime_estimate_min": [1.5, 4.0] if args.smoke_only else None,
        "note": "Stack start 1x (~1.5-2.5 min, LLM/TTS warm buckets); gateway restart ~2s per cell; workers stay up unless variant llm_env/tts_env changes (TTS grid check adds ~30-60s per grid config).",
    }


def validate_work_dir(work_dir: str, run_dir: str, has_bundle: bool = False) -> Optional[str]:
    p = norm_abs(work_dir)
    if not is_under(p, run_dir):
        return f"work_dir must be under new run dir {run_dir} (got {p})"
    for bad in FORBIDDEN_OUTPUT_PREFIXES:
        if is_under(p, bad):
            return f"work_dir refuses forbidden path {bad}: {p}"
    return None


def run_suite(args: argparse.Namespace) -> int:
    input_paths = resolve_input_paths(args)
    cfg, raw_env, extra_llm, extra_tts = build_cfg_and_env(args)
    variants, verr = resolve_variants(
        args.variants,
        args.variant_env,
        args.variant_patches,
        args.variant_llm_env,
        args.variant_tts_env,
        getattr(args, "allow_c_interaction", False),
    )
    if verr:
        print(f"[p1_ab] ERROR: {verr}", file=sys.stderr)
        return 2
    # global extra llm/tts env applies to all variants (config already has it)
    if extra_llm or extra_tts:
        for v in variants:
            v.setdefault("llm_env", {}).update(extra_llm)
            v.setdefault("tts_env", {}).update(extra_tts)
    plans = build_sampling_plans(args)
    if args.smoke_only and len(plans) > 1:
        plans = [{"id": "smoke_default", "env": {"GW_LLM_TEMPERATURE": "0"} if args.smoke_only and args.llm_temperature is None and False else {}}]
    mode = "smoke" if args.smoke_only else "execute"
    # Default-generate run_id BEFORE preflight validation (parent/reviewer #6).
    if not args.run_id:
        args.run_id = utc_now()
    pre = preflight(args, cfg, input_paths, variants, mode)
    if not pre["ok"]:
        print("[p1_ab] PREFLIGHT REFUSED:", file=sys.stderr)
        for e in pre["errors"]:
            print(f"  - {e}", file=sys.stderr)
        return 2
    run_id = args.run_id or utc_now()
    args.run_id = run_id
    if not valid_run_id(run_id):
        print(f"[p1_ab] ERROR: invalid run-id {run_id!r}", file=sys.stderr)
        return 2
    run_dir = os.path.join(norm_abs(args.final_dir), "runs", run_id)
    work_dir = norm_abs(args.work_dir) if args.work_dir else os.path.join(run_dir, "work")
    werr = validate_work_dir(work_dir, run_dir, has_bundle=False)
    if werr:
        print(f"[p1_ab] ERROR: {werr}", file=sys.stderr)
        return 2
    os.makedirs(run_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(os.path.join(run_dir, "artifacts"), exist_ok=True)
    os.makedirs(os.path.join(run_dir, "cells"), exist_ok=True)
    os.makedirs(os.path.join(run_dir, "stack", "run", "logs"), exist_ok=True)
    global _LOG_PATH
    _LOG_PATH = os.path.join(run_dir, "runner.log")
    sysmon_p = input_paths["sysmon"] or SYSMON_PATH
    probe_p = input_paths["probe"] or ""
    mem_p = input_paths["mem_ledger"] or MEM_LEDGER_PATH
    global _PROBE_PATH, _SYSMON_PATH, _MEM_LEDGER_PATH
    _PROBE_PATH, _SYSMON_PATH, _MEM_LEDGER_PATH = probe_p, sysmon_p, mem_p
    # Stage variant apps under work_dir/apps/app_<V>
    patches = {
        "gateway": input_paths["patch_gateway"],
        "asr": input_paths["patch_asr"],
        "spec_turn": input_paths["patch_spec_turn"],
        "llm_hold": input_paths.get("patch_llm_hold"),
        "clause_split": input_paths.get("patch_clause_split"),
        "text_endpoint": input_paths.get("patch_text_endpoint"),
    }
    emit(f"[p1_ab] mode={mode} run_id={run_id} final_dir={args.final_dir}")
    emit(f"[p1_ab] staging variant apps in {work_dir}/apps from base={input_paths['base_app']}")
    apps_info = prepare_variant_apps(
        work_dir, input_paths["base_app"], patches, variants, sys.executable
    )
    if not apps_info.get("ok"):
        msg = "variant app staging failed: " + "; ".join(apps_info.get("errors") or [])
        print(f"[p1_ab] ERROR: {msg}", file=sys.stderr)
        write_json(
            os.path.join(run_dir, "staging_error.json"),
            {"ts": utc_iso(), "error": msg, "apps": {k: {kk: vv for kk, vv in v.items() if kk != "hashes"} for k, v in (apps_info.get("variants") or {}).items()}},
        )
        return 2
    ctx: Dict[str, Any] = {
        "run_id": run_id,
        "run_dir": run_dir,
        "work_dir": work_dir,
        "final_dir": norm_abs(args.final_dir),
        "art_dir": os.path.join(run_dir, "artifacts"),
        "stack_run_dir": os.path.join(run_dir, "stack", "run"),
        "metrics_path": os.path.join(run_dir, "metrics.jsonl"),
        "metrics_writer": None,
        "apps_info": apps_info["variants"],
        "variant_by_id": {v["id"]: v for v in variants},
        "patch_gateway": input_paths["patch_gateway"],
        "patch_asr": input_paths["patch_asr"],
        "patch_spec_turn": input_paths["patch_spec_turn"],
        "wavs": pre["wavs"],
        "extra_llm_env": extra_llm,
        "extra_tts_env": extra_tts,
        "cfg": cfg,
        "preflight_swap_used_kb": read_meminfo().get("swap_used_kb"),
        "mem_snaps": [],
        "probes_run": 0,
        "tts_grid_checks": {},
    }
    ctx["metrics_writer"] = MetricsWriter(ctx["metrics_path"], run_id)
    active_marker = os.path.join(ctx["final_dir"], ".active_run.json")
    os.makedirs(ctx["final_dir"], exist_ok=True)
    write_json(
        active_marker,
        {
            "run_id": run_id,
            "run_dir": run_dir,
            "work_dir": work_dir,
            "stack_run_dir": ctx["stack_run_dir"],
            "started_ts": utc_iso(),
            "pid": os.getpid(),
            "mode": mode,
        },
    )
    manifest = {
        "run_id": run_id,
        "ts": utc_iso(),
        "mode": mode,
        "argv": sys.argv,
        "variants": {
            v["id"]: {
                "patches": v.get("patches"),
                "env": v.get("env"),
                "llm_env": v.get("llm_env"),
                "tts_env": v.get("tts_env"),
            }
            for v in variants
        },
        "sampling_plans": plans,
        "apps": {
            vid: {
                "path": info.get("path"),
                "manifest_sha": info.get("manifest_sha"),
                "diff_vs_A": info.get("diff_vs_A"),
                "patches": info.get("patches"),
                "py_compile_ok": (info.get("py_compile") or {}).get("ok"),
            }
            for vid, info in apps_info["variants"].items()
        },
        "input_hashes": {
            "base_app_manifest_sha": manifest_sha(input_paths["base_app"]),
            "patch_gateway_sha256": sha256_file(input_paths["patch_gateway"]),
            "patch_asr_sha256": sha256_file(input_paths["patch_asr"]),
            "patch_spec_turn_sha256": sha256_file(input_paths["patch_spec_turn"]) if input_paths["patch_spec_turn"] else None,
            "probe_sha256": sha256_file(probe_p),
            "sysmon_sha256": sha256_file(sysmon_p),
            "mem_ledger_sha256": sha256_file(mem_p),
        },
        "env": {k: raw_env.get(k) for k in sorted(CONFIG_KEYS) if raw_env.get(k) is not None},
    }
    write_json(os.path.join(run_dir, "manifest.json"), manifest)
    # Strip arm env from stack base; cfg overrides workers/gateway defaults
    base_env = strip_arm_env(raw_env)
    cm = StackManager(cfg, base_env, args, ctx["stack_run_dir"])
    cells: List[Dict[str, Any]] = []
    mem_snaps: List[Dict[str, Any]] = []
    exceptions: List[str] = []
    startup_info: Dict[str, Any] = {}
    cleanup_info: Dict[str, Any] = {}
    pre["checks"]["preflight_mem"] = read_meminfo()
    try:
        a_dir = apps_info["variants"]["A"]["path"]
        emit(f"[p1_ab] starting isolated stack once (variant A app {a_dir}) ...")
        st = cm.start_stack(a_dir, "variant_A")
        startup_info = {
            "label": "variant_A",
            "elapsed_s": st.get("elapsed_s"),
            "ts": utc_iso(),
        }
        emit(f"[p1_ab] stack ready in {st.get('elapsed_s')}s")
        # initial steady snapshot pre-probe
        mem_snaps.append(do_mem_snapshot(ctx, cm, "stack_started"))
        if args.smoke_only:
            plan = plans[0]
            plan_env = plan.get("env") or {}
            for variant in variants:
                vid = variant["id"]
                cell_id = f"smoke_{vid}"
                cell_dir = os.path.join(run_dir, "cells", cell_id)
                os.makedirs(cell_dir, exist_ok=True)
                switch = switch_variant(cm, variant, apps_info["variants"][vid], plan_env, args, ctx, fresh_gateway=True)
                env_info = write_cell_env(ctx, cm, cell_dir, cell_id, variant, plan, switch, {"purpose": "smoke 1-turn"})
                env_txt = env_info["path"]
                eligible = env_txt_eligible(env_txt)
                meta = {
                    "sampling": plan["id"],
                    "pair": 1,
                    "order": "smoke",
                    "order_idx": 0,
                    "variant": vid,
                    "cell_id": cell_id,
                    "env_txt": env_txt,
                    "eligible": eligible,
                }
                emit(f"[p1_ab] smoke probe variant={vid} ...")
                probe = run_probe(
                    cm, args, ctx,
                    label=f"smoke_{vid}",
                    cell_dir=cell_dir,
                    meta=meta,
                    role="smoke",
                    wavs=[pre["wavs"][0]],
                    rounds=1, warmup=0, per_conn=1,
                    json_out=os.path.join(cell_dir, "smoke.json"),
                    log_out=os.path.join(cell_dir, "smoke.log"),
                    save_pcm_dir=os.path.join(cell_dir, "pcm"),
                )
                spec_used = finalize_spec_summary(probe["spec"]["used"])
                cell = {
                    "cell_id": cell_id,
                    "sampling": plan["id"],
                    "pair": 1,
                    "variant": vid,
                    "order": "smoke",
                    "order_idx": 0,
                    "env_txt": env_txt,
                    "eligible": eligible,
                    "switch": switch,
                    "smoke": probe,
                    "spec": spec_used,
                    "rows": probe["metric_rows"],
                    "env": env_info,
                }
                cells.append(cell)
                write_json(
                    os.path.join(cell_dir, "cell.json"),
                    {
                        k: (sanitize_probe_result_for_json(v) if k == "smoke" else v)
                        for k, v in cell.items()
                        if k not in ("rows", "env")
                    },
                )
            mem_snaps.append(do_mem_snapshot(ctx, cm, "smoke_final"))
        else:
            for plan in plans:
                sid = plan["id"]
                plan_env = plan.get("env") or {}
                for pair in range(1, int(args.pairs) + 1):
                    order = list(variants) if pair % 2 == 1 else list(reversed(variants))
                    order_label = "".join(v["id"] for v in order)
                    for idx, variant in enumerate(order):
                        vid = variant["id"]
                        cell_id = f"{sid}_p{pair}_{order_label}_{vid}_i{idx}"
                        cell_dir = os.path.join(run_dir, "cells", cell_id)
                        os.makedirs(cell_dir, exist_ok=True)
                        emit(f"[p1_ab] cell={cell_id} sampling={sid} pair={pair} order={order_label} variant={vid} ...")
                        switch = switch_variant(
                            cm, variant, apps_info["variants"][vid], plan_env, args, ctx, fresh_gateway=True
                        )
                        env_info = write_cell_env(
                            ctx, cm, cell_dir, cell_id, variant, plan, switch,
                            {"pair": pair, "order": order_label, "order_idx": idx},
                        )
                        env_txt = env_info["path"]
                        eligible = env_txt_eligible(env_txt)
                        meta = {
                            "sampling": sid,
                            "pair": pair,
                            "order": order_label,
                            "order_idx": idx,
                            "variant": vid,
                            "cell_id": cell_id,
                            "env_txt": env_txt,
                            "eligible": eligible,
                        }
                        cold = run_probe(
                            cm, args, ctx,
                            label=f"{cell_id}_cold",
                            cell_dir=cell_dir,
                            meta=meta,
                            role="cold",
                            wavs=pre["wavs"],
                            rounds=1, warmup=0, per_conn=1,
                            json_out=os.path.join(cell_dir, "cold.json"),
                            log_out=os.path.join(cell_dir, "cold.log"),
                            save_pcm_dir=os.path.join(cell_dir, "pcm"),
                        )
                        warm = run_probe(
                            cm, args, ctx,
                            label=f"{cell_id}_warm",
                            cell_dir=cell_dir,
                            meta=meta,
                            role="warm",
                            wavs=pre["wavs"],
                            rounds=int(args.warm_rounds) + int(args.warmup),
                            warmup=int(args.warmup),
                            per_conn=int(args.per_conn),
                            json_out=os.path.join(cell_dir, "warm.json"),
                            log_out=os.path.join(cell_dir, "warm.log"),
                            save_pcm_dir=os.path.join(cell_dir, "pcm"),
                        )
                        spec_used = finalize_spec_summary(
                            merge_spec_summaries([cold["spec"]["used"], warm["spec"]["used"]])
                        )
                        cell = {
                            "cell_id": cell_id,
                            "sampling": sid,
                            "pair": pair,
                            "variant": vid,
                            "order": order_label,
                            "order_idx": idx,
                            "env_txt": env_txt,
                            "eligible": eligible,
                            "switch": switch,
                            "cold": cold,
                            "warm": warm,
                            "spec": spec_used,
                            "rows": cold["metric_rows"] + warm["metric_rows"],
                            "env": env_info,
                        }
                        cells.append(cell)
                        write_json(
                            os.path.join(cell_dir, "cell.json"),
                            {
                                "cell_id": cell_id,
                                "sampling": sid,
                                "pair": pair,
                                "variant": vid,
                                "order": order_label,
                                "order_idx": idx,
                                "env_txt": env_txt,
                                "eligible": eligible,
                                "switch": switch,
                                "cold": sanitize_probe_result_for_json(cold),
                                "warm": sanitize_probe_result_for_json(warm),
                                "spec": spec_used,
                                "env": {k: v for k, v in env_info.items() if k != "env"},
                            },
                        )
                        if not any(s.get("label") == "steady_state" for s in mem_snaps):
                            mem_snaps.append(do_mem_snapshot(ctx, cm, "steady_state"))
                        nrows = len(cell["rows"])
                        rerr = [r.get("error") for r in cell["rows"] if r.get("error")]
                        emit(
                            f"[p1_ab] cell={cell_id} done rows={nrows} errors={len(rerr)} "
                            f"cold_ttfa={(cold.get('metric_rows') or [{}])[0].get('client_ttfa_ms')} "
                            f"warm_spec={spec_used.get('adopted')}/{spec_used.get('triggered')}"
                        )
                # optional multi-turn w_2s phase per variant (exercises history + discard/adopt)
                if args.multi_turn:
                    mt_wavs = [pre["wavs"][0], input_paths["multi_turn_wav"]]
                    for variant in variants:
                        vid = variant["id"]
                        cell_id = f"{sid}_multiturn_{vid}"
                        cell_dir = os.path.join(run_dir, "cells", cell_id)
                        os.makedirs(cell_dir, exist_ok=True)
                        switch = switch_variant(cm, variant, apps_info["variants"][vid], plan_env, args, ctx, fresh_gateway=True)
                        env_info = write_cell_env(ctx, cm, cell_dir, cell_id, variant, plan, switch, {"purpose": "multi-turn w_2s"})
                        env_txt = env_info["path"]
                        eligible = env_txt_eligible(env_txt)
                        meta = {
                            "sampling": sid,
                            "pair": 0,
                            "order": "multiturn",
                            "order_idx": 0,
                            "variant": vid,
                            "cell_id": cell_id,
                            "env_txt": env_txt,
                            "eligible": eligible,
                        }
                        emit(f"[p1_ab] multi-turn probe variant={vid} wavs={[os.path.basename(x) for x in mt_wavs]} ...")
                        mt = run_probe(
                            cm, args, ctx,
                            label=f"{cell_id}",
                            cell_dir=cell_dir,
                            meta=meta,
                            role="multiturn",
                            wavs=mt_wavs,
                            rounds=max(2, int(args.multi_turn_rounds)),
                            warmup=0,
                            per_conn=int(args.multi_turn_per_conn),
                            json_out=os.path.join(cell_dir, "multiturn.json"),
                            log_out=os.path.join(cell_dir, "multiturn.log"),
                            save_pcm_dir=os.path.join(cell_dir, "pcm"),
                        )
                        spec_used = finalize_spec_summary(mt["spec"]["used"])
                        cell = {
                            "cell_id": cell_id,
                            "sampling": sid,
                            "pair": 0,
                            "variant": vid,
                            "order": "multiturn",
                            "order_idx": 0,
                            "env_txt": env_txt,
                            "eligible": eligible,
                            "switch": switch,
                            "multiturn": mt,
                            "spec": spec_used,
                            "rows": mt["metric_rows"],
                            "env": env_info,
                        }
                        cells.append(cell)
                        write_json(
                            os.path.join(cell_dir, "cell.json"),
                            {
                                "cell_id": cell_id,
                                "sampling": sid,
                                "variant": vid,
                                "env_txt": env_txt,
                                "eligible": eligible,
                                "switch": switch,
                                "multiturn": sanitize_probe_result_for_json(mt),
                                "spec": spec_used,
                            },
                        )
                mem_snaps.append(do_mem_snapshot(ctx, cm, f"after_alternating_{sid}"))
            mem_snaps.append(do_mem_snapshot(ctx, cm, "final"))
    except BaseException as exc:
        import traceback

        tb = traceback.format_exc()
        exceptions.append(f"{type(exc).__name__}: {exc}")
        emit(f"[p1_ab] EXCEPTION: {exc}\n{tb}")
        try:
            with open(os.path.join(run_dir, "error.log"), "a", encoding="utf-8") as fh:
                fh.write(f"=== {utc_iso()} ===\n{tb}\n")
        except Exception:
            pass
    finally:
        try:
            cleanup_info = cm.stop_all(quiet=False)
        except Exception as exc:
            cleanup_info = {"error": f"{type(exc).__name__}: {exc}"}
        cleanup_verified = False
        try:
            if isinstance(cleanup_info, dict):
                cleanup_verified = bool(
                    cleanup_info.get("all_verified_stopped")
                    or (
                        cleanup_info
                        and all(
                            (cleanup_info.get(s) or {}).get("stopped")
                            or (cleanup_info.get(s) or {}).get("was_dead")
                            or (cleanup_info.get(s) or {}).get("skipped")
                            for s in ("gateway", "asr", "tts", "llm")
                        )
                    )
                )
        except Exception:
            cleanup_verified = False
        cleanup_info = cleanup_info if isinstance(cleanup_info, dict) else {"raw": cleanup_info}
        cleanup_info["active_marker_removed"] = False
        if cleanup_verified:
            try:
                if os.path.isfile(active_marker):
                    os.remove(active_marker)
                    cleanup_info["active_marker_removed"] = True
            except Exception:
                pass
    # Build + write summary even on partial failure
    summary = build_summary(
        args, ctx,
        run_id=run_id,
        run_dir=run_dir,
        work_dir=work_dir,
        final_dir=norm_abs(args.final_dir),
        variants=variants,
        apps_info=apps_info["variants"],
        sampling_plans=plans,
        cells=cells,
        mem_snaps=mem_snaps,
        preflight_res=pre,
        startup_info=startup_info,
        cleanup_info=cleanup_info,
        exceptions=exceptions,
    )
    summary["runtime_estimate"] = runtime_estimate(args, variants, plans)
    sjson = os.path.join(run_dir, "summary.json")
    smd = os.path.join(run_dir, "summary.md")
    write_json(sjson, summary)
    with open(smd, "w", encoding="utf-8") as fh:
        fh.write(render_summary_md(summary))
    # latest + timestamped copy under final_v2 (allowed output dir).
    # Smoke writes separate smoke_summary.* and NEVER overwrites full summary.*.
    try:
        latest_prefix = "smoke_summary" if args.smoke_only else "summary"
        write_json(os.path.join(ctx["final_dir"], f"{latest_prefix}.json"), summary)
        with open(os.path.join(ctx["final_dir"], f"{latest_prefix}.md"), "w", encoding="utf-8") as fh:
            fh.write(render_summary_md(summary))
        hist = os.path.join(ctx["final_dir"], "history")
        os.makedirs(hist, exist_ok=True)
        write_json(os.path.join(hist, f"{latest_prefix}_{run_id}.json"), summary)
        with open(os.path.join(hist, f"{latest_prefix}_{run_id}.md"), "w", encoding="utf-8") as fh:
            fh.write(render_summary_md(summary))
    except Exception as exc:
        emit(f"[p1_ab] WARNING: could not write final_v2 summary copy: {exc}")
    emit("")
    emit(render_summary_md(summary))
    if exceptions:
        return 1
    if args.smoke_only:
        ok = all(
            (c.get("smoke") or {}).get("rc") == 0
            and not (c.get("smoke") or {}).get("strict_failures")
            and bool((c.get("smoke") or {}).get("metric_rows"))
            and c.get("eligible")
            for c in cells
        )
        return 0 if ok and cells else 1
    return 0 if (summary.get("gates") or {}).get("overall_pass") else 1


def mode_dry_run(args: argparse.Namespace) -> int:
    input_paths = resolve_input_paths(args)
    cfg, raw_env, extra_llm, extra_tts = build_cfg_and_env(args)
    variants, verr = resolve_variants(
        args.variants,
        args.variant_env,
        args.variant_patches,
        args.variant_llm_env,
        args.variant_tts_env,
        getattr(args, "allow_c_interaction", False),
    )
    if verr:
        print(f"[p1_ab] ERROR: {verr}", file=sys.stderr)
        return 2
    if extra_llm or extra_tts:
        for v in variants:
            v.setdefault("llm_env", {}).update(extra_llm)
            v.setdefault("tts_env", {}).update(extra_tts)
    plans = build_sampling_plans(args)
    run_id = args.run_id or utc_now()
    args.run_id = run_id
    final_dir = norm_abs(args.final_dir)
    run_dir = os.path.join(final_dir, "runs", run_id)
    work_dir = norm_abs(args.work_dir) if args.work_dir else os.path.join(run_dir, "work")
    pre = preflight(args, cfg, input_paths, variants, "dry")
    print("=== NX P1 A/B DRY-RUN (no services started, no NX writes) ===")
    print(f"run_id={run_id}")
    print(f"final_dir={final_dir}  run_dir={run_dir}  work_dir={work_dir}")
    print(f"inputs={json.dumps({k: input_paths.get(k) for k in ('base_app','patch_gateway','patch_asr','patch_spec_turn','probe','sysmon','mem_ledger')}, ensure_ascii=False)}")
    print(f"wavs={pre['wavs']} multi_turn={args.multi_turn} multi_turn_wav={input_paths.get('multi_turn_wav')}")
    print(f"cfg ports={ {k: cfg.get(k) for k in ISOLATED_PORTS} } LLM_BIN={cfg.get('LLM_BIN')}")
    print("")
    print("Variants:")
    for v in variants:
        print(f"  {v['id']}: patches={v.get('patches')} env={v.get('env')} llm_env={v.get('llm_env')} tts_env={v.get('tts_env')}")
        print(f"      {v.get('desc')}")
    print("")
    print("Sampling plans:")
    for p in plans:
        print(f"  {p['id']}: env={p.get('env')}")
    est = runtime_estimate(args, variants, plans)
    print("")
    print("Schedule / runtime:")
    print(f"  pairs={args.pairs} warm_rounds={args.warm_rounds} warmup={args.warmup} per_conn={args.per_conn} smoke_only={args.smoke_only}")
    print(f"  estimate={json.dumps(est)}")
    print("")
    print("Preflight:")
    print(f"  ok_for_execute={pre['ok']}")
    for e in pre["errors"]:
        print(f"  BLOCKER: {e}")
    for w in pre["warnings"]:
        print(f"  WARN: {w}")
    # Local validation copy: patches apply + py_compile (base must succeed; spec if present must succeed)
    errors: List[str] = []
    if input_paths.get("base_app"):
        tmp = tempfile.mkdtemp(prefix="nx_p1_dryrun_")
        try:
            app_copy = os.path.join(tmp, "app")
            shutil.copytree(
                input_paths["base_app"], app_copy,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
            )
            targets = []
            for label, pth in (("gateway", input_paths.get("patch_gateway")), ("asr", input_paths.get("patch_asr"))):
                if not pth:
                    errors.append(f"base patch missing: {label}")
                    continue
                targets.extend(patch_targets(pth))
                r = apply_patch_to_dir(pth, app_copy)
                print(f"  dry-apply base/{label}: ok={r['ok']} rc={r['rc']} {r.get('stderr','')[:200]}")
                if not r["ok"]:
                    errors.append(f"base patch {label} failed: {r.get('stderr') or r.get('stdout')}")
            comp = py_compile_targets(sys.executable, app_copy, targets)
            print(f"  py_compile base: ok={comp.get('ok')} rc={comp.get('rc')} {comp.get('stderr','')[:200]}")
            if not comp.get("ok"):
                errors.append(f"py_compile base failed: {comp.get('stderr')}")
            # spec patch if available
            need_spec = any("spec_turn" in (v.get("patches") or []) for v in variants)
            spth = input_paths.get("patch_spec_turn")
            if spth:
                tmp2 = os.path.join(tmp, "app_spec")
                shutil.copytree(app_copy, tmp2)
                r2 = apply_patch_to_dir(spth, tmp2)
                print(f"  dry-apply spec_turn: ok={r2['ok']} rc={r2['rc']} {r2.get('stderr','')[:200]}")
                if not r2["ok"]:
                    errors.append(f"spec_turn patch failed: {r2.get('stderr') or r2.get('stdout')}")
                else:
                    c2 = py_compile_targets(sys.executable, tmp2, targets + patch_targets(spth))
                    print(f"  py_compile spec_turn: ok={c2.get('ok')} rc={c2.get('rc')} {c2.get('stderr','')[:200]}")
                    if not c2.get("ok"):
                        errors.append(f"py_compile spec failed: {c2.get('stderr')}")
            elif need_spec:
                print("  BLOCKER: gateway_spec_turn.patch not present yet — selected variants B/C/D cannot execute until provided/staged")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        errors.append("base_app missing for dry-run validation")
    ok = not errors
    print("")
    print(f"DRY-RUN {'OK' if ok else 'FAILED'} (execute_blocked={not pre['ok']})")
    if ok:
        print("Exact execute command (ONLY after queued jobs finish; inside nx_locked.sh):")
        bundle = os.path.join(work_dir, "bundle")
        print(
            f"  /home/wwxq/apxopt/scripts/nx_locked.sh 'cd {bundle} && "
            f"NX_SYSTEM_UNDER_LOCK=1 LLM_BIN=/home/wwxq/apxopt/libs/llm/apxinf-llm-server-r2f "
            f"APXINF_LLM_WARM_BUCKETS=1 APXINF_TTS_PREFILL_GRAPH_BUCKETS=2 "
            f"python3 run_p1_ab.py --execute --run-id {run_id}'"
        )
        print(f"  smoke: ... python3 run_p1_ab.py --smoke-only --run-id {run_id}_smoke")
    return 0 if ok else 2


# ===========================================================================
# Stage-remote: package local clean app_base + patches + runner -> NX new work dir
# ===========================================================================
def stage_remote(args: argparse.Namespace) -> int:
    input_paths = resolve_input_paths(args)
    variants, verr = resolve_variants(
        args.variants,
        args.variant_env,
        args.variant_patches,
        args.variant_llm_env,
        args.variant_tts_env,
        getattr(args, "allow_c_interaction", False),
    )
    if verr:
        print(f"[p1_ab] ERROR: {verr}", file=sys.stderr)
        return 2
    need_spec = any("spec_turn" in (v.get("patches") or []) for v in variants)
    errors = []
    for k in ("base_app", "patch_gateway", "patch_asr", "probe", "sysmon", "mem_ledger"):
        if not input_paths.get(k):
            errors.append(f"missing local input {k}")
    if need_spec and not input_paths.get("patch_spec_turn"):
        errors.append("gateway_spec_turn.patch missing (needed by selected variants B/C/D); pass --patch-spec-turn")
    script_dir = input_paths["script_dir"]
    for fn in ("run_p1_ab.py", "run_p1_ab.sh", "RUN_P1.md"):
        if not os.path.isfile(os.path.join(script_dir, fn)):
            if fn == "run_p1_ab.py":
                errors.append(f"missing {fn} in {script_dir}")
            else:
                print(f"[p1_ab] WARN: {fn} not found in {script_dir} yet (will skip in bundle)")
    if errors:
        for e in errors:
            print(f"[p1_ab] ERROR: {e}", file=sys.stderr)
        return 2
    final_dir = norm_abs(args.remote_final_dir or args.final_dir)
    ferr = validate_final_dir(final_dir)
    if ferr:
        print(f"[p1_ab] ERROR: {ferr}", file=sys.stderr)
        return 2
    run_id = args.run_id or utc_now()
    if not valid_run_id(run_id):
        print(f"[p1_ab] ERROR: invalid run-id {run_id!r} (must be single safe path segment, not . or ..)", file=sys.stderr)
        return 2
    work_dir = norm_abs(args.work_dir) if args.work_dir else os.path.join(final_dir, "runs", run_id, "work")
    if not is_under(work_dir, os.path.join(final_dir, "runs")):
        print(f"[p1_ab] ERROR: remote work_dir must be under {final_dir}/runs/<UTC>/work; got {work_dir}", file=sys.stderr)
        return 2
    for bad in FORBIDDEN_OUTPUT_PREFIXES:
        if is_under(work_dir, bad):
            print(f"[p1_ab] ERROR: refusing forbidden work path {work_dir}", file=sys.stderr)
            return 2
    bundle_dir = os.path.join(work_dir, "bundle")
    tmp = tempfile.mkdtemp(prefix="nx_p1_stage_")
    try:
        b = os.path.join(tmp, "bundle")
        os.makedirs(os.path.join(b, "patches"), exist_ok=True)
        shutil.copytree(
            input_paths["base_app"], os.path.join(b, "app_base"),
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        )
        for src, dst in (
            (input_paths["patch_gateway"], os.path.join(b, "patches", "gateway_session_orchestrator.patch")),
            (input_paths["patch_asr"], os.path.join(b, "patches", "asr_worker_raw_pcm.patch")),
        ):
            shutil.copy2(src, dst)
        if input_paths.get("patch_spec_turn"):
            shutil.copy2(
                input_paths["patch_spec_turn"],
                os.path.join(b, "patches", "gateway_spec_turn.patch"),
            )
        shutil.copy2(input_paths["probe"], os.path.join(b, "nx_system_probe.py"))
        shutil.copy2(input_paths["sysmon"], os.path.join(b, "nx_sysmon.py"))
        shutil.copy2(input_paths["mem_ledger"], os.path.join(b, "mem_ledger.py"))
        for fn in ("run_p1_ab.py", "run_p1_ab.sh", "RUN_P1.md"):
            fp = os.path.join(script_dir, fn)
            if os.path.isfile(fp):
                shutil.copy2(fp, os.path.join(b, fn))
        files = []
        for dp, dn, fns in os.walk(b):
            dn[:] = sorted(dn)
            for fn in sorted(fns):
                fp = os.path.join(dp, fn)
                rel = os.path.relpath(fp, b)
                files.append({"path": rel, "bytes": os.path.getsize(fp), "sha256": sha256_file(fp)})
        manifest = {
            "created_ts": utc_iso(),
            "run_id": run_id,
            "variants": [v["id"] for v in variants],
            "remote_work_dir": work_dir,
            "remote_bundle_dir": bundle_dir,
            "files": files,
            "spec_patch_present": bool(input_paths.get("patch_spec_turn")),
            "note": "staged from local clean app_base; never reads NX live app",
        }
        write_json(os.path.join(b, "MANIFEST.json"), manifest)
        tar_path = os.path.join(tmp, f"nx_p1_bundle_{run_id}.tar.gz")
        with tarfile.open(tar_path, "w:gz") as tf:
            tf.add(b, arcname="bundle")
        tar_sha = sha256_file(tar_path)
        remote_tar = f"/tmp/nx_p1_bundle_{run_id}.tar.gz"
        cmd = (
            f"cd {bundle_dir} && NX_SYSTEM_UNDER_LOCK=1 "
            f"LLM_BIN=/home/wwxq/apxopt/libs/llm/apxinf-llm-server-r2f "
            f"APXINF_LLM_WARM_BUCKETS=1 APXINF_TTS_PREFILL_GRAPH_BUCKETS=2 "
            f"python3 run_p1_ab.py --execute --run-id {run_id}"
        )
        print("=== NX P1 STAGE-REMOTE ===")
        print(f"local tar={tar_path} sha256={tar_sha} bytes={os.path.getsize(tar_path)}")
        print(f"remote host={args.nx_host} work_dir={work_dir} bundle={bundle_dir}")
        print(f"manifest_files={len(files)} spec_patch_present={manifest['spec_patch_present']}")
        print(f"ssh: ssh -o BatchMode=yes {args.nx_host} 'mkdir -p {shlex.quote(bundle_dir)}'")
        print(f"scp: scp {shlex.quote(tar_path)} {args.nx_host}:{shlex.quote(remote_tar)}")
        print(f"extract: ssh {args.nx_host} 'tar -xzf {shlex.quote(remote_tar)} -C {shlex.quote(work_dir)} && rm -f {shlex.quote(remote_tar)} && chmod +x {shlex.quote(bundle_dir)}/run_p1_ab.sh'")
        print("queue command (ONLY after queued joint/ASR jobs finish):")
        print(f"  ssh {args.nx_host} \"/home/wwxq/apxopt/scripts/nx_locked.sh '{cmd}'\"")
        if args.dry_run:
            print("(stage-remote dry-run: no ssh/scp executed)")
            return 0
        for c in (
            ["ssh", "-o", "BatchMode=yes", args.nx_host, f"mkdir -p {shlex.quote(bundle_dir)}"],
            ["scp", tar_path, f"{args.nx_host}:{remote_tar}"],
            [
                "ssh", "-o", "BatchMode=yes", args.nx_host,
                f"tar -xzf {shlex.quote(remote_tar)} -C {shlex.quote(work_dir)} && rm -f {shlex.quote(remote_tar)} && chmod +x {shlex.quote(bundle_dir)}/run_p1_ab.sh",
            ],
        ):
            r = run_capture(c, timeout=300.0)
            if r["rc"] != 0:
                print(f"[p1_ab] ERROR remote command failed rc={r['rc']}: {c}\n{r['stderr']}", file=sys.stderr)
                return 2
        print(f"[p1_ab] staged to {bundle_dir} (run_id={run_id})")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ===========================================================================
# Cleanup-only / cleanup-active (verified isolated PIDs only)
# ===========================================================================
def cleanup_run_dir(run_dir: str, final_dir: str, quiet: bool = False) -> Dict[str, Any]:
    run_dir = norm_abs(run_dir)
    final_dir = norm_abs(final_dir)
    if not is_under(run_dir, os.path.join(final_dir, "runs")):
        return {"ok": False, "error": f"run_dir not under {final_dir}/runs: {run_dir}"}
    for bad in FORBIDDEN_OUTPUT_PREFIXES:
        if is_under(run_dir, bad):
            return {"ok": False, "error": f"refusing forbidden run_dir {run_dir}"}
    stack_run = os.path.join(run_dir, "stack", "run")
    runtime = read_json(os.path.join(run_dir, "stack", "runtime.json")) or {}
    service_app_dir = runtime.get("service_app_dir") or {}
    ports = runtime.get("ports") or dict(ISOLATED_PORTS)
    for k, v in ports.items():
        try:
            if int(v) in FORBIDDEN_PORTS:
                return {"ok": False, "error": f"refusing production port in runtime.json {k}={v}"}
        except Exception:
            pass
    # Fallback app dirs if runtime missing: staged apps under work/apps/app_*
    work_dir = os.path.join(run_dir, "work")
    app_candidates = []
    apps_root = os.path.join(work_dir, "apps")
    if os.path.isdir(apps_root):
        for fn in sorted(os.listdir(apps_root)):
            cand = os.path.join(apps_root, fn)
            if fn.startswith("app_") and os.path.isdir(cand):
                app_candidates.append(cand)
    for svc in ("gateway", "asr", "tts", "llm"):
        if svc not in service_app_dir and app_candidates:
            # Try all staged variant apps; verify_isolated_pid checks exact cmdline path.
            for cand in app_candidates:
                if svc == "llm":
                    service_app_dir[svc] = cand
                    break
                pf = os.path.join(stack_run, f"{svc}.pid")
                pid = _read_pid(pf)
                cmd = _proc_cmdline(pid) if pid else ""
                if cand in cmd:
                    service_app_dir[svc] = cand
                    break
            else:
                service_app_dir.setdefault(svc, app_candidates[0])
    res = cleanup_stack_pids(stack_run, service_app_dir, ports, quiet=True)
    ok = all(
        (v.get("stopped") or v.get("was_dead") or v.get("skipped")) for v in res.values()
    )
    # Remove runtime + active marker ONLY after verified stop of all known PIDs.
    if ok:
        try:
            os.remove(os.path.join(run_dir, "stack", "runtime.json"))
        except FileNotFoundError:
            pass
        marker = os.path.join(final_dir, ".active_run.json")
        mk = read_json(marker)
        if isinstance(mk, dict) and norm_abs(str(mk.get("run_dir") or "")) == run_dir:
            try:
                os.remove(marker)
            except FileNotFoundError:
                pass
    return {"ok": ok, "run_dir": run_dir, "pids": res, "ts": utc_iso()}


def mode_cleanup(args: argparse.Namespace) -> int:
    final_dir = norm_abs(args.final_dir)
    if args.cleanup_only:
        if not args.run_dir:
            print("[p1_ab] ERROR: --cleanup-only requires --run-dir", file=sys.stderr)
            return 2
        res = cleanup_run_dir(args.run_dir, final_dir, quiet=args.quiet)
    else:
        marker = os.path.join(final_dir, ".active_run.json")
        mk = read_json(marker)
        if not isinstance(mk, dict):
            print(f"[p1_ab] cleanup-active: no active marker at {marker}")
            return 0
        run_dir = str(mk.get("run_dir") or "")
        if not run_dir:
            print("[p1_ab] cleanup-active: marker missing run_dir", file=sys.stderr)
            return 2
        res = cleanup_run_dir(run_dir, final_dir, quiet=args.quiet)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if res.get("ok") else 1


# ===========================================================================
# CLI
# ===========================================================================
def run_self_test() -> int:
    """Local synthetic tests (no services/NX)."""
    import math

    failures: List[str] = []

    def chk(name: str, cond: bool, detail: Any = "") -> None:
        if not cond:
            failures.append(f"{name}: {detail}")
        print(f"[self-test] {name}: {'PASS' if cond else 'FAIL'} {detail}")

    # 1) exact-key JSONL repro: adopt row (rate 0.5?) + discard row with waste 500
    rows = [
        {
            "seq": 1,
            "turn": 1,
            "spec_attempted": 1,
            "spec_adopt": 1,
            "spec_discard": 0,
            "spec_state": "S3_ADOPTED",
            "spec_waste_ms": 0.0,
            "spec_adopt_rate": 0.5,
            "spec_lead_ms": 120.0,
            "spec_launch_ts": 1.0,
            "spec_adopt_ts": 2.0,
        },
        {
            "seq": 2,
            "turn": 2,
            "spec_attempted": 1,
            "spec_adopt": 0,
            "spec_discard": 1,
            "spec_state": "S4_DISCARDING",
            "spec_waste_ms": 500.0,
            "spec_adopt_rate": 0.5,
            "spec_lead_ms": 40.0,
            "spec_launch_ts": 3.0,
            "spec_adopt_ts": None,
        },
    ]
    ev = extract_spec_from_json_records(rows)
    fs = finalize_spec_summary(ev)
    chk("jsonl_repro_counts", (ev["triggered"], ev["adopted"], ev["discarded"]) == (2, 1, 1), (ev["triggered"], ev["adopted"], ev["discarded"]))
    chk("jsonl_repro_rate_0.5", fs["adopt_rate"] == 0.5, fs["adopt_rate"])
    chk("jsonl_repro_waste_500_only", ev["waste_ms"] == [500.0], ev["waste_ms"])
    chk("adopt_row_zero_waste_not_added", fs["waste_ms_n"] == 1, fs["waste_ms_n"])
    # duplicate seq deduped
    ev_dup = extract_spec_from_json_records(rows + [dict(rows[1])])
    chk("jsonl_dedup_seq", (ev_dup["triggered"], ev_dup["adopted"], ev_dup["discarded"]) == (2, 1, 1) and ev_dup["duplicates_skipped"] == 1, (ev_dup["triggered"], ev_dup["adopted"], ev_dup["discarded"], ev_dup.get("duplicates_skipped")))
    # spec_adopt_rate alone must not mark adopted/triggered
    ev_rate = extract_spec_from_json_records([{"seq": 9, "spec_adopt_rate": 0.75, "spec_adopt_ts": 12.0, "spec_adopt_perf": 12.0}])
    chk("no_rate_ts_alias_match", (ev_rate["triggered"], ev_rate["adopted"], ev_rate["discarded"], ev_rate["waste_ms"]) == (0, 0, 0, []), ev_rate)

    # 2) gateway log fallback: single discard line counted once, waste once, negative first_clause_ready
    log_discard = (
        "[gw] ttfa=100.0 | asr_wait=5.0 asr_ms=10.0 llm_ttft=20.0 "
        "first_clause_ready=-3.5 tts_first=40.0 | clause='x' "
        "spec_adopt=0 spec_waste_ms=450.0 spec_lead_ms=12.0\n"
    )
    evl = extract_spec_from_text(log_discard)
    chk("log_discard_single_count", (evl["triggered"], evl["adopted"], evl["discarded"]) == (1, 0, 1), (evl["triggered"], evl["adopted"], evl["discarded"]))
    chk("log_discard_waste_once", evl["waste_ms"] == [450.0], evl["waste_ms"])
    chk("log_discard_rate_0", finalize_spec_summary(evl)["adopt_rate"] == 0.0, finalize_spec_summary(evl)["adopt_rate"])
    gl = parse_gateway_log(log_discard)
    chk("ttfa_negative_first_clause_ready", bool(gl.get("ttfa_rows")) and gl["ttfa_rows"][0].get("first_clause_ready") == -3.5, gl.get("ttfa_rows"))
    log_adopt = "[gw] ttfa=80.0 | asr_wait=5.0 asr_ms=10.0 llm_ttft=20.0 first_clause_ready=15.0 tts_first=35.0 | clause='你好' spec_adopt=1 spec_lead_ms=90.0 spec_waste_ms=0.0\n"
    evla = extract_spec_from_text(log_adopt)
    chk("log_adopt_count", (evla["triggered"], evla["adopted"], evla["discarded"], evla["waste_ms"]) == (1, 1, 0, []), (evla["triggered"], evla["adopted"], evla["discarded"], evla["waste_ms"]))

    # 3) variants: multi selector A/B + C disabled unless ack
    vs, err = resolve_variants("A,B", ["A/B:LLM_STOP_DURING_TTS=0"])
    envs = {v["id"]: v["env"] for v in vs} if vs else {}
    chk("multi_variant_selector", err is None and envs.get("A", {}).get("LLM_STOP_DURING_TTS") == "0" and envs.get("B", {}).get("LLM_STOP_DURING_TTS") == "0", (err, envs))
    vc_bad, err_c = resolve_variants("A,B,C")
    chk("variant_c_requires_ack", vc_bad == [] and err_c is not None and "--allow-c-interaction" in err_c, err_c)
    vc_ok, err_c2 = resolve_variants("A,B,C", allow_c_interaction=True)
    c_env = {v["id"]: v["env"] for v in vc_ok}.get("C", {}) if vc_ok else {}
    chk("variant_c_ack_and_env1", err_c2 is None and c_env.get("VAD_DYNAMIC_FINALIZE") == "1" and c_env.get("VAD_DYNAMIC_GUARD_FRAMES") == "8", (err_c2, c_env))

    # 4) pcts no p99 n<200; no p99 at n=199, present at n=200
    p199 = pcts([float(i) for i in range(199)])
    p200 = pcts([float(i) for i in range(200)])
    chk("no_p99_n_lt_200", "p99" not in p199 and p199.get("n") == 199 and p200.get("n") == 200 and "p99" in p200, (p199.get("p99_note"), p200.get("p99")))

    # 4b) env.txt records matched policy + greedy temperature
    et = build_env_text(
        {
            "LLM_STOP_DURING_TTS": "0",
            "GW_LLM_TEMPERATURE": "0",
            "VAD_SPEC_TURN": "1",
            "PATH": "/bin",
        }
    )
    chk(
        "env_txt_records_policy_greedy",
        "LLM_STOP_DURING_TTS=0" in et
        and "GW_LLM_TEMPERATURE=0" in et
        and "VAD_SPEC_TURN=1" in et
        and "PATH=" not in et,
        et.replace("\n", "|"),
    )

    # 5) env strip hardening
    e = strip_arm_env({"APXINF_TTS_I8_GRID": "32", "APXINF_TTS_BF16_GRID": "8", "APXINF_GEMV_W8": "16", "APXINF_LLM_WARM_BUCKETS": "1", "VAD_SPEC_TURN": "1", "PATH": "/bin"})
    chk("strip_arm_env", "APXINF_TTS_I8_GRID" not in e and "APXINF_TTS_BF16_GRID" not in e and "APXINF_GEMV_W8" not in e and e.get("APXINF_LLM_WARM_BUCKETS") == "1" and "VAD_SPEC_TURN" not in e, e)

    print(f"[self-test] RESULT: {'OK' if not failures else 'FAILED'} ({len(failures)} failures)")
    if failures:
        for f in failures:
            print("  FAIL:", f)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Targeted isolated NX E2E A/B runner for P1 speculative-turn patch (dry-run default).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    ap.add_argument("--dry-run", action="store_true", help="validate locally, no services/NX writes (default)")
    ap.add_argument("--execute", action="store_true", help="run full A/B suite (requires NX_SYSTEM_UNDER_LOCK=1)")
    ap.add_argument("--smoke-only", action="store_true", help="execute 1-turn smoke per variant (requires lock)")
    ap.add_argument("--allow-c-interaction", action="store_true", default=False, help="explicitly acknowledge variant C is interaction-only / unreachable under P1 (not main arm)")
    ap.add_argument("--self-test", action="store_true", default=False, help="run local synthetic unit tests (exact-key spec parsing/dedup, TTFA regex, variants) and exit")
    ap.add_argument("--list-variants", action="store_true")
    ap.add_argument("--stage-remote", action="store_true", help="package local clean app_base+patches+runner and scp to new NX work dir")
    ap.add_argument("--cleanup-only", action="store_true")
    ap.add_argument("--cleanup-active", action="store_true")
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--final-dir", default=DEFAULT_FINAL_DIR)
    ap.add_argument("--remote-final-dir", default=DEFAULT_FINAL_DIR)
    ap.add_argument("--work-dir", default="")
    ap.add_argument("--run-id", default="")
    ap.add_argument("--nx-host", default="nx")
    ap.add_argument("--variants", default=DEFAULT_VARIANTS)
    ap.add_argument("--variant-env", action="append", default=[], help="ID:K=V[,K=V] (gateway env)")
    ap.add_argument("--variant-llm-env", action="append", default=[], help="ID:K=V[,K=V] (worker LLM env)")
    ap.add_argument("--variant-tts-env", action="append", default=[], help="ID:K=V[,K=V] (worker TTS env)")
    ap.add_argument("--variant-patches", action="append", default=[], help="ID:base,spec_turn")
    ap.add_argument("--extra-llm-env", action="append", default=[], help="global worker LLM env K=V (all variants)")
    ap.add_argument("--extra-tts-env", action="append", default=[], help="global worker TTS env K=V (all variants)")
    ap.add_argument("--patch-gateway", default="")
    ap.add_argument("--patch-asr", default="")
    ap.add_argument("--patch-spec-turn", default="")
    ap.add_argument("--patch-llm-hold", default="")
    ap.add_argument("--base-app", default="")
    ap.add_argument("--probe", default="")
    ap.add_argument("--sysmon", default="")
    ap.add_argument("--mem-ledger", default="")
    ap.add_argument("--pairs", type=int, default=5)
    ap.add_argument("--warm-rounds", type=int, default=4)
    ap.add_argument("--warmup", type=int, default=1)
    ap.add_argument("--per-conn", type=int, default=1)
    ap.add_argument("--llm-temperature", default=None, help="single sampling plan GW_LLM_TEMPERATURE override (e.g. 0)")
    ap.add_argument("--sampling", choices=["both", "default", "greedy"], default="both")
    ap.add_argument("--wav", action="append", default=None, help="repeatable; default weather wav")
    ap.add_argument("--multi-turn", action="store_true", help="extra w_2s multi-turn phase per variant (per-conn>1)")
    ap.add_argument("--multi-turn-wav", default="")
    ap.add_argument("--multi-turn-rounds", type=int, default=4)
    ap.add_argument("--multi-turn-per-conn", type=int, default=2)
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--sysmon-interval", type=float, default=0.05)
    ap.add_argument("--clock-median-ghz", type=float, default=1.170)
    ap.add_argument("--clock-min-ghz", type=float, default=1.160)
    ap.add_argument("--clock-ramp-exclude-ms", type=float, default=150.0)
    ap.add_argument("--mem-avail-min-mib", type=float, default=2048.0)
    ap.add_argument("--swap-growth-tolerance-kb", type=int, default=1024)
    ap.add_argument("--restart-tts-between-variants", action="store_true", default=False)
    ap.add_argument("--tts-exact-texts-file", default="")
    ap.add_argument("--tts-grid-fallback", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--llm-bin", default="")
    ap.add_argument("--nx-stack-py", default="")
    ap.add_argument("--llm-model-dir", default="")
    ap.add_argument("--tts-lib-dir", default="")
    ap.add_argument("--tts-model-dir", default="")
    ap.add_argument("--tts-voicepack", default="")
    ap.add_argument("--asr-so-dir", default="")
    ap.add_argument("--smart-turn-onnx", default="")
    ap.add_argument("--quiet", action="store_true", default=False)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.self_test:
        return run_self_test()
    if args.list_variants:
        print(json.dumps(BUILTIN_VARIANTS, ensure_ascii=False, indent=1))
        return 0
    if args.cleanup_only or args.cleanup_active:
        return mode_cleanup(args)
    if args.stage_remote:
        return stage_remote(args)
    if args.execute or args.smoke_only:
        if args.dry_run:
            print("[p1_ab] ERROR: --dry-run conflicts with --execute/--smoke-only", file=sys.stderr)
            return 2
        return run_suite(args)
    return mode_dry_run(args)


if __name__ == "__main__":
    sys.exit(main())
