#!/usr/bin/env bash
# Creates a separate source tree and target. Never patches the upstream checkout.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source_root=${LLM_SOURCE_ROOT:-$HOME/apxopt/src/llm}
out=${1:?Usage: bash build.sh NEW_DIRECTORY [--check|--stage]}
mkdir -p "$out"
out=$(cd "$out" && pwd)
mkdir "$out/src"
cd "$out/src"
mkdir -p llm-server apxinf-unified/crates
cp -R "$source_root/llm-server/"{Cargo.toml,Cargo.lock,src} llm-server/
for name in core cpu loader tokenizer model cuda-new; do
    cp -R "$source_root/apxinf-unified/crates/apxinf-$name" apxinf-unified/crates/
done
# Anchor nested crates even if the parent directory contains a Cargo manifest.
printf '[workspace]\n' > apxinf-unified/Cargo.toml
python3 - <<'PY'
from pathlib import Path
import re
p = Path('llm-server/Cargo.toml')
s, n = re.subn(r'path\s*=\s*"[^"]*/apxinf-unified/crates/', 'path = "../apxinf-unified/crates/', p.read_text())
if n != 3: raise SystemExit(f'expected three local crate paths, found {n}')
p.write_text(s + '\n[workspace]\n')
PY
patch -p1 -F 0 -f < "$here/kv.patch"
export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"
export CARGO_TARGET_DIR="$out/target" APXINF_CUDA_ARCH=sm_87
export APXINF_NVCC_PARALLELISM=${APXINF_NVCC_PARALLELISM:-2}
export CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-2}
rustc --edition 2021 --test llm-server/src/kv_reuse.rs -o "$out/kv-tests"
"$out/kv-tests"
case "${2:-}" in
    --stage) exit 0 ;;
    --check) cargo check --tests --offline --locked --manifest-path llm-server/Cargo.toml ;;
    '') cargo build --offline --locked --release --manifest-path llm-server/Cargo.toml
        printf 'LLM_BIN=%s/target/release/apxinf-llm-server\n' "$out" ;;
    *) echo 'unknown build option' >&2; exit 2 ;;
esac
