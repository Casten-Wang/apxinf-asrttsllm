#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
SRC_DIR="${SRC_DIR:-$SCRIPT_DIR/src}"
RUNTIME_DIR="${RUNTIME_DIR:-$SCRIPT_DIR/runtime}"
REPO_URL="https://github.com/Casten-Wang/apxinf-asrttsllm"
RELEASE_TAG="${APXINF_V4_TAG:-v4.0}"
SRCS_ASSET="apxinf-v4.0-sota-rust-sources.tar.gz"
SRC_TARBALL=""
OFFLINE=0
ONLY=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --src-tarball)
      SRC_TARBALL="${2:-}"
      shift 2
      ;;
    --src-dir)
      SRC_DIR="${2:-}"
      shift 2
      ;;
    --runtime-dir)
      RUNTIME_DIR="${2:-}"
      shift 2
      ;;
    --offline)
      OFFLINE=1
      shift
      ;;
    --only)
      ONLY="${2:-}"
      shift 2
      ;;
    --tag)
      RELEASE_TAG="${2:-}"
      shift 2
      ;;
    -h|--help)
      cat <<EOF
用法: $0 [选项]
  --src-tarball <path>   指定本地 $SRCS_ASSET
  --src-dir <dir>        已解压的源码目录（默认 deploy/orin-nx-v4/src）
  --runtime-dir <dir>    二进制安装目录（默认 deploy/orin-nx-v4/runtime）
  --offline              启用 cargo --offline 模式（需提前配置 Cargo 缓存）
  --only <asr|llm|tts>   仅编译单个引擎
EOF
      exit 0
      ;;
    *)
      echo "未知参数: $1" >&2
      exit 2
      ;;
  esac
done

if [[ "$(uname -m)" != "aarch64" ]]; then
  echo "ERROR: 目标架构需为 Jetson Orin NX aarch64 (当前: $(uname -m))" >&2
  exit 2
fi

if [[ ! -d "$SRC_DIR/asr_sota" || ! -d "$SRC_DIR/llm_sota" || ! -d "$SRC_DIR/tts_sota" ]]; then
  TMP_DIR="$(mktemp -d)"
  trap 'rm -rf "$TMP_DIR"' EXIT
  if [[ -n "$SRC_TARBALL" ]]; then
    TARBALL="$SRC_TARBALL"
  else
    TARBALL="$TMP_DIR/$SRCS_ASSET"
    echo "[download] $REPO_URL/releases/download/$RELEASE_TAG/$SRCS_ASSET"
    curl -fL --retry 3 --retry-delay 2 -o "$TARBALL" \
      "$REPO_URL/releases/download/$RELEASE_TAG/$SRCS_ASSET"
  fi
  echo "[unpack] $TARBALL -> $SRC_DIR"
  mkdir -p "$SRC_DIR"
  tar -xzf "$TARBALL" -C "$SRC_DIR"
fi

export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"
export CUDA_HOME="${CUDA_HOME:-/usr/local/cuda}"
export CUDA_PATH="${CUDA_PATH:-$CUDA_HOME}"
export APXINF_CUDA_ARCH=sm_87
export APXINF_CUDA_ARCH_CUTLASS=sm_87
unset APXINF_CUDNN_ROOT APXINF_CUDNN_INCLUDE_DIR APXINF_KERNEL_BUILD_ID || true
export LD_LIBRARY_PATH="$CUDA_HOME/targets/aarch64-linux/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export MALLOC_MMAP_THRESHOLD_=131072
export MALLOC_TRIM_THRESHOLD_=131072
export MALLOC_ARENA_MAX=2
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-2}"
export APXINF_NVCC_PARALLELISM="${APXINF_NVCC_PARALLELISM:-2}"

CARGO_FLAGS=(--release --locked)
if [[ "$OFFLINE" -eq 1 ]]; then
  export CARGO_NET_OFFLINE=true
  CARGO_FLAGS+=(--offline)
fi

build_asr() {
  echo "=== [1/3] 构建 ASR SOTA (cuda_qwen3_asr, sm_87) ==="
  (
    cd "$SRC_DIR/asr_sota"
    cargo build "${CARGO_FLAGS[@]}" -p apxinf-py --features cuda,extension-module,nx-asr-06b
  )
  local so="$SRC_DIR/asr_sota/target/release/libapxinf_py.so"
  test -s "$so"
  mkdir -p "$RUNTIME_DIR/asr_sota/lib"
  install -m 755 "$so" "$RUNTIME_DIR/asr_sota/lib/apxinf_py.so"
  sha256sum "$RUNTIME_DIR/asr_sota/lib/apxinf_py.so"
}

build_llm() {
  echo "=== [2/3] 构建 LLM SOTA (cuda_minicpm5, sm_87) ==="
  cargo build "${CARGO_FLAGS[@]}" --manifest-path "$SRC_DIR/llm_sota/llm-server/Cargo.toml"
  local bin="$SRC_DIR/llm_sota/llm-server/target/release/apxinf-llm-server"
  test -s "$bin"
  mkdir -p "$RUNTIME_DIR/llm_sota"
  install -m 755 "$bin" "$RUNTIME_DIR/llm_sota/apxinf-llm-server"
  sha256sum "$RUNTIME_DIR/llm_sota/apxinf-llm-server"
}

build_tts() {
  echo "=== [3/3] 构建 TTS SOTA (cuda_qwen3_tts, sm_87) ==="
  (
    cd "$SRC_DIR/tts_sota"
    cargo build "${CARGO_FLAGS[@]}" -p apxinf-py --features cuda,extension-module
  )
  local so="$SRC_DIR/tts_sota/target/release/libapxinf_py.so"
  test -s "$so"
  mkdir -p "$RUNTIME_DIR/tts_sota/lib"
  install -m 755 "$so" "$RUNTIME_DIR/tts_sota/lib/apxinf_py.so"
  sha256sum "$RUNTIME_DIR/tts_sota/lib/apxinf_py.so"
}

if [[ -z "$ONLY" || "$ONLY" == "asr" ]]; then
  build_asr
fi
if [[ -z "$ONLY" || "$ONLY" == "llm" ]]; then
  build_llm
fi
if [[ -z "$ONLY" || "$ONLY" == "tts" ]]; then
  build_tts
fi

if [[ ! -d "$RUNTIME_DIR/voicepack/vp_f02_clean_pad80" && -d "$REPO_ROOT/devlocal/nx-eval/tts/vp_f02_clean_pad80" ]]; then
  mkdir -p "$RUNTIME_DIR/voicepack"
  cp -a "$REPO_ROOT/devlocal/nx-eval/tts/vp_f02_clean_pad80" "$RUNTIME_DIR/voicepack/vp_f02_clean_pad80"
fi

echo "[ok] 编译并安装完成: $RUNTIME_DIR"
