#!/usr/bin/env bash
# Start the isolated 3-model NX stack in order LLM -> TTS -> ASR -> gateway.
# Ports: gateway 18400, ASR 18401, LLM 18402, TTS stream 18404 (18403 reserved).
# PID files live only in $NX_STACK_RUN_DIR; stop via stop_stack.sh.
# This script is NOT run automatically. It refuses production ports 8100-8104,
# refuses busy ports, and cleans up only PID files it created on failure.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=config.env
source "$SCRIPT_DIR/config.env"

if [[ "${APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS:-1}" == "99" ]]; then
  echo "[stack] ERROR: refusing APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS=99 on NX (~1.37 GiB per plan set); use 1" >&2
  exit 2
fi
unset APXINF_ASR_PACKED_GEMV APXINF_ASR_ADD_RMS_PACKED APXINF_ASR_CONV_CUDNN APXINF_ASR_GEMM_CUSTOM APXINF_ASR_CONV_IMPLICIT
HARNESS_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

case "$NX_STACK_APP" in
  /home/wwxq/apxopt/*) ;;
  *)
    echo "[stack] refusing NX_STACK_APP outside /home/wwxq/apxopt/: $NX_STACK_APP" >&2
    exit 2
    ;;
esac
case "$NX_STACK_RUN_DIR" in
  /home/wwxq/apxopt/*) ;;
  *)
    echo "[stack] refusing NX_STACK_RUN_DIR outside /home/wwxq/apxopt/: $NX_STACK_RUN_DIR" >&2
    exit 2
    ;;
esac

# Resolve LLM binary: explicit LLM_BIN, else first existing candidate.
if [[ -z "${LLM_BIN:-}" ]]; then
  for cand in \
    /home/wwxq/apxopt/libs/llm/apxinf-llm-server \
    /home/wwxq/apxopt/libs/llm/apxinf-llm-server-r2e; do
    if [[ -x "$cand" ]]; then
      LLM_BIN="$cand"
      break
    fi
  done
fi
if [[ -z "${LLM_BIN:-}" ]]; then
  LLM_BIN=/home/wwxq/apxopt/libs/llm/apxinf-llm-server
fi
export LLM_BIN

for p in "$PORT_GATEWAY" "$PORT_ASR" "$PORT_LLM" "$PORT_TTS"; do
  case "$p" in
    8100|8101|8102|8103|8104)
      echo "[stack] refusing production port $p (isolated ports: 18400/18401/18402/18404)" >&2
      exit 2
      ;;
    ''|*[!0-9]*)
      echo "[stack] invalid port value: $p" >&2
      exit 2
      ;;
  esac
done

# Distinct ports check
if [[ "$PORT_GATEWAY" == "$PORT_ASR" || "$PORT_GATEWAY" == "$PORT_LLM" || \
      "$PORT_GATEWAY" == "$PORT_TTS" || "$PORT_ASR" == "$PORT_LLM" || \
      "$PORT_ASR" == "$PORT_TTS" || "$PORT_LLM" == "$PORT_TTS" ]]; then
  echo "[stack] port collision among gateway/asr/llm/tts env values" >&2
  exit 2
fi

# Preflight files.
for f in \
  "$NX_STACK_PY" \
  "$NX_STACK_APP/gateway/app.py" \
  "$NX_STACK_APP/gateway/session_orchestrator.py" \
  "$NX_STACK_APP/gateway/turn_detector.py" \
  "$NX_STACK_APP/workers/asr_worker.py" \
  "$NX_STACK_APP/workers/qwen3_tts_server.py" \
  "$NX_STACK_APP/python/apxinf/policies/impls/qwen3_asr.py"; do
  if [[ ! -e "$f" ]]; then
    echo "[stack] ERROR: required file missing: $f" >&2
    exit 2
  fi
done
if [[ ! -x "$LLM_BIN" ]]; then
  echo "[stack] ERROR: LLM binary missing or not executable: $LLM_BIN" >&2
  echo "         set LLM_BIN=/home/wwxq/apxopt/libs/llm/apxinf-llm-server[-r2e]" >&2
  exit 2
fi
if [[ ! -d "$LLM_MODEL_DIR" ]]; then
  echo "[stack] ERROR: LLM model dir missing: $LLM_MODEL_DIR" >&2
  exit 2
fi
if [[ ! -f "$TTS_LIB_DIR/apxinf_py.so" ]]; then
  echo "[stack] ERROR: TTS lib missing: $TTS_LIB_DIR/apxinf_py.so" >&2
  exit 2
fi
if [[ ! -d "$TTS_MODEL_DIR" ]]; then
  echo "[stack] ERROR: TTS model dir missing: $TTS_MODEL_DIR" >&2
  exit 2
fi
if [[ ! -d "$TTS_VOICEPACK" ]]; then
  echo "[stack] ERROR: voicepack dir missing (read-only): $TTS_VOICEPACK" >&2
  exit 2
fi
if [[ ! -f "$ASR_SO_DIR/apxinf_py.so" ]]; then
  echo "[stack] ERROR: ASR lib missing: $ASR_SO_DIR/apxinf_py.so" >&2
  exit 2
fi
if [[ ! -d "$ASR_MODEL_DIR" ]]; then
  echo "[stack] ERROR: ASR model dir missing: $ASR_MODEL_DIR" >&2
  exit 2
fi
if [[ ! -f "$ASR_TOKENIZER_DIR/tokenizer.json" ]]; then
  echo "[stack] ERROR: ASR tokenizer missing tokenizer.json: $ASR_TOKENIZER_DIR" >&2
  exit 2
fi
if [[ ! -r "$SMART_TURN_ONNX" ]]; then
  echo "[stack] ERROR: SMART_TURN_ONNX not readable (read-only reference): $SMART_TURN_ONNX" >&2
  exit 2
fi

mkdir -p "$NX_STACK_RUN_DIR" "$NX_STACK_LOG_DIR"

# Refuse double-start if any recorded PID is alive; remove stale pid files only.
for name in gateway asr tts llm; do
  pf="$NX_STACK_RUN_DIR/$name.pid"
  if [[ -f "$pf" ]]; then
    oldpid="$(cat "$pf" 2>/dev/null || true)"
    if [[ -n "$oldpid" && "$oldpid" =~ ^[0-9]+$ ]] && kill -0 "$oldpid" 2>/dev/null; then
      echo "[stack] ERROR: $name pid file $pf points to live pid $oldpid; run stop_stack.sh first" >&2
      exit 2
    fi
    echo "[stack] removing stale pid file $pf"
    rm -f "$pf"
  fi
done

# Ensure all bound ports are free (never kill existing processes).
if ! "$NX_STACK_PY" - "$PORT_GATEWAY" "$PORT_ASR" "$PORT_LLM" "$PORT_TTS" <<'PY'
import socket, sys
ports = [int(p) for p in sys.argv[1:]]
for port in ports:
    if port in {8100, 8101, 8102, 8103, 8104}:
        print(f"[stack] refusing production port {port}", file=sys.stderr)
        sys.exit(2)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
    except OSError as exc:
        print(f"[stack] port 127.0.0.1:{port} is busy/unavailable: {exc}", file=sys.stderr)
        sys.exit(2)
    finally:
        s.close()
PY
then
  exit 2
fi

: "${MALLOC_MMAP_THRESHOLD_:=131072}"
: "${MALLOC_TRIM_THRESHOLD_:=131072}"
: "${MALLOC_ARENA_MAX:=2}"
export MALLOC_MMAP_THRESHOLD_ MALLOC_TRIM_THRESHOLD_ MALLOC_ARENA_MAX

# Record effective settings for stop/health/e2e helpers.
{
  printf 'NX_STACK_APP=%q\n' "$NX_STACK_APP"
  printf 'NX_STACK_RUN_DIR=%q\n' "$NX_STACK_RUN_DIR"
  printf 'NX_STACK_LOG_DIR=%q\n' "$NX_STACK_LOG_DIR"
  printf 'LLM_BIN=%q\n' "$LLM_BIN"
  printf 'PORT_GATEWAY=%q\n' "$PORT_GATEWAY"
  printf 'PORT_ASR=%q\n' "$PORT_ASR"
  printf 'PORT_LLM=%q\n' "$PORT_LLM"
  printf 'PORT_TTS_HTTP=%q\n' "$PORT_TTS_HTTP"
  printf 'PORT_TTS=%q\n' "$PORT_TTS"
  printf 'APXINF_MINICPM5_PREFILL_PLAN_CACHE=%q\n' "${APXINF_MINICPM5_PREFILL_PLAN_CACHE:-}"
  printf 'APXINF_LLM_WARM_BUCKETS=%q\n' "${APXINF_LLM_WARM_BUCKETS:-}"
  printf 'APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS=%q\n' "${APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS:-}"
  printf 'APXINF_TTS_PREFILL_GRAPH_BUCKETS=%q\n' "${APXINF_TTS_PREFILL_GRAPH_BUCKETS:-}"
  printf 'APXINF_QWEN3TTS_CODEC_BUCKETS=%q\n' "${APXINF_QWEN3TTS_CODEC_BUCKETS:-}"
  printf 'APXINF_QWEN3TTS_MAX_WINDOW=%q\n' "${APXINF_QWEN3TTS_MAX_WINDOW:-}"
  printf 'APXINF_QWEN3TTS_CODEC_GRAPHS=%q\n' "${APXINF_QWEN3TTS_CODEC_GRAPHS:-}"
  printf 'APXINF_QWEN3TTS_CODEC_SHARED_BUCKET=%q\n' "${APXINF_QWEN3TTS_CODEC_SHARED_BUCKET:-}"
  printf 'APXINF_QWEN3TTS_CODEC_OVERLAP=%q\n' "${APXINF_QWEN3TTS_CODEC_OVERLAP:-}"
  printf 'APXINF_QWEN3TTS_STREAM_FRAMES=%q\n' "${APXINF_QWEN3TTS_STREAM_FRAMES:-}"
  printf 'APXINF_QWEN3TTS_TIMING=%q\n' "${APXINF_QWEN3TTS_TIMING:-}"
  printf 'APXINF_ASR_CONV1_FUSED=%q\n' "${APXINF_ASR_CONV1_FUSED:-}"
  printf 'APXINF_ASR_BF16_BIAS=%q\n' "${APXINF_ASR_BF16_BIAS:-}"
  printf 'APXINF_QWEN3ASR_OPT=%q\n' "${APXINF_QWEN3ASR_OPT:-}"
} > "$NX_STACK_RUN_DIR/stack.env"

cleanup_on_fail() {
  local rc=$?
  if [[ "$rc" -ne 0 ]]; then
    echo "[stack] startup failed (rc=$rc); stopping only PID files under $NX_STACK_RUN_DIR" >&2
    "$SCRIPT_DIR/stop_stack.sh" || true
  fi
}
trap cleanup_on_fail EXIT

wait_http_health() {
  local kind="$1" url="$2" timeout="$3" pid="$4" name="$5" logf="$6"
  if ! "$NX_STACK_PY" - "$kind" "$url" "$timeout" "$pid" <<'PY'
import json, os, sys, time, urllib.request
kind, url, timeout, pid = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4])
t0 = time.time()
while time.time() - t0 < timeout:
    if pid > 0 and not os.path.exists(f"/proc/{pid}"):
        print(f"[stack] process pid {pid} exited during startup", file=sys.stderr, flush=True)
        sys.exit(1)
    try:
        with urllib.request.urlopen(url, timeout=1.0) as r:
            d = json.loads(r.read())
        if kind == "gateway":
            ok = (
                d.get("gateway") == "ok"
                and (d.get("asr") or {}).get("status") == "ok"
                and (d.get("llm") or {}).get("status") == "ok"
                and (d.get("tts") or {}).get("status") == "ok"
            )
        else:
            ok = d.get("status") == "ok"
        if ok:
            print(f"[stack] health {kind} ok after {time.time()-t0:.2f}s: {json.dumps(d)}", flush=True)
            sys.exit(0)
    except Exception:
        pass
    time.sleep(0.5)
print(f"[stack] health timeout after {timeout}s: {kind} {url}", file=sys.stderr, flush=True)
sys.exit(1)
PY
  then
    echo "[stack] $name failed to become ready; log tail ($logf):" >&2
    tail -60 "$logf" >&2 || true
    exit 1
  fi
}

wait_log_line() {
  local logf="$1" needle="$2" timeout="$3" pid="$4" name="$5"
  if ! "$NX_STACK_PY" - "$logf" "$needle" "$timeout" "$pid" <<'PY'
import os, sys, time
logf, needle, timeout, pid = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4])
t0 = time.time()
while time.time() - t0 < timeout:
    if pid > 0 and not os.path.exists(f"/proc/{pid}"):
        print(f"[stack] process pid {pid} exited during startup", file=sys.stderr, flush=True)
        sys.exit(1)
    try:
        with open(logf, encoding="utf-8", errors="replace") as fh:
            if needle in fh.read():
                print(f"[stack] {needle!r} seen after {time.time()-t0:.2f}s", flush=True)
                sys.exit(0)
    except Exception:
        pass
    time.sleep(0.25)
print(f"[stack] timeout after {timeout}s waiting for {needle!r} in {logf}", file=sys.stderr, flush=True)
sys.exit(1)
PY
  then
    echo "[stack] $name failed to become ready; log tail ($logf):" >&2
    tail -60 "$logf" >&2 || true
    exit 1
  fi
}

echo "[stack] === 1/4 LLM ($LLM_BIN) -> 127.0.0.1:$PORT_LLM ==="
LLM_LD="$(dirname "$LLM_BIN")${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
nohup env LD_LIBRARY_PATH="$LLM_LD" \
  APXINF_MINICPM5_PREFILL_PLAN_CACHE="${APXINF_MINICPM5_PREFILL_PLAN_CACHE:-1}" \
  APXINF_LLM_WARM_BUCKETS="${APXINF_LLM_WARM_BUCKETS:-0}" \
  "$LLM_BIN" --model "$LLM_MODEL_DIR" --precision w8a8 --host 127.0.0.1 --port "$PORT_LLM" \
  > "$NX_STACK_LOG_DIR/llm.log" 2>&1 &
LLM_PID=$!
echo "$LLM_PID" > "$NX_STACK_RUN_DIR/llm.pid"
wait_http_health simple "http://127.0.0.1:$PORT_LLM/health" "${STACK_LLM_START_TIMEOUT:-480}" "$LLM_PID" llm "$NX_STACK_LOG_DIR/llm.log"

echo "[stack] === 2/4 TTS stream -> 127.0.0.1:$PORT_TTS ==="
TTS_LD="$TTS_LIB_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
nohup env QWEN3_TTS_LIB_DIR="$TTS_LIB_DIR" \
  APXINF_TTS_MODEL_DIR="$TTS_MODEL_DIR" \
  APXINF_QWEN3TTS_VOICEPACK="$TTS_VOICEPACK" \
  APXINF_QWEN3TTS_STREAM_FRAMES="${APXINF_QWEN3TTS_STREAM_FRAMES:-1}" \
  APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS="${APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS:-1}" \
  APXINF_TTS_PREFILL_GRAPH_BUCKETS="${APXINF_TTS_PREFILL_GRAPH_BUCKETS:-1}" \
  APXINF_QWEN3TTS_CODEC_BUCKETS="${APXINF_QWEN3TTS_CODEC_BUCKETS:-4,16,48}" \
  APXINF_QWEN3TTS_MAX_WINDOW="${APXINF_QWEN3TTS_MAX_WINDOW:-16}" \
  APXINF_QWEN3TTS_CODEC_GRAPHS="${APXINF_QWEN3TTS_CODEC_GRAPHS:-3}" \
  APXINF_QWEN3TTS_CODEC_SHARED_BUCKET="${APXINF_QWEN3TTS_CODEC_SHARED_BUCKET:-48}" \
  APXINF_QWEN3TTS_CODEC_OVERLAP="${APXINF_QWEN3TTS_CODEC_OVERLAP:-0}" \
  APXINF_QWEN3TTS_TIMING="${APXINF_QWEN3TTS_TIMING:-1}" \
  QWEN3_TTS_HOST=127.0.0.1 \
  QWEN3_TTS_PORT="$PORT_TTS" \
  LD_LIBRARY_PATH="$TTS_LD" \
  "$NX_STACK_PY" "$NX_STACK_APP/workers/qwen3_tts_server.py" \
  > "$NX_STACK_LOG_DIR/tts.log" 2>&1 &
TTS_PID=$!
echo "$TTS_PID" > "$NX_STACK_RUN_DIR/tts.pid"
wait_log_line "$NX_STACK_LOG_DIR/tts.log" "listening on" "${STACK_TTS_START_TIMEOUT:-900}" "$TTS_PID" tts

echo "[stack] === 3/4 ASR -> 127.0.0.1:$PORT_ASR ==="
ASR_LD="$ASR_SO_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
nohup env ASR_ENGINE=qwen3_asr \
  APXINF_ASR_MODEL_DIR="$ASR_MODEL_DIR" \
  QWEN3_ASR_SO_DIR="$ASR_SO_DIR" \
  QWEN3_ASR_PY_ROOT="$NX_STACK_APP/python" \
  QWEN3_ASR_TOKENIZER_DIR="$ASR_TOKENIZER_DIR" \
  QWEN3_ASR_LANGUAGE=Chinese \
  APXINF_QWEN3ASR_OPT="${APXINF_QWEN3ASR_OPT:-1}" \
  APXINF_ASR_CONV1_FUSED="${APXINF_ASR_CONV1_FUSED:-0}" \
  APXINF_ASR_BF16_BIAS="${APXINF_ASR_BF16_BIAS:-0}" \
  ASR_HOST=127.0.0.1 \
  ASR_PORT="$PORT_ASR" \
  LD_LIBRARY_PATH="$ASR_LD" \
  "$NX_STACK_PY" "$NX_STACK_APP/workers/asr_worker.py" \
  > "$NX_STACK_LOG_DIR/asr.log" 2>&1 &
ASR_PID=$!
echo "$ASR_PID" > "$NX_STACK_RUN_DIR/asr.pid"
wait_http_health simple "http://127.0.0.1:$PORT_ASR/health" "${STACK_ASR_START_TIMEOUT:-600}" "$ASR_PID" asr "$NX_STACK_LOG_DIR/asr.log"

echo "[stack] === 4/4 gateway -> 127.0.0.1:$PORT_GATEWAY (tts stream 127.0.0.1:$PORT_TTS) ==="
nohup env PYTHONPATH="$NX_STACK_APP/gateway" \
  RT_HOST=127.0.0.1 \
  RT_PORT="$PORT_GATEWAY" \
  ASR_URL="http://127.0.0.1:$PORT_ASR" \
  LLM_URL="http://127.0.0.1:$PORT_LLM" \
  TTS_URL="http://127.0.0.1:$PORT_TTS_HTTP" \
  TTS_STREAM_ADDR="127.0.0.1:$PORT_TTS" \
  TTS_STREAM_SR=24000 \
  VAD_HANGOVER_FRAMES="${VAD_HANGOVER_FRAMES:-12}" \
  CLAUSE_FIRST_MIN_CHARS="${CLAUSE_FIRST_MIN_CHARS:-3}" \
  CLAUSE_FIRST_MAX_CHARS="${CLAUSE_FIRST_MAX_CHARS:-5}" \
  CLAUSE_HARD_EXTRA="${CLAUSE_HARD_EXTRA:-8}" \
  CLAUSE_AVOID_DANGLING="${CLAUSE_AVOID_DANGLING:-1}" \
  LLM_STOP_DURING_TTS="${LLM_STOP_DURING_TTS:-1}" \
  LLM_PID_FILE="$NX_STACK_RUN_DIR/llm.pid" \
  SMART_TURN_ONNX="$SMART_TURN_ONNX" \
  "$NX_STACK_PY" "$NX_STACK_APP/gateway/app.py" \
  > "$NX_STACK_LOG_DIR/gateway.log" 2>&1 &
GW_PID=$!
echo "$GW_PID" > "$NX_STACK_RUN_DIR/gateway.pid"
wait_http_health gateway "http://127.0.0.1:$PORT_GATEWAY/health" "${STACK_GATEWAY_START_TIMEOUT:-180}" "$GW_PID" gateway "$NX_STACK_LOG_DIR/gateway.log"

# Success: do not let EXIT trap clean anything.
trap - EXIT
echo "[stack] READY gateway=127.0.0.1:$PORT_GATEWAY asr=127.0.0.1:$PORT_ASR llm=127.0.0.1:$PORT_LLM tts=127.0.0.1:$PORT_TTS"
echo "[stack] pid dir=$NX_STACK_RUN_DIR logs=$NX_STACK_LOG_DIR"
echo "[stack] stop with: $SCRIPT_DIR/stop_stack.sh"
"$SCRIPT_DIR/health.sh" || true
