//! Official Qwen3-TTS sampling (talker + code predictor).
//!
//! The checkpoint's `generation_config.json` specifies `do_sample=true`,
//! `temperature=0.9`, `top_k=50`, `top_p=1.0`, `repetition_penalty=1.05` for
//! the talker and `subtalker_dosample=true`, `subtalker_temperature=0.9`,
//! `subtalker_top_k=50`, `subtalker_top_p=1.0` for the code predictor.
//! Greedy argmax decoding (the historical runtime behavior) enters
//! degenerate silent/no-EOS loops on several texts even with the original
//! BF16 checkpoint, so sampling is the default; `APXINF_QWEN3TTS_SAMPLE=0`
//! restores the greedy path for A/B runs.
//!
//! Both graphs bake fixed-address sampling state into their captured nodes:
//! a per-request `seen` byte buffer, a persistent `I32` step counter the
//! kernel increments in place, and a 4-word status/output buffer. The sampled
//! token is written straight into the caller's token slot (`ws.index` for the
//! talker, `ws.codes[group + 1]` for the predictor), so the rest of the
//! decode loop is unchanged.

use std::sync::OnceLock;

use apxinf_core::{DType, Error, Result, Shape, Tensor};
use apxinf_cuda_new::ops::{self, ExponentialRaceCounterArgs};
use apxinf_cuda_new::CudaContext as Context;

use super::int8_ckpt::env_flag_opt;

/// Fixed-address sampling state for one captured graph (talker or predictor).
pub(crate) struct SamplingState {
    /// One byte per vocabulary entry: flagged tokens take the repetition
    /// penalty. Allocated before graph capture and reset per request.
    pub(crate) seen: Tensor,
    /// Persistent `[1]` I32 Philox step counter; the kernel increments it.
    pub(crate) counter: Tensor,
    /// Kernel status output `[4]` I32: `[sampled, adjusted_argmax, status, 0]`.
    pub(crate) out: Tensor,
}

impl SamplingState {
    pub(crate) fn alloc(ctx: &Context, vocab: usize) -> Result<Self> {
        Ok(Self {
            seen: ctx.allocate_output(Shape::new(vec![vocab]), DType::I8)?,
            counter: ctx.allocate_output(Shape::new(vec![1]), DType::I32)?,
            out: ctx.allocate_output(Shape::new(vec![4]), DType::I32)?,
        })
    }

    /// Zero the seen flags and step counter before a new request (stream
    /// ordered; called outside graph capture).
    pub(crate) fn reset(&self, ctx: &Context) -> Result<()> {
        ops::fill_zero(ctx, &self.seen)?;
        ops::fill_zero(ctx, &self.counter)?;
        Ok(())
    }
}

fn env_u64(name: &str, default: u64) -> u64 {
    std::env::var(name)
        .ok()
        .and_then(|value| value.trim().parse::<u64>().ok())
        .unwrap_or(default)
}

fn env_f32(name: &str, default: f32) -> f32 {
    std::env::var(name)
        .ok()
        .and_then(|value| value.trim().parse::<f32>().ok())
        .filter(|value| value.is_finite() && *value > 0.0)
        .unwrap_or(default)
}

fn env_u32(name: &str, default: u32) -> u32 {
    std::env::var(name)
        .ok()
        .and_then(|value| value.trim().parse::<u32>().ok())
        .unwrap_or(default)
}

/// Master switch: official sampling is the default (`=0` restores greedy).
pub(crate) fn sample_enabled() -> bool {
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| env_flag_opt("APXINF_QWEN3TTS_SAMPLE").unwrap_or(true))
}

/// Code-predictor sampling switch (follows the master switch; `=0` keeps the
/// predictor greedy while the talker samples).
pub(crate) fn predictor_sample_enabled() -> bool {
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| {
        sample_enabled() && env_flag_opt("APXINF_QWEN3TTS_PREDICTOR_SAMPLE").unwrap_or(true)
    })
}

pub(crate) fn sample_seed() -> u64 {
    static SEED: OnceLock<u64> = OnceLock::new();
    *SEED.get_or_init(|| env_u64("APXINF_QWEN3TTS_SAMPLE_SEED", 1234))
}

fn talker_temperature() -> f32 {
    static VALUE: OnceLock<f32> = OnceLock::new();
    *VALUE.get_or_init(|| env_f32("APXINF_QWEN3TTS_SAMPLE_TEMPERATURE", 0.9))
}

fn talker_top_k() -> u32 {
    static VALUE: OnceLock<u32> = OnceLock::new();
    *VALUE.get_or_init(|| {
        env_u32("APXINF_QWEN3TTS_SAMPLE_TOP_K", 50).min(ops::EXPONENTIAL_RACE_MAX_TOP_K)
    })
}

fn talker_repetition() -> f32 {
    static VALUE: OnceLock<f32> = OnceLock::new();
    *VALUE.get_or_init(|| env_f32("APXINF_QWEN3TTS_SAMPLE_REPETITION", 1.05))
}

fn predictor_temperature() -> f32 {
    static VALUE: OnceLock<f32> = OnceLock::new();
    *VALUE.get_or_init(|| env_f32("APXINF_QWEN3TTS_PRED_TEMPERATURE", 0.9))
}

fn predictor_top_k() -> u32 {
    static VALUE: OnceLock<u32> = OnceLock::new();
    *VALUE.get_or_init(|| {
        env_u32("APXINF_QWEN3TTS_PRED_TOP_K", 50).min(ops::EXPONENTIAL_RACE_MAX_TOP_K)
    })
}

/// Sample one talker codec token from `logits` (`[1, CODEC_VOCAB]` BF16),
/// advancing the persistent step counter and writing the sampled id into
/// `token_out` (`[1]` I32, usually `ws.index`).
pub(crate) fn sample_talker(
    ctx: &Context,
    logits: &Tensor,
    state: &SamplingState,
    token_out: &Tensor,
) -> Result<()> {
    ops::exponential_race_sample_counter(
        ctx,
        ExponentialRaceCounterArgs {
            logits,
            seen: &state.seen,
            output: &state.out,
            token_out: Some(token_out),
            counter: &state.counter,
            seed: sample_seed(),
            step_base: 0,
            top_k: talker_top_k(),
            temperature: talker_temperature(),
            repetition_penalty: talker_repetition(),
        },
    )
}

/// Sample one code-predictor token (vocabulary `PRED_VOCAB`), writing the
/// sampled id into `token_out` (`ws.codes[group + 1]`).
pub(crate) fn sample_predictor(
    ctx: &Context,
    logits: &Tensor,
    state: &SamplingState,
    token_out: &Tensor,
) -> Result<()> {
    ops::exponential_race_sample_counter(
        ctx,
        ExponentialRaceCounterArgs {
            logits,
            seen: &state.seen,
            output: &state.out,
            token_out: Some(token_out),
            counter: &state.counter,
            seed: sample_seed(),
            step_base: 0,
            top_k: predictor_top_k(),
            temperature: predictor_temperature(),
            repetition_penalty: 1.0,
        },
    )
}

/// Convenience wrapper used by the prefill paths: sample into `index` and
/// return the host token id.
pub(crate) fn sample_talker_host(
    ctx: &Context,
    logits: &Tensor,
    state: &SamplingState,
    index: &Tensor,
) -> Result<i32> {
    sample_talker(ctx, logits, state, index)?;
    let buffer = apxinf_cuda_new::CudaBuffer::from_tensor(index).map_err(Error::Cuda)?;
    ctx.synchronize()
        .map_err(|e| Error::Other(format!("sample sync: {e}")))?;
    let mut bytes = [0u8; 4];
    buffer
        .copy_to_host(&mut bytes)
        .map_err(|e| Error::Other(format!("sample id read: {e}")))?;
    Ok(i32::from_le_bytes(bytes))
}
