#!/usr/bin/env bash
# Restart the Qwen3-ASR-0.6B worker on :8101.
set -euo pipefail
exec 9>&- 2>/dev/null || true
BASE="/home/wwxq/Projects/users/wangchaofan/apxinf-voice"
PY="$BASE/.venv/bin/python"
mkdir -p "$BASE/logs"
if [ -f "$BASE/logs/asr.pid" ]; then
  pid=$(cat "$BASE/logs/asr.pid")
  kill "$pid" 2>/dev/null || true
  for i in $(seq 1 30); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
  kill -9 "$pid" 2>/dev/null || true
fi
nohup env MALLOC_MMAP_THRESHOLD_=131072 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_ARENA_MAX=2 \
  ASR_ENGINE=qwen3_asr \
  APXINF_ASR_MODEL_DIR="${APXINF_ASR_MODEL_DIR:-/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf}" \
  QWEN3_ASR_SO_DIR="${APXINF_ASR_SO_DIR:-/home/wwxq/.nx16g/asr06cb}" \
  QWEN3_ASR_PY_ROOT="${QWEN3_ASR_PY_ROOT:-$BASE/python}" \
  QWEN3_ASR_TOKENIZER_DIR="${APXINF_ASR_TOKENIZER_DIR:-/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-hf}" \
  "$PY" "$BASE/workers/asr_worker.py" > "$BASE/logs/asr.log" 2>&1 < /dev/null &
echo $! > "$BASE/logs/asr.pid"
echo "[restart_asr] pid=$(cat "$BASE/logs/asr.pid")"
for i in $(seq 1 90); do
  if curl -sf http://127.0.0.1:8101/health >/dev/null 2>&1; then echo "[restart_asr] ready"; exit 0; fi
  sleep 2
done
echo "[restart_asr] timeout"; tail -30 "$BASE/logs/asr.log"; exit 1
