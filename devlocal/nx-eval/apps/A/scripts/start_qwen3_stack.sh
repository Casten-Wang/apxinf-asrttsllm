#!/usr/bin/env bash
# Qwen3-TTS end-to-end stack: ASR(8101) + LLM(8102) + gateway(8100) -> TTS stream(8104).
# The 8103 gpt_sovits worker is deliberately not started; every clause goes to
# the native cuda_qwen3_tts streaming server on 8104.
set -uo pipefail
exec 9>&- 2>/dev/null || true

BASE="/home/wwxq/Projects/users/wangchaofan/apxinf-voice"
LOG_DIR="$BASE/logs"
PY="$BASE/.venv/bin/python"

# Weight loading copies each tensor out of the safetensors mmap with to_vec()
# and drops the source. glibc keeps those freed spans in the arena instead of
# returning them to the OS, which left 1992 MiB of resident dirty [heap] in the
# TTS worker and 2758 MiB in ASR. Measured on AGX: TTS RSS 2278 -> 865 MiB,
# ASR RSS 3682 -> 924 MiB, with nvmap and output audio unchanged.
export MALLOC_MMAP_THRESHOLD_=131072
export MALLOC_TRIM_THRESHOLD_=131072
export MALLOC_ARENA_MAX=2
LLM_BIN="/home/wwxq/Projects/users/wangchaofan/apxinf-voice/llm-server/target/release/apxinf-llm-server"
mkdir -p "$LOG_DIR"

stop_one() {
  local name="$1"
  if [ -f "$LOG_DIR/$name.pid" ]; then
    local pid
    pid=$(cat "$LOG_DIR/$name.pid")
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 30); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
    kill -9 "$pid" 2>/dev/null || true
  fi
}

stop_one asr
stop_one llm
stop_one gateway
stop_one tts

echo "[stack] tts stream -> :8104 (first window 4 frames)"
nohup env QWEN3_TTS_LIB_DIR="${APXINF_TTS_SO_DIR:-$HOME/.nx16g/tts_nodev_shift}" \
  APXINF_QWEN3TTS_STREAM_FRAMES=2 \
  APXINF_QWEN3TTS_VOICEPACK="${APXINF_QWEN3TTS_VOICEPACK:-$HOME/.nx16g/vp_17}" \
  APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS="${APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS:-99}" \
  APXINF_QWEN3TTS_CODEC_GRAPHS="${APXINF_QWEN3TTS_CODEC_GRAPHS:-3}" \
  APXINF_TTS_MODEL_DIR="${APXINF_TTS_MODEL_DIR:-/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8}" \
  "$PY" "$BASE/workers/qwen3_tts_server.py" > "$LOG_DIR/q3tts.log" 2>&1 &
echo $! > "$LOG_DIR/tts.pid"

echo "[stack] asr -> :8101"
nohup env ASR_ENGINE=qwen3_asr \
  APXINF_ASR_MODEL_DIR="${APXINF_ASR_MODEL_DIR:-/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf}" \
  QWEN3_ASR_SO_DIR="${APXINF_ASR_SO_DIR:-/home/wwxq/.nx16g/asr06cb}" \
  QWEN3_ASR_PY_ROOT="${QWEN3_ASR_PY_ROOT:-$BASE/python}" \
  QWEN3_ASR_TOKENIZER_DIR="${APXINF_ASR_TOKENIZER_DIR:-/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-hf}" \
  "$PY" "$BASE/workers/asr_worker.py" > "$LOG_DIR/asr.log" 2>&1 &
echo $! > "$LOG_DIR/asr.pid"

echo "[stack] llm -> :8102"
nohup "$LLM_BIN" --model "${APXINF_LLM_MODEL_DIR:-/home/wwxq/models/MiniCPM5-2B-int8}" \
  --precision w8a8 --host 127.0.0.1 --port 8102 > "$LOG_DIR/llm.log" 2>&1 &
echo $! > "$LOG_DIR/llm.pid"

echo "[stack] gateway -> :8100 (tts stream 127.0.0.1:8104)"
nohup env PYTHONPATH="$BASE/gateway" \
  RT_HOST="0.0.0.0" \
  RT_PORT="8100" \
  ASR_URL="http://127.0.0.1:8101" \
  LLM_URL="http://127.0.0.1:8102" \
  TTS_URL="http://127.0.0.1:8103" \
  TTS_STREAM_ADDR="127.0.0.1:8104" \
  TTS_STREAM_SR="24000" \
  VAD_HANGOVER_FRAMES="${VAD_HANGOVER_FRAMES:-12}" \
  CLAUSE_FIRST_MIN_CHARS="${CLAUSE_FIRST_MIN_CHARS:-2}" \
  CLAUSE_FIRST_MAX_CHARS="${CLAUSE_FIRST_MAX_CHARS:-6}" \
  CLAUSE_HARD_EXTRA="${CLAUSE_HARD_EXTRA:-8}" \
  CLAUSE_AVOID_DANGLING="${CLAUSE_AVOID_DANGLING:-1}" \
  LLM_STOP_DURING_TTS="1" \
  LLM_PID_FILE="$LOG_DIR/llm.pid" \
  SMART_TURN_ONNX="${SMART_TURN_ONNX:-$BASE/models/smart-turn-v3.2-cpu.onnx}" \
  "$PY" "$BASE/gateway/app.py" > "$LOG_DIR/gateway.log" 2>&1 &
echo $! > "$LOG_DIR/gateway.pid"

for _ in $(seq 1 150); do
  h=$(curl -sf http://127.0.0.1:8100/health 2>/dev/null || true)
  if [ -n "$h" ]; then
    ok=$("$PY" -c '
import json,sys
d=json.loads(sys.argv[1])
print(1 if d.get("gateway")=="ok" and d.get("asr",{}).get("status")=="ok"
      and d.get("llm",{}).get("status")=="ok" and d.get("tts",{}).get("status")=="ok" else 0)
' "$h")
    if [ "$ok" = "1" ]; then echo "[stack] ready"; printf '%s\n' "$h"; exit 0; fi
  fi
  sleep 2
done
echo "[stack] timeout"; curl -s http://127.0.0.1:8100/health; exit 1
