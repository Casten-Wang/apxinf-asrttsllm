//! Tile-major BF16 copies of the code-predictor single-row projections.
//!
//! The row-major `[K, N]` weight makes each GEMV block read a narrow column
//! slice of every K row with a 2*N-byte stride. Repacking once at model load
//! into `[block][K][32*V]` lets every block stream one contiguous slab while
//! keeping the exact same per-warp K order, U-way accumulation, and shared
//! memory warp-order reduction, so the output bits are identical to the
//! row-major kernel.
//!
//! Keyed by the device address of the original `[K, N]` tensor (same pattern
//! as `w8.rs`), because projection call sites only see the tensor.

use std::collections::HashMap;
use std::sync::{Mutex, OnceLock};

use apxinf_core::{Result, Shape, Storage, Tensor};
use apxinf_cuda_new::{transfers, CudaContext as Context};
use half::bf16;

fn enabled() -> bool {
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        // Measured negative result on the 27-frame predictor: enabling the
        // tile-major copies disables the fused QKV/SwiGLU predictors (+210
        // graph nodes, 965 vs 755), grows HWM by 210 MB, and is ~2.3 ms/request
        // slower even with fusion off. Keep the copy/register path available
        // for A/B only; default remains the row-major path.
        super::int8_ckpt::env_flag_opt("APXINF_QWEN3TTS_GEMV_TILED").unwrap_or(false)
    })
}

/// Predictor projection keys whose single-row path uses the tiled BF16
/// GEMV. Embedding tables and the smtp projection (provider GEMM+bias) are
/// intentionally excluded.
fn eligible_key(key: &str) -> bool {
    if key.starts_with("predictor.head.") && key.ends_with(".w") {
        return true;
    }
    if !key.starts_with("predictor.layers.") {
        return false;
    }
    const SUFFIXES: [&str; 6] = [
        ".self_attn.q.w",
        ".self_attn.k.w",
        ".self_attn.v.w",
        ".self_attn.o.w",
        ".mlp.gate_up.w",
        ".mlp.down.w",
    ];
    SUFFIXES.iter().any(|suffix| key.ends_with(suffix))
}

/// V tier choice must match `bf16_gemv` in `gemv.cu` (n >= 4096 -> 8,
/// n >= 2048 -> 4, else 2).
fn tile_v(n: usize) -> usize {
    if n >= 4096 {
        8
    } else if n >= 2048 {
        4
    } else {
        2
    }
}

/// Tile-major CPU copy of a row-major `[K, N]` BF16 tensor.
fn tile_host(host: &Tensor) -> Result<Tensor> {
    let dims = host.shape().dims().to_vec();
    if dims.len() != 2 || dims.contains(&0) {
        return Err(apxinf_core::Error::Other(
            "tiled BF16 GEMV weight must be [K, N]".into(),
        ));
    }
    let (k, n) = (dims[0], dims[1]);
    let v = tile_v(n);
    let tcols = 32 * v;
    if k % 32 != 0 || n % tcols != 0 {
        return Err(apxinf_core::Error::Other(format!(
            "tiled BF16 GEMV shape [{k}, {n}] not divisible by tile width {tcols}/32"
        )));
    }
    let blocks = n / tcols;
    let src = host.as_bf16()?;
    let mut data = vec![bf16::ZERO; k * n];
    for b in 0..blocks {
        for row in 0..k {
            let dst = (b * k + row) * tcols;
            let from = row * n + b * tcols;
            data[dst..dst + tcols].copy_from_slice(&src[from..from + tcols]);
        }
    }
    Tensor::from_bf16(Shape::new(vec![k, n]), &data)
}

type Entry = (Tensor, Vec<usize>);

fn registry() -> &'static Mutex<HashMap<usize, Entry>> {
    static REGISTRY: OnceLock<Mutex<HashMap<usize, Entry>>> = OnceLock::new();
    REGISTRY.get_or_init(|| Mutex::new(HashMap::new()))
}

fn guard() -> std::sync::MutexGuard<'static, HashMap<usize, Entry>> {
    match registry().lock() {
        Ok(guard) => guard,
        Err(poisoned) => poisoned.into_inner(),
    }
}

fn key(weight: &Tensor) -> Option<usize> {
    match weight.storage() {
        Storage::Gpu { handle, .. } => Some(handle.ptr()),
        _ => None,
    }
}

/// Tiled copy for this exact device matrix, if registered.
pub(crate) fn find(weight: &Tensor) -> Option<Tensor> {
    if !enabled() {
        return None;
    }
    let guard = guard();
    let (tiled, dims) = guard.get(&key(weight)?)?;
    if dims.as_slice() != weight.shape().dims() {
        return None;
    }
    Some(tiled.clone())
}

/// Build and upload the tile-major copy right after a weight's first upload.
/// Load-time only: never called inside a graph capture (upload_all drains the
/// host map before any capture).
pub(crate) fn register_on_upload(
    ctx: &Context,
    key_name: &str,
    device: &Tensor,
    host: &Tensor,
) -> Result<()> {
    if !enabled() || !eligible_key(key_name) {
        return Ok(());
    }
    let address = key(device).ok_or_else(|| {
        apxinf_core::Error::Other("tiled BF16 GEMV weight must live on the device".into())
    })?;
    let tiled_host = tile_host(host)?;
    let tiled_device = transfers::to_cuda_on(ctx, &tiled_host)?;
    let dims = device.shape().dims().to_vec();
    guard().insert(address, (tiled_device, dims));
    Ok(())
}
