#!/usr/bin/env python3
"""Fixed-capacity prefill workspace (v2).

Every distinct prompt token count T currently allocates a full new set of GEMM
execution plans: `ExecutionKey` embeds `spec.m`, the raw `a` pointer and the raw
`output` pointer. Measured: +1366 MiB / +179 nvmap handles per new prompt length.

Fix: allocate the prefill workspace once for PREFILL_CAPACITY rows, then run
each request over the first T rows. Every layer builds its views from
`ws.tokens`, so a request only has to set `ws.tokens = T` for the traversal and
all GEMM/attention shapes become prompt-length independent.

Fixed block cost: ~10 MiB at 256 rows, vs 1366 MiB per distinct length.
"""
import sys

DEC = ("/home/wwxq/Projects/users/wangchaofan/apxinf-unified/crates/"
       "apxinf-model/src/qwen3_tts/decoder.rs")

PATCHES = [
    ("""pub(crate) struct PrefillWorkspace {
    /// Shape signature: embeds length T.
    pub(crate) tokens: usize,""",
     """pub(crate) struct PrefillWorkspace {
    /// Row capacity the buffers were allocated for (`PREFILL_CAPACITY`).
    /// Every GEMM/attention view is built from this, so the execution-plan
    /// key no longer depends on the prompt length.
    pub(crate) capacity: usize,
    /// Live prompt rows of the request currently being traversed. Lowered by
    /// the prefill entry, read by every layer.
    pub(crate) tokens: usize,"""),

    ("""impl PrefillWorkspace {
    pub fn alloc(ctx: &Context, tokens: usize) -> Result<Self> {
        let kv = TXT_KV_HEADS * TXT_HEAD_DIM;
        Ok(Self {
            tokens,""",
     """impl PrefillWorkspace {
    /// Allocate once for `capacity` rows; `tokens` starts at capacity and is
    /// lowered by the prefill entry for narrower requests.
    pub fn alloc(ctx: &Context, capacity: usize) -> Result<Self> {
        let kv = TXT_KV_HEADS * TXT_HEAD_DIM;
        let tokens = capacity;
        Ok(Self {
            capacity,
            tokens,"""),

    ("""    pub(crate) fn set_positions(&mut self, kv_offset: usize, tokens: usize) -> Result<()> {
        if tokens != self.tokens {
            return Err(Error::Other(format!(
                "prefill positions len {tokens} does not match workspace signature {}",
                self.tokens
            )));
        }""",
     """    pub(crate) fn set_positions(&mut self, kv_offset: usize, tokens: usize) -> Result<()> {
        if tokens > self.capacity {
            return Err(Error::Other(format!(
                "prefill positions len {tokens} exceeds workspace capacity {}",
                self.capacity
            )));
        }"""),

    ("""        // 形状签名（embeds 长度 T）不匹配 → drop 重建；稳态等长则零重建、
        // 地址不变。
        if prefill_ws.as_ref().map_or(true, |w| w.tokens != tokens) {
            *prefill_ws = Some(PrefillWorkspace::alloc(ctx, tokens)?);
        }
        let ws = prefill_ws.as_mut().expect("allocated above");""",
     """        // Allocate ONCE for the fixed capacity. Growing on demand made every
        // prompt length allocate its own buffers and -- because the GEMM
        // execution key embeds `m` and the raw buffer addresses -- its own set
        // of execution plans too (+1366 MiB per length, measured).
        if prefill_ws
            .as_ref()
            .map_or(true, |w| w.capacity < tokens.max(PREFILL_CAPACITY))
        {
            let capacity = PREFILL_CAPACITY.max(tokens);
            *prefill_ws = Some(PrefillWorkspace::alloc(ctx, capacity)?);
        }
        let ws = prefill_ws.as_mut().expect("allocated above");
        ws.tokens = tokens;"""),
]

text = open(DEC, encoding="utf-8").read()
if "PREFILL_CAPACITY" in text:
    print("already patched")
    sys.exit(0)

for old, new in PATCHES:
    if old not in text:
        print("ANCHOR NOT FOUND:\n" + old[:160], file=sys.stderr)
        sys.exit(1)
    text = text.replace(old, new, 1)

const_block = """
/// Row capacity of the prefill workspace. Fixed so every prompt length reuses
/// one set of buffers and one set of prepared execution plans. Must not exceed
/// `KV_CAPACITY` (the KV cache needs `tokens + 1` rows).
pub(crate) const PREFILL_CAPACITY: usize = 256;
"""
anchor = "use super::config::"
idx = text.find(anchor)
if idx < 0:
    print("config import not found", file=sys.stderr)
    sys.exit(1)
eol = text.find("\n", idx)
text = text[:eol + 1] + const_block + text[eol + 1:]

open(DEC, "w", encoding="utf-8").write(text)
print("patched decoder.rs")
