# qwen3-asr (1.7B)

Qwen3-ASR 1.7B, ported into ApxInf as a native-BF16 CUDA runtime serving the
`qwen3_asr` registry name. Input is a 16 kHz mono waveform of at most 30 s;
output is decoder token ids plus a stop reason. Text decoding belongs to the
Python policy layer (`Qwen3AsrPolicy`).

Like Whisper, this family is **one verified profile, not a general
implementation**: every dimension in [`config.rs`](config.rs) is compiled into
the kernels and the loader rejects a checkpoint that disagrees with it.
`prompt_suffix` is the only place where the public ISO-639-1 code (`"zh"`)
becomes the chat template's spelled-out literal (`"Chinese"`).

## Registered names

| | |
|---|---|
| registry name | `qwen3_asr` (and the `apxinf` policy `qwen3_asr`) |
| torch family | `Qwen3AsrForConditionalGeneration` |
| loader | `cuda_qwen3_asr::load::load` |
| model | `cuda_qwen3_asr::Qwen3AsrModel` |

## Checkpoint

`Qwen3-ASR-1.7B`, converted to `<rev>-apxinf` (single `weights.safetensors` +
`manifest.json`). Every tensor is BF16 except `frontend.mel_filter` (F32).

| | |
|---|---|
| audio | 16 kHz mono, 480000 samples (30 s), hop 160, 128 mel bins, 3000 frames |
| audio tower | 24 layers, width 1024, 16 heads × 64, FFN 4096, chunked conv (480 ch, 3 × k3/s2/p1) |
| attention window | 800 raw mel frames (8 × 100-frame chunks) per inference window |
| projector | 1024 → 2048 (linear + GELU + linear) |
| text decoder | 28 layers, hidden 2048, 16 heads / 8 KV heads × 128, FFN 6144, RMSNorm 1e-6, RoPE θ=1e6 |
| vocabulary | 151936 |
| special tokens | `<\|audio_pad\|>` 151676, `<\|audio_start\|>` 151669, `<\|audio_end\|>` 151670, EOS `{151645, 151643}` |
| KV capacity | 1024 positions |
| default generation bound | 512 |

## Module layout

| file | role |
|---|---|
| `config.rs` | the fixed geometry, frame/chunk arithmetic, the prompt template, and the language → template-literal map |
| `frontend.rs` | waveform → log-mel BF16 `[3000, 128]`, uploaded into one persistent buffer so the conv execution cache recurs |
| `encoder.rs` | chunked conv stack, conv_out, sinusoidal positions, valid-position packing, 24 windowed layers, ln_post, projector |
| `decoder.rs` | 28-layer Qwen3 decoder: KV caches, prefill workspace, fixed-address step workspace |
| `decode_step.rs` | the per-step body shared by the eager loop and the captured graph |
| `model_runner/decode.rs` | graph capture/replay and the eager loop |
| `model_runner/mod.rs` | `AsrTrait` implementation and request validation |
| `weights.rs` | lazy BF16 upload from the single-shard safetensors |
| `tests.rs` | six `#[ignore]`d HF-parity tests |

## Execution paths

| path | selector | shape |
|---|---|---|
| graph decode (default) | — | one captured decode step replayed per token; token id and position read from device memory |
| eager decode | `APXINF_QWEN3ASR_GRAPH=0` | the same step body, launched directly |

Frontend + audio tower + prefill always run under the model's relaxed
`ExecutionSession`, keyed by the valid frame count: every stage buffer shape
derives from it, so a repeated key replays prepared executions instead of
re-preparing native plans. Graph capture runs afterwards in its own
`PreparedPhase` because nested sessions are rejected.

All uploads go through `transfers::to_cuda_on`; a legacy-default-stream
`cudaMemcpy` is not ordered against the non-blocking stream the kernels launch
on, so it must not appear on any path a launch follows.

## Knobs

| variable | effect |
|---|---|
| `APXINF_QWEN3ASR_GRAPH=0` | eager decode instead of graph replay |
| `APXINF_QWEN3ASR_TIMING=1` | per-stage timings on stderr |
| `APXINF_QWEN3ASR_DUMP_LOGITS=<path>` | dump each step's host logits |
| `APXINF_QWEN3ASR_DUMP_HIDDEN=<path>` | dump each step's final normalized hidden |

## Tests

Six `#[ignore]`d tests, driven by `APXINF_QWEN3ASR_FIXTURES` (npy references)
and `APXINF_QWEN3ASR_CHECKPOINT` (converted checkpoint):

| test | reference |
|---|---|
| `qwen3_asr_mel_matches_hf` | HF log-mel |
| `qwen3_asr_pos_emb_readback` | sinusoidal position table |
| `qwen3_asr_encoder_stages_match_hf` | per-stage audio-tower activations |
| `qwen3_asr_prompt_matches_hf` | the rendered chat-template prompt ids |
| `qwen3_asr_decoder_prefill_match_hf` | prefill logits |
| `qwen3_asr_e2e_tokens_match_hf` | greedy token prefix vs HF |

Measured on orin1 (sm_87 / CUDA 13.2): 6/6 passed in 194 s, with the first 48
greedy tokens agreeing with the HF reference.

## Known limits

- The 30 s window is fixed: shorter waveforms are zero-padded on the host,
  longer ones are rejected. Resampling and channel downmix are the caller's.
- `max_new_tokens` is clamped to the KV decode room; a non-EOS stop is then
  reported as `AsrStopReason::PositionCap`.
- One language profile (`"zh"`). The template literal for it lives only in
  `config::prompt_suffix`.
- `prompt_token_ids` must be empty: v1 does not splice a user text prefix.
