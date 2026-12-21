#!/usr/bin/env python3
"""Follow-up isolated-NX edge/soak fix verification driver.

Owns only /tmp/nx_edge2_20261218 and
/home/wwxq/apxopt/results/nx_system/final_v2/edge_20261218b, ports 18400-18404.
Never touches production 8100-8104 or other agents' dirs.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

WORK_ROOT = "/tmp/nx_edge2_20261218"
STATE_ROOT = "/home/wwxq/apxopt/results/nx_system/final_v2/edge_20261218b"
APPS_DIR = os.path.join(STATE_ROOT, "apps")
HARNESS_STACK = "/home/wwxq/apxopt/nx_harness/stack"
START_STACK = os.path.join(HARNESS_STACK, "start_stack.sh")
STOP_STACK = os.path.join(HARNESS_STACK, "stop_stack.sh")
PORTS = [18400, 18401, 18402, 18403, 18404]
_VENV_PY = "/home/wwxq/Projects/users/wangchaofan/apxinf-voice/.venv/bin/python"
PY = _VENV_PY if os.path.exists(_VENV_PY) else sys.executable

BASE_ENV = {
    "LLM_BIN": "/home/wwxq/apxopt/libs/llm/apxinf-llm-server-r2f",
    "APXINF_LLM_WARM_BUCKETS": "1",
    "APXINF_TTS_PREFILL_GRAPH_BUCKETS": "2",
}
E_ENV = {
    "APXINF_QWEN3TTS_STREAM_FRAMES": "2",
    "APXINF_QWEN3TTS_MAX_WINDOW": "3",
    "VAD_SPEC_TURN": "1",
    "VAD_SPEC_TURN_MIN_SILENCE": "8",
    "SPEC_PCM_MAX_BYTES": "96000",
    "SPEC_MAX_CLAUSES": "1",
    "VAD_SPEC_ASR_FRAMES": "2",
    "VAD_TEXT_ENDPOINT": "1",
    "TTS_TEXT_SAFE": "1",
    "TTS_TRIM_LEAD": "1",
    "TTS_RETRY_SILENT": "1",
    "TTS_PUNCT_DEDUP": "1",
    "LLM_STOP_DURING_TTS": "1",
    "LLM_STOP_HOLD_CLAUSE": "1",
    "CLAUSE_NEXT_MIN_CHARS": "8",
    "CLAUSE_NEXT_SOFT_MIN_CHARS": "4",
    "CLAUSE_CONT_PUNCT": "1",
}
STRIP_ENV_PREFIXES = (
    "LLM_STOP_", "TTS_", "VAD_", "CLAUSE_", "SPEC_", "EDGE_",
    "APXINF_QWEN3TTS_", "APXINF_TTS_", "APXINF_LLM_", "NX_STACK_",
    "PROBE_", "GW_", "LLM_PID", "TTS_STREAM", "ASR_", "Q3TTS",
)

BASELINE_SUBSET = (
    "e02_noise_3s,e01_silence_3s,e03_click_30ms,e04_cough_180ms,"
    "e05_word_short_lt300ms,e15_base_weather_q,e16_quiet_x0p03,e17_clip_x8,"
    "e09_two_q_pause400,e08_two_q_contig,e08b_two_q_pause80,"
    "e07_rapid_2_time_q,e07_rapid_4_math_q,e10_self_correct_natural,"
    "e12_homophones,e13b_punct_statement,e14_trailing_open"
)
GUARD_SUBSET = (
    "e02_noise_3s,e01_silence_3s,e03_click_30ms,e04_cough_180ms,"
    "e05_word_short_lt300ms,e15_base_weather_q,e16_quiet_x0p03,"
    "e17_clip_x8,e08_two_q_contig,e12_homophones"
)
Q30_SUBSET = (
    "e09_two_q_pause400,e08_two_q_contig,e08b_two_q_pause80,"
    "e15_base_weather_q,e07_rapid_2_time_q,e07_rapid_4_math_q,e16_quiet_x0p03"
)
REPLAY_SUBSET = (
    "e07_rapid_4_math_q,e08_two_q_contig,e09_two_q_pause400,"
    "e10_self_correct_natural,e12_homophones,e13b_punct_statement,"
    "e14_trailing_open"
)
TIMELINE_NAMES = (
    "e08_two_q_contig,e09_two_q_pause400,e10_self_correct_natural,"
    "e07_rapid_4_math_q,e12_homophones,e13b_punct_statement,e14_trailing_open"
)


def clean_env(extra: Dict[str, str]) -> Dict[str, str]:
    env = {}
    for k, v in os.environ.items():
        if k.startswith(STRIP_ENV_PREFIXES):
            continue
        env[k] = v
    env.update(BASE_ENV)
    env.update(extra)
    env["PYTHONUNBUFFERED"] = "1"
    return env


def port_bindable(port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def wait_ports_free(timeout: float = 90.0) -> Dict[str, Any]:
    t0 = time.time()
    while time.time() - t0 < timeout:
        busy = [p for p in PORTS if not port_bindable(p)]
        if not busy:
            return {"ok": True, "elapsed_s": round(time.time() - t0, 2), "busy": []}
        time.sleep(0.5)
    return {"ok": False, "elapsed_s": round(time.time() - t0, 2),
            "busy": [p for p in PORTS if not port_bindable(p)]}


def pid_alive(pid: int) -> bool:
    if not pid or pid <= 0 or not os.path.isdir(f"/proc/{pid}"):
        return False
    try:
        st = open(f"/proc/{pid}/stat").read()
        rp = st.rfind(")")
        rest = st[rp + 2:].split() if rp >= 0 else []
        return not (rest and rest[0] == "Z")
    except Exception:
        return False


def read_pids(run_dir: str) -> Dict[str, Optional[int]]:
    out: Dict[str, Optional[int]] = {}
    for name in ("gateway", "asr", "tts", "llm"):
        try:
            out[name] = int(open(os.path.join(run_dir, f"{name}.pid")).read().strip())
        except Exception:
            out[name] = None
    return out


def run_capture(cmd: List[str], env: Dict[str, str], cwd: Optional[str] = None,
                timeout: float = 1800.0, log_path: Optional[str] = None) -> Dict[str, Any]:
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, env=env, cwd=cwd, timeout=timeout,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors="replace")
        out = proc.stdout or ""
        rc = proc.returncode
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else str(exc.stdout or "")
        out += f"\n[TIMEOUT after {timeout}s]\n"
        rc = 124
    el = round(time.time() - t0, 2)
    if log_path:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "w", encoding="utf-8") as fh:
            fh.write(out)
    return {"rc": rc, "elapsed_s": el, "output": out}


def run_py(script: str, args: List[str], log_path: str, timeout: float = 1800.0) -> int:
    env = clean_env({})
    cmd = [PY, os.path.join(WORK_ROOT, script)] + args
    print(f"[drv2] run {script} {' '.join(args)}", flush=True)
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    t0 = time.time()
    with open(log_path, "w", encoding="utf-8") as lf:
        proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True,
                                errors="replace", bufsize=1)
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                print(line, end="", flush=True)
                lf.write(line)
                lf.flush()
            rc = proc.wait(timeout=max(1.0, timeout - (time.time() - t0)))
        except subprocess.TimeoutExpired:
            proc.kill()
            rc = 124
            lf.write(f"\n[drv2] TIMEOUT after {timeout}s\n")
            print(f"[drv2] TIMEOUT {script}", flush=True)
    return rc


def start_stack(app_name: str, tag: str, extra_env: Dict[str, str]) -> Dict[str, Any]:
    base = os.path.join(STATE_ROOT, "stack", f"{app_name}_{tag}")
    run_dir = os.path.join(base, "run")
    log_dir = os.path.join(base, "logs")
    if os.path.exists(base):
        shutil.rmtree(base)
    os.makedirs(run_dir, exist_ok=True)
    os.makedirs(log_dir, exist_ok=True)
    free = wait_ports_free(90.0)
    env_over = dict(E_ENV)
    env_over.update(extra_env)
    env = clean_env(dict(env_over, NX_STACK_APP=os.path.join(APPS_DIR, app_name),
                         NX_STACK_RUN_DIR=run_dir, NX_STACK_LOG_DIR=log_dir,
                         NX_STACK_PY=PY))
    res = run_capture(["/usr/bin/env", "bash", START_STACK], env, cwd=HARNESS_STACK,
                      timeout=1200.0, log_path=os.path.join(base, "start_stack.out"))
    info = {
        "app": app_name, "tag": tag, "app_dir": os.path.join(APPS_DIR, app_name),
        "run_dir": run_dir, "log_dir": log_dir, "env_overrides": extra_env,
        "ports_free_before": free, "start_rc": res["rc"],
        "start_elapsed_s": res["elapsed_s"],
        "start_output_tail": res["output"][-1500:], "pids": read_pids(run_dir),
    }
    with open(os.path.join(base, "start_info.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh, ensure_ascii=False, indent=2)
    print(f"[drv2] start {app_name}/{tag} rc={res['rc']} "
          f"elapsed={res['elapsed_s']}s pids={info['pids']}", flush=True)
    if res["rc"] != 0:
        print(res["output"][-3000:], flush=True)
        raise RuntimeError(f"start_stack failed {app_name}/{tag}")
    return info


def stop_stack(info: Dict[str, Any]) -> Dict[str, Any]:
    app_name, run_dir, log_dir = info["app"], info["run_dir"], info["log_dir"]
    pids_before = read_pids(run_dir)
    env_over = dict(E_ENV)
    env_over.update(info.get("env_overrides") or {})
    env = clean_env(dict(env_over, NX_STACK_APP=info["app_dir"],
                         NX_STACK_RUN_DIR=run_dir, NX_STACK_LOG_DIR=log_dir))
    res = run_capture(["/usr/bin/env", "bash", STOP_STACK], env, cwd=HARNESS_STACK,
                      timeout=120.0,
                      log_path=os.path.join(os.path.dirname(run_dir), "stop_stack.out"))
    time.sleep(0.5)
    alive_after = {k: (pid_alive(v) if v else False) for k, v in pids_before.items()}
    free = wait_ports_free(90.0)
    cleanup = {
        "app": app_name, "tag": info["tag"], "stop_rc": res["rc"],
        "stop_output": res["output"][-800:], "pids_before": pids_before,
        "pids_alive_after": alive_after, "isolated_ports_free": free,
        "isolated_ports": PORTS, "active_run_marker_created": False,
    }
    with open(os.path.join(os.path.dirname(run_dir), "cleanup.json"), "w",
              encoding="utf-8") as fh:
        json.dump(cleanup, fh, ensure_ascii=False, indent=2)
    print(f"[drv2] stop {app_name}/{info['tag']} rc={res['rc']} "
          f"alive_after={alive_after} ports_ok={free['ok']}", flush=True)
    return cleanup


def copy_logs(info: Dict[str, Any], res_dir: str, prefix: str) -> None:
    for name in ("gateway", "tts", "asr"):
        src = os.path.join(info["log_dir"], f"{name}.log")
        if os.path.exists(src):
            try:
                shutil.copy(src, os.path.join(res_dir, f"{prefix}_{name}.log"))
            except Exception:
                pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stages", default="all")
    args = ap.parse_args()
    stages = (["baseline", "guard", "q30", "prebuf500"]
              if args.stages == "all" else [s.strip() for s in args.stages.split(",")])
    res_dir = os.path.join(STATE_ROOT, "results")
    os.makedirs(res_dir, exist_ok=True)
    manifest = os.path.join(WORK_ROOT, "edge_wavs_manifest.json")
    wav_dir = os.path.join(WORK_ROOT, "wavs")
    ws = "ws://127.0.0.1:18400/ws/voice"
    summary: Dict[str, Any] = {"stages_requested": stages, "runs": {}}

    # Prepare remote e11 chunked readback items
    items_remote = os.path.join(WORK_ROOT, "chunked_e11_items_remote.json")
    try:
        src_items = json.load(open(os.path.join(WORK_ROOT, "chunked_e11_items.json"),
                                   encoding="utf-8"))
        for it in src_items:
            it["path"] = os.path.join(WORK_ROOT, "pcms", os.path.basename(it["path"]))
        with open(items_remote, "w", encoding="utf-8") as fh:
            json.dump(src_items, fh, ensure_ascii=False, indent=2)
    except Exception as exc:
        print(f"[drv2] WARN items prep: {exc}", flush=True)

    if "baseline" in stages:
        info = start_stack("app_E", "baseline", {})
        try:
            rc = run_py("followup_matrix.py", [
                "--ws", ws, "--manifest", manifest, "--wav-dir", wav_dir,
                "--log-dir", info["log_dir"], "--run-dir", info["run_dir"],
                "--variant", "E_baseline", "--out", os.path.join(res_dir, "edge2_E_baseline.json"),
                "--only", BASELINE_SUBSET,
                "--save-timeline-names", TIMELINE_NAMES,
            ], os.path.join(res_dir, "edge2_E_baseline.log"), timeout=900.0)
            summary["runs"]["baseline_matrix_rc"] = rc
            rc2 = run_py("chunked_readback.py", [
                "--items-json", items_remote,
                "--asr-url", "http://127.0.0.1:18401",
                "--out", os.path.join(res_dir, "chunked_readback_e11.json"),
                "--chunk-seconds", "18",
            ], os.path.join(res_dir, "chunked_readback_e11.log"), timeout=300.0)
            summary["runs"]["chunked_readback_rc"] = rc2
            copy_logs(info, res_dir, "E_baseline")
        finally:
            summary["cleanup_E_baseline"] = stop_stack(info)

    if "guard" in stages:
        info = start_stack("app_H", "guard", {"EDGE_NOISE_GUARD": "1"})
        try:
            rc = run_py("followup_matrix.py", [
                "--ws", ws, "--manifest", manifest, "--wav-dir", wav_dir,
                "--log-dir", info["log_dir"], "--run-dir", info["run_dir"],
                "--variant", "H_guard", "--out", os.path.join(res_dir, "edge2_H_guard.json"),
                "--only", GUARD_SUBSET,
            ], os.path.join(res_dir, "edge2_H_guard.log"), timeout=900.0)
            summary["runs"]["guard_matrix_rc"] = rc
            copy_logs(info, res_dir, "H_guard")
        finally:
            summary["cleanup_H_guard"] = stop_stack(info)

    if "q30" in stages:
        info = start_stack("app_H", "q30", {"VAD_TEXT_QUESTION_FRAMES": "30"})
        try:
            rc = run_py("followup_matrix.py", [
                "--ws", ws, "--manifest", manifest, "--wav-dir", wav_dir,
                "--log-dir", info["log_dir"], "--run-dir", info["run_dir"],
                "--variant", "H_q30", "--out", os.path.join(res_dir, "edge2_H_q30.json"),
                "--only", Q30_SUBSET,
            ], os.path.join(res_dir, "edge2_H_q30.log"), timeout=900.0)
            summary["runs"]["q30_matrix_rc"] = rc
            copy_logs(info, res_dir, "H_q30")
        finally:
            summary["cleanup_H_q30"] = stop_stack(info)

    if "prebuf500" in stages:
        info = start_stack("app_H", "prebuf500", {"EDGE_TTS_PREBUFFER_MS": "500"})
        try:
            rc = run_py("followup_matrix.py", [
                "--ws", ws, "--manifest", manifest, "--wav-dir", wav_dir,
                "--log-dir", info["log_dir"], "--run-dir", info["run_dir"],
                "--variant", "H_prebuf500", "--out", os.path.join(res_dir, "edge2_H_prebuf500.json"),
                "--only", REPLAY_SUBSET,
                "--save-timeline-names", TIMELINE_NAMES,
            ], os.path.join(res_dir, "edge2_H_prebuf500.log"), timeout=900.0)
            summary["runs"]["prebuf500_matrix_rc"] = rc
            copy_logs(info, res_dir, "H_prebuf500")
        finally:
            summary["cleanup_H_prebuf500"] = stop_stack(info)

    with open(os.path.join(res_dir, "followup_stage_summary.json"), "w",
              encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    # Export results archive for local collection
    export_path = os.path.join(WORK_ROOT, "results_export.tgz")
    try:
        import tarfile
        with tarfile.open(export_path, "w:gz") as tf:
            tf.add(res_dir, arcname="results")
        print(f"[drv2] exported {export_path}", flush=True)
    except Exception as exc:
        print(f"[drv2] WARN export failed: {exc!r}", flush=True)
    print("[drv2] all stages done", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
