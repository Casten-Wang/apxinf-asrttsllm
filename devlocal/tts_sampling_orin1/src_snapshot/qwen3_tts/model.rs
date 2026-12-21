//! Qwen3-TTS talker runtime: external-embeds prefill + one-frame-per-step
//! greedy decode.
//!
//! The caller owns the embedding pipeline (text prompt + reference-audio
//! codec codes -> `inputs_embeds [T, TXT_HIDDEN]`; per-frame embedding sums
//! -> the decode step input). This module owns the talker decoder, its KV
//! caches and the captured decode graph. P0 scope: no code predictor, no
//! code2wav — decode emits codec codes only.

use std::cell::{Cell, RefCell};
use std::collections::HashMap;
use std::path::Path;
use std::sync::Arc;
use std::time::Instant;

use apxinf_core::storage::GpuStorageHandle;
use apxinf_core::{DType, Error, Result, Shape, Storage, Tensor};
use apxinf_cuda_new::{
    ops, transfers, CudaBuffer, CudaContext as Context, ExecutionSession, PreparedPhase,
};
use half::bf16;

use super::code_predictor::{predictor_margins, PredictorGraph, PredictorState};
use super::config::*;
use super::decode_graph::{step_body, AttnMode, DecodeGraph, DecodeState};
use super::decoder::{id_to_host, view_rows, Decoder, DecoderStages};
use super::sampling::{self, SamplingState};
use super::weights::Weights;

pub struct Qwen3TtsModel {
    ctx: Arc<Context>,
    /// Lazy-upload weight store: uploads are mutating, the public API takes
    /// `&self` (same interior-mutability shape as the qwen3-asr model).
    weights: RefCell<Weights>,
    /// Persistent decode state (KV caches + fixed-address step workspace +
    /// persistent prefill workspace + the captured decode graph, built
    /// lazily). Owned by the model so the graph's captured addresses stay
    /// valid across runs; see `decode_graph::DecodeState`.
    decode_state: RefCell<DecodeState>,
    /// Code predictor state (5-layer 1024-width frame pass): its own 16-row
    /// KV caches, fixed-address workspace and captured frame graph, kept out
    /// of `DecodeState` so the talker decode graph stays untouched.
    predictor: RefCell<PredictorState>,
    /// Relaxed execution session spanning the model's lifetime: retains
    /// prepared gemm/attention executions across runs (the pooled allocator
    /// makes binding addresses recur) and suppresses the eager per-operator
    /// stream sync that would otherwise serialize the decode loop. Disable
    /// with APXINF_QWEN3TTS_SESSION=0 for A/B measurement.
    session: Option<ExecutionSession>,
    /// 首跑标志：session.run 只查执行缓存，首次遍历必须 session.prepare
    /// 建立缓存（qwen38 llm.rs 的同款模式）。prefill 带 tokens 签名：
    /// T 变化会重建 prefill_ws，绑定地址全变，需重新 prepare。
    prefill_prepared: Cell<Option<usize>>,
    /// eager decode 的 step 形状固定，prepare 一次即可。
    eager_prepared: Cell<bool>,
    /// prefill 输入池：按 embeds 行数缓存一份固定地址的设备缓冲。
    ///
    /// relaxed session 按 prepare 时的绑定地址缓存执行计划；每次请求新
    /// malloc 一份 inputs_embeds 会换地址（旧块已被释放、可能被复用），
    /// session.run 命中旧计划就会读到不再是 prompt 的行，talker 再也发不出
    /// EOS。按 T 复用同一块缓冲，地址与计划都跨请求稳定。
    /// One device buffer of `PREFILL_CAPACITY` rows, plus the row capacity it
    /// was allocated with. A single buffer keeps the GEMM `a` pointer stable
    /// across prompt lengths, so one prepared plan set serves every length.
    prefill_inputs: RefCell<Option<(usize, Tensor)>>,
    /// Captured full-prefill graphs keyed by padded bucket row count (see
    /// `prefill_host_graph`). Each graph bakes the persistent prefill
    /// workspace, KV-cache and weight addresses; cleared whenever the workspace
    /// is reallocated or the resident bucket cap is exceeded.
    prefill_graphs: RefCell<HashMap<usize, PrefillGraph>>,
}

/// One captured prefill bucket. `capacity` records the workspace row capacity
/// the recorded addresses belong to so a resized workspace invalidates it.
struct PrefillGraph {
    capacity: usize,
    phase: PreparedPhase,
}

/// Workspace arena reserved for one captured prefill phase.
const PREFILL_GRAPH_WORKSPACE_BYTES: usize = 64 * 1024 * 1024;

/// Full-prefill CUDA graph switch, `APXINF_TTS_PREFILL_GRAPH`. Unset follows
/// `cutlass_w8a8_enabled()` (on by default in the W8A8 path); `0`/`false`/
/// `off`/`no`/empty forces the host-enqueued session path.
pub(crate) fn prefill_graph_enabled() -> bool {
    match std::env::var("APXINF_TTS_PREFILL_GRAPH") {
        Ok(raw) => {
            let value = raw.trim().to_ascii_lowercase();
            !matches!(value.as_str(), "" | "0" | "false" | "off" | "no")
        }
        Err(_) => super::int8_ckpt::cutlass_w8a8_enabled(),
    }
}

/// Shared prefill boundary check: a prompt may not consume the final KV row,
/// because every successful prefill must leave room for the first decode
/// step (`position = tokens`, which writes row `tokens`). Checking here keeps
/// both the eager and captured paths from allocating/uploading an oversized
/// prompt only to fail after the last layer.
fn check_prefill_tokens(tokens: usize) -> Result<()> {
    if tokens == 0 {
        return Err(Error::Other("prefill_host expects at least one token".into()));
    }
    if tokens + 1 > KV_CAPACITY {
        return Err(Error::Other(format!(
            "kv cache overflow: {} rows exceed capacity {KV_CAPACITY}",
            tokens + 1
        )));
    }
    Ok(())
}

fn prefill_graph_max_buckets() -> usize {
    static MAX: std::sync::OnceLock<usize> = std::sync::OnceLock::new();
    *MAX.get_or_init(|| {
        std::env::var("APXINF_TTS_PREFILL_GRAPH_BUCKETS")
            .ok()
            .and_then(|value| value.trim().parse::<usize>().ok())
            .filter(|value| *value > 0)
            .unwrap_or(4)
    })
}

/// Raw little-endian bytes of a BF16 host slice without the per-call
/// `flat_map` allocation/copy the old upload path paid.
fn bf16_host_bytes(values: &[bf16]) -> &[u8] {
    debug_assert_eq!(std::mem::size_of::<bf16>(), 2);
    debug_assert!(cfg!(target_endian = "little"));
    // SAFETY: `bf16` is a 2-byte little-endian bits wrapper; the returned slice
    // borrows `values` for its lifetime and has alignment 1.
    unsafe { std::slice::from_raw_parts(values.as_ptr() as *const u8, values.len() * 2) }
}

/// 加载/上传统计（冒烟与汇报用）。
pub struct WeightStats {
    pub bytes: usize,
    pub tensors: usize,
    pub consumed_keys: usize,
    pub skipped: usize,
    pub uploaded: usize,
    pub upload_us: u128,
}

/// Prompt lengths whose prepared execution plans a session keeps resident.
///
/// One prompt length costs a full set of GEMM/attention plans (~1.37 GiB of
/// nvmap measured on orin1), because every plan is keyed by activation rows
/// and nothing else can reuse another length's plan. Keeping a few recent
/// lengths preserves the 95 ms first-audio path for a repeated length while
/// bounding the resident set; `APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS`
/// overrides the count, and 0 disables trimming.
fn prefill_cache_lengths() -> usize {
    use std::sync::OnceLock;
    static LENGTHS: OnceLock<usize> = OnceLock::new();
    *LENGTHS.get_or_init(|| {
        std::env::var("APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS")
            .ok()
            .and_then(|raw| raw.trim().parse::<usize>().ok())
            .unwrap_or(2)
    })
}

impl Qwen3TtsModel {
    /// Load the stock HF checkpoint directory (`model.safetensors`; the
    /// talker subset is converted at load, `speech_tokenizer/` is not read).
    pub fn load(directory: &Path, device_id: usize, autotune: bool) -> Result<Self> {
        let ctx = Context::new_with_autotune(device_id, autotune).map_err(Error::Cuda)?;
        let mut weights = Weights::load(directory)?;
        weights.register_w8(&ctx)?;
        eprintln!(
            "[qwen3-tts] talker weights loaded: {} bytes, {} tensors (consumed {} HF keys, skipped {})",
            weights.total_bytes(),
            weights.tensor_keys(),
            weights.consumed_keys(),
            weights.skipped_keys()
        );
        // Resident weights before the first traversal; see `upload_all`.
        let uploaded = weights.upload_all(&ctx)?;
        eprintln!("[qwen3-tts] pre-uploaded {uploaded} weights");
        // One activation-quantization scratch for every INT8 projection in the
        // process, reserved here -- before any graph capture, because a captured
        // decode graph bakes these addresses into its recorded launch arguments.
        // Sizing it for the widest reduction (`down` reads TXT_INTER) and the
        // default prefill depth covers every shape the steady state replays; a
        // longer prompt grows it once, at prefill time, and retires (never frees)
        // the old block so an already-captured graph stays valid.
        if weights.int8_projections() > 0 {
            super::int8_ckpt::reserve(&ctx, super::decoder::PREFILL_CAPACITY, TXT_INTER)?;
            eprintln!(
                "[qwen3-tts] INT8: {} projections, {} on the canonical layout (extra packed device copy)",
                weights.int8_projections(),
                super::int8_ckpt::canonical_layout_count()
            );
        }
        let decode_state = RefCell::new(DecodeState::alloc(&ctx)?);
        let predictor = RefCell::new(PredictorState::alloc(&ctx)?);
        let session = match std::env::var("APXINF_QWEN3TTS_SESSION") {
            Ok(value) if value == "0" => None,
            _ => Some(ExecutionSession::with_capacity(
                64 * 1024 * 1024,
                device_id,
            )?),
        };
        Ok(Self {
            ctx: Arc::new(ctx),
            weights: RefCell::new(weights),
            decode_state,
            predictor,
            session,
            prefill_prepared: Cell::new(None),
            eager_prepared: Cell::new(false),
            prefill_inputs: RefCell::new(None),
            prefill_graphs: RefCell::new(HashMap::new()),
        })
    }

    /// Prefill external `inputs_embeds` `[T, TXT_HIDDEN]` (BF16, on device)
    /// under the model's relaxed session. Returns the first greedily-selected
    /// codec code; the KV caches now hold rows `[0, T)`. `stages` captures
    /// per-layer hiddens for parity/debug runs.
    ///
    /// session 约束与 qwen3-asr 相同：prefill 在 relaxed session 内跑；
    /// CUDA Graph capture 不能嵌套 session，decode 首步的 capture 只能在
    /// 本函数返回之后（见 `decode_step`）。
    pub fn prefill(
        &self,
        inputs_embeds: &Tensor,
        mut stages: Option<&mut DecoderStages>,
    ) -> Result<i32> {
        let mut state = self.decode_state.borrow_mut();
        let mut weights = self.weights.borrow_mut();
        let decoder = Decoder::new();
        // RefMut 只能 DerefMut 一次：先取裸 &mut，两个不相交字段
        // （caches / prefill_ws）才能同时可变借用。
        let state_ref = &mut *state;
        let DecodeState {
            caches,
            prefill_ws,
            sampling,
            ..
        } = state_ref;
        let sampling_ref: &SamplingState = sampling;
        let mut stage = || {
            decoder.prefill(
                &self.ctx,
                &mut weights,
                caches,
                prefill_ws,
                inputs_embeds,
                Some(sampling_ref),
                stages.as_deref_mut(),
            )
        };
        // 尾表达式：两臂都返回闭包的 Result<i32>（run 内部 `?` 由本函数的
        // Result 传播），与 qwen3-asr 的 `session.run(stage)?` 等价——ASR
        // 那处 match 不是函数尾所以带 `?`，这里 match 即尾表达式故不带。
        let tokens = inputs_embeds.shape().dims().first().copied().unwrap_or(0);
        match &self.session {
            Some(session) => {
                // One prompt length adds a full set of prepared plans that no
                // other length can reuse (~1.37 GiB measured on orin1). Keep
                // the plans of the few most recent lengths and drop everything
                // when a new length arrives with that budget full. This runs
                // here, between requests, because evicting inside the
                // session's `store` aborts the graph capture that follows it.
                let capacity = super::decoder::PREFILL_CAPACITY.max(tokens);
                let bucket = super::decoder::prefill_bucket_tokens(tokens, capacity);
                if session.note_prefill_tokens(bucket, prefill_cache_lengths()) {
                    let dropped = session.clear_caches();
                    eprintln!(
                        "[qwen3-tts] prefill cache trimmed (tokens={tokens}, bucket={bucket}, types={dropped})"
                    );
                }
                // APXINF_QWEN3TTS_REPREPARE=1 forces the prepare traversal on
                // every request (diagnostic: isolates prepared-plan reuse).
                let reuse = self.prefill_prepared.get() == Some(bucket)
                    && std::env::var_os("APXINF_QWEN3TTS_REPREPARE").is_none();
                if reuse {
                    session.run(stage)
                } else {
                    let result = session.prepare(stage);
                    if result.is_ok() {
                        self.prefill_prepared.set(Some(bucket));
                    }
                    result
                }
            }
            None => stage(),
        }
    }

    /// One greedy decode step: publish the step input `x_host`
    /// (`[TXT_HIDDEN]` BF16, the frame's embedding sum) into the
    /// fixed-address `ws.x` buffer, run the talker step (writing cache row
    /// `position`), return the codec code. This is the per-frame loop entry
    /// for P1-a; from P1-b on the embedding-assembly kernel will write
    /// `ws.x` on the device instead of this host copy.
    ///
    /// Graph path (default; APXINF_QWEN3TTS_GRAPH=0 falls back to eager):
    /// runs outside the model's session — capture installs its own session
    /// and nested sessions are rejected. The first call captures; the
    /// prepare traversal has already executed that step for real, so the
    /// argmax is read straight out of `ws.index` (no replay). Later calls
    /// replay the captured graph.
    pub fn decode_step(&self, x_host: &[bf16], position: usize) -> Result<i32> {
        if x_host.len() != TXT_HIDDEN {
            return Err(Error::Other(format!(
                "step input len {}, expected {TXT_HIDDEN}",
                x_host.len()
            )));
        }
        if position + 1 > KV_CAPACITY {
            return Err(Error::Other(format!(
                "kv cache overflow: {} rows exceed capacity {KV_CAPACITY}",
                position + 1
            )));
        }
        let graph_decode = std::env::var("APXINF_QWEN3TTS_GRAPH")
            .map(|value| value != "0")
            .unwrap_or(true);
        let mut state = self.decode_state.borrow_mut();
        let mut weights = self.weights.borrow_mut();
        if graph_decode {
            let DecodeState {
                caches,
                ws,
                graph,
                attn,
                sampling,
                ..
            } = &mut *state;
            ws.set_x(x_host)?;
            if graph.is_none() {
                // capture 的 prepare 是真实执行，图内绝不能触发 H2D 权重
                // 上传——prefill 会触碰全部层权重，未 prefill 过就拒绝。
                weights.ensure_fully_uploaded()?;
                let captured = DecodeGraph::capture(
                    &self.ctx,
                    &mut weights,
                    caches,
                    ws,
                    position,
                    *attn,
                    sampling,
                )?;
                *graph = Some(captured);
                // prepare traversal 已真实执行该步，argmax 已在 ws.index。
                return id_to_host(&self.ctx, &ws.index);
            }
            let captured = graph.as_ref().expect("captured above");
            captured.step(&self.ctx, ws, position)
        } else {
            // Eager step（对齐 qwen3-asr 的 step_fast）：先发布位置相关的
            // decode meta（图路径在 replay 前由 DecodeGraph::step 更新，
            // eager 路径没有那个入口），再跑同一步体。
            let DecodeState {
                caches, ws, attn, sampling, ..
            } = &mut *state;
            ws.set_x(x_host)?;
            ws.set_position(position)?;
            ws.decode_meta
                .update(position + 1, position)
                .map_err(|e| Error::Other(format!("decode meta update: {e}")))?;
            let mut step = || -> Result<i32> {
                step_body(&self.ctx, &mut weights, caches, ws, position, *attn, sampling)?;
                id_to_host(&self.ctx, &ws.index)
            };
            match &self.session {
                Some(session) => {
                    if self.eager_prepared.get() {
                        session.run(step)
                    } else {
                        let result = session.prepare(step);
                        if result.is_ok() {
                            self.eager_prepared.set(true);
                        }
                        result
                    }
                }
                None => step(),
            }
        }
    }

    /// One code-predictor frame: the 15 predicted codes (columns 1..15) from
    /// the previous frame's talker normed hidden (`[TXT_HIDDEN]`, host) and
    /// this frame's talker code. The first call uploads the 84 code-predictor
    /// weights and captures the frame graph; its prepare traversal runs this
    /// frame for real, so that pass's codes are read back and must equal the
    /// codes of a replay of the captured graph, which is what this call
    /// returns. A difference is an error: capture must not change the
    /// arithmetic. Later calls replay. Do not call inside the model's relaxed
    /// session: capture installs its own.
    pub fn predictor_step(&self, last_hidden: &[bf16], first_code: i32) -> Result<Vec<i32>> {
        let mut state = self.predictor.borrow_mut();
        let mut weights = self.weights.borrow_mut();
        let PredictorState {
            caches,
            ws,
            sampling,
            graph,
        } = &mut *state;
        ws.set_frame(last_hidden, first_code)?;
        if graph.is_none() {
            self.ctx.synchronize().map_err(Error::Cuda)?;
            weights.ensure_predictor_uploaded(&self.ctx)?;
            let captured =
                PredictorGraph::capture(&self.ctx, &mut *weights, caches, ws, sampling)?;
            let prepare = ws.codes_host()?;
            if sampling::predictor_sample_enabled() {
                // The prepare traversal already ran this frame through the
                // sampling kernel (advancing its step counter and seen
                // flags), so its codes are this frame's output. Replaying
                // again as an equality check would resample with the next
                // Philox draw and cannot match.
                eprintln!("[qwen3-tts] predictor first frame (sampled): {prepare:?}");
                *graph = Some(captured);
                return Ok(prepare);
            }
            captured.replay()?;
            self.ctx.synchronize().map_err(Error::Cuda)?;
            let codes = ws.codes_host()?;
            eprintln!(
                "[qwen3-tts] predictor first frame: prepare {prepare:?} replay {codes:?}"
            );
            *graph = Some(captured);
            if prepare != codes {
                return Err(Error::Other(format!(
                    "predictor first frame: prepare and replay differ, prepare {prepare:?} replay {codes:?}"
                )));
            }
            return Ok(codes);
        }
        if let Some(captured) = graph.as_ref() {
            captured.replay()?;
        }
        ws.codes_host()
    }

    /// Debug: one code-predictor frame with per-step logits margins against
    /// `reference` (15 codes). Same arithmetic as `predictor_step`, run
    /// eagerly with one synchronize per step. Per step tuple: `(device code,
    /// top1 index, top1 value, top2 value, reference value, device value,
    /// tie count)`.
    pub fn predictor_step_margins(
        &self,
        last_hidden: &[bf16],
        first_code: i32,
        reference: &[i32],
    ) -> Result<Vec<(i32, i32, f32, f32, f32, f32, usize)>> {
        let mut state = self.predictor.borrow_mut();
        let mut weights = self.weights.borrow_mut();
        let PredictorState {
            caches,
            ws,
            sampling,
            ..
        } = &mut *state;
        ws.set_frame(last_hidden, first_code)?;
        weights.ensure_predictor_uploaded(&self.ctx)?;
        predictor_margins(&self.ctx, &mut *weights, caches, ws, sampling, reference)
    }

    /// Profiling: one code-predictor frame run eagerly with a synchronize
    /// after the 2-row prefix and after each of the 14 single-row steps.
    /// Returns the 15 codes plus the 15 segment times (ms), in prediction
    /// order.
    pub fn predictor_profile(
        &self,
        last_hidden: &[bf16],
        first_code: i32,
    ) -> Result<(Vec<i32>, Vec<f64>)> {
        let mut state = self.predictor.borrow_mut();
        let mut weights = self.weights.borrow_mut();
        let PredictorState {
            caches,
            ws,
            sampling,
            ..
        } = &mut *state;
        ws.set_frame(last_hidden, first_code)?;
        weights.ensure_predictor_uploaded(&self.ctx)?;
        let segments = super::code_predictor::predictor_body_timed(
            &self.ctx,
            &mut *weights,
            caches,
            ws,
            sampling,
        )?;
        let codes = ws.codes_host()?;
        Ok((codes, segments))
    }

    /// Reset the per-request sampling state (repetition flags and Philox step
    /// counter) for both the talker and the code predictor. Called at the start
    /// of every request, before prefill, so each utterance draws the same
    /// seeded noise sequence and starts with an empty repetition set.
    pub fn reset_sampling(&self) -> Result<()> {
        if sampling::sample_enabled() {
            self.decode_state.borrow().sampling.reset(&self.ctx)?;
        }
        if sampling::predictor_sample_enabled() {
            self.predictor.borrow().sampling.reset(&self.ctx)?;
        }
        Ok(())
    }

    /// Switch the decode attention implementation. The captured graph is
    /// dropped so the next step re-captures with the new path; `"naive"` and
    /// `"fa2"` are the accepted values.
    pub fn set_attn_mode(&self, mode: &str) -> Result<()> {
        let mode = match mode {
            "naive" => AttnMode::Naive,
            "fa2" => AttnMode::Fa2,
            other => return Err(Error::Other(format!("unknown attention mode {other}"))),
        };
        if mode == AttnMode::Fa2 && !apxinf_cuda_new::FA2_DECODE {
            return Err(Error::Other("FA2 decode is not compiled in".into()));
        }
        let mut state = self.decode_state.borrow_mut();
        if state.attn != mode {
            state.attn = mode;
            state.graph = None;
        }
        Ok(())
    }

    /// 对账用：decode 一步并带回 final_norm 行与 codec-head logits（host
    /// BF16）。复用 decode_step 全部路径（图/eager），两者都是 replay 后
    /// 固定地址缓冲区的一次 D2H 拷贝。
    /// 每帧 decode 用的精简版本：只回 codec code + final_norm 行。
    /// `decode_step_probe` 还会把 codec-head logits 拷回 host，那份 D2H 在
    /// 流式首窗口里没人用，却让每帧多一次全设备同步。
    pub fn decode_step_hidden(
        &self,
        x_host: &[bf16],
        position: usize,
    ) -> Result<(i32, Vec<bf16>)> {
        let code = self.decode_step(x_host, position)?;
        let state = self.decode_state.borrow();
        let hidden = transfers::to_cpu(&state.ws.final_norm)
            .map_err(|e| Error::Other(format!("hidden to_cpu: {e}")))?;
        Ok((code, hidden.as_bf16()?.to_vec()))
    }

    pub fn decode_step_probe(
        &self,
        x_host: &[bf16],
        position: usize,
    ) -> Result<(i32, Vec<bf16>, Vec<bf16>)> {
        let code = self.decode_step(x_host, position)?;
        let state = self.decode_state.borrow();
        let hidden = transfers::to_cpu(&state.ws.final_norm)
            .map_err(|e| Error::Other(format!("hidden to_cpu: {e}")))?;
        let logits = transfers::to_cpu(&state.ws.logits)
            .map_err(|e| Error::Other(format!("logits to_cpu: {e}")))?;
        Ok((
            code,
            hidden.as_bf16()?.to_vec(),
            logits.as_bf16()?.to_vec(),
        ))
    }

    /// 对账用：decode 一步并带回 codec-head logits（host `[CODEC_VOCAB]`
    /// BF16）。复用 decode_step 全部路径（图/eager），logits 是 replay 后
    /// 固定地址 `ws.logits` 的一次 D2H 拷贝。
    pub fn decode_step_with_logits(
        &self,
        x_host: &[bf16],
        position: usize,
    ) -> Result<(i32, Vec<bf16>)> {
        let code = self.decode_step(x_host, position)?;
        let state = self.decode_state.borrow();
        let logits = transfers::to_cpu(&state.ws.logits)
            .map_err(|e| Error::Other(format!("logits to_cpu: {e}")))?;
        Ok((code, logits.as_bf16()?.to_vec()))
    }

    /// 加载/上传统计（冒烟与汇报用）。
    pub fn weight_stats(&self) -> WeightStats {
        let weights = self.weights.borrow();
        WeightStats {
            bytes: weights.total_bytes(),
            tensors: weights.tensor_keys(),
            consumed_keys: weights.consumed_keys(),
            skipped: weights.skipped_keys(),
            uploaded: weights.uploaded_count(),
            upload_us: weights.upload_elapsed().as_micros(),
        }
    }

    /// DRAM 预热计划：decode 每帧真正读的全部 talker 权重 + codec head。
    ///
    /// 打包 qkv 开关只在加载期定一次，这里按 `qkv.w` 是否存在选同一条读路径，
    /// 保证读的字节与 decode 每帧的权重量一致（≈2.83 GB/pass）。
    pub fn dram_warm_all(&self) -> Result<DramWarm> {
        self.dram_warm(&self.dram_warm_keys()?)
    }

    /// 心跳计划：单个 `mlp.down.w`（≈25 MiB），供句间空转时的小访存探针用。
    pub fn dram_warm_beat(&self) -> Result<DramWarm> {
        self.dram_warm(&["text.layers.0.mlp.down.w".to_owned()])
    }

    /// 把全部权重显式传完：预热窗内不许出现 H2D。计时路径的两臂都在
    /// `prefill_warmup` 之后无条件调一次，免得只在扫描臂里多传一次。
    pub fn ensure_fully_uploaded(&self) -> Result<()> {
        self.weights.borrow_mut().ensure_fully_uploaded()
    }

    /// 字节预算的预热计划：按 `dram_warm_all` 的权重顺序取整张，凑够 `bytes`
    /// 为止；最后一张按前缀视图截断，不多读一个字节（keepalive 心跳用它把
    /// 每跳流量卡在 1–8 MiB 量级，整张 o.w 是 8.39 MiB、down.w 是 25 MiB）。
    pub fn dram_warm_budget(&self, bytes: usize) -> Result<DramWarm> {
        if bytes == 0 {
            return Err(Error::Other("dram warm budget must be positive".into()));
        }
        let keys = self.dram_warm_keys()?;
        let mut left = bytes;
        let mut total = 0usize;
        let mut plan: Vec<Tensor> = Vec::new();
        for tensor in self.warm_tensors(&keys)? {
            if left == 0 {
                break;
            }
            let available = tensor.size_in_bytes();
            total += available;
            if available <= left {
                left -= available;
                plan.push(tensor);
            } else {
                plan.push(prefix_view(&tensor, left)?);
                left = 0;
            }
        }
        if left > 0 {
            return Err(Error::Other(format!(
                "dram warm budget {bytes} exceeds the {total} bytes of warm weights"
            )));
        }
        self.from_warm_plan(plan)
    }

    fn dram_warm_keys(&self) -> Result<Vec<String>> {
        // 只查 host/device 表：预热窗内不允许出现 H2D，这个探测不能触发懒上传。
        let packed_qkv = self
            .weights
            .borrow()
            .has("text.layers.0.self_attn.qkv.w");
        let mut keys: Vec<String> = Vec::with_capacity(TXT_LAYERS * 4 + 1);
        for layer in 0..TXT_LAYERS {
            let prefix = format!("text.layers.{layer}");
            if packed_qkv {
                keys.push(format!("{prefix}.self_attn.qkv.w"));
            } else {
                for name in ["q", "k", "v"] {
                    keys.push(format!("{prefix}.self_attn.{name}.w"));
                }
            }
            for suffix in ["self_attn.o.w", "mlp.gate_up.w", "mlp.down.w"] {
                keys.push(format!("{prefix}.{suffix}"));
            }
        }
        keys.push("codec.head.w".to_owned());
        Ok(keys)
    }

    fn warm_tensors(&self, keys: &[String]) -> Result<Vec<Tensor>> {
        let mut weights = self.weights.borrow_mut();
        let mut plan: Vec<Tensor> = Vec::with_capacity(keys.len());
        for key in keys {
            plan.push(weights.get(&self.ctx, key)?);
        }
        Ok(plan)
    }

    fn dram_warm(&self, keys: &[String]) -> Result<DramWarm> {
        self.from_warm_plan(self.warm_tensors(keys)?)
    }

    fn from_warm_plan(&self, plan: Vec<Tensor>) -> Result<DramWarm> {
        let mut scratch: Vec<(Vec<usize>, Tensor)> = Vec::new();
        let mut bytes_per_pass = 0u64;
        for tensor in &plan {
            let dims = tensor.shape().dims().to_vec();
            bytes_per_pass += tensor.size_in_bytes() as u64;
            if scratch.iter().any(|(known, _)| *known == dims) {
                continue;
            }
            let zeros = Tensor::zeros(Shape::new(dims.clone()), DType::BF16);
            let device = transfers::to_cuda(&zeros, self.ctx.device_id())?;
            scratch.push((dims, device));
        }
        Ok(DramWarm {
            ctx: Arc::clone(&self.ctx),
            plan,
            scratch,
            bytes_per_pass,
        })
    }
}

/// 只读的 DRAM 访存计划：`pass()` 把计划里的权重各整块读一次，
/// 逐元素累加进同形状 scratch。不写模型任何状态（不碰 KV / position /
/// codes），因此可以在计时窗外反复跑而不影响后续数值。
pub struct DramWarm {
    ctx: Arc<Context>,
    plan: Vec<Tensor>,
    scratch: Vec<(Vec<usize>, Tensor)>,
    bytes_per_pass: u64,
}

impl DramWarm {
    pub fn tensors(&self) -> usize {
        self.plan.len()
    }

    pub fn bytes_per_pass(&self) -> u64 {
        self.bytes_per_pass
    }

    /// 跑一遍并同步，返回本遍读到的权重字节数。
    pub fn pass(&self) -> Result<u64> {
        let mut bytes = 0u64;
        for tensor in &self.plan {
            let dims = tensor.shape().dims();
            let accumulator = self
                .scratch
                .iter()
                .find(|(known, _)| known.as_slice() == dims)
                .map(|(_, device)| device)
                .ok_or_else(|| Error::Other("dram warm scratch missing".into()))?;
            ops::add_into(&self.ctx, tensor, accumulator)?;
            bytes += tensor.size_in_bytes() as u64;
        }
        self.ctx
            .synchronize()
            .map_err(|error| Error::Other(format!("dram warm sync: {error}")))?;
        Ok(bytes)
    }

    /// 至少跑满 `target_ms` 的连续访存（含首遍），返回统计。
    pub fn run_for(&self, target_ms: f64) -> Result<WarmStats> {
        let start = Instant::now();
        let mut passes = 0usize;
        let mut bytes = 0u64;
        loop {
            bytes += self.pass()?;
            passes += 1;
            if start.elapsed().as_secs_f64() * 1e3 >= target_ms {
                break;
            }
        }
        Ok(WarmStats {
            tensors: self.plan.len(),
            bytes_per_pass: self.bytes_per_pass,
            passes,
            bytes,
            elapsed_ms: start.elapsed().as_secs_f64() * 1e3,
        })
    }
}

/// `DramWarm::run_for` 的结果（只统计窗外预热，不进 decode 计时）。
pub struct WarmStats {
    pub tensors: usize,
    pub bytes_per_pass: u64,
    pub passes: usize,
    pub bytes: u64,
    pub elapsed_ms: f64,
}

/// 把一张 CUDA 张量截成前 `bytes` 字节的一维视图（BF16）。
///
/// 只用于只读访存计划：视图与原张量共享同一段显存，owner 沿用原句柄的
/// `Arc`，所以原分配在视图存活期间不会被释放；`bytes` 取 16 的倍数，
/// 因为 pointwise 的 ABI 契约按 16B 判对齐，且视图从原基址开始，
/// 对齐类别与原张量相同。
fn prefix_view(tensor: &Tensor, bytes: usize) -> Result<Tensor> {
    let total = tensor.size_in_bytes();
    if bytes == 0 {
        return Err(Error::Other("dram warm view: zero bytes".into()));
    }
    if bytes > total {
        return Err(Error::Other(format!(
            "dram warm view: {bytes} bytes exceed the {total} byte tensor"
        )));
    }
    if bytes == total {
        return Ok(tensor.clone());
    }
    if tensor.dtype() != DType::BF16 {
        return Err(Error::Other("dram warm view: only BF16 tensors".into()));
    }
    if bytes % 16 != 0 {
        return Err(Error::Other(format!(
            "dram warm view: {bytes} bytes not 16-byte aligned"
        )));
    }
    let Storage::Gpu { device, handle } = tensor.storage() else {
        return Err(Error::Other("dram warm view: tensor is not on CUDA".into()));
    };
    let device = *device;
    // SAFETY: 视图起点是原句柄的基址，长度只到 `bytes`（≤ 原 len）；
    // owner 原样克隆，原分配活到最后一个句柄释放，与视图同寿命。
    let view = unsafe {
        GpuStorageHandle::from_raw_parts(handle.ptr(), bytes, handle.owner().cloned())
    };
    Ok(Tensor::from_raw_parts(
        Shape::new(vec![bytes / 2]),
        DType::BF16,
        device,
        Storage::Gpu {
            device,
            handle: view,
        },
    ))
}

/// 首帧预捕获的一次性代价拆账，`prewarm_first_frame` 的返回值。
///
/// 每项都是该阶段的墙钟毫秒；`total_ms` 是整条链的墙钟，**不等于**四项之和
/// （末层 norm 取回、频率读取等零头不在任何一项里）。
pub struct FirstFramePrewarm {
    pub prefill_ms: f64,
    pub prepare_ms: f64,
    pub talker_capture_ms: f64,
    pub predictor_capture_ms: f64,
    pub total_ms: f64,
    /// prefill 吐出的首帧 codec code，预测器拿它当这一帧的条件。
    pub prefill_code: i32,
    /// 同一次预捕获里 `decode_step` 的返回值；`[warm] first_frame first_code=`
    /// 打的是这个数（与 `prefill_code` 不是同一个量）。
    pub decode_code: i32,
    /// decode 写入的 KV 行号，等于 prefill 的行数。
    pub position: usize,
    /// 预测器这一帧吐出的 codec code 个数。
    pub cp_codes: usize,
}

impl Qwen3TtsModel {
    /// 首帧预捕获：把每进程首帧的一次性代价（talker decode 图捕获 +
    /// 预测器图捕获）在计时请求之前兑现一次。
    ///
    /// 开关：`APXINF_TTS_WARM_FIRST_FRAME` 未设、空或 `0` 直接返回 `Ok(None)`，
    /// 不碰 GPU。只有取值为 `2` 时 example 才调用本函数（加载期调用点）；
    /// 取值为 `1` 时 example 仍走自己的 `warm_first_frame_once`，行为与改动前
    /// 一致，不经过本函数。
    ///
    /// 顺序固定：`prefill` → `ensure_fully_uploaded` → 取末层 norm 末行 →
    /// `decode_step(position = prefill 行数)` → `predictor_step`。这是实测
    /// 验证过的那条路，顺序一改就不是同一条路了。
    ///
    /// KV 残留语义：预热用 `inputs_embeds` 占掉 KV `0..T`，真实请求的 prefill
    /// 会重写 `0..T`；若真实 T 小于预热的 T，`T..prewarm_T` 的残留行不会被读
    /// （decode 只读 `< position`），不改变逐位结果。
    pub fn prewarm_first_frame(
        &self,
        inputs_embeds: &Tensor,
        first_step_input: &[bf16],
        mut stages: Option<&mut DecoderStages>,
    ) -> Result<Option<FirstFramePrewarm>> {
        if !warm_first_frame_enabled() {
            return Ok(None);
        }
        let tokens = inputs_embeds.shape().dims().first().copied().unwrap_or(0);
        if tokens == 0 {
            return Err(Error::Other("prewarm: empty inputs_embeds".into()));
        }
        let total_start = Instant::now();

        let old_ws = self.decode_state.borrow_mut().prefill_ws.take();
        eprintln!(
            "[probe] prefill_ws take at prewarm: {}",
            if old_ws.is_some() { "was_some" } else { "was_none" }
        );
        let prefill_start = Instant::now();
        let prefill_code = self.prefill(inputs_embeds, stages.as_mut().map(|held| &mut **held))?;
        let prefill_ms = elapsed_ms(prefill_start);
        drop(old_ws);

        let prepare_start = Instant::now();
        self.ensure_fully_uploaded()?;
        let prepare_ms = elapsed_ms(prepare_start);

        let final_norm = match stages.as_ref().and_then(|held| held.final_norm.as_ref()) {
            Some(tensor) => tensor,
            None => {
                return Err(Error::Other(
                    "prewarm: prefill stages missing final_norm".into(),
                ))
            }
        };
        let host_norm = transfers::to_cpu(final_norm)?;
        let norm_vals = host_norm.as_bf16()?;
        let tail = (tokens - 1) * TXT_HIDDEN;
        if norm_vals.len() < tail + TXT_HIDDEN {
            return Err(Error::Other(format!(
                "prewarm: final_norm holds {} bf16 values, need {}",
                norm_vals.len(),
                tail + TXT_HIDDEN
            )));
        }
        let last_hidden = &norm_vals[tail..tail + TXT_HIDDEN];

        let talker_start = Instant::now();
        let decode_code = self.decode_step(first_step_input, tokens)?;
        let talker_capture_ms = elapsed_ms(talker_start);

        let predictor_start = Instant::now();
        let codes = self.predictor_step(last_hidden, prefill_code)?;
        let predictor_capture_ms = elapsed_ms(predictor_start);

        Ok(Some(FirstFramePrewarm {
            prefill_ms,
            prepare_ms,
            talker_capture_ms,
            predictor_capture_ms,
            total_ms: elapsed_ms(total_start),
            prefill_code,
            decode_code,
            position: tokens,
            cp_codes: codes.len(),
        }))
    }

    /// 占位预捕获：在还没有任何请求的启动阶段，把每进程首帧的一次性代价
    /// （talker decode 图捕获 + 预测器图捕获）兑现掉。
    ///
    /// 与 [`Self::prewarm_first_frame`] 的唯一差别是输入来源——那边拿请求的
    /// `inputs_embeds`，这边自造 `[txt_rows, TXT_HIDDEN]` 全零张量，然后原样
    /// 调用它（顺序与算术一行不复制）。`stages` 自建、用完即丢：加载期还没有
    /// 请求的 stages，复用请求那份会让 `prefill_last_hidden` 被占位值污染。
    /// `prefill_ws` 不额外 take 也不清空——`prewarm_first_frame` 自己 take、
    /// 自己 drop，`=2` 就是这么发的。
    pub fn prewarm_first_frame_placeholder(
        &self,
        txt_rows: usize,
    ) -> Result<Option<FirstFramePrewarm>> {
        let mut stages = DecoderStages::new();
        let zeros = Tensor::zeros(vec![txt_rows, TXT_HIDDEN], DType::BF16);
        let embeds = transfers::to_cuda(&zeros, self.ctx.device_id())?;
        let step_input = vec![bf16::ZERO; TXT_HIDDEN];
        self.prewarm_first_frame(&embeds, &step_input, Some(&mut stages))
    }

    /// prefill 执行缓存当前绑定的 token 数：`Some(T)` 表示 `T` 行的 prefill
    /// 已经 prepare 过（下一次同长 prefill 只 run 不 prepare）。只读。
    pub fn prefill_prepared_tokens(&self) -> Option<usize> {
        self.prefill_prepared.get()
    }
}

fn elapsed_ms(start: Instant) -> f64 {
    start.elapsed().as_secs_f64() * 1e3
}

fn warm_first_frame_enabled() -> bool {
    match std::env::var("APXINF_TTS_WARM_FIRST_FRAME") {
        Ok(value) => {
            let value = value.trim().to_ascii_lowercase();
            !matches!(value.as_str(), "" | "0" | "false" | "off" | "no")
        }
        Err(_) => false,
    }
}

// ---------------------------------------------------------------------------
// Serving front end. The decode path above consumes externally prepared
// `inputs_embeds`; these helpers are the CUDA side of the text/ICL front end
// that `crate::cuda_qwen3_tts` drives. Everything here is additive — no
// arithmetic on the existing prefill/decode/predictor path changes.
// ---------------------------------------------------------------------------

impl Qwen3TtsModel {
    /// Device the talker runs on (the front end uploads its assembled embed
    /// matrix to the same device).
    pub fn device_id(&self) -> usize {
        self.ctx.device_id()
    }

    /// Prefill and return both the first codec code and the last row of the
    /// final-norm output (the hidden the code predictor and every decode step
    /// consume), read from the workspace instead of a stage capture.
    ///
    /// `DecoderStages` is deliberately not used: its per-layer deep clones
    /// allocate inside the relaxed session, and the cached execution for those
    /// copies replays against recycled memory on the next request, which
    /// corrupts every request after the first.
    pub fn prefill_host_hidden(
        &self,
        values: &[bf16],
        tokens: usize,
    ) -> Result<(i32, Vec<bf16>)> {
        let code = self.prefill_host(values, tokens, None)?;
        let host = {
            let state = self.decode_state.borrow();
            let ws = state.prefill_ws.as_ref().ok_or_else(|| {
                Error::Other("prefill workspace missing after prefill".into())
            })?;
            // Only the last live row is consumed by the caller; copying one row
            // instead of all `tokens` rows cuts the D2H traffic and keeps the
            // returned slice identical.
            let last = super::decoder::view_rows(&ws.final_norm, tokens - 1, 1, TXT_HIDDEN)?;
            transfers::to_cpu(&last)
                .map_err(|e| Error::Other(format!("prefill final_norm to_cpu: {e}")))?
        };
        let all = host
            .as_bf16()
            .map_err(|e| Error::Other(format!("prefill final_norm host read: {e}")))?;
        if all.len() != TXT_HIDDEN {
            return Err(Error::Other(format!(
                "prefill final_norm last row has {} values, expected {TXT_HIDDEN}",
                all.len()
            )));
        }
        Ok((code, all.to_vec()))
    }

    /// Prefill with the embed matrix supplied as host BF16 values, copied into
    /// a persistent per-length device buffer first (see `prefill_inputs` for
    /// why the address has to stay put across requests).
    pub fn prefill_host(
        &self,
        values: &[bf16],
        tokens: usize,
        stages: Option<&mut DecoderStages>,
    ) -> Result<i32> {
        let want = tokens * TXT_HIDDEN;
        if tokens == 0 || values.len() != want {
            return Err(Error::Other(format!(
                "prefill_host expects {want} values for {tokens} rows, got {}",
                values.len()
            )));
        }
        check_prefill_tokens(tokens)?;
        if stages.is_none() && prefill_graph_enabled() {
            return self.prefill_host_graph(values, tokens);
        }
        let bytes = bf16_host_bytes(values);
        // One fixed-address buffer for every prompt length. Only rows
        // `0..tokens` are written and only those rows are read (the prefill
        // workspace is trimmed to `tokens`), so stale rows above never matter.
        let capacity = super::decoder::PREFILL_CAPACITY.max(tokens);
        let full = {
            let mut slot = self.prefill_inputs.borrow_mut();
            let reuse = matches!(slot.as_ref(), Some((have, _)) if *have >= tokens);
            if !reuse {
                let host = Tensor::from_bf16(
                    Shape::new(vec![capacity, TXT_HIDDEN]),
                    &vec![bf16::ZERO; capacity * TXT_HIDDEN],
                )
                .map_err(|e| Error::Other(format!("prefill host tensor: {e}")))?;
                let tensor = transfers::to_cuda(&host, self.device_id())
                    .map_err(|e| Error::Other(format!("prefill upload: {e}")))?;
                *slot = Some((capacity, tensor));
            }
            let (_, tensor) = slot.as_ref().expect("initialized above");
            let buffer = CudaBuffer::from_tensor(tensor).map_err(Error::Cuda)?;
            buffer
                .copy_from_host_on(&bytes, self.ctx.stream())
                .map_err(|e| Error::Other(format!("prefill input upload: {e}")))?;
            tensor.clone()
        };
        let embeds = view_rows(&full, 0, tokens, TXT_HIDDEN)?;
        self.prefill(&embeds, stages)
    }

    /// Captured full-prefill path: one graph replay per request instead of ~300
    /// host-enqueued launches. Prompt rows are uploaded directly into
    /// `ws.hidden[0]` (the graph's first layer input), the bucket positions
    /// are published, and the graph computes the 28 layers and writes the
    /// final-norm rows. Padding rows in the bucket are causally invisible to
    /// live rows; the KV rows they write sit above `live` and are overwritten
    /// by decode steps before any attention can read them. The last-live-row
    /// gather, codec head and argmax run eagerly after replay (outside the
    /// captured graph).
    fn prefill_host_graph(&self, values: &[bf16], tokens: usize) -> Result<i32> {
        let want = tokens * TXT_HIDDEN;
        if tokens == 0 || values.len() != want {
            return Err(Error::Other(format!(
                "prefill_host_graph expects {want} values for {tokens} rows, got {}",
                values.len()
            )));
        }
        check_prefill_tokens(tokens)?;
        let capacity_needed = super::decoder::PREFILL_CAPACITY.max(tokens);
        let mut state = self.decode_state.borrow_mut();
        let mut weights = self.weights.borrow_mut();
        let mut graphs = self.prefill_graphs.borrow_mut();
        let DecodeState {
            caches,
            prefill_ws,
            sampling,
            ..
        } = &mut *state;
        if prefill_ws
            .as_ref()
            .map_or(true, |ws| ws.capacity < capacity_needed)
        {
            *prefill_ws = Some(super::decoder::PrefillWorkspace::alloc(
                &self.ctx,
                capacity_needed,
            )?);
            graphs.clear();
        }
        let ws = prefill_ws.as_mut().expect("allocated above");
        let bucket = super::decoder::prefill_bucket_tokens(tokens, ws.capacity);
        ws.tokens = bucket;
        ws.live = bucket;
        {
            // Padding rows take part in the fixed-shape GEMM/attention work.
            // Seed them with zeros (not stale/uninitialized device memory) so
            // no non-finite activation can ever appear in a masked-off row.
            let padded_len = bucket * TXT_HIDDEN;
            let mut padded = vec![bf16::from_bits(0); padded_len];
            padded[..values.len()].copy_from_slice(values);
            let buffer = CudaBuffer::from_tensor(&ws.hidden[0]).map_err(Error::Cuda)?;
            buffer
                .copy_from_host_on(bf16_host_bytes(&padded), self.ctx.stream())
                .map_err(|e| Error::Other(format!("prefill graph input upload: {e}")))?;
        }
        if ws.positions_slot != Some((0, bucket)) {
            ws.set_positions(&self.ctx, 0, bucket)?;
        }
        // Capacity growth invalidates every captured graph (the workspace
        // pointers baked into nodes moved), but a new bucket is independent:
        // keep graphs captured for other buckets of the same capacity so
        // alternating prompt lengths do not pay a re-capture each time.
        if graphs.values().any(|graph| graph.capacity != ws.capacity) {
            graphs.clear();
        }
        let needs_capture = !graphs.contains_key(&bucket);
        if needs_capture {
            weights.ensure_fully_uploaded()?;
            if graphs.len() >= prefill_graph_max_buckets() {
                graphs.clear();
            }
            let session = ExecutionSession::with_capacity(
                PREFILL_GRAPH_WORKSPACE_BYTES,
                self.ctx.device_id(),
            )?;
            let decoder = Decoder::new();
            let phase = PreparedPhase::prepare_and_capture(&self.ctx, session, || {
                decoder.prefill_graph_body(&self.ctx, &mut weights, caches, ws)
            })?;
            let nodes = phase.node_count().unwrap_or(0);
            let used = phase.workspace_used();
            let capacity = phase.workspace_capacity().max(1);
            eprintln!(
                "[qwen3-tts] prefill graph bucket={bucket} captured: {nodes} nodes, workspace {used}/{capacity} bytes ({}%)",
                used * 100 / capacity
            );
            graphs.insert(
                bucket,
                PrefillGraph {
                    capacity: ws.capacity,
                    phase,
                },
            );
        } else {
            graphs
                .get(&bucket)
                .expect("validated above")
                .phase
                .replay()?;
        }
        // Select the host-known last live row explicitly and run the codec
        // head eagerly on the context stream. Keeping the dynamic row select
        // out of the captured graph avoids relying on a device-side row id
        // upload for the returned code while preserving bit-identical logits
        // with the eager path (same `last_hidden` pointer, same gemv + argmax).
        let last_src = super::decoder::view_rows(&ws.final_norm, tokens - 1, 1, TXT_HIDDEN)?;
        transfers::copy_cuda_to_cuda(&self.ctx, &last_src, &ws.last_hidden)
            .map_err(|e| Error::Other(format!("prefill last row copy: {e}")))?;
        let decoder = Decoder::new();
        if sampling::sample_enabled() {
            decoder.codec_logits_into(
                &self.ctx,
                &mut weights,
                &ws.last_hidden,
                0,
                &mut ws.logits,
            )?;
            sampling::sample_talker_host(&self.ctx, &ws.logits, sampling, &ws.index)
        } else {
            decoder.codec_logits_argmax_into(
                &self.ctx,
                &mut weights,
                &ws.last_hidden,
                0,
                &mut ws.logits,
                &ws.index,
            )
        }
    }

    /// Raw text-token embedding rows `[ids.len(), TXT_HIDDEN]` on the device:
    /// `talker.model.text_embedding` gathered by id, before `text_projection`.
    pub fn embed_text(&self, ids: &[i32]) -> Result<Tensor> {
        let table = self.weights.borrow_mut().get(&self.ctx, "text.embed.w")?;
        let seq = ids.len();
        let host = Tensor::from_i32(Shape::new(vec![seq]), ids)
            .map_err(|e| Error::Other(format!("text ids tensor: {e}")))?;
        let device_ids = transfers::to_cuda(&host, self.ctx.device_id())
            .map_err(|e| Error::Other(format!("text ids upload: {e}")))?;
        let out = self
            .ctx
            .allocate_output(Shape::new(vec![seq, TEXT_WIDTH]), super::weights::DTYPE)?;
        let table_buffer =
            apxinf_cuda_new::CudaBuffer::from_tensor(&table).map_err(Error::Cuda)?;
        let ids_address = apxinf_cuda_new::CudaBuffer::from_tensor(&device_ids)
            .map_err(Error::Cuda)?
            .address();
        let out_buffer = apxinf_cuda_new::CudaBuffer::from_tensor(&out).map_err(Error::Cuda)?;
        ops::embedding::lookup_into(
            &self.ctx,
            super::weights::DTYPE,
            &table_buffer,
            ids_address,
            &out_buffer,
            TEXT_WIDTH,
            seq,
        )
        .map_err(|e| Error::Other(format!("text embedding lookup: {e}")))?;
        Ok(out)
    }

    /// HF `talker.text_projection`: `linear_fc2(silu(linear_fc1(x)))` over
    /// `[L, TXT_HIDDEN]`, both layers biased, activation SiLU
    /// (`talker_config.hidden_act = "silu"`). Attention-free: reachable
    /// outside the relaxed session.
    pub fn project_text(&self, rows: &Tensor) -> Result<Tensor> {
        let l = rows.shape().dims()[0];
        let mut weights = self.weights.borrow_mut();
        let fc1_w = weights.get(&self.ctx, "textproj.fc1.w")?;
        let fc1_b = weights.get(&self.ctx, "textproj.fc1.b")?;
        let fc2_w = weights.get(&self.ctx, "textproj.fc2.w")?;
        let fc2_b = weights.get(&self.ctx, "textproj.fc2.b")?;
        let mut mid = self
            .ctx
            .allocate_output(Shape::new(vec![l, TEXT_PROJ_MID]), super::weights::DTYPE)?;
        ops::gemm(&self.ctx, ops::GemmArgs::new(rows, &fc1_w, &mut mid))
            .map_err(|e| Error::Other(format!("text_projection fc1: {e}")))?;
        let mut act = self
            .ctx
            .allocate_output(Shape::new(vec![l, TEXT_PROJ_MID]), super::weights::DTYPE)?;
        ops::pointwise(
            &self.ctx,
            ops::PointwiseArgs {
                semantic: ops::PointwiseSemantic::BiasActivation,
                input: &mid,
                secondary: None,
                bias: Some(&fc1_b),
                out: &mut act,
                scales: None,
                logical_cols: 0,
                activation: ops::PointwiseActivation::Silu,
                bias_rounding: false,
                negative_slope: 0.0,
                dt: 0.0,
                output_scale: 1.0,
            },
        )
        .map_err(|e| Error::Other(format!("text_projection silu: {e}")))?;
        let mut projected = self
            .ctx
            .allocate_output(Shape::new(vec![l, TXT_HIDDEN]), super::weights::DTYPE)?;
        ops::gemm(&self.ctx, ops::GemmArgs::new(&act, &fc2_w, &mut projected))
            .map_err(|e| Error::Other(format!("text_projection fc2: {e}")))?;
        let mut out = self
            .ctx
            .allocate_output(Shape::new(vec![l, TXT_HIDDEN]), super::weights::DTYPE)?;
        ops::pointwise(
            &self.ctx,
            ops::PointwiseArgs {
                semantic: ops::PointwiseSemantic::BiasActivation,
                input: &projected,
                secondary: None,
                bias: Some(&fc2_b),
                out: &mut out,
                scales: None,
                logical_cols: 0,
                activation: ops::PointwiseActivation::None,
                bias_rounding: false,
                negative_slope: 0.0,
                dt: 0.0,
                output_scale: 1.0,
            },
        )
        .map_err(|e| Error::Other(format!("text_projection fc2 bias: {e}")))?;
        Ok(out)
    }

    /// `project_text(embed_text(ids))` as host `f32`, flat row-major. One H2D
    /// of the ids, four kernels, one D2H of `[L, TXT_HIDDEN]`.
    pub fn project_text_tokens(&self, ids: &[i32]) -> Result<(usize, Vec<f32>)> {
        let rows = self.embed_text(ids)?;
        let projected = self.project_text(&rows)?;
        let host = transfers::to_cpu(&projected)
            .map_err(|e| Error::Other(format!("text projection to_cpu: {e}")))?;
        let values = host
            .as_bf16()
            .map_err(|e| Error::Other(format!("text projection host read: {e}")))?;
        Ok((ids.len(), values.iter().map(|v| v.to_f32()).collect()))
    }

    /// One frame's talker step input before the trailing-text add: the sum of
    /// the 16 codebook embeddings for `codes`, accumulated in `f32` over the
    /// host weight copies (no device round trip). `codes[0]` comes from
    /// `talker.model.codec_embedding`, `codes[g + 1]` from predictor codebook
    /// table `g`.
    pub fn frame_embedding_sum(&self, codes: &[i32]) -> Result<Vec<f32>> {
        if codes.len() != FRAME_CODES {
            return Err(Error::Other(format!(
                "frame embedding wants {FRAME_CODES} codes, got {}",
                codes.len()
            )));
        }
        let weights = self.weights.borrow();
        let mut acc = vec![0f32; TXT_HIDDEN];
        for (group, &code) in codes.iter().enumerate() {
            let table = weights.codebook(group)?;
            let vocab = table.shape().dims()[0];
            if code < 0 || code as usize >= vocab {
                return Err(Error::Other(format!(
                    "frame code {code} (group {group}) outside vocabulary {vocab}"
                )));
            }
            let rows = table.as_bf16()?;
            let base = code as usize * TXT_HIDDEN;
            for (slot, value) in acc.iter_mut().enumerate() {
                *value += rows[base + slot].to_f32();
            }
        }
        Ok(acc)
    }
}


#[cfg(test)]
mod prefill_boundary_tests {
    use super::*;

    #[test]
    fn prefill_token_boundary_matches_kv_capacity() {
        assert!(check_prefill_tokens(0).is_err());
        assert!(check_prefill_tokens(1).is_ok());
        assert!(check_prefill_tokens(KV_CAPACITY - 1).is_ok());
        // Prompt lengths 1023, 1024 and >1024 with KV_CAPACITY = 1024: the
        // last KV row stays reserved for the first decode step.
        assert!(check_prefill_tokens(1023).is_ok());
        assert!(check_prefill_tokens(1024).is_err());
        assert!(check_prefill_tokens(1025).is_err());
        assert!(check_prefill_tokens(KV_CAPACITY).is_err());
        assert!(check_prefill_tokens(KV_CAPACITY + 1).is_err());
    }
}
