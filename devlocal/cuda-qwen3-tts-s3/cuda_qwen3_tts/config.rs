//! Qwen3-TTS-12Hz-1.7B-Base checkpoint configuration.
//!
//! Reads only what one synthesis request needs: the special token ids, the
//! codec language table and the sampling limit. Talker geometry lives in
//! `qwen3_tts::config` and is validated at load by tensor shapes.

use std::collections::BTreeMap;
use std::path::Path;

use apxinf_core::{Error, Result};
use serde_json::Value;

use crate::qwen3_tts::config::KV_CAPACITY;

/// Codec output rate of this family.
pub const SAMPLE_RATE: u32 = 24_000;
/// Samples per codec frame (12.5 Hz).
pub const SAMPLES_PER_FRAME: usize = 1_920;
/// Codec vocabulary the talker classifies into.
pub const CODEC_VOCAB: usize = 3_072;

/// Special text and codec token ids, from the checkpoint `config.json`.
#[derive(Debug, Clone, Copy)]
pub struct Tokens {
    pub tts_bos: u32,
    pub tts_eos: u32,
    pub tts_pad: u32,
    pub codec_bos: u32,
    pub codec_eos: u32,
    pub codec_pad: u32,
    pub think: u32,
    pub nothink: u32,
    pub think_bos: u32,
    pub think_eos: u32,
}

pub struct Config {
    pub tokens: Tokens,
    /// Language name (lowercase) -> codec embedding row.
    pub languages: BTreeMap<String, u32>,
    /// Frame limit for one request, bounded by the KV capacity.
    pub max_frames: usize,
}

fn read_json(path: &Path) -> Result<Value> {
    let text = std::fs::read_to_string(path)
        .map_err(|e| Error::Other(format!("Qwen3-TTS config {}: {e}", path.display())))?;
    serde_json::from_str(&text)
        .map_err(|e| Error::Other(format!("Qwen3-TTS config {}: {e}", path.display())))
}

fn field<'a>(value: &'a Value, path: &str) -> Result<&'a Value> {
    path.split('.')
        .try_fold(value, |v, key| v.get(key))
        .ok_or_else(|| Error::Other(format!("Qwen3-TTS config lacks `{path}`")))
}

fn uint(value: &Value, path: &str) -> Result<u32> {
    field(value, path)?
        .as_u64()
        .and_then(|v| u32::try_from(v).ok())
        .ok_or_else(|| Error::Other(format!("Qwen3-TTS config `{path}` is not an id")))
}

impl Config {
    pub fn load(directory: &Path) -> Result<Self> {
        let main = read_json(&directory.join("config.json"))?;
        let t = "talker_config";
        let tokens = Tokens {
            tts_bos: uint(&main, "tts_bos_token_id")?,
            tts_eos: uint(&main, "tts_eos_token_id")?,
            tts_pad: uint(&main, "tts_pad_token_id")?,
            codec_bos: uint(&main, &format!("{t}.codec_bos_id"))?,
            codec_eos: uint(&main, &format!("{t}.codec_eos_token_id"))?,
            codec_pad: uint(&main, &format!("{t}.codec_pad_id"))?,
            think: uint(&main, &format!("{t}.codec_think_id"))?,
            nothink: uint(&main, &format!("{t}.codec_nothink_id"))?,
            think_bos: uint(&main, &format!("{t}.codec_think_bos_id"))?,
            think_eos: uint(&main, &format!("{t}.codec_think_eos_id"))?,
        };
        let languages = field(&main, &format!("{t}.codec_language_id"))?
            .as_object()
            .ok_or_else(|| Error::Other("Qwen3-TTS `codec_language_id` is not a map".into()))?
            .iter()
            .map(|(k, v)| {
                let id = v
                    .as_u64()
                    .and_then(|v| u32::try_from(v).ok())
                    .filter(|&v| (v as usize) < CODEC_VOCAB)
                    .ok_or_else(|| {
                        Error::Other(format!(
                            "Qwen3-TTS `codec_language_id.{k}` is not a codec id"
                        ))
                    })?;
                Ok((k.to_lowercase(), id))
            })
            .collect::<Result<BTreeMap<_, _>>>()?;
        let max_frames = match read_json(&directory.join("generation_config.json")) {
            Ok(gen) => gen
                .get("max_new_tokens")
                .and_then(|v| v.as_u64())
                .and_then(|v| usize::try_from(v).ok())
                .unwrap_or(KV_CAPACITY)
                .min(KV_CAPACITY),
            Err(_) => KV_CAPACITY,
        };
        Ok(Self {
            tokens,
            languages,
            max_frames,
        })
    }

    /// Codec language row for a request language name.
    pub fn language_id(&self, language: &str) -> Option<u32> {
        self.languages.get(&language.to_lowercase()).copied()
    }
}
