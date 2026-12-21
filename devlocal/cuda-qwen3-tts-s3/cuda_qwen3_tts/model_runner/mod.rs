//! `TtsTrait` adapter for the CUDA Qwen3-TTS-12Hz-1.7B-Base talker.
//!
//! Request path (one voice, one language, non-streaming ICL prompt):
//! `text -> body ids -> text_projection -> [114, 2048] inputs_embeds ->
//! prefill -> per-frame talker step + code predictor -> code2wav`.
//!
//! The talker step is greedy (`decode_step` argmaxes the codec head) and the
//! code predictor is its captured 15-code frame graph; both are the paths the
//! `tts_e2e` parity run validated against the reference codes.

use std::path::Path;
use std::time::Instant;

use apxinf_core::{Error, Result, Shape, Tensor};
use apxinf_cuda_new::transfers;
use half::bf16;

use crate::qwen3_tts::code2wav::Code2WavDecoder;
use crate::qwen3_tts::decoder::DecoderStages;
use crate::qwen3_tts::model::Qwen3TtsModel;
use crate::tts_trait::{GeneratedAudio, TtsContract, TtsRequest, TtsTrait};

use super::config::{Config, SAMPLE_RATE};
use super::frontend::{to_bf16, Frontend, FRAME_CODE_COLUMNS};

/// Codec EOS: a frame whose first code is this one ends the utterance.
const TALKER_EOS: i32 = 2150;
/// Hard frame cap (12 Hz, so 256 frames is ~21 s).
const MAX_FRAMES: usize = 256;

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
        let _ = &self.config;
        if request.text.trim().is_empty() {
            return Err(Error::Contract("Qwen3-TTS needs nonempty text".into()));
        }
        if let Some(voice) = request.sampling.voice {
            let voice = voice.trim();
            if !voice.is_empty() && !voice.eq_ignore_ascii_case("fixed_zh") {
                return Err(Error::Contract(format!(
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
                return Err(Error::Contract(format!(
                    "Qwen3-TTS voice pack `fixed_zh` is Chinese-only, got `{language}`"
                )));
            }
        }

        let t_start = Instant::now();
        let body = self.frontend.body_ids(request.text)?;
        let ids = self.frontend.prompt_ids(&body);
        let (text_len, projected) = self.model.project_text_tokens(&ids)?;
        let (prompt_rows, matrix) = self.frontend.prefill_matrix(&projected, text_len);
        let bits = to_bf16(&matrix);
        let values: Vec<bf16> = bits.iter().map(|bits| bf16::from_bits(*bits)).collect();
        let host = Tensor::from_bf16(Shape::new(vec![prompt_rows, 2048]), &values)
            .map_err(|e| Error::Other(format!("prefill host tensor: {e}")))?;
        let device = transfers::to_cuda(&host, self.model.device_id())
            .map_err(|e| Error::Other(format!("prefill upload: {e}")))?;
        let t_prompt = t_start.elapsed().as_secs_f64() * 1e3;

        let mut stages = DecoderStages::new();
        let t_prefill = Instant::now();
        let mut code = self.model.prefill(&device, Some(&mut stages))?;
        self.model.ensure_fully_uploaded()?;
        let prefill_ms = t_prefill.elapsed().as_secs_f64() * 1e3;
        let final_norm = stages
            .final_norm
            .as_ref()
            .ok_or_else(|| Error::Other("Qwen3-TTS prefill stages missing final_norm".into()))?;
        let host_norm = transfers::to_cpu(final_norm)
            .map_err(|e| Error::Other(format!("prefill final_norm to_cpu: {e}")))?;
        let norm_values = host_norm
            .as_bf16()
            .map_err(|e| Error::Other(format!("prefill final_norm host read: {e}")))?;
        let mut hidden = norm_values[norm_values.len() - 2048..].to_vec();

        let limit = self.max_frames(request);
        let mut position = prompt_rows;
        let mut codes: Vec<i32> = Vec::new();
        let mut frames = 0usize;
        let pad = self.frontend.tts_pad().to_vec();
        let t_decode = Instant::now();
        while frames < limit {
            if code == TALKER_EOS {
                break;
            }
            let predicted = self.model.predictor_step(&hidden, code)?;
            let mut frame = Vec::with_capacity(FRAME_CODE_COLUMNS);
            frame.push(code);
            frame.extend_from_slice(&predicted);
            codes.extend_from_slice(&frame);
            frames += 1;

            let mut sum = self.model.frame_embedding_sum(&frame)?;
            for (value, pad) in sum.iter_mut().zip(pad.iter()) {
                *value += pad;
            }
            let step: Vec<bf16> = sum.iter().map(|value| bf16::from_f32(*value)).collect();
            let (next_code, next_hidden, _logits) = self.model.decode_step_probe(&step, position)?;
            position += 1;
            code = next_code;
            hidden = next_hidden;
        }
        let decode_ms = t_decode.elapsed().as_secs_f64() * 1e3;
        if frames == 0 {
            return Err(Error::Other("Qwen3-TTS produced no codec frames".into()));
        }

        let t_codec = Instant::now();
        let samples = self.decoder.chunked_decode(&codes, frames)?;
        let codec_ms = t_codec.elapsed().as_secs_f64() * 1e3;
        if std::env::var_os("APXINF_QWEN3TTS_TIMING").is_some() {
            eprintln!(
                "[qwen3-tts] prompt={t_prompt:.2}ms prefill={prefill_ms:.2}ms decode={decode_ms:.2}ms codec={codec_ms:.2}ms frames={frames} rows={prompt_rows} samples={}",
                samples.len()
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
