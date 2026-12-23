#!/usr/bin/env python3
"""Portable supervisor for Jetson Orin NX 16GB ApxInf Voice v4.0 (Round4).

Mirrors devlocal/nx-eval/guard.py without any hardcoded /home/wwxq paths and
without modifying devlocal/nx-eval/R4.json or devlocal/nx-eval/apps/Round4/.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shlex
import shutil
import signal
import socket
import subprocess as sp
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


DEPLOY_DIR = Path(__file__).resolve().parent
REPO_ROOT = DEPLOY_DIR.parent.parent
EVAL_ROOT = REPO_ROOT / "devlocal" / "nx-eval"

# Exact Round 4 base defaults from devlocal/nx-eval/guard.py (lines 18)
ROUND4_BASE_DEFAULTS: Dict[str, str] = {
    "GW_LLM_TEMPERATURE": "0",
    "TTS_PUNCT_DEDUP": "1",
    "EDGE_WS_GUARD": "1",
    "EDGE_PCM_ALIGN": "1",
    "EDGE_NOISE_GUARD": "1",
    "BARGE_IN_ECHO_GUARD": "1",
    "BARGE_IN_ECHO_PLAYOUT": "1",
    "TTS_ROBUST_STREAM": "1",
    "TTS_ROBUST_GAP_CAP_MS": "180",
    "TTS_ROBUST_STALL_MS": "1200",
    "TTS_RETRY_NO_DUP_PREFIX": "1",
    "VAD_TEXT_QUESTION_FRAMES": "12",
    "EDGE_MAX_BUFFER_SECONDS": "28",
}

STARTUP_HEADROOM_MIB: Dict[str, int] = {
    "llm": 6100,
    "tts": 8100,
    "asr": 4800,
    "gw": 2600,
}


def load_dotenv(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        values[k] = os.path.expandvars(os.path.expanduser(v))
    return values


def resolve_python(user_env: Dict[str, str]) -> str:
    candidates: List[str] = []
    if user_env.get("PYTHON_BIN"):
        candidates.append(user_env["PYTHON_BIN"])
    if os.environ.get("VIRTUAL_ENV"):
        candidates.append(str(Path(os.environ["VIRTUAL_ENV"]) / "bin" / "python"))
    for p in (REPO_ROOT / ".venv" / "bin" / "python", DEPLOY_DIR / ".venv" / "bin" / "python"):
        candidates.append(str(p))
    candidates.append(sys.executable)
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return sys.executable


def mem_info_mib() -> Tuple[Optional[int], Optional[int]]:
    meminfo = Path("/proc/meminfo")
    if not meminfo.is_file():
        return None, None
    data: Dict[str, int] = {}
    for line in meminfo.read_text(encoding="utf-8").splitlines():
        if ":" in line:
            k, rest = line.split(":", 1)
            parts = rest.split()
            if parts and parts[0].isdigit():
                data[k] = int(parts[0])
    avail = data.get("MemAvailable")
    swap_free = data.get("SwapFree")
    return (avail // 1024 if avail is not None else None), (
        swap_free // 1024 if swap_free is not None else None
    )


def build_config(user_env: Dict[str, str]) -> Tuple[Dict[str, str], Path, str]:
    b_env = EVAL_ROOT / "B.env"
    r4_json = EVAL_ROOT / "R4.json"
    if not b_env.is_file() or not r4_json.is_file():
        raise FileNotFoundError(f"Missing Round4 config files under {EVAL_ROOT}")

    cfg: Dict[str, str] = {}
    for line in b_env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            cfg[k] = v
    cfg.update(ROUND4_BASE_DEFAULTS)
    r4_vals = json.loads(r4_json.read_text(encoding="utf-8"))
    for k, v in r4_vals.items():
        cfg[k] = str(v)

    # Mandatory AGENTS.md LLM-only rule check
    if cfg.get("GW_LOCAL_CALC", "0") != "0" or cfg.get("GW_NO_TOOL_REPLY", "0") != "0":
        raise RuntimeError(
            "AGENTS.md violation: GW_LOCAL_CALC and GW_NO_TOOL_REPLY must be '0'"
        )
    if cfg.get("APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS") != "1":
        raise RuntimeError("APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS must be '1'")

    app_dir = EVAL_ROOT / "apps" / cfg.get("APP_VARIANT", "Round4")
    if not app_dir.is_dir():
        raise FileNotFoundError(f"App directory not found: {app_dir}")

    runtime_dir = Path(
        os.path.expandvars(os.path.expanduser(user_env.get("RUNTIME_DIR") or str(DEPLOY_DIR / "runtime")))
    ).resolve()
    model_root = Path(
        os.path.expandvars(os.path.expanduser(user_env.get("MODEL_ROOT") or str(Path.home() / "models")))
    ).resolve()

    def pick_path(key: str, *fallbacks: Path) -> str:
        val = user_env.get(key)
        if val:
            return str(Path(os.path.expandvars(os.path.expanduser(val))).resolve())
        for fb in fallbacks:
            if fb.exists():
                return str(fb.resolve())
        return str(fallbacks[0].resolve())

    llm_bin = pick_path("LLM_BIN", runtime_dir / "llm_sota" / "apxinf-llm-server")
    asr_so_dir = pick_path("ASR_SO_DIR", runtime_dir / "asr_sota" / "lib")
    tts_lib_dir = pick_path("TTS_LIB_DIR", runtime_dir / "tts_sota" / "lib")
    asr_model_dir = pick_path("ASR_MODEL_DIR", model_root / "Qwen3-ASR-0.6B-apxinf")
    llm_model_dir = pick_path("LLM_MODEL_DIR", model_root / "MiniCPM5-2B-int8")
    tts_model_dir = pick_path("TTS_MODEL_DIR", model_root / "Qwen3-TTS-12Hz-1.7B-int8")
    asr_tokenizer_dir = pick_path(
        "ASR_TOKENIZER_DIR",
        runtime_dir / "tokenizer" / "Qwen3-ASR-1.7B-hf",
        model_root / "Qwen3-ASR-1.7B-hf",
    )
    smart_turn_onnx = pick_path(
        "SMART_TURN_ONNX",
        runtime_dir / "models" / "smart-turn-v3.2-cpu.onnx",
        model_root / "smart-turn-v3.2-cpu.onnx",
    )
    tts_voicepack = pick_path(
        "TTS_VOICEPACK",
        EVAL_ROOT / "tts" / "vp_f02_clean_pad80",
        runtime_dir / "voicepack" / "vp_f02_clean_pad80",
    )

    py = resolve_python(user_env)
    gw_host = user_env.get("GATEWAY_HOST") or "0.0.0.0"
    gw_port = user_env.get("GATEWAY_PORT") or cfg.get("PORT_GATEWAY", "18400")
    port_asr = user_env.get("PORT_ASR") or cfg.get("PORT_ASR", "18401")
    port_llm = user_env.get("PORT_LLM") or cfg.get("PORT_LLM", "18402")
    port_tts = user_env.get("PORT_TTS") or cfg.get("PORT_TTS", "18404")
    port_tts_http = user_env.get("PORT_TTS_HTTP") or cfg.get("PORT_TTS_HTTP", "18403")
    local_host = "127.0.0.1"

    cfg.update(
        {
            "RUNTIME_DIR": str(runtime_dir),
            "MODEL_ROOT": str(model_root),
            "NX_STACK_PY": py,
            "LLM_BIN": llm_bin,
            "ASR_SO_DIR": asr_so_dir,
            "TTS_LIB_DIR": tts_lib_dir,
            "ASR_MODEL_DIR": asr_model_dir,
            "LLM_MODEL_DIR": llm_model_dir,
            "TTS_MODEL_DIR": tts_model_dir,
            "ASR_TOKENIZER_DIR": asr_tokenizer_dir,
            "SMART_TURN_ONNX": smart_turn_onnx,
            "TTS_VOICEPACK": tts_voicepack,
            "PORT_GATEWAY": str(gw_port),
            "PORT_ASR": str(port_asr),
            "PORT_LLM": str(port_llm),
            "PORT_TTS": str(port_tts),
            "PORT_TTS_HTTP": str(port_tts_http),
            "ASR_HOST": local_host,
            "ASR_PORT": str(port_asr),
            "ASR_ENGINE": "qwen3_asr",
            "APXINF_ASR_MODEL_DIR": asr_model_dir,
            "QWEN3_ASR_SO_DIR": asr_so_dir,
            "QWEN3_ASR_PY_ROOT": str(app_dir / "python"),
            "QWEN3_ASR_TOKENIZER_DIR": asr_tokenizer_dir,
            "QWEN3_ASR_LANGUAGE": "Chinese",
            "QWEN3_TTS_LIB_DIR": tts_lib_dir,
            "APXINF_TTS_MODEL_DIR": tts_model_dir,
            "APXINF_QWEN3TTS_VOICEPACK": tts_voicepack,
            "QWEN3_TTS_HOST": local_host,
            "QWEN3_TTS_PORT": str(port_tts),
            "RT_HOST": gw_host,
            "RT_PORT": str(gw_port),
            "ASR_URL": f"http://{local_host}:{port_asr}",
            "LLM_URL": f"http://{local_host}:{port_llm}",
            "TTS_URL": f"http://{local_host}:{port_tts_http}",
            "TTS_STREAM_ADDR": f"{local_host}:{port_tts}",
            "TTS_STREAM_SR": "24000",
            "PYTHONUNBUFFERED": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    if user_env.get("FEISHU12_DIR"):
        cfg["FEISHU12_DIR"] = user_env["FEISHU12_DIR"]
    elif (runtime_dir / "test_audio" / "feishu12").is_dir():
        cfg["FEISHU12_DIR"] = str(runtime_dir / "test_audio" / "feishu12")

    return cfg, app_dir, py


def preflight_check(cfg: Dict[str, str], min_free_mib: int, skip_mem_check: bool) -> None:
    required_files = [
        ("LLM_BIN", Path(cfg["LLM_BIN"])),
        ("ASR apxinf_py.so", Path(cfg["ASR_SO_DIR"]) / "apxinf_py.so"),
        ("TTS apxinf_py.so", Path(cfg["TTS_LIB_DIR"]) / "apxinf_py.so"),
        ("SMART_TURN_ONNX", Path(cfg["SMART_TURN_ONNX"])),
        ("ASR tokenizer.json", Path(cfg["ASR_TOKENIZER_DIR"]) / "tokenizer.json"),
    ]
    required_dirs = [
        ("ASR_MODEL_DIR", Path(cfg["ASR_MODEL_DIR"])),
        ("LLM_MODEL_DIR", Path(cfg["LLM_MODEL_DIR"])),
        ("TTS_MODEL_DIR", Path(cfg["TTS_MODEL_DIR"])),
        ("TTS_VOICEPACK", Path(cfg["TTS_VOICEPACK"])),
    ]
    missing: List[str] = []
    for label, p in required_files:
        if not p.is_file():
            missing.append(f"{label}: {p}")
    for label, p in required_dirs:
        if not p.is_dir():
            missing.append(f"{label}: {p}")
    if missing:
        msg = "缺少运行所需的引擎或模型文件:\n  - " + "\n  - ".join(missing)
        msg += (
            "\n\n提示:\n"
            "  1) 下载预编译引擎与辅助资产: ./deploy/orin-nx-v4/download_release_bins.sh\n"
            "  2) 设置包含 3 个主模型的目录: MODEL_ROOT=/path/to/models ./deploy/orin-nx-v4/start_v4.sh"
        )
        raise FileNotFoundError(msg)

    # Check ports are free
    bind_checks = [
        ("127.0.0.1", int(cfg["PORT_LLM"]), "llm"),
        ("127.0.0.1", int(cfg["PORT_TTS"]), "tts"),
        ("127.0.0.1", int(cfg["PORT_ASR"]), "asr"),
        (cfg["RT_HOST"], int(cfg["RT_PORT"]), "gw"),
    ]
    for host, port, name in bind_checks:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, port))
            except OSError as exc:
                raise RuntimeError(
                    f"端口 {host}:{port} ({name}) 已被占用: {exc}。可先执行 ./deploy/orin-nx-v4/stop_v4.sh"
                ) from exc

    if not skip_mem_check:
        avail_mib, _ = mem_info_mib()
        if avail_mib is not None and avail_mib < min_free_mib:
            raise RuntimeError(
                f"当前可用内存不足: {avail_mib} MiB < 要求 {min_free_mib} MiB。"
                " 请先停止其他 GPU/大模型进程（如需跳过可用 --skip-mem-check）。"
            )


def http_ok(url: str, timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def tcp_open(host: str, port: int, timeout: float = 0.2) -> bool:
    with socket.socket() as s:
        s.settimeout(timeout)
        return s.connect_ex((host, port)) == 0


def detect_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "<nx-ip>"


def terminate_procs(procs: Dict[str, sp.Popen[bytes]]) -> None:
    for sig in (signal.SIGCONT, signal.SIGTERM, signal.SIGKILL):
        for p in reversed(list(procs.values())):
            if p.poll() is None:
                try:
                    os.killpg(p.pid, sig)
                except ProcessLookupError:
                    pass
        if sig == signal.SIGTERM:
            for p in procs.values():
                try:
                    p.wait(timeout=3.0)
                except sp.TimeoutExpired:
                    pass
    for p in procs.values():
        try:
            p.wait(timeout=5.0)
        except sp.TimeoutExpired:
            pass


def verify_so_loaded(pid: int, expected_dir: str, label: str) -> None:
    maps_path = Path(f"/proc/{pid}/maps")
    if not maps_path.is_file():
        return
    lines = [
        x for x in maps_path.read_text(encoding="utf-8", errors="ignore").splitlines() if "apxinf_py.so" in x
    ]
    if not lines:
        raise RuntimeError(f"[{label}] pid={pid} 未加载任何 apxinf_py.so")
    resolved_dir = str(Path(expected_dir).resolve())
    if not any(resolved_dir in line or expected_dir in line for line in lines):
        raise RuntimeError(
            f"[{label}] pid={pid} 加载了非预期的 apxinf_py.so: {lines[:2]} (期望目录: {expected_dir})"
        )


def run_supervisor(args: argparse.Namespace) -> int:
    user_env = load_dotenv(DEPLOY_DIR / ".env")
    # Explicit environment variables override .env
    for k, v in os.environ.items():
        if k in {
            "MODEL_ROOT",
            "ASR_MODEL_DIR",
            "LLM_MODEL_DIR",
            "TTS_MODEL_DIR",
            "ASR_TOKENIZER_DIR",
            "SMART_TURN_ONNX",
            "TTS_VOICEPACK",
            "RUNTIME_DIR",
            "LLM_BIN",
            "ASR_SO_DIR",
            "TTS_LIB_DIR",
            "PYTHON_BIN",
            "GATEWAY_HOST",
            "GATEWAY_PORT",
            "PORT_ASR",
            "PORT_LLM",
            "PORT_TTS",
            "PORT_TTS_HTTP",
            "FEISHU12_DIR",
        }:
            user_env[k] = v

    if args.model_root:
        user_env["MODEL_ROOT"] = args.model_root
    if args.runtime_dir:
        user_env["RUNTIME_DIR"] = args.runtime_dir

    cfg, app_dir, py = build_config(user_env)

    if args.check_only:
        preflight_check(cfg, args.min_free_mib, args.skip_mem_check)
        print("[ok] 预检查通过:")
        for k in (
            "NX_STACK_PY",
            "LLM_BIN",
            "ASR_SO_DIR",
            "TTS_LIB_DIR",
            "ASR_MODEL_DIR",
            "LLM_MODEL_DIR",
            "TTS_MODEL_DIR",
            "ASR_TOKENIZER_DIR",
            "SMART_TURN_ONNX",
            "TTS_VOICEPACK",
            "RT_HOST",
            "RT_PORT",
            "GW_LOCAL_CALC",
            "GW_NO_TOOL_REPLY",
        ):
            print(f"  {k}={cfg[k]}")
        return 0

    preflight_check(cfg, args.min_free_mib, args.skip_mem_check)

    logs_root = DEPLOY_DIR / "logs"
    logs_root.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = logs_root / ts
    run_dir.mkdir(parents=True, exist_ok=False)

    latest = logs_root / "latest"
    if latest.is_symlink() or latest.exists():
        latest.unlink()
    latest.symlink_to(run_dir)
    (logs_root / "supervisor.pid").write_text(str(os.getpid()), encoding="utf-8")

    cfg["LLM_PID_FILE"] = str(run_dir / "llm.pid")
    cfg["RUN_DIR"] = str(run_dir)
    (run_dir / "env.resolved.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    procs: Dict[str, sp.Popen[bytes]] = {}
    pids: Dict[str, int] = {"supervisor": os.getpid()}
    stop_requested = False

    def _on_signal(_sig: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, _on_signal)

    cuda_lib = "/usr/local/cuda/targets/aarch64-linux/lib"
    local_host = "127.0.0.1"
    gw_port = int(cfg["PORT_GATEWAY"])
    asr_port = int(cfg["PORT_ASR"])
    llm_port = int(cfg["PORT_LLM"])
    tts_port = int(cfg["PORT_TTS"])

    services = [
        (
            "llm",
            [
                cfg["LLM_BIN"],
                "--model",
                cfg["LLM_MODEL_DIR"],
                "--precision",
                "w8a8",
                "--host",
                local_host,
                "--port",
                str(llm_port),
            ],
            str(Path(cfg["LLM_BIN"]).parent),
        ),
        ("tts", [py, str(app_dir / "workers" / "qwen3_tts_server.py")], cfg["TTS_LIB_DIR"]),
        ("asr", [py, str(app_dir / "workers" / "asr_worker.py")], cfg["ASR_SO_DIR"]),
        ("gw", [py, str(app_dir / "gateway" / "app.py")], str(app_dir / "gateway")),
    ]

    try:
        for key, cmd, ld in services:
            if stop_requested:
                return 0
            avail_mib, _ = mem_info_mib()
            if not args.skip_mem_check and avail_mib is not None:
                need = STARTUP_HEADROOM_MIB[key]
                if avail_mib < need:
                    raise RuntimeError(
                        f"[{key}] 启动前可用内存不足: {avail_mib} MiB < {need} MiB"
                    )
            print(f"[start] {key} (avail={avail_mib} MiB) ...", flush=True)
            ld_parts = [ld, cuda_lib]
            if os.environ.get("LD_LIBRARY_PATH"):
                ld_parts.append(os.environ["LD_LIBRARY_PATH"])
            env = {**os.environ, **cfg, "LD_LIBRARY_PATH": ":".join(ld_parts)}
            log_path = run_dir / f"{key}.log"
            t0 = time.monotonic()
            with log_path.open("wb") as log_fp:
                p = sp.Popen(
                    cmd,
                    stdout=log_fp,
                    stderr=sp.STDOUT,
                    env=env,
                    cwd=str(app_dir),
                    start_new_session=True,
                )
            procs[key] = p
            pids[key] = p.pid
            (run_dir / "pids.json").write_text(json.dumps(pids, indent=2), encoding="utf-8")

            while True:
                if stop_requested:
                    return 0
                if p.poll() is not None:
                    tail = log_path.read_text(encoding="utf-8", errors="ignore")[-1200:]
                    raise RuntimeError(f"[{key}] 进程提前退出 (rc={p.returncode}):\n{tail}")
                if time.monotonic() - t0 > args.startup_timeout:
                    raise TimeoutError(f"[{key}] 启动超时 (>{args.startup_timeout}s)，日志: {log_path}")
                if key == "llm" and tcp_open(local_host, llm_port):
                    break
                if key == "tts" and "listening on" in log_path.read_text(encoding="utf-8", errors="ignore"):
                    # Do NOT TCP-connect :18404 during warmup (would consume a stream request)
                    break
                if key == "asr" and http_ok(f"http://{local_host}:{asr_port}/health", timeout=0.5):
                    break
                if key == "gw" and http_ok(f"http://{local_host}:{gw_port}/", timeout=0.5):
                    break
                time.sleep(0.15)

            if key in ("tts", "asr"):
                verify_so_loaded(
                    p.pid, cfg["TTS_LIB_DIR"] if key == "tts" else cfg["ASR_SO_DIR"], key
                )
            after_mib, _ = mem_info_mib()
            print(
                f"[ready] {key} in {time.monotonic() - t0:.2f}s (pid={p.pid}, avail={after_mib} MiB)",
                flush=True,
            )

        avail_mib, _ = mem_info_mib()
        lan_ip = detect_lan_ip()
        ready_info = {
            "ready": True,
            "run_dir": str(run_dir),
            "pids": pids,
            "avail_mib": avail_mib,
            "ports": {
                "gw": gw_port,
                "asr": asr_port,
                "llm": llm_port,
                "tts": tts_port,
            },
            "rt_host": cfg["RT_HOST"],
            "llm_only": cfg["GW_LOCAL_CALC"] == "0" and cfg["GW_NO_TOOL_REPLY"] == "0",
        }
        (run_dir / "ready.json").write_text(
            json.dumps(ready_info, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        print("\n============================================================", flush=True)
        print("ApxInf Voice v4.0 (Round4) 已全部就绪！（100% 原生 ApxInf）", flush=True)
        print(f"  日志目录 : {run_dir}", flush=True)
        print(f"  可用内存 : {avail_mib} MiB", flush=True)
        print(f"  本机网页 : http://127.0.0.1:{gw_port}/", flush=True)
        print(f"  WebSocket: ws://{lan_ip}:{gw_port}/ws/voice", flush=True)
        print(
            f"  远程麦克风隧道: ssh -L {gw_port}:127.0.0.1:{gw_port} <user>@{lan_ip}  "
            f"然后打开 http://localhost:{gw_port}/",
            flush=True,
        )
        print("  按 Ctrl+C 或执行 ./deploy/orin-nx-v4/stop_v4.sh 安全退出", flush=True)
        print("============================================================\n", flush=True)

        run_cmd = args.run_cmd or os.environ.get("APXINF_RUN_CMD", "").strip()
        if run_cmd:
            print(f"[run-cmd] {run_cmd}", flush=True)
            cmd_env = {**os.environ, **cfg}
            cmd_list = shlex.split(run_cmd)
            p_cmd = sp.Popen(cmd_list, env=cmd_env, cwd=str(REPO_ROOT), start_new_session=True)
            procs["cmd"] = p_cmd
            while p_cmd.poll() is None:
                if stop_requested:
                    return 130
                for key in ("llm", "tts", "asr", "gw"):
                    if procs[key].poll() is not None:
                        raise RuntimeError(f"[{key}] 运行中异常退出 (rc={procs[key].returncode})")
                time.sleep(0.2)
            return int(p_cmd.returncode or 0)

        while not stop_requested:
            for key in ("llm", "tts", "asr", "gw"):
                if procs[key].poll() is not None:
                    raise RuntimeError(f"[{key}] 运行中异常退出 (rc={procs[key].returncode})")
            time.sleep(0.5)
        return 0
    finally:
        print("[stop] 正在回收全部子进程 ...", flush=True)
        terminate_procs(procs)
        sup_pid_file = logs_root / "supervisor.pid"
        if sup_pid_file.is_file():
            try:
                if sup_pid_file.read_text(encoding="utf-8").strip() == str(os.getpid()):
                    sup_pid_file.unlink()
            except OSError:
                pass
        print("[stop] 全部服务已安全退出", flush=True)


def launch_daemon(argv: List[str]) -> int:
    logs_root = DEPLOY_DIR / "logs"
    logs_root.mkdir(parents=True, exist_ok=True)
    sup_pid_file = logs_root / "supervisor.pid"
    if sup_pid_file.is_file():
        old_pid = sup_pid_file.read_text(encoding="utf-8").strip()
        if old_pid.isdigit():
            try:
                os.kill(int(old_pid), 0)
                print(f"ERROR: 服务已在运行 (supervisor pid={old_pid})，请先执行 stop_v4.sh", file=sys.stderr)
                return 1
            except OSError:
                pass

    daemon_log = logs_root / "supervisor_daemon.log"
    child_args = [sys.executable, str(Path(__file__).resolve()), *argv]
    with daemon_log.open("wb") as fp:
        p = sp.Popen(
            child_args,
            stdout=fp,
            stderr=sp.STDOUT,
            stdin=sp.DEVNULL,
            cwd=str(REPO_ROOT),
            start_new_session=True,
        )
    print(f"[daemon] 正在后台启动 supervisor (pid={p.pid})，日志: {daemon_log}", flush=True)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 260:
        if p.poll() is not None:
            print(daemon_log.read_text(encoding="utf-8", errors="ignore")[-1600:], file=sys.stderr)
            return p.returncode or 1
        latest = logs_root / "latest" / "ready.json"
        if latest.is_file():
            try:
                info = json.loads(latest.read_text(encoding="utf-8"))
                if info.get("pids", {}).get("supervisor") == p.pid:
                    print(daemon_log.read_text(encoding="utf-8", errors="ignore"), end="", flush=True)
                    return 0
            except json.JSONDecodeError:
                pass
        time.sleep(0.3)
    print("ERROR: 后台启动等待超时，请查看日志: " + str(daemon_log), file=sys.stderr)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="ApxInf Voice v4.0 Orin NX portable launcher")
    parser.add_argument("--daemon", action="store_true", help="后台守护进程模式启动")
    parser.add_argument("--check-only", action="store_true", help="仅做文件/端口/内存预检查")
    parser.add_argument("--run-cmd", default="", help="服务就绪后执行该命令并自动清理")
    parser.add_argument("--model-root", default="", help="模型根目录")
    parser.add_argument("--runtime-dir", default="", help="预编译引擎根目录")
    parser.add_argument("--min-free-mib", type=int, default=10500, help="启动前最低可用内存 (MiB)")
    parser.add_argument("--startup-timeout", type=int, default=240, help="单服务启动超时 (s)")
    parser.add_argument("--skip-mem-check", action="store_true", help="跳过内存检查（仅调试用）")
    args = parser.parse_args()

    if args.daemon:
        passthrough: List[str] = []
        for flag, val in [
            ("--model-root", args.model_root),
            ("--runtime-dir", args.runtime_dir),
        ]:
            if val:
                passthrough.extend([flag, val])
        passthrough.extend(["--min-free-mib", str(args.min_free_mib)])
        passthrough.extend(["--startup-timeout", str(args.startup_timeout)])
        if args.skip_mem_check:
            passthrough.append("--skip-mem-check")
        return launch_daemon(passthrough)

    return run_supervisor(args)


if __name__ == "__main__":
    raise SystemExit(main())
