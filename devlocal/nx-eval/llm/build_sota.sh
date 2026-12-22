#!/usr/bin/env bash
set -euo pipefail

# Isolated Round 4 SOTA LLM build (zero 4-bit quantization):
# Uses the safe backup-and-restore trap pattern on builds/kv/src + warm target
# (compiles only gemv.cu, gemv.cpp, and the 3 Rust crates in ~60-90s instead of
# rebuilding all 110 FlashAttention-2 CUDA kernels). Restores builds/kv/src and
# builds/kv/target/release/apxinf-llm-server bit-for-bit on exit, while saving
# builds/llm_sota/apxinf-llm-server + builds/llm_sota/llm_sota.patch.
#
# Adds:
#   1. Exact W8A16 NK streaming GEMV kernel (ported verbatim from TTS gemv.cu)
#      using unquantized BF16->FP32 activations and per-output-row FP32 scales.
#   2. Opt-in APXINF_MINICPM5_LM_HEAD_INT8=w8a16|w8a8 (default OFF):
#      quantizes HF lm_head.weight [130560, 2048] directly in native row-major
#      [N, K] layout (per-vocab-row symmetric INT8, 255.0 MiB + 0.5 MiB F32)
#      and frees the 510.0 MiB BF16 output_weight (-254.5 MiB net RAM).
ROOT=/home/wwxq/apxopt/results/nx_eval_953de4
SRC=$ROOT/builds/kv/src
TGT=$ROOT/builds/kv/target
OUT=$ROOT/builds/llm_sota
BK=/tmp/llm_sota_backup_$$

if [[ $(uname -m) != aarch64 ]]; then
  echo "Expected NX aarch64" >&2
  exit 2
fi

FILES=(
  "apxinf-unified/crates/apxinf-cuda-new/native/kernels/custom/gemv.h"
  "apxinf-unified/crates/apxinf-cuda-new/native/kernels/custom/gemv.cu"
  "apxinf-unified/crates/apxinf-cuda-new/native/include/apxinf_cuda/gemm.h"
  "apxinf-unified/crates/apxinf-cuda-new/native/adapters/gemm/gemv.cpp"
  "apxinf-unified/crates/apxinf-cuda-new/src/ffi/abi/gemm.rs"
  "apxinf-unified/crates/apxinf-cuda-new/src/ops/gemm/gemv.rs"
  "apxinf-unified/crates/apxinf-cuda-new/src/ops/gemm/mod.rs"
  "apxinf-unified/crates/apxinf-cuda-new/src/ops/mod.rs"
  "apxinf-unified/crates/apxinf-model/src/cuda_minicpm5/int8.rs"
  "apxinf-unified/crates/apxinf-model/src/cuda_minicpm5/weights.rs"
  "apxinf-unified/crates/apxinf-model/src/cuda_minicpm5/model.rs"
  "apxinf-unified/crates/apxinf-model/src/cuda_minicpm5/decode_graph.rs"
  "apxinf-unified/crates/apxinf-model/src/cuda_minicpm5/prefill.rs"
)

mkdir -p "$OUT" "$BK"
for f in "${FILES[@]}"; do
  mkdir -p "$BK/$(dirname "$f")"
  cp -a "$SRC/$f" "$BK/$f"
done
if [[ -f "$TGT/release/apxinf-llm-server" ]]; then
  mkdir -p "$BK/bin"
  cp -a "$TGT/release/apxinf-llm-server" "$BK/bin/apxinf-llm-server"
fi

restore() {
  for f in "${FILES[@]}"; do
    if [[ -f "$BK/$f" ]]; then
      cp "$BK/$f" "$SRC/$f"
      touch "$SRC/$f"
    fi
  done
  if [[ -f "$BK/bin/apxinf-llm-server" ]]; then
    cp -a "$BK/bin/apxinf-llm-server" "$TGT/release/apxinf-llm-server"
  fi
  rm -rf "$BK"
}
trap restore EXIT

python3 - "$SRC" <<'PY'
from pathlib import Path
import sys

src = Path(sys.argv[1])
cuda_root = src / "apxinf-unified/crates/apxinf-cuda-new"
model_root = src / "apxinf-unified/crates/apxinf-model/src/cuda_minicpm5"

# 1. native/kernels/custom/gemv.h
p = cuda_root / "native/kernels/custom/gemv.h"
s = p.read_text(encoding="utf-8")
old = "int i8_row_channel_gemv(const void* weight, const void* weight_scale,"
new = """int i8_w8a16_gemv(const void* weight, const void* weight_scale,
                   const void* activation, void* output, int n, int k,
                   float alpha, cudaStream_t stream);
int i8_row_channel_gemv(const void* weight, const void* weight_scale,"""
assert old in s, "gemv.h anchor missing"
p.write_text(s.replace(old, new, 1), encoding="utf-8")

# 2. native/kernels/custom/gemv.cu
p = cuda_root / "native/kernels/custom/gemv.cu"
s = p.read_text(encoding="utf-8")
old = "}  // namespace apxinf::cuda_new::gemm"
new = """
// Per-output-row W8A16 streaming GEMV for physical NK [N, K] INT8 weights.
// Activations remain unquantized BF16 -> FP32 in shared memory; zero host
// alloc/sync so safe inside CUDA Graph capture.
template <int WARPS>
__device__ __forceinline__ void w8a16_activation_prelude(
    const __nv_bfloat16* __restrict__ activation, int k, float* shared_a) {
  constexpr int kThreads = WARPS * 32;
  for (int col = threadIdx.x; col < k; col += kThreads) {
    shared_a[col] = __bfloat162float(activation[col]);
  }
  __syncthreads();
}

__device__ __forceinline__ float w8a16_s8(int word, int shift) {
  return static_cast<float>(static_cast<int8_t>((word >> shift) & 0xff));
}

__device__ __forceinline__ float w8a16_dot16(int4 w, const float* a) {
  float acc = 0.0f;
  acc = fmaf(w8a16_s8(w.x, 0), a[0], acc);
  acc = fmaf(w8a16_s8(w.x, 8), a[1], acc);
  acc = fmaf(w8a16_s8(w.x, 16), a[2], acc);
  acc = fmaf(w8a16_s8(w.x, 24), a[3], acc);
  acc = fmaf(w8a16_s8(w.y, 0), a[4], acc);
  acc = fmaf(w8a16_s8(w.y, 8), a[5], acc);
  acc = fmaf(w8a16_s8(w.y, 16), a[6], acc);
  acc = fmaf(w8a16_s8(w.y, 24), a[7], acc);
  acc = fmaf(w8a16_s8(w.z, 0), a[8], acc);
  acc = fmaf(w8a16_s8(w.z, 8), a[9], acc);
  acc = fmaf(w8a16_s8(w.z, 16), a[10], acc);
  acc = fmaf(w8a16_s8(w.z, 24), a[11], acc);
  acc = fmaf(w8a16_s8(w.w, 0), a[12], acc);
  acc = fmaf(w8a16_s8(w.w, 8), a[13], acc);
  acc = fmaf(w8a16_s8(w.w, 16), a[14], acc);
  acc = fmaf(w8a16_s8(w.w, 24), a[15], acc);
  return acc;
}

__device__ __forceinline__ float w8a16_warp_reduce(float value) {
#pragma unroll
  for (int offset = 16; offset > 0; offset >>= 1) {
    value += __shfl_down_sync(0xffffffffu, value, offset);
  }
  return value;
}

__device__ __forceinline__ float w8a16_row_dot(
    const int8_t* __restrict__ weight_row,
    const float* __restrict__ shared_a, int k_vectors, int lane) {
  const int4* weight_vectors = reinterpret_cast<const int4*>(weight_row);
  float acc = 0.0f;
  for (int index = lane; index < k_vectors; index += 32) {
    const int4 w = weight_vectors[index];
    acc += w8a16_dot16(w, shared_a + index * 16);
  }
  return acc;
}

template <int WARPS>
__global__ void i8_w8a16_gemv_nk_kernel(
    const int8_t* __restrict__ weight, const float* __restrict__ weight_scale,
    const __nv_bfloat16* __restrict__ activation,
    __nv_bfloat16* __restrict__ output, int n, int k, float alpha) {
  extern __shared__ float shared_a[];
  w8a16_activation_prelude<WARPS>(activation, k, shared_a);
  const int lane = threadIdx.x & 31;
  const int warp = threadIdx.x >> 5;
  const int k_vectors = k / 16;
  for (int row = blockIdx.x * WARPS + warp; row < n;
       row += gridDim.x * WARPS) {
    float acc =
        w8a16_row_dot(weight + static_cast<long long>(row) * k, shared_a,
                      k_vectors, lane);
    acc = w8a16_warp_reduce(acc);
    if (lane == 0) {
      output[row] = __float2bfloat16_rn(acc * weight_scale[row] * alpha);
    }
  }
}

int i8_w8a16_gemv(const void* weight, const void* weight_scale,
                  const void* activation, void* output, int n, int k,
                  float alpha, cudaStream_t stream) {
  if (n <= 0 || k <= 0) return -1;
  if ((reinterpret_cast<uintptr_t>(weight) % 16) != 0 ||
      (reinterpret_cast<uintptr_t>(weight_scale) % 4) != 0 ||
      (reinterpret_cast<uintptr_t>(activation) % 2) != 0 ||
      (reinterpret_cast<uintptr_t>(output) % 2) != 0)
    return -4;
  if (k % 16 != 0) return -2;
  const size_t smem = static_cast<size_t>(k) * sizeof(float);
  if (smem > 48 * 1024) return -2;
  constexpr int kWarps = 8;
  int blocks = (n + kWarps - 1) / kWarps;
  if (blocks > 256) blocks = 256;
  if (blocks < 1) blocks = 1;
  i8_w8a16_gemv_nk_kernel<kWarps><<<blocks, kWarps * 32, smem, stream>>>(
      static_cast<const int8_t*>(weight),
      static_cast<const float*>(weight_scale),
      static_cast<const __nv_bfloat16*>(activation),
      static_cast<__nv_bfloat16*>(output), n, k, alpha);
  return cudaGetLastError() == cudaSuccess ? 0 : -3;
}

}  // namespace apxinf::cuda_new::gemm"""
assert old in s, "gemv.cu namespace close anchor missing"
p.write_text(s.replace(old, new, 1), encoding="utf-8")

# 3. native/include/apxinf_cuda/gemm.h
p = cuda_root / "native/include/apxinf_cuda/gemm.h"
s = p.read_text(encoding="utf-8")
old = "apxinf_status_t apxinf_gemm_i8_row_channel_gemv("
new = """apxinf_status_t apxinf_gemm_i8_w8a16_gemv(
    const void* weight, const void* weight_scale, const void* activation,
    void* output, int64_t n, int64_t k, float alpha,
    apxinf_cuda_stream_t stream);
apxinf_status_t apxinf_gemm_i8_row_channel_gemv("""
assert old in s, "include gemm.h anchor missing"
p.write_text(s.replace(old, new, 1), encoding="utf-8")

# 4. native/adapters/gemm/gemv.cpp
p = cuda_root / "native/adapters/gemm/gemv.cpp"
s = p.read_text(encoding="utf-8")
old = 'extern "C" apxinf_status_t apxinf_gemm_i8_row_channel_gemv('
new = """extern "C" apxinf_status_t apxinf_gemm_i8_w8a16_gemv(
    const void* weight, const void* weight_scale, const void* activation,
    void* output, int64_t n, int64_t k, float alpha,
    apxinf_cuda_stream_t stream) {
  return abi_boundary([&] {
    if (weight == nullptr || weight_scale == nullptr || activation == nullptr ||
        output == nullptr || !extent(n) || !extent(k))
      throw Failure(APXINF_STATUS_INVALID_ARGUMENT,
                    "invalid W8A16 GEMV arguments");
    check(apxinf::cuda_new::gemm::i8_w8a16_gemv(
              weight, weight_scale, activation, output, static_cast<int>(n),
              static_cast<int>(k), alpha, static_cast<cudaStream_t>(stream)),
          "W8A16 GEMV");
  });
}

extern "C" apxinf_status_t apxinf_gemm_i8_row_channel_gemv("""
assert old in s, "gemv.cpp anchor missing"
p.write_text(s.replace(old, new, 1), encoding="utf-8")

# 5. src/ffi/abi/gemm.rs
p = cuda_root / "src/ffi/abi/gemm.rs"
s = p.read_text(encoding="utf-8")
old = "    pub(crate) fn apxinf_gemm_i8_row_channel_gemv("
new = """    pub(crate) fn apxinf_gemm_i8_w8a16_gemv(
        weight: *const c_void,
        weight_scale: *const c_void,
        activation: *const c_void,
        output: *mut c_void,
        n: i64,
        k: i64,
        alpha: f32,
        stream: CudaStream,
    ) -> i32;
    pub(crate) fn apxinf_gemm_i8_row_channel_gemv("""
assert old in s, "abi/gemm.rs anchor missing"
p.write_text(s.replace(old, new, 1), encoding="utf-8")

# 6. src/ops/gemm/gemv.rs
p = cuda_root / "src/ops/gemm/gemv.rs"
s = p.read_text(encoding="utf-8")
addition = """
/// Single-row INT8 W8A16 projection in physical NK `[N, K]` layout with
/// per-output-row FP32 scales and unquantized BF16 activations (FP32 accum).
pub fn gemv_i8_w8a16(
    ctx: &CudaContext,
    weight: &Tensor,
    weight_scale: &Tensor,
    activation: &Tensor,
    output: &Tensor,
    alpha: f32,
) -> Result<()> {
    let weight_dims = weight.shape().dims().to_vec();
    if weight_dims.len() != 2 || weight_dims.contains(&0) {
        return Err(invalid("W8A16 GEMV weight must be [K, N]"));
    }
    let (k, n) = (weight_dims[0], weight_dims[1]);
    let flat = |tensor: &Tensor,
                dtype: DType,
                elements: usize,
                what: &str|
     -> Result<CudaBuffer> {
        if tensor.device() != Device::Cuda(ctx.device_id()) || tensor.dtype() != dtype {
            return Err(invalid(format!(
                "W8A16 GEMV {what} must be {dtype} on CUDA{}",
                ctx.device_id()
            )));
        }
        let count = tensor.shape().dims().iter().product::<usize>();
        if count != elements {
            return Err(invalid(format!(
                "W8A16 GEMV {what} must hold {elements} elements, got {count}"
            )));
        }
        let required = elements
            .checked_mul(dtype.size_in_bytes())
            .ok_or_else(|| invalid("W8A16 GEMV byte size overflow"))?;
        let buffer = CudaBuffer::from_tensor(tensor).map_err(Error::Cuda)?;
        if buffer.len() < required {
            return Err(invalid("W8A16 GEMV storage is too small"));
        }
        Ok(buffer)
    };
    let weight_buffer = flat(weight, DType::I8, k * n, "weight")?;
    let scale_buffer = flat(weight_scale, DType::F32, n, "weight scale")?;
    let activation_buffer = flat(activation, DType::BF16, k, "activation")?;
    let output_buffer = flat(output, DType::BF16, n, "output")?;
    unsafe {
        status::check(abi::apxinf_gemm_i8_w8a16_gemv(
            weight_buffer.ptr(),
            scale_buffer.ptr(),
            activation_buffer.ptr(),
            output_buffer.ptr(),
            n as i64,
            k as i64,
            alpha,
            ctx.stream().handle(),
        ))
    }
}
"""
p.write_text(s + addition, encoding="utf-8")

# 7. src/ops/gemm/mod.rs & src/ops/mod.rs
p = cuda_root / "src/ops/gemm/mod.rs"
s = p.read_text(encoding="utf-8")
old = "gemv_i8_row_channel,"
new = "gemv_i8_row_channel, gemv_i8_w8a16,"
assert old in s, "ops/gemm/mod.rs anchor missing"
p.write_text(s.replace(old, new, 1), encoding="utf-8")

p = cuda_root / "src/ops/mod.rs"
s = p.read_text(encoding="utf-8")
old = "gemv_i8_row_channel,"
new = "gemv_i8_row_channel, gemv_i8_w8a16,"
assert old in s, "ops/mod.rs anchor missing"
p.write_text(s.replace(old, new, 1), encoding="utf-8")

# 8. cuda_minicpm5/int8.rs: add LmHeadInt8Mode + lm_head_int8_mode()
p = model_root / "int8.rs"
s = p.read_text(encoding="utf-8")
addition = """
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LmHeadInt8Mode {
    W8A16,
    W8A8,
}

/// Opt-in INT8 lm_head (`APXINF_MINICPM5_LM_HEAD_INT8=w8a16|w8a8`), default OFF.
/// Quantizes each vocab row `[hidden]` independently with symmetric per-row FP32
/// scale in native NK `[vocab, hidden]` layout (zero 4-bit, zero transpose).
pub(super) fn lm_head_int8_mode() -> Option<LmHeadInt8Mode> {
    use std::sync::OnceLock;
    static MODE: OnceLock<Option<LmHeadInt8Mode>> = OnceLock::new();
    *MODE.get_or_init(|| match std::env::var("APXINF_MINICPM5_LM_HEAD_INT8") {
        Ok(raw) => {
            let v = raw.trim().to_ascii_lowercase();
            match v.as_str() {
                "w8a16" | "1" | "true" | "on" => Some(LmHeadInt8Mode::W8A16),
                "w8a8" => Some(LmHeadInt8Mode::W8A8),
                "" | "0" | "false" | "off" => None,
                other => {
                    eprintln!(
                        "[apxinf] ignoring unknown APXINF_MINICPM5_LM_HEAD_INT8={other:?} (use w8a16|w8a8|0)"
                    );
                    None
                }
            }
        }
        Err(_) => None,
    })
}
"""
p.write_text(s + addition, encoding="utf-8")

# 9. cuda_minicpm5/weights.rs
p = model_root / "weights.rs"
s = p.read_text(encoding="utf-8")
old = """pub struct Weights {
    pub token_embedding: Tensor,
    pub layers: Vec<LayerWeights>,
    pub output_norm_weight: Tensor,
    pub output_weight: Tensor,
}"""
new = """pub struct QuantizedLmHead {
    /// Logical `[hidden, vocab]` shape, physical `[vocab, hidden]` row-major INT8.
    pub q: Tensor,
    /// Per-vocab-row FP32 scales `[vocab]`.
    pub scale: Tensor,
    pub mode: super::int8::LmHeadInt8Mode,
}

pub struct Weights {
    pub token_embedding: Tensor,
    pub layers: Vec<LayerWeights>,
    pub output_norm_weight: Tensor,
    pub output_weight: Tensor,
    pub output_weight_i8: Option<QuantizedLmHead>,
}"""
assert old in s, "weights.rs struct anchor missing"
s = s.replace(old, new, 1)

old = """        let output_weight = take_matrix(&mut tensors, "lm_head.weight", vocab, hidden)?;
        // Embedding gather is row lookup on the checkpoint [vocab, hidden] table.
        let token_embedding =
            take_vector_2d(&mut tensors, "model.embed_tokens.weight", vocab, hidden)?;
        Ok(Weights {
            token_embedding,
            layers,
            output_norm_weight: take_vector(&mut tensors, "model.norm.weight", hidden)?,
            output_weight,
        })"""
new = """        let (output_weight, output_weight_i8) = if let Some(mode) = super::int8::lm_head_int8_mode() {
            let raw = tensors
                .remove("lm_head.weight")
                .ok_or_else(|| Error::Other("missing MiniCPM5 weight lm_head.weight".into()))?;
            if raw.dtype() != DType::BF16 || raw.shape().dims() != [vocab, hidden] {
                return Err(Error::Other(format!(
                    "MiniCPM5 weight lm_head.weight: expected BF16 [{vocab}, {hidden}], got {} {:?}",
                    raw.dtype(),
                    raw.shape().dims()
                )));
            }
            let vals = raw.as_bf16()?;
            let mut q = vec![0i8; vocab * hidden];
            let mut scales = vec![0f32; vocab];
            for v in 0..vocab {
                let row = &vals[v * hidden..(v + 1) * hidden];
                let mut absmax = 0.0f32;
                for &x in row {
                    let ax = x.to_f32().abs();
                    if ax > absmax {
                        absmax = ax;
                    }
                }
                let scale = if absmax > 0.0 { absmax / 127.0 } else { 1.0 };
                let inv = 1.0 / scale;
                scales[v] = scale;
                let dst = &mut q[v * hidden..(v + 1) * hidden];
                for k in 0..hidden {
                    let r = (row[k].to_f32() * inv).round();
                    dst[k] = r.clamp(-127.0, 127.0) as i8;
                }
            }
            let q_t = Tensor::from_i8(apxinf_core::Shape::new(vec![hidden, vocab]), &q)?;
            let s_t = Tensor::from_f32(apxinf_core::Shape::new(vec![vocab]), &scales)?;
            drop(raw);
            let dummy = Tensor::from_bf16(vec![1], &[half::bf16::from_f32(0.0)])?;
            (dummy, Some(QuantizedLmHead { q: q_t, scale: s_t, mode }))
        } else {
            (take_matrix(&mut tensors, "lm_head.weight", vocab, hidden)?, None)
        };
        // Embedding gather is row lookup on the checkpoint [vocab, hidden] table.
        let token_embedding =
            take_vector_2d(&mut tensors, "model.embed_tokens.weight", vocab, hidden)?;
        Ok(Weights {
            token_embedding,
            layers,
            output_norm_weight: take_vector(&mut tensors, "model.norm.weight", hidden)?,
            output_weight,
            output_weight_i8,
        })"""
assert old in s, "weights.rs load anchor missing"
s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")

# 10. cuda_minicpm5/model.rs
p = model_root / "model.rs"
s = p.read_text(encoding="utf-8")
old = "use super::weights::{LayerWeights, Weights};"
new = "use super::weights::{LayerWeights, QuantizedLmHead, Weights};"
assert old in s, "model.rs import anchor missing"
s = s.replace(old, new, 1)

old = """            output_norm_weight: &weights.output_norm_weight,
            output_weight: &weights.output_weight,
        }"""
new = """            output_norm_weight: &weights.output_norm_weight,
            output_weight: &weights.output_weight,
            output_weight_i8: weights.output_weight_i8.as_ref(),
        }"""
assert old in s, "model.rs graph_weights anchor missing"
s = s.replace(old, new, 1)

old = """        if let Some(int8) = int8.as_ref() {
            eprintln!(
                "[apxinf] MiniCPM5 W8A8: {} layers, {:.1} MiB of INT8 weights, {} canonical layouts",
                int8.layers().len(),
                int8.weight_bytes() as f64 / (1024.0 * 1024.0),
                int8.canonical_layout_count()
            );
        }"""
new = old + """
        if let Some(lm) = weights.output_weight_i8.as_ref() {
            let dims = lm.q.shape().dims();
            eprintln!(
                "[apxinf] MiniCPM5 lm_head INT8 ({:?}): {}x{}, {:.1} MiB INT8 + {:.2} MiB scales (BF16 510.0 MiB freed)",
                lm.mode,
                dims[1],
                dims[0],
                (dims[0] * dims[1]) as f64 / (1024.0 * 1024.0),
                (dims[1] * 4) as f64 / (1024.0 * 1024.0)
            );
        }"""
assert old in s, "model.rs log anchor missing"
s = s.replace(old, new, 1)

old = """    let Weights {
        token_embedding,
        layers,
        output_norm_weight,
        output_weight,
    } = weights;"""
new = """    let Weights {
        token_embedding,
        layers,
        output_norm_weight,
        output_weight,
        output_weight_i8,
    } = weights;"""
assert old in s, "model.rs transfer_weights destructure anchor missing"
s = s.replace(old, new, 1)

old = """    Ok(Weights {
        token_embedding: upload(token_embedding, backend)?,
        layers: device_layers,
        output_norm_weight: upload(output_norm_weight, backend)?,
        output_weight: upload(output_weight, backend)?,
    })"""
new = """    let device_lm_i8 = match output_weight_i8 {
        Some(lm) => Some(QuantizedLmHead {
            q: upload(lm.q, backend)?,
            scale: upload(lm.scale, backend)?,
            mode: lm.mode,
        }),
        None => None,
    };
    Ok(Weights {
        token_embedding: upload(token_embedding, backend)?,
        layers: device_layers,
        output_norm_weight: upload(output_norm_weight, backend)?,
        output_weight: upload(output_weight, backend)?,
        output_weight_i8: device_lm_i8,
    })"""
assert old in s, "model.rs transfer_weights return anchor missing"
s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")

# 11. cuda_minicpm5/decode_graph.rs
p = model_root / "decode_graph.rs"
s = p.read_text(encoding="utf-8")
old = """    pub output_norm_weight: &'a Tensor,
    pub output_weight: &'a Tensor,
}"""
new = """    pub output_norm_weight: &'a Tensor,
    pub output_weight: &'a Tensor,
    pub output_weight_i8: Option<&'a super::weights::QuantizedLmHead>,
}"""
assert old in s, "decode_graph.rs struct anchor missing"
s = s.replace(old, new, 1)

old = """    if lmhead_gemv_enabled() && is_bf16 {
        let act = no_view
            .as_tensor(Shape::new(vec![1, hidden]), dtype)
            .map_err(Error::Cuda)?;
        let logits = ws
            .logits
            .as_tensor(Shape::new(vec![1, vocab]), dtype)
            .map_err(Error::Cuda)?;
        ops::gemv_stream(ctx, weights.output_weight, &act, &logits, 1.0)?;
    } else {
        let ow_v = weight_view(weights.output_weight, device_id)?;
        ops::gemm::write(
            ctx, dtype, 1, vocab, hidden, 1.0, &no_view, &ow_v, 0.0, &ws.logits,
        )?;
    }"""
new = """    if let Some(lm) = weights.output_weight_i8 {
        if !is_bf16 {
            return Err(Error::Contract(
                "MiniCPM5 INT8 lm_head requires BF16 activations",
            ));
        }
        let act = no_view
            .as_tensor(Shape::new(vec![1, hidden]), dtype)
            .map_err(Error::Cuda)?;
        let logits = ws
            .logits
            .as_tensor(Shape::new(vec![1, vocab]), dtype)
            .map_err(Error::Cuda)?;
        match lm.mode {
            super::int8::LmHeadInt8Mode::W8A16 => {
                ops::gemv_i8_w8a16(ctx, &lm.q, &lm.scale, &act, &logits, 1.0)?;
            }
            super::int8::LmHeadInt8Mode::W8A8 => {
                ops::gemv_i8_row_channel(ctx, &lm.q, &lm.scale, &act, &logits, 1.0)?;
            }
        }
    } else if lmhead_gemv_enabled() && is_bf16 {
        let act = no_view
            .as_tensor(Shape::new(vec![1, hidden]), dtype)
            .map_err(Error::Cuda)?;
        let logits = ws
            .logits
            .as_tensor(Shape::new(vec![1, vocab]), dtype)
            .map_err(Error::Cuda)?;
        ops::gemv_stream(ctx, weights.output_weight, &act, &logits, 1.0)?;
    } else {
        let ow_v = weight_view(weights.output_weight, device_id)?;
        ops::gemm::write(
            ctx, dtype, 1, vocab, hidden, 1.0, &no_view, &ow_v, 0.0, &ws.logits,
        )?;
    }"""
assert old in s, "decode_graph.rs lm_head anchor missing"
s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")

# 12. cuda_minicpm5/prefill.rs
p = model_root / "prefill.rs"
s = p.read_text(encoding="utf-8")
old = """        let ow = weight_view(weights.output_weight, ctx.device_id())?;
        let head_timeline = profiler::timeline_active();
        if head_timeline {
            profiler::timeline_begin(ctx)?;
        }
        let out = if full {
            let logits = view(
                self.logits_full.as_ref().unwrap(),
                0,
                seq * vocab * elem,
            )?;
            ops::gemm::write(ctx, dtype, seq, vocab, hidden, 1.0, &norm, &ow, 0.0, &logits)?;
            if head_timeline {
                profiler::timeline_mark(ctx, "lm_head_gemm")?;
            }
            matrix(&logits, seq, vocab, dtype)
        } else {
            let last = view(&norm, (seq - 1) * hidden * elem, hidden * elem)?;
            let logits = self.logits.as_ref().unwrap();
            if lmhead_gemv_enabled() && dtype == DType::BF16 {
                let act = last
                    .as_tensor(Shape::new(vec![1, hidden]), dtype)
                    .map_err(Error::Cuda)?;
                let logits_t = logits
                    .as_tensor(Shape::new(vec![1, vocab]), dtype)
                    .map_err(Error::Cuda)?;
                ops::gemv_stream(ctx, weights.output_weight, &act, &logits_t, 1.0)?;
                if head_timeline {
                    profiler::timeline_mark(ctx, "lm_head_gemv")?;
                }
            } else {
                ops::gemm::write(ctx, dtype, 1, vocab, hidden, 1.0, &last, &ow, 0.0, logits)?;
                if head_timeline {
                    profiler::timeline_mark(ctx, "lm_head_gemm")?;
                }
            }
            logits
                .as_tensor(Shape::new(vec![1, vocab]), dtype)
                .map_err(Error::Cuda)
        };"""
new = """        let head_timeline = profiler::timeline_active();
        if head_timeline {
            profiler::timeline_begin(ctx)?;
        }
        let out = if full {
            let logits = view(
                self.logits_full.as_ref().unwrap(),
                0,
                seq * vocab * elem,
            )?;
            if let Some(lm) = weights.output_weight_i8 {
                if dtype != DType::BF16 {
                    return Err(Error::Contract(
                        "MiniCPM5 INT8 lm_head requires BF16 activations",
                    ));
                }
                for r in 0..seq {
                    let row_buf = view(&norm, r * hidden * elem, hidden * elem)?;
                    let out_buf = view(&logits, r * vocab * elem, vocab * elem)?;
                    let act = row_buf
                        .as_tensor(Shape::new(vec![1, hidden]), dtype)
                        .map_err(Error::Cuda)?;
                    let dst = out_buf
                        .as_tensor(Shape::new(vec![1, vocab]), dtype)
                        .map_err(Error::Cuda)?;
                    match lm.mode {
                        super::int8::LmHeadInt8Mode::W8A16 => {
                            ops::gemv_i8_w8a16(ctx, &lm.q, &lm.scale, &act, &dst, 1.0)?;
                        }
                        super::int8::LmHeadInt8Mode::W8A8 => {
                            ops::gemv_i8_row_channel(ctx, &lm.q, &lm.scale, &act, &dst, 1.0)?;
                        }
                    }
                }
            } else {
                let ow = weight_view(weights.output_weight, ctx.device_id())?;
                ops::gemm::write(ctx, dtype, seq, vocab, hidden, 1.0, &norm, &ow, 0.0, &logits)?;
            }
            if head_timeline {
                profiler::timeline_mark(ctx, "lm_head_gemm")?;
            }
            matrix(&logits, seq, vocab, dtype)
        } else {
            let last = view(&norm, (seq - 1) * hidden * elem, hidden * elem)?;
            let logits = self.logits.as_ref().unwrap();
            if let Some(lm) = weights.output_weight_i8 {
                if dtype != DType::BF16 {
                    return Err(Error::Contract(
                        "MiniCPM5 INT8 lm_head requires BF16 activations",
                    ));
                }
                let act = last
                    .as_tensor(Shape::new(vec![1, hidden]), dtype)
                    .map_err(Error::Cuda)?;
                let logits_t = logits
                    .as_tensor(Shape::new(vec![1, vocab]), dtype)
                    .map_err(Error::Cuda)?;
                match lm.mode {
                    super::int8::LmHeadInt8Mode::W8A16 => {
                        ops::gemv_i8_w8a16(ctx, &lm.q, &lm.scale, &act, &logits_t, 1.0)?;
                    }
                    super::int8::LmHeadInt8Mode::W8A8 => {
                        ops::gemv_i8_row_channel(ctx, &lm.q, &lm.scale, &act, &logits_t, 1.0)?;
                    }
                }
                if head_timeline {
                    profiler::timeline_mark(ctx, "lm_head_i8_gemv")?;
                }
            } else if lmhead_gemv_enabled() && dtype == DType::BF16 {
                let act = last
                    .as_tensor(Shape::new(vec![1, hidden]), dtype)
                    .map_err(Error::Cuda)?;
                let logits_t = logits
                    .as_tensor(Shape::new(vec![1, vocab]), dtype)
                    .map_err(Error::Cuda)?;
                ops::gemv_stream(ctx, weights.output_weight, &act, &logits_t, 1.0)?;
                if head_timeline {
                    profiler::timeline_mark(ctx, "lm_head_gemv")?;
                }
            } else {
                let ow = weight_view(weights.output_weight, ctx.device_id())?;
                ops::gemm::write(ctx, dtype, 1, vocab, hidden, 1.0, &last, &ow, 0.0, logits)?;
                if head_timeline {
                    profiler::timeline_mark(ctx, "lm_head_gemm")?;
                }
            }
            logits
                .as_tensor(Shape::new(vec![1, vocab]), dtype)
                .map_err(Error::Cuda)
        };"""
assert old in s, "prefill.rs lm_head anchor missing"
s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")

print("[llm_sota] all patches applied cleanly")
PY

: > "$OUT/llm_sota.patch"
for f in "${FILES[@]}"; do
  diff -u --label "a/$f" --label "b/$f" "$BK/$f" "$SRC/$f" >> "$OUT/llm_sota.patch" || true
done
wc -l "$OUT/llm_sota.patch"

export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"
export CARGO_TARGET_DIR="$TGT"
export APXINF_CUDA_ARCH=sm_87
export APXINF_NVCC_PARALLELISM=2
export CARGO_BUILD_JOBS=2
export CARGO_NET_OFFLINE=true

echo "=== [llm_sota] incremental cargo build start $(date -u) ==="
time cargo build --offline --locked --release --manifest-path "$SRC/llm-server/Cargo.toml"
BIN="$TGT/release/apxinf-llm-server"
test -s "$BIN"
install -m 755 "$BIN" "$OUT/apxinf-llm-server"
sha256sum "$OUT/apxinf-llm-server"
ls -lh "$OUT/apxinf-llm-server"
echo "=== [llm_sota] DONE $(date -u) ==="
