#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

if [[ -n "${PYTHON_BIN:-}" ]]; then
  PY="$PYTHON_BIN"
elif [[ -n "${VIRTUAL_ENV:-}" && -x "$VIRTUAL_ENV/bin/python" ]]; then
  PY="$VIRTUAL_ENV/bin/python"
elif [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  PY="$REPO_ROOT/.venv/bin/python"
else
  PY="$(command -v python3)"
fi

ATTACH=0
EVAL_ARGS=()
LAUNCHER_ARGS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --attach)
      ATTACH=1
      shift
      ;;
    --skip-mem-check)
      LAUNCHER_ARGS+=("--skip-mem-check")
      shift
      ;;
    --min-free-mib)
      LAUNCHER_ARGS+=("--min-free-mib" "${2:-10500}")
      shift 2
      ;;
    *)
      EVAL_ARGS+=("$1")
      shift
      ;;
  esac
done

RUN_CMD="$PY $SCRIPT_DIR/eval_v4.py"
for a in "${EVAL_ARGS[@]}"; do
  RUN_CMD="$RUN_CMD $(printf '%q' "$a")"
done

if [[ "$ATTACH" -eq 1 ]]; then
  exec $RUN_CMD
fi

if [[ -x "/home/wwxq/apxopt/scripts/nx_locked.sh" ]]; then
  APXINF_RUN_CMD="$RUN_CMD" exec /home/wwxq/apxopt/scripts/nx_locked.sh "$PY" "$SCRIPT_DIR/launch_v4.py" "${LAUNCHER_ARGS[@]}"
elif command -v flock >/dev/null 2>&1; then
  APXINF_RUN_CMD="$RUN_CMD" exec flock -n /tmp/apxinf_v4.lock "$PY" "$SCRIPT_DIR/launch_v4.py" "${LAUNCHER_ARGS[@]}"
else
  APXINF_RUN_CMD="$RUN_CMD" exec "$PY" "$SCRIPT_DIR/launch_v4.py" "${LAUNCHER_ARGS[@]}"
fi
