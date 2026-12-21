#!/bin/bash
set -euo pipefail
here=$PWD/llm
out=$PWD/builds/kv
export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH" APXINF_CUDA_ARCH=sm_87 CARGO_TARGET_DIR="$out/target"
cd "$out/src"
test -x "$out/target/release/apxinf-llm-server"
mkdir -p "$out/original" "$out/utf8"
if ! test -e "$out/original/apxinf-llm-server"; then
 install -m 755 "$out/target/release/apxinf-llm-server" "$out/original/apxinf-llm-server"
 patch -p1 -F 0 -f < "$here/stream_utf8.patch"
fi
rustc --edition 2021 --test llm-server/src/stream_text.rs -o "$out/utf8-tests"
"$out/utf8-tests"
cargo build --offline --locked --release --manifest-path llm-server/Cargo.toml
install -m 755 "$out/target/release/apxinf-llm-server" "$out/utf8/apxinf-llm-server"
sha256sum "$out"/{original,utf8}/apxinf-llm-server
