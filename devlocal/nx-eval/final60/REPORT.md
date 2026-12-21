# final60 — user-perceived first-sound latency: evidence + narrow candidate

Work dir: `/Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval`
Scope: offline reads of `final46/latency/rows.json`, `runs/cycle32-*`, `runs/joint54-turns`,
`runs/hold33F32`, gateway/worker code. No NX connection, no edits to existing apps/configs/
reports/runs.

## 1. Stage budget (B = before, F32 = final32; ms)

From `final46/latency/rows.json` (turns n=24/arm, common n=25/arm; p50 / p95 in ms):

| Stage | Metric | turns B | turns F32 | common B | common F32 | Compressible / verdict |
|---|---|---:|---:|---:|---:|---|
| Total user onset | `onset` | 892.9 / 2357.0 | 956.7 / 1711.8 | 907.4 / 2136.7 | 933.4 / 1845.1 | Not gateway TTFA; dominated by ASR+L+T. |
| Input tail | `tail` (last active 10 ms window end -> input end) | 30 / 40 | 30 / 40 | 30 / 90 | 30 / 90 | 20–110 ms; mostly real trailing audio; not safely skippable. |
| Endpoint print lag | `lag` | 11.8 / 19.6 | 12.0 / 20.1 | 13.6 / 21.9 | 15.8 / 28.2 | ~6–32 ms, already small. |
| ASR completion | `A` (ASR total) | 289.5 / 400.4 | 296.8 / 402.4 | 327.4 / 672.8 | 343.0 / 669.8 | ~200–420 ms P50 on turns; questions poll provisional ASR then finish immediately (`asr_wait` p50 0.8–1.6 ms). Request/neutral thresholds are pause-guard bound. |
| Spec launch -> clause ready | `L` | 198.1 / 239.3 | 193.9 / 227.1 | 113.8 / 166.4 | 124.2 / 195.5 | Starts after provisional ASR (~32 ms silence). LLM `ttft` p50 53–56 ms (turns F32 56.5 / p95 144.5), rest is first-clause decode/split. Only ~16 ms from VAD launch tuning; `CLAUSE_FIRST_MAX_CHARS=6` already tuned. |
| Clause ready -> endpoint | `R` | 186.2 / 230.1 | 182.1 / 219.8 | -127.1 / 152.5 | 1.6 / 182.6 | On turns first clause is usually ready AFTER endpoint because ASR is still finishing. |
| TTS first chunk | `T` | 144.0 / 1290.9 (max 2431.6) | 161.2 / 900.1 (max 1220.0) | 144.5 / 1289.0 | 144.2 / 583.4 (max 1466.4) | Bimodal: fast ~142–162 ms vs delayed/retry 300–1466 ms. |
| Worker first packet | `worker_first` | 141.8 / 142.7 | 140.7 / 146.4 | 142.1 / 154.8 | 141.1 / 145.5 | ~140–146 ms model/native-kernel floor; fixed cost. |
| Gateway TTS overhead | `T - worker_first` | 1.9 / 1174.5 | 18.2 / 783.2 (max 1103.3) | 1.9 / 1172.2 | 2.1 / 465.6 (max 1349.3) | p50 ~2–18 ms; tail is onset confirmation / leading-silence packets / retries. |
| Edge prebuffer | `prebuf` (EDGE_TTS_PREBUFFER_MS=150) | n/a | 0.1 / 159.8 | n/a | 0.0 / 160.3 | Removing known to increase stalls (final55); keep. |
| Gateway residual | `gateway_residual` | 0.5 / 96.4 | 0.6 / 160.6 | 0.5 / 210.2 | 0.6 / 163.3 | Mostly prebuffer; otherwise sub-ms. |
| First-clause retries | `attempts > 1` | 2/24 | 5/24 | 2/25 | 3/25 | Observed retries were all `(no speech onset)`: worker `stop=no-onset chunks=3 total≈459–465 ms`, all received PCM <0.010 RMS; each retry adds ~460 ms. |

## 2. Four requested checks

### (1) Input tail / endpoint wait and ASR finalization
- `VAD_SPEC_ASR_FRAMES=2` -> provisional ASR starts at 32 ms silence; reducing to 1 frame saves
  at most 16 ms and risks VAD dropout / extra speculative churn.
- `VAD_TEXT_ENDPOINT=1` thresholds: question 12 frames (192 ms), request 40 (640 ms),
  neutral 46 (736 ms), open 80 (1280 ms).
- Questions (18/24 turns): endpoint is ASR-completion-bound, not threshold-bound. ASR p50
  ~290–297 ms (common 327–343 ms), so the 192 ms threshold has already elapsed when
  provisional ASR returns; `asr_wait` after endpoint is ~0.8–1.6 ms.
- Request/neutral thresholds barely clear designed pauses: `p04_long_pause600` has a 624 ms
  pause vs 640 ms threshold; `p01_qf09_pause660` has a 672 ms pause vs 736 ms threshold.
  Lowering them splits real turns. Do not change.
- Prefix reuse (`ASR_EARLY_PREFIX`, `ASR_LONG_TURN`) only activates at >=28 s buffered speech;
  no benefit for short turns (`w_30s` common F32 cached prefix 830 ms + suffix 1098 ms).
  No safe short-turn incremental ASR/prefix reuse without a streaming-partial ASR redesign.

### (2) Speculative first-clause launch
- `spec_lead` is only ~5.5–17.4 ms: spec launch follows provisional ASR, and `L` is ~194 ms
  turns / ~124 ms common. Of this, `llm_ttft` is ~56 ms P50; ~100–140 ms is first-clause
  decode + split. Moving launch earlier requires partial ASR, not available safely.
- `CLAUSE_FIRST_MAX_CHARS=6`, `CLAUSE_FIRST_MIN_CHARS=3` are already tuned; reducing changes
  clause text, PCM, retry behavior and violates the narrow/low-risk criterion.
- Most turns have `R>0`: first clause finishes after endpoint because provisional ASR and LLM
  complete after the user's final speech. Cannot shift much without streaming ASR.

### (3) First-clause TTS first chunk / retry / onset confirmation
- Worker first packet is ~140–146 ms P50/P95; `T-T_worker` clusters at ~0 (fast),
  ~160/320 ms (leading near-silent/near-silence TTS packets), ~460–480 ms, ~740 ms,
  ~900 ms, ~1220 ms (retry paths). `EDGE_TTS_PREBUFFER_MS=150` is not safe to remove.
- `TTS_CONFIRM_ONSET` gate: gateway trimming starts on the first 5 ms window with
  RMS > 0.010, retaining 30 ms preroll, but holds all output in `pending_onset` until
  4 active windows in the last 10 (20 ms active in 50 ms). Many TTS clauses begin with a
  short startup pop/burst cluster (1–2 sparse active windows) followed by 100–580 ms of
  near-silence before sustained speech. Baseline therefore delays first yield by one to
  several 160/240 ms packets even though trimming already fired.
- Direct hold33F32 replay (`runs/hold33F32/results.json` + `pcm/*.pcm`, 48 rows, 38 valid,
  10 rejected/no-onset): baseline confirm delays 13/38 valid rows (sum 3372.0 ms, median
  320.6 ms, max 323.3 ms) under a hypothetical first-active rule. Real F32 turns affected:
  - `s2_t07`: T=461.6 vs worker_first=140.1 (+321.5 ms); saved output active windows at
    onset: 0 (rms 0.013), 1 (0.090), then speech later -> pair in packet 1.
  - `s2_t08`: T=303.0 vs 141.3 (+161.7 ms); active windows 0 (0.022), 16 (0.011) -> pair.
  - common `n01_short_statement`: T=305.5 vs 140.7 (+164.8 ms); single strong window at
    1 (0.062), next active at 37 (185 ms later) -> not a <=100 ms pair.
  J54/H42/Q45/U48/D43 show the same s2_t07 (~462–465 ms) and s2_t08 (~303–310 ms) pattern.
- Rejected variant: accepting a single strong window (rms > 0.020) caught 9/38 valid rows
  (sum 2408.0 ms) BUT false-accepted 2/10 silent probe rows (`h_entity01` single 0.041
  window, `h_neg04` single 0.047 window, followed by silence), which baseline correctly
  rejects/retries as `no_speech_onset`. Therefore single-window confirmation is unsafe.

### (4) Incremental ASR / earlier speculation
- Covered above: no safe short-turn prefix reuse/incremental ASR; provisional ASR already
  overlaps the endpoint wait; `spec_lead` is already only ~6–17 ms; moving `VAD_SPEC_ASR_FRAMES`
  from 2 to 1 buys <=16 ms at VAD churn risk. Not worth a candidate.

## 3. Candidate: `TTS_FAST_ONSET` pair confirmation (new app Joint60)

New files only:
- `final60/build.py` — builds from pinned `apps/Joint59` + `J59.json`, emits
  `final60/fast_onset.patch`, `apps/Joint60/`, `J60.json`.
- `final60/fast_onset.patch` — 1802 bytes; touches only
  `gateway/session_orchestrator.py::_tts_stream_clause_robust`.
- `final60/test_fast_onset.py` — 5 offline asyncio tests loading actual Joint59/Joint60
  gateway code against a local 127.0.0.1 fake TTS TCP server (numpy only; httpx/fastapi/
  hint42/clause_splitter/turn_detector/user_steps stubbed).
- `final60/replay_confirm.py` — deterministic replay of `runs/hold33F32` PCM + arrivals
  through the exact onset-confirm/trimming state machine.

Rule (env-gated, default OFF unless `TTS_FAST_ONSET=1`; `J60.json` sets it to `"1"`):
- Keep `onset_windows` for 20 windows when ON (10 when OFF; OFF path is byte-identical to base).
- Base rule unchanged: `confirmed = sum(onset_windows[-10:]) >= 4`.
- If ON, not yet confirmed, and current window is active: also confirm when
  `sum(onset_windows[-20:]) >= 2` (two active 5 ms windows within the last 20 windows,
  i.e. <=95 ms separation). An isolated click/window never confirms.
- No changes to trimming, preroll, gap cap, stall/abort, retries, worker text, PCM
  concatenation or bytes. When both baseline and fast confirm, emitted PCM is byte-identical;
  only the yield time moves.

Build hashes (reproducible; `python3 -B final60/build.py` is idempotent):
- base Joint59 tree `4a5ad56141ff08f9bd63687ce4854020122b198e62d0e8cf95609b37ba57ea41`
- base J59.json `c831676f38243d428adc4cbc9b00f42c9d8f048b1c0b212bcdf32f21a8ae88a3`
- Joint60 tree `3b22a641b6c5c717e3e340400885fc60a6b4d85a2b9c049ce32019c0196f47d4`
- J60.json `16d65ad9f1c192f888e4efde532846355d322b0d7646d29007c60134ea2eb573`
  (`APP_VARIANT=Joint60`, `TTS_FAST_ONSET=1`; all other config equal to J59).

### Test results
`python3 -B final60/test_fast_onset.py` -> `ALL FAST ONSET TESTS PASSED`:
- pop-only reject: single 0.030 active window + silence -> Base/Off/On all `no_speech_onset`,
  no PCM (guards hold33 pop-only failures).
- sparse pair (0.016 at windows 0 and 16): Off first yield 0.081 s, On 0.001 s; bytes identical
  (19200 bytes).
- pair outside 100 ms (windows 0 and 21): On waits like Off (0.082 vs 0.081 s); bytes identical.
- normal lead-silence: On/Off both 0.082 s; bytes identical and equal to Base.
- all-silent: both reject `no_speech_onset`, no PCM.

`python3 -B final60/replay_confirm.py` on hold33F32:
- `rows=48 valid=38 silent=10 bytes_mismatch=0 outcome_mismatch=0 silent_false_accept=0`
- fast rule affects `6/38` valid rows: total saved `1444.5 ms`, median `240.3 ms`, max `323.3 ms`
  (`h_num04` 323.3, `h_daily03` 320.6, `h_pause01` 320.4, `h_num06` 160.2, `h_short04` 160.1,
  `h_neg02` 159.9). All 10 rejected rows (6 pure silence, 2 pop-only, 2 late-onset beyond
  abort budget) remain rejected with identical error.
- Compared hypothetical first-active rule: 13/38, 3372.0 ms total, median 320.6 ms, max 323.3 ms.

## 4. Risks and board recommendation
- Risk: a future TTS clause with a *pair* of startup clicks (two >0.010 windows within
  95 ms) followed by no speech would now emit that clip instead of aborting/retrying.
  In 48 direct hold33 rows (including 2 single-pop-only synthetic failures) and all observed
  recent gateway retries (logged `no speech onset`, received PCM <0.010 RMS), this did not
  occur: replay outcome mismatch 0, false accept 0. Isolated click-only is explicitly guarded.
- No transcript/LLM/clause text/worker/KV/config changes; default OFF restores exact base
  behavior; PCM bytes identical whenever both confirm; only first-yield timing moves.
- Impact: narrow, not a P50 change. Saves 160–323 ms on ~6/38 direct valid rows and on the
  observed s2_t07/s2_t08 F32/J54 first clauses; n01-like single-window clauses remain
  unchanged (~165 ms delay still present). Retries/tail-cut counts should not increase.
- Board recommendation: safe optional A/B candidate if NX time permits (compare Joint59 vs
  Joint60 on the same 28-turn set + holdout, check `tail-cut`/retry count and byte equality);
  low regression risk. Do not expect a P50 shift; the dominant remaining costs are the
  fixed ~140 ms worker first chunk, ~200–350 ms provisional ASR, ~194 ms clause generation,
  and the 150 ms edge prebuffer, none of which this candidate changes.
