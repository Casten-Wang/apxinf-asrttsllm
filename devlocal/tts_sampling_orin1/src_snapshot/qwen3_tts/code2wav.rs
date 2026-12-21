//! Qwen3-TTS speech tokenizer code2wav decoder: split RVQ, causal
//! pre-transformer, transposed-conv upsampling and the HiFi-style decoder,
//! BF16 on apxinf-cuda-new.
//!
//! Every stage reproduces the reference's per-operator BF16 rounding: one
//! rounding per torch operator call, with the bias folded only where the
//! reference folds it (convolution, `Linear`, and the `gemm_bias` epilogue
//! all write `round(acc + bias)`).
//!
//! Layout: every activation lives in a rank-2 `[rows, channels]` buffer and
//! reaches the rank-3 operators through zero-copy `reshape`
//! (`[1, rows, channels]` for convolution, `[rows, heads, head_dim]` for
//! rope and attention). Causal convolution pads symmetrically and consumes a
//! prefix view, which is exactly the reference's left fill plus zero extra
//! padding at stride 1; transposed convolution writes the full
//! `(rows - 1) * stride + kernel` window and slices `rows * stride`.

use std::cell::RefCell;
use std::path::Path;
use std::sync::Arc;

use apxinf_core::{DType, Error, Result, Shape, Tensor};
use apxinf_cuda_new::ops::pointwise::gelu_exact;
use apxinf_cuda_new::ops::{
    self, Conv1dArgs, Conv1dSemantic, GemmArgs, GemmBiasArgs, GemmWeightLayout, NormArgs,
};
use apxinf_cuda_new::{
    CudaBuffer, CudaContext as Context, ExecutionSession, GraphWorkspace, PreparedPhase,
};

use super::code2wav_config::*;
use super::code2wav_dump::{read_f32, Tap};
use super::code2wav_weights::{Weights, DTYPE};
use super::decoder::view_rows;

fn alloc(ctx: &Context, dims: &[usize]) -> Result<Tensor> {
    ctx.allocate_output(Shape::new(dims.to_vec()), DTYPE)
}

fn gemm_kn(ctx: &Context, a: &Tensor, w: &Tensor, out: &mut Tensor) -> Result<()> {
    ops::gemm(ctx, GemmArgs::new(a, w, out)).map_err(|error| {
        Error::Other(format!(
            "code2wav gemm {:?} x {:?}: {error}",
            a.shape().dims(),
            w.shape().dims()
        ))
    })
}

/// `out = round(a @ w + bias)` with the checkpoint's `[n, k]` weight layout.
fn gemm_major(
    ctx: &Context,
    a: &Tensor,
    w: &Tensor,
    bias: &Tensor,
    out: &mut Tensor,
) -> Result<()> {
    let mut gemm = GemmArgs::new(a, w, out);
    gemm.weight_layout = GemmWeightLayout::OutputMajor;
    ops::gemm_bias(ctx, GemmBiasArgs { gemm, bias }).map_err(|error| {
        Error::Other(format!(
            "code2wav gemm_bias {:?} x {:?}: {error}",
            a.shape().dims(),
            w.shape().dims()
        ))
    })
}

#[allow(clippy::too_many_arguments)]
fn conv(
    ctx: &Context,
    semantic: Conv1dSemantic,
    input: &Tensor,
    weight: &Tensor,
    bias: Option<&Tensor>,
    stride: usize,
    padding: usize,
    dilation: usize,
    groups: usize,
    out: &mut Tensor,
) -> Result<()> {
    let out_channels = out.shape().dims()[2];
    let mut args = Conv1dArgs::new(semantic, input, weight, out);
    args.direct_channel_last =
        matches!(semantic, Conv1dSemantic::Conv1d) || out_channels > 1;
    args.stride = stride;
    args.padding = padding;
    args.dilation = dilation;
    args.groups = groups;
    ops::conv1d(ctx, args).map_err(|error| {
        Error::Other(format!(
            "code2wav conv {semantic:?} input={:?} weight={:?} stride={stride} padding={padding} dilation={dilation} groups={groups}: {error}",
            input.shape().dims(),
            weight.shape().dims()
        ))
    })?;
    match bias {
        Some(bias) => {
            let rows = out.shape().dims()[1];
            let flat = out.reshape(Shape::new(vec![rows, out_channels]))?;
            ops::elementwise_add_bias(ctx, &flat, bias, &flat).map_err(|error| {
                Error::Other(format!(
                    "code2wav conv bias {semantic:?} rows={rows} cols={out_channels}: {error}"
                ))
            })
        }
        None => Ok(()),
    }
}

/// Causal convolution: `padding = (kernel - 1) * dilation` on both sides, then
/// the `[0, rows)` prefix, which equals the reference's left fill at stride 1.
#[allow(clippy::too_many_arguments)]
fn causal_conv(
    ctx: &Context,
    input: &Tensor,
    weight: &Tensor,
    bias: Option<&Tensor>,
    rows: usize,
    in_channels: usize,
    out_channels: usize,
    dilation: usize,
    kernel: usize,
    groups: usize,
) -> Result<Tensor> {
    let padding = dilation * (kernel - 1);
    let padded = rows + padding;
    let full = alloc(ctx, &[padded, out_channels])?;
    let source = input.reshape(Shape::new(vec![1, rows, in_channels]))?;
    let mut destination = full.reshape(Shape::new(vec![1, padded, out_channels]))?;
    conv(
        ctx,
        Conv1dSemantic::Conv1d,
        &source,
        weight,
        bias,
        1,
        padding,
        dilation,
        groups,
        &mut destination,
    )?;
    view_rows(&full, 0, rows, out_channels)
}

/// Transposed convolution upsampling `rows -> rows * stride` with the
/// reference's right-hand cut (`kernel - stride` columns dropped).
#[allow(clippy::too_many_arguments)]
fn transpose_conv(
    ctx: &Context,
    input: &Tensor,
    weight: &Tensor,
    bias: Option<&Tensor>,
    rows: usize,
    in_channels: usize,
    out_channels: usize,
    stride: usize,
    kernel: usize,
) -> Result<Tensor> {
    let full_rows = (rows - 1) * stride + kernel;
    let full = alloc(ctx, &[full_rows, out_channels])?;
    let source = input.reshape(Shape::new(vec![1, rows, in_channels]))?;
    let mut destination = full.reshape(Shape::new(vec![1, full_rows, out_channels]))?;
    conv(
        ctx,
        Conv1dSemantic::ConvTranspose1d,
        &source,
        weight,
        bias,
        stride,
        0,
        1,
        1,
        &mut destination,
    )?;
    view_rows(&full, 0, rows * stride, out_channels)
}

/// Bias-free 1x1 convolution over channel-last buffers, written in place.
fn project(
    ctx: &Context,
    input: &Tensor,
    weight: &Tensor,
    rows: usize,
    in_channels: usize,
    out_channels: usize,
    out: &mut Tensor,
) -> Result<()> {
    let source = input.reshape(Shape::new(vec![1, rows, in_channels]))?;
    let mut destination = out.reshape(Shape::new(vec![1, rows, out_channels]))?;
    let mut args = Conv1dArgs::new(Conv1dSemantic::Conv1d, &source, weight, &mut destination);
    args.direct_channel_last = true;
    ops::conv1d(ctx, args)
        .map_err(|error| Error::Other(format!("code2wav 1x1 projection: {error}")))
}

fn rms_norm(ctx: &Context, input: &Tensor, weight: &Tensor, out: &Tensor) -> Result<()> {
    ops::norm(ctx, NormArgs::rms(input, weight, out, RMS_EPS))
        .map_err(|error| Error::Other(format!("code2wav rms norm: {error}")))
}

fn layer_norm(
    ctx: &Context,
    input: &Tensor,
    weight: &Tensor,
    bias: &Tensor,
    out: &Tensor,
) -> Result<()> {
    ops::norm(
        ctx,
        NormArgs::layer(input, weight, bias, out, LAYER_NORM_EPS),
    )
    .map_err(|error| Error::Other(format!("code2wav layer norm: {error}")))
}

fn add(ctx: &Context, a: &Tensor, b: &Tensor, out: &Tensor) -> Result<()> {
    ops::elementwise_add(ctx, a, b, out)
        .map_err(|error| Error::Other(format!("code2wav add: {error}")))
}

fn channel_scale(ctx: &Context, input: &Tensor, gamma: &Tensor, out: &Tensor) -> Result<()> {
    ops::channel_scale(ctx, input, gamma, out)
        .map_err(|error| Error::Other(format!("code2wav channel scale: {error}")))
}

fn channel_scale_add(
    ctx: &Context,
    input: &Tensor,
    gamma: &Tensor,
    residual: &Tensor,
    out: &Tensor,
) -> Result<()> {
    ops::channel_scale_add(ctx, input, gamma, residual, out)
        .map_err(|error| Error::Other(format!("code2wav channel scale add: {error}")))
}

fn silu_mul_split(ctx: &Context, combined: &Tensor, out: &Tensor) -> Result<()> {
    ops::silu_mul_split(ctx, combined, out)
        .map_err(|error| Error::Other(format!("code2wav silu mul split: {error}")))
}

fn snake(ctx: &Context, input: &Tensor, alpha: &Tensor, beta: &Tensor, out: &Tensor) -> Result<()> {
    ops::snake_beta(ctx, input, alpha, beta, out)
        .map_err(|error| Error::Other(format!("code2wav snake beta: {error}")))
}

fn snake_bias(
    ctx: &Context,
    input: &Tensor,
    bias: &Tensor,
    alpha: &Tensor,
    beta: &Tensor,
    out: &Tensor,
) -> Result<()> {
    ops::snake_beta_bias(ctx, input, bias, alpha, beta, out).map_err(|error| {
        Error::Other(format!("code2wav snake beta bias: {error}"))
    })
}

fn add_bias_residual(
    ctx: &Context,
    residual: &Tensor,
    current: &Tensor,
    bias: &Tensor,
    out: &Tensor,
) -> Result<()> {
    ops::add_bias_residual(ctx, residual, current, bias, out).map_err(|error| {
        Error::Other(format!("code2wav add bias residual: {error}"))
    })
}

fn add_bias_residual2(
    ctx: &Context,
    residual: &Tensor,
    current: &Tensor,
    residual_bias: &Tensor,
    current_bias: &Tensor,
    out: &Tensor,
) -> Result<()> {
    ops::add_bias_residual2(ctx, residual, current, residual_bias, current_bias, out)
        .map_err(|error| Error::Other(format!("code2wav add bias residual2: {error}")))
}

#[allow(clippy::too_many_arguments)]
fn add_bias_residual_snake(
    ctx: &Context,
    residual: &Tensor,
    current: &Tensor,
    residual_bias: &Tensor,
    current_bias: Option<&Tensor>,
    alpha: &Tensor,
    beta: &Tensor,
    residual_out: Option<&Tensor>,
    out: &Tensor,
) -> Result<()> {
    ops::add_bias_residual_snake(
        ctx,
        residual,
        current,
        residual_bias,
        current_bias,
        alpha,
        beta,
        residual_out,
        out,
    )
    .map_err(|error| Error::Other(format!("code2wav add bias residual snake: {error}")))
}

fn view(tensor: &Tensor, dims: &[usize]) -> Result<Tensor> {
    tensor
        .reshape(Shape::new(dims.to_vec()))
        .map_err(|error| Error::Other(format!("code2wav reshape {dims:?}: {error}")))
}

fn upload_i32(ctx: &Context, values: &[i32], dims: &[usize]) -> Result<Tensor> {
    let tensor = ctx.allocate_output(Shape::new(dims.to_vec()), DType::I32)?;
    let mut bytes = Vec::with_capacity(values.len() * 4);
    for value in values {
        bytes.extend_from_slice(&value.to_le_bytes());
    }
    let buffer = CudaBuffer::from_tensor(&tensor).map_err(Error::Cuda)?;
    buffer
        .copy_from_host_on(&bytes, ctx.stream())
        .map_err(|error| Error::Other(format!("code2wav i32 upload: {error}")))?;
    Ok(tensor)
}

/// Row `row` of a device `[rows, cols]` I32 tensor as a `[cols]` view.
fn i32_row(tensor: &Tensor, row: usize, cols: usize) -> Result<Tensor> {
    let buffer = CudaBuffer::from_tensor(tensor).map_err(Error::Cuda)?;
    let view = buffer
        .view(row * cols * 4, cols * 4)
        .map_err(|error| Error::Other(format!("code2wav i32 row view: {error}")))?;
    view.as_tensor(Shape::new(vec![cols]), DType::I32)
        .map_err(|error| Error::Other(format!("code2wav i32 row tensor: {error}")))
}

/// Stage names accepted by `--stop-after`, in forward order.
pub const STAGES: [&str; 12] = [
    "s0-quantizer",
    "s1-pre-conv",
    "s2-pre-transformer",
    "s3-upsample-0",
    "s4-upsample-1",
    "s5-decoder-0",
    "s6-decoder-1",
    "s7-decoder-2",
    "s8-decoder-3",
    "s9-decoder-4",
    "s10-decoder-5",
    "s11-decoder-6",
];

fn halts(tap: &Option<&mut Tap>, stage: &str) -> bool {
    tap.as_deref().is_some_and(|sink| sink.halt(stage))
}

macro_rules! capture {
    ($sink:expr, $ctx:expr, $name:expr, $tensor:expr) => {{
        if let Some(sink) = $sink.as_deref_mut() {
            sink.capture($ctx, $name, $tensor)?;
        }
    }};
}

/// Window sizes the codec keeps a captured graph for. A request pads up to the
/// next bucket and the caller drops the tail samples, so a new utterance length
/// never captures a new graph.
const CODEC_BUCKETS: [usize; 4] = [4, 16, 48, 96];

/// Pre-captured window sizes, overridable with
/// `APXINF_QWEN3TTS_CODEC_BUCKETS=4,16,48`.
///
/// Each captured window holds a multi-hundred-MiB arena for the whole session
/// (see [`codec_arena_bytes`]), so the 96-frame window alone costs ~1.2 GB.
/// Streaming re-decodes `left_context + stream_frames` frames per window, so a
/// deployment that never emits long windows can drop the largest entries. A
/// window beyond the last entry is still served: it rounds up to the next
/// multiple of that entry and is captured on demand.
fn codec_buckets() -> Vec<usize> {
    use std::sync::OnceLock;
    static BUCKETS: OnceLock<Vec<usize>> = OnceLock::new();
    BUCKETS
        .get_or_init(|| {
            let parsed: Option<Vec<usize>> = std::env::var("APXINF_QWEN3TTS_CODEC_BUCKETS")
                .ok()
                .and_then(|raw| {
                    let mut out = Vec::new();
                    for part in raw.split(',') {
                        let value = part.trim().parse::<usize>().ok()?;
                        if value > 0 {
                            out.push(value);
                        }
                    }
                    out.sort_unstable();
                    out.dedup();
                    (!out.is_empty()).then_some(out)
                });
            parsed.unwrap_or_else(|| CODEC_BUCKETS.to_vec())
        })
        .clone()
}

/// Hard ceiling on a captured codec window. The arena grows ~12 MiB per
/// frame, so an unclamped round-up past this would reserve multiple GB.
const MAX_CODEC_WINDOW: usize = 256;

fn bucket_frames(frames: usize) -> usize {
    let buckets = codec_buckets();
    let padded = buckets
        .iter()
        .copied()
        .find(|bucket| *bucket >= frames)
        .unwrap_or_else(|| {
            let largest = *buckets.last().expect("codec_buckets is never empty");
            frames.div_ceil(largest) * largest
        });
    // A window longer than the last bucket used to round up without a bound:
    // 216 frames rounded to 288 and reserved ~3.5 GB for one graph.
    padded.min(MAX_CODEC_WINDOW)
}

/// Arena for one captured codec forward. A pinning prepare keeps every
/// intermediate alive until capture ends, so the peak grows with the window:
/// measured ~12 MiB per frame, plus slack.
fn codec_arena_bytes(frames: usize) -> usize {
    let bytes = frames * 12 * 1024 * 1024 + 40 * 1024 * 1024;
    bytes.div_ceil(8 * 1024 * 1024) * 8 * 1024 * 1024
}

/// Bucket whose arena the resident codec graphs share.
///
/// Before this, every captured window owned a private arena, so the resident
/// set `{4, 16, 48}` of the streaming runner held 88 + 232 + 616 = 936 MiB of
/// device memory at once. The three graphs replay strictly one at a time and
/// each one's output is read back to host (which synchronizes the stream)
/// before the next replay, so they can share one block instead.
///
/// The streaming path emits `emit_window + CODEC_LEFT_CONTEXT` frames per
/// window and `APXINF_QWEN3TTS_MAX_WINDOW` pins the emit window at 16, so every
/// window the TTS runner requests lands in the 48-frame bucket: the first
/// windows round down to 4/16, and every steady-state and tail window is 41
/// frames. Sharing across that set keeps the largest arena and drops the other
/// two, which is the 936 -> 616 MiB saving.
///
/// A window that buckets above this ceiling still works: it captures a private
/// arena exactly the way every graph did before, so a configuration that needs
/// the 96/192/256 buckets keeps its old behaviour and old cost.
///
/// `APXINF_QWEN3TTS_CODEC_SHARED_BUCKET=0` turns sharing off, which restores one
/// private arena per captured window for A/B measurement.
fn shared_bucket() -> Option<usize> {
    use std::sync::OnceLock;
    static BUCKET: OnceLock<Option<usize>> = OnceLock::new();
    *BUCKET.get_or_init(|| {
        let raw = std::env::var("APXINF_QWEN3TTS_CODEC_SHARED_BUCKET").ok();
        match raw.as_deref().map(str::trim) {
            // Unset or empty keeps the default; only an explicit number decides,
            // and an explicit 0 turns sharing off for A/B measurement.
            None | Some("") => Some(48),
            Some(text) => text.parse::<usize>().ok().filter(|value| *value > 0),
        }
    })
}

/// Arena this decoder hands to every capture, allocated once.
///
/// `None` disables sharing, and a graph whose own arena would not fit also gets
/// a private block, so no capture ever runs against an undersized arena.
fn shared_arena_bytes() -> Option<usize> {
    shared_bucket().map(codec_arena_bytes)
}

/// Captured codec graphs are ~0.04-0.6 GiB of workspace each. An utterance
/// touches {4,16,48} with the emit window pinned at 16: the first and last
/// chunks round down to the 4/16 buckets, and every steady-state window
/// (16 + 25 context = 41 frames) lands in the 48 bucket. Three covers that set
/// with no eviction, so no request ever pays a re-capture. A cap of 4 kept
/// {16,48,96,192} resident (~4.3 GiB) and 2 was measured to thrash: TTFA went
/// 474 -> 1208 ms because each turn re-captured the evicted bucket.
const MAX_CODEC_GRAPHS: usize = 3;

/// `APXINF_QWEN3TTS_CODEC_GRAPHS` bounds how many captured windows stay
/// resident. Each holds its own arena, so even the default 2 costs >1 GB.
fn max_codec_graphs() -> usize {
    use std::sync::OnceLock;
    static MAX: OnceLock<usize> = OnceLock::new();
    *MAX.get_or_init(|| {
        std::env::var("APXINF_QWEN3TTS_CODEC_GRAPHS")
            .ok()
            .and_then(|raw| raw.trim().parse::<usize>().ok())
            .filter(|value| *value > 0)
            .unwrap_or(MAX_CODEC_GRAPHS)
    })
}

/// One captured codec forward for a fixed frame count. Replay replaces the
/// per-operator prepare/synchronize walk that dominated first-audio latency.
struct CodecGraph {
    phase: PreparedPhase,
    indices: DecodeIndices,
    out: Tensor,
}

/// Asynchronous handle to one streaming codec window whose graph replay has
/// been submitted to the decoder stream. `finish` synchronizes that stream,
/// reads the BF16 waveform back to host FP32 and slices out the new frames.
/// Dropping an unfinished handle synchronizes too, so the captured graph's
/// fixed output/indices buffers are never reused while still in flight.
pub struct PendingWindow {
    ctx: Arc<Context>,
    wav: Option<Tensor>,
    context: usize,
    frames: usize,
}

impl PendingWindow {
    pub fn finish(mut self) -> Result<Vec<f32>> {
        let wav = self
            .wav
            .take()
            .ok_or_else(|| Error::Other("code2wav pending window already finished".into()))?;
        let values = read_f32(&self.ctx, &wav)?;
        Ok(values[self.context * TOTAL_UPSAMPLE..self.frames * TOTAL_UPSAMPLE].to_vec())
    }
}

impl Drop for PendingWindow {
    fn drop(&mut self) {
        if self.wav.is_some() {
            let _ = self.ctx.synchronize();
        }
    }
}

pub struct Code2WavDecoder {
    ctx: Arc<Context>,
    weights: RefCell<Weights>,
    device_id: usize,
    graphs: RefCell<std::collections::HashMap<usize, CodecGraph>>,
    graph_order: RefCell<Vec<usize>>,
    /// One arena every captured window sub-allocates from; see
    /// [`shared_arena_bytes`]. Held here only so the block outlives the graphs;
    /// each `PreparedPhase` retains its own view of it.
    shared_arena: RefCell<Option<CudaBuffer>>,
}

impl Code2WavDecoder {
    pub fn load(directory: &Path, device_id: usize, autotune: bool) -> Result<Self> {
        let ctx = Context::new_with_autotune(device_id, autotune).map_err(Error::Cuda)?;
        let weights = Weights::load(directory)?;
        eprintln!(
            "[qwen3-tts] code2wav weights loaded: {} bytes in {} tensors ({} HF keys consumed, {} skipped)",
            weights.total_bytes(),
            weights.tensor_keys(),
            weights.consumed_keys(),
            weights.skipped_keys()
        );
        Ok(Self {
            ctx: Arc::new(ctx),
            weights: RefCell::new(weights),
            device_id,
            graphs: RefCell::new(std::collections::HashMap::new()),
            graph_order: RefCell::new(Vec::new()),
            shared_arena: RefCell::new(None),
        })
    }

    pub fn ctx(&self) -> &Context {
        &self.ctx
    }

    pub fn weights(&self) -> std::cell::RefMut<'_, Weights> {
        self.weights.borrow_mut()
    }

    /// Samples produced by `frames` code frames.
    pub fn samples(&self, frames: usize) -> usize {
        frames * TOTAL_UPSAMPLE
    }

    /// Decode `frames` frames of `codes` (frame-major `[frames * 16]`: code
    /// `q` of frame `t` at index `t * 16 + q`) into a `[samples, 1]` BF16
    /// waveform clamped to `[-1, 1]`.
    pub fn decode(&self, codes: &[i32], frames: usize) -> Result<Tensor> {
        self.decode_tapped(codes, frames, None)
    }

    pub fn decode_tapped(
        &self,
        codes: &[i32],
        frames: usize,
        tap: Option<&mut Tap>,
    ) -> Result<Tensor> {
        if tap.is_some() {
            let mut weights = self.weights.borrow_mut();
            return forward(&self.ctx, &mut weights, codes, frames, tap);
        }
        self.decode_captured(codes, frames)
    }

    /// Rewrite the graph's fixed inputs, then replay its captured traversal.
    fn decode_captured(&self, codes: &[i32], frames: usize) -> Result<Tensor> {
        // A window past the bucket ceiling cannot be captured (its arena would
        // be several GB) and padding down to the ceiling would drop frames, so
        // take the uncaptured path: slower, but correct.
        if frames > MAX_CODEC_WINDOW {
            let mut weights = self.weights.borrow_mut();
            return forward(&self.ctx, &mut weights, codes, frames, None);
        }
        // Zero-padded tail frames are truncated by the caller, and the codec is
        // causal, so padding cannot change the samples the caller keeps.
        let graph_frames = bucket_frames(frames);
        let mut padded: Vec<i32> = Vec::new();
        let graph_codes: &[i32] = if graph_frames == frames {
            codes
        } else {
            padded.extend_from_slice(codes);
            padded.resize(graph_frames * N_Q, 0);
            &padded
        };
        if !self.graphs.borrow().contains_key(&graph_frames) {
            let indices = prepare_indices(&self.ctx, graph_codes, graph_frames)?;
            let slot: RefCell<Option<Tensor>> = RefCell::new(None);
            // Reuse the resident arena when this window fits in it. Each capture
            // still gets its own `GraphWorkspace` over the same block, so its
            // offsets start at zero and its prepare/capture traversals agree;
            // what the graphs share is the bytes, not the free list.
            let needed = codec_arena_bytes(graph_frames);
            let fits = shared_arena_bytes().filter(|shared| needed <= *shared);
            let session = match fits {
                Some(shared) => {
                    let mut arena = self.shared_arena.borrow_mut();
                    if arena.is_none() {
                        *arena = Some(
                            CudaBuffer::alloc(shared, self.device_id).map_err(Error::Cuda)?,
                        );
                    }
                    let view = arena
                        .as_ref()
                        .expect("allocated above")
                        .view(0, shared)
                        .map_err(Error::Cuda)?;
                    ExecutionSession::new_pinning_prepared_buffers(GraphWorkspace::from_storage(
                        view,
                    )?)
                }
                // Sharing disabled, or this window is larger than the shared
                // ceiling: private arena, i.e. the behaviour before sharing.
                None => ExecutionSession::with_capacity_pinning_prepared_buffers(
                    needed,
                    self.device_id,
                )?,
            };
            let phase = {
                let mut weights = self.weights.borrow_mut();
                PreparedPhase::prepare_and_capture(&self.ctx, session, || {
                    let wav =
                        forward_uploaded(&self.ctx, &mut weights, &indices, graph_frames, None)?;
                    *slot.borrow_mut() = Some(wav);
                    Ok(())
                })?
            };
            let out = slot
                .into_inner()
                .ok_or_else(|| Error::Other("code2wav capture produced no output".into()))?;
            eprintln!(
                "[qwen3-tts] codec graph {graph_frames} frames captured: {} nodes, workspace {}/{} bytes",
                phase.node_count().unwrap_or(0),
                phase.workspace_used(),
                phase.workspace_capacity()
            );
            let mut graphs = self.graphs.borrow_mut();
            graphs.insert(graph_frames, CodecGraph { phase, indices, out });
            let mut order = self.graph_order.borrow_mut();
            order.push(graph_frames);
            while order.len() > max_codec_graphs() {
                let victim = order.remove(0);
                graphs.remove(&victim);
            }
        }
        let graphs = self.graphs.borrow();
        let graph = graphs.get(&graph_frames).expect("inserted above");
        rewrite_indices(&self.ctx, &graph.indices, graph_codes, graph_frames)?;
        graph.phase.replay()?;
        Ok(graph.out.clone())
    }

    /// Upload the index tensors one forward reads. A captured forward reuses
    /// them, so the graph carries no H2D copy.
    pub fn upload_indices(&self, codes: &[i32], frames: usize) -> Result<DecodeIndices> {
        prepare_indices(&self.ctx, codes, frames)
    }

    /// Forward over already-uploaded indices; no host copy, capture-safe.
    pub fn decode_indices(&self, indices: &DecodeIndices, frames: usize) -> Result<Tensor> {
        let mut weights = self.weights.borrow_mut();
        forward_uploaded(&self.ctx, &mut weights, indices, frames, None)
    }

    /// Decode one streaming window: `codes` (frame-major) hold `context`
    /// frames of left context followed by the frames to emit. Returns the
    /// samples of the new frames only, so consecutive windows concatenate into
    /// the same waveform `chunked_decode` would produce for the same context
    /// length.
    pub fn decode_window(&self, codes: &[i32], frames: usize, context: usize) -> Result<Vec<f32>> {
        self.decode_window_submit(codes, frames, context)?.finish()
    }

    /// Submit one streaming window without waiting for the decoder stream.
    /// The caller may run other CUDA streams concurrently and must call
    /// [`PendingWindow::finish`] before submitting the next window (or drop it,
    /// which synchronizes the stream).
    pub fn decode_window_submit(
        &self,
        codes: &[i32],
        frames: usize,
        context: usize,
    ) -> Result<PendingWindow> {
        if frames <= context {
            return Err(Error::Other(format!(
                "code2wav window of {frames} frames needs context < frames, got {context}"
            )));
        }
        let wav = self.decode(codes, frames)?;
        Ok(PendingWindow {
            ctx: Arc::clone(&self.ctx),
            wav: Some(wav),
            context,
            frames,
        })
    }

    /// Reference `chunked_decode(300, 25)`: decode each chunk with 25 frames of
    /// left context, then drop the context samples from the output.
    pub fn chunked_decode(&self, codes: &[i32], frames: usize) -> Result<Vec<f32>> {
        if codes.len() != frames * N_Q {
            return Err(Error::Other(format!(
                "code2wav codes length {} does not match {frames} frames x {N_Q}",
                codes.len()
            )));
        }
        let mut samples: Vec<f32> = Vec::with_capacity(self.samples(frames));
        let mut start = 0usize;
        while start < frames {
            let end = (start + CHUNK_SIZE).min(frames);
            let context = if start > LEFT_CONTEXT {
                LEFT_CONTEXT
            } else {
                start
            };
            let begin = start - context;
            let wav = self.decode(&codes[begin * N_Q..end * N_Q], end - begin)?;
            let values = read_f32(&self.ctx, &wav)?;
            let skip = context * TOTAL_UPSAMPLE;
            let keep = (end - begin) * TOTAL_UPSAMPLE;
            samples.extend_from_slice(&values[skip..keep]);
            start = end;
        }
        Ok(samples)
    }
}

/// Fuse codec transformer `silu(gate) * up` into one bit-identical launch
/// (`APXINF_QWEN3TTS_CODEC_SILU_MUL=0` restores the two-launch path).
fn codec_silu_mul_fused() -> bool {
    use std::sync::OnceLock;
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        super::int8_ckpt::env_flag_opt("APXINF_QWEN3TTS_CODEC_SILU_MUL").unwrap_or(true)
    })
}

/// Fold the decoder stem/tconv convolution biases into the downstream Snake
/// and residual-add kernels with the same intermediate bf16 roundings
/// (`APXINF_QWEN3TTS_CODEC_BIAS_FUSE=0` restores the separate bias adds).
fn codec_bias_fuse() -> bool {
    use std::sync::OnceLock;
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        super::int8_ckpt::env_flag_opt("APXINF_QWEN3TTS_CODEC_BIAS_FUSE").unwrap_or(true)
    })
}

/// Fuse each residual-add output into the Snake that consumes it in one
/// launch, keeping the intermediate residual bf16 rounding exact
/// (`APXINF_QWEN3TTS_CODEC_FUSE_SNAKE=0` restores the separate launches).
/// Default ON: r2d PCM gates exact on short/long/xlong; CUPTI short shows
/// codec decoder nodes 74->62 and per-replay decoder T4/T16/T48
/// -74/-239/-723 us (~-1.35 ms per short request); interleaved A/B codec
/// -1.07/-3.10/-3.42 ms short/med/long.
fn codec_fuse_snake() -> bool {
    use std::sync::OnceLock;
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        super::int8_ckpt::env_flag_opt("APXINF_QWEN3TTS_CODEC_FUSE_SNAKE").unwrap_or(true)
    })
}

/// Fused tail k=7 96->1 convolution + bias + clamp. Default off: the scalar
/// accumulation order differs from the cuDNN tensor-core convolution, so the
/// fallback (cuDNN raw convolution plus the bit-exact fused bias/clamp kernel)
/// is the default.
/// (`APXINF_QWEN3TTS_CODEC_DEC6_CUSTOM=1` opts into the fused scalar kernel.)
fn codec_dec6_custom() -> bool {
    use std::sync::OnceLock;
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        super::int8_ckpt::env_flag_opt("APXINF_QWEN3TTS_CODEC_DEC6_CUSTOM").unwrap_or(false)
    })
}

/// Fuse the pre-transformer query/key partial RoPE into one kernel that shares
/// each token's sin/cos table across heads (`APXINF_QWEN3TTS_CODEC_ROPE_PAIR=0`
/// restores the separate launches).
fn codec_rope_pair() -> bool {
    use std::sync::OnceLock;
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        super::int8_ckpt::env_flag_opt("APXINF_QWEN3TTS_CODEC_ROPE_PAIR").unwrap_or(true)
    })
}

/// Fuse `channel_scale` + residual `add` into one launch with the same staged
/// BF16 rounding (`APXINF_QWEN3TTS_CODEC_SCALE_ADD=0` restores two launches).
fn codec_scale_add() -> bool {
    use std::sync::OnceLock;
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        super::int8_ckpt::env_flag_opt("APXINF_QWEN3TTS_CODEC_SCALE_ADD").unwrap_or(true)
    })
}

/// Concatenated QKV GEMM + fused-QKV RoPE/attention and concatenated gate/up
/// GEMM: both change the GEMM N dimension, so they stay opt-in until the PCM
/// gate proves them bit-exact against the library baseline.
fn codec_qkv_fuse() -> bool {
    use std::sync::OnceLock;
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        super::int8_ckpt::env_flag_opt("APXINF_QWEN3TTS_CODEC_QKV_FUSE").unwrap_or(false)
    })
}

fn codec_gate_up_fuse() -> bool {
    use std::sync::OnceLock;
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        super::int8_ckpt::env_flag_opt("APXINF_QWEN3TTS_CODEC_GATE_UP_FUSE").unwrap_or(false)
    })
}

fn forward(
    ctx: &Context,
    weights: &mut Weights,
    codes: &[i32],
    frames: usize,
    tap: Option<&mut Tap>,
) -> Result<Tensor> {
    let indices = prepare_indices(ctx, codes, frames)?;
    forward_uploaded(ctx, weights, &indices, frames, tap)
}

/// Device-resident index tensors for one frame count. They are caller-owned,
/// so a captured forward never issues an H2D copy.
pub struct DecodeIndices {
    ids: Tensor,
    positions: Tensor,
}

impl DecodeIndices {
    /// Device ids buffer `[N_Q, frames]`, quantizer-major i32.
    ///
    /// Exposed so a caller that pre-captured a forward can rewrite the indices
    /// in place; uploading fresh tensors instead would change the addresses the
    /// captured nodes read from.
    pub fn ids(&self) -> &Tensor {
        &self.ids
    }
}

/// Overwrite a captured graph's `[N_Q, frames]` ids buffer in place: the graph
/// reads these addresses, so uploading a fresh tensor would invalidate it.
fn rewrite_indices(
    ctx: &Context,
    indices: &DecodeIndices,
    codes: &[i32],
    frames: usize,
) -> Result<()> {
    if codes.len() != frames * N_Q {
        return Err(Error::Other(format!(
            "code2wav codes length {} does not match {frames} frames x {N_Q}",
            codes.len()
        )));
    }
    let mut quantizer_major = Vec::with_capacity(frames * N_Q);
    for code in 0..N_Q {
        for frame in 0..frames {
            quantizer_major.push(codes[frame * N_Q + code]);
        }
    }
    let mut bytes = Vec::with_capacity(quantizer_major.len() * 4);
    for value in &quantizer_major {
        bytes.extend_from_slice(&value.to_le_bytes());
    }
    let buffer = CudaBuffer::from_tensor(indices.ids()).map_err(Error::Cuda)?;
    buffer
        .copy_from_host_on(&bytes, ctx.stream())
        .map_err(|error| Error::Other(format!("code2wav i32 rewrite: {error}")))?;
    Ok(())
}

fn prepare_indices(ctx: &Context, codes: &[i32], frames: usize) -> Result<DecodeIndices> {
    if frames == 0 {
        return Err(Error::Other(
            "code2wav decode needs at least one frame".into(),
        ));
    }
    if codes.len() != frames * N_Q {
        return Err(Error::Other(format!(
            "code2wav codes length {} does not match {frames} frames x {N_Q}",
            codes.len()
        )));
    }

    // Quantizer-major code ids `[N_Q, frames]` and rope positions `[frames]`.
    let mut quantizer_major = Vec::with_capacity(frames * N_Q);
    for code in 0..N_Q {
        for frame in 0..frames {
            quantizer_major.push(codes[frame * N_Q + code]);
        }
    }
    let ids = upload_i32(ctx, &quantizer_major, &[N_Q, frames])?;
    let positions: Vec<i32> = (0..frames as i32).collect();
    let positions = upload_i32(ctx, &positions, &[frames])?;
    Ok(DecodeIndices { ids, positions })
}

fn forward_uploaded(
    ctx: &Context,
    weights: &mut Weights,
    indices: &DecodeIndices,
    frames: usize,
    mut tap: Option<&mut Tap>,
) -> Result<Tensor> {
    let DecodeIndices { ids, positions } = indices;

    // ---- S0: split residual vector quantizer ------------------------------
    let first = alloc(ctx, &[frames, CB_DIM])?;
    ops::embedding_gather(
        ctx,
        &weights.get(ctx, "quant.first.cb0")?,
        &i32_row(&ids, 0, frames)?,
        &first,
    )
    .map_err(|error| Error::Other(format!("code2wav semantic codebook: {error}")))?;
    capture!(
        tap,
        ctx,
        "quantizer.rvq_first.vq.layers.0.project_out",
        &first
    );

    let rest = alloc(ctx, &[frames, CB_DIM])?;
    ops::embedding_gather(
        ctx,
        &weights.get(ctx, "quant.rest.cb0")?,
        &i32_row(&ids, 1, frames)?,
        &rest,
    )
    .map_err(|error| Error::Other(format!("code2wav acoustic codebook 0: {error}")))?;
    capture!(
        tap,
        ctx,
        "quantizer.rvq_rest.vq.layers.0.project_out",
        &rest
    );
    let layer_values = alloc(ctx, &[frames, CB_DIM])?;
    for layer in 1..N_Q_REST {
        let table = format!("quant.rest.cb{layer}");
        ops::embedding_gather(
            ctx,
            &weights.get(ctx, &table)?,
            &i32_row(&ids, 1 + layer, frames)?,
            &layer_values,
        )
        .map_err(|error| Error::Other(format!("code2wav acoustic codebook {layer}: {error}")))?;
        capture!(
            tap,
            ctx,
            &format!("quantizer.rvq_rest.vq.layers.{layer}.project_out"),
            &layer_values
        );
        ops::add_into(ctx, &layer_values, &rest)
            .map_err(|error| Error::Other(format!("code2wav codebook accumulate: {error}")))?;
    }

    let mut first_projection = alloc(ctx, &[frames, CODEBOOK_DIM])?;
    project(
        ctx,
        &first,
        &weights.get(ctx, "quant.first.out.w")?,
        frames,
        CB_DIM,
        CODEBOOK_DIM,
        &mut first_projection,
    )?;
    capture!(
        tap,
        ctx,
        "quantizer.rvq_first.output_proj",
        &first_projection
    );
    let mut rest_projection = alloc(ctx, &[frames, CODEBOOK_DIM])?;
    project(
        ctx,
        &rest,
        &weights.get(ctx, "quant.rest.out.w")?,
        frames,
        CB_DIM,
        CODEBOOK_DIM,
        &mut rest_projection,
    )?;
    capture!(tap, ctx, "quantizer.rvq_rest.output_proj", &rest_projection);
    let quantized = alloc(ctx, &[frames, CODEBOOK_DIM])?;
    add(ctx, &first_projection, &rest_projection, &quantized)?;
    if halts(&tap, "s0-quantizer") {
        return Ok(quantized);
    }

    // ---- S1: causal 3-tap convolution to the latent width -----------------
    let latent = causal_conv(
        ctx,
        &quantized,
        &weights.get(ctx, "pre_conv.w")?,
        Some(&weights.get(ctx, "pre_conv.b")?),
        frames,
        CODEBOOK_DIM,
        LATENT_DIM,
        1,
        3,
        1,
    )?;
    capture!(tap, ctx, "pre_conv.conv", &latent);
    if halts(&tap, "s1-pre-conv") {
        return Ok(latent);
    }

    // ---- S2: causal sliding-window pre-transformer ------------------------
    let mut hidden = alloc(ctx, &[frames, HIDDEN])?;
    gemm_major(
        ctx,
        &latent,
        &weights.get(ctx, "tf.in.w")?,
        &weights.get(ctx, "tf.in.b")?,
        &mut hidden,
    )?;
    capture!(tap, ctx, "pre_transformer.input_proj", &hidden);
    for layer in 0..LAYERS {
        let prefix = format!("tf.l{layer}");
        let stage = format!("pre_transformer.layers.{layer}");

        let normed = alloc(ctx, &[frames, HIDDEN])?;
        rms_norm(
            ctx,
            &hidden,
            &weights.get(ctx, &format!("{prefix}.iln.w"))?,
            &normed,
        )?;
        capture!(tap, ctx, &format!("{stage}.input_layernorm"), &normed);

        let fused_qkv = tap.is_none() && codec_qkv_fuse() && codec_rope_pair();
        let attended = alloc(ctx, &[frames, HEADS, HEAD_DIM])?;
        if fused_qkv {
            let mut qkv = alloc(ctx, &[frames, 3 * INTER])?;
            gemm_kn(
                ctx,
                &normed,
                &weights.get(ctx, &format!("{prefix}.qkv.w"))?,
                &mut qkv,
            )?;
            ops::partial_rope_qkv(ctx, &qkv, positions, HEADS, HEAD_DIM, HEAD_DIM, ROPE_THETA)
                .map_err(|error| {
                    Error::Other(format!(
                        "code2wav layer {layer} fused qkv rope: {error}"
                    ))
                })?;
            ops::window_attention_qkv(ctx, &qkv, &attended, WINDOW, ATTENTION_SCALE).map_err(
                |error| Error::Other(format!("code2wav layer {layer} fused qkv attention: {error}")),
            )?;
        } else {
            let mut query = alloc(ctx, &[frames, INTER])?;
            gemm_kn(
                ctx,
                &normed,
                &weights.get(ctx, &format!("{prefix}.q.w"))?,
                &mut query,
            )?;
            capture!(tap, ctx, &format!("{stage}.self_attn.q_proj"), &query);
            let mut key = alloc(ctx, &[frames, INTER])?;
            gemm_kn(
                ctx,
                &normed,
                &weights.get(ctx, &format!("{prefix}.k.w"))?,
                &mut key,
            )?;
            capture!(tap, ctx, &format!("{stage}.self_attn.k_proj"), &key);
            let mut value = alloc(ctx, &[frames, INTER])?;
            gemm_kn(
                ctx,
                &normed,
                &weights.get(ctx, &format!("{prefix}.v.w"))?,
                &mut value,
            )?;
            capture!(tap, ctx, &format!("{stage}.self_attn.v_proj"), &value);

            let query_heads = view(&query, &[frames, HEADS, HEAD_DIM])?;
            let key_heads = view(&key, &[frames, HEADS, HEAD_DIM])?;
            let value_heads = view(&value, &[frames, HEADS, HEAD_DIM])?;
            if codec_rope_pair() {
                ops::partial_rope_pair(
                    ctx,
                    &query_heads,
                    &key_heads,
                    positions,
                    HEAD_DIM,
                    ROPE_THETA,
                )
                .map_err(|error| {
                    Error::Other(format!("code2wav layer {layer} paired rope: {error}"))
                })?;
            } else {
                ops::partial_rope(ctx, &query_heads, &positions, HEAD_DIM, ROPE_THETA)
                    .map_err(|error| {
                        Error::Other(format!("code2wav layer {layer} query rope: {error}"))
                    })?;
                ops::partial_rope(ctx, &key_heads, &positions, HEAD_DIM, ROPE_THETA)
                    .map_err(|error| {
                        Error::Other(format!("code2wav layer {layer} key rope: {error}"))
                    })?;
            }
            ops::window_attention(
                ctx,
                &query_heads,
                &key_heads,
                &value_heads,
                &attended,
                WINDOW,
                ATTENTION_SCALE,
            )
            .map_err(|error| {
                Error::Other(format!("code2wav layer {layer} attention: {error}"))
            })?;
        }
        capture!(tap, ctx, &format!("@attn.{layer}"), &attended);

        let attended = view(&attended, &[frames, INTER])?;
        let mut projected = alloc(ctx, &[frames, HIDDEN])?;
        gemm_kn(
            ctx,
            &attended,
            &weights.get(ctx, &format!("{prefix}.o.w"))?,
            &mut projected,
        )?;
        capture!(tap, ctx, &format!("{stage}.self_attn.o_proj"), &projected);
        let attention_scaled = alloc(ctx, &[frames, HIDDEN])?;
        let attention_residual = if tap.is_none() && codec_scale_add() {
            channel_scale_add(
                ctx,
                &projected,
                &weights.get(ctx, &format!("{prefix}.lsa.w"))?,
                &hidden,
                &attention_scaled,
            )?;
            attention_scaled
        } else {
            channel_scale(
                ctx,
                &projected,
                &weights.get(ctx, &format!("{prefix}.lsa.w"))?,
                &attention_scaled,
            )?;
            capture!(
                tap,
                ctx,
                &format!("{stage}.self_attn_layer_scale"),
                &attention_scaled
            );
            let attention_residual = alloc(ctx, &[frames, HIDDEN])?;
            add(ctx, &hidden, &attention_scaled, &attention_residual)?;
            attention_residual
        };

        let normed2 = alloc(ctx, &[frames, HIDDEN])?;
        rms_norm(
            ctx,
            &attention_residual,
            &weights.get(ctx, &format!("{prefix}.pln.w"))?,
            &normed2,
        )?;
        capture!(
            tap,
            ctx,
            &format!("{stage}.post_attention_layernorm"),
            &normed2
        );

        let inner = alloc(ctx, &[frames, INTER])?;
        if tap.is_none() && codec_gate_up_fuse() {
            let mut combined = alloc(ctx, &[frames, 2 * INTER])?;
            gemm_kn(
                ctx,
                &normed2,
                &weights.get(ctx, &format!("{prefix}.gu.w"))?,
                &mut combined,
            )?;
            silu_mul_split(ctx, &combined, &inner)?;
        } else {
            let mut gate = alloc(ctx, &[frames, INTER])?;
            gemm_kn(
                ctx,
                &normed2,
                &weights.get(ctx, &format!("{prefix}.gate.w"))?,
                &mut gate,
            )?;
            capture!(tap, ctx, &format!("{stage}.mlp.gate_proj"), &gate);
            let mut up = alloc(ctx, &[frames, INTER])?;
            gemm_kn(
                ctx,
                &normed2,
                &weights.get(ctx, &format!("{prefix}.up.w"))?,
                &mut up,
            )?;
            capture!(tap, ctx, &format!("{stage}.mlp.up_proj"), &up);
            if codec_silu_mul_fused() {
                ops::elementwise_silu_mul(ctx, &gate, &up, &inner).map_err(|error| {
                    Error::Other(format!("code2wav layer {layer} fused silu_mul: {error}"))
                })?;
            } else {
                let activated = alloc(ctx, &[frames, INTER])?;
                ops::elementwise_activation(
                    ctx,
                    &gate,
                    &activated,
                    ops::ElementwiseActivation::Silu,
                )
                .map_err(|error| Error::Other(format!("code2wav layer {layer} silu: {error}")))?;
                ops::elementwise_mul(ctx, &activated, &up, &inner).map_err(|error| {
                    Error::Other(format!("code2wav layer {layer} gated mlp: {error}"))
                })?;
            }
        }
        let mut down = alloc(ctx, &[frames, HIDDEN])?;
        gemm_kn(
            ctx,
            &inner,
            &weights.get(ctx, &format!("{prefix}.down.w"))?,
            &mut down,
        )?;
        capture!(tap, ctx, &format!("{stage}.mlp.down_proj"), &down);
        let mlp_scaled = alloc(ctx, &[frames, HIDDEN])?;
        let next = if tap.is_none() && codec_scale_add() {
            channel_scale_add(
                ctx,
                &down,
                &weights.get(ctx, &format!("{prefix}.lsm.w"))?,
                &attention_residual,
                &mlp_scaled,
            )?;
            mlp_scaled
        } else {
            channel_scale(
                ctx,
                &down,
                &weights.get(ctx, &format!("{prefix}.lsm.w"))?,
                &mlp_scaled,
            )?;
            capture!(tap, ctx, &format!("{stage}.mlp_layer_scale"), &mlp_scaled);
            let next = alloc(ctx, &[frames, HIDDEN])?;
            add(ctx, &attention_residual, &mlp_scaled, &next)?;
            next
        };
        hidden = next;
    }
    let normed = alloc(ctx, &[frames, HIDDEN])?;
    rms_norm(ctx, &hidden, &weights.get(ctx, "tf.norm.w")?, &normed)?;
    capture!(tap, ctx, "pre_transformer.norm", &normed);
    let mut projected = alloc(ctx, &[frames, LATENT_DIM])?;
    gemm_major(
        ctx,
        &normed,
        &weights.get(ctx, "tf.out.w")?,
        &weights.get(ctx, "tf.out.b")?,
        &mut projected,
    )?;
    capture!(tap, ctx, "pre_transformer.output_proj", &projected);
    if halts(&tap, "s2-pre-transformer") {
        return Ok(projected);
    }

    // ---- S3/S4: transposed-conv upsampling with ConvNeXt blocks -----------
    let mut rows = frames;
    let mut hidden = projected;
    for (index, factor) in UPSAMPLING_RATIOS.iter().enumerate() {
        let prefix = format!("up{index}");
        let source = format!("upsample.{index}");
        let upsampled = transpose_conv(
            ctx,
            &hidden,
            &weights.get(ctx, &format!("{prefix}.tc.w"))?,
            Some(&weights.get(ctx, &format!("{prefix}.tc.b"))?),
            rows,
            LATENT_DIM,
            LATENT_DIM,
            *factor,
            *factor,
        )?;
        rows *= factor;
        capture!(tap, ctx, &format!("{source}.0.conv"), &upsampled);

        let depthwise = causal_conv(
            ctx,
            &upsampled,
            &weights.get(ctx, &format!("{prefix}.dw.w"))?,
            Some(&weights.get(ctx, &format!("{prefix}.dw.b"))?),
            rows,
            LATENT_DIM,
            LATENT_DIM,
            1,
            CONV_KERNEL,
            LATENT_DIM,
        )?;
        capture!(tap, ctx, &format!("{source}.1.dwconv.conv"), &depthwise);

        let normalised = alloc(ctx, &[rows, LATENT_DIM])?;
        layer_norm(
            ctx,
            &depthwise,
            &weights.get(ctx, &format!("{prefix}.ln.w"))?,
            &weights.get(ctx, &format!("{prefix}.ln.b"))?,
            &normalised,
        )?;
        capture!(tap, ctx, &format!("{source}.1.norm"), &normalised);

        let mut wide = alloc(ctx, &[rows, 4 * LATENT_DIM])?;
        gemm_major(
            ctx,
            &normalised,
            &weights.get(ctx, &format!("{prefix}.p1.w"))?,
            &weights.get(ctx, &format!("{prefix}.p1.b"))?,
            &mut wide,
        )?;
        capture!(tap, ctx, &format!("{source}.1.pwconv1"), &wide);
        let activated = gelu_exact(ctx, &wide)
            .map_err(|error| Error::Other(format!("code2wav exact gelu: {error}")))?;
        let mut narrow = alloc(ctx, &[rows, LATENT_DIM])?;
        gemm_major(
            ctx,
            &activated,
            &weights.get(ctx, &format!("{prefix}.p2.w"))?,
            &weights.get(ctx, &format!("{prefix}.p2.b"))?,
            &mut narrow,
        )?;
        capture!(tap, ctx, &format!("{source}.1.pwconv2"), &narrow);
        let block = alloc(ctx, &[rows, LATENT_DIM])?;
        if tap.is_none() && codec_scale_add() {
            channel_scale_add(
                ctx,
                &narrow,
                &weights.get(ctx, &format!("{prefix}.gamma"))?,
                &upsampled,
                &block,
            )?;
        } else {
            let gamma_scaled = alloc(ctx, &[rows, LATENT_DIM])?;
            channel_scale(
                ctx,
                &narrow,
                &weights.get(ctx, &format!("{prefix}.gamma"))?,
                &gamma_scaled,
            )?;
            add(ctx, &upsampled, &gamma_scaled, &block)?;
        }
        hidden = block;
        let stage = if index == 0 {
            "s3-upsample-0"
        } else {
            "s4-upsample-1"
        };
        if halts(&tap, stage) {
            return Ok(hidden);
        }
    }

    // ---- S5: decoder stem -------------------------------------------------
    let bias_fuse = codec_bias_fuse() && tap.is_none();
    let dec0_bias = weights.get(ctx, "dec0.b")?;
    let mut block_input = causal_conv(
        ctx,
        &hidden,
        &weights.get(ctx, "dec0.w")?,
        if bias_fuse { None } else { Some(&dec0_bias) },
        rows,
        LATENT_DIM,
        DECODER_DIM,
        1,
        CONV_KERNEL,
        1,
    )?;
    capture!(tap, ctx, "decoder.0.conv", &block_input);
    if halts(&tap, "s5-decoder-0") {
        return Ok(block_input);
    }

    // ---- S6..S9: decoder blocks ------------------------------------------
    let fuse_snake = bias_fuse && codec_fuse_snake();
    let mut next_block_activated: Option<Tensor> = None;
    let mut next_tail: Option<Tensor> = None;
    for block in 1..=UPSAMPLE_RATES.len() {
        let in_channels = DECODER_DIM >> (block - 1);
        let out_channels = DECODER_DIM >> block;
        let rate = UPSAMPLE_RATES[block - 1];
        let prefix = format!("dec{block}");
        let source = format!("decoder.{block}.block");

        let activated = if let Some(pending) = next_block_activated.take() {
            pending
        } else {
            let activated = alloc(ctx, &[rows, in_channels])?;
            if bias_fuse && block == 1 {
                snake_bias(
                    ctx,
                    &block_input,
                    &dec0_bias,
                    &weights.get(ctx, &format!("{prefix}.snake0.a"))?,
                    &weights.get(ctx, &format!("{prefix}.snake0.b"))?,
                    &activated,
                )?;
            } else {
                snake(
                    ctx,
                    &block_input,
                    &weights.get(ctx, &format!("{prefix}.snake0.a"))?,
                    &weights.get(ctx, &format!("{prefix}.snake0.b"))?,
                    &activated,
                )?;
            }
            capture!(tap, ctx, &format!("{source}.0"), &activated);
            activated
        };

        let tc_bias = weights.get(ctx, &format!("{prefix}.tc.b"))?;
        let mut current = transpose_conv(
            ctx,
            &activated,
            &weights.get(ctx, &format!("{prefix}.tc.w"))?,
            if bias_fuse { None } else { Some(&tc_bias) },
            rows,
            in_channels,
            out_channels,
            rate,
            2 * rate,
        )?;
        rows *= rate;
        capture!(tap, ctx, &format!("{source}.1.conv"), &current);

        let mut pending_first_activation: Option<Tensor> = None;
        for (slot, dilation) in RESIDUAL_DILATIONS.iter().enumerate() {
            let residual_prefix = format!("{prefix}.ru{slot}");
            let unit = format!("{source}.{}", 2 + slot);
            let current_is_raw = bias_fuse && slot == 0;

            let first_activation = if let Some(pending) = pending_first_activation.take() {
                pending
            } else {
                let first_activation = alloc(ctx, &[rows, out_channels])?;
                if current_is_raw {
                    snake_bias(
                        ctx,
                        &current,
                        &tc_bias,
                        &weights.get(ctx, &format!("{residual_prefix}.a1.a"))?,
                        &weights.get(ctx, &format!("{residual_prefix}.a1.b"))?,
                        &first_activation,
                    )?;
                } else {
                    snake(
                        ctx,
                        &current,
                        &weights.get(ctx, &format!("{residual_prefix}.a1.a"))?,
                        &weights.get(ctx, &format!("{residual_prefix}.a1.b"))?,
                        &first_activation,
                    )?;
                }
                capture!(tap, ctx, &format!("{unit}.act1"), &first_activation);
                first_activation
            };

            let c1_bias = weights.get(ctx, &format!("{residual_prefix}.c1.b"))?;
            let dilated = causal_conv(
                ctx,
                &first_activation,
                &weights.get(ctx, &format!("{residual_prefix}.c1.w"))?,
                None,
                rows,
                out_channels,
                out_channels,
                *dilation,
                CONV_KERNEL,
                1,
            )?;
            capture!(tap, ctx, &format!("{unit}.conv1.conv"), &dilated);

            let second_activation = alloc(ctx, &[rows, out_channels])?;
            snake_bias(
                ctx,
                &dilated,
                &c1_bias,
                &weights.get(ctx, &format!("{residual_prefix}.a2.a"))?,
                &weights.get(ctx, &format!("{residual_prefix}.a2.b"))?,
                &second_activation,
            )?;
            capture!(tap, ctx, &format!("{unit}.act2"), &second_activation);

            let mut pointwise = alloc(ctx, &[rows, out_channels])?;
            let source_view = second_activation.reshape(Shape::new(vec![1, rows, out_channels]))?;
            let mut destination = pointwise.reshape(Shape::new(vec![1, rows, out_channels]))?;
            let c2_bias = weights.get(ctx, &format!("{residual_prefix}.c2.b"))?;
            conv(
                ctx,
                Conv1dSemantic::Conv1d,
                &source_view,
                &weights.get(ctx, &format!("{residual_prefix}.c2.w"))?,
                None,
                1,
                0,
                1,
                1,
                &mut destination,
            )?;
            capture!(tap, ctx, &format!("{unit}.conv2.conv"), &pointwise);

            if fuse_snake {
                let current_bias = if current_is_raw {
                    Some(&tc_bias)
                } else {
                    None
                };
                if slot + 1 < RESIDUAL_DILATIONS.len() {
                    let next_prefix = format!("{prefix}.ru{}", slot + 1);
                    let next_alpha = weights.get(ctx, &format!("{next_prefix}.a1.a"))?;
                    let next_beta = weights.get(ctx, &format!("{next_prefix}.a1.b"))?;
                    let residual = alloc(ctx, &[rows, out_channels])?;
                    let next_activation = alloc(ctx, &[rows, out_channels])?;
                    add_bias_residual_snake(
                        ctx,
                        &pointwise,
                        &current,
                        &c2_bias,
                        current_bias,
                        &next_alpha,
                        &next_beta,
                        Some(&residual),
                        &next_activation,
                    )?;
                    current = residual;
                    pending_first_activation = Some(next_activation);
                } else {
                    let next_activation = alloc(ctx, &[rows, out_channels])?;
                    let (next_alpha, next_beta) = if block < UPSAMPLE_RATES.len() {
                        let next_block = format!("dec{}", block + 1);
                        (
                            weights.get(ctx, &format!("{next_block}.snake0.a"))?,
                            weights.get(ctx, &format!("{next_block}.snake0.b"))?,
                        )
                    } else {
                        (
                            weights.get(ctx, "dec5.a")?,
                            weights.get(ctx, "dec5.b")?,
                        )
                    };
                    add_bias_residual_snake(
                        ctx,
                        &pointwise,
                        &current,
                        &c2_bias,
                        current_bias,
                        &next_alpha,
                        &next_beta,
                        None,
                        &next_activation,
                    )?;
                    if block < UPSAMPLE_RATES.len() {
                        next_block_activated = Some(next_activation.clone());
                    } else {
                        next_tail = Some(next_activation.clone());
                    }
                    current = next_activation;
                }
            } else {
                let residual = alloc(ctx, &[rows, out_channels])?;
                if current_is_raw {
                    add_bias_residual2(
                        ctx,
                        &pointwise,
                        &current,
                        &c2_bias,
                        &tc_bias,
                        &residual,
                    )?;
                } else {
                    add_bias_residual(ctx, &pointwise, &current, &c2_bias, &residual)?;
                }
                current = residual;
            }
        }
        block_input = current;
        let stage = format!("s{}-decoder-{}", 5 + block, block);
        if halts(&tap, &stage) {
            return Ok(block_input);
        }
    }

    // ---- S10/S11: output activation and waveform -------------------------
    let tail_channels = DECODER_DIM >> UPSAMPLE_RATES.len();
    let tail = if let Some(tail) = next_tail.take() {
        tail
    } else {
        let tail = alloc(ctx, &[rows, tail_channels])?;
        snake(
            ctx,
            &block_input,
            &weights.get(ctx, "dec5.a")?,
            &weights.get(ctx, "dec5.b")?,
            &tail,
        )?;
        tail
    };
    capture!(tap, ctx, "decoder.5", &tail);
    if halts(&tap, "s10-decoder-5") {
        return Ok(tail);
    }

    if bias_fuse {
        let dec6_weight = weights.get(ctx, "dec6.w")?;
        let dec6_bias = weights.get(ctx, "dec6.b")?;
        let clamped = alloc(ctx, &[rows, 1])?;
        if codec_dec6_custom() {
            ops::dec6_conv_bias_clamp(
                ctx,
                &tail,
                &dec6_weight,
                &dec6_bias,
                &clamped,
                CLAMP_LOW,
                CLAMP_HIGH,
            )
            .map_err(|error| Error::Other(format!("code2wav dec6 fused kernel: {error}")))?;
        } else {
            let waveform = causal_conv(
                ctx,
                &tail,
                &dec6_weight,
                None,
                rows,
                tail_channels,
                1,
                1,
                CONV_KERNEL,
                1,
            )?;
            ops::bias_clamp_bf16(
                ctx,
                &waveform,
                &dec6_bias,
                &clamped,
                CLAMP_LOW,
                CLAMP_HIGH,
            )
            .map_err(|error| Error::Other(format!("code2wav dec6 bias clamp: {error}")))?;
        }
        return Ok(clamped);
    }

    let waveform = causal_conv(
        ctx,
        &tail,
        &weights.get(ctx, "dec6.w")?,
        Some(&weights.get(ctx, "dec6.b")?),
        rows,
        tail_channels,
        1,
        1,
        CONV_KERNEL,
        1,
    )?;
    capture!(tap, ctx, "decoder.6.conv", &waveform);
    let clamped = alloc(ctx, &[rows, 1])?;
    ops::clamp_bf16(ctx, &waveform, &clamped, CLAMP_LOW, CLAMP_HIGH)
        .map_err(|error| Error::Other(format!("code2wav clamp: {error}")))?;
    capture!(tap, ctx, "final_wav", &clamped);
    Ok(clamped)
}
