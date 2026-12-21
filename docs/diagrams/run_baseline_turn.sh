#!/usr/bin/env bash
# 用 base .so + 优化前开关跑一轮「优化前」全链 bench，跑完自动恢复优化后配置。
set -uo pipefail
BASE=/home/wwxq/Projects/users/wangchaofan/apxinf-voice
LOG=$BASE/logs
PY=$BASE/.venv/bin/python
cd "$BASE" || exit 1

wait_port() { # $1 port, $2 open|close
  for _ in $(seq 1 160); do
    if ss -ltn 2>/dev/null | grep -q ":$1 "; then [ "$2" = open ] && return 0; else [ "$2" = close ] && return 0; fi
    sleep 0.5
  done
  return 1
}

kill_pidfile() {
  [ -f "$LOG/$1.pid" ] && kill "$(cat "$LOG/$1.pid")" 2>/dev/null
  sleep 1
}

start_tts() { # $1 stream frames
  setsid -f env QWEN3_TTS_LIB_DIR=/tmp/q3t APXINF_QWEN3TTS_STREAM_FRAMES="$1" \
    "$PY" "$BASE/workers/qwen3_tts_server.py" </dev/null >>"$LOG/q3tts.log" 2>&1
  wait_port 8104 open
  pid=$(ss -ltnp 2>/dev/null | grep ':8104 ' | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2)
  [ -n "${pid:-}" ] && echo "$pid" >"$LOG/tts.pid"
  echo "[base] tts up frames=$1 pid=$pid"
}

start_gw() { # $1 hangover $2 stop $3 spec
  setsid -f env PYTHONPATH="$BASE/gateway" \
    TTS_URL="http://127.0.0.1:8103" TTS_STREAM_ADDR="127.0.0.1:8104" TTS_STREAM_SR="24000" \
    VAD_HANGOVER_FRAMES="$1" LLM_STOP_DURING_TTS="$2" VAD_SPEC_ASR_FRAMES="$3" \
    LLM_PID_FILE="$LOG/llm.pid" \
    "$PY" "$BASE/gateway/app.py" </dev/null >>"$LOG/gateway.log" 2>&1
  for _ in $(seq 1 60); do curl -sf http://127.0.0.1:8100/health >/dev/null 2>&1 && break; sleep 1; done
  pid=$(ss -ltnp 2>/dev/null | grep ':8100 ' | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2)
  [ -n "${pid:-}" ] && echo "$pid" >"$LOG/gateway.pid"
  echo "[base] gw up hangover=$1 stop=$2 spec=$3 pid=$pid"
}

echo "=== 1. 切到 base .so ==="
cp -f /tmp/q3t/apxinf_py.so /tmp/q3t/apxinf_py.opt.so
cp -f /tmp/q3t/apxinf_py.base.so /tmp/q3t/apxinf_py.so
kill_pidfile tts; wait_port 8104 close
start_tts 4
kill_pidfile gateway; wait_port 8100 close
start_gw 18 0 0

echo "=== 2. 优化前 bench ==="
"$PY" bench/turn_bench.py --wav bench/input_zh_weather.wav --rounds 2 \
  --timeline /tmp/tl_base.json 2>&1 | tail -6

echo "=== 3. 恢复优化后 ==="
cp -f /tmp/q3t/apxinf_py.opt.so /tmp/q3t/apxinf_py.so
kill_pidfile tts; wait_port 8104 close
start_tts 2
kill_pidfile gateway; wait_port 8100 close
start_gw 12 1 2

echo "=== 4. 复原校验 ==="
"$PY" bench/turn_bench.py --wav bench/input_zh_weather.wav --rounds 1 2>&1 | tail -3
echo "[base] done"
