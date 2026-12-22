#!/usr/bin/env bash
set -euo pipefail

# Isolated Round 4 SOTA ASR build (100% BF16 bit-exact, zero 4-bit):
# Based on builds/asr_r4/apxinf-unified (retains APXINF_ASR_TIED_EMBED +
# APXINF_ASR_PACKED_GEMV=lm_single + persistent wave_dev + StageSession reuse).
# Adds:
#   1. Zero-clone, truncated H2D waveform upload (uploads only max(samples, prev_dirty)).
#   2. Monotonic fixed-pointer PrefillWorkspace (min capacity=256 rows, zero-copy view_rows/view_i32).
#   3. Zero-sync prefill argmax readback via HostMappedBuffer (id_to_host_step).
#   (Warmup /warmup_stage reuses ExecutionSession so nvgpu stays fast & never stalls E2E requests.)
ROOT=/home/wwxq/apxopt/results/nx_eval_953de4
BASE_BUILD=$ROOT/builds/asr_r4
TIED_BUILD=$ROOT/builds/asr_tied
OUT=$ROOT/builds/asr_sota
SRC=$OUT/apxinf-unified
MODEL_DIR=$SRC/crates/apxinf-model/src/cuda_qwen3_asr/model
TIED_MODEL_DIR=$TIED_BUILD/apxinf-unified/crates/apxinf-model/src/cuda_qwen3_asr/model

if [[ $(uname -m) != aarch64 ]]; then
  echo "Expected NX aarch64" >&2
  exit 2
fi

mkdir -p "$OUT"
rm -rf "$SRC"
mkdir -p "$SRC"
rsync -a --exclude=/target/ --exclude=/.git/ --exclude=/devlocal/ "$BASE_BUILD/apxinf-unified/" "$SRC/"

python3 - "$MODEL_DIR" <<'PY'
from pathlib import Path
import sys

mdir = Path(sys.argv[1])

# --- Patch 1: model/decoder.rs ---
dec_path = mdir / "decoder.rs"
dec = dec_path.read_text(encoding="utf-8")

# 1a. Add view_i32 helper right after view_rows
old = """/// Row-range view `[count, cols]` of a contiguous BF16 `[rows, cols]` tensor.
pub(crate) fn view_rows(tensor: &Tensor, start: usize, count: usize, cols: usize) -> Result<Tensor> {
    let buffer = CudaBuffer::from_tensor(tensor).map_err(Error::Cuda)?;
    let view = buffer
        .view(start * cols * 2, count * cols * 2)
        .map_err(|e| Error::Other(format!("decoder view_rows: {e}")))?;
    view.as_tensor(Shape::new(vec![count, cols]), DTYPE)
        .map_err(|e| Error::Other(format!("decoder view_rows as_tensor: {e}")))
}"""
new = old + """

/// Prefix view `[count]` of a contiguous I32 `[cap]` tensor.
pub(crate) fn view_i32(tensor: &Tensor, count: usize) -> Result<Tensor> {
    let buffer = CudaBuffer::from_tensor(tensor).map_err(Error::Cuda)?;
    let view = buffer
        .view(0, count * 4)
        .map_err(|e| Error::Other(format!("decoder view_i32: {e}")))?;
    view.as_tensor(Shape::new(vec![count]), DType::I32)
        .map_err(|e| Error::Other(format!("decoder view_i32 as_tensor: {e}")))
}"""
assert old in dec, "decoder: missing view_rows anchor"
dec = dec.replace(old, new, 1)

# 1b. Monotonic capacity in ensure_prefill_workspace (with tokens bounds guard)
old = """pub(crate) fn ensure_prefill_workspace(
    ctx: &Context,
    ws: &mut Option<PrefillWorkspace>,
    tokens: usize,
) -> Result<()> {
    if ws.as_ref().map_or(true, |w| w.tokens != tokens) {
        *ws = Some(PrefillWorkspace::alloc(ctx, tokens)?);
    }
    Ok(())
}"""
new = """const MIN_PREFILL_WS_CAP: usize = 256;

pub(crate) fn ensure_prefill_workspace(
    ctx: &Context,
    ws: &mut Option<PrefillWorkspace>,
    tokens: usize,
) -> Result<()> {
    if tokens == 0 || tokens > KV_CAPACITY {
        return Err(Error::Other(format!(
            "invalid prefill tokens {tokens} (capacity {KV_CAPACITY})"
        )));
    }
    if ws.as_ref().map_or(true, |w| tokens > w.tokens) {
        let cap = tokens.max(MIN_PREFILL_WS_CAP).min(KV_CAPACITY);
        let cap = ws
            .as_ref()
            .map_or(cap, |w| cap.max((w.tokens * 2).min(KV_CAPACITY)));
        *ws = None;
        *ws = Some(PrefillWorkspace::alloc(ctx, cap)?);
    }
    Ok(())
}"""
assert old in dec, "decoder: missing ensure_prefill_workspace anchor"
dec = dec.replace(old, new, 1)

# 1c. Allow prefix upload in set_ids and set_positions
old = """    pub(crate) fn set_ids(&mut self, ctx: &Context, ids: &[i32]) -> Result<()> {
        if ids.len() != self.tokens {
            return Err(Error::Other(format!(
                "prefill ids len {} does not match workspace signature {}",
                ids.len(),
                self.tokens
            )));
        }
        let bytes: Vec<u8> = ids.iter().flat_map(|v| v.to_le_bytes()).collect();
        let buffer = CudaBuffer::from_tensor(&self.ids).map_err(Error::Cuda)?;
        buffer
            .copy_from_host_on(&bytes, ctx.stream())
            .map_err(|e| Error::Other(format!("prefill ids upload: {e}")))?;
        Ok(())
    }

    /// Host rewrite of the positions buffer to `[kv_offset, kv_offset + tokens)`,
    /// ordered on the context stream (see [`Self::set_ids`]).
    pub(crate) fn set_positions(&mut self, ctx: &Context, kv_offset: usize, tokens: usize) -> Result<()> {
        if tokens != self.tokens {
            return Err(Error::Other(format!(
                "prefill positions len {tokens} does not match workspace signature {}",
                self.tokens
            )));
        }
        let values: Vec<i32> = (kv_offset as i32..(kv_offset + tokens) as i32).collect();
        let bytes: Vec<u8> = values.iter().flat_map(|v| v.to_le_bytes()).collect();
        let buffer = CudaBuffer::from_tensor(&self.positions).map_err(Error::Cuda)?;
        buffer
            .copy_from_host_on(&bytes, ctx.stream())
            .map_err(|e| Error::Other(format!("prefill positions upload: {e}")))?;
        Ok(())
    }"""
new = """    pub(crate) fn set_ids(&mut self, ctx: &Context, ids: &[i32]) -> Result<()> {
        if ids.len() > self.tokens {
            return Err(Error::Other(format!(
                "prefill ids len {} exceeds workspace capacity {}",
                ids.len(),
                self.tokens
            )));
        }
        let bytes: Vec<u8> = ids.iter().flat_map(|v| v.to_le_bytes()).collect();
        let buffer = CudaBuffer::from_tensor(&self.ids).map_err(Error::Cuda)?;
        buffer
            .copy_from_host_on(&bytes, ctx.stream())
            .map_err(|e| Error::Other(format!("prefill ids upload: {e}")))?;
        Ok(())
    }

    /// Host rewrite of the positions buffer to `[kv_offset, kv_offset + tokens)`,
    /// ordered on the context stream (see [`Self::set_ids`]).
    pub(crate) fn set_positions(&mut self, ctx: &Context, kv_offset: usize, tokens: usize) -> Result<()> {
        if tokens > self.tokens {
            return Err(Error::Other(format!(
                "prefill positions len {tokens} exceeds workspace capacity {}",
                self.tokens
            )));
        }
        let values: Vec<i32> = (kv_offset as i32..(kv_offset + tokens) as i32).collect();
        let bytes: Vec<u8> = values.iter().flat_map(|v| v.to_le_bytes()).collect();
        let buffer = CudaBuffer::from_tensor(&self.positions).map_err(Error::Cuda)?;
        buffer
            .copy_from_host_on(&bytes, ctx.stream())
            .map_err(|e| Error::Other(format!("prefill positions upload: {e}")))?;
        Ok(())
    }"""
assert old in dec, "decoder: missing set_ids/set_positions anchor"
dec = dec.replace(old, new, 1)

# 1d. prefill() uses monotonic capacity + zero-copy views + fast HostMappedBuffer readback
old = """    pub(crate) fn prefill(
        &self,
        ctx: &Context,
        weights: &mut Weights,
        caches: &mut KvCaches,
        prefill_ws: &mut Option<PrefillWorkspace>,
        ids: &[i32],
        audio_embeds: &Tensor,
        audio_offset: usize,
        n_audio: usize,
    ) -> Result<i32> {"""
new = """    pub fn prefill_fast(
        &self,
        ctx: &Context,
        weights: &mut Weights,
        caches: &mut KvCaches,
        prefill_ws: &mut Option<PrefillWorkspace>,
        readback: &HostMappedBuffer,
        ids: &[i32],
        audio_embeds: &Tensor,
        audio_offset: usize,
        n_audio: usize,
    ) -> Result<i32> {"""
assert old in dec, "decoder: missing prefill sig anchor"
dec = dec.replace(old, new, 1)

old = """        if prefill_ws.as_ref().map_or(true, |w| w.tokens != tokens) {
            *prefill_ws = Some(PrefillWorkspace::alloc(ctx, tokens)?);
        }
        let ws = prefill_ws.as_mut().expect("allocated above");

        self.embed_into(ctx, weights, ids, ws)?;
        // Splice the projected audio embeddings over the placeholder rows.
        let dest = view_rows(&ws.hidden[0], audio_offset, n_audio, TXT_HIDDEN)?;
        copy_cuda_to_cuda(ctx, audio_embeds, &dest)
            .map_err(|e| Error::Other(format!("audio splice: {e}")))?;

        self.layers_staged(ctx, weights, caches, ws, 0, true, None)?;
        // Last row -> logits -> argmax, all into persistent buffers (prefill
        // computes logits for the last row's view only).
        self.logits_argmax_into(
            ctx,
            weights,
            &ws.final_norm,
            tokens - 1,
            &mut ws.logits,
            &ws.index,
        )
    }"""
new = """        if tokens == 0 || tokens > KV_CAPACITY {
            return Err(Error::Other(format!(
                "invalid prefill tokens {tokens} (capacity {KV_CAPACITY})"
            )));
        }
        ensure_prefill_workspace(ctx, prefill_ws, tokens)?;
        let ws = prefill_ws.as_mut().expect("allocated above");

        self.embed_into(ctx, weights, ids, ws)?;
        // Splice the projected audio embeddings over the placeholder rows.
        let dest = view_rows(&ws.hidden[0], audio_offset, n_audio, TXT_HIDDEN)?;
        copy_cuda_to_cuda(ctx, audio_embeds, &dest)
            .map_err(|e| Error::Other(format!("audio splice: {e}")))?;

        self.layers_staged_len(ctx, weights, caches, ws, tokens, 0, true, None)?;
        // Last row -> logits -> argmax, all into persistent buffers (prefill
        // computes logits for the last row's view only).
        self.logits_argmax_into_fast(
            ctx,
            weights,
            &ws.final_norm,
            tokens - 1,
            &mut ws.logits,
            &ws.index,
            Some(readback),
        )
    }"""
assert old in dec, "decoder: missing prefill body anchor"
dec = dec.replace(old, new, 1)

# 1e. embed_into slices views for tokens <= ws.tokens
old = """        ws.set_ids(ctx, ids)?;
        weights.embed(ctx, &table, &ws.ids, &ws.hidden[0])
            .map_err(|e| Error::Other("embedding_gather: ".to_owned() + &e.to_string()))?;"""
new = """        ws.set_ids(ctx, ids)?;
        let ids_view = view_i32(&ws.ids, ids.len())?;
        let out_view = view_rows(&ws.hidden[0], 0, ids.len(), TXT_HIDDEN)?;
        weights.embed(ctx, &table, &ids_view, &out_view)
            .map_err(|e| Error::Other("embedding_gather: ".to_owned() + &e.to_string()))?;"""
assert old in dec, "decoder: missing embed_into anchor"
dec = dec.replace(old, new, 1)

# 1f. layers_staged wraps layers_staged_len with ws.tokens for parity tests
old = """    pub(crate) fn layers_staged(
        &self,
        ctx: &Context,
        weights: &mut Weights,
        caches: &mut KvCaches,
        ws: &mut PrefillWorkspace,
        kv_offset: usize,
        causal: bool,
        mut stages: Option<&mut DecoderStages>,
    ) -> Result<()> {
        let tokens = ws.tokens;"""
new = """    pub(crate) fn layers_staged(
        &self,
        ctx: &Context,
        weights: &mut Weights,
        caches: &mut KvCaches,
        ws: &mut PrefillWorkspace,
        kv_offset: usize,
        causal: bool,
        stages: Option<&mut DecoderStages>,
    ) -> Result<()> {
        let tokens = ws.tokens;
        self.layers_staged_len(ctx, weights, caches, ws, tokens, kv_offset, causal, stages)
    }

    pub(crate) fn layers_staged_len(
        &self,
        ctx: &Context,
        weights: &mut Weights,
        caches: &mut KvCaches,
        ws: &mut PrefillWorkspace,
        tokens: usize,
        kv_offset: usize,
        causal: bool,
        mut stages: Option<&mut DecoderStages>,
    ) -> Result<()> {"""
assert old in dec, "decoder: missing layers_staged sig anchor"
dec = dec.replace(old, new, 1)

# 1g. Slice every ws buffer in layers_staged_len to `tokens` rows
old = """        ws.set_positions(ctx, kv_offset, tokens)?;
        let fused_qk_kv = fused_qk_kv_enabled();"""
new = """        ws.set_positions(ctx, kv_offset, tokens)?;
        let hidden_v = [
            view_rows(&ws.hidden[0], 0, tokens, TXT_HIDDEN)?,
            view_rows(&ws.hidden[1], 0, tokens, TXT_HIDDEN)?,
        ];
        let mut normed_v = view_rows(&ws.normed, 0, tokens, TXT_HIDDEN)?;
        let mut q_v = view_rows(&ws.q, 0, tokens, TXT_HEADS * TXT_HEAD_DIM)?;
        let mut k_v = view_rows(&ws.k, 0, tokens, TXT_KV_HEADS * TXT_HEAD_DIM)?;
        let mut v_v = view_rows(&ws.v, 0, tokens, TXT_KV_HEADS * TXT_HEAD_DIM)?;
        let mut q_normed_v = view_rows(&ws.q_normed, 0, tokens * TXT_HEADS, TXT_HEAD_DIM)?;
        let mut k_normed_v = view_rows(&ws.k_normed, 0, tokens * TXT_KV_HEADS, TXT_HEAD_DIM)?;
        let attn_out_v = view_rows(&ws.attn_out, 0, tokens, TXT_HEADS * TXT_HEAD_DIM)?;
        let mut attn_proj_v = view_rows(&ws.attn_proj, 0, tokens, TXT_HIDDEN)?;
        let mut normed2_v = view_rows(&ws.normed2, 0, tokens, TXT_HIDDEN)?;
        let mut fused_v = view_rows(&ws.fused, 0, tokens, 2 * TXT_INTER)?;
        let inner_v = view_rows(&ws.inner, 0, tokens, TXT_INTER)?;
        let mut outer_v = view_rows(&ws.outer, 0, tokens, TXT_HIDDEN)?;
        let mut final_norm_v = view_rows(&ws.final_norm, 0, tokens, TXT_HIDDEN)?;
        let positions_v = view_i32(&ws.positions, tokens)?;
        let fused_qk_kv = fused_qk_kv_enabled();"""
assert old in dec, "decoder: missing layers_staged_len views anchor"
dec = dec.replace(old, new, 1)

# Replace exact references inside layers_staged_len only (multiline-safe regex)
import re
idx_start = dec.index("pub(crate) fn layers_staged_len(")
idx_end = dec.index("pub(crate) fn logits_argmax_into(", idx_start)
body = dec[idx_start:idx_end]
ws_map = {
    "q_normed": "q_normed_v",
    "k_normed": "k_normed_v",
    "attn_proj": "attn_proj_v",
    "attn_out": "attn_out_v",
    "normed2": "normed2_v",
    "normed": "normed_v",
    "final_norm": "final_norm_v",
    "positions": "positions_v",
    "fused": "fused_v",
    "inner": "inner_v",
    "outer": "outer_v",
    "q": "q_v",
    "k": "k_v",
    "v": "v_v",
}
body = body.replace("ws.hidden[cur]", "hidden_v[cur]")
body = body.replace("ws.hidden[(cur + 1) % 2]", "hidden_v[(cur + 1) % 2]")
body = re.sub(
    r"\bws\s*\.\s*(q_normed|k_normed|attn_proj|attn_out|normed2|normed|final_norm|positions|fused|inner|outer|q|k|v)\b",
    lambda m: ws_map[m.group(1)],
    body,
)
# Fix the view_rows/view_i32 declarations we just accidentally mangled!
restore_map = [
    ("view_rows(&hidden_v[0],", "view_rows(&ws.hidden[0],"),
    ("view_rows(&hidden_v[1],", "view_rows(&ws.hidden[1],"),
    ("view_rows(&normed_v,", "view_rows(&ws.normed,"),
    ("view_rows(&q_v,", "view_rows(&ws.q,"),
    ("view_rows(&k_v,", "view_rows(&ws.k,"),
    ("view_rows(&v_v,", "view_rows(&ws.v,"),
    ("view_rows(&q_normed_v,", "view_rows(&ws.q_normed,"),
    ("view_rows(&k_normed_v,", "view_rows(&ws.k_normed,"),
    ("view_rows(&attn_out_v,", "view_rows(&ws.attn_out,"),
    ("view_rows(&attn_proj_v,", "view_rows(&ws.attn_proj,"),
    ("view_rows(&normed2_v,", "view_rows(&ws.normed2,"),
    ("view_rows(&fused_v,", "view_rows(&ws.fused,"),
    ("view_rows(&inner_v,", "view_rows(&ws.inner,"),
    ("view_rows(&outer_v,", "view_rows(&ws.outer,"),
    ("view_rows(&final_norm_v,", "view_rows(&ws.final_norm,"),
    ("view_i32(&positions_v,", "view_i32(&ws.positions,"),
]
for bad, good in restore_map:
    body = body.replace(bad, good)
# Ensure no stray ws.<field> references remain in layers_staged_len (other than view_* initializers)
leftover = [
    line.strip()
    for line in body.splitlines()
    if re.search(r"\bws\s*\.", line)
    and not re.search(r"view_(rows|i32)\(&ws\.", line)
    and "ws.set_positions(" not in line
]
assert not leftover, f"decoder: leftover ws.* references in layers_staged_len: {leftover}"
# Ensure mutable borrow for hidden_v[(cur + 1) % 2]
dec = dec[:idx_start] + body + dec[idx_end:]
dec = dec.replace("let hidden_v = [", "let mut hidden_v = [", 1)

# 1h. Add logits_argmax_into_fast using HostMappedBuffer
old = """    pub(crate) fn logits_argmax_into(
        &self,
        ctx: &Context,
        weights: &mut Weights,
        final_hidden: &Tensor,
        row: usize,
        logits: &mut Tensor,
        index: &Tensor,
    ) -> Result<i32> {
        let last = view_rows(final_hidden, row, 1, TXT_HIDDEN)?;
        if crate::cuda_qwen3_asr::weights::single_lm_head() {
            let (lm_head, packed) = weights.get_decode(ctx, "text.lm_head.w", false)?;
            if !packed {
                return Err(Error::Other("missing packed LM head".into()));
            }
            ops::gemv_stream_asr_packed(ctx, &lm_head, &last, logits, 1.0)
                .map_err(|e| Error::Other(format!("packed lm_head gemv: {e}")))?;
        } else {
            let lm_head = weights.get(ctx, "text.lm_head.w")?;
            gemm_into(ctx, &last, &lm_head, logits)
                .map_err(|e| Error::Other(format!("lm_head gemm: {e}")))?;
        }
        ops::argmax(ctx, ArgmaxArgs::new(logits, index))
            .map_err(|e| Error::Other(format!("argmax: {e}")))?;
        id_to_host(ctx, index)
    }"""
new = """    pub(crate) fn logits_argmax_into(
        &self,
        ctx: &Context,
        weights: &mut Weights,
        final_hidden: &Tensor,
        row: usize,
        logits: &mut Tensor,
        index: &Tensor,
    ) -> Result<i32> {
        self.logits_argmax_into_fast(ctx, weights, final_hidden, row, logits, index, None)
    }

    pub(crate) fn logits_argmax_into_fast(
        &self,
        ctx: &Context,
        weights: &mut Weights,
        final_hidden: &Tensor,
        row: usize,
        logits: &mut Tensor,
        index: &Tensor,
        readback: Option<&HostMappedBuffer>,
    ) -> Result<i32> {
        let last = view_rows(final_hidden, row, 1, TXT_HIDDEN)?;
        if crate::cuda_qwen3_asr::weights::single_lm_head() {
            let (lm_head, packed) = weights.get_decode(ctx, "text.lm_head.w", false)?;
            if !packed {
                return Err(Error::Other("missing packed LM head".into()));
            }
            ops::gemv_stream_asr_packed(ctx, &lm_head, &last, logits, 1.0)
                .map_err(|e| Error::Other(format!("packed lm_head gemv: {e}")))?;
        } else {
            let lm_head = weights.get(ctx, "text.lm_head.w")?;
            gemm_into(ctx, &last, &lm_head, logits)
                .map_err(|e| Error::Other(format!("lm_head gemm: {e}")))?;
        }
        ops::argmax(ctx, ArgmaxArgs::new(logits, index))
            .map_err(|e| Error::Other(format!("argmax: {e}")))?;
        if let Some(rb) = readback {
            id_to_host_step(ctx, index, rb)
        } else {
            id_to_host(ctx, index)
        }
    }"""
assert old in dec, "decoder: missing logits_argmax_into anchor"
dec = dec.replace(old, new, 1)

dec_path.write_text(dec, encoding="utf-8")
print("[asr_sota] patched model/decoder.rs")

# --- Patch 2: model/mod.rs ---
mod_path = mdir / "mod.rs"
mod = mod_path.read_text(encoding="utf-8")

# 2a. Zero wave_dev once at load and init wave_dirty = 0
old = """        let wave_dev = ctx.allocate_output(Shape::new(vec![SAMPLES]), DType::F32)?;
        Ok(Self {
            ctx: Arc::new(ctx),
            frontend,
            weights: RefCell::new(weights),
            decode_state,
            encode_ws: RefCell::new(None),
            mel,
            wave_host: RefCell::new(vec![0.0f32; SAMPLES]),
            wave_dirty: Cell::new(SAMPLES),
            wave_dev,
            stage: RefCell::new(None),
        })"""
new = """        let wave_host_init = vec![0.0f32; SAMPLES];
        let wave_dev = ctx.allocate_output(Shape::new(vec![SAMPLES]), DType::F32)?;
        {
            let host = Tensor::from_f32(vec![SAMPLES], &wave_host_init)?;
            apxinf_cuda_new::transfers::copy_cpu_to_cuda_on(&ctx, &host, &wave_dev)?;
        }
        Ok(Self {
            ctx: Arc::new(ctx),
            frontend,
            weights: RefCell::new(weights),
            decode_state,
            encode_ws: RefCell::new(None),
            mel,
            wave_host: RefCell::new(wave_host_init),
            wave_dirty: Cell::new(0),
            wave_dev,
            stage: RefCell::new(None),
        })"""
assert old in mod, "mod: missing init anchor"
mod = mod.replace(old, new, 1)

# 2b. Zero-clone truncated H2D upload
old = """        {
            let mut wh = self.wave_host.borrow_mut();
            wh[..samples].copy_from_slice(&waveform[..samples]);
            let clear_end = self.wave_dirty.get().max(samples).min(SAMPLES);
            if samples < clear_end {
                wh[samples..clear_end].fill(0.0);
            }
            self.wave_dirty.set(samples);
            let host = Tensor::from_f32(vec![SAMPLES], &wh)?;
            // Stream-ordered upload into fixed device address.
            apxinf_cuda_new::transfers::copy_cpu_to_cuda_on(&self.ctx, &host, &self.wave_dev)?;
        }"""
new = """        {
            let mut wh = self.wave_host.borrow_mut();
            wh[..samples].copy_from_slice(&waveform[..samples]);
            let clear_end = self.wave_dirty.get().max(samples).min(SAMPLES);
            if samples < clear_end {
                wh[samples..clear_end].fill(0.0);
            }
            if clear_end > 0 {
                let bytes = unsafe {
                    std::slice::from_raw_parts(wh.as_ptr() as *const u8, clear_end * 4)
                };
                let dst = apxinf_cuda_new::CudaBuffer::from_tensor(&self.wave_dev)
                    .map_err(Error::Cuda)?;
                dst.copy_from_host_on(bytes, self.ctx.stream())
                    .map_err(|e| Error::Other(format!("qwen3-asr waveform upload: {e}")))?;
            }
            self.wave_dirty.set(samples);
        }"""
assert old in mod, "mod: missing upload anchor"
mod = mod.replace(old, new, 1)

# 2c. Call prefill_fast using persistent HostMappedBuffer
# (NOTE: do NOT bypass ExecutionSession for /warmup_stage valid<=16 — executing
#  outside ExecutionSession causes uncached cudaMalloc/plan rebuilds and stalls
#  concurrent /transcribe_pcm calls in live E2E.)
old = """        let next = decoder.prefill(
            &self.ctx,
            &mut weights,
            &mut state_ref.caches,
            &mut state_ref.prefill_ws,
            &prompt,
            &encoded.projected,
            audio_offset,
            n_audio,
        )?;"""
new = """        let next = decoder.prefill_fast(
            &self.ctx,
            &mut weights,
            &mut state_ref.caches,
            &mut state_ref.prefill_ws,
            &state_ref.ws.readback_host,
            &prompt,
            &encoded.projected,
            audio_offset,
            n_audio,
        )?;"""
assert old in mod, "mod: missing prefill_fast call anchor"
mod = mod.replace(old, new, 1)

mod_path.write_text(mod, encoding="utf-8")
print("[asr_sota] patched model/mod.rs")
PY

diff -ruN "$BASE_BUILD/apxinf-unified/crates/apxinf-model/src/cuda_qwen3_asr/model" "$MODEL_DIR" > "$OUT/asr_sota.patch" || true
wc -l "$OUT/asr_sota.patch"

# Fast incremental build using warm $TIED_BUILD/target with backup-and-restore trap
BACKUP_DIR=$(mktemp -d /tmp/asr_tied_backup.XXXXXX)
cp -a "$TIED_MODEL_DIR/decoder.rs" "$BACKUP_DIR/decoder.rs"
cp -a "$TIED_MODEL_DIR/mod.rs" "$BACKUP_DIR/mod.rs"
if [[ -f "$TIED_BUILD/target/release/libapxinf_py.so" ]]; then
  cp -a "$TIED_BUILD/target/release/libapxinf_py.so" "$BACKUP_DIR/libapxinf_py.so"
fi
restore_tied() {
  cp "$BACKUP_DIR/decoder.rs" "$TIED_MODEL_DIR/decoder.rs" || true
  cp "$BACKUP_DIR/mod.rs" "$TIED_MODEL_DIR/mod.rs" || true
  touch "$TIED_MODEL_DIR/decoder.rs" "$TIED_MODEL_DIR/mod.rs" || true
  if [[ -f "$BACKUP_DIR/libapxinf_py.so" ]]; then
    cp -a "$BACKUP_DIR/libapxinf_py.so" "$TIED_BUILD/target/release/libapxinf_py.so" || true
  fi
  rm -rf "$BACKUP_DIR"
}
trap restore_tied EXIT

cp -a "$MODEL_DIR/decoder.rs" "$TIED_MODEL_DIR/decoder.rs"
cp -a "$MODEL_DIR/mod.rs" "$TIED_MODEL_DIR/mod.rs"

cd "$TIED_BUILD/apxinf-unified"
export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"
export CUDA_HOME=/usr/local/cuda CUDA_PATH=/usr/local/cuda
export APXINF_CUDA_ARCH=sm_87 APXINF_CUDA_ARCH_CUTLASS=sm_87
unset APXINF_CUDNN_ROOT APXINF_CUDNN_INCLUDE_DIR APXINF_KERNEL_BUILD_ID
export LD_LIBRARY_PATH="/usr/local/cuda/targets/aarch64-linux/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export MALLOC_MMAP_THRESHOLD_=131072 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_ARENA_MAX=2
export CARGO_HOME="$TIED_BUILD/cargo12"
export CARGO_TARGET_DIR="$TIED_BUILD/target"
export CARGO_NET_OFFLINE=true
export CARGO_BUILD_JOBS=2 APXINF_NVCC_PARALLELISM=2

echo "=== [asr_sota] cargo build start $(date -u) ==="
time cargo build --release --offline --locked -p apxinf-py --features cuda,extension-module,nx-asr-06b
SO="$TIED_BUILD/target/release/libapxinf_py.so"
test -s "$SO"
mkdir -p "$OUT/lib"
install -m 755 "$SO" "$OUT/lib/apxinf_py.so"
sha256sum "$OUT/lib/apxinf_py.so"
ls -lh "$OUT/lib/apxinf_py.so"
echo "=== [asr_sota] DONE $(date -u) ==="
