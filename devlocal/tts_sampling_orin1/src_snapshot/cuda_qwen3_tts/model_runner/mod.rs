//! `TtsTrait` adapter for the CUDA Qwen3-TTS-12Hz-1.7B-Base talker.
//!
//! Request path (one voice, one language, non-streaming ICL prompt):
//! `text -> body ids -> text_projection -> [114, 2048] inputs_embeds ->
//! prefill -> per-frame talker step + code predictor -> code2wav`.
//!
//! The talker step is greedy (`decode_step` argmaxes the codec head) and the
//! code predictor is its captured 15-code frame graph; both are the paths the
//! `tts_e2e` parity run validated against the reference codes.
//!
//! `synthesize_stream` emits the waveform in codec windows while the talker is
//! still generating, so the caller hears the first window roughly one talker
//! frame plus one codec window after prefill instead of after the whole
//! utterance.
//!
//! Note on `DecoderStages`: prefill deliberately runs without it. Capturing a
//! per-layer clone allocates ~13 MB per request inside the relaxed session,
//! and the cached execution for that copy replays against a recycled block on
//! the next request, which silently corrupted every request after the first.
//! The hidden the decode loop needs comes from the prefill workspace's
//! persistent `final_norm` buffer instead (see `prefill_host_hidden`).

use std::path::Path;
use std::time::Instant;

use apxinf_core::{Error, Result};
use half::bf16;

use crate::qwen3_tts::code2wav::{Code2WavDecoder, PendingWindow};
use crate::qwen3_tts::model::Qwen3TtsModel;
use crate::tts_trait::{GeneratedAudio, TtsContract, TtsRequest, TtsTrait};

use super::config::{Config, SAMPLE_RATE};
use super::frontend::{to_bf16, Frontend, FRAME_CODE_COLUMNS};

/// Codec EOS: a frame whose first code is this one ends the utterance.
const TALKER_EOS: i32 = 2150;
/// Hard frame cap (12 Hz, so 256 frames is ~21 s).
const MAX_FRAMES: usize = 256;
/// Left-context frames a streaming codec window re-decodes before its new
/// frames (matches `Code2WavDecoder::chunked_decode`'s 25).
const CODEC_LEFT_CONTEXT: usize = 25;
/// Frames per first streaming window unless `APXINF_QWEN3TTS_STREAM_FRAMES`
/// says otherwise; 8 frames is ~0.67 s of audio at 12 Hz.
const STREAM_FRAMES: usize = 8;

fn stream_frames() -> usize {
    std::env::var("APXINF_QWEN3TTS_STREAM_FRAMES")
        .ok()
        .and_then(|value| value.trim().parse::<usize>().ok())
        .filter(|frames| *frames > 0)
        .unwrap_or(STREAM_FRAMES)
}

/// Upper bound on the streaming emit window, `APXINF_QWEN3TTS_MAX_WINDOW`.
///
/// A codec window is `emit_window + CODEC_LEFT_CONTEXT` frames, and each
/// captured window keeps a multi-hundred-MiB arena for the whole session. The
/// default growth schedule doubles up to 96 frames, which forces the 96-frame
/// codec bucket (~1.2 GB) even for short utterances. Capping the window at 16
/// keeps every window inside the 48-frame bucket at ~1.33 s of audio per chunk.
///
/// The codec window is `emit_window + CODEC_LEFT_CONTEXT`, and that sum — not
/// `emit_window` — picks the bucket. Pinning the default at 16 makes every
/// steady-state window 41 frames, which lands in the 48-frame bucket, so the
/// resident graph set stays {4,16,48} and no turn re-captures. The old default
/// of 96 produced a 121-frame window and captured the 192-frame bucket
/// (~2.3 GB) on every utterance longer than ~18 s; 64 still reached the
/// 96-frame bucket and needed a fourth graph.
fn max_emit_window() -> usize {
    static MAX: std::sync::OnceLock<usize> = std::sync::OnceLock::new();
    *MAX.get_or_init(|| {
        std::env::var("APXINF_QWEN3TTS_MAX_WINDOW")
            .ok()
            .and_then(|value| value.trim().parse::<usize>().ok())
            .filter(|frames| *frames > 0)
            .unwrap_or(16)
    })
}

/// When an asynchronously submitted codec window is waited for relative to
/// talker/predictor work.
#[derive(Clone, Copy, PartialEq, Eq)]
enum FinishWhen {
    Predictor,
    Talker,
}

/// Codec overlap scheduler mode, `APXINF_QWEN3TTS_CODEC_OVERLAP`:
/// 0 = synchronous (baseline), 1 = smart (>=4 new frames: after next
/// predictor, else after this talker), 2 = always after next predictor,
/// 3 = always after this talker, 4 = smart-long (>=8: after next talker,
/// >=4: after next predictor, else after this talker), 5 = always after next
/// talker. The first emitted window is always synchronous so first-chunk
/// latency is unchanged.
fn codec_overlap_mode() -> u8 {
    static MODE: std::sync::OnceLock<u8> = std::sync::OnceLock::new();
    *MODE.get_or_init(|| {
        std::env::var("APXINF_QWEN3TTS_CODEC_OVERLAP")
            .ok()
            .and_then(|value| value.trim().parse::<u8>().ok())
            .unwrap_or(0)
    })
}

/// How many talker frames a mode-5 overlapped codec window is allowed to
/// remain in flight before its output is collected (`APXINF_QWEN3TTS_CODEC_OVERLAP_HORIZON`,
/// default 1). A longer horizon lets an SM-capped codec replay run for several
/// decode frames while preserving the single pending window/arena contract.
fn codec_overlap_horizon() -> usize {
    static HORIZON: std::sync::OnceLock<usize> = std::sync::OnceLock::new();
    *HORIZON.get_or_init(|| {
        std::env::var("APXINF_QWEN3TTS_CODEC_OVERLAP_HORIZON")
            .ok()
            .and_then(|value| value.trim().parse::<usize>().ok())
            .filter(|value| *value > 0)
            .map(|value| value.min(8))
            .unwrap_or(1)
    })
}

fn timing_enabled() -> bool {
    std::env::var_os("APXINF_QWEN3TTS_TIMING").is_some()
}

/// Voice-cloning talker: text + fixed reference codes -> 24 kHz mono PCM.
pub struct Qwen3TtsTts {
    model: Qwen3TtsModel,
    decoder: Code2WavDecoder,
    frontend: Frontend,
    config: Config,
}

impl Qwen3TtsTts {
    pub fn load_with_autotune(directory: &Path, device_id: usize, autotune: bool) -> Result<Self> {
        let config = Config::load(directory)?;
        let model = Qwen3TtsModel::load(directory, device_id, autotune)?;
        let decoder = Code2WavDecoder::load(directory, device_id, autotune)?;
        let frontend = Frontend::load(directory)?;
        eprintln!(
            "[qwen3-tts] voice pack: {} (fixed_zh, 67 reference frames)",
            frontend.voice_pack().display()
        );
        Ok(Self {
            model,
            decoder,
            frontend,
            config,
        })
    }

    fn max_frames(&self, request: &TtsRequest<'_>) -> usize {
        // 12 Hz frames; `max_seconds` is the only length knob the shared
        // contract carries.
        request
            .sampling
            .max_seconds
            .filter(|seconds| *seconds > 0.0)
            .map_or(MAX_FRAMES, |seconds| {
                ((seconds as f64 * 12.0).ceil() as usize).clamp(1, MAX_FRAMES)
            })
    }

    /// Reject anything the fixed voice pack cannot serve before touching the
    /// device.
    fn validate(&self, request: &TtsRequest<'_>) -> Result<()> {
        if request.text.trim().is_empty() {
            return Err(Error::Contract("Qwen3-TTS needs nonempty text".into()));
        }
        if let Some(voice) = request.sampling.voice {
            let voice = voice.trim();
            if !voice.is_empty() && !voice.eq_ignore_ascii_case("fixed_zh") {
                return Err(Error::Other(format!(
                    "Qwen3-TTS voice `{voice}` is not loaded; the fixed voice pack is `fixed_zh`"
                )));
            }
        }
        if let Some(language) = request.sampling.language {
            let language = language.trim();
            if !language.is_empty()
                && !language.eq_ignore_ascii_case("chinese")
                && !language.eq_ignore_ascii_case("zh")
            {
                return Err(Error::Other(format!(
                    "Qwen3-TTS voice pack `fixed_zh` is Chinese-only, got `{language}`"
                )));
            }
        }
        Ok(())
    }

    /// Shared request path. `collect` keeps the whole waveform for
    /// `synthesize`; the streaming path only forwards windows and keeps
    /// nothing.
    fn generate(
        &mut self,
        request: &TtsRequest<'_>,
        collect: bool,
        on_chunk: &mut dyn FnMut(&[f32]) -> Result<()>,
    ) -> Result<GeneratedAudio> {
        let _ = &self.config;
        self.validate(request)?;
        // Fresh per-request sampling state: repetition flags and the Philox
        // step counter restart before prefill so every utterance uses the same
        // seeded noise sequence.
        self.model.reset_sampling()?;

        let t_start = Instant::now();
        let body = match std::env::var("APXINF_QWEN3TTS_BODY_IDS") {
            Ok(spec) => spec
                .split(',')
                .filter(|part| !part.trim().is_empty())
                .map(|part| {
                    part.trim()
                        .parse::<i32>()
                        .map_err(|e| Error::Other(format!("BODY_IDS: {e}")))
                })
                .collect::<Result<Vec<i32>>>()?,
            Err(_) => self.frontend.body_ids(request.text)?,
        };
        let ids = self.frontend.prompt_ids(&body);
        let (text_len, projected) = self.model.project_text_tokens(&ids)?;
        let (prompt_rows, matrix) = self.frontend.prefill_matrix(&projected, text_len);
        let bits = to_bf16(&matrix);
        if let Ok(path) = std::env::var("APXINF_QWEN3TTS_DUMP_PREFILL") {
            let raw: Vec<u8> = bits.iter().flat_map(|b| b.to_le_bytes()).collect();
            std::fs::write(&path, &raw)
                .map_err(|e| Error::Other(format!("dump prefill {path}: {e}")))?;
            eprintln!("[qwen3-tts] dumped prefill {prompt_rows}x2048 -> {path}");
        }
        let values: Vec<bf16> = bits.iter().map(|bits| bf16::from_bits(*bits)).collect();
        let t_prompt = t_start.elapsed().as_secs_f64() * 1e3;

        let t_prefill = Instant::now();
        let (mut code, mut hidden) = self.model.prefill_host_hidden(&values, prompt_rows)?;
        let prefill_ms = t_prefill.elapsed().as_secs_f64() * 1e3;
        if timing_enabled() {
            eprintln!("[qwen3-tts] prefill code={code}");
        }

        let limit = self.max_frames(request);
        // Streaming only: the collect path decodes the whole utterance in one
        // `chunked_decode` pass, which is several times cheaper per frame than
        // a burst of small windows.
        let streaming = !collect;
        let overlap_mode = codec_overlap_mode();
        let overlap_horizon = codec_overlap_horizon();
        // Clamp the very first window too: a large APXINF_QWEN3TTS_STREAM_FRAMES
        // would otherwise pick a bucket above the configured cap.
        let mut emit_window = stream_frames().min(max_emit_window());
        let mut position = prompt_rows;
        let mut codes: Vec<i32> = Vec::new();
        let mut frames = 0usize;
        // `emitted` is the end frame of the last *submitted* window; the
        // in-flight window (if any) covers `[previous_emitted, emitted)`.
        let mut emitted = 0usize;
        let mut samples: Vec<f32> = Vec::new();
        let mut first_chunk_ms: Option<f64> = None;
        let mut codec_ms = 0.0f64;
        let mut pred_ms = 0.0f64;
        let mut embed_ms = 0.0f64;
        let mut talker_ms = 0.0f64;
        let mut first_frame_ms: Option<f64> = None;
        let pad = self.frontend.tts_pad().to_vec();
        let t_decode = Instant::now();
        let mut pending: Option<PendingWindow> = None;
        let mut pending_target: Option<(FinishWhen, usize)> = None;
        let mut pending_submit_ms = 0.0f64;

        // Submit one window of codes `[emitted, end_frame)` (with left context)
        // to the decoder stream without synchronizing it. Any previously
        // submitted window is finished first, both to preserve chunk order and
        // because all windows reuse the same captured graph buffers.
        macro_rules! submit_window {
            ($end_frame:expr) => {{
                let end_frame: usize = $end_frame;
                if pending.is_some() {
                    finish_pending!();
                }
                let begin = emitted;
                let context = begin.min(CODEC_LEFT_CONTEXT);
                let start_row = begin - context;
                let t_codec = Instant::now();
                let window = self.decoder.decode_window_submit(
                    &codes[start_row * FRAME_CODE_COLUMNS..end_frame * FRAME_CODE_COLUMNS],
                    end_frame - start_row,
                    context,
                )?;
                pending_submit_ms = t_codec.elapsed().as_secs_f64() * 1e3;
                pending = Some(window);
                emitted = end_frame;
            }};
        }

        // Wait for the in-flight window (if any), read it back and forward its
        // new samples. `codec_ms` records the exposed host time in the submit
        // and finish calls (in overlap mode the GPU work hidden under talker /
        // predictor time is not charged here).
        macro_rules! finish_pending {
            () => {{
                if let Some(window) = pending.take() {
                    pending_target = None;
                    let t_wait = Instant::now();
                    let chunk = window.finish()?;
                    codec_ms += pending_submit_ms + t_wait.elapsed().as_secs_f64() * 1e3;
                    pending_submit_ms = 0.0;
                    if first_chunk_ms.is_none() {
                        first_chunk_ms = Some(t_start.elapsed().as_secs_f64() * 1e3);
                    }
                    on_chunk(&chunk)?;
                }
            }};
        }

        macro_rules! emit_sync {
            ($end_frame:expr) => {{
                submit_window!($end_frame);
                finish_pending!();
            }};
        }

        while frames < limit {
            if code == TALKER_EOS {
                break;
            }
            let t_pred = Instant::now();
            let predicted = self.model.predictor_step(&hidden, code)?;
            pred_ms += t_pred.elapsed().as_secs_f64() * 1e3;
            let mut frame = Vec::with_capacity(FRAME_CODE_COLUMNS);
            frame.push(code);
            frame.extend_from_slice(&predicted);
            if frames == 0 && timing_enabled() {
                eprintln!("[qwen3-tts] frame0 codes: {frame:?}");
            }
            codes.extend_from_slice(&frame);
            frames += 1;

            if let Some((FinishWhen::Predictor, at)) = pending_target {
                if at == frames {
                    finish_pending!();
                }
            }

            if streaming && frames - emitted >= emit_window {
                let new_frames = frames - emitted;
                let schedule = if overlap_mode == 0 || first_chunk_ms.is_none() {
                    None
                } else {
                    match overlap_mode {
                        1 => {
                            if new_frames >= 4 {
                                Some((FinishWhen::Predictor, frames + 1))
                            } else {
                                Some((FinishWhen::Talker, frames))
                            }
                        }
                        2 => Some((FinishWhen::Predictor, frames + 1)),
                        3 => Some((FinishWhen::Talker, frames)),
                        4 => {
                            if new_frames >= 8 {
                                Some((FinishWhen::Talker, frames + 1))
                            } else if new_frames >= 4 {
                                Some((FinishWhen::Predictor, frames + 1))
                            } else {
                                Some((FinishWhen::Talker, frames))
                            }
                        }
                        5 => Some((FinishWhen::Talker, frames + overlap_horizon)),
                        _ => None,
                    }
                };
                submit_window!(frames);
                if let Some(target) = schedule {
                    pending_target = Some(target);
                } else {
                    finish_pending!();
                }
                // Doubling keeps playback fed now that a codec window is a
                // captured-graph replay: 4/8 frames of first audio cost
                // milliseconds, so the old jump to 32 is no longer needed.
                // APXINF_QWEN3TTS_FIXED_WINDOW pins the window so every call
                // hits one captured codec graph (A/B against bucketing).
                let cap = max_emit_window();
                emit_window = if std::env::var_os("APXINF_QWEN3TTS_FIXED_WINDOW").is_some() {
                    emit_window
                } else if emit_window < 32 {
                    (emit_window * 2).min(32).min(cap)
                } else {
                    (emit_window * 2).min(cap)
                };
            }

            let t_embed = Instant::now();
            let mut sum = self.model.frame_embedding_sum(&frame)?;
            for (value, pad) in sum.iter_mut().zip(pad.iter()) {
                *value += pad;
            }
            let step: Vec<bf16> = sum.iter().map(|value| bf16::from_f32(*value)).collect();
            embed_ms += t_embed.elapsed().as_secs_f64() * 1e3;
            let t_talker = Instant::now();
            let (next_code, next_hidden) = self.model.decode_step_hidden(&step, position)?;
            talker_ms += t_talker.elapsed().as_secs_f64() * 1e3;
            if frames == 1 {
                first_frame_ms = Some(t_start.elapsed().as_secs_f64() * 1e3);
            }
            position += 1;
            code = next_code;
            hidden = next_hidden;

            if let Some((FinishWhen::Talker, at)) = pending_target {
                if at == frames {
                    finish_pending!();
                }
            }
        }
        if pending.is_some() {
            finish_pending!();
        }
        let decode_ms = t_decode.elapsed().as_secs_f64() * 1e3;
        if frames == 0 {
            return Err(Error::Other("Qwen3-TTS produced no codec frames".into()));
        }
        if streaming {
            // Tail emit is chunked on purpose. A single `emit!(emitted, frames)`
            // forwards `leftover + CODEC_LEFT_CONTEXT` frames in one window, and
            // `bucket_frames` rounds that up: a missed EOS leaves ~240 frames,
            // so the window picks the 256-frame bucket and permanently captures
            // a ~3.0 GiB codec arena for the process lifetime (measured
            // 3044906752 B workspace on Orin). Chunking by `max_emit_window`
            // keeps every tail window at `<= 16 + 25 = 41` frames, which lands
            // in the already-resident 48-frame bucket, so a runaway turn costs
            // CPU time instead of gigabytes. Consecutive `decode_window` calls
            // with the same context length concatenate into the same waveform,
            // so this does not change what is rendered.
            let step = max_emit_window().max(1);
            while emitted < frames {
                let end = (emitted + step).min(frames);
                emit_sync!(end);
            }
        } else {
            let t_codec = Instant::now();
            samples = self.decoder.chunked_decode(&codes, frames)?;
            codec_ms += t_codec.elapsed().as_secs_f64() * 1e3;
        }

        if timing_enabled() {
            eprintln!(
                "[qwen3-tts] prompt={t_prompt:.2}ms prefill={prefill_ms:.2}ms decode={decode_ms:.2}ms codec={codec_ms:.2}ms frames={frames} rows={prompt_rows} samples={} first_chunk={}ms first_frame={}ms pred={pred_ms:.2}ms embed={embed_ms:.2}ms talker={talker_ms:.2}ms stream={}",
                samples.len(),
                first_chunk_ms.unwrap_or(f64::NAN),
                first_frame_ms.unwrap_or(f64::NAN),
                emit_window
            );
        }
        Ok(GeneratedAudio {
            sample_rate: SAMPLE_RATE,
            channels: 1,
            samples,
            complete: frames < limit,
        })
    }
}

impl TtsTrait for Qwen3TtsTts {
    fn contract(&self) -> Result<TtsContract> {
        Ok(TtsContract {
            sample_rate: SAMPLE_RATE,
            mel_frames_per_second: 0,
            semantic_frames_per_second: 0,
        })
    }

    fn synthesize(&mut self, request: &TtsRequest<'_>) -> Result<GeneratedAudio> {
        self.generate(request, true, &mut |_| Ok(()))
    }

    fn synthesize_stream(
        &mut self,
        request: &TtsRequest<'_>,
        on_chunk: &mut dyn FnMut(&[f32]) -> Result<()>,
    ) -> Result<GeneratedAudio> {
        self.generate(request, false, on_chunk)
    }
}
