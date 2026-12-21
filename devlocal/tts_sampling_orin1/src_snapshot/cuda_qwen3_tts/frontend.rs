//! Text / ICL prompt assembly for the CUDA Qwen3-TTS talker.
//!
//! The checkpoint is a `-Base` talker whose `talker_config.spk_id` is empty, so
//! every request goes through voice cloning (ICL). The reference path
//! (`Qwen3TTSForConditionalGeneration.generate`, `non_streaming_mode=True`)
//! builds one `[T, 2048]` `inputs_embeds` matrix and a single-row
//! `trailing_text_hidden` (= `tts_pad_embed`), and every generation step then
//! adds `tts_pad_embed` to the frame's codec-embedding sum.
//!
//! For a *fixed* voice the whole prompt is constant except the projected text
//! rows, so the invariant rows are frozen into a voice pack:
//!
//! ```text
//! prefix.bf16         [  9, 2048]  role (3) ++ base (6): tts_pad/bos over
//!                                  codec_prefill, speaker x-vector, pad+bos
//! codec_pad_bos.bf16  [  2, 2048]  codec_pad, codec_bos embeddings
//! tts_pad.bf16        [  1, 2048]  tts_pad projection
//! ref_codec.bf16      [ 67, 2048]  reference clip codec-embedding sums
//! ref_ids.i32         [ 22]        reference transcript body ids
//! ```
//!
//! and the per-request matrix is
//!
//! ```text
//! [ prefix (9)
//! | project(text[ref_body ++ body]) + codec_pad               (ref+text)
//! | tts_eos + codec_pad                                       (1)
//! | codec_bos + tts_pad                                       (1)
//! | ref_codec (67 rows) + tts_pad                             (67) ]
//! ```
//!
//! The codec block is `[codec_bos; ref_code] + tts_pad`, i.e. the BOS row
//! comes *first* and every codec row takes the pad add — see
//! `generate_icl_prompt`, which builds `codec_embed = cat([codec_bos], ref)`
//! and then `codec_embed + tts_pad_embed`.
//!
//! which is the 114-row layout the parity bins were generated from.

use std::path::{Path, PathBuf};

use apxinf_core::{Error, Result};
use apxinf_tokenizer::Tokenizer;
use half::bf16;

use crate::qwen3_tts::config::{FRAME_CODES, TXT_HIDDEN};


/// Chat wrapper around the target text: role tokens `[..3]`, body
/// `[3..len-5]`, tail `[len-5..]`.
const CHAT_PREFIX: &str = "<|im_start|>assistant\n";
const CHAT_SUFFIX: &str = "<|im_end|>\n<|im_start|>assistant\n";

/// Voice pack rows that are not text.
struct VoicePack {
    path: PathBuf,
    prefix: Vec<f32>,
    prefix_rows: usize,
    codec_pad: Vec<f32>,
    codec_bos: Vec<f32>,
    tts_pad: Vec<f32>,
    tts_eos: Vec<f32>,
    ref_codec: Vec<f32>,
    ref_codec_rows: usize,
    ref_ids: Vec<i32>,
}

impl VoicePack {
    fn read_bits(path: &Path, rows: usize) -> Result<Vec<f32>> {
        let raw = std::fs::read(path)
            .map_err(|e| Error::Other(format!("voice pack {}: {e}", path.display())))?;
        let expected = rows * TXT_HIDDEN * 2;
        if raw.len() != expected {
            return Err(Error::Other(format!(
                "voice pack {}: {} bytes, expected {expected} ({rows} rows)",
                path.display(),
                raw.len()
            )));
        }
        Ok(raw
            .chunks_exact(2)
            .map(|c| bf16::from_bits(u16::from_le_bytes([c[0], c[1]])).to_f32())
            .collect())
    }

    fn load(path: &Path) -> Result<Self> {
        let raw = std::fs::read(path.join("ref_ids.i32"))
            .map_err(|e| Error::Other(format!("voice pack ref_ids: {e}")))?;
        if raw.is_empty() || raw.len() % 4 != 0 {
            return Err(Error::Other(
                "voice pack ref_ids.i32 is not whole i32".into(),
            ));
        }
        let ref_ids: Vec<i32> = raw
            .chunks_exact(4)
            .map(|c| i32::from_le_bytes([c[0], c[1], c[2], c[3]]))
            .collect();
        let codec_pad_bos = Self::read_bits(&path.join("codec_pad_bos.bf16"), 2)?;
        let (codec_pad, codec_bos) = codec_pad_bos.split_at(TXT_HIDDEN);
        let ref_codec = Self::read_bits(&path.join("ref_codec.bf16"), 67)?;
        Ok(Self {
            path: path.to_path_buf(),
            prefix: Self::read_bits(&path.join("prefix.bf16"), 9)?,
            prefix_rows: 9,
            codec_pad: codec_pad.to_vec(),
            codec_bos: codec_bos.to_vec(),
            tts_pad: Self::read_bits(&path.join("tts_pad.bf16"), 1)?,
            tts_eos: Self::read_bits(&path.join("tts_eos.bf16"), 1)?,
            ref_codec,
            ref_codec_rows: 67,
            ref_ids,
        })
    }

    /// `[T, TXT_HIDDEN]` prompt matrix, row-major `f32`.
    fn assemble(&self, text_rows: &[f32], text_len: usize) -> Vec<f32> {
        let rows = self.prefix_rows + text_len + 1 + self.ref_codec_rows + 1;
        let mut out = Vec::with_capacity(rows * TXT_HIDDEN);
        out.extend_from_slice(&self.prefix);
        // projected text rows ++ tts_eos, plus the codec_pad embedding.
        for row in 0..text_len {
            let base = row * TXT_HIDDEN;
            for slot in 0..TXT_HIDDEN {
                out.push(text_rows[base + slot] + self.codec_pad[slot]);
            }
        }
        // tts_eos over codec_pad.
        for slot in 0..TXT_HIDDEN {
            out.push(self.tts_eos[slot] + self.codec_pad[slot]);
        }
        // codec block: BOS first, then the reference frames, all + tts_pad.
        for slot in 0..TXT_HIDDEN {
            out.push(self.codec_bos[slot] + self.tts_pad[slot]);
        }
        for row in 0..self.ref_codec_rows {
            let base = row * TXT_HIDDEN;
            for slot in 0..TXT_HIDDEN {
                out.push(self.ref_codec[base + slot] + self.tts_pad[slot]);
            }
        }
        debug_assert_eq!(out.len(), rows * TXT_HIDDEN);
        out
    }
}

/// Tokenizer + frozen voice pack.
pub struct Frontend {
    tokenizer: Tokenizer,
    voice: VoicePack,
}

impl Frontend {
    pub fn load(checkpoint: &Path) -> Result<Self> {
        let tokenizer = Tokenizer::from_qwen2_vocab(checkpoint)?;
        let voice_path = std::env::var_os("APXINF_QWEN3TTS_VOICEPACK")
            .map(PathBuf::from)
            .unwrap_or_else(|| checkpoint.join("voicepack").join("fixed_zh"));
        let voice = VoicePack::load(&voice_path)?;
        Ok(Self { tokenizer, voice })
    }

    pub fn voice_pack(&self) -> &Path {
        &self.voice.path
    }

    /// Text body ids of `text` under the Qwen chat template.
    pub fn body_ids(&self, text: &str) -> Result<Vec<i32>> {
        let chat = format!("{CHAT_PREFIX}{text}{CHAT_SUFFIX}");
        let ids = self
            .tokenizer
            .encode_with_special_tokens(&chat, true)
            .map_err(|e| Error::Other(format!("Qwen3-TTS tokenize: {e}")))?;
        if ids.len() < 9 {
            return Err(Error::Contract(
                "Qwen3-TTS text produced no body tokens".into(),
            ));
        }
        Ok(ids[3..ids.len() - 5].iter().map(|&id| id as i32).collect())
    }

    /// Ids whose projection forms the prompt: reference transcript body then
    /// the target text body (the reference pairs them in one `text_projection`
    /// call).
    pub fn prompt_ids(&self, body: &[i32]) -> Vec<i32> {
        let mut ids = self.voice.ref_ids.clone();
        ids.extend_from_slice(body);
        ids
    }

    /// `tts_pad` row added to every frame's codec-embedding sum.
    pub fn tts_pad(&self) -> &[f32] {
        &self.voice.tts_pad
    }

    /// `[rows, TXT_HIDDEN]` host `f32` prompt matrix for `body`.
    pub fn prefill_matrix(
        &self,
        projected: &[f32],
        text_len: usize,
    ) -> (usize, Vec<f32>) {
        let matrix = self.voice.assemble(projected, text_len);
        (matrix.len() / TXT_HIDDEN, matrix)
    }
}

/// `f32` values -> little-endian bf16 bit patterns.
pub fn to_bf16(values: &[f32]) -> Vec<u16> {
    values
        .iter()
        .map(|value| bf16::from_f32(*value).to_bits())
        .collect()
}

/// Code columns in one generated frame.
pub const FRAME_CODE_COLUMNS: usize = FRAME_CODES;
