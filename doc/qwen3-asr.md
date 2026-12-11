# qwen3-asr

Qwen3-ASR 1.7B for automatic speech recognition, served under the `qwen3_asr`
registry name. This page is the user-facing half; the family-local notes
(module layout, geometry, knobs, tests) live in
[`crates/apxinf-model/src/cuda_qwen3_asr/README.md`](../crates/apxinf-model/src/cuda_qwen3_asr/README.md).

## What it does

One request is one canonical 30 s window:

```
16 kHz mono F32 waveform (<= 480000 samples)
  -> zero-pad to 480000, log-mel                       (BF16 [3000, 128])
  -> 30 chunks of 100 frames: conv stack (3 x k3/s2/p1)
  -> conv_out + sinusoidal positions + valid-position packing
  -> 24 windowed audio-tower layers (window 800 mel frames)
  -> projector 1024 -> 2048
  -> Qwen3 chat-template prompt + audio embeddings
  -> 28-layer decoder, greedy, CUDA Graph replay       (token ids)
  -> policy layer                                       (text)
```

The prompt is built by the runtime, not the caller: the chat template prefix,
`<|audio_start|>`, one `<|audio_pad|>` per audio embedding, `<|audio_end|>`,
and the `language {LANG}<asr_text>` suffix. A non-empty `prompt_token_ids` is
rejected.

## Python

```python
from apxinf import Qwen3AsrPolicy

policy = Qwen3AsrPolicy.from_pretrained("/models/Qwen3-ASR-1.7B-apxinf")
result = policy.transcribe(waveform, language="zh")   # 16 kHz mono float32, <= 30 s
result["text"]            # decoded string
result["token_ids"]       # generated ids
result["stopped_reason"]  # "eos" | "max_tokens" | "position_cap"
```

`waveform` is a 1-D `numpy.float32` array already at 16 kHz. Resampling and
channel downmix belong to the caller; shorter inputs are zero-padded by the
runtime, longer ones are rejected.

`language` is an ISO-639-1 code, the same spelling the Whisper family uses. The
qwen3-asr chat template spells the language out in words ("Chinese"); that
mapping is confined to `cuda_qwen3_asr::config::prompt_suffix` and is never a
public value.

`Qwen3AsrPolicy` requires `transformers` for the tokenizer. The native runtime
path does not: tokens come out of `apxinf_py.AsrRunner`, which depends on
neither `transformers` nor `torch`.

## Rust

```rust
use apxinf_model::cuda_qwen3_asr::Qwen3AsrModel;
use apxinf_model::asr_trait::{AsrRequest, AsrTrait};

let model = Qwen3AsrModel::load(&checkpoint_dir, 0, false)?;
let request = AsrRequest {
    waveform: &samples,
    language: Some("zh"),
    task: Some("transcribe"),
    prompt_token_ids: &[],            // the runtime builds the prompt
    max_new_tokens: 512,
};
let out = model.transcribe(&request)?;
```

## Supported profile

One geometry is compiled in (`cuda_qwen3_asr/config.rs`); the loader rejects
anything else:

| | |
|---|---|
| architecture | `qwen3_asr` (1.7B) |
| dtype | `bfloat16` |
| audio tower | 24 layers, width 1024, 16 heads × 64, FFN 4096 |
| text decoder | 28 layers, hidden 2048, 16 / 8 heads × 128, FFN 6144 |
| audio | 30 s, 16 kHz, hop 160, 128 mel bins, 3000 frames |
| KV capacity | 1024 positions |
| languages | `zh` |

## Limits

- 30 s per request; no internal chunking.
- No language auto-detection: `language` is required.
- One language profile (`zh`). Other languages have no validated prompt.
- `max_new_tokens` is clamped to the KV decode room; a non-EOS stop is then
  reported as `position_cap`.
- `APXINF_QWEN3ASR_GRAPH=1` (the default) has no eager fallback: a capture
  failure is a hard error. `APXINF_QWEN3ASR_GRAPH=0` selects the eager loop.

## Verification

The six parity tests (mel, position table, encoder stages, prompt, prefill,
end-to-end tokens) pass on orin1 (sm_87 / CUDA 13.2): 6/6 in 194 s, with the
first 48 greedy tokens agreeing with the HF reference.
