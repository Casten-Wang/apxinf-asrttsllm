#!/usr/bin/env python3
"""Isolated-NX edge/protocol/soak orchestrator (runs inside nx_locked.sh).

Owns only /tmp/nx_edge_20261218 on the remote host and isolated ports
18400-18404. Never touches production 8100-8104 or other agents' dirs.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

WORK_ROOT = "/tmp/nx_edge_20261218"
STATE_ROOT = "/home/wwxq/apxopt/results/nx_system/final_v2/edge_20261218"
REMOTE_ROOT = STATE_ROOT  # apps/stacks/results must live under /home/wwxq/apxopt/
APPS_DIR = os.path.join(STATE_ROOT, "apps")
HARNESS_STACK = "/home/wwxq/apxopt/nx_harness/stack"
START_STACK = os.path.join(HARNESS_STACK, "start_stack.sh")
STOP_STACK = os.path.join(HARNESS_STACK, "stop_stack.sh")
PORTS = [18400, 18401, 18402, 18403, 18404]
PY = sys.executable

VARIANT_PATCHES = {
    "A": "base",
    "E": "base+spec_turn+llm_hold+clause_split+text_endpoint(combined+punct)",
    "G": "E+gateway_edge_robustness.patch",
}
BASE_ENV = {
    "LLM_BIN": "/home/wwxq/apxopt/libs/llm/apxinf-llm-server-r2f",
    "APXINF_LLM_WARM_BUCKETS": "1",
    "APXINF_TTS_PREFILL_GRAPH_BUCKETS": "2",
}
A_ENV = {
    "LLM_STOP_DURING_TTS": "0",
    "TTS_TEXT_SAFE": "1",
    "TTS_TRIM_LEAD": "1",
    "TTS_RETRY_SILENT": "1",
    "APXINF_QWEN3TTS_STREAM_FRAMES": "1",
    "APXINF_QWEN3TTS_MAX_WINDOW": "16",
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
G_ENV = dict(E_ENV, EDGE_WS_GUARD="1", EDGE_PCM_ALIGN="1", EDGE_MAX_BUFFER_SECONDS="28")
VARIANTS = {
    "A": {"app": os.path.join(APPS_DIR, "app_A"), "env": A_ENV},
    "E": {"app": os.path.join(APPS_DIR, "app_E"), "env": E_ENV},
    "G": {"app": os.path.join(APPS_DIR, "app_G"), "env": G_ENV},
}

STRIP_ENV_PREFIXES = ("LLM_STOP_", "TTS_", "VAD_", "CLAUSE_", "SPEC_", "EDGE_", "APXINF_QWEN3TTS_",
                      "APXINF_TTS_", "APXINF_LLM_", "NX_STACK_", "PROBE_", "GW_", "LLM_PID", "TTS_STREAM",
                      "ASR_", "Q3TTS")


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
        with open(f"/proc/{pid}/stat") as fh:
            st = fh.read()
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
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              errors="replace")
        out = proc.stdout or ""
        rc = proc.returncode
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        rc = 124
    if log_path:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "w", encoding="utf-8") as fh:
            fh.write(out)
    return {"rc": rc, "elapsed_s": round(time.time() - t0, 2), "output": out}


def start_variant(name: str, tag: str) -> Dict[str, Any]:
    cfg = VARIANTS[name]
    base = os.path.join(STATE_ROOT, "stack", f"{name}_{tag}")
    run_dir = os.path.join(base, "run")
    log_dir = os.path.join(base, "logs")
    if os.path.exists(base):
        shutil.rmtree(base)
    os.makedirs(run_dir, exist_ok=True)
    os.makedirs(log_dir, exist_ok=True)
    free = wait_ports_free(90.0)
    env = clean_env(dict(cfg["env"], NX_STACK_APP=cfg["app"], NX_STACK_RUN_DIR=run_dir,
                         NX_STACK_LOG_DIR=log_dir, NX_STACK_PY=PY))
    res = run_capture(["/usr/bin/env", "bash", START_STACK], env, cwd=HARNESS_STACK,
                      timeout=1200.0, log_path=os.path.join(base, "start_stack.out"))
    info = {
        "variant": name, "tag": tag, "app_dir": cfg["app"], "run_dir": run_dir,
        "log_dir": log_dir, "env": dict(cfg["env"]), "patches": VARIANT_PATCHES[name],
        "ports_free_before": free, "start_rc": res["rc"], "start_elapsed_s": res["elapsed_s"],
        "start_output_tail": res["output"][-1500:], "pids": read_pids(run_dir),
    }
    with open(os.path.join(base, "start_info.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh, ensure_ascii=False, indent=2)
    print(f"[drv] start {name}/{tag} rc={res['rc']} elapsed={res['elapsed_s']}s pids={info['pids']}", flush=True)
    if res["rc"] != 0:
        print(res["output"][-3000:], flush=True)
        raise RuntimeError(f"start_stack failed for {name}/{tag}")
    return info


def stop_variant(info: Dict[str, Any]) -> Dict[str, Any]:
    name, run_dir, log_dir = info["variant"], info["run_dir"], info["log_dir"]
    cfg = VARIANTS[name]
    pids_before = read_pids(run_dir)
    env = clean_env(dict(cfg["env"], NX_STACK_APP=cfg["app"], NX_STACK_RUN_DIR=run_dir,
                         NX_STACK_LOG_DIR=log_dir))
    res = run_capture(["/usr/bin/env", "bash", STOP_STACK], env, cwd=HARNESS_STACK,
                      timeout=120.0, log_path=os.path.join(os.path.dirname(run_dir), "stop_stack.out"))
    time.sleep(0.5)
    alive_after = {k: (pid_alive(v) if v else False) for k, v in pids_before.items()}
    free = wait_ports_free(90.0)
    # production ports are never touched by construction; record our isolated ports only
    cleanup = {
        "variant": name, "tag": info["tag"], "stop_rc": res["rc"],
        "stop_output": res["output"][-1000:], "pids_before": pids_before,
        "pids_alive_after": alive_after, "isolated_ports_free": free,
        "isolated_ports": PORTS,
        "active_run_marker_created": False,
    }
    with open(os.path.join(os.path.dirname(run_dir), "cleanup.json"), "w", encoding="utf-8") as fh:
        json.dump(cleanup, fh, ensure_ascii=False, indent=2)
    print(f"[drv] stop {name}/{info['tag']} rc={res['rc']} alive_after={alive_after} ports_free={free}", flush=True)
    return cleanup


def run_py(script: str, args: List[str], log_path: str, timeout: float = 3600.0) -> int:
    env = clean_env({})
    cmd = [PY, os.path.join(WORK_ROOT, script)] + args
    print(f"[drv] run {script} {' '.join(args)}", flush=True)
    # stream to stdout and save log
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    t0 = time.time()
    with open(log_path, "w", encoding="utf-8") as lf:
        proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace", bufsize=1)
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
            lf.write(f"\n[drv] TIMEOUT after {timeout}s\n")
            print(f"[drv] TIMEOUT {script}", flush=True)
    return rc


def stage_part1() -> None:
    res_dir = os.path.join(STATE_ROOT, "results", "part1")
    os.makedirs(res_dir, exist_ok=True)
    manifest = os.path.join(WORK_ROOT, "edge_wavs_manifest.json")
    wav_dir = os.path.join(WORK_ROOT, "wavs")
    summary: Dict[str, Any] = {"stage": "part1", "runs": {}}

    # A: edge matrix baseline
    inf = start_variant("A", "part1")
    try:
        rc = run_py("edge_matrix.py", [
            "--ws", "ws://127.0.0.1:18400/ws/voice", "--manifest", manifest,
            "--wav-dir", wav_dir, "--log-dir", inf["log_dir"], "--run-dir", inf["run_dir"],
            "--variant", "A", "--out", os.path.join(res_dir, "edge_A.json"),
            "--save-pcm-dir", os.path.join(res_dir, "pcm_A"),
            "--save-pcm-names", "e06_ultralong_35s_pauses300,e08_two_q_contig,e09_two_q_pause400,e10_self_correct_natural,e11_code_switch,e15_base_weather_q,e17_clip_x8",
        ], os.path.join(res_dir, "edge_A.log"), timeout=1200.0)
        summary["runs"]["A_edge_rc"] = rc
    finally:
        summary["cleanup_A"] = stop_variant(inf)

    # E: edge matrix + protocol tests (pre-fix)
    inf = start_variant("E", "part1")
    try:
        rc1 = run_py("edge_matrix.py", [
            "--ws", "ws://127.0.0.1:18400/ws/voice", "--manifest", manifest,
            "--wav-dir", wav_dir, "--log-dir", inf["log_dir"], "--run-dir", inf["run_dir"],
            "--variant", "E", "--out", os.path.join(res_dir, "edge_E.json"),
            "--save-pcm-dir", os.path.join(res_dir, "pcm_E"),
            "--save-pcm-names", "e06_ultralong_35s_pauses300,e08_two_q_contig,e09_two_q_pause400,e10_self_correct_natural,e11_code_switch,e15_base_weather_q,e17_clip_x8",
        ], os.path.join(res_dir, "edge_E.log"), timeout=1200.0)
        summary["runs"]["E_edge_rc"] = rc1
        rc2 = run_py("protocol_tests.py", [
            "--ws", "ws://127.0.0.1:18400/ws/voice", "--run-dir", inf["run_dir"],
            "--wav-dir", wav_dir, "--out", os.path.join(res_dir, "protocol_pre_E.json"),
        ], os.path.join(res_dir, "protocol_pre_E.log"), timeout=600.0)
        summary["runs"]["E_protocol_pre_rc"] = rc2
        # copy gateway log after protocol pre for evidence
        try:
            shutil.copy(os.path.join(inf["log_dir"], "gateway.log"),
                        os.path.join(res_dir, "gateway_E_pre.log"))
        except Exception:
            pass
    finally:
        summary["cleanup_E"] = stop_variant(inf)

    # G: protocol tests (post-fix) + targeted edge subset
    inf = start_variant("G", "part1")
    try:
        rc1 = run_py("protocol_tests.py", [
            "--ws", "ws://127.0.0.1:18400/ws/voice", "--run-dir", inf["run_dir"],
            "--wav-dir", wav_dir, "--out", os.path.join(res_dir, "protocol_post_G.json"),
        ], os.path.join(res_dir, "protocol_post_G.log"), timeout=600.0)
        summary["runs"]["G_protocol_post_rc"] = rc1
        rc2 = run_py("edge_matrix.py", [
            "--ws", "ws://127.0.0.1:18400/ws/voice", "--manifest", manifest,
            "--wav-dir", wav_dir, "--log-dir", inf["log_dir"], "--run-dir", inf["run_dir"],
            "--variant", "G", "--out", os.path.join(res_dir, "edge_G_subset.json"),
            "--only", "e01_silence_3s,e06_ultralong_35s_pauses300,e07_rapid_1_open_light,e08_two_q_contig,e09_two_q_pause400,e15_base_weather_q,e16_quiet_x0p03,e17_clip_x8",
            "--no-scenarios",
            "--save-pcm-dir", os.path.join(res_dir, "pcm_G"),
            "--save-pcm-names", "e06_ultralong_35s_pauses300,e08_two_q_contig,e09_two_q_pause400,e15_base_weather_q,e17_clip_x8",
        ], os.path.join(res_dir, "edge_G_subset.log"), timeout=600.0)
        summary["runs"]["G_edge_subset_rc"] = rc2
        try:
            shutil.copy(os.path.join(inf["log_dir"], "gateway.log"),
                        os.path.join(res_dir, "gateway_G_post.log"))
            shutil.copy(os.path.join(inf["log_dir"], "tts.log"),
                        os.path.join(res_dir, "tts_G_post.log"))
        except Exception:
            pass
    finally:
        summary["cleanup_G"] = stop_variant(inf)

    with open(os.path.join(res_dir, "part1_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    print("[drv] stage part1 done", flush=True)


def build_soak_turns(manifest_path: str) -> List[str]:
    with open(manifest_path, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    names = [w["name"] for w in manifest["wavs"]
             if w.get("expected") == "one_turn" and w.get("category") != "ultra_long"]
    # include every turn category at least once; cycle to 36 turns
    turns: List[str] = []
    i = 0
    while len(turns) < 36:
        turns.append(names[i % len(names)])
        i += 1
    return turns


def find_existing_pcms(limit: int = 6) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    patterns = [
        "/home/wwxq/apxopt/results/nx_system/final_v2/runs/20261217T114313Z_suite2_ep/cells/*/pcm/*.pcm",
        "/home/wwxq/apxopt/results/nx_system/final_v2/runs/20261217T114313Z_suite2/cells/*/pcm/*.pcm",
        "/home/wwxq/apxopt/results/nx_system/final_v2/runs/20261217T122907Z_ttsfix/cells/*/pcm/*.pcm",
    ]
    for pat in patterns:
        matches = sorted(glob.glob(pat))
        # keep bounded: pick up to 2 per run, preferring smaller warm pcm
        picked = 0
        for p in matches:
            try:
                if os.path.getsize(p) < 64:
                    continue
            except Exception:
                continue
            items.append({"path": p, "label": "existing/" + "/".join(p.split("/")[-4:]),
                          "category": "existing_readonly", "expected_text": None})
            picked += 1
            if picked >= 2 or len(items) >= limit:
                break
        if len(items) >= limit:
            break
    return items


def stage_soak(soak_seconds: float = 1290.0, turns_n: int = 36) -> None:
    res_dir = os.path.join(STATE_ROOT, "results", "soak")
    os.makedirs(res_dir, exist_ok=True)
    manifest = os.path.join(WORK_ROOT, "edge_wavs_manifest.json")
    wav_dir = os.path.join(WORK_ROOT, "wavs")
    turns = build_soak_turns(manifest)
    turns = turns[:turns_n]
    inf = start_variant("E", "soak")
    summary: Dict[str, Any] = {"stage": "soak", "turns_requested": turns}
    try:
        rc = run_py("soak.py", [
            "--ws", "ws://127.0.0.1:18400/ws/voice", "--manifest", manifest,
            "--wav-dir", wav_dir, "--log-dir", inf["log_dir"], "--run-dir", inf["run_dir"],
            "--variant", "E", "--out", os.path.join(res_dir, "soak_E.json"),
            "--monitor-jsonl", os.path.join(res_dir, "soak_monitor.jsonl"),
            "--save-pcm-dir", os.path.join(res_dir, "pcm_soak"),
            "--save-pcm-every", "6", "--turns", ",".join(turns),
            "--soak-seconds", str(soak_seconds), "--timeout", "90",
        ], os.path.join(res_dir, "soak_E.log"), timeout=soak_seconds + 600.0)
        summary["soak_rc"] = rc
        # build offline audio analysis items while isolated ASR (18401) is still up
        items: List[Dict[str, Any]] = []
        soak_ref = {}
        try:
            sj = json.load(open(os.path.join(res_dir, "soak_E.json"), encoding="utf-8"))
            for t in sj.get("turns", []):
                if t.get("saved_pcm"):
                    soak_ref[t["saved_pcm"]] = (t.get("rec") or {}).get("llm_text")
        except Exception:
            pass
        for p in sorted(glob.glob(os.path.join(res_dir, "pcm_soak", "*.pcm"))):
            items.append({"path": p, "label": "soak/" + os.path.basename(p),
                          "category": "soak", "expected_text": soak_ref.get(p)})
        edge_ref = {}
        for var in ("E", "G"):
            jp = os.path.join(STATE_ROOT, "results", "part1",
                              "edge_E.json" if var == "E" else "edge_G_subset.json")
            try:
                ej = json.load(open(jp, encoding="utf-8"))
                for r in ej.get("rows", []):
                    if r.get("saved_pcm"):
                        edge_ref[r["saved_pcm"]] = (r.get("rec") or {}).get("llm_text")
            except Exception:
                pass
        for p in sorted(glob.glob(os.path.join(REMOTE_ROOT, "results", "part1", "pcm_E", "*.pcm")))[:8]:
            items.append({"path": p, "label": "edge_E/" + os.path.basename(p),
                          "category": "edge", "expected_text": edge_ref.get(p)})
        for p in sorted(glob.glob(os.path.join(REMOTE_ROOT, "results", "part1", "pcm_G", "*.pcm")))[:4]:
            items.append({"path": p, "label": "edge_G/" + os.path.basename(p),
                          "category": "edge_fix", "expected_text": edge_ref.get(p)})
        items.extend(find_existing_pcms(6))
        items_path = os.path.join(res_dir, "audio_items.json")
        with open(items_path, "w", encoding="utf-8") as fh:
            json.dump(items, fh, ensure_ascii=False, indent=2)
        rc2 = run_py("audio_analysis.py", [
            "--items-json", items_path, "--asr-url", "http://127.0.0.1:18401",
            "--out", os.path.join(res_dir, "audio_analysis.json"),
        ], os.path.join(res_dir, "audio_analysis.log"), timeout=600.0)
        summary["audio_analysis_rc"] = rc2
        try:
            shutil.copy(os.path.join(inf["log_dir"], "gateway.log"),
                        os.path.join(res_dir, "gateway_E_soak.log"))
            shutil.copy(os.path.join(inf["log_dir"], "tts.log"),
                        os.path.join(res_dir, "tts_E_soak.log"))
            shutil.copy(os.path.join(inf["log_dir"], "asr.log"),
                        os.path.join(res_dir, "asr_E_soak.log"))
        except Exception:
            pass
    finally:
        summary["cleanup_soak"] = stop_variant(inf)
    with open(os.path.join(res_dir, "soak_stage_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    print("[drv] stage soak done", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["part1", "soak"])
    ap.add_argument("--soak-seconds", type=float, default=1290.0)
    ap.add_argument("--turns", type=int, default=36)
    args = ap.parse_args()
    if not os.environ.get("NX_SYSTEM_UNDER_LOCK"):
        # our own runs are launched inside nx_locked.sh; keep a soft warning only
        print("[drv] WARNING: NX_SYSTEM_UNDER_LOCK not set; expected inside nx_locked.sh", flush=True)
    if args.stage == "part1":
        stage_part1()
    else:
        stage_soak(args.soak_seconds, args.turns)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
