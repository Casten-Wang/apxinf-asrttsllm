#!/usr/bin/env bash
# Restart the Qwen3-TTS streaming server on :8104.
set -euo pipefail
exec 9>&- 2>/dev/null || true
BASE="/home/wwxq/Projects/users/wangchaofan/apxinf-voice"
PY="$BASE/.venv/bin/python"
mkdir -p "$BASE/logs"
if [ -f "$BASE/logs/tts.pid" ]; then
  pid=$(cat "$BASE/logs/tts.pid")
  kill "$pid" 2>/dev/null || true
  for i in $(seq 1 40); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
  kill -9 "$pid" 2>/dev/null || true
fi
cd "$BASE"
nohup env MALLOC_MMAP_THRESHOLD_=131072 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_ARENA_MAX=2 \
  QWEN3_TTS_LIB_DIR="${APXINF_TTS_SO_DIR:-$HOME/.nx16g/tts_nodev_shift}" \
  APXINF_QWEN3TTS_STREAM_FRAMES="${APXINF_QWEN3TTS_STREAM_FRAMES:-2}" \
  APXINF_QWEN3TTS_VOICEPACK="${APXINF_QWEN3TTS_VOICEPACK:-$HOME/.nx16g/vp_17}" \
  APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS="${APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS:-99}" \
  APXINF_QWEN3TTS_CODEC_GRAPHS="${APXINF_QWEN3TTS_CODEC_GRAPHS:-3}" \
  APXINF_TTS_MODEL_DIR="${APXINF_TTS_MODEL_DIR:-/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8}" \
  "$PY" "$BASE/workers/qwen3_tts_server.py" > "$BASE/logs/q3tts.log" 2>&1 < /dev/null &
echo $! > "$BASE/logs/tts.pid"
echo "[restart_tts] pid=$(cat "$BASE/logs/tts.pid")"
for i in $(seq 1 120); do
  if grep -q "\[q3tts\] listening on" "$BASE/logs/q3tts.log" 2>/dev/null; then
    echo "[restart_tts] ready"; tail -3 "$BASE/logs/q3tts.log"; exit 0
  fi
  kill -0 "$(cat "$BASE/logs/tts.pid")" 2>/dev/null || break
  sleep 1
done
echo "[restart_tts] timeout"; tail -30 "$BASE/logs/q3tts.log"; exit 1
