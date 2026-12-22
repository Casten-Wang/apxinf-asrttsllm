#!/usr/bin/env bash
set -euo pipefail

# Isolated Round 4 SOTA TTS build on Orin NX (zero 4-bit quantization):
# Uses backup-and-restore trap on /home/wwxq/apxopt/src/tts/apxinf-unified
# (reusing warm Cargo target) and saves builds/tts_sota/lib/apxinf_py.so +
# builds/tts_sota/tts_sota.patch, restoring upstream source & .so bit-for-bit.
ROOT=/home/wwxq/apxopt/results/nx_eval_953de4
BASE_SRC=/home/wwxq/apxopt/src/tts/apxinf-unified
OUT=$ROOT/builds/tts_sota
BK=/tmp/tts_sota_bk_$$

if [[ $(uname -m) != aarch64 ]]; then
  echo "Expected NX aarch64" >&2
  exit 2
fi

FILES=(
  "crates/apxinf-cuda-new/native/kernels/custom/gemv.cu"
  "crates/apxinf-model/src/qwen3_tts/int8_ckpt.rs"
  "crates/apxinf-model/src/qwen3_tts/weights.rs"
  "crates/apxinf-model/src/qwen3_tts/code_predictor.rs"
  "crates/apxinf-model/src/cuda_qwen3_tts/frontend.rs"
  "crates/apxinf-model/src/cuda_qwen3_tts/model_runner/mod.rs"
)

mkdir -p "$OUT/lib" "$BK"
for f in "${FILES[@]}"; do
  mkdir -p "$BK/$(dirname "$f")"
  cp -a "$BASE_SRC/$f" "$BK/$f"
done
if [[ -f "$BASE_SRC/target/release/libapxinf_py.so" ]]; then
  mkdir -p "$BK/bin"
  cp -a "$BASE_SRC/target/release/libapxinf_py.so" "$BK/bin/libapxinf_py.so"
fi

restore() {
  for f in "${FILES[@]}"; do
    if [[ -f "$BK/$f" ]]; then
      cp "$BK/$f" "$BASE_SRC/$f"
      touch "$BASE_SRC/$f"
    fi
  done
  if [[ -f "$BK/bin/libapxinf_py.so" ]]; then
    cp -a "$BK/bin/libapxinf_py.so" "$BASE_SRC/target/release/libapxinf_py.so"
  fi
  rm -rf "$BK"
}
trap restore EXIT

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APPLY_PY=""
for cand in \
  "$SCRIPT_DIR/orin1_lab/apply_r4_tts_lab.py" \
  "$ROOT/tts/orin1_lab/apply_r4_tts_lab.py" \
  "$ROOT/apply_r4_tts_lab.py"; do
  if [[ -f "$cand" ]]; then
    APPLY_PY="$cand"
    break
  fi
done
if [[ -z "$APPLY_PY" ]]; then
  echo "ERROR: apply_r4_tts_lab.py not found" >&2
  exit 2
fi

python3 - "$BASE_SRC" "$APPLY_PY" <<'PY'
import importlib.util
import sys
from pathlib import Path

repo = Path(sys.argv[1])
apply_path = Path(sys.argv[2])
spec = importlib.util.spec_from_file_location("apply_r4_tts_lab", apply_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
mod.patch_repo(repo)
print("[tts_sota] all 6 files patched cleanly")
PY

: > "$OUT/tts_sota.patch"
for f in "${FILES[@]}"; do
  diff -u --label "a/$f" --label "b/$f" "$BK/$f" "$BASE_SRC/$f" >> "$OUT/tts_sota.patch" || true
done
wc -l "$OUT/tts_sota.patch"

cd "$BASE_SRC"
export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"
export CUDA_HOME=/usr/local/cuda CUDA_PATH=/usr/local/cuda
export APXINF_CUDA_ARCH=sm_87 APXINF_CUDA_ARCH_CUTLASS=sm_87
unset APXINF_CUDNN_ROOT APXINF_CUDNN_INCLUDE_DIR
export LD_LIBRARY_PATH="/usr/local/cuda/targets/aarch64-linux/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export MALLOC_MMAP_THRESHOLD_=131072 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_ARENA_MAX=2
export CARGO_NET_OFFLINE=true
export CARGO_BUILD_JOBS=2 APXINF_NVCC_PARALLELISM=2

echo "=== [tts_sota] incremental cargo build start $(date -u) ==="
time cargo build --release --offline --locked -p apxinf-py --features cuda,extension-module
SO="$BASE_SRC/target/release/libapxinf_py.so"
test -s "$SO"
install -m 755 "$SO" "$OUT/lib/apxinf_py.so"
sha256sum "$OUT/lib/apxinf_py.so"
ls -lh "$OUT/lib/apxinf_py.so"
echo "=== [tts_sota] DONE $(date -u) ==="
