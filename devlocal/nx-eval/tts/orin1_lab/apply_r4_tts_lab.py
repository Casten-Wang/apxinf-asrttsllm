#!/usr/bin/env python3
"""Apply Round4 TTS quality lab patches to an apxinf-unified checkout.

Patches (all opt-in / default OFF except dynamic ref_codec_rows):
  1. gemv.cu: APXINF_TTS_BF16_PERSIST_KV4=1 (100% BF16 exact)
  2. int8_ckpt.rs: APXINF_TTS_PRED_W8A16=1 (5-layer-only per-output-row W8A16)
  3. weights.rs: quantize only predictor.layers.{0..4} 30 projections when PRED_W8A16=1
  4. code_predictor.rs: route I8 predictor layers through W8A16 fused QKV/SwiGLU
  5. frontend.rs: dynamic ref_codec_rows (1..=160) + optional in-turn continuation helpers
  6. model_runner/mod.rs: effective_window_schedule + actual ref_codec_rows log +
                          opt-in APXINF_QWEN3TTS_TURN_CONTINUE=1 / REQ_CONTINUE=0|1
"""
import sys
from pathlib import Path


def replace_once(path: Path, old: str, new: str, label: str) -> None:
    text = path.read_text()
    count = text.count(old)
    assert count == 1, f"{path}: [{label}] expected 1 match, found {count}"
    path.write_text(text.replace(old, new, 1))
    print(f"  patched {path.name}: {label}")


def patch_repo(repo: Path) -> None:
    # 1. gemv.cu (predictor_kv4.patch)
    gemv = repo / "crates/apxinf-cuda-new/native/kernels/custom/gemv.cu"
    if "APXINF_TTS_BF16_PERSIST_KV4" not in gemv.read_text():
        replace_once(
            gemv,
            """template <int VQ, int W, int U>
__global__ void bf16_gemv_qkv_kn_persistent_kernel(
    const __nv_bfloat16* __restrict__ wq, const __nv_bfloat16* __restrict__ wk,
    const __nv_bfloat16* __restrict__ wv,
    const __nv_bfloat16* __restrict__ activation,
    __nv_bfloat16* __restrict__ oq, __nv_bfloat16* __restrict__ ok,
    __nv_bfloat16* __restrict__ ov, int nq, int nk, int nv, int k,
    float alpha) {
  constexpr int VK = 2;""",
            """template <int VQ, int W, int U, int VK = 2>
__global__ void bf16_gemv_qkv_kn_persistent_kernel(
    const __nv_bfloat16* __restrict__ wq, const __nv_bfloat16* __restrict__ wk,
    const __nv_bfloat16* __restrict__ wv,
    const __nv_bfloat16* __restrict__ activation,
    __nv_bfloat16* __restrict__ oq, __nv_bfloat16* __restrict__ ok,
    __nv_bfloat16* __restrict__ ov, int nq, int nk, int nv, int k,
    float alpha) {""",
            "kv4 template param",
        )
        replace_once(
            gemv,
            """  static const int persist_grid_qkv =
      bf16_gemv_env("APXINF_TTS_BF16_GRID", 0);
  if (persist_grid_qkv > 0) {
    const int bq = nq / (32 * vq);""",
            """  static const int persist_grid_qkv =
      bf16_gemv_env("APXINF_TTS_BF16_GRID", 0);
  if (persist_grid_qkv > 0) {
    // Orin NX/AGX predictor: 16 Q + 8 K + 8 V tiles instead of 16 + 16 + 16.
    // W and U are unchanged, so each output keeps its original FP32 reduction.
    static const bool wide_kv = env_flag("APXINF_TTS_BF16_PERSIST_KV4");
    if (wide_kv && w == 32 && vq == 4 && k == 1024 && nq == 2048 &&
        nk == 1024 && nv == 1024) {
      const int tiles = (nq + nk + nv) / 128;
      const int blocks_kv4 = persist_grid_qkv < tiles ? persist_grid_qkv : tiles;
      bf16_gemv_qkv_kn_persistent_kernel<4, 32, 4, 4>
          <<<blocks_kv4, 1024, 0, stream>>>(
              wq16, wk16, wv16, a16, oq16, ok16, ov16, nq, nk, nv, k, alpha);
      return cudaGetLastError() == cudaSuccess ? 0 : -3;
    }
    const int bq = nq / (32 * vq);""",
            "kv4 dispatch",
        )
    else:
        print("  skipped gemv.cu: APXINF_TTS_BF16_PERSIST_KV4 already present")

    # 2. int8_ckpt.rs
    int8_ckpt = repo / "crates/apxinf-model/src/qwen3_tts/int8_ckpt.rs"
    if "pred_w8a16_enabled" not in int8_ckpt.read_text():
        replace_once(
            int8_ckpt,
            """struct Entry {
    q: Tensor,
    scale: Tensor,
    layout: ops::gemm::RepackedWeight,
    /// `[in, out]` of the stored payload; compared against the activation and
    /// the output so a stale or aliased pointer can never be mistaken for a hit.
    dims: [usize; 2],
}""",
            """struct Entry {
    q: Tensor,
    scale: Tensor,
    layout: ops::gemm::RepackedWeight,
    /// `[in, out]` of the stored payload; compared against the activation and
    /// the output so a stale or aliased pointer can never be mistaken for a hit.
    dims: [usize; 2],
    /// True for opt-in 5-layer predictor W8A16 projections: never quantize
    /// activations to INT8 and never fall back to W8A8.
    w8a16_only: bool,
}""",
            "Entry.w8a16_only",
        )
        replace_once(
            int8_ckpt,
            """/// Upload one INT8 projection and register it under its device address.
pub(crate) fn upload(
    ctx: &Context,
    key: &str,
    weight: &apxinf_loader::Int8Weight,
) -> Result<Tensor> {
    weight.validate(key).map_err(Error::Other)?;
    let dims = weight.q.shape().dims();
    let (in_dim, out_dim) = (dims[0], dims[1]);
    let (q, layout) = ops::gemm::RepackedWeight::upload_row_channel(ctx, &weight.q)
        .map_err(|error| Error::Other(format!("{key}: INT8 {in_dim}x{out_dim} upload: {error}")))?;
    let scale = transfers::to_cuda(&weight.scale, ctx.device_id())?;
    let address = address(&q)
        .ok_or_else(|| Error::Other(format!("{key}: uploaded INT8 weight is not on the device")))?;
    lock(registry()).insert(
        address,
        Entry {
            q: q.clone(),
            scale,
            layout,
            dims: [in_dim, out_dim],
        },
    );
    Ok(q)
}""",
            """/// Opt-in 5-layer-only W8A16 code predictor (`APXINF_TTS_PRED_W8A16=1`,
/// default OFF). Quantizes only the 30 linear weights in `predictor.layers.{0..4}`
/// with per-output-row FP32 scales and keeps activations in BF16->FP32. All 15
/// heads, `smtp`, embeddings, and norms remain 100% BF16. No 4-bit quantization.
pub(crate) fn pred_w8a16_enabled() -> bool {
    static ENABLED: OnceLock<bool> = OnceLock::new();
    *ENABLED.get_or_init(|| env_flag_opt("APXINF_TTS_PRED_W8A16").unwrap_or(false))
}

/// Quantize a host BF16 `[K, N]` matrix per output column `n` into `Int8Weight`
/// (`q: I8 [K, N]`, `scale: F32 [N]`). Uses symmetric `amax / 127.0` per output.
pub(crate) fn upload_pred_w8a16_bf16(
    ctx: &Context,
    key: &str,
    host_bf16: &Tensor,
) -> Result<Tensor> {
    let dims = host_bf16.shape().dims();
    if dims.len() != 2 || host_bf16.dtype() != DType::BF16 {
        return Err(Error::Other(format!(
            "{key}: pred W8A16 expects rank-2 BF16 [K, N], got {:?} {:?}",
            dims,
            host_bf16.dtype()
        )));
    }
    let (in_dim, out_dim) = (dims[0], dims[1]);
    if in_dim % 16 != 0 || in_dim > 12288 {
        return Err(Error::Other(format!(
            "{key}: pred W8A16 unsupported K={in_dim}"
        )));
    }
    let vals = host_bf16.as_bf16()?;
    let mut amax = vec![0.0f32; out_dim];
    for r in 0..in_dim {
        let row = &vals[r * out_dim..(r + 1) * out_dim];
        for c in 0..out_dim {
            let v = row[c].to_f32().abs();
            if v > amax[c] {
                amax[c] = v;
            }
        }
    }
    let scale: Vec<f32> = amax
        .iter()
        .map(|&a| if a > 0.0 { a / 127.0 } else { 1.0 })
        .collect();
    let inv_scale: Vec<f32> = scale.iter().map(|&s| 1.0 / s).collect();
    let mut q = vec![0i8; in_dim * out_dim];
    for r in 0..in_dim {
        let src = &vals[r * out_dim..(r + 1) * out_dim];
        let dst = &mut q[r * out_dim..(r + 1) * out_dim];
        for c in 0..out_dim {
            let scaled = (src[c].to_f32() * inv_scale[c]).round().clamp(-127.0, 127.0);
            dst[c] = scaled as i8;
        }
    }
    let weight = apxinf_loader::Int8Weight {
        q: Tensor::from_i8(Shape::new(vec![in_dim, out_dim]), &q)?,
        scale: Tensor::from_f32(Shape::new(vec![out_dim]), &scale)?,
    };
    upload_inner(ctx, key, &weight, true)
}

fn upload_inner(
    ctx: &Context,
    key: &str,
    weight: &apxinf_loader::Int8Weight,
    w8a16_only: bool,
) -> Result<Tensor> {
    weight.validate(key).map_err(Error::Other)?;
    let dims = weight.q.shape().dims();
    let (in_dim, out_dim) = (dims[0], dims[1]);
    let (q, layout) = ops::gemm::RepackedWeight::upload_row_channel(ctx, &weight.q)
        .map_err(|error| Error::Other(format!("{key}: INT8 {in_dim}x{out_dim} upload: {error}")))?;
    if w8a16_only && layout.physical_layout() != 1 {
        return Err(Error::Other(format!(
            "{key}: pred W8A16 requires NK layout (1), got {}",
            layout.physical_layout()
        )));
    }
    let scale = transfers::to_cuda(&weight.scale, ctx.device_id())?;
    let address = address(&q)
        .ok_or_else(|| Error::Other(format!("{key}: uploaded INT8 weight is not on the device")))?;
    lock(registry()).insert(
        address,
        Entry {
            q: q.clone(),
            scale,
            layout,
            dims: [in_dim, out_dim],
            w8a16_only,
        },
    );
    Ok(q)
}

/// Upload one INT8 projection and register it under its device address.
pub(crate) fn upload(
    ctx: &Context,
    key: &str,
    weight: &apxinf_loader::Int8Weight,
) -> Result<Tensor> {
    upload_inner(ctx, key, weight, false)
}""",
            "upload_pred_w8a16_bf16",
        )
        replace_once(
            int8_ckpt,
            """fn forward(
    ctx: &Context,
    entry: &Entry,
    a: &Tensor,
    out: &mut Tensor,
    rows: usize,
    in_dim: usize,
) -> Result<()> {
    if rows == 1""",
            """fn forward(
    ctx: &Context,
    entry: &Entry,
    a: &Tensor,
    out: &mut Tensor,
    rows: usize,
    in_dim: usize,
) -> Result<()> {
    if entry.w8a16_only {
        let out_dim = entry.dims[1];
        if rows == 1 {
            return ops::gemv_i8_w8a16(ctx, &entry.q, &entry.scale, a, out, 1.0);
        }
        for r in 0..rows {
            let a_row = super::decoder::view_rows(a, r, 1, in_dim)?;
            let o_row = super::decoder::view_rows(out, r, 1, out_dim)?;
            ops::gemv_i8_w8a16(ctx, &entry.q, &entry.scale, &a_row, &o_row, 1.0)?;
        }
        return Ok(());
    }
    if rows == 1""",
            "forward w8a16_only",
        )
        replace_once(
            int8_ckpt,
            """    if w8a16_gemv_enabled() && k % 16 == 0 && k <= 12288 {
        return Some(ops::gemv_i8_w8a16_qkv(""",
            """    if (eq.w8a16_only || ek.w8a16_only || ev.w8a16_only || w8a16_gemv_enabled())
        && k % 16 == 0
        && k <= 12288
    {
        return Some(ops::gemv_i8_w8a16_qkv(""",
            "gemv_qkv w8a16_only",
        )
        replace_once(
            int8_ckpt,
            """    if w8a16_gemv_enabled() && k % 16 == 0 && k <= 12288 {
        return Some(ops::gemv_i8_w8a16_swiglu(""",
            """    if (entry.w8a16_only || w8a16_gemv_enabled()) && k % 16 == 0 && k <= 12288 {
        return Some(ops::gemv_i8_w8a16_swiglu(""",
            "gemv_swiglu w8a16_only",
        )
        replace_once(
            int8_ckpt,
            """    let eq = registry.get(&key_q)?;
    let ek = registry.get(&key_k)?;
    let ev = registry.get(&key_v)?;
    let dims_a = a.shape().dims().to_vec();""",
            """    let eq = registry.get(&key_q)?;
    let ek = registry.get(&key_k)?;
    let ev = registry.get(&key_v)?;
    if eq.w8a16_only || ek.w8a16_only || ev.w8a16_only {
        return None;
    }
    let dims_a = a.shape().dims().to_vec();""",
            "gemm_qkv w8a16_only guard",
        )
        replace_once(
            int8_ckpt,
            """    let entry = registry.get_mut(&key)?;
    if entry.layout.physical_layout() != 1 {""",
            """    let entry = registry.get_mut(&key)?;
    if entry.w8a16_only || entry.layout.physical_layout() != 1 {""",
            "gemm_swiglu_down w8a16_only guard",
        )
    else:
        print("  skipped int8_ckpt.rs: pred_w8a16_enabled already present")

    # 3. weights.rs
    weights = repo / "crates/apxinf-model/src/qwen3_tts/weights.rs"
    if "is_pred_layer_proj" not in weights.read_text():
        replace_once(
            weights,
            """        let host = self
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
        let device = transfers::to_cuda_on(ctx, &host)?;""",
            """        let host = self
            .host
            .remove(key)
            .ok_or_else(|| Error::Other(format!("missing qwen3-tts weight {key}")))?;
        if host.dtype() != DTYPE {
            return Err(Error::Other(format!(
                "weight {key} has dtype {}, expected {DTYPE}",
                host.dtype()
            )));
        }
        if super::int8_ckpt::pred_w8a16_enabled() && is_pred_layer_proj(key) {
            let t_upload = Instant::now();
            let device = super::int8_ckpt::upload_pred_w8a16_bf16(ctx, key, &host)?;
            self.upload_elapsed += t_upload.elapsed();
            self.uploaded += 1;
            self.device.insert(key.to_owned(), device.clone());
            return Ok(device);
        }
        let t_upload = Instant::now();
        let device = transfers::to_cuda_on(ctx, &host)?;""",
            "pred w8a16 on upload",
        )
        text = weights.read_text()
        helper = """
/// True only for the 30 linear projections in `predictor.layers.{0..4}`:
/// q/k/v/o + gate_up/down. Excludes all 15 heads, `smtp`, embeddings, and norms.
fn is_pred_layer_proj(key: &str) -> bool {
    key.starts_with("predictor.layers.")
        && (key.ends_with(".self_attn.q.w")
            || key.ends_with(".self_attn.k.w")
            || key.ends_with(".self_attn.v.w")
            || key.ends_with(".self_attn.o.w")
            || key.ends_with(".mlp.gate_up.w")
            || key.ends_with(".mlp.down.w"))
}
"""
        weights.write_text(text + helper)
        print("  patched weights.rs: is_pred_layer_proj")
    else:
        print("  skipped weights.rs: is_pred_layer_proj already present")

    # 4. code_predictor.rs
    cp = repo / "crates/apxinf-model/src/qwen3_tts/code_predictor.rs"
    if "super::int8_ckpt::gemv_qkv" not in cp.read_text():
        replace_once(
            cp,
            "let (q_flat, k_flat) = if switches.qk_pack && tokens == 1 {",
            "let (q_flat, k_flat) = if switches.qk_pack && !super::int8_ckpt::pred_w8a16_enabled() && tokens == 1 {",
            "disable qk_pack when pred_w8a16 enabled",
        )
        replace_once(
            cp,
            """            let mut fused = false;
            if bf16_qkv_fuse_enabled()
                && tokens == 1
                && super::tiled::find(&qw).is_none()
            {""",
            """            let mut fused = false;
            if tokens == 1 && qw.dtype() == DType::I8 {
                if let Some(res) =
                    super::int8_ckpt::gemv_qkv(ctx, &normed, &qw, &kw, &vw, &q, &k, &v)
                {
                    res.map_err(|error| {
                        Error::Other(format!("predictor layer {layer} w8a16 qkv gemv: {error}"))
                    })?;
                    fused = true;
                }
            }
            if !fused
                && bf16_qkv_fuse_enabled()
                && tokens == 1
                && super::tiled::find(&qw).is_none()
            {""",
            "predictor w8a16 qkv",
        )
        replace_once(
            cp,
            """        let mut fused_swiglu = false;
        if bf16_swiglu_fuse_enabled()
            && tokens == 1
            && super::tiled::find(&guw).is_none()
        {""",
            """        let mut fused_swiglu = false;
        if tokens == 1 && guw.dtype() == DType::I8 {
            if let Some(res) = super::int8_ckpt::gemv_swiglu(ctx, &guw, &normed2, &inner) {
                res.map_err(|error| {
                    Error::Other(format!("predictor layer {layer} w8a16 swiglu gemv: {error}"))
                })?;
                fused_swiglu = true;
            }
        }
        if !fused_swiglu
            && bf16_swiglu_fuse_enabled()
            && tokens == 1
            && super::tiled::find(&guw).is_none()
        {""",
            "predictor w8a16 swiglu",
        )
    else:
        print("  skipped code_predictor.rs: gemv_qkv already present")

    # 5. frontend.rs
    fe = repo / "crates/apxinf-model/src/cuda_qwen3_tts/frontend.rs"
    if "prompt_ids_with_cont" not in fe.read_text():
        replace_once(
            fe,
            """        if raw.is_empty() || raw.len() % 4 != 0 {
            return Err(Error::Other(
                "voice pack ref_ids.i32 is not whole i32".into(),
            ));
        }""",
            """        if raw.len() % 4 != 0 {
            return Err(Error::Other(
                "voice pack ref_ids.i32 is not whole i32".into(),
            ));
        }""",
            "allow empty ref_ids for x_vector_only",
        )
        replace_once(
            fe,
            """        let ref_codec = Self::read_bits(&path.join("ref_codec.bf16"), 67)?;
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
        })""",
            """        let ref_codec_path = path.join("ref_codec.bf16");
        let ref_codec_bytes = std::fs::metadata(&ref_codec_path)
            .map_err(|e| Error::Other(format!("voice pack {}: {e}", ref_codec_path.display())))?
            .len() as usize;
        let row_bytes = TXT_HIDDEN * 2;
        if ref_codec_bytes % row_bytes != 0 {
            return Err(Error::Other(format!(
                "voice pack {}: {ref_codec_bytes} bytes is not a multiple of row size {row_bytes}",
                ref_codec_path.display()
            )));
        }
        let ref_codec_rows = ref_codec_bytes / row_bytes;
        if !(0..=160).contains(&ref_codec_rows) {
            return Err(Error::Other(format!(
                "voice pack {}: {ref_codec_rows} ref_codec frames outside 0..=160",
                ref_codec_path.display()
            )));
        }
        let ref_codec = if ref_codec_rows == 0 {
            Vec::new()
        } else {
            Self::read_bits(&ref_codec_path, ref_codec_rows)?
        };
        Ok(Self {
            path: path.to_path_buf(),
            prefix: Self::read_bits(&path.join("prefix.bf16"), 9)?,
            prefix_rows: 9,
            codec_pad: codec_pad.to_vec(),
            codec_bos: codec_bos.to_vec(),
            tts_pad: Self::read_bits(&path.join("tts_pad.bf16"), 1)?,
            tts_eos: Self::read_bits(&path.join("tts_eos.bf16"), 1)?,
            ref_codec,
            ref_codec_rows,
            ref_ids,
        })""",
            "dynamic ref_codec_rows (0..=160, supports x_vector_only)",
        )
        replace_once(
            fe,
            """    /// `[T, TXT_HIDDEN]` prompt matrix, row-major `f32`.
    fn assemble(&self, text_rows: &[f32], text_len: usize) -> Vec<f32> {
        let rows = self.prefix_rows + text_len + 1 + self.ref_codec_rows + 1;""",
            """    /// `[T, TXT_HIDDEN]` prompt matrix, row-major `f32`.
    fn assemble(&self, text_rows: &[f32], text_len: usize, cont_codec: &[f32]) -> Vec<f32> {
        let cont_rows = cont_codec.len() / TXT_HIDDEN;
        let rows = self.prefix_rows + text_len + 1 + self.ref_codec_rows + cont_rows + 1;""",
            "assemble cont signature",
        )
        replace_once(
            fe,
            """        for row in 0..self.ref_codec_rows {
            let base = row * TXT_HIDDEN;
            for slot in 0..TXT_HIDDEN {
                out.push(self.ref_codec[base + slot] + self.tts_pad[slot]);
            }
        }
        debug_assert_eq!(out.len(), rows * TXT_HIDDEN);""",
            """        for row in 0..self.ref_codec_rows {
            let base = row * TXT_HIDDEN;
            for slot in 0..TXT_HIDDEN {
                out.push(self.ref_codec[base + slot] + self.tts_pad[slot]);
            }
        }
        for row in 0..cont_rows {
            let base = row * TXT_HIDDEN;
            for slot in 0..TXT_HIDDEN {
                out.push(cont_codec[base + slot] + self.tts_pad[slot]);
            }
        }
        debug_assert_eq!(out.len(), rows * TXT_HIDDEN);""",
            "assemble cont append",
        )
        replace_once(
            fe,
            """    pub fn voice_pack(&self) -> &Path {
        &self.voice.path
    }""",
            """    pub fn voice_pack(&self) -> &Path {
        &self.voice.path
    }

    pub fn ref_codec_rows(&self) -> usize {
        self.voice.ref_codec_rows
    }

    pub fn ref_ids_len(&self) -> usize {
        self.voice.ref_ids.len()
    }

    pub fn prefix_rows(&self) -> usize {
        self.voice.prefix_rows
    }""",
            "Frontend metadata getters",
        )
        replace_once(
            fe,
            """    pub fn prompt_ids(&self, body: &[i32]) -> Vec<i32> {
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
    }""",
            """    pub fn prompt_ids(&self, body: &[i32]) -> Vec<i32> {
        let mut ids = self.voice.ref_ids.clone();
        ids.extend_from_slice(body);
        ids
    }

    /// Reference ids ++ previous clause body ids ++ current clause body ids.
    pub fn prompt_ids_with_cont(&self, body: &[i32], cont_body: &[i32]) -> Vec<i32> {
        let mut ids = self.voice.ref_ids.clone();
        ids.extend_from_slice(cont_body);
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
        let matrix = self.voice.assemble(projected, text_len, &[]);
        (matrix.len() / TXT_HIDDEN, matrix)
    }

    /// `[rows, TXT_HIDDEN]` host `f32` prompt matrix with optional continuation
    /// codec frames appended after `ref_codec` (each `+ tts_pad`).
    pub fn prefill_matrix_with_cont(
        &self,
        projected: &[f32],
        text_len: usize,
        cont_codec: &[f32],
    ) -> (usize, Vec<f32>) {
        let matrix = self.voice.assemble(projected, text_len, cont_codec);
        (matrix.len() / TXT_HIDDEN, matrix)
    }""",
            "Frontend cont helpers",
        )
    else:
        print("  skipped frontend.rs: already patched")

    # 6. model_runner/mod.rs
    mr = repo / "crates/apxinf-model/src/cuda_qwen3_tts/model_runner/mod.rs"
    if "turn_continue_enabled" not in mr.read_text():
        replace_once(
            mr,
            """fn timing_enabled() -> bool {
    std::env::var_os("APXINF_QWEN3TTS_TIMING").is_some()
}""",
            """/// Per-request emit-window schedule override (`APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE`).
/// Set to `"default"` or empty to force the legacy doubling schedule.
fn effective_window_schedule() -> Vec<usize> {
    if let Ok(spec) = std::env::var("APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE") {
        let trimmed = spec.trim();
        if trimmed.is_empty() || trimmed.eq_ignore_ascii_case("default") {
            return Vec::new();
        }
        let cap = max_emit_window();
        return trimmed
            .split(',')
            .filter_map(|part| part.trim().parse::<usize>().ok())
            .filter(|frames| *frames > 0)
            .map(|frames| frames.min(cap))
            .collect();
    }
    window_schedule().to_vec()
}

/// Opt-in in-turn cross-clause acoustic continuation (`APXINF_QWEN3TTS_TURN_CONTINUE=1`,
/// default OFF). Controlled per request via `APXINF_QWEN3TTS_REQ_CONTINUE=0|1`.
fn turn_continue_enabled() -> bool {
    static ENABLED: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ENABLED.get_or_init(|| {
        std::env::var("APXINF_QWEN3TTS_TURN_CONTINUE")
            .map(|v| {
                let t = v.trim().to_ascii_lowercase();
                !matches!(t.as_str(), "" | "0" | "false" | "off" | "no")
            })
            .unwrap_or(false)
    })
}

fn req_continue_enabled() -> bool {
    std::env::var("APXINF_QWEN3TTS_REQ_CONTINUE")
        .map(|v| {
            let t = v.trim().to_ascii_lowercase();
            !matches!(t.as_str(), "" | "0" | "false" | "off" | "no")
        })
        .unwrap_or(false)
}

const MAX_CONT_PREFILL_ROWS: usize = 176;

fn timing_enabled() -> bool {
    std::env::var_os("APXINF_QWEN3TTS_TIMING").is_some()
}""",
            "env helpers",
        )
        replace_once(
            mr,
            """pub struct Qwen3TtsTts {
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
    }""",
            """pub struct Qwen3TtsTts {
    model: Qwen3TtsModel,
    decoder: Code2WavDecoder,
    frontend: Frontend,
    config: Config,
    /// Cached anchor clause `(body_ids, unpadded_codec_embeds)` for in-turn continuation.
    turn_anchor: Option<(Vec<i32>, Vec<f32>)>,
}

impl Qwen3TtsTts {
    pub fn load_with_autotune(directory: &Path, device_id: usize, autotune: bool) -> Result<Self> {
        let config = Config::load(directory)?;
        let model = Qwen3TtsModel::load(directory, device_id, autotune)?;
        let decoder = Code2WavDecoder::load(directory, device_id, autotune)?;
        let frontend = Frontend::load(directory)?;
        eprintln!(
            "[qwen3-tts] voice pack: {} ({} reference frames, {} ref_ids)",
            frontend.voice_pack().display(),
            frontend.ref_codec_rows(),
            frontend.ref_ids_len()
        );
        Ok(Self {
            model,
            decoder,
            frontend,
            config,
            turn_anchor: None,
        })
    }""",
            "struct turn_anchor + log",
        )
        replace_once(
            mr,
            """        let ids = self.frontend.prompt_ids(&body);
        let (text_len, projected) = self.model.project_text_tokens(&ids)?;
        let (prompt_rows, matrix) = self.frontend.prefill_matrix(&projected, text_len);""",
            """        let cont_on = turn_continue_enabled();
        let req_cont = cont_on && req_continue_enabled();
        let use_cont = if cont_on && !req_cont {
            self.turn_anchor = None;
            None
        } else if req_cont {
            self.turn_anchor.as_ref().and_then(|(cb, cc)| {
                let hidden = crate::qwen3_tts::config::TXT_HIDDEN;
                let fixed = self.frontend.prefix_rows()
                    + self.frontend.ref_ids_len()
                    + cb.len()
                    + body.len()
                    + 2
                    + self.frontend.ref_codec_rows();
                let avail = MAX_CONT_PREFILL_ROWS.saturating_sub(fixed);
                let cc_frames = cc.len() / hidden;
                if cc_frames >= 4 && cc_frames <= avail {
                    Some((cb.as_slice(), cc.as_slice()))
                } else {
                    None
                }
            })
        } else {
            None
        };
        let (ids, cont_codec): (Vec<i32>, &[f32]) = match use_cont {
            Some((cb, cc)) => (self.frontend.prompt_ids_with_cont(&body, cb), cc),
            None => (self.frontend.prompt_ids(&body), &[]),
        };
        let (text_len, projected) = self.model.project_text_tokens(&ids)?;
        let (prompt_rows, matrix) =
            self.frontend
                .prefill_matrix_with_cont(&projected, text_len, cont_codec);""",
            "generate continuation prefill",
        )
        mr_text = mr.read_text()
        if "let window_plan = window_schedule();" in mr_text:
            replace_once(
                mr,
                "        let window_plan = window_schedule();",
                """        let window_plan = effective_window_schedule();
        let mut schedule_idx = 0usize;
        let mut emit_window = window_plan
            .first()
            .copied()
            .unwrap_or_else(|| stream_frames().min(max_emit_window()));
        let mut anchor_codec: Vec<f32> = Vec::new();
        let record_anchor = cont_on;""",
                "window_plan (NX) + record_anchor init",
            )
            # Remove duplicate emit_window initialization right after window_plan if present
            t2 = mr.read_text()
            dup = """        let mut emit_window = window_plan
            .first()
            .copied()
            .unwrap_or_else(|| stream_frames().min(max_emit_window()));
        let mut anchor_codec: Vec<f32> = Vec::new();
        let record_anchor = cont_on && !req_cont;
        let mut schedule_idx = 0usize;
        let mut emit_window = window_plan
            .first()
            .copied()
            .unwrap_or_else(|| stream_frames().min(max_emit_window()));"""
            if dup in t2:
                mr.write_text(t2.replace(dup, """        let mut schedule_idx = 0usize;
        let mut emit_window = window_plan
            .first()
            .copied()
            .unwrap_or_else(|| stream_frames().min(max_emit_window()));
        let mut anchor_codec: Vec<f32> = Vec::new();
        let record_anchor = cont_on;""", 1))
        else:
            replace_once(
                mr,
                """        let mut emit_window = stream_frames().min(max_emit_window());""",
                """        let window_plan = effective_window_schedule();
        let mut schedule_idx = 0usize;
        let mut emit_window = window_plan
            .first()
            .copied()
            .unwrap_or_else(|| stream_frames().min(max_emit_window()));
        let mut anchor_codec: Vec<f32> = Vec::new();
        let record_anchor = cont_on;""",
                "window_plan + record_anchor init",
            )
            replace_once(
                mr,
                """                let cap = max_emit_window();
                emit_window = if std::env::var_os("APXINF_QWEN3TTS_FIXED_WINDOW").is_some() {
                    emit_window
                } else if emit_window < 32 {
                    (emit_window * 2).min(32).min(cap)
                } else {
                    (emit_window * 2).min(cap)
                };""",
                """                let cap = max_emit_window();
                emit_window = if !window_plan.is_empty() {
                    schedule_idx = (schedule_idx + 1).min(window_plan.len() - 1);
                    window_plan[schedule_idx]
                } else if std::env::var_os("APXINF_QWEN3TTS_FIXED_WINDOW").is_some() {
                    emit_window
                } else if emit_window < 32 {
                    (emit_window * 2).min(32).min(cap)
                } else {
                    (emit_window * 2).min(cap)
                };""",
                "window_plan advance",
            )
        replace_once(
            mr,
            """            let t_embed = Instant::now();
            let mut sum = self.model.frame_embedding_sum(&frame)?;
            for (value, pad) in sum.iter_mut().zip(pad.iter()) {
                *value += pad;
            }""",
            """            let t_embed = Instant::now();
            let mut sum = self.model.frame_embedding_sum(&frame)?;
            if record_anchor {
                anchor_codec.extend_from_slice(&sum);
            }
            for (value, pad) in sum.iter_mut().zip(pad.iter()) {
                *value += pad;
            }""",
            "record anchor codec embed sum",
        )
        replace_once(
            mr,
            """        if frames == 0 {
            return Err(Error::Other("Qwen3-TTS produced no codec frames".into()));
        }""",
            """        if frames == 0 {
            return Err(Error::Other("Qwen3-TTS produced no codec frames".into()));
        }
        if record_anchor && frames >= 4 && frames < limit && !anchor_codec.is_empty() {
            let projected_next = self.frontend.prefix_rows()
                + self.frontend.ref_ids_len()
                + body.len()
                + 2
                + self.frontend.ref_codec_rows()
                + frames
                + 28;
            if projected_next <= MAX_CONT_PREFILL_ROWS
                || (self.turn_anchor.is_none() && frames <= 48)
            {
                self.turn_anchor = Some((body.clone(), anchor_codec));
            }
        }""",
            "commit turn_anchor",
        )
    else:
        print("  skipped model_runner/mod.rs: already patched")


if __name__ == "__main__":
    patch_repo(Path(sys.argv[1]))
