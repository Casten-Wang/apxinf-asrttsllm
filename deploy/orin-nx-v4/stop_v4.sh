#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
LOGS_DIR="$SCRIPT_DIR/logs"
SUP_PID_FILE="$LOGS_DIR/supervisor.pid"

kill_pid_safe() {
  local pid="$1"
  if [[ -z "$pid" || ! "$pid" =~ ^[0-9]+$ ]]; then
    return 0
  fi
  if kill -0 "$pid" 2>/dev/null; then
    echo "[stop] 停止进程 pid=$pid ..."
    kill -TERM "$pid" 2>/dev/null || true
    for _ in $(seq 1 30); do
      if ! kill -0 "$pid" 2>/dev/null; then
        return 0
      fi
      sleep 0.2
    done
    kill -KILL "$pid" 2>/dev/null || true
  fi
}

if [[ -f "$SUP_PID_FILE" ]]; then
  kill_pid_safe "$(cat "$SUP_PID_FILE" 2>/dev/null || true)"
  rm -f "$SUP_PID_FILE"
fi

if [[ -f "$LOGS_DIR/latest/pids.json" ]]; then
  python3 - "$LOGS_DIR/latest/pids.json" <<'PY' || true
import json, os, signal, sys, time
from pathlib import Path

pids = json.loads(Path(sys.argv[1]).read_text())
for name in ("gw", "asr", "tts", "llm", "supervisor"):
    pid = pids.get(name)
    if not isinstance(pid, int):
        continue
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        continue
time.sleep(0.5)
for name in ("gw", "asr", "tts", "llm", "supervisor"):
    pid = pids.get(name)
    if not isinstance(pid, int):
        continue
    try:
        os.kill(pid, 0)
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
PY
fi

echo "[stop] ApxInf Voice v4.0 停止完成"
