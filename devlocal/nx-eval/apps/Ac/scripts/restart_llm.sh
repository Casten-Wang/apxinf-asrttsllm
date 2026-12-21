#!/usr/bin/env bash
# Restart the MiniCPM5-2B-int8 (W8A8) LLM server on :8102.
set -euo pipefail
exec 9>&- 2>/dev/null || true
BASE="/home/wwxq/Projects/users/wangchaofan/apxinf-voice"
LLM_BIN="$BASE/llm-server/target/release/apxinf-llm-server"
mkdir -p "$BASE/logs"
if [ -f "$BASE/logs/llm.pid" ]; then
  pid=$(cat "$BASE/logs/llm.pid")
  kill "$pid" 2>/dev/null || true
  for i in $(seq 1 40); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
  kill -9 "$pid" 2>/dev/null || true
fi
nohup "$LLM_BIN" --model "${APXINF_LLM_MODEL_DIR:-/home/wwxq/models/MiniCPM5-2B-int8}" \
  --precision w8a8 --host 127.0.0.1 --port 8102 > "$BASE/logs/llm.log" 2>&1 < /dev/null &
echo $! > "$BASE/logs/llm.pid"
echo "[restart_llm] pid=$(cat "$BASE/logs/llm.pid")"
for i in $(seq 1 90); do
  h=$(curl -sf http://127.0.0.1:8102/health 2>/dev/null || true)
  if [ -n "$h" ]; then echo "[restart_llm] ready: $h"; exit 0; fi
  sleep 2
done
echo "[restart_llm] timeout"; tail -30 "$BASE/logs/llm.log"; exit 1
