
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
            .allocate_output(Shape::new(vec![seq, TXT_HIDDEN]), super::weights::DTYPE)?;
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
            TXT_HIDDEN,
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
            .allocate_output(Shape::new(vec![l, TXT_HIDDEN]), super::weights::DTYPE)?;
        ops::gemm(&self.ctx, ops::GemmArgs::new(rows, &fc1_w, &mut mid))
            .map_err(|e| Error::Other(format!("text_projection fc1: {e}")))?;
        let mut act = self
            .ctx
            .allocate_output(Shape::new(vec![l, TXT_HIDDEN]), super::weights::DTYPE)?;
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
            let key = if group == 0 {
                "codec.embed.w".to_owned()
            } else {
                format!("predictor.embed.{}.w", group - 1)
            };
            let table = weights.host(&key)?;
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
