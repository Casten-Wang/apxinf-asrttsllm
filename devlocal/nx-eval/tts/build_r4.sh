#!/usr/bin/env bash
set -euo pipefail

# Isolated Round 4 TTS build: saves builds/tts_r4/lib/apxinf_py.so + tts_r4.patch.
# Temporarily patches model_runner/mod.rs in-place to reuse the warm Cargo target
# (avoiding a 15-min full FA2/CUTLASS nvcc rebuild), then restores both mod.rs
# and target/release/libapxinf_py.so bit-for-bit via trap so upstream src and
# libs/tts_earlywin stay untouched.
ROOT=/home/wwxq/apxopt/results/nx_eval_953de4
BASE_SRC=/home/wwxq/apxopt/src/tts/apxinf-unified
OUT=$ROOT/builds/tts_r4
RUNNER_MOD=$BASE_SRC/crates/apxinf-model/src/cuda_qwen3_tts/model_runner/mod.rs
ORIG_MOD=/tmp/tts_r4_mod.rs.orig
ORIG_SO=/tmp/tts_r4_lib.so.orig

if [[ $(uname -m) != aarch64 ]]; then
  echo "Expected NX aarch64" >&2
  exit 2
fi

mkdir -p "$OUT/lib"
cp -a "$RUNNER_MOD" "$ORIG_MOD"
if [[ -f "$BASE_SRC/target/release/libapxinf_py.so" ]]; then
  cp -a "$BASE_SRC/target/release/libapxinf_py.so" "$ORIG_SO"
fi
ORIG_MTIME_REF="$ORIG_MOD"

restore() {
  if [[ -f "$ORIG_MOD" ]]; then
    cp -a "$ORIG_MOD" "$RUNNER_MOD"
    rm -f "$ORIG_MOD"
  fi
  if [[ -f "$ORIG_SO" ]]; then
    cp -a "$ORIG_SO" "$BASE_SRC/target/release/libapxinf_py.so"
    rm -f "$ORIG_SO"
  fi
}
trap restore EXIT

python3 - "$RUNNER_MOD" <<'PY'
from pathlib import Path
import sys

p = Path(sys.argv[1])
src = p.read_text(encoding="utf-8")
if "effective_window_schedule" in src:
    print("[tts_r4] model_runner/mod.rs already patched")
    sys.exit(0)

old = "fn timing_enabled() -> bool {"
new = """/// Per-request emit-window schedule override (`APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE`).
/// Set to `"default"` or empty to force the legacy byte-exact first-window +
/// doubling schedule for this request (e.g. follow-up clauses). When unset,
/// falls back to process-wide `window_schedule()`.
fn effective_window_schedule() -> Vec<usize> {
    if let Ok(spec) = std::env::var("APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE") {
        let trimmed = spec.trim();
        if trimmed.is_empty() || trimmed.eq_ignore_ascii_case("default") {
            return Vec::new();
        }
        let cap = max_emit_window();
        return trimmed
            .split(',')
            .filter_map(|part| part.trim().parse::<usize>().ok())
            .filter(|frames| *frames > 0)
            .map(|frames| frames.min(cap))
            .collect();
    }
    window_schedule().to_vec()
}

fn timing_enabled() -> bool {"""
assert old in src, "missing timing_enabled anchor"
src = src.replace(old, new, 1)

old = "        let window_plan = window_schedule();"
new = "        let window_plan = effective_window_schedule();"
assert old in src, "missing window_plan anchor"
src = src.replace(old, new, 1)

p.write_text(src, encoding="utf-8")
print("[tts_r4] patched model_runner/mod.rs temporarily")
PY

diff -u "$ORIG_MOD" "$RUNNER_MOD" > "$OUT/tts_r4.patch" || true

cd "$BASE_SRC"
export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"
export CUDA_HOME=/usr/local/cuda CUDA_PATH=/usr/local/cuda
export APXINF_CUDA_ARCH=sm_87 APXINF_CUDA_ARCH_CUTLASS=sm_87
unset APXINF_CUDNN_ROOT APXINF_CUDNN_INCLUDE_DIR
export LD_LIBRARY_PATH="/usr/local/cuda/targets/aarch64-linux/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export MALLOC_MMAP_THRESHOLD_=131072 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_ARENA_MAX=2
export CARGO_NET_OFFLINE=true
export CARGO_BUILD_JOBS=2 APXINF_NVCC_PARALLELISM=2

echo "=== [tts_r4] incremental cargo build start $(date -u) ==="
time cargo build --release --offline -p apxinf-py --features cuda,extension-module
SO="$BASE_SRC/target/release/libapxinf_py.so"
test -s "$SO"
install -m 755 "$SO" "$OUT/lib/apxinf_py.so"
sha256sum "$OUT/lib/apxinf_py.so"
ls -lh "$OUT/lib/apxinf_py.so"
echo "=== [tts_r4] DONE $(date -u) ==="
