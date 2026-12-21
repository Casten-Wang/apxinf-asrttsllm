#!/usr/bin/env python3
"""Fixed-capacity prefill workspace.

Problem (measured on orin1, 2026-12-14):
  Every distinct prompt token count T allocates a whole new set of GEMM
  execution plans, because `ExecutionKey` embeds `spec.m`, the raw `a` pointer
  and the raw `output` pointer.  Measured cost: +1366 MiB and +179 nvmap
  handles per new prompt length, and the TTS cache trim only bounds how many
  lengths are retained, it does not remove the per-length cost.

Fix:
  Allocate the prefill workspace once for `PREFILL_CAPACITY` rows and run each
  request over the first T rows.  Every layer already derives its tensor views
  from `ws.tokens`, so a request only has to set `ws.tokens = T` for the
  duration of the traversal.  All GEMM/attention shapes, and therefore all
  execution-plan keys, become independent of the prompt length.

  `hidden` is a double buffer indexed by `cur`; it is written by layer 0 and by
  later residual adds.  Rows >= T are never read because every operator is
  built from the T-row views, so leaving stale data above T is harmless.

Cost of the fixed block: 78 MiB at 1024 rows (bf16), versus 1366 MiB per
distinct prompt length today.
"""
import re
import sys

DEC = "/home/wwxq/Projects/users/wangchaofan/apxinf-unified/crates/apxinf-model/src/qwen3_tts/decoder.rs"

text = open(DEC, encoding="utf-8").read()
if "PREFILL_CAPACITY" in text:
    print("already patched")
    sys.exit(0)

# 1. document capacity on the struct and keep `tokens` as the live row count.
old_struct = """pub(crate) struct PrefillWorkspace {
    /// Shape signature: embeds length T.
    pub(crate) tokens: usize,"""
new_struct = """pub(crate) struct PrefillWorkspace {
    /// Row capacity the buffers were allocated for (fixed; see
    /// `PREFILL_CAPACITY`). All GEMM/attention views use this so the
    /// execution-plan key is independent of the prompt length.
    pub(crate) capacity: usize,
    /// Live prompt rows for the request currently being traversed. Written by
    /// the prefill entry, read by every layer.
    pub(crate) tokens: usize,"""
rep(old_struct, new_struct)

# 2. alloc(): take a capacity and allocate every buffer at that capacity.
old_alloc = """impl PrefillWorkspace {
    pub fn alloc(ctx: &Context, tokens: usize) -> Result<Self> {
        let kv = TXT_KV_HEADS * TXT_HEAD_DIM;
        Ok(Self {
            tokens,"""
new_alloc = """impl PrefillWorkspace {
    /// Allocate once for `capacity` rows. `tokens` starts equal to `capacity`
    /// and is lowered by the prefill entry for narrower requests.
    pub fn alloc(ctx: &Context, capacity: usize) -> Result<Self> {
        let kv = TXT_KV_HEADS * TXT_HEAD_DIM;
        let tokens = capacity;
        Ok(Self {
            capacity,
            tokens,"""
rep(old_alloc, new_alloc)

# 3. set_positions() must accept the live row count, not the capacity.
old_pos = """    pub(crate) fn set_positions(&mut self, kv_offset: usize, tokens: usize) -> Result<()> {
        if tokens != self.tokens {
            return Err(Error::Other(format!(
                "prefill positions len {tokens} does not match workspace signature {}",
                self.tokens
            )));
        }"""
new_pos = """    pub(crate) fn set_positions(&mut self, kv_offset: usize, tokens: usize) -> Result<()> {
        if tokens > self.capacity {
            return Err(Error::Other(format!(
                "prefill positions len {tokens} exceeds workspace capacity {}",
                self.capacity
            )));
        }"""
rep(old_pos, new_pos)

# 4. prefill(): allocate to capacity once; set the live row count per request.
old_entry = """        // 形状签名（embeds 长度 T）不匹配 → drop 重建；稳态等长则零重建、
        // 地址不变。
        if prefill_ws.as_ref().map_or(true, |w| w.tokens != tokens) {
            *prefill_ws = Some(PrefillWorkspace::alloc(ctx, tokens)?);
        }
        let ws = prefill_ws.as_mut().expect("allocated above");"""
new_entry = """        // Allocate ONCE for the fixed capacity. Growing rows on demand made
        // every prompt length allocate its own buffers and, because the GEMM
        // execution key embeds `m` and the raw buffer addresses, its own set of
        // execution plans as well (+1366 MiB per length, measured).
        if prefill_ws.as_ref().map_or(true, |w| w.capacity < tokens) {
            let capacity = PREFILL_CAPACITY.max(tokens);
            *prefill_ws = Some(PrefillWorkspace::alloc(ctx, capacity)?);
        }
        let ws = prefill_ws.as_mut().expect("allocated above");
        ws.tokens = tokens;"""
rep(old_entry, new_entry)

open(DEC, "w", encoding="utf-8").write(text)
print("patched decoder.rs")
