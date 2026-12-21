#!/usr/bin/env bash
# NX only. Run inside one existing nx_locked.sh job. Never starts a worker.
#   ~/apxopt/scripts/nx_locked.sh 'bash /path/to/tts/build_isolated.sh'
#   --worker-only  stage Python only, use the unchanged base extension
#   --prepare      verify and stage all patches, no Cargo invocation
#   --prompt-only  build with the Rust patch only (and stage Python)
# Default builds both native patches. Runtime switches remain off.
set -euo pipefail
mode=${1:---all}
case "$mode" in --all|--worker-only|--prepare|--prompt-only) ;; *) echo "invalid mode $mode" >&2; exit 2 ;; esac
[[ $# -le 1 && $(uname -m) == aarch64 ]] || { echo 'expected NX aarch64 and at most one mode' >&2; exit 2; }
readonly bundle=$(cd -- "$(dirname -- "$0")" && pwd -P)
readonly root=/home/wwxq/apxopt
readonly base=$root/src/tts/apxinf-unified
readonly worker=$root/nx_stack/app/workers/qwen3_tts_server.py
readonly work=$root/results/nx_eval_953de4/builds/tts
readonly source_tree=$work/build/apxinf-unified
readonly original=$root/libs/tts/apxinf_py.so
[[ -f $worker && -f $original && -f $base/Cargo.lock ]]
mkdir -p "$work/runs"
# The scratch tree below belongs exclusively to this script. No symlink redirects.
[[ $(realpath "$work") == "$work" && $(realpath "$work/runs") == "$work/runs" ]]
exec 9>"$work/build.lock"
flock -n 9 || { echo 'another isolated TTS build is active' >&2; exit 1; }
run=$(mktemp -d "$work/runs/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXXXX")
echo "RUN=$run"
mkdir "$run/workers"
cp "$worker" "$run/workers/"
patch -p1 --batch --fuzz=0 -d "$run" < "$bundle/worker_pcm.patch"
cp "$bundle/tts_probe.py" "$run/"
sha256sum "$worker" "$base/Cargo.lock" "$original" "$bundle/worker_pcm.patch" > "$run/sources.sha256"
lib=$root/libs/tts
if [[ $mode != --worker-only ]]; then
    df -h "$work"
    [[ $(realpath -m "$source_tree") == "$source_tree" ]]
    stage=$(mktemp -d "$work/stage-XXXXXXXX")
    trap 'rm -rf -- "$stage"' EXIT
    mkdir -p "$stage/apxinf-unified" "$source_tree"
    rsync -a --exclude=/target/ --exclude=/.git/ --exclude=/devlocal/ "$base/" "$stage/apxinf-unified/"
    patches=(fixed_prompt.patch)
    if [[ $mode != --prompt-only ]]; then patches+=(predictor_kv4.patch); fi
    patches+=(extra/codec_tail.patch extra/onset.patch)
    for name in "${patches[@]}"; do
        patch -p1 --batch --fuzz=0 -d "$stage" < "$bundle/$name"
        sha256sum "$bundle/$name" >> "$run/sources.sha256"
    done
    # Stable source and output paths keep NVCC command signatures valid. Copy only
    # changed inputs and give them fresh mtimes. Never change cache stamps or link
    # production objects into this tree. Cargo's registry is already on the NX.
    rsync -rlpc --delete "$stage/apxinf-unified/" "$source_tree/"
    if [[ $mode == --prepare ]]; then echo "PATCHED_SOURCE=$source_tree"; exit 0; fi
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
    cd "$source_tree"
    cargo build --release --offline --locked -p apxinf-py --features cuda,extension-module 2>&1 | tee "$run/build.log"
    lib=$run/lib
    mkdir "$lib"
    install -m 755 "$CARGO_TARGET_DIR/release/libapxinf_py.so" "$lib/apxinf_py.so"
    grep -aFq 'APXINF_TTS_ZH_ONSET' "$lib/apxinf_py.so"
    readelf -h -d "$lib/apxinf_py.so" > "$run/elf.txt"
    grep -q 'AArch64' "$run/elf.txt"
    grep -q 'libcudnn' "$run/elf.txt"
    grep -aFq 'APXINF_TTS_PACK_FIXED_ROWS' "$lib/apxinf_py.so"
    grep -aFq 'APXINF_TTS_CODEC_TAIL_FRAMES' "$lib/apxinf_py.so"
    grep -aFq 'APXINF_TTS_CODEC_READ_SLICE' "$lib/apxinf_py.so"
    if [[ $mode == --all ]]; then grep -aFq 'APXINF_TTS_BF16_PERSIST_KV4' "$lib/apxinf_py.so"; fi
fi
sha256sum -c "$run/sources.sha256"
sha256sum "$lib/apxinf_py.so" "$run/workers/qwen3_tts_server.py" "$run/tts_probe.py" > "$run/outputs.sha256"
# Source after the desired model configuration. Override only for an explicit A/B.
cat > "$run/off.env" <<EOF
export QWEN3_TTS_LIB_DIR=$lib
export QWEN3_TTS_REUSE_PCM=0
export APXINF_TTS_CODEC_TAIL_FRAMES=0
export APXINF_TTS_CODEC_READ_SLICE=0
export APXINF_TTS_PACK_FIXED_ROWS=0
export APXINF_TTS_BF16_PERSIST_KV4=0
EOF
echo "WORKER=$run/workers/qwen3_tts_server.py"
echo "QWEN3_TTS_LIB_DIR=$lib"
echo "OFF_ENV=$run/off.env"
