# nx-robustness-edge — env-gated default-OFF edge/protocol robustness fixes

Patch: `gateway_edge_robustness.patch` (applies on top of pipeline E:
`asr_worker_raw_pcm` + `gateway_session_orchestrator` + `gateway_spec_turn` +
`gateway_llm_hold` + `gateway_clause_split` + combined
`gateway_text_endpoint`/`gateway_tts_punct`).

Default behavior is unchanged unless the named env var is explicitly enabled.

| Env var | Default | Scope | Effect |
|---|---|---|---|
| `EDGE_PCM_ALIGN=1` | OFF/0 | `gateway/session_orchestrator.py` | Carries a trailing odd byte (`_pcm_byte_tail`) across arbitrary/truncated WS binary PCM chunks so `np.frombuffer(..., int16)` never raises `ValueError: buffer size must be a multiple of element size`. A `reset` control clears the byte tail. Even-length chunk behavior is byte-identical when OFF. |
| `EDGE_WS_GUARD=1` | OFF/0 | `gateway/app.py`, `gateway/session_orchestrator.py` | Guard WS message handling: ignore valid JSON that is not an object (e.g. `[]`, `"s"`, `null`, `42`, `true`) instead of crashing `handle_control`; ignore non-string `text` in `text_turn`; catch per-message exceptions in `handle_pcm_chunk` / `handle_control` and log `[gw] edge_ws_guard ...` while keeping the server and connection alive. |
| `EDGE_MAX_BUFFER_SECONDS=<sec>` | 0 (OFF) | `gateway/session_orchestrator.py` | Caps TOTAL buffered utterance time (speech + silences/pauses + pre-roll), not only `_speech_frames`. When total frames reach the cap, finalizes with `trigger="edge_max_buffer"` (avoids feeding >30 s audio to Qwen3-ASR when pauses hide total duration). Suggested `28`. |

## Notes / residual risks

- `EDGE_PCM_ALIGN` buffers only a single trailing odd byte. If a client ends a
  stream with an odd total byte count and then continues with a new utterance
  without sending `{"type":"reset"}`, byte pairing is shifted by one byte; the
  `reset` control clears the tail explicitly.
- `EDGE_MAX_BUFFER_SECONDS` finalizes a still-continuing >cap utterance; the
  remaining live speech can be treated as a new/barge-in turn by VAD. It prevents
  unbounded buffering / ASR request-length failures, not semantically merging a
  >30 s single utterance.
- Oversized WS frames > uvicorn/websockets `max_size` (16 MiB default) are
  rejected/closed at the protocol library layer (close 1009); these patches do
  not alter the library limit.
- `audio_analysis.py` compares roundtrip ASR against its `expected_text` item
  field. The original run's `edge_driver.py` populated that field with the
  input transcript reference, so the raw `audio_analysis.json` `asr_cer` /
  `asr_exact_norm` fields are invalid for response-audio roundtrip and retained
  only for audit. `edge_driver.py` is fixed to use `rec.llm_text`, and the
  corrected per-row metrics (`asr_cer_vs_llm`, `asr_exact_norm_vs_llm`,
  `asr_error`) are in `results/analysis/audio_corrected.json` and the manifest;
  the report (§6.1) uses only the corrected values.

## Reproduce inputs

`edge_gen.py` deterministically synthesizes the 28 edge WAVs (macOS
`say -v Tingting` + `afconvert`, seeded numpy noise/bursts). Test driver/probe
scripts used on the isolated NX stack are copied under `scripts/`
(`edge_probe.py`, `edge_matrix.py`, `protocol_tests.py`, `soak.py`,
`audio_analysis.py`, `edge_driver.py`, `verify_cleanup.py`, plus analysis
helpers `analyze_results.py`, `gen_tables.py`, `build_manifest.py`,
`pcm_to_wav.py`); full results and failure analysis are in
`docs/REPORT-2026-1218-NX-edge-protocol-soak.md` and
`docs/assets/edge_protocol_manifest.json`.

---

## Follow-up bounded fixes (2026-12-18 addendum)

Patch `gateway_edge_followup.patch` applies on top of pipeline **E +
`gateway_edge_robustness.patch`** (`app_G` → `app_H`, only
`gateway/session_orchestrator.py`). All new behavior is env-gated and default
OFF; default E/G behavior is unchanged.

| Env var | Default | Scope | Effect |
|---|---|---|---|
| `EDGE_NOISE_GUARD=1` | OFF/0 | `gateway/session_orchestrator.py` | On speech-finalize (and provisional ASR launch), computes median spectral flatness / ZCR over active 32 ms frames (RMS ≥ -50 dBFS; ≥3 active frames). Drops steady broadband noise-like turns when `flatness >= 0.25 and zcr >= 0.20`, logging `[gw] edge_noise_guard drop speech=... flat=... zcr=... active=... trigger=...`; skips provisional ASR and leaves any active turn untouched. Fixes `e02_noise_3s` false `嗯。` ASR + full LLM/TTS response. |
| `EDGE_TTS_PREBUFFER_MS=<ms>` | 0 (OFF) | `gateway/session_orchestrator.py` | Buffers initial turn/clause-0 PCM until `ms` of audio exists before the first send. Trades TTFA for playback lead against clause/startup gaps. Default OFF; see tradeoffs below — not a safe default. |
| `VAD_TEXT_QUESTION_FRAMES=30` | 12 (existing knob) | `gateway/session_orchestrator.py` | Opt-in only. Raises question-ending silence threshold from 12 to 30 frames (16 ms/frame) so a ~420 ms pause after a question mark (`e09_two_q_pause400`) is not cut. All 7 focused question rows passed; `asr_final`/`ttfb_text_ms` moves to ~460–492 ms after last speech (delta +128..+228 ms across the 7 rows; e09 +226.7 ms), while observed first-audio TTFA delta across the 7 rows was -44.5..+120.3 ms (e09 +120.3 ms) because speculative TTS overlaps the wait in the spec-turn stack. |

### Follow-up verification summary (isolated NX, ports 18400–18404)

- **`e02_noise_3s`**: baseline E fails (ASR `嗯。`, LLM/TTS reply 131,520 B PCM,
  `text_neutral(sil=48)`); `app_H + EDGE_NOISE_GUARD=1` passes with no turn/ASR/
  LLM/PCM (`edge_noise_guard drop speech=0.30s flat=0.566 zcr=0.500 active=18
  trigger=text_no_asr(sil=12)`). Other 9 focused rows unchanged gate-pass with
  identical ASR/LLM/PCM; TTFA delta -2.3..+85.1 ms (median +6.9 ms).
- **`e09_two_q_pause400`**: baseline E fails (cut after first question, only
  second question answered, CER 0.5, 2 ASR finals, barge_in 1). With
  `VAD_TEXT_QUESTION_FRAMES=30`, `app_H` produces one ASR final with both
  questions (`text_question(sil=30)`), CER 0.0, gate pass; all 7 focused rows
  pass. TTFA delta across 7 rows: min -44.5, p50 -5.1, max +120.3 ms
  (`e09` +120.3 ms); `ttfb_text_ms`/`asr_final` rises to 459.8–492.1 ms after
  last speech (delta +127.7..+227.9 ms; e09 +226.7 ms).
- **Soak replay strict 14/36**: 22 failures split into 12 TTS-retry-related rows
  and 10 non-retry streaming/clause-startup rows (4× e08/e08b intra-clause
  underrun, 2× e09 boundary+startup, 4× e10/e10b LLM-hold clause gap).
  `EDGE_TTS_PREBUFFER_MS=500` on 7 representative rows gave replay-strict 3/7
  vs baseline 0/7 (fixed `e08`, `e10`; `e09` replay-passes but gate still fails
  text-cut), but did not fix retry rows (`e07_rapid_4`, `e12`, `e13b`, `e14`)
  and cost TTFA mean +319.8 ms / median +297.0 ms / max +870.8 ms (e10's
  460 ms lead clause `< 500 ms` forced the buffer to wait for clause 1). Keep
  default OFF; retry gaps need TTS retry-side work (separate scope) and a full
  36-turn soak was not rerun with prebuffer.
- **`e11` 35.81 s readback HTTP 400**: `chunked_readback.py` split the 24 kHz PCM
  at the quietest 100 ms windows near 18 s (0–19.85 s, 19.85–35.81 s), resampled
  to 16 kHz and POSTed each chunk to isolated ASR `/transcribe_pcm` — both
  chunks returned HTTP 200 for both `edge_E/e11_code_switch.pcm` and
  `soak/soak_t30_e11_code_switch.pcm`. Raw CER vs `llm_text` is 0.7943
  (`exact_norm=false`) for both because the formula-heavy reply is verbalized
  in Chinese numerals/symbols (`1024` → `一千零二十四`, etc.) and the source
  `llm_text` itself contains a `U+FFFD` replacement character (`10�`); readback
  text is coherent, but raw CER is not a meaningful quality score here. No MOS
  claimed.

### Follow-up scripts / repro / cleanup

- Scripts added under `scripts/`: `followup_matrix.py`, `chunked_readback.py`,
  `followup_driver.py`, `followup_cleanup.py`, `analyze_followup.py`.
- Driver must run under the harness venv Python
  (`/home/wwxq/Projects/users/wangchaofan/apxinf-voice/.venv/bin/python`);
  `/usr/bin/python3` lacks `soundfile` and fails ASR startup (first attempt
  failed cleanly after 33 s). Run inside `nx_locked.sh` after staging `app_E`,
  `app_H` under the state root; driver owns `/tmp/nx_edge2_20261218` and
  `/home/wwxq/apxopt/results/nx_system/final_v2/edge_20261218b`, ports
  18400–18404 only. Cleanup via `followup_cleanup.py --delete` inside
  `nx_locked.sh`, after copying `results_export.tgz`.
- Full additive results, hashes, tradeoffs and cleanup evidence: report
  addendum `docs/REPORT-2026-1218-NX-edge-protocol-soak.md` and
  `docs/assets/edge_protocol_manifest.json` (`followup_20261218`).
