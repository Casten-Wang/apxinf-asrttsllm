# Whisper

Whisper large-v3-turbo for automatic speech recognition, served under the
`whisper` registry name. This page is the user-facing half; the family-local
notes (module layout, kernel geometry, knobs, tests) live in
[`crates/apxinf-model/src/cuda_whisper/README.md`](../crates/apxinf-model/src/cuda_whisper/README.md).

## What it does

One request is one canonical 30 s window:

```
16 kHz mono F32 waveform (<= 480000 samples)
  -> reflect-pad, STFT, mel filterbank, log-mel            (F16 [1, 3000, 128])
  -> conv stem + 32 encoder layers                        (F16 [1, 1500, 1280])
  -> 4 decoder layers, greedy, forced prefix              (token ids)
  -> policy layer                                          (text)
```

The decoder prefix is built by the runtime from the language and task, not by
the caller: `<|startoftranscript|><|lang|><|task|><|notimestamps|>`.

## Python

```python
from apxinf import WhisperPolicy

policy = WhisperPolicy.from_pretrained("/models/whisper-large-v3-turbo-apxinf")
result = policy.transcribe(waveform, language="zh")   # 16 kHz mono float32, <= 30 s
result["text"]            # decoded string
result["token_ids"]       # generated ids, prefix excluded, EOS included
result["stopped_reason"]  # "eos" | "max_tokens" | "position_cap"
```

`waveform` is a 1-D `numpy.float32` array already at 16 kHz. Resampling and
channel downmix belong to the caller; shorter inputs are zero-padded by the
runtime, longer ones are rejected.

`language` is an ISO-639-1 code (`"zh"`, `"en"`, …). It is resolved through the
checkpoint's own `lang_to_id` table, so the same spelling works for every
family that serves ASR — the qwen3-asr chat template's spelled-out form
("Chinese") is an internal detail of that family, never a public value.

`WhisperPolicy` requires `transformers` for the tokenizer. The native runtime
path does not: tokens come out of `apxinf_py.AsrRunner`, which depends on
neither `transformers` nor `torch`.

## Rust

```rust
use apxinf_model::cuda_whisper::WhisperModel;
use apxinf_model::asr_trait::{AsrRequest, AsrTrait};

let model = WhisperModel::load(&checkpoint_dir, 0, false, None)?;
let request = AsrRequest {
    waveform: &samples,
    language: Some("zh"),
    task: Some("transcribe"),
    prompt_token_ids: &[],           // the runtime builds the prefix
    max_new_tokens: 444,
};
let out = model.transcribe(&request)?;
```

## Supported profile

One geometry is compiled in, and the loader rejects anything else with a message
naming the field and both values:

| | |
|---|---|
| architecture | `whisper-large-v3-turbo` |
| dtype | `float16` |
| encoder / decoder | 32 / 4 layers, width 1280, 20 heads × 64 |
| encoder frames | 1500 |
| decoder positions | 448 |
| audio | 30 s, 16 kHz, n_fft 400, hop 160, 128 mel bins |

## Limits

- 30 s per request; no internal chunking.
- No language auto-detection.
- No timestamps (`<|notimestamps|>` profile only).
- Only the `zh` / transcribe path is validated against a frozen oracle, though
  the language table resolves all 100 entries.
- `APXINF_WHISPER_GRAPH=1` (the default) has no eager fallback: a capture
  failure is a hard error.

## Verification

The five parity tests (frontend, encoder, decoder, generation, end-to-end) are
token-exact against a frozen HF oracle on both sm_110 (thor1) and sm_87 (orin1):
72/72 generated tokens, EOS at 50257. All 26 runtime knobs, set to their
non-default values, reproduce the same 72 tokens on both boards.
