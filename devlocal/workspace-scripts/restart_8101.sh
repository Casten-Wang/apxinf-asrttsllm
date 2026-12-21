#!/usr/bin/env bash
# Restart the 8101 ASR worker with an env block byte-identical to the live
# pid 502917 (captured from /proc/502917/environ), except QWEN3_ASR_SO_DIR.
#
# usage: restart_8101.sh <so_dir> <log_path>
# Start the ASR worker on 8101 with the captured env block.
set -uo pipefail
SO_DIR="${1:?so_dir}"
LOG="${2:-/tmp/asr_gelu_eval/asr.log}"
BASE=/home/wwxq/Projects/users/wangchaofan/apxinf-voice
OLD_PID="${OLD_PID:-502917}"

if [ -n "$OLD_PID" ] && [ -d "/proc/$OLD_PID" ]; then
  echo "[restart] target pid=$OLD_PID — $(ps -o lstart=,cmd= -p "$OLD_PID")"
  kill "$OLD_PID" || { echo "[restart] kill failed, abort"; exit 1; }
  for _ in $(seq 1 40); do kill -0 "$OLD_PID" 2>/dev/null || break; sleep 0.5; done
  if kill -0 "$OLD_PID" 2>/dev/null; then
    echo "[restart] still alive after 20s, sending SIGKILL to $OLD_PID"
    kill -9 "$OLD_PID" || true
    sleep 1
  fi
fi

mkdir -p "$(dirname "$LOG")"
cd "$BASE" || exit 1
nohup env -i \
  HOME=/home/wwxq \
  USER=wwxq \
  LOGNAME=wwxq \
  SHELL=/bin/bash \
  LANG=en_US.UTF-8 \
  PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/games:/usr/local/games:/snap/bin \
  XDG_RUNTIME_DIR=/run/user/2002 \
  XDG_SESSION_ID=5651 \
  XDG_SESSION_TYPE=tty \
  XDG_SESSION_CLASS=tty \
  DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/2002/bus \
  MALLOC_ARENA_MAX=2 \
  MALLOC_MMAP_THRESHOLD_=131072 \
  MALLOC_TRIM_THRESHOLD_=131072 \
  ASR_ENGINE=qwen3_asr \
  APXINF_ASR_MODEL_DIR=/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf \
  QWEN3_ASR_TOKENIZER_DIR=/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-hf \
  QWEN3_ASR_SO_DIR="$SO_DIR" \
  "$BASE/.venv/bin/python" workers/asr_worker.py > "$LOG" 2>&1 &

NEW_PID=$!
echo "$NEW_PID" > "$BASE/logs/asr.pid"
echo "[restart] new pid=$NEW_PID so_dir=$SO_DIR log=$LOG"
for i in $(seq 1 180); do
  if curl -sf -m 2 http://127.0.0.1:8101/health >/dev/null 2>&1; then
    echo "[restart] healthy after ~${i}s: $(curl -s -m 2 http://127.0.0.1:8101/health)"
    echo "[restart] effective QWEN3_ASR_SO_DIR: $(tr '\0' '\n' < "/proc/$NEW_PID/environ" | grep QWEN3_ASR_SO_DIR)"
    exit 0
  fi
  sleep 1
done
echo "[restart] TIMEOUT waiting for /health; last log lines:"
tail -30 "$LOG"
exit 1
