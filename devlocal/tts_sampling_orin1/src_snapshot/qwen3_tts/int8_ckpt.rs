//! W8A8 INT8 talker projections, read straight off a `scripts/quantize_int8.py`
//! artifact, plus the single activation-quantization scratch every projection
//! shares.
//!
//! # On-disk contract
//!
//! `talker_model_dir/model.safetensors` stores each quantized linear as `I8` in
//! `[in, out] = [K, N]` order, and `model.scales.safetensors` holds one `F32
//! [out]` per weight under the same key. That is bit-for-bit what the LLM path
//! consumes: `RepackedWeight::upload_row_channel` demands host `[K, N]`, so the
//! upload never transposes and the BF16 operand never exists on this machine.
//!
//! ```text
//! host I8 [in, out]  ->  RepackedWeight::upload_row_channel  ->  device I8
//! host F32 [out]     ->  transfers::to_cuda                  ->  device F32
//! ```
//!
//! The reduction quantizes the BF16 activation **per row** (dynamic `amax/127`)
//! and then runs `GemmArgs::row_channel_quantized`: I8 x I8, I32 accumulation,
//! per-row activation scale times per-column weight scale folded in the
//! epilogue. Same contract as MiniCPM5, pi05 and gr00t.
//!
//! # Why the scratch is shared, and why it is reserved up front
//!
//! `quantize_rows_i8` allocates its `[rows, in]` I8 operands and `[rows]` F32
//! scales through the workspace allocator on every call. Called once per
//! projection per layer that is 28 layers x 6 projections = 168 live scratch
//! pairs per prepared prefill length, which is exactly the regression the LLM
//! side just paid for (211 x 4 MiB blocks = 844 MiB of pure waste). Every GEMM
//! here is enqueued on the context's single stream and the epilogue that reads
//! the scratch is the launch immediately after the quantize, so **one** buffer
//! is sufficient, including inside a captured graph -- where the addresses are
//! baked once and then reused by every node.
//!
//! The buffer is reserved in [`reserve`] at model load, before any capture, and
//! only ever grows. A grown-away buffer is *retired* rather than freed: a
//! captured decode graph has the old pointer baked into its recorded launch
//! arguments, so freeing it would make the replay write into released memory --
//! silently wrong audio, not a crash.

use std::collections::HashMap;
use std::sync::{Mutex, MutexGuard, OnceLock};

use apxinf_core::{DType, Error, Result, Shape, Storage, Tensor};
use apxinf_cuda_new::{ops, transfers, CudaBuffer, CudaContext as Context};

/// One uploaded projection: device `I8 [in, out]`, its `F32 [out]` channel
/// scales and the physical layout state the uploader committed to (which every
/// GEMM reading this weight must attach).
struct Entry {
    q: Tensor,
    scale: Tensor,
    layout: ops::gemm::RepackedWeight,
    /// `[in, out]` of the stored payload; compared against the activation and
    /// the output so a stale or aliased pointer can never be mistaken for a hit.
    dims: [usize; 2],
}

fn registry() -> &'static Mutex<HashMap<usize, Entry>> {
    static REGISTRY: OnceLock<Mutex<HashMap<usize, Entry>>> = OnceLock::new();
    REGISTRY.get_or_init(|| Mutex::new(HashMap::new()))
}

fn lock<T>(mutex: &'static Mutex<T>) -> MutexGuard<'static, T> {
    match mutex.lock() {
        Ok(guard) => guard,
        Err(poisoned) => poisoned.into_inner(),
    }
}

/// Device address of a weight tensor; `None` for a host tensor.
fn address(weight: &Tensor) -> Option<usize> {
    match weight.storage() {
        Storage::Gpu { handle, .. } => Some(handle.ptr()),
        _ => None,
    }
}

/// Concatenate quantized projections along the **output** axis.
///
/// `wq|wk|wv` and `gate|up` are separate checkpoint tensors but one fused GEMM
/// operand for this model. Both are stored `[in, out]`, so fusing is a per-row
/// append of column blocks plus a concatenation of the scale vectors: no
/// transpose, no dequantization, no rounding -- the fused INT8 matrix is
/// bit-identical to what quantizing the fused BF16 matrix would have produced,
/// because the per-column scale of a block depends only on that block's row.
pub(crate) fn concat_output(
    parts: &[apxinf_loader::Int8Weight],
    context: &str,
) -> Result<apxinf_loader::Int8Weight> {
    let Some(first) = parts.first() else {
        return Err(Error::Other(format!(
            "{context}: cannot fuse an empty INT8 projection group"
        )));
    };
    let in_dim = first.q.shape().dims()[0];
    let mut out_dim = 0usize;
    for part in parts {
        let dims = part.q.shape().dims();
        if dims[0] != in_dim {
            return Err(Error::Other(format!(
                "{context}: INT8 fusion needs a shared input width, {in_dim} vs {}",
                dims[0]
            )));
        }
        out_dim += dims[1];
    }

    let mut q = vec![0i8; in_dim * out_dim];
    let mut scale = vec![0f32; out_dim];
    let mut column = 0usize;
    for part in parts {
        let width = part.q.shape().dims()[1];
        let values = part.q.as_i8()?;
        let scales = part.scale.as_f32()?;
        for row in 0..in_dim {
            let src = &values[row * width..(row + 1) * width];
            let dst = &mut q[row * out_dim + column..row * out_dim + column + width];
            dst.copy_from_slice(src);
        }
        scale[column..column + width].copy_from_slice(scales);
        column += width;
    }
    Ok(apxinf_loader::Int8Weight {
        q: Tensor::from_i8(Shape::new(vec![in_dim, out_dim]), &q)?,
        scale: Tensor::from_f32(Shape::new(vec![out_dim]), &scale)?,
    })
}

/// Upload one INT8 projection and register it under its device address.
pub(crate) fn upload(
    ctx: &Context,
    key: &str,
    weight: &apxinf_loader::Int8Weight,
) -> Result<Tensor> {
    weight.validate(key).map_err(Error::Other)?;
    let dims = weight.q.shape().dims();
    let (in_dim, out_dim) = (dims[0], dims[1]);
    let (q, layout) = ops::gemm::RepackedWeight::upload_row_channel(ctx, &weight.q)
        .map_err(|error| Error::Other(format!("{key}: INT8 {in_dim}x{out_dim} upload: {error}")))?;
    let scale = transfers::to_cuda(&weight.scale, ctx.device_id())?;
    let address = address(&q)
        .ok_or_else(|| Error::Other(format!("{key}: uploaded INT8 weight is not on the device")))?;
    lock(registry()).insert(
        address,
        Entry {
            q: q.clone(),
            scale,
            layout,
            dims: [in_dim, out_dim],
        },
    );
    Ok(q)
}

/// How many registered weights the uploader placed in the canonical layout (4),
/// which means an extra packed `in*out` copy lives on the device. Layout 1 (NK)
/// is the native W8A8 representation and costs nothing beyond the payload.
pub(crate) fn canonical_layout_count() -> usize {
    lock(registry())
        .values()
        .filter(|entry| entry.layout.physical_layout() == 4)
        .count()
}

/// `out[m, out] = quantize_rows(a[m, in]) . q`, BF16 out. `None` when this
/// weight is not a registered INT8 projection.
pub(crate) fn gemm(
    ctx: &Context,
    a: &Tensor,
    weight: &Tensor,
    out: &mut Tensor,
) -> Option<Result<()>> {
    let key = address(weight)?;
    let mut registry = lock(registry());
    let entry = registry.get_mut(&key)?;
    let (rows, in_dim) = {
        let dims = a.shape().dims();
        if dims.len() != 2 {
            return Some(Err(Error::Other(
                "qwen3-tts INT8 gemm: activation must be rank-2".into(),
            )));
        }
        (dims[0], dims[1])
    };
    let out_dims = out.shape().dims().to_vec();
    if out_dims.len() != 2 || out_dims[0] != rows {
        return Some(Err(Error::Other(format!(
            "qwen3-tts INT8 gemm: output {out_dims:?} does not match {rows} rows"
        ))));
    }
    if entry.dims != [in_dim, out_dims[1]] {
        return Some(Err(Error::Other(format!(
            "qwen3-tts INT8 gemm: weight stored as {:?}, call is [{rows}, {in_dim}] x {:?}",
            entry.dims, out_dims
        ))));
    }
    Some(forward(ctx, entry, a, out, rows, in_dim))
}

/// Single-row decode can bypass the provider GEMM path (cuBLAS INT8 GEMM plus
/// the custom-epilogue finish kernel for layout-1 weights): at M=1 the GEMM
/// tiles leave almost all of the tensor-core work idle, and the separate
/// RowwiseI8 quantize launch writes/reads the shared activation scratch only
/// for the GEMM to stream it back. `APXINF_QWEN3TTS_W8A8_GEMV=0` forces the
/// old quantize+GEMM path for A/B.
fn single_row_gemv_enabled() -> bool {
    static ENABLED: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ENABLED.get_or_init(|| env_flag_opt("APXINF_QWEN3TTS_W8A8_GEMV").unwrap_or(true))
}

/// W8A16 decode GEMV (`APXINF_QWEN3TTS_W8A16_GEMV=1`, default OFF for A/B):
/// same INT8 NK weights and per-column scales, but the BF16 activation is
/// widened to FP32 instead of quantized to INT8, removing W8A8 activation
/// quantization error. Still INT8 weights (no 4-bit quantization).
pub(crate) fn w8a16_gemv_enabled() -> bool {
    static ENABLED: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ENABLED.get_or_init(|| env_flag_opt("APXINF_QWEN3TTS_W8A16_GEMV").unwrap_or(false))
}

pub(crate) fn cutlass_w8a8_enabled() -> bool {
    static ENABLED: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ENABLED.get_or_init(|| env_flag_opt("APXINF_TTS_CUTLASS_W8A8").unwrap_or(true))
}

/// Normalized environment switch: unset returns `None`; an empty string or
/// one of `0`/`false`/`off`/`no` (case-insensitive, trimmed) returns
/// `Some(false)`; every other value returns `Some(true)`.
pub(crate) fn env_flag_opt(name: &str) -> Option<bool> {
    std::env::var(name).ok().map(|v| {
        let t = v.trim().to_ascii_lowercase();
        !matches!(t.as_str(), "" | "0" | "false" | "off" | "no")
    })
}

fn cutlass_tile(n: usize) -> usize {
    static TILE: std::sync::OnceLock<Option<usize>> = std::sync::OnceLock::new();
    let configured = *TILE.get_or_init(|| {
        std::env::var("APXINF_TTS_CUTLASS_TILE")
            .ok()
            .and_then(|v| v.trim().parse::<usize>().ok())
    });
    // A 256-row CTA needs a 64x32=2048-thread block on sm_87 (max 1024) and
    // fails launch/capture with error 701; keep the safe 128-row tile family
    // for every bucket (the 192-row bucket simply runs 2 M tiles).
    configured.unwrap_or(if n <= 1024 { 1 } else { 0 })
}

/// Fuse prefill MLP SwiGLU + row quantization into one kernel that feeds the
/// W8A8 down projection directly from the fused gate|up GEMM output.
pub(crate) fn prefill_swiglu_fuse_enabled() -> bool {
    static ENABLED: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ENABLED.get_or_init(|| {
        env_flag_opt("APXINF_TTS_PREFILL_SWIGLU_FUSE").unwrap_or_else(cutlass_w8a8_enabled)
    })
}

pub(crate) fn prefill_qkv_share_enabled() -> bool {
    static ENABLED: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ENABLED.get_or_init(|| {
        env_flag_opt("APXINF_TTS_PREFILL_QKV_SHARE").unwrap_or_else(cutlass_w8a8_enabled)
    })
}

pub(crate) fn quantize_rows(
    ctx: &Context,
    a: &Tensor,
    rows: usize,
    in_dim: usize,
) -> Result<(Tensor, Tensor)> {
    let (mut values, mut scales) = scratch(ctx, rows, in_dim)?;
    let mut args =
        ops::QuantizationArgs::new(ops::QuantizationSemantic::RowwiseI8, a, &mut values);
    args.scales = Some(&mut scales);
    ops::quantization(ctx, args)?;
    Ok((values, scales))
}

fn forward_quantized(
    ctx: &Context,
    entry: &Entry,
    values: &Tensor,
    scales: &Tensor,
    out: &mut Tensor,
    rows: usize,
    in_dim: usize,
) -> Result<()> {
    if cutlass_w8a8_enabled()
        && entry.layout.physical_layout() == 1
        && values.dtype() == DType::I8
        && scales.dtype() == DType::F32
        && out.dtype() == DType::BF16
    {
        let out_dims = out.shape().dims().to_vec();
        if out_dims.len() == 2
            && out_dims[0] == rows
            && entry.dims == [in_dim, out_dims[1]]
        {
            let n = out_dims[1];
            let tile = cutlass_tile(n);
            if ops::gemm_i8_row_channel_cutlass(
                ctx, values, scales, &entry.q, &entry.scale, out, rows, n, in_dim, tile,
            )
            .is_ok()
            {
                return Ok(());
            }
        }
    }
    let mut gemm =
        ops::GemmArgs::row_channel_quantized(values, scales, &entry.q, &entry.scale, out)
            .with_repacked_weight(&entry.layout);
    gemm.policy.graph_safe = true;
    ops::gemm(ctx, gemm)
}

fn forward(
    ctx: &Context,
    entry: &Entry,
    a: &Tensor,
    out: &mut Tensor,
    rows: usize,
    in_dim: usize,
) -> Result<()> {
    if rows == 1
        && single_row_gemv_enabled()
        && entry.layout.physical_layout() == 1
        && a.dtype() == DType::BF16
        && out.dtype() == DType::BF16
    {
        if w8a16_gemv_enabled() && in_dim % 16 == 0 && in_dim <= 12288 {
            if ops::gemv_i8_w8a16(ctx, &entry.q, &entry.scale, a, out, 1.0).is_ok() {
                return Ok(());
            }
        }
        // NK (layout 1) is the native W8A8 representation: each output column
        // is one contiguous K-byte row and `entry.scale` is the per-column F32
        // scale vector. The GEMV fuses the RowwiseI8 activation quantization.
        if ops::gemv_i8_row_channel(ctx, &entry.q, &entry.scale, a, out, 1.0).is_ok() {
            return Ok(());
        }
    }
    let (values, scales) = quantize_rows(ctx, a, rows, in_dim)?;
    forward_quantized(ctx, entry, &values, &scales, out, rows, in_dim)
}

/// Quantize once and project q/k/v with the shared activation rows. Saves two
/// RowwiseI8 quantize launches per layer in prefill (bit-identical: all three
/// projections consume the same quantized operand they would have computed
/// separately).
pub(crate) fn gemm_qkv(
    ctx: &Context,
    a: &Tensor,
    wq: &Tensor,
    wk: &Tensor,
    wv: &Tensor,
    oq: &mut Tensor,
    ok: &mut Tensor,
    ov: &mut Tensor,
) -> Option<Result<()>> {
    let key_q = address(wq)?;
    let key_k = address(wk)?;
    let key_v = address(wv)?;
    let mut registry = lock(registry());
    let eq = registry.get(&key_q)?;
    let ek = registry.get(&key_k)?;
    let ev = registry.get(&key_v)?;
    let dims_a = a.shape().dims().to_vec();
    if dims_a.len() != 2 {
        return Some(Err(Error::Other(
            "qwen3-tts INT8 QKV gemm: activation must be rank-2".into(),
        )));
    }
    let (rows, in_dim) = (dims_a[0], dims_a[1]);
    for (name, entry, out) in [
        ("q", eq, &*oq),
        ("k", ek, &*ok),
        ("v", ev, &*ov),
    ] {
        let out_dims = out.shape().dims();
        if out_dims.len() != 2 || out_dims[0] != rows {
            return Some(Err(Error::Other(format!(
                "qwen3-tts INT8 QKV gemm: {name} output {out_dims:?} does not match {rows} rows"
            ))));
        }
        if entry.dims != [in_dim, out_dims[1]] {
            return Some(Err(Error::Other(format!(
                "qwen3-tts INT8 QKV gemm: {name} weight stored as {:?}, call is [{rows}, {in_dim}] x {:?}",
                entry.dims, out_dims
            ))));
        }
    }
    let (values, scales) = match quantize_rows(ctx, a, rows, in_dim) {
        Ok(pair) => pair,
        Err(error) => return Some(Err(error)),
    };
    if let Err(error) = forward_quantized(ctx, eq, &values, &scales, oq, rows, in_dim) {
        return Some(Err(error));
    }
    if let Err(error) = forward_quantized(ctx, ek, &values, &scales, ok, rows, in_dim) {
        return Some(Err(error));
    }
    if let Err(error) = forward_quantized(ctx, ev, &values, &scales, ov, rows, in_dim) {
        return Some(Err(error));
    }
    Some(Ok(()))
}

/// Prefill MLP down projection reading SwiGLU output straight off the fused
/// `[rows, 2*width]` gate|up BF16 buffer. Fuses SwiGLU and rowwise INT8
/// activation quantization into one launch and runs the same W8A8 down GEMM as
/// `gemm(inner, weight, out)`. Returns `None` when the fast path is disabled
/// or shapes are ineligible so the caller keeps `swiglu_into` + `gemm`.
pub(crate) fn gemm_swiglu_down(
    ctx: &Context,
    fused: &Tensor,
    weight: &Tensor,
    out: &mut Tensor,
) -> Option<Result<()>> {
    if !prefill_swiglu_fuse_enabled() || !cutlass_w8a8_enabled() {
        return None;
    }
    let key = address(weight)?;
    let mut registry = lock(registry());
    let entry = registry.get_mut(&key)?;
    if entry.layout.physical_layout() != 1 {
        return None;
    }
    let fused_dims = fused.shape().dims();
    let out_dims = out.shape().dims();
    if fused_dims.len() != 2 || out_dims.len() != 2 {
        return None;
    }
    let (rows, fused_cols) = (fused_dims[0], fused_dims[1]);
    let (in_dim, out_dim) = (entry.dims[0], entry.dims[1]);
    if rows <= 1
        || fused.dtype() != DType::BF16
        || fused_cols != 2 * in_dim
        || out_dims[0] != rows
        || out_dims[1] != out_dim
    {
        return None;
    }
    let (values, scales) = match scratch(ctx, rows, in_dim) {
        Ok(pair) => pair,
        Err(error) => return Some(Err(error)),
    };
    if let Err(error) =
        ops::quantization::swiglu_fused_quantize_rows_i8_into(ctx, fused, &values, &scales)
    {
        return Some(Err(error));
    }
    Some(forward_quantized(ctx, entry, &values, &scales, out, rows, in_dim))
}

/// Single-row fused INT8 QKV GEMV over three registered NK weights.
pub(crate) fn gemv_qkv(
    ctx: &Context,
    activation: &Tensor,
    wq: &Tensor,
    wk: &Tensor,
    wv: &Tensor,
    oq: &Tensor,
    ok: &Tensor,
    ov: &Tensor,
) -> Option<Result<()>> {
    let key_q = address(wq)?;
    let key_k = address(wk)?;
    let key_v = address(wv)?;
    let registry = lock(registry());
    let eq = registry.get(&key_q)?;
    let ek = registry.get(&key_k)?;
    let ev = registry.get(&key_v)?;
    if eq.layout.physical_layout() != 1
        || ek.layout.physical_layout() != 1
        || ev.layout.physical_layout() != 1
    {
        return None;
    }
    let ad = activation.shape().dims().to_vec();
    if ad.len() != 2 || ad[0] != 1 {
        return Some(Err(Error::Other(
            "qwen3-tts INT8 QKV gemv: activation must be [1, K]".into(),
        )));
    }
    let k = ad[1];
    for (name, entry, out) in [("q", eq, oq), ("k", ek, ok), ("v", ev, ov)] {
        let od = out.shape().dims();
        if od.len() != 2 || od[0] != 1 || entry.dims != [k, od[1]] {
            return Some(Err(Error::Other(format!(
                "qwen3-tts INT8 QKV gemv: {name} shape mismatch {:?} vs {:?}",
                entry.dims, od
            ))));
        }
    }
    if w8a16_gemv_enabled() && k % 16 == 0 && k <= 12288 {
        return Some(ops::gemv_i8_w8a16_qkv(
            ctx,
            &eq.q,
            &eq.scale,
            &ek.q,
            &ek.scale,
            &ev.q,
            &ev.scale,
            activation,
            oq,
            ok,
            ov,
            1.0,
        ));
    }
    Some(ops::gemv_i8_row_channel_qkv(
        ctx,
        &eq.q,
        &eq.scale,
        &ek.q,
        &ek.scale,
        &ev.q,
        &ev.scale,
        activation,
        oq,
        ok,
        ov,
        1.0,
    ))
}

/// Single-row fused INT8 gate_up + SwiGLU writing the `[1, width]` BF16 inner
/// activation directly (skips the `[1, 2*width]` fused buffer + swiglu launch).
pub(crate) fn gemv_swiglu(
    ctx: &Context,
    weight: &Tensor,
    activation: &Tensor,
    out: &Tensor,
) -> Option<Result<()>> {
    let key = address(weight)?;
    let registry = lock(registry());
    let entry = registry.get(&key)?;
    if entry.layout.physical_layout() != 1 {
        return None;
    }
    let ad = activation.shape().dims().to_vec();
    let od = out.shape().dims().to_vec();
    if ad.len() != 2 || ad[0] != 1 || od.len() != 2 || od[0] != 1 {
        return Some(Err(Error::Other(
            "qwen3-tts INT8 SwiGLU gemv: activation/output must be [1, K]/[1, width]".into(),
        )));
    }
    let k = ad[1];
    let width = od[1];
    if entry.dims != [k, 2 * width] {
        return Some(Err(Error::Other(format!(
            "qwen3-tts INT8 SwiGLU gemv: weight {:?} does not match k={k} width={width}",
            entry.dims
        ))));
    }
    if w8a16_gemv_enabled() && k % 16 == 0 && k <= 12288 {
        return Some(ops::gemv_i8_w8a16_swiglu(
            ctx,
            &entry.q,
            &entry.scale,
            activation,
            out,
            width,
            1.0,
        ));
    }
    Some(ops::gemv_i8_row_channel_swiglu(
        ctx,
        &entry.q,
        &entry.scale,
        activation,
        out,
        width,
        1.0,
    ))
}

/// The process-wide activation scratch: caller-owned `I8 [rows, in]` values plus
/// `F32 [rows]` scales carved out of one block, replaced (and the old one
/// retired) only when a wider or longer activation shows up.
struct Scratch {
    buffer: CudaBuffer,
    rows: usize,
    in_dim: usize,
    retired: Vec<CudaBuffer>,
}

fn scratch_slot() -> &'static Mutex<Option<Scratch>> {
    static SLOT: OnceLock<Mutex<Option<Scratch>>> = OnceLock::new();
    SLOT.get_or_init(|| Mutex::new(None))
}

/// Bytes one scratch slot needs for `rows x in_dim`: the I8 operands, then the
/// F32 scales 16-byte aligned behind them.
fn scratch_bytes(rows: usize, in_dim: usize) -> usize {
    let values = rows * in_dim;
    let offset = values.div_ceil(16) * 16;
    offset + rows * DType::F32.size_in_bytes()
}

/// Reserve the scratch for at least `rows x in_dim`. Load-time only: call it
/// before any graph capture so the addresses a capture bakes are the ones every
/// later replay uses.
pub(crate) fn reserve(ctx: &Context, rows: usize, in_dim: usize) -> Result<()> {
    let mut slot = lock(scratch_slot());
    grow(ctx, &mut slot, rows, in_dim)
}

fn grow(
    ctx: &Context,
    slot: &mut Option<Scratch>,
    rows: usize,
    in_dim: usize,
) -> Result<()> {
    if let Some(current) = slot.as_ref() {
        if current.rows >= rows && current.in_dim >= in_dim {
            return Ok(());
        }
    }
    let bytes = scratch_bytes(rows, in_dim);
    let buffer = CudaBuffer::alloc(bytes, ctx.device_id())
        .map_err(|error| Error::Cuda(format!("qwen3-tts INT8 activation scratch: {error}")))?;
    let retired = slot.take().map_or_else(Vec::new, |old| {
        // Never freed: a captured graph may still hold the old pointer.
        let mut retired = old.retired;
        retired.push(old.buffer);
        retired
    });
    *slot = Some(Scratch {
        buffer,
        rows,
        in_dim,
        retired,
    });
    Ok(())
}

fn scratch(ctx: &Context, rows: usize, in_dim: usize) -> Result<(Tensor, Tensor)> {
    let mut slot = lock(scratch_slot());
    grow(ctx, &mut slot, rows, in_dim)?;
    let current = slot
        .as_ref()
        .ok_or_else(|| Error::Other("qwen3-tts INT8 scratch not reserved".into()))?;
    let values_len = rows * in_dim;
    let scale_offset = values_len.div_ceil(16) * 16;
    let values = current
        .buffer
        .view(0, values_len)
        .and_then(|view| view.as_tensor(Shape::new(vec![rows, in_dim]), DType::I8))
        .map_err(|error| Error::Cuda(format!("INT8 scratch values view: {error}")))?;
    let scales = current
        .buffer
        .view(scale_offset, rows * DType::F32.size_in_bytes())
        .and_then(|view| view.as_tensor(Shape::new(vec![rows]), DType::F32))
        .map_err(|error| Error::Cuda(format!("INT8 scratch scale view: {error}")))?;
    Ok((values, scales))
}
