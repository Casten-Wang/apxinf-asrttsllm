#!/usr/bin/env bash
# Only via stage_pair.py inside nx_locked.sh + guard.py (W23 / none).
# The first compilation is cold. The stable private target can accelerate later
# compilations. Never copy, touch or link an existing NVCC target or its stamps.
set -euo pipefail
umask 077
readonly root=/home/wwxq/apxopt
readonly evalroot=$root/results/nx_eval_953de4
readonly base=$root/src/tts/apxinf-unified
readonly worker=$root/nx_stack/app/workers/qwen3_tts_server.py
readonly original=$root/libs/tts/apxinf_py.so
readonly bundle=$(cd -- "$(dirname -- "$0")" && pwd -P)
readonly work=$evalroot/builds/tts_fallback_v2
readonly source_tree=$work/build/apxinf-unified
readonly label=${RUN_DIR##*/}
[[ $# == 0 && $(uname -m) == aarch64 && $(pwd -P) == "$evalroot" ]]
[[ $label =~ ^FB2[A-Za-z0-9]{3,24}Build$ && $RUN_DIR == "$evalroot/runs/$label" ]]
[[ -f $RUN_DIR/invocation.json && -f $RUN_DIR/sha.json && -f $RUN_DIR/memory.tsv ]]
grep -Fq '"parts": "none"' "$RUN_DIR/invocation.json"
grep -Fq '"arm": "W23"' "$RUN_DIR/invocation.json"
sha256sum -c "$bundle/inputs.sha256"
(cd "$bundle" && sha256sum -c payload.sha256)
[[ $(realpath -m "$work/runs/$label") == "$work/runs/$label" ]]
[[ $(realpath -m "$source_tree") == "$source_tree" && ! -L $work/build.lock ]]
mkdir -p "$work/runs" "$source_tree"
exec 9>>"$work/build.lock"
flock -n 9 || { echo 'busy fallback build' >&2; exit 1; }
readonly run=$work/runs/$label
mkdir "$run"
stage=$(mktemp -d "$work/stage-XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
mkdir "$stage/workers" "$stage/apxinf-unified"
sha256sum "$worker" "$base/Cargo.lock" "$original" > "$run/sources.sha256"
cp "$worker" "$stage/workers/"
# This worker copy verifies the legacy patch. Only the patched W worker is served.
patch -p1 --batch --forward --fuzz=0 -d "$stage" < tts/worker_pcm.patch
rsync -a --exclude=/target/ --exclude=/.git/ --exclude=/devlocal/ "$base/" "$stage/apxinf-unified/"
for p in tts/fixed_prompt.patch tts/predictor_kv4.patch tts/extra/codec_tail.patch tts/extra/onset.patch "$bundle/native.patch"; do
    patch -p1 --batch --forward --fuzz=0 -d "$stage" < "$p"
done
(cd "$stage" && sha256sum -c "$bundle/patched.sha256")
rsync -rlpc --delete "$stage/apxinf-unified/" "$source_tree/"
(cd "$work/build" && grep '  apxinf-unified/' "$bundle/patched.sha256" | sha256sum -c -)
export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"
export CUDA_HOME=/usr/local/cuda CUDA_PATH=/usr/local/cuda
export APXINF_CUDA_ARCH=sm_87 APXINF_CUDA_ARCH_CUTLASS=sm_87
unset APXINF_CUDNN_ROOT APXINF_CUDNN_INCLUDE_DIR APXINF_KERNEL_BUILD_ID
export LD_LIBRARY_PATH="/usr/local/cuda/targets/aarch64-linux/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export CARGO_HOME="$HOME/.cargo" CARGO_NET_OFFLINE=true
export CARGO_TARGET_DIR="$work/build/target"
unset CARGO_BUILD_BUILD_DIR CARGO_BUILD_TARGET_DIR
export CARGO_BUILD_JOBS=2 APXINF_NVCC_PARALLELISM=2
export MALLOC_MMAP_THRESHOLD_=131072 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_ARENA_MAX=2
[[ -x $CUDA_HOME/bin/nvcc && -d $CARGO_HOME/registry && $(realpath -m "$CARGO_TARGET_DIR") == "$CARGO_TARGET_DIR" ]]
(cd "$source_tree" && cargo build --release --offline --locked -p apxinf-py --features cuda,extension-module) 2>&1 | tee "$run/build.log"
readonly lib=$run/lib
mkdir "$lib"
install -m 755 "$CARGO_TARGET_DIR/release/libapxinf_py.so" "$lib/apxinf_py.so"
readelf -h -d "$lib/apxinf_py.so" > "$run/elf.txt"
grep -q AArch64 "$run/elf.txt"
grep -q libcudnn "$run/elf.txt"
for token in APXINF_TTS_ZH_ONSET APXINF_TTS_PACK_FIXED_ROWS APXINF_TTS_CODEC_TAIL_FRAMES APXINF_TTS_CODEC_READ_SLICE APXINF_TTS_BF16_PERSIST_KV4 supports_onset_retry_v1 onset_retry_v1; do
    grep -aFq "$token" "$lib/apxinf_py.so"
done
sha256sum -c "$run/sources.sha256"
sha256sum -c "$bundle/inputs.sha256"
(cd "$bundle" && sha256sum -c payload.sha256)
cat > "$run/off.env" <<EOF
export QWEN3_TTS_LIB_DIR=$lib
export TTS_ONSET_FALLBACK_V1=0
export APXINF_TTS_ZH_ONSET=0
export QWEN3_TTS_REUSE_PCM=0
export APXINF_TTS_CODEC_TAIL_FRAMES=0
export APXINF_TTS_CODEC_READ_SLICE=0
export APXINF_TTS_PACK_FIXED_ROWS=0
export APXINF_TTS_BF16_PERSIST_KV4=0
EOF
sha256sum "$lib/apxinf_py.so" > "$run/outputs.sha256"
cp "$run/"{elf.txt,sources.sha256,outputs.sha256,off.env} "$RUN_DIR/"
echo "FALLBACK_LIB=$lib"
