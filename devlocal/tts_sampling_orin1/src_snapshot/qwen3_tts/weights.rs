//! Lazy-upload BF16 weight store for the Qwen3-TTS-12Hz-1.7B-Base talker
//! and its code predictor.
//!
//! Reads the stock HF `model.safetensors` (`talker.*` keys, HF `[out, in]`
//! layout) and converts on the host at load: every linear matrix is
//! transposed to the apxinf `[in, out]` layout, and gate/up are fused into
//! one `[hidden, 2 * inter]` matrix with gate columns first. The
//! `text_projection` section and `speech_tokenizer/` are never read.
//! Tensors upload lazily to the device on first `get`.

use std::collections::HashMap;
use std::path::Path;
use std::time::{Duration, Instant};

use apxinf_core::{DType, Error, Result, Shape, Tensor};
use apxinf_cuda_new::{transfers, CudaContext as Context};
use half::bf16;

use super::config::{
    CODEC_VOCAB, PRED_GROUPS, PRED_HEAD_DIM, PRED_HEADS, PRED_HIDDEN, PRED_INTER, PRED_KV_HEADS,
    PRED_LAYERS, PRED_VOCAB, TEXT_PROJ_MID, TEXT_VOCAB, TEXT_WIDTH, TXT_HEAD_DIM, TXT_HIDDEN,
    TXT_HEADS, TXT_INTER, TXT_KV_HEADS, TXT_LAYERS,
};

pub const DTYPE: DType = DType::BF16;

/// Column count of the packed q/k/v projection weight (and of its single
/// gemm output row): q, then k, then v.
const QKV_PACK_WIDTH: usize = TXT_HEADS * TXT_HEAD_DIM + 2 * TXT_KV_HEADS * TXT_HEAD_DIM;
/// Bytes of the code predictor's packed q/k weight (`[PRED_HIDDEN,
/// PRED_HEADS * PRED_HEAD_DIM + kv]`, bf16).
const QK_PACK_BYTES: usize =
    PRED_HIDDEN * (PRED_HEADS * PRED_HEAD_DIM + PRED_KV_HEADS * PRED_HEAD_DIM) * 2;
/// Byte total of the checkpoint subset every run loads: 28 talker layers +
/// final norm + text_embedding + codec_embedding + codec_head + the 5
/// code-predictor layers + its norm, input projection and 15 codebook tables
/// / 15 heads. Measured from the checkpoint's safetensors header.
#[cfg(not(feature = "nx-tts-06b"))]
const BASE_LOADED_BYTES: usize = 3_816_567_296;
#[cfg(feature = "nx-tts-06b")]
const BASE_LOADED_BYTES: usize = 1801087488;
/// `talker.text_projection`: two biased `[TXT_HIDDEN, TXT_HIDDEN]` linears
/// (`linear_fc1.weight` + `linear_fc1.bias` + `linear_fc2.weight` +
/// `linear_fc2.bias`), bf16 — read by the serving front end only.
const TEXTPROJ_BYTES: usize = TEXT_PROJ_MID * TEXT_WIDTH * 2
    + TEXT_PROJ_MID * 2
    + TXT_HIDDEN * TEXT_PROJ_MID * 2
    + TXT_HIDDEN * 2;
/// Consumed HF keys: 11 per talker layer plus the four non-layer tensors, 11
/// per code-predictor layer plus its three non-layer tensors, and the 15
/// codebook tables / 15 heads. gate/up count as two each even though they
/// fuse into one host tensor. The fusion switches never change what is read
/// from the checkpoint, only what is derived from it.
// The 0.6B checkpoint omits `small_to_mtp_projection`, so the code predictor
// consumes one non-layer key (its norm) instead of three.
#[cfg(not(feature = "nx-tts-06b"))]
const PRED_MISC_KEYS: usize = 3;
#[cfg(feature = "nx-tts-06b")]
const PRED_MISC_KEYS: usize = 1;
const EXPECTED_CONSUMED_KEYS: usize =
    TXT_LAYERS * 11 + 8 + PRED_LAYERS * 11 + PRED_MISC_KEYS + 2 * PRED_GROUPS;

/// Runtime fusion switches. Read from the environment exactly once, in
/// `Weights::load`, and immutable afterwards: the captured decode launches
/// bake in whichever branch was taken at capture time, and a value re-read
/// between replays could disagree with the recorded graph. `qk_norm_rope` and
/// its paired rope launch default to on (bit-identical output, fewer launches);
/// `qkv_pack` / `qk_pack` default to off. Every switch can be turned off with
/// `APXINF_TTS_*=0`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Switches {
    /// `APXINF_TTS_QKV_PACK`: talker decode q/k/v as one gemm over a packed
    /// weight, read back as three column ranges.
    pub(crate) qkv_pack: bool,
    /// `APXINF_TTS_QK_PACK`: code-predictor single-row q/k as one gemm (the
    /// two-row prefix pass keeps its two gemms).
    pub(crate) qk_pack: bool,
    /// `APXINF_TTS_QK_NORM_ROPE`: per-head q/k norm fused with rope, one
    /// launch per side, in both the talker and the code predictor.
    pub(crate) qk_norm_rope: bool,
    /// `APXINF_TTS_QK_ROPE_PAIR`: q and k norm+rope in a single launch
    /// instead of one launch per side. Only effective with `qk_norm_rope`
    /// on; requested alone it is ignored and reported at load.
    pub(crate) qk_rope_pair: bool,
}

impl Switches {
    fn from_env() -> Self {
        let qk_norm_rope = env_flag_default("APXINF_TTS_QK_NORM_ROPE", true);
        let pair_explicit = std::env::var("APXINF_TTS_QK_ROPE_PAIR").is_ok();
        let mut qk_rope_pair =
            env_flag_default("APXINF_TTS_QK_ROPE_PAIR", qk_norm_rope);
        // The pair launch is only reachable behind the per-side switch; say so
        // instead of letting the requested bit go silently unused.
        if qk_rope_pair && !qk_norm_rope {
            if pair_explicit {
                eprintln!(
                    "[qwen3-tts] qk_rope_pair ignored: require QK_NORM_ROPE=1 (APXINF_TTS_QK_ROPE_PAIR has no effect while APXINF_TTS_QK_NORM_ROPE is off)"
                );
            }
            qk_rope_pair = false;
        }
        Self {
            qkv_pack: env_flag("APXINF_TTS_QKV_PACK"),
            qk_pack: env_flag("APXINF_TTS_QK_PACK"),
            qk_norm_rope,
            qk_rope_pair,
        }
    }
}

/// `1` / `true` / `on` / `yes` (case-insensitive, surrounding blanks
/// ignored) enable; unset or anything else leaves the switch off.
fn env_flag(name: &str) -> bool {
    match std::env::var(name) {
        Ok(value) => matches!(
            value.trim().to_ascii_lowercase().as_str(),
            "1" | "true" | "on" | "yes"
        ),
        Err(_) => false,
    }
}

/// Same parsing as [`env_flag`] with an explicit default when unset (or when
/// set to an unrecognized value). Used for optimizations that are on by
/// default and can be reverted with `NAME=0`.
fn env_flag_default(name: &str, default: bool) -> bool {
    match std::env::var(name) {
        Ok(value) => match value.trim().to_ascii_lowercase().as_str() {
            "1" | "true" | "on" | "yes" => true,
            "0" | "false" | "off" | "no" => false,
            _ => default,
        },
        Err(_) => default,
    }
}

/// Expected host byte total for the given switches: the checkpoint subset
/// plus the derived pack weights, which are not checkpoint tensors — the
/// talker q/k/v pack (`TXT_HIDDEN * QKV_PACK_WIDTH` bf16 per layer) only
/// exists with `APXINF_TTS_QKV_PACK=1`, the code-predictor q/k pack
/// (`QK_PACK_BYTES` per layer) only with `APXINF_TTS_QK_PACK=1`.
fn expected_loaded_bytes(switches: Switches) -> usize {
    BASE_LOADED_BYTES
        + TEXTPROJ_BYTES
        + if switches.qkv_pack {
            TXT_LAYERS * TXT_HIDDEN * QKV_PACK_WIDTH * 2
        } else {
            0
        }
        + if switches.qk_pack {
            PRED_LAYERS * QK_PACK_BYTES
        } else {
            0
        }
}

/// Expected host tensor count for the given switches. Ten per layer without a
/// pack (gate/up already fused into one), plus one each where a pack exists.
fn expected_loaded_tensors(switches: Switches) -> usize {
    TXT_LAYERS * (10 + switches.qkv_pack as usize)
        + 8
        + PRED_LAYERS * (10 + switches.qk_pack as usize)
        + 3
        + 2 * PRED_GROUPS
}

/// Bytes of the six talker linears a layer, in the given precision: the INT8
/// payload is one byte per parameter, the BF16 set is two, and the INT8 set
/// also carries one `F32` per *output column* of the fused operands.
fn talker_linear_bytes(int8: bool) -> usize {
    let q = TXT_HEADS * TXT_HEAD_DIM * TXT_HIDDEN;
    let kv = 2 * TXT_KV_HEADS * TXT_HEAD_DIM * TXT_HIDDEN;
    let o = TXT_HIDDEN * TXT_HEADS * TXT_HEAD_DIM;
    // gate and up fuse into one `[hidden, 2 * inter]` operand; down is the third
    // `hidden * inter` matrix.
    let mlp = 3 * TXT_HIDDEN * TXT_INTER;
    let parameters = q + kv + o + mlp;
    if !int8 {
        return parameters * 2;
    }
    let out_columns = TXT_HEADS * TXT_HEAD_DIM
        + 2 * TXT_KV_HEADS * TXT_HEAD_DIM
        + TXT_HIDDEN
        + 2 * TXT_INTER
        + TXT_HIDDEN;
    parameters + out_columns * 4
}

/// Expected host byte total when the talker linears come from the INT8
/// checkpoint: the BF16 set minus those linears, plus their I8 payload and F32
/// channel scales. Everything else — embeddings, codec head, text projection,
/// the whole code predictor — keeps its BF16 bytes.
fn expected_loaded_bytes_int8(switches: Switches) -> usize {
    expected_loaded_bytes(switches) - TXT_LAYERS * talker_linear_bytes(false)
        + TXT_LAYERS * talker_linear_bytes(true)
}

pub struct Weights {
    host: HashMap<String, Tensor>,
    device: HashMap<String, Tensor>,
    total_bytes: usize,
    consumed_keys: usize,
    skipped_keys: usize,
    /// Host tensors retained for lazy upload (== `expected_loaded_tensors`).
    tensor_keys: usize,
    /// Tensors uploaded so far (`get` counter).
    uploaded: usize,
    /// Cumulative time spent in `to_cuda` uploads.
    upload_elapsed: Duration,
    /// Fusion switches fixed at construction; see [`Switches`].
    switches: Switches,
    /// Host copies of the 16 codebook tables (`codec.embed.w` then
    /// `predictor.embed.0..15.w`). `get` removes the host copy it uploads,
    /// so the per-frame host-side code sum keeps its own references.
    codebooks: Vec<Tensor>,
    /// INT8 talker projections still on the host, keyed by destination key
    /// (`text.layers.N.self_attn.q.w`, `text.layers.N.mlp.gate_up.w`, ...).
    /// `get` uploads one through `super::int8_ckpt` and caches the resulting
    /// device `I8` tensor in `device`, so the BF16 operand never exists at all.
    int8_host: HashMap<String, apxinf_loader::Int8Weight>,
    /// How many INT8 projections the checkpoint supplied (0 for a BF16
    /// directory). Survives `int8_host` being drained by uploads.
    int8_count: usize,
}

impl Weights {
    pub fn load(directory: &Path) -> Result<Self> {
        // 开关只在这里读一次：解析结果进不可变字段，后面的载入、断言、
        // 首行打印和 decode 调用点都只认这份快照。
        let switches = Switches::from_env();
        let path = directory.join("model.safetensors");
        let t_read = Instant::now();
        let (tensors, _) = apxinf_loader::safetensors::load_native_path(&path)
            .map_err(|error| Error::Other(format!("load {}: {error}", path.display())))?;
        let read_elapsed = t_read.elapsed();

        // INT8 talker linears: `scripts/quantize_int8.py` writes the six
        // projections of every layer as I8 `[in, out]` plus a `F32 [out]` scale
        // sidecar, the exact same recipe and on-disk layout the LLM path
        // consumes. When the sidecar is present the projections never
        // materialise as BF16 — not on the host, not on the device. The weight
        // file is already mapped above, so the sidecar is the only extra read.
        let scale_path = directory.join(apxinf_loader::SCALE_FILE);
        let int8_scales: Option<HashMap<String, Tensor>> = if scale_path.is_file() {
            let t_scale = Instant::now();
            let scales = apxinf_loader::safetensors::load_native_path(&scale_path)
                .map_err(|error| {
                    Error::Other(format!("load {}: {error}", scale_path.display()))
                })?
                .0;
            eprintln!(
                "[qwen3-tts] INT8 talker projections: {} channel-scale vectors from {} ({:?})",
                scales.len(),
                scale_path.display(),
                t_scale.elapsed()
            );
            Some(scales)
        } else {
            None
        };
        if int8_scales.is_some() && switches.qkv_pack {
            return Err(Error::Other(
                "APXINF_TTS_QKV_PACK=1 has no INT8 path: the packed q|k|v operand is derived from the BF16 projections, which an INT8 checkpoint never loads".into(),
            ));
        }
        let mut int8_host: HashMap<String, apxinf_loader::Int8Weight> = HashMap::new();

        let t_convert = Instant::now();
        let mut host: HashMap<String, Tensor> = HashMap::new();
        let mut total_bytes = 0usize;
        let mut loaded_keys = 0usize;
        // 消耗的 HF 键数：每层 11（5 个转置 + gate/up 2 + 4 个 norm 直传），
        // 非层 4。注意 loaded_keys（写入 host 的张量数）每层是 10，开了 pack
        // 开关才是 11——gate/up 融合成 1 个张量、q/k/v 另出一个 pack，两个
        // 计数不能混。
        let mut consumed_keys = 0usize;

        for layer in 0..TXT_LAYERS {
            let src = format!("talker.model.layers.{layer}");
            let dst = format!("text.layers.{layer}");

            let mut converted: Vec<(String, Tensor)> = Vec::with_capacity(11);
            if let Some(scales) = int8_scales.as_ref() {
                // INT8 arm: the six projections come from the checkpoint's I8
                // payload, are fused/renamed on the host and stay quantized
                // from here on. `consumed_keys` still counts the 11 HF keys
                // this layer used (q/k/v/o = 4, gate/up = 2, down = 1, the
                // four norms = 4); the fused gate|up operand is one tensor.
                let part = |suffix: &str| -> Result<apxinf_loader::Int8Weight> {
                    let key = format!("{src}.{suffix}.weight");
                    let q = tensors.get(&key).ok_or_else(|| {
                        Error::Other(format!("missing talker weight {key}"))
                    })?;
                    if q.dtype() != DType::I8 {
                        return Err(Error::Other(format!(
                            "{key} is {}, but {} declares this checkpoint INT8",
                            q.dtype(),
                            apxinf_loader::SCALE_FILE
                        )));
                    }
                    let scale = scales.get(&key).ok_or_else(|| {
                        Error::Other(format!("{key}: INT8 weight has no channel scale"))
                    })?;
                    let weight = apxinf_loader::Int8Weight {
                        q: q.clone(),
                        scale: scale.clone(),
                    };
                    weight.validate(&key).map_err(Error::Other)?;
                    Ok(weight)
                };
                let mut take = |target: String, weight: apxinf_loader::Int8Weight| {
                    total_bytes += weight.q.size_in_bytes() + weight.scale.size_in_bytes();
                    loaded_keys += 1;
                    int8_host.insert(target, weight);
                };
                for (suffix, target) in [
                    ("self_attn.q_proj", "self_attn.q.w"),
                    ("self_attn.k_proj", "self_attn.k.w"),
                    ("self_attn.v_proj", "self_attn.v.w"),
                    ("self_attn.o_proj", "self_attn.o.w"),
                ] {
                    take(format!("{dst}.{target}"), part(suffix)?);
                }
                take(
                    format!("{dst}.mlp.gate_up.w"),
                    super::int8_ckpt::concat_output(
                        &[part("mlp.gate_proj")?, part("mlp.up_proj")?],
                        &format!("{src}.mlp.gate|up"),
                    )?,
                );
                take(format!("{dst}.mlp.down.w"), part("mlp.down_proj")?);
            } else {
                // q_proj emits TXT_HEADS*TXT_HEAD_DIM columns, which equals
                // TXT_HIDDEN only for the 1.7B checkpoint.
                let q = transpose(
                    &tensors,
                    &format!("{src}.self_attn.q_proj.weight"),
                    TXT_HEADS * TXT_HEAD_DIM,
                    TXT_HIDDEN,
                )?;
                let k = transpose(
                    &tensors,
                    &format!("{src}.self_attn.k_proj.weight"),
                    TXT_KV_HEADS * TXT_HEAD_DIM,
                    TXT_HIDDEN,
                )?;
                let v = transpose(
                    &tensors,
                    &format!("{src}.self_attn.v_proj.weight"),
                    TXT_KV_HEADS * TXT_HEAD_DIM,
                    TXT_HIDDEN,
                )?;
                // o_proj reads TXT_HEADS*TXT_HEAD_DIM columns and emits
                // TXT_HIDDEN; the two agree only at 1.7B.
                let o = transpose(
                    &tensors,
                    &format!("{src}.self_attn.o_proj.weight"),
                    TXT_HIDDEN,
                    TXT_HEADS * TXT_HEAD_DIM,
                )?;
                let gate_up = fused_gate_up(
                    raw(&tensors, &format!("{src}.mlp.gate_proj.weight"))?,
                    raw(&tensors, &format!("{src}.mlp.up_proj.weight"))?,
                    TXT_HIDDEN,
                    TXT_INTER,
                )?;
                let down = transpose(
                    &tensors,
                    &format!("{src}.mlp.down_proj.weight"),
                    TXT_HIDDEN,
                    TXT_INTER,
                )?;

                // The packed q/k/v weight is derived, not read: it only exists
                // when the talker decode path will use it (448 MiB otherwise).
                if switches.qkv_pack {
                    converted.push((
                        format!("{dst}.self_attn.qkv.w"),
                        fused_qkv(
                            &q,
                            &k,
                            &v,
                            TXT_HEADS * TXT_HEAD_DIM,
                            TXT_KV_HEADS * TXT_HEAD_DIM,
                        )?,
                    ));
                }
                converted.extend([
                    (format!("{dst}.self_attn.q.w"), q),
                    (format!("{dst}.self_attn.k.w"), k),
                    (format!("{dst}.self_attn.v.w"), v),
                    (format!("{dst}.self_attn.o.w"), o),
                    (format!("{dst}.mlp.gate_up.w"), gate_up),
                    (format!("{dst}.mlp.down.w"), down),
                ]);
            }
            let iln = direct(
                &tensors,
                &format!("{src}.input_layernorm.weight"),
                &[TXT_HIDDEN],
            )?;
            let pln = direct(
                &tensors,
                &format!("{src}.post_attention_layernorm.weight"),
                &[TXT_HIDDEN],
            )?;
            let q_norm = direct(
                &tensors,
                &format!("{src}.self_attn.q_norm.weight"),
                &[TXT_HEAD_DIM],
            )?;
            let k_norm = direct(
                &tensors,
                &format!("{src}.self_attn.k_norm.weight"),
                &[TXT_HEAD_DIM],
            )?;
            converted.extend([
                (format!("{dst}.input_layernorm.w"), iln),
                (format!("{dst}.post_attention_layernorm.w"), pln),
                (format!("{dst}.self_attn.q_norm.w"), q_norm),
                (format!("{dst}.self_attn.k_norm.w"), k_norm),
            ]);
            for (key, tensor) in converted {
                if tensor.dtype() != DTYPE {
                    return Err(Error::Other(format!(
                        "weight {key} has dtype {}, expected {DTYPE}",
                        tensor.dtype()
                    )));
                }
                total_bytes += tensor.size_in_bytes();
                loaded_keys += 1;
                host.insert(key, tensor);
            }
            consumed_keys += 11;
        }

        let norm = direct(&tensors, "talker.model.norm.weight", &[TXT_HIDDEN])?;
        let text_embedding = direct(
            &tensors,
            "talker.model.text_embedding.weight",
            &[TEXT_VOCAB, TEXT_WIDTH],
        )?;
        let codec_embedding = direct(
            &tensors,
            "talker.model.codec_embedding.weight",
            &[CODEC_VOCAB, TXT_HIDDEN],
        )?;
        let codec_head = transpose(
            &tensors,
            "talker.codec_head.weight",
            CODEC_VOCAB,
            TXT_HIDDEN,
        )?;
        for (key, tensor) in [
            ("text.norm.w".to_owned(), norm),
            ("text.embed.w".to_owned(), text_embedding),
            ("codec.embed.w".to_owned(), codec_embedding),
            ("codec.head.w".to_owned(), codec_head),
        ] {
            if tensor.dtype() != DTYPE {
                return Err(Error::Other(format!(
                    "weight {key} has dtype {}, expected {DTYPE}",
                    tensor.dtype()
                )));
            }
            total_bytes += tensor.size_in_bytes();
            loaded_keys += 1;
            host.insert(key, tensor);
        }
        consumed_keys += 4;

        // Text-side front end (`talker.text_projection`): the 2-layer SiLU MLP
        // that maps text-token embeddings into talker width. Only the serving
        // front end reads these; the decode graph never touches them.
        let fc1_w = transpose(
            &tensors,
            "talker.text_projection.linear_fc1.weight",
            TEXT_PROJ_MID,
            TEXT_WIDTH,
        )?;
        let fc1_b = direct(
            &tensors,
            "talker.text_projection.linear_fc1.bias",
            &[TEXT_PROJ_MID],
        )?;
        let fc2_w = transpose(
            &tensors,
            "talker.text_projection.linear_fc2.weight",
            TXT_HIDDEN,
            TEXT_PROJ_MID,
        )?;
        let fc2_b = direct(
            &tensors,
            "talker.text_projection.linear_fc2.bias",
            &[TXT_HIDDEN],
        )?;
        for (key, tensor) in [
            ("textproj.fc1.w".to_owned(), fc1_w),
            ("textproj.fc1.b".to_owned(), fc1_b),
            ("textproj.fc2.w".to_owned(), fc2_w),
            ("textproj.fc2.b".to_owned(), fc2_b),
        ] {
            if tensor.dtype() != DTYPE {
                return Err(Error::Other(format!(
                    "weight {key} has dtype {}, expected {DTYPE}",
                    tensor.dtype()
                )));
            }
            total_bytes += tensor.size_in_bytes();
            loaded_keys += 1;
            host.insert(key, tensor);
        }
        consumed_keys += 4;

        // Code predictor: same per-layer layout as the talker at 1024 width,
        // plus its input projection, final norm, 15 codebook tables and 15
        // per-codebook heads. Table `g` embeds code `g + 1`'s input; head `g`
        // predicts code `g + 1`.
        for layer in 0..PRED_LAYERS {
            let src = format!("talker.code_predictor.model.layers.{layer}");
            let dst = format!("predictor.layers.{layer}");

            let q = transpose(
                &tensors,
                &format!("{src}.self_attn.q_proj.weight"),
                PRED_HEADS * PRED_HEAD_DIM,
                PRED_HIDDEN,
            )?;
            let k = transpose(
                &tensors,
                &format!("{src}.self_attn.k_proj.weight"),
                PRED_KV_HEADS * PRED_HEAD_DIM,
                PRED_HIDDEN,
            )?;
            let v = transpose(
                &tensors,
                &format!("{src}.self_attn.v_proj.weight"),
                PRED_KV_HEADS * PRED_HEAD_DIM,
                PRED_HIDDEN,
            )?;
            let o = transpose(
                &tensors,
                &format!("{src}.self_attn.o_proj.weight"),
                PRED_HIDDEN,
                PRED_HEADS * PRED_HEAD_DIM,
            )?;
            let gate_up = fused_gate_up(
                raw(&tensors, &format!("{src}.mlp.gate_proj.weight"))?,
                raw(&tensors, &format!("{src}.mlp.up_proj.weight"))?,
                PRED_HIDDEN,
                PRED_INTER,
            )?;
            let down = transpose(
                &tensors,
                &format!("{src}.mlp.down_proj.weight"),
                PRED_HIDDEN,
                PRED_INTER,
            )?;
            let iln = direct(
                &tensors,
                &format!("{src}.input_layernorm.weight"),
                &[PRED_HIDDEN],
            )?;
            let pln = direct(
                &tensors,
                &format!("{src}.post_attention_layernorm.weight"),
                &[PRED_HIDDEN],
            )?;
            let q_norm = direct(
                &tensors,
                &format!("{src}.self_attn.q_norm.weight"),
                &[PRED_HEAD_DIM],
            )?;
            let k_norm = direct(
                &tensors,
                &format!("{src}.self_attn.k_norm.weight"),
                &[PRED_HEAD_DIM],
            )?;

            let mut converted: Vec<(String, Tensor)> = Vec::with_capacity(11);
            if switches.qk_pack {
                converted.push((
                    format!("{dst}.self_attn.qk.w"),
                    fused_qk(
                        &q,
                        &k,
                        PRED_HIDDEN,
                        PRED_HEADS * PRED_HEAD_DIM,
                        PRED_KV_HEADS * PRED_HEAD_DIM,
                    )?,
                ));
            }
            converted.extend([
                (format!("{dst}.self_attn.q.w"), q),
                (format!("{dst}.self_attn.k.w"), k),
                (format!("{dst}.self_attn.v.w"), v),
                (format!("{dst}.self_attn.o.w"), o),
                (format!("{dst}.mlp.gate_up.w"), gate_up),
                (format!("{dst}.mlp.down.w"), down),
                (format!("{dst}.input_layernorm.w"), iln),
                (format!("{dst}.post_attention_layernorm.w"), pln),
                (format!("{dst}.self_attn.q_norm.w"), q_norm),
                (format!("{dst}.self_attn.k_norm.w"), k_norm),
            ]);
            for (key, tensor) in converted {
                if tensor.dtype() != DTYPE {
                    return Err(Error::Other(format!(
                        "weight {key} has dtype {}, expected {DTYPE}",
                        tensor.dtype()
                    )));
                }
                total_bytes += tensor.size_in_bytes();
                loaded_keys += 1;
                host.insert(key, tensor);
            }
            consumed_keys += 11;
        }

        let pred_norm = direct(
            &tensors,
            "talker.code_predictor.model.norm.weight",
            &[PRED_HIDDEN],
        )?;
        // 1.7B maps talker width 2048 down to predictor width 1024 here. The
        // 0.6B checkpoint omits the module because both widths are already
        // 1024 — the omission *is* the identity, so synthesise one and leave
        // every downstream call site untouched.
        #[cfg(not(feature = "nx-tts-06b"))]
        let smtp_w = transpose(
            &tensors,
            "talker.code_predictor.small_to_mtp_projection.weight",
            PRED_HIDDEN,
            TXT_HIDDEN,
        )?;
        #[cfg(not(feature = "nx-tts-06b"))]
        let smtp_b = direct(
            &tensors,
            "talker.code_predictor.small_to_mtp_projection.bias",
            &[PRED_HIDDEN],
        )?;
        #[cfg(feature = "nx-tts-06b")]
        let smtp_w = {
            let mut values = vec![bf16::ZERO; PRED_HIDDEN * TXT_HIDDEN];
            for i in 0..PRED_HIDDEN.min(TXT_HIDDEN) {
                values[i * TXT_HIDDEN + i] = bf16::ONE;
            }
            Tensor::from_bf16(
                Shape::new(vec![TXT_HIDDEN, PRED_HIDDEN]),
                &values,
            )
            .map_err(|e| Error::Other(format!("smtp identity: {e}")))?
        };
        #[cfg(feature = "nx-tts-06b")]
        let smtp_b = Tensor::from_bf16(
            Shape::new(vec![PRED_HIDDEN]),
            &vec![bf16::ZERO; PRED_HIDDEN],
        )
        .map_err(|e| Error::Other(format!("smtp zero bias: {e}")))?;
        for (key, tensor) in [
            ("predictor.norm.w".to_owned(), pred_norm),
            ("predictor.smtp.w".to_owned(), smtp_w),
            ("predictor.smtp.b".to_owned(), smtp_b),
        ] {
            if tensor.dtype() != DTYPE {
                return Err(Error::Other(format!(
                    "weight {key} has dtype {}, expected {DTYPE}",
                    tensor.dtype()
                )));
            }
            total_bytes += tensor.size_in_bytes();
            loaded_keys += 1;
            host.insert(key, tensor);
        }
        // Three host tensors always land here (norm + projection weight +
        // projection bias); only the 1.7B checkpoint sources all three.
        consumed_keys += PRED_MISC_KEYS;

        for group in 0..PRED_GROUPS {
            let head = transpose(
                &tensors,
                &format!("talker.code_predictor.lm_head.{group}.weight"),
                PRED_VOCAB,
                PRED_HIDDEN,
            )?;
            let table = direct(
                &tensors,
                &format!("talker.code_predictor.model.codec_embedding.{group}.weight"),
                &[PRED_VOCAB, TXT_HIDDEN],
            )?;
            for (key, tensor) in [
                (format!("predictor.head.{group}.w"), head),
                (format!("predictor.embed.{group}.w"), table),
            ] {
                if tensor.dtype() != DTYPE {
                    return Err(Error::Other(format!(
                        "weight {key} has dtype {}, expected {DTYPE}",
                        tensor.dtype()
                    )));
                }
                total_bytes += tensor.size_in_bytes();
                loaded_keys += 1;
                host.insert(key, tensor);
            }
            consumed_keys += 2;
        }

        // The per-frame talker step input sums the 16 codebook embeddings on
        // the host (no device round trip); keep those tables out of the
        // upload-then-drop rotation `get` performs.
        let mut codebooks: Vec<Tensor> = Vec::with_capacity(PRED_GROUPS + 1);
        codebooks.push(
            host.get("codec.embed.w")
                .ok_or_else(|| Error::Other("codec.embed.w missing at load".into()))?
                .clone(),
        );
        for group in 0..PRED_GROUPS {
            let key = format!("predictor.embed.{group}.w");
            codebooks.push(
                host.get(&key)
                    .ok_or_else(|| Error::Other(format!("{key} missing at load")))?
                    .clone(),
            );
        }

        let convert_elapsed = t_convert.elapsed();
        if std::env::var("APXINF_QWEN3TTS_TIMING").is_ok() {
            eprintln!(
                "[qwen3-tts] weights load: read={read_elapsed:?} convert={convert_elapsed:?}"
            );
        }
        // 断言与下面那行打印同源：期望值只由开关快照算出，实际值就是刚累加
        // 出来的数，不另设第二份常量。INT8 检查点的期望值把六个 talker 线性
        // 层换成 I8 载荷 + F32 通道 scale，其余张量一个字节都没变。
        let expected_bytes = if int8_scales.is_some() {
            expected_loaded_bytes_int8(switches)
        } else {
            expected_loaded_bytes(switches)
        };
        let expected_tensors = expected_loaded_tensors(switches);
        if total_bytes != expected_bytes
            || loaded_keys != expected_tensors
            || consumed_keys != EXPECTED_CONSUMED_KEYS
        {
            return Err(Error::Other(format!(
                "talker weight self-check failed: {loaded_keys} tensors / {consumed_keys} consumed HF keys / {total_bytes} bytes, expected {expected_tensors} tensors / {EXPECTED_CONSUMED_KEYS} consumed HF keys / {expected_bytes} bytes (switches qkv_pack={} qk_pack={} qk_norm_rope={} qk_rope_pair={})",
                switches.qkv_pack as u8, switches.qk_pack as u8, switches.qk_norm_rope as u8,
                switches.qk_rope_pair as u8
            )));
        }
        // 每次运行都打：A/B 和逐位门靠这一行确认二进制实际走的是哪一臂。
        eprintln!(
            "[switches] qkv_pack={} qk_pack={} qk_norm_rope={} qk_rope_pair={} loaded_bytes={total_bytes} loaded_tensors={loaded_keys}",
            switches.qkv_pack as u8, switches.qk_pack as u8, switches.qk_norm_rope as u8,
            switches.qk_rope_pair as u8
        );
        let skipped_keys = tensors.len() - consumed_keys;
        Ok(Self {
            host,
            device: HashMap::new(),
            total_bytes,
            consumed_keys,
            skipped_keys,
            tensor_keys: loaded_keys,
            uploaded: 0,
            upload_elapsed: Duration::ZERO,
            switches,
            codebooks,
            int8_count: int8_host.len(),
            int8_host,
        })
    }

    /// The construction-time fusion switches, immutable for the model's life.
    pub(crate) fn switches(&self) -> Switches {
        self.switches
    }

    pub fn total_bytes(&self) -> usize {
        self.total_bytes
    }

    /// INT8 projections loaded from the checkpoint; 0 for a BF16 directory.
    pub(crate) fn int8_projections(&self) -> usize {
        self.int8_count
    }

    pub fn skipped_keys(&self) -> usize {
        self.skipped_keys
    }

    pub fn consumed_keys(&self) -> usize {
        self.consumed_keys
    }

    /// Host tensors awaiting lazy upload (the conversion output count).
    pub fn tensor_keys(&self) -> usize {
        self.tensor_keys
    }

    /// Tensors uploaded to the device so far.
    pub fn uploaded_count(&self) -> usize {
        self.uploaded
    }

    /// Cumulative H2D upload time.
    pub fn upload_elapsed(&self) -> Duration {
        self.upload_elapsed
    }

    /// 键是否存在：只查 host/device 两份表，不触发懒上传。
    pub fn has(&self, key: &str) -> bool {
        self.device.contains_key(key)
            || self.host.contains_key(key)
            || self.int8_host.contains_key(key)
    }

    /// Decode 图引用的全部张量已上传（capture 的 prepare 是真实执行，图
    /// 内绝不能触发 H2D）。口径是「decode 图实际引用的集合」：28 层 × 10
    /// + `text.norm.w` + `codec.head.w` = 282。`text.embed.w` /
    /// `codec.embed.w` 不进 decode 图（前者 P1-a 在 prefill 输入构造做
    /// 文本 token 的 embedding gather，后者是 P1-a 帧输入构造里 code →
    /// codec embedding 的查表），两张表都保留懒上传、计划设备侧使用，
    /// 故不在此列——否则本检查永假。
    /// Upload every host weight that is still resident, one key at a time.
    ///
    /// A prepared execution created during the traversal that also performed
    /// the lazy upload replays with wrong operands (the first request after
    /// load saw half-resident weights), and the session then serves that plan
    /// for the rest of the process, so every later request diverges. Uploading
    /// everything up front means the first traversal already sees resident
    /// weights.
    ///
    /// Returns the number of weights uploaded.
    pub fn upload_all(&mut self, ctx: &Context) -> Result<usize> {
        let keys: Vec<String> = self
            .host
            .iter()
            .filter(|(_, tensor)| tensor.dtype() == DTYPE)
            .map(|(key, _)| key.clone())
            .collect();
        let mut uploaded = 0usize;
        for key in keys {
            self.get(ctx, &key)?;
            uploaded += 1;
        }
        // INT8 projections are not in `host` (their dtype is I8 and their
        // operand is a pair, not a tensor), so they upload on their own pass.
        let int8_keys: Vec<String> = self.int8_host.keys().cloned().collect();
        for key in int8_keys {
            self.get(ctx, &key)?;
            uploaded += 1;
        }
        Ok(uploaded)
    }

    pub fn ensure_fully_uploaded(&self) -> Result<()> {
        const LAYER_SUFFIXES: [&str; 10] = [
            "input_layernorm.w",
            "post_attention_layernorm.w",
            "self_attn.q.w",
            "self_attn.k.w",
            "self_attn.v.w",
            "self_attn.o.w",
            "self_attn.q_norm.w",
            "self_attn.k_norm.w",
            "mlp.gate_up.w",
            "mlp.down.w",
        ];
        let mut missing: Vec<String> = Vec::new();
        for layer in 0..TXT_LAYERS {
            for suffix in LAYER_SUFFIXES {
                let key = format!("text.layers.{layer}.{suffix}");
                if !self.device.contains_key(&key) {
                    missing.push(key);
                }
            }
        }
        for key in ["text.norm.w", "codec.head.w"] {
            if !self.device.contains_key(key) {
                missing.push(key.to_owned());
            }
        }
        if !missing.is_empty() {
            return Err(Error::Other(format!(
                "qwen3-tts decode_step before prefill: {} decode-graph weight(s) not uploaded (first missing: {}); refusing capture (would upload H2D inside the graph)",
                missing.len(),
                missing[0]
            )));
        }
        Ok(())
    }

    /// Upload every tensor the code-predictor frame graph touches and return
    /// the key count. 84 keys = 5 layers × 10 + `predictor.norm.w` +
    /// `predictor.smtp.w/b` + 15 heads + 15 codebook tables +
    /// `codec.embed.w` (the row-1 lookup table). Unlike the talker there is
    /// no prefill pass that would have touched them first, so this uploads
    /// rather than checks — the capture's prepare traversal is a real
    /// execution and must not trigger H2D inside the graph.
    pub fn ensure_predictor_uploaded(&mut self, ctx: &Context) -> Result<usize> {
        const LAYER_SUFFIXES: [&str; 10] = [
            "input_layernorm.w",
            "post_attention_layernorm.w",
            "self_attn.q.w",
            "self_attn.k.w",
            "self_attn.v.w",
            "self_attn.o.w",
            "self_attn.q_norm.w",
            "self_attn.k_norm.w",
            "mlp.gate_up.w",
            "mlp.down.w",
        ];
        let mut keys: Vec<String> = Vec::with_capacity(PRED_LAYERS * 10 + 4 + 2 * PRED_GROUPS);
        for layer in 0..PRED_LAYERS {
            for suffix in LAYER_SUFFIXES {
                keys.push(format!("predictor.layers.{layer}.{suffix}"));
            }
        }
        for key in [
            "predictor.norm.w",
            "predictor.smtp.w",
            "predictor.smtp.b",
            "codec.embed.w",
        ] {
            keys.push(key.to_owned());
        }
        for group in 0..PRED_GROUPS {
            keys.push(format!("predictor.head.{group}.w"));
            keys.push(format!("predictor.embed.{group}.w"));
        }
        for key in &keys {
            self.get(ctx, key)?;
        }
        Ok(keys.len())
    }

    /// Weight-only int8 copies of every `[K, N]` projection the decode and
    /// frame graphs stream. Uploads and quantizes eagerly, at load, so no
    /// capture ever allocates; the BF16 copies stay resident for the A/B arm.
    /// Embedding tables are skipped: they are gathered, never projected.
    pub fn register_w8(&mut self, ctx: &Context) -> Result<()> {
        if !super::w8::enabled() {
            return Ok(());
        }
        let mut keys: Vec<String> = self.host.keys().cloned().collect();
        keys.sort();
        for key in keys {
            if key.contains(".embed.") {
                continue;
            }
            let device = self.get(ctx, &key)?;
            let dims = device.shape().dims();
            if dims.len() != 2 || dims[0] % 32 != 0 || dims[1] % 64 != 0 {
                continue;
            }
            super::w8::register(ctx, &device)?;
        }
        Ok(())
    }

    /// Upload a tensor once and return a shallow clone of the device tensor.
    /// Host copy of a loaded tensor — the lazy-upload source. Serving-side
    /// embedding assembly reads the codebook tables here, so a per-frame code
    /// sum costs no device round trip.
    /// Host codebook table for one code group: group 0 is the talker
    /// `codec_embedding`, group `g + 1` is predictor table `g`.
    pub fn codebook(&self, group: usize) -> Result<&Tensor> {
        self.codebooks
            .get(group)
            .ok_or_else(|| Error::Other(format!("codebook group {group} out of range")))
    }

    pub fn host(&self, key: &str) -> Result<&Tensor> {
        self.host
            .get(key)
            .ok_or_else(|| Error::Other(format!("host weight {key} missing")))
    }

    pub fn get(&mut self, ctx: &Context, key: &str) -> Result<Tensor> {
        if let Some(tensor) = self.device.get(key) {
            return Ok(tensor.clone());
        }
        if let Some(weight) = self.int8_host.remove(key) {
            let t_upload = Instant::now();
            let device = super::int8_ckpt::upload(ctx, key, &weight)?;
            self.upload_elapsed += t_upload.elapsed();
            self.uploaded += 1;
            self.device.insert(key.to_owned(), device.clone());
            return Ok(device);
        }
        let host = self
            .host
            .remove(key)
            .ok_or_else(|| Error::Other(format!("missing qwen3-tts weight {key}")))?;
        if host.dtype() != DTYPE {
            return Err(Error::Other(format!(
                "weight {key} has dtype {}, expected {DTYPE}",
                host.dtype()
            )));
        }
        let t_upload = Instant::now();
        let device = transfers::to_cuda_on(ctx, &host)?;
        self.upload_elapsed += t_upload.elapsed();
        self.uploaded += 1;
        // Predictor single-row projections get a tile-major copy for the
        // streaming GEMV. Built here, eagerly at load, so graph capture never
        // allocates or uploads.
        super::tiled::register_on_upload(ctx, key, &device, &host)?;
        self.device.insert(key.to_owned(), device.clone());
        Ok(device)
    }
}

/// Host tensor by key, checked BF16.
fn raw<'a>(tensors: &'a HashMap<String, Tensor>, key: &str) -> Result<&'a Tensor> {
    let tensor = tensors
        .get(key)
        .ok_or_else(|| Error::Other(format!("missing talker weight {key}")))?;
    if tensor.dtype() != DTYPE {
        return Err(Error::Other(format!(
            "weight {key} has dtype {}, expected {DTYPE}",
            tensor.dtype()
        )));
    }
    Ok(tensor)
}

/// Physical BF16 transpose `[out_dim, in_dim] -> [in_dim, out_dim]` on the
/// host (dtype-preserving, unlike `Tensor::transpose_last_two`, which goes
/// through f32).
fn transpose(
    tensors: &HashMap<String, Tensor>,
    key: &str,
    out_dim: usize,
    in_dim: usize,
) -> Result<Tensor> {
    let tensor = raw(tensors, key)?;
    if tensor.shape().dims() != [out_dim, in_dim] {
        return Err(Error::Other(format!(
            "weight {key} shape {:?}, expected [{out_dim}, {in_dim}]",
            tensor.shape().dims()
        )));
    }
    let src = tensor.as_bf16()?;
    let mut data = vec![bf16::ZERO; out_dim * in_dim];
    for row in 0..out_dim {
        for col in 0..in_dim {
            data[col * out_dim + row] = src[row * in_dim + col];
        }
    }
    Tensor::from_bf16(Shape::new(vec![in_dim, out_dim]), &data)
        .map_err(|e| Error::Other(format!("transpose {key}: {e}")))
}

/// Fuse HF gate/up `[inter, hidden]` into `[hidden, 2 * inter]` with gate
/// columns first. Geometry is passed in because the talker (2048/6144) and
/// the code predictor (1024/3072) share this conversion.
fn fused_gate_up(gate: &Tensor, up: &Tensor, hidden: usize, inter: usize) -> Result<Tensor> {
    if gate.shape().dims() != [inter, hidden] {
        return Err(Error::Other(format!(
            "gate_proj shape {:?}, expected [{inter}, {hidden}]",
            gate.shape().dims()
        )));
    }
    if up.shape().dims() != [inter, hidden] {
        return Err(Error::Other(format!(
            "up_proj shape {:?}, expected [{inter}, {hidden}]",
            up.shape().dims()
        )));
    }
    let g = gate.as_bf16()?;
    let u = up.as_bf16()?;
    let mut data = vec![bf16::ZERO; hidden * 2 * inter];
    for row in 0..hidden {
        for col in 0..inter {
            data[row * 2 * inter + col] = g[col * hidden + row];
            data[row * 2 * inter + inter + col] = u[col * hidden + row];
        }
    }
    Tensor::from_bf16(Shape::new(vec![hidden, 2 * inter]), &data)
        .map_err(|e| Error::Other(format!("fused gate_up: {e}")))
}

/// Fuse the three already-transposed projection weights — q `[hidden, hidden]`,
/// k and v `[hidden, kv]` — into one `[hidden, hidden + 2 * kv]` weight with
/// the q columns first, then k, then v: the decode path's single-projection
/// layout, so the columns are copied in place and never transposed again.
fn fused_qkv(q: &Tensor, k: &Tensor, v: &Tensor, hidden: usize, kv: usize) -> Result<Tensor> {
    if q.shape().dims() != [hidden, hidden] {
        return Err(Error::Other(format!(
            "q_proj shape {:?}, expected [{hidden}, {hidden}]",
            q.shape().dims()
        )));
    }
    for (tensor, name) in [(k, "k_proj"), (v, "v_proj")] {
        if tensor.shape().dims() != [hidden, kv] {
            return Err(Error::Other(format!(
                "{name} shape {:?}, expected [{hidden}, {kv}]",
                tensor.shape().dims()
            )));
        }
    }
    let qs = q.as_bf16()?;
    let ks = k.as_bf16()?;
    let vs = v.as_bf16()?;
    let fused = hidden + 2 * kv;
    let mut data = vec![bf16::ZERO; hidden * fused];
    for row in 0..hidden {
        for col in 0..hidden {
            data[row * fused + col] = qs[row * hidden + col];
        }
        for col in 0..kv {
            data[row * fused + hidden + col] = ks[row * kv + col];
            data[row * fused + hidden + kv + col] = vs[row * kv + col];
        }
    }
    Tensor::from_bf16(Shape::new(vec![hidden, fused]), &data)
        .map_err(|e| Error::Other(format!("fused qkv: {e}")))
}

/// Fuse the two already-transposed projection weights — q `[in_dim, q_out]`,
/// k `[in_dim, kv]` — into one `[in_dim, q_out + kv]` weight with the q
/// columns first, then k: the code predictor's single-row projection layout,
/// so the columns are copied in place and never transposed again. The q width
/// is passed explicitly because it differs from `in_dim` here.
fn fused_qk(
    q: &Tensor,
    k: &Tensor,
    in_dim: usize,
    q_out: usize,
    kv: usize,
) -> Result<Tensor> {
    if q.shape().dims() != [in_dim, q_out] {
        return Err(Error::Other(format!(
            "q_proj shape {:?}, expected [{in_dim}, {q_out}]",
            q.shape().dims()
        )));
    }
    if k.shape().dims() != [in_dim, kv] {
        return Err(Error::Other(format!(
            "k_proj shape {:?}, expected [{in_dim}, {kv}]",
            k.shape().dims()
        )));
    }
    let qs = q.as_bf16()?;
    let ks = k.as_bf16()?;
    let fused = q_out + kv;
    let mut data = vec![bf16::ZERO; in_dim * fused];
    for row in 0..in_dim {
        for col in 0..q_out {
            data[row * fused + col] = qs[row * q_out + col];
        }
        for col in 0..kv {
            data[row * fused + q_out + col] = ks[row * kv + col];
        }
    }
    Tensor::from_bf16(Shape::new(vec![in_dim, fused]), &data)
        .map_err(|e| Error::Other(format!("fused qk: {e}")))
}

/// Pass-through tensor with shape check.
fn direct(tensors: &HashMap<String, Tensor>, key: &str, dims: &[usize]) -> Result<Tensor> {
    let tensor = raw(tensors, key)?;
    if tensor.shape().dims() != dims {
        return Err(Error::Other(format!(
            "weight {key} shape {:?}, expected {dims:?}",
            tensor.shape().dims()
        )));
    }
    Ok(tensor.clone())
}
