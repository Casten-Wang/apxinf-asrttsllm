# nx-robustness-tts — env-gated default-OFF TTS stream robustness fixes

Scope: bounded fix pass for TTS streaming defects found in suite3 multi-turn/audio-quality testing on NX (isolated stack, ports 18400–18409; production untouched):

1. **Whole-clause silent emission / blind spot** (`s2 E t14`): without canonical punctuation dedup, E produced `。`-duplicated candidate text (`第四步是检查作业。。`, `。！`, `。，。`, `。。，。`), every candidate failed speech onset, and the legacy final attempt fell through to a `max_lead_ms` silence padding that yielded silent PCM as valid audio; a tail abort then emitted 1360 ms of silence and a non-zero `audio_ms` clause record. Because clause `audio_ms` still summed to total PCM duration, `clause_audio_mismatch_ms` was `0.0` and the probe reported no strict failure while readback CER was `0.5` (second sentence missing).
2. **Internal gaps and duplicate spoken prefix** (`s1 F t09/t14`): the legacy path streamed every silent chunk immediately as padding and tail-aborted at 600 ms; a `speech_then_silence` retry then re-emitted the already-spoken text (duplicate `小明，小明` in readback) while retaining 600/630 ms silent gaps; no-onset retries on later clauses added long arrival gaps/underrun; `t14` had a 360 ms boundary gap.
3. **Spec-turn path metadata blind spot** (found during job4b verification): `gateway_spec_turn.patch` has its own `_spec_tts_loop` + `emit_clause_done` that originally called `_tts_stream_clause(clause, epoch, clause_idx)` without `meta` and emitted only 7-tuple `clause_done` events. Consequently, for spec-live turns, robust telemetry (`failed`/`speech_ms`/`attempts`/`tail_cut`) never reached the probe (`clause_speech_mismatch_ms` was `None`) and a fully failed clause would raise `RuntimeError("tts stream produced no audio")` in the spec loop. `gateway_tts_robustness.patch` now bridges the spec loop (passes `meta`, allows `first_ms is None` when failed, emits 8-tuple `clause_done` with metadata, increments `tts_failed_clauses`/`tts_tail_cuts_clauses`).

## Files

| File | Lines | sha256 | Purpose |
|---|---:|---|---|
| `gateway_tts_robustness.patch` | 550 | `a34ab9ee7be2fcb97fd76273cb7264f9e461f09de0243f0bb5d847adcf79c8f9` | Gateway-side robust TTS clause streamer, spec-loop metadata bridge, failure/gap telemetry. Applies on top of the suite3 E/F stack (`app_base` + `gateway_session_orchestrator.patch`, `gateway_spec_turn.patch`, `gateway_llm_hold.patch`, `gateway_clause_split.patch`, `gateway_text_endpoint.patch`, and for F `gateway_tts_punct.patch`); patches `gateway/session_orchestrator.py`. |
| `nx_system_probe_speech_metrics.patch` | 155 | `0f996e7691a6b4ce79f461138a5e707f95b5989dc05c39cc6a2f65405a6b9896` | Probe additions: PCM 5 ms RMS active/silence stats per turn, clause `failed`/`tail_cut`/`speech_ms`/`attempts` preservation, `clauses_failed`, `clauses_speech_low`, `clause_speech_mismatch_ms`, strict failures for failed/low-speech clauses, speech mismatch >120 ms, and whole-PCM all-silent turns. Patches `nx_system_probe.py`. |

Both patches are **env-gated and default OFF**; when the gates are unset (or `TTS_ROBUST_STREAM != "1"`), the gateway takes the exact legacy code path. The probe always records the new PCM activity fields for observability, but robust clause metadata is only present when the gateway robust path is enabled.

## Gateway env gates (`gateway_tts_robustness.patch`)

| Env var | Default | Effect when enabled |
|---|---|---|
| `TTS_ROBUST_STREAM` | `0` (OFF) | Master switch; when `1`, `_tts_stream_clause` dispatches to the robust implementation (both normal and spec-turn loops). |
| `TTS_ROBUST_GAP_CAP_MS` | `180` | Maximum held silent padding flushed on internal pauses / stream end. |
| `TTS_ROBUST_STALL_MS` | `1200` | Effective trailing-silence stall bound = `max(TTS_TAIL_ABORT_MS (600), this)`; after speech has started and this much consecutive silence occurs, abort/drop the held tail (no retry after speech). |
| Existing `TTS_RETRY_ABORT_MS` | `900` | Pre-speech no-onset abort time per attempt. |
| Existing `TTS_TAIL_ABORT_MS` | `600` | Legacy tail-abort floor, combined with `TTS_ROBUST_STALL_MS`. |
| Existing `TTS_TRIM_THRESHOLD` / `TTS_TRIM_PREROLL_MS` | `0.010` / `30` | 5 ms RMS activity threshold and speech preroll kept by robust trimming. |

Behavior when `TTS_ROBUST_STREAM=1`:

- Builds canonical candidates first: markdown/newline cleanup, strips list `-` after punctuation, collapses spaces, removes duplicate terminal punctuation, adds a single terminal `。` while preserving `？`; then bounded fallback variants (`！`, `，。`, `。，。`, plain no-punct, legacy candidates).
- Uses 5 ms RMS window activity detection: never yields all-silent audio as valid speech; retries a no-onset clause until candidates are exhausted; on failure logs `[gw-tts] FAILED clause=... attempts=... text=... (no_speech_onset)` and reports the clause with `failed=true`, `speech_ms=0`, `audio_ms=0`, without raising into the turn loop.
- Holds trailing/internal silence in a capped buffer (`<= TTS_ROBUST_GAP_CAP_MS`, default 180 ms) instead of streaming unbounded silence; flushes capped silence when speech resumes.
- Once any speech has been emitted for an attempt, it never retries that clause (avoids duplicate spoken prefixes); a stalled trailing tail is dropped and tagged `tail_cut=true` / logged `[gw-tts] tail-cut`.
- Adds `failed`, `speech_ms`, `attempts`, `tail_cut` (and `error` on failure) to `tts_clause` JSON and increments `tts_failed_clauses` / `tts_tail_cuts_clauses` metrics.
- Spec-turn bridge: the speculative TTS loop passes metadata into `_tts_stream_clause`, permits a failed clause with no PCM first chunk, emits 8-tuple `clause_done` events carrying the metadata, and the adopt/live emitter forwards it to probe `tts_clause` records.

## Probe env/gate behavior (`nx_system_probe_speech_metrics.patch`)

- Probe records new PCM activity fields (`pcm_active_ms`, `pcm_silence_ms`, `pcm_max_silence_ms`, `pcm_trailing_silence_ms`, `pcm_silence_ratio`) computed with 5 ms RMS > 0.010.
- Copies `failed`, `speech_ms`, `attempts`, `tail_cut` from `tts_clause` records into per-turn rows when present.
- Computes `clauses_failed`, `clauses_tail_cut`, `clauses_speech_low`, `clause_speech_mismatch_ms`; strict failures now include `failed_clauses`, `low_speech_clauses`, `|clause_speech_mismatch_ms| > 120 ms`, and all-silent PCM (`pcm_audio_ms > 300 and pcm_active_ms < 50`).
- Legacy cells (robust OFF) do not emit clause `speech_ms`, so per-clause speech mismatch is only computed in robust cells; whole-PCM all-silent detection still applies. In job4b legacy pre-fix `s2 E t14` still had `strict_failures=[]` (active 1335 ms > 50), while the robust path detects missing/failed clauses directly. This limitation is reported honestly in the addendum report.

## Verification

See `docs/REPORT-2026-1218-NX-tts-robustness-fix.md` and `MANIFEST.json` for NX pre/post measurements, run IDs, residual risks, and cleanup evidence. Primary pre/post runs:

- `20261218T050815Z_mt_robust_s2r2` / `20261218T050815Z_mt_robust_s1r2` (job4b; full 14-turn same-WS runs, pre vs robust; behavioral pre/post fixed issue 1 and 2; spec-live turns lacked robust metadata because of the spec-loop gap discovered here)
- `20261218T060538Z_mt_robust_meta_s2` / `20261218T060538Z_mt_robust_meta_s1` (job5; completed 2026-12-18T06:49:46Z; same 14-turn same-WS A/E and A/F runs on NX with the updated spec-bridge patch: robust_E 44/44 and robust_F 72/72 measured clauses report metadata, 12/12 rows `clause_speech_mismatch_ms=0.0`, `clauses_failed=0`, `clauses_tail_cut=0`, `clauses_speech_low=0`, probe/cell `strict_failures=[]`, `errors=[]`; readback 56/56 ok; cleanup verified `active_marker absent`, all isolated ports free; metrics artifact `docs/assets/nx_tts_robustness_fix_metrics_job5.json`). Runner rc=1 in both runs is only the pre-existing replay gate failure shared with baseline; job5 outer exit=1 propagates that runner rc. No production ports/dirs/processes touched.
