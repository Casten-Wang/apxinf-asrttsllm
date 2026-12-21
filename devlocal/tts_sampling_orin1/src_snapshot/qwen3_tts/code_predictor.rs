//! Code predictor (5 layers, hidden 1024) for one frame: 16 KV rows written
//! from row 0 on every frame, 15 greedy codes produced on the device.
//!
//! Row layout per frame (fixed, frame-invariant — that is what makes the
//! whole thing capturable):
//!
//! * row 0 — the previous frame's talker normed hidden (`ws.final_norm`),
//! * row 1 — this frame's first code embedded through the talker codec table,
//! * rows 2..15 — the 14 single-row steps, each feeding the code the previous
//!   step produced.
//!
//! The 2-row prefix runs as one causal attention over rows `[0, 2)`; step `g`
//! (1..=14) writes row `g + 1` and attends rows `[0, g + 2)`. Every row index,
//! cache length and rope position is a build-time constant of its launch, so
//! no host value is read during replay: the KV cache is simply overwritten
//! row by row and nothing ever depends on a clear.

use std::time::Instant;

use apxinf_core::{DType, Error, Result, Shape, Tensor};
use apxinf_cuda_new::ops::{self, ArgmaxArgs, GemmArgs, GemmBiasArgs, KvCacheAttentionArgs};
use apxinf_cuda_new::transfers;
use apxinf_cuda_new::{CudaBuffer, CudaContext as Context, ExecutionSession, PreparedPhase};
use half::bf16;

use super::config::*;
use super::sampling::{self, SamplingState};
use super::decoder::{
    add_into, gemm_into, id_to_host, residual_add_norm_into, rms_norm_into, view_cols, view_rows,
};
use super::weights::{Weights, DTYPE};

/// Workspace reservation for the captured code-predictor phase. Every
/// operator here writes into caller-owned buffers, so the arena is expected
/// to stay near empty; the reservation only has to cover what the prepared
/// gemm/attention executions sub-allocate.
pub(crate) const PREDICTOR_WORKSPACE_BYTES: usize = 4 * 1024 * 1024;

fn alloc(ctx: &Context, dims: &[usize]) -> Result<Tensor> {
    ctx.allocate_output(Shape::new(dims.to_vec()), DTYPE)
}

/// `[count]` I32 view of an I32 tensor's elements `[start, start + count)`.
fn view_i32(tensor: &Tensor, start: usize, count: usize) -> Result<Tensor> {
    let buffer = CudaBuffer::from_tensor(tensor).map_err(Error::Cuda)?;
    let view = buffer
        .view(start * 4, count * 4)
        .map_err(|e| Error::Other(format!("predictor i32 view: {e}")))?;
    view.as_tensor(Shape::new(vec![count]), DType::I32)
        .map_err(|e| Error::Other(format!("predictor i32 as_tensor: {e}")))
}

/// Per-layer code-predictor KV rows, rewritten from row 0 every frame.
pub(crate) struct PredictorCaches {
    keys: Vec<Tensor>,
    values: Vec<Tensor>,
}

impl PredictorCaches {
    pub(crate) fn alloc(ctx: &Context) -> Result<Self> {
        let width = PRED_KV_HEADS * PRED_HEAD_DIM;
        let mut keys = Vec::with_capacity(PRED_LAYERS);
        let mut values = Vec::with_capacity(PRED_LAYERS);
        for _ in 0..PRED_LAYERS {
            keys.push(alloc(ctx, &[PRED_ROWS, width])?);
            values.push(alloc(ctx, &[PRED_ROWS, width])?);
        }
        Ok(Self { keys, values })
    }

    /// `[count, kv_heads * head_dim]` view over rows `[start, start + count)`.
    fn rows(&self, tensor: &Tensor, start: usize, count: usize) -> Result<Tensor> {
        view_rows(tensor, start, count, PRED_KV_HEADS * PRED_HEAD_DIM)
    }

    /// `[1, len, kv_heads, head_dim]` attention view over rows `[0, len)`.
    /// The view length *is* the valid length, so the attention call needs no
    /// runtime metadata.
    fn attend_view(&self, tensor: &Tensor, len: usize) -> Result<Tensor> {
        self.rows(tensor, 0, len)?
            .reshape(Shape::new(vec![1, len, PRED_KV_HEADS, PRED_HEAD_DIM]))
    }
}

/// Fixed-address code-predictor scratch. Every buffer is `[2, …]` so the
/// 2-row prefix and the 1-row steps share the same base addresses; a 1-row
/// step simply uses the row-0 view (offset 0), which keeps every captured
/// launch's bindings stable across frames.
pub(crate) struct PredictorWorkspace {
    /// Rotating hidden double buffer `[2, PRED_HIDDEN]`; the input
    /// projection writes slot 0, and every layer's two residual adds land
    /// back in it.
    pub(crate) hidden: [Tensor; 2],
    /// Input-projection operand `[2, TXT_HIDDEN]`: row 0 holds this frame's
    /// talker hidden (host-written by `set_frame`, read by the prefix), row 1
    /// holds the code embedding every step projects (`[2, TXT_HIDDEN]` in the
    /// prefix, `[1, TXT_HIDDEN]` in a single-row step).
    pub(crate) smtp_in: Tensor,
    pub(crate) normed: Tensor,
    pub(crate) q: Tensor,
    pub(crate) k: Tensor,
    /// Single-row q|k projection output `[1, PRED_HEADS * PRED_HEAD_DIM + kv]`,
    /// the single-gemm alternative to the separate q/k buffers when
    /// `APXINF_TTS_QK_PACK` is on: the q and k column ranges of this buffer
    /// are read back as views. Allocated unconditionally — the switch only
    /// chooses which path writes it — and requested *after* every other
    /// buffer, so its allocation cannot shift the addresses the all-off arm
    /// shares with the unfused build.
    pub(crate) qk: Tensor,
    pub(crate) q_normed: Tensor,
    pub(crate) attn_out: Tensor,
    pub(crate) attn_proj: Tensor,
    pub(crate) normed2: Tensor,
    pub(crate) fused: Tensor,
    pub(crate) inner: Tensor,
    pub(crate) outer: Tensor,
    pub(crate) final_norm: Tensor,
    pub(crate) logits: Tensor,
    /// The frame's 16 codes `[FRAME_CODES]`, I32: slot 0 is published from
    /// the host before replay, slots 1..15 are written by the graph.
    pub(crate) codes: Tensor,
    /// Rope positions `[PRED_ROWS]`, I32, holding `0..PRED_ROWS`. Written
    /// once from the host before capture; the graph only takes views of it.
    pub(crate) positions: Tensor,
}

impl PredictorWorkspace {
    pub(crate) fn alloc(ctx: &Context) -> Result<Self> {
        let kv = PRED_KV_HEADS * PRED_HEAD_DIM;
        Ok(Self {
            hidden: [
                alloc(ctx, &[2, PRED_HIDDEN])?,
                alloc(ctx, &[2, PRED_HIDDEN])?,
            ],
            smtp_in: alloc(ctx, &[2, TXT_HIDDEN])?,
            normed: alloc(ctx, &[2, PRED_HIDDEN])?,
            q: alloc(ctx, &[2, PRED_HEADS * PRED_HEAD_DIM])?,
            k: alloc(ctx, &[2, kv])?,
            q_normed: alloc(ctx, &[2 * PRED_HEADS, PRED_HEAD_DIM])?,
            attn_out: alloc(ctx, &[2, PRED_HEADS * PRED_HEAD_DIM])?,
            attn_proj: alloc(ctx, &[2, PRED_HIDDEN])?,
            normed2: alloc(ctx, &[2, PRED_HIDDEN])?,
            fused: alloc(ctx, &[2, 2 * PRED_INTER])?,
            inner: alloc(ctx, &[2, PRED_INTER])?,
            outer: alloc(ctx, &[2, PRED_HIDDEN])?,
            final_norm: alloc(ctx, &[2, PRED_HIDDEN])?,
            logits: alloc(ctx, &[2, PRED_VOCAB])?,
            codes: ctx.allocate_output(Shape::new(vec![FRAME_CODES]), DType::I32)?,
            positions: ctx.allocate_output(Shape::new(vec![PRED_ROWS]), DType::I32)?,
            // Last on purpose: this buffer only exists for the packed-q|k
            // switch, and appending it at the end cannot move any buffer the
            // unfused path already used (a shift would change gemm
            // `alignment_class` and with it the tuned recipe keys).
            qk: alloc(ctx, &[1, PRED_HEADS * PRED_HEAD_DIM + kv])?,
        })
    }

    /// Publish `0..PRED_ROWS` into the rope position table (one synchronous
    /// H2D, before capture — never inside the graph).
    pub(crate) fn publish_positions(&self, ctx: &Context) -> Result<()> {
        let data: Vec<i32> = (0..PRED_ROWS as i32).collect();
        let bytes: Vec<u8> = data.iter().flat_map(|v| v.to_le_bytes()).collect();
        let buffer = CudaBuffer::from_tensor(&self.positions).map_err(Error::Cuda)?;
        buffer
            .copy_from_host_on(&bytes, ctx.stream())
            .map_err(|e| Error::Other(format!("predictor positions upload: {e}")))?;
        Ok(())
    }

    /// Publish this frame's two host inputs: the previous frame's talker
    /// normed hidden (straight into `smtp_in` row 0, the row the prefix
    /// projection reads) and the talker's own code (`codes[0]`). Both are
    /// synchronous H2D copies outside the graph.
    pub(crate) fn set_frame(&self, last_hidden: &[bf16], first_code: i32) -> Result<()> {
        if last_hidden.len() != TXT_HIDDEN {
            return Err(Error::Other(format!(
                "predictor frame hidden len {}, expected {TXT_HIDDEN}",
                last_hidden.len()
            )));
        }
        let bytes: Vec<u8> = last_hidden
            .iter()
            .flat_map(|v| v.to_bits().to_le_bytes())
            .collect();
        let row0 = view_rows(&self.smtp_in, 0, 1, TXT_HIDDEN)?;
        let frame = CudaBuffer::from_tensor(&row0).map_err(Error::Cuda)?;
        frame
            .copy_from_host(&bytes)
            .map_err(|e| Error::Other(format!("predictor frame upload: {e}")))?;
        let code = view_i32(&self.codes, 0, 1)?;
        let code = CudaBuffer::from_tensor(&code).map_err(Error::Cuda)?;
        code.copy_from_host(&first_code.to_le_bytes())
            .map_err(|e| Error::Other(format!("predictor first code upload: {e}")))?;
        Ok(())
    }

    /// The 15 predicted codes (`codes[1..16]`) back on the host. Reads after
    /// replay; the D2H copy synchronizes the stream.
    pub(crate) fn codes_host(&self) -> Result<Vec<i32>> {
        let view = view_i32(&self.codes, 1, PRED_GROUPS)?;
        let host = transfers::to_cpu(&view)
            .map_err(|e| Error::Other(format!("predictor codes read: {e}")))?;
        Ok(host.as_i32()?.to_vec())
    }
}

/// Input projection `[tokens, TXT_HIDDEN] -> hidden[0] [tokens, PRED_HIDDEN]`.
/// Experimental opt-in (`APXINF_TTS_GEMV_SMTP=1`, default OFF): single-row
/// BF16 GEMV+bias for the smtp input projection. It measured no faster than
/// the provider GEMM+bias path and its different FP32 reduction order drifts
/// the greedy codec tokens, so it is off unless explicitly enabled for A/B.
fn smtp_bias_gemv_enabled() -> bool {
    use std::sync::OnceLock;
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        super::int8_ckpt::env_flag_opt("APXINF_TTS_GEMV_SMTP").unwrap_or(false)
    })
}

fn smtp_into(
    ctx: &Context,
    weights: &mut Weights,
    ws: &mut PredictorWorkspace,
    tokens: usize,
    start: usize,
) -> Result<()> {
    let w = weights.get(ctx, "predictor.smtp.w")?;
    let b = weights.get(ctx, "predictor.smtp.b")?;
    let input = view_rows(&ws.smtp_in, start, tokens, TXT_HIDDEN)?;
    let mut out = view_rows(&ws.hidden[0], 0, tokens, PRED_HIDDEN)?;
    if tokens == 1 && smtp_bias_gemv_enabled() {
        if ops::gemv_bias_stream(ctx, &w, &input, &b, &out, 1.0).is_ok() {
            return Ok(());
        }
    }
    ops::gemm_bias(
        ctx,
        GemmBiasArgs {
            gemm: GemmArgs::new(&input, &w, &mut out),
            bias: &b,
        },
    )
    .map_err(|e| Error::Other(format!("predictor smtp ({tokens} rows): {e}")))?;
    Ok(())
}

/// Experimental opt-in (`APXINF_QWEN3TTS_FAST_PRED_ATTN=1`, default OFF):
/// fused small-kv attention kernel for the predictor. Saves ~0.7-0.9ms/frame
/// over the 75 FA2 launches but changes the online-softmax reduction order
/// enough to flip occasional greedy codec tokens (PCM diverges), so it is not
/// enabled by default.
fn fast_pred_attn_enabled() -> bool {
    use std::sync::OnceLock;
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        super::int8_ckpt::env_flag_opt("APXINF_QWEN3TTS_FAST_PRED_ATTN")
            .unwrap_or(false)
    })
}

/// Fused single-row BF16 QKV GEMV (`APXINF_TTS_BF16_QKV_FUSE`, default ON).
/// Bit-exact with the unfused BF16 path in r2a/r2c/r2d PCM gates
/// (short `21a157e2...`, long `ae75f9cd...`, xlong `b815c8bd...`); enabled
/// only for tokens == 1 and non-tiled weights. Set the env flag to 0 to
/// revert to three separate BF16 GEMVs. (Separate codec-level toggles
/// `APXINF_QWEN3TTS_CODEC_QKV_FUSE` / `CODEC_GATE_UP_FUSE` are non-exact
/// opt-ins, default OFF.)
fn bf16_qkv_fuse_enabled() -> bool {
    use std::sync::OnceLock;
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        super::int8_ckpt::env_flag_opt("APXINF_TTS_BF16_QKV_FUSE").unwrap_or(true)
    })
}

/// Fused single-row BF16 gate_up GEMV + SwiGLU epilogue
/// (`APXINF_TTS_BF16_SWIGLU_FUSE`, default ON). Bit-exact with the unfused
/// path in r2a/r2c/r2d PCM gates (short `21a157e2...`, long `ae75f9cd...`);
/// enabled only for tokens == 1 and non-tiled weights. Set the env flag to 0
/// to revert to separate gate_up GEMV + SwiGLU. (Separate codec-level
/// `APXINF_QWEN3TTS_CODEC_GATE_UP_FUSE` is a non-exact opt-in, default OFF.)
fn bf16_swiglu_fuse_enabled() -> bool {
    use std::sync::OnceLock;
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        super::int8_ckpt::env_flag_opt("APXINF_TTS_BF16_SWIGLU_FUSE").unwrap_or(true)
    })
}

/// Five code-predictor layers over `tokens` rows whose input already sits in
/// `hidden[0]`. Writes `tokens` KV rows starting at `write_row` and leaves
/// the layer output in `hidden[0]` (two residual adds per layer, so the
/// rotating double buffer lands back where it started).
fn predictor_layers(
    ctx: &Context,
    weights: &mut Weights,
    caches: &PredictorCaches,
    ws: &mut PredictorWorkspace,
    tokens: usize,
    write_row: usize,
) -> Result<()> {
    let kv_len = write_row + tokens;
    let positions = view_i32(&ws.positions, write_row, tokens)?;
    // 构造期定下的开关快照（不可变）：两个开关各自选一条路径，capture 录的
    // 就是当时走的那条。
    let switches = weights.switches();
    let mut cur = 0usize;
    let mut normed = view_rows(&ws.normed, 0, tokens, PRED_HIDDEN)?;
    // 第 0 层的 input norm 单独跑一次；之后每层的 input norm 都并进上一层 MLP
    // 后的残差加法，所以进入循环体时 `normed` 已就绪。
    let iln0 = weights.get(ctx, "predictor.layers.0.input_layernorm.w")?;
    let first = view_rows(&ws.hidden[cur], 0, tokens, PRED_HIDDEN)?;
    rms_norm_into(ctx, &first, &iln0, &mut normed)?;

    for layer in 0..PRED_LAYERS {
        let p = format!("predictor.layers.{layer}");
        let residual = view_rows(&ws.hidden[cur], 0, tokens, PRED_HIDDEN)?;

        let vw = weights.get(ctx, &format!("{p}.self_attn.v.w"))?;
        let mut v = caches.rows(&caches.values[layer], write_row, tokens)?;

        // A single-row step may project q and k in one gemm over the packed
        // weight and read them back as column views; a two-row pass cannot,
        // because its row-major q and k columns interleave. Either the switch
        // is off or the pass is two rows wide, both keep the two gemms.
        let (q_flat, k_flat) = if switches.qk_pack && tokens == 1 {
            let qkw = weights.get(ctx, &format!("{p}.self_attn.qk.w"))?;
            gemm_into(ctx, &normed, &vw, &mut v)?;
            gemm_into(ctx, &normed, &qkw, &mut ws.qk)?;
            (
                view_cols(&ws.qk, 0, PRED_HEADS * PRED_HEAD_DIM)?
                    .reshape(Shape::new(vec![PRED_HEADS, PRED_HEAD_DIM]))?,
                view_cols(
                    &ws.qk,
                    PRED_HEADS * PRED_HEAD_DIM,
                    PRED_KV_HEADS * PRED_HEAD_DIM,
                )?
                .reshape(Shape::new(vec![PRED_KV_HEADS, PRED_HEAD_DIM]))?,
            )
        } else {
            let qw = weights.get(ctx, &format!("{p}.self_attn.q.w"))?;
            let kw = weights.get(ctx, &format!("{p}.self_attn.k.w"))?;
            let mut q = view_rows(&ws.q, 0, tokens, PRED_HEADS * PRED_HEAD_DIM)?;
            let mut k = view_rows(&ws.k, 0, tokens, PRED_KV_HEADS * PRED_HEAD_DIM)?;
            let mut fused = false;
            if bf16_qkv_fuse_enabled()
                && tokens == 1
                && super::tiled::find(&qw).is_none()
            {
                match ops::gemv_stream_qkv(ctx, &qw, &kw, &vw, &normed, &q, &k, &v, 1.0) {
                    Ok(()) => fused = true,
                    Err(error) => {
                        return Err(Error::Other(format!(
                            "predictor layer {layer} fused qkv gemv: {error}"
                        )));
                    }
                }
            }
            if !fused {
                gemm_into(ctx, &normed, &vw, &mut v)?;
                gemm_into(ctx, &normed, &qw, &mut q)?;
                gemm_into(ctx, &normed, &kw, &mut k)?;
            }
            (
                view_rows(&ws.q, 0, tokens * PRED_HEADS, PRED_HEAD_DIM)?,
                view_rows(&ws.k, 0, tokens * PRED_KV_HEADS, PRED_HEAD_DIM)?,
            )
        };
        let q_norm_w = weights.get(ctx, &format!("{p}.self_attn.q_norm.w"))?;
        let k_norm_w = weights.get(ctx, &format!("{p}.self_attn.k_norm.w"))?;
        let mut q_normed = view_rows(&ws.q_normed, 0, tokens * PRED_HEADS, PRED_HEAD_DIM)?;
        let mut k_normed = caches
            .rows(&caches.keys[layer], write_row, tokens)?
            .reshape(Shape::new(vec![tokens * PRED_KV_HEADS, PRED_HEAD_DIM]))?;
        // Norm + rope, three ways: with the pair switch on, q and k in one
        // launch; with only the rope switch on, one launch per side; off, the
        // rms_norm_into + partial_rope pair per side in the unfused build's
        // order. All are bit-identical, and the k output is the cache row
        // itself, so no separate append follows.
        let (q_heads, k_heads) = if switches.qk_norm_rope && switches.qk_rope_pair {
            ops::qk_norm_rope_pair(
                ctx,
                &q_flat,
                &k_flat,
                &q_norm_w,
                &k_norm_w,
                &mut q_normed,
                &mut k_normed,
                &positions,
                PRED_HEADS,
                PRED_KV_HEADS,
                PRED_HEAD_DIM,
                PRED_HEAD_DIM,
                ROPE_THETA,
                RMS_EPS,
            )
            .map_err(|e| {
                Error::Other(format!("predictor layer {layer} qk norm+rope pair: {e}"))
            })?;
            (
                q_normed.reshape(Shape::new(vec![tokens, PRED_HEADS, PRED_HEAD_DIM]))?,
                k_normed.reshape(Shape::new(vec![tokens, PRED_KV_HEADS, PRED_HEAD_DIM]))?,
            )
        } else if switches.qk_norm_rope {
            ops::qk_norm_rope(
                ctx,
                &q_flat,
                &q_norm_w,
                &mut q_normed,
                &positions,
                PRED_HEADS,
                PRED_HEAD_DIM,
                PRED_HEAD_DIM,
                ROPE_THETA,
                RMS_EPS,
            )
            .map_err(|e| Error::Other(format!("predictor layer {layer} q norm+rope: {e}")))?;
            ops::qk_norm_rope(
                ctx,
                &k_flat,
                &k_norm_w,
                &mut k_normed,
                &positions,
                PRED_KV_HEADS,
                PRED_HEAD_DIM,
                PRED_HEAD_DIM,
                ROPE_THETA,
                RMS_EPS,
            )
            .map_err(|e| Error::Other(format!("predictor layer {layer} k norm+rope: {e}")))?;
            (
                q_normed.reshape(Shape::new(vec![tokens, PRED_HEADS, PRED_HEAD_DIM]))?,
                k_normed.reshape(Shape::new(vec![tokens, PRED_KV_HEADS, PRED_HEAD_DIM]))?,
            )
        } else {
            rms_norm_into(ctx, &q_flat, &q_norm_w, &mut q_normed)?;
            rms_norm_into(ctx, &k_flat, &k_norm_w, &mut k_normed)?;
            let q_heads = q_normed.reshape(Shape::new(vec![tokens, PRED_HEADS, PRED_HEAD_DIM]))?;
            let k_heads =
                k_normed.reshape(Shape::new(vec![tokens, PRED_KV_HEADS, PRED_HEAD_DIM]))?;
            ops::partial_rope(ctx, &q_heads, &positions, PRED_HEAD_DIM, ROPE_THETA)
                .map_err(|e| Error::Other(format!("predictor layer {layer} q rope: {e}")))?;
            ops::partial_rope(ctx, &k_heads, &positions, PRED_HEAD_DIM, ROPE_THETA)
                .map_err(|e| Error::Other(format!("predictor layer {layer} k rope: {e}")))?;
            (q_heads, k_heads)
        };

        let k_cache = caches.attend_view(&caches.keys[layer], kv_len)?;
        let v_cache = caches.attend_view(&caches.values[layer], kv_len)?;
        let mut out_heads = view_rows(&ws.attn_out, 0, tokens * PRED_HEADS, PRED_HEAD_DIM)?
            .reshape(Shape::new(vec![1, tokens, PRED_HEADS, PRED_HEAD_DIM]))?;
        {
            let q_attn = q_heads.reshape(Shape::new(vec![1, tokens, PRED_HEADS, PRED_HEAD_DIM]))?;
            if fast_pred_attn_enabled() && tokens <= 2 && kv_len <= 16 {
                ops::tiny_attention_bf16(
                    ctx,
                    &q_attn,
                    &k_cache,
                    &v_cache,
                    &out_heads,
                    tokens,
                    kv_len,
                    1.0 / (PRED_HEAD_DIM as f32).sqrt(),
                    true,
                )
                .map_err(|e| {
                    Error::Other(format!(
                        "predictor layer {layer} tiny attention ({tokens} q, {kv_len} kv): {e}"
                    ))
                })?;
            } else {
                let args = KvCacheAttentionArgs::new(&q_attn, &k_cache, &v_cache, &mut out_heads);
                ops::kv_cache_attention(ctx, args).map_err(|e| {
                    Error::Other(format!(
                        "predictor layer {layer} attention ({tokens} q, {kv_len} kv): {e}"
                    ))
                })?;
            }
        }
        let attn_flat = view_rows(&ws.attn_out, 0, tokens, PRED_HEADS * PRED_HEAD_DIM)?;
        let ow = weights.get(ctx, &format!("{p}.self_attn.o.w"))?;
        let mut attn_proj = view_rows(&ws.attn_proj, 0, tokens, PRED_HIDDEN)?;
        gemm_into(ctx, &attn_flat, &ow, &mut attn_proj)?;
        let next = view_rows(&ws.hidden[(cur + 1) % 2], 0, tokens, PRED_HIDDEN)?;
        let pln_w = weights.get(ctx, &format!("{p}.post_attention_layernorm.w"))?;
        let mut normed2 = view_rows(&ws.normed2, 0, tokens, PRED_HIDDEN)?;
        residual_add_norm_into(ctx, &attn_proj, &residual, &next, &pln_w, &mut normed2)?;
        cur = (cur + 1) % 2;

        let residual2 = view_rows(&ws.hidden[cur], 0, tokens, PRED_HIDDEN)?;
        let guw = weights.get(ctx, &format!("{p}.mlp.gate_up.w"))?;
        let dw = weights.get(ctx, &format!("{p}.mlp.down.w"))?;
        let inner = view_rows(&ws.inner, 0, tokens, PRED_INTER)?;
        let mut fused_swiglu = false;
        if bf16_swiglu_fuse_enabled()
            && tokens == 1
            && super::tiled::find(&guw).is_none()
        {
            match ops::gemv_stream_swiglu(ctx, &guw, &normed2, &inner, PRED_INTER, 1.0) {
                Ok(()) => fused_swiglu = true,
                Err(error) => {
                    return Err(Error::Other(format!(
                        "predictor layer {layer} fused swiglu gemv: {error}"
                    )));
                }
            }
        }
        if !fused_swiglu {
            let mut fused = view_rows(&ws.fused, 0, tokens, 2 * PRED_INTER)?;
            gemm_into(ctx, &normed2, &guw, &mut fused)?;
            ops::swiglu_into(ctx, &fused, &inner)
                .map_err(|e| Error::Other(format!("predictor layer {layer} swiglu: {e}")))?;
        }
        let mut outer = view_rows(&ws.outer, 0, tokens, PRED_HIDDEN)?;
        gemm_into(ctx, &inner, &dw, &mut outer)?;
        let mut next2 = view_rows(&ws.hidden[(cur + 1) % 2], 0, tokens, PRED_HIDDEN)?;
        if layer + 1 < PRED_LAYERS {
            let next_iln = weights.get(
                ctx,
                &format!("predictor.layers.{}.input_layernorm.w", layer + 1),
            )?;
            residual_add_norm_into(ctx, &outer, &residual2, &next2, &next_iln, &mut normed)?;
        } else {
            add_into(ctx, &residual2, &outer, &mut next2)?;
        }
        cur = (cur + 1) % 2;
    }
    if cur != 0 {
        return Err(Error::Other(
            "code predictor layer count must leave the output in hidden[0]".into(),
        ));
    }
    Ok(())
}

/// Final norm + per-codebook head + device argmax (or official sampling when
/// enabled), then the code into `codes[group + 1]`. The head reads the row the
/// step predicted from: the last row of the run (row 1 for the 2-row prefix,
/// row 0 for a single step).
fn head_to_code(
    ctx: &Context,
    weights: &mut Weights,
    ws: &mut PredictorWorkspace,
    tokens: usize,
    group: usize,
    sampling: &SamplingState,
) -> Result<()> {
    let norm_w = weights.get(ctx, "predictor.norm.w")?;
    let hidden = view_rows(&ws.hidden[0], 0, tokens, PRED_HIDDEN)?;
    let mut normed = view_rows(&ws.final_norm, 0, tokens, PRED_HIDDEN)?;
    rms_norm_into(ctx, &hidden, &norm_w, &mut normed)?;

    let last = view_rows(&ws.final_norm, tokens - 1, 1, PRED_HIDDEN)?;
    let head = weights.get(ctx, &format!("predictor.head.{group}.w"))?;
    let mut logits = view_rows(&ws.logits, tokens - 1, 1, PRED_VOCAB)?;
    gemm_into(ctx, &last, &head, &mut logits)?;
    let dst = view_i32(&ws.codes, group + 1, 1)?;
    if sampling::predictor_sample_enabled() {
        sampling::sample_predictor(ctx, &logits, sampling, &dst)
            .map_err(|e| Error::Other(format!("predictor head {group} sample: {e}")))?;
    } else {
        ops::argmax(ctx, ArgmaxArgs::new(&logits, &dst))
            .map_err(|e| Error::Other(format!("predictor head {group} argmax: {e}")))?;
    }
    Ok(())
}

/// `[1, TXT_HIDDEN]` row of `table` gathered by `codes[code_slot]` into
/// `smtp_in` row `row`. Both the prefix and the single-row steps use row 1:
/// row 0 must hold this frame's talker hidden for every traversal of the
/// graph, so no step may overwrite it.
fn embed_into_smtp(
    ctx: &Context,
    table: &Tensor,
    codes: &Tensor,
    smtp_in: &Tensor,
    code_slot: usize,
    row: usize,
) -> Result<()> {
    let table_buffer = CudaBuffer::from_tensor(table).map_err(Error::Cuda)?;
    let codes_view = view_i32(codes, code_slot, 1)?;
    let ids = CudaBuffer::from_tensor(&codes_view)
        .map_err(Error::Cuda)?
        .address();
    let dst = view_rows(smtp_in, row, 1, TXT_HIDDEN)?;
    let out = CudaBuffer::from_tensor(&dst).map_err(Error::Cuda)?;
    ops::embedding::lookup_into(ctx, DTYPE, &table_buffer, ids, &out, TXT_HIDDEN, 1)
        .map_err(|e| Error::Other(format!("predictor code {code_slot} embedding: {e}")))
}

/// Two-row prefix: row 0 = talker hidden (already in `smtp_in` from
/// `set_frame`), row 1 = code 0's embedding, then the 2-row projection /
/// layer pass and the first head.
fn prefix(
    ctx: &Context,
    weights: &mut Weights,
    caches: &PredictorCaches,
    ws: &mut PredictorWorkspace,
    sampling: &SamplingState,
) -> Result<()> {
    let table = weights.get(ctx, "codec.embed.w")?;
    embed_into_smtp(ctx, &table, &ws.codes, &ws.smtp_in, 0, 1)?;

    smtp_into(ctx, weights, ws, 2, 0)?;
    predictor_layers(ctx, weights, caches, ws, 2, 0)?;
    head_to_code(ctx, weights, ws, 2, 0, sampling)
}

/// One single-row step `group` (1..14): embed `codes[group]`, project, run
/// the 5 layers writing row `group + 1`, predict into `codes[group + 1]`.
fn group_step(
    ctx: &Context,
    weights: &mut Weights,
    caches: &PredictorCaches,
    ws: &mut PredictorWorkspace,
    group: usize,
    sampling: &SamplingState,
) -> Result<()> {
    let table = weights.get(ctx, &format!("predictor.embed.{}.w", group - 1))?;
    embed_into_smtp(ctx, &table, &ws.codes, &ws.smtp_in, group, 1)?;
    smtp_into(ctx, weights, ws, 1, 1)?;
    predictor_layers(ctx, weights, caches, ws, 1, group + 1)?;
    head_to_code(ctx, weights, ws, 1, group, sampling)
}

/// One frame's code-predictor pass: 15 codes on the device into
/// `codes[1..16]`. `codes[0]` and the hidden in `smtp_in` row 0 must
/// already be published; all 16 KV rows are overwritten, so nothing depends
/// on a clear.
pub(crate) fn predictor_body(
    ctx: &Context,
    weights: &mut Weights,
    caches: &PredictorCaches,
    ws: &mut PredictorWorkspace,
    sampling: &SamplingState,
) -> Result<()> {
    prefix(ctx, weights, caches, ws, sampling)?;
    for group in 1..PRED_GROUPS {
        group_step(ctx, weights, caches, ws, group, sampling)?;
    }
    Ok(())
}

/// Run one segment eagerly, synchronize, and record its wall time (ms).
fn timed<T>(ctx: &Context, segments: &mut Vec<f64>, run: impl FnOnce() -> Result<T>) -> Result<T> {
    let start = Instant::now();
    let value = run()?;
    ctx.synchronize().map_err(Error::Cuda)?;
    segments.push(start.elapsed().as_secs_f64() * 1e3);
    Ok(value)
}

/// Eager per-step timing of the same arithmetic as [`predictor_body`]: one
/// synchronize after the prefix and after each of the 14 single-row steps.
/// 15 segments, milliseconds each. Profiling only — never used in a graph.
pub(crate) fn predictor_body_timed(
    ctx: &Context,
    weights: &mut Weights,
    caches: &PredictorCaches,
    ws: &mut PredictorWorkspace,
    sampling: &SamplingState,
) -> Result<Vec<f64>> {
    let mut segments = Vec::with_capacity(PRED_GROUPS);
    timed(ctx, &mut segments, || {
        prefix(ctx, weights, caches, ws, sampling)
    })?;
    for group in 1..PRED_GROUPS {
        timed(ctx, &mut segments, || {
            group_step(ctx, weights, caches, ws, group, sampling)
        })?;
    }
    Ok(segments)
}

/// One frame's per-step logits margins: identical arithmetic to
/// [`predictor_body`], but each step's `[PRED_VOCAB]` logits row is read back
/// so the caller can see whether a reference code differs from the argmax by
/// a tie or by a real margin. Per step tuple:
/// `(device code, top1 index, top1 value, top2 value, reference value,
/// device value, tie count)`. Debug only — synchronizes per step.
pub(crate) fn predictor_margins(
    ctx: &Context,
    weights: &mut Weights,
    caches: &PredictorCaches,
    ws: &mut PredictorWorkspace,
    sampling: &SamplingState,
    reference: &[i32],
) -> Result<Vec<(i32, i32, f32, f32, f32, f32, usize)>> {
    if reference.len() != PRED_GROUPS {
        return Err(Error::Other(format!(
            "predictor margins: reference len {}, expected {PRED_GROUPS}",
            reference.len()
        )));
    }
    let margin =
        |row: &[bf16], group: usize, device: i32| -> Result<(i32, f32, f32, f32, f32, usize)> {
            let mut top1 = (0usize, f32::NEG_INFINITY);
            let mut top2 = f32::NEG_INFINITY;
            for (index, value) in row.iter().enumerate() {
                let value = value.to_f32();
                if value > top1.1 {
                    top2 = top1.1;
                    top1 = (index, value);
                } else if value > top2 {
                    top2 = value;
                }
            }
            let reference_code = reference[group];
            let reference_value = row
                .get(reference_code as usize)
                .map(|value| value.to_f32())
                .ok_or_else(|| {
                    Error::Other(format!(
                        "predictor margins: reference code {reference_code} outside vocab {}",
                        row.len()
                    ))
                })?;
            let ties = row.iter().filter(|value| value.to_f32() == top1.1).count();
            let device_value = row
                .get(device as usize)
                .map(|value| value.to_f32())
                .unwrap_or(f32::NAN);
            Ok((
                top1.0 as i32,
                top1.1,
                top2,
                reference_value,
                device_value,
                ties,
            ))
        };
    let read_logits = |ws: &PredictorWorkspace, tokens: usize| -> Result<Vec<bf16>> {
        let row = view_rows(&ws.logits, tokens - 1, 1, PRED_VOCAB)?;
        transfers::to_cpu(&row)
            .map_err(|e| Error::Other(format!("predictor margins logits read: {e}")))?
            .as_bf16()
            .map(|values| values.to_vec())
            .map_err(|e| Error::Other(format!("predictor margins logits bf16: {e}")))
    };

    let mut out_margins = Vec::with_capacity(PRED_GROUPS);
    prefix(ctx, weights, caches, ws, sampling)?;
    let device = id_to_host(ctx, &view_i32(&ws.codes, 1, 1)?)?;
    let (top1, top1_val, top2, ref_val, device_val, ties) =
        margin(&read_logits(ws, 2)?, 0, device)?;
    out_margins.push((device, top1, top1_val, top2, ref_val, device_val, ties));

    for group in 1..PRED_GROUPS {
        group_step(ctx, weights, caches, ws, group, sampling)?;
        let device = id_to_host(ctx, &view_i32(&ws.codes, group + 1, 1)?)?;
        let (top1, top1_val, top2, ref_val, device_val, ties) =
            margin(&read_logits(ws, 1)?, group, device)?;
        out_margins.push((device, top1, top1_val, top2, ref_val, device_val, ties));
    }
    Ok(out_margins)
}

/// One captured frame: the 15-code pass plus its replay entry.
pub(crate) struct PredictorGraph {
    phase: PreparedPhase,
}

impl PredictorGraph {
    /// Publish the rope table, then prepare + capture one frame. The
    /// prepare traversal runs the frame for real, so `ws` must already hold
    /// a published frame (`set_frame`) and every weight the body touches
    /// must be uploaded (see `Weights::ensure_predictor_uploaded`).
    pub(crate) fn capture(
        ctx: &Context,
        weights: &mut Weights,
        caches: &PredictorCaches,
        ws: &mut PredictorWorkspace,
        sampling: &SamplingState,
    ) -> Result<Self> {
        ws.publish_positions(ctx)?;
        let session = ExecutionSession::with_capacity(PREDICTOR_WORKSPACE_BYTES, ctx.device_id())?;
        let phase = PreparedPhase::prepare_and_capture(ctx, session, || {
            predictor_body(ctx, weights, caches, ws, sampling)
        })?;
        let nodes = phase.node_count().unwrap_or(0);
        let used = phase.workspace_used();
        let capacity = phase.workspace_capacity().max(1);
        eprintln!(
            "[qwen3-tts] predictor graph captured: {nodes} nodes, workspace {used}/{capacity} bytes ({}%)",
            used * 100 / capacity
        );
        Ok(Self { phase })
    }

    pub(crate) fn replay(&self) -> Result<()> {
        self.phase.replay()
    }
}

/// Persistent code-predictor state: KV caches, fixed-address workspace, and
/// the captured frame graph (built lazily on the first step).
pub(crate) struct PredictorState {
    pub(crate) caches: PredictorCaches,
    pub(crate) ws: PredictorWorkspace,
    pub(crate) graph: Option<PredictorGraph>,
    /// Code-predictor sampling state (fixed addresses baked into the frame
    /// graph), independent of the talker's sampling state.
    pub(crate) sampling: SamplingState,
}

impl PredictorState {
    pub(crate) fn alloc(ctx: &Context) -> Result<Self> {
        let ws = PredictorWorkspace::alloc(ctx)?;
        ws.publish_positions(ctx)?;
        Ok(Self {
            caches: PredictorCaches::alloc(ctx)?,
            ws,
            graph: None,
            sampling: SamplingState::alloc(ctx, PRED_VOCAB)?,
        })
    }
}
