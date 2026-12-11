# Whisper (large-v3-turbo)

OpenAI Whisper large-v3-turbo, ported into ApxInf as a native-F16 CUDA runtime
serving the `whisper` registry name. Input is a 16 kHz mono waveform of at most
30 s; output is decoder token ids plus a stop reason. Text decoding belongs to
the Python policy layer (`WhisperPolicy`).

This family is **one verified profile, not a general Whisper implementation**.
Every dimension below is compiled into the kernels; the loader rejects a
checkpoint whose `config.json` disagrees with them, naming the field and both
values. Adding a profile means adding a shape header and selecting it at build
time — never editing a literal inside a kernel.

## Registered names

| | |
|---|---|
| registry name | `whisper` (and the `apxinf` policy `whisper`) |
| torch family | `WhisperForConditionalGeneration` |
| loader | `cuda_whisper::load::load_with_cuda_new` |
| model | `cuda_whisper::WhisperModel` |

## Checkpoint

`openai/whisper-large-v3-turbo`, converted to `<rev>-apxinf` (three
`{encoder,decoder,frontend}.safetensors` shards + `config.json` + `manifest.json`).

| | |
|---|---|
| encoder | 32 layers, width 1280, 20 heads × 64, FFN 5120, GELU |
| decoder | 4 layers, width 1280, 20 heads × 64, FFN 5120 |
| encoder frames | 1500 (after the stride-2 conv2) |
| decoder positions | 448 (`max_target_positions`, also the greedy cap) |
| audio | 16 kHz mono, 480000 samples (30 s), n_fft 400, hop 160, 128 mel bins, 3000 frames |
| vocabulary | 51866 |
| control tokens | SOT 50258, `<\|zh\|>` 50260, `<\|transcribe\|>` 50360, `<\|notimestamps\|>` 50364, EOS 50257 |
| dtype | float16 weights, float16 activations (F32 frontend/GEMM intermediates) |

`config.json` is validated at load (`config::WhisperConfig::validate`): the 14
dimensions above, `scale_embedding=false`, `activation_function=gelu`,
`sampling_rate=16000`, the three control-token ids, and every entry of
`suppress_tokens` / `begin_suppress_tokens` against the vocabulary. The masks
used by the decode loop are read from the checkpoint, not compiled in.

## Module layout

| file | role |
|---|---|
| `shape.rs` | the one Rust copy of the kernel geometry, plus the `verify()` check against the linked native library |
| `config.rs` | checkpoint config parse + load-time validation + language/task token lookup |
| `frontend.rs` | reflect-pad → STFT (F32 GEMM) → mel filterbank (F32 GEMM) → log-mel (F16) |
| `encoder.rs` | conv stem, 32 pre-norm transformer layers, final LayerNorm |
| `decoder.rs` | 4-layer decoder step: self-attention cache append, cross-attention over encoder memory, MLP |
| `generation.rs` | forced prefix, suppress masks, greedy loop, session-less and session paths |
| `decode_graph.rs` | graph capture: per-step, block and CUDA-13 WHILE variants |
| `model.rs` | `AsrTrait` implementation, scratch/workspace/session ownership |
| `weights.rs` | the three-shard safetensors loader |
| `test_fixtures.rs` | one fixtures-root resolver for all five parity tests |

## Kernel geometry and its two definitions

`native/include/apxinf_cuda/whisper_shape.h` is the single C++ definition;
`shape.rs` mirrors it and `apxinf_whisper_geometry()` reports what the linked
library was actually built with. `shape::verify()` compares the two at model load
and fails with both tables on a mismatch. The control block shared by
`decode_advance.cu`, `argmax_advance_kernel` and the Rust host mapping is one
struct (`apxinf_whisper_decode_ctrl_t`) with a `static_assert` on its size and
alignment, so raising `max_target_positions` cannot grow the host mapping past
the device struct.

## Execution paths

| path | selector | shape |
|---|---|---|
| eager, session | default | one `ExecutionSession` per transcription; per-stage workspaces reused |
| graph, per step | `APXINF_WHISPER_GRAPH=1` (default) | one captured step replayed per token |
| graph, WHILE | `APXINF_WHISPER_DECODE_WHILE=1` (default) | CUDA 13 conditional node; the body audits to zero memcpy nodes |
| graph, block | `APXINF_WHISPER_UNROLL=N` with `DECODE_WHILE=0` | `N` steps per replay |
| session-less | `APXINF_WHISPER_SESSION=0` | every buffer allocated per call; the rollback path |

All uploads are issued on the context's non-blocking stream
(`transfers::to_cuda_on` / `copy_from_host_async`). A legacy-default-stream
`cudaMemcpy` is not ordered against that stream, so it must not appear on any
path a launch follows.

## Knobs

26 runtime environment variables, all with a working default:

```
APXINF_WHISPER_SESSION      1|0   use the relaxed session (0 = session-less path)
APXINF_WHISPER_GRAPH        1|0   capture the decode step (0 = eager loop)
APXINF_WHISPER_DECODE_WHILE 1|0   capture as a CUDA 13 WHILE body
APXINF_WHISPER_UNROLL       N     steps per replay; requires DECODE_WHILE=0
APXINF_WHISPER_WS           1|0   per-stage workspaces
APXINF_WHISPER_SESSION_STATS 1    print operator-cache counters and the selected profile
APXINF_WHISPER_PACKED_ATTN, DECODE_ATTN, DECODE_ATTN_LAYOUT
APXINF_WHISPER_GEMV, GEMV_DECODE, GEMV_SPLIT, GEMV_SPLIT2, GEMV_WIDE, GEMV_WIDE_T
APXINF_WHISPER_FUSE_QKV, EMBED, EMBED_LN, DECODER_LN, GELU, ADDLN, BOUNDARY_LN, CQ_SCALE, SPLIT_APPEND, ARGADV
APXINF_WHISPER_LN_VEC, PACK_F16
```

`APXINF_WHISPER_UNROLL > 1` requires `APXINF_WHISPER_DECODE_WHILE=0`; the
combination is rejected at runtime with a message naming both variables.

Verified: all 26 knobs set to their non-default value on thor1 (sm_110) and orin1
(sm_87) reproduce the oracle tail token-exactly (72/72). Test-only knobs
(`APXINF_WHISPER_FIXTURES`, `APXINF_WHISPER_CHECKPOINT`) are not part of that set.

## Tests

Five `#[ignore]`d parity tests, all resolving through one fixtures root
(`APXINF_WHISPER_FIXTURES`, plus `APXINF_WHISPER_CHECKPOINT`):

| test | reference |
|---|---|
| `frontend_matches_gpu_oracle` | `frontend/mel_oracle_gpu.npy` vs a `torch.stft` GPU oracle |
| `encoder_matches_gpu_oracle` | `encoder/enc_layer_in0.npy`, `enc_layer_outs.npy`, `enc_final.npy` |
| `decoder_matches_gpu_oracle` | `decoder/dec_*.npy` per-layer teacher-forced parity |
| `generation_tokens_match_oracle` | `decoder/greedy_tokens.json` |
| `model_transcribe_e2e_matches_oracle` | raw 30 s waveform → 72 generated tokens, token-exact, EOS |

The fixtures root must contain `frontend/`, `encoder/` and `decoder/`
subdirectories (or be one of them, for a single-stage run).

L3 operator coverage lives in `crates/apxinf-cuda-new/src/ops/tests/l3_behavior.rs`
(grid-stride tail, reflect-range overflow, `hd128_decode`, geometry agreement).

## Known limits

- One language profile is wired into the forced prefix (`zh` + transcribe). The
  checkpoint table has 100 languages and `AsrContract::languages` advertises all
  of them; `transcribe` resolves any of them, but only the `zh`/transcribe pair
  is validated against an oracle.
- No language auto-detection: `AsrRequest::language` is required.
- Timestamps are off (`<|notimestamps|>`); timestamp decoding is not implemented.
- 30 s maximum per request, no internal chunking. Longer audio must be split by
  the caller.
- Runtime `APXINF_WHISPER_GRAPH=1` has no eager fallback on capture failure: a
  shape the graph cannot capture is a hard error, not a silent slow path.
