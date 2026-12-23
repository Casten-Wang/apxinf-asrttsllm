#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_URL="https://github.com/Casten-Wang/apxinf-asrttsllm"
RELEASE_TAG="${APXINF_V4_TAG:-v4.0}"
RUNTIME_DIR="${RUNTIME_DIR:-$SCRIPT_DIR/runtime}"
SRC_DIR="${SRC_DIR:-$SCRIPT_DIR/src}"
BINS_ASSET="apxinf-v4.0-orin-nx-jp6-sm87-bins.tar.gz"
SRCS_ASSET="apxinf-v4.0-sota-rust-sources.tar.gz"
FROM_TARBALL=""
WITH_SOURCES=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --from-tarball)
      FROM_TARBALL="${2:-}"
      shift 2
      ;;
    --with-sources)
      WITH_SOURCES=1
      shift
      ;;
    --runtime-dir)
      RUNTIME_DIR="${2:-}"
      shift 2
      ;;
    --tag)
      RELEASE_TAG="${2:-}"
      shift 2
      ;;
    -h|--help)
      cat <<EOF
用法: $0 [选项]
  --from-tarball <path>  使用本地离线包 $BINS_ASSET（跳过联网下载）
  --with-sources         同时下载/解压 Rust+CUDA 源码包 $SRCS_ASSET 到 src/
  --runtime-dir <dir>    指定解压目标目录（默认 deploy/orin-nx-v4/runtime）
  --tag <tag>            GitHub Release 标签（默认 v4.0）
EOF
      exit 0
      ;;
    *)
      echo "未知参数: $1" >&2
      exit 2
      ;;
  esac
done

download_file() {
  local url="$1" dst="$2"
  echo "[download] $url -> $dst"
  if command -v curl >/dev/null 2>&1; then
    curl -fL --retry 3 --retry-delay 2 -o "$dst" "$url"
  elif command -v wget >/dev/null 2>&1; then
    wget -O "$dst" "$url"
  else
    echo "ERROR: 需要 curl 或 wget 来下载 Release 资产" >&2
    exit 1
  fi
}

TMP_DIR=""
cleanup() {
  if [[ -n "$TMP_DIR" && -d "$TMP_DIR" ]]; then
    rm -rf "$TMP_DIR"
  fi
}
trap cleanup EXIT

if [[ -n "$FROM_TARBALL" ]]; then
  if [[ ! -f "$FROM_TARBALL" ]]; then
    echo "ERROR: 找不到离线包: $FROM_TARBALL" >&2
    exit 1
  fi
  TARBALL="$FROM_TARBALL"
else
  TMP_DIR="$(mktemp -d)"
  TARBALL="$TMP_DIR/$BINS_ASSET"
  download_file "$REPO_URL/releases/download/$RELEASE_TAG/$BINS_ASSET" "$TARBALL"
fi

echo "[unpack] $TARBALL -> $RUNTIME_DIR"
rm -rf "$RUNTIME_DIR"
mkdir -p "$RUNTIME_DIR"
tar -xzf "$TARBALL" -C "$RUNTIME_DIR"

if [[ -f "$RUNTIME_DIR/SHA256SUMS" ]]; then
  echo "[verify] 校验 SHA256SUMS ..."
  (cd "$RUNTIME_DIR" && sha256sum -c SHA256SUMS)
else
  echo "WARNING: 未找到 $RUNTIME_DIR/SHA256SUMS" >&2
fi

if [[ "$WITH_SOURCES" -eq 1 ]]; then
  if [[ -z "$TMP_DIR" ]]; then
    TMP_DIR="$(mktemp -d)"
  fi
  SRC_TARBALL="$TMP_DIR/$SRCS_ASSET"
  download_file "$REPO_URL/releases/download/$RELEASE_TAG/$SRCS_ASSET" "$SRC_TARBALL"
  echo "[unpack] $SRC_TARBALL -> $SRC_DIR"
  rm -rf "$SRC_DIR"
  mkdir -p "$SRC_DIR"
  tar -xzf "$SRC_TARBALL" -C "$SRC_DIR"
  if [[ -f "$SRC_DIR/SHA256SUMS" ]]; then
    echo "[verify] 校验源码包 SHA256SUMS ..."
    (cd "$SRC_DIR" && sha256sum -c SHA256SUMS)
  fi
fi

echo "[ok] ApxInf v4.0 Orin NX 运行时已就绪: $RUNTIME_DIR"
