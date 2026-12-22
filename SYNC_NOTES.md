# Sync Notes (2026-12-22, updated with Round 4 Final Joint81)

This private repository consolidates the **ApxInf ASR/TTS/LLM voice pipeline**
source snapshot, maintained reports, and targeted NX evaluation evidence.

## Source snapshot

- Workspace synced from: `/Users/wwxq/Documents/ApxInf_December`
- Code base: local ApxInf checkout branch `wangchaofan/whisper-review-fixes`
  at commit `ce5005930cfe6f13f5623f2c5648bca71b9394a6`
  (`test(cuda-new): read back through a synchronizing path`)
- Relative to upstream `origin/main`, this branch includes the local
  Qwen3-ASR / Whisper CUDA ports and related fixes (97 files changed).

## Included

- Full tracked ApxInf source tree from the commit above (`crates/`, `python/`,
  `scripts/`, `doc/`, `tests/`, `configs/`, etc.).
- `docs/`: maintained voice-pipeline reports, including:
  - `REPORT-2026-1222-NX-FEISHU12-J81.md` (Round 4 final Joint81: conventional TTFA 709.5/971.5 ms, 0/0 stalls, 4.16 s total synth, ASR 210.7 ms / 149.8 ms isolated warm, LLM TTFT 48.6 ms kv 11/11, 3.24 GiB MemAvail, 33/33 native+gateway TTS complete, max_pad_jmp=0 int16, precision & Orin NX roofline audit)
  - `REPORT-2026-1222-NX-FEISHU12-J79.md` (prior Round 3 final Joint79 candidate: natural clause/punctuation fix, zero playout stalls, LLM-only and TTS precision evidence)
  - `REPORT-2026-1221-NX-FEISHU12-J77.md` (prior Joint77 final-candidate report)
  - `REPORT-2026-1221-NX-FEISHU12-ABC.md` (updated with Joint77/Joint79 pointers and numbers)
  - `QA-2026-1221-FEISHU12-ABC.md` (12-case question/answer QA and LLM-only notes)
  - `REPORT-2026-1218-NX-tts-single-model.md` and related reports/diagrams/patches
  - `docs/workspace/`: earlier handover/ledger notes and small ASR probe artifacts
- `devlocal/nx-eval/`: maintained eval configs, scripts, apps (including
  `Joint65`–`Joint81`; final `J81.json` / `apps/Joint81`), `inputs12`,
  `catalog12.json`, `final77/test_j77.py`–`final81/{test_j81,parity_gate,analyze_j81}.py`,
  `asr/{build_r4.sh,asr_r4.patch}`, `tts/{build_r4.sh,tts_r4.patch}`,
  `build_r4.log`, `parity_gate_r4.log`, `parity_gate_tts_r4.log`,
  `check_llm_only.py`, and selected evidence:
  - `runs/t12-orig3`, `runs/t12-r2`, `runs/t12-j65`, `runs/t12-j66`, `runs/t12-j67`, `runs/t12-j74`
  - `runs/j77b`, `runs/j77c`, `runs/j77d` (prior final), `runs/j77barge` (interrupt regression)
  - `runs/j78d` (intermediate), `runs/j79a`, `runs/j79b`, `runs/j79c` (prior natural baseline), `runs/j79barge` (interrupt regression)
  - `runs/j80b` (prior WIP early-window schedule experiment)
  - `runs/j81b`, `runs/j81c`, `runs/j81d` (repeatability), `runs/j81e` (Round 4 final primary), `runs/j81barge`, `runs/j81dbarge` (interrupt regression)
  - Probe summaries/logs only (raw PCM excluded): `runs/probe_q10`, `runs/probe-natural1`–`probe-natural5`, `runs/probe-actual-base3`, `runs/probe-actual-sch2`, `runs/probe-actual-sch3`, `runs/probe-actual-sch5`, `runs/probe-actual-sch7`
  - `runs/eos_precision/{int8,bf16deq}.{json,log}`
  - TTS precision/sampling evidence under `devlocal/tts_sampling_orin1/`, `devlocal/tts_sampling_nx/`
- **Work-in-progress note (Joint80):** `J80.json` currently carries the
  early-window schedule `1,1,1,1,2,3` as a candidate for reducing first-audio
  TTFA while controlling clause-boundary guard gaps; it has not yet been
  validated by a full 12-turn NX run. The `runs/j80b` evidence was produced by
  the earlier ten-1-frame schedule `1,1,1,1,1,1,1,1,1,1,2,3` and is retained
  for comparison only. See `docs/README.md` for the current final candidate
  (Joint79).
- `devlocal/tts_sampling_orin1/` and `devlocal/tts_sampling_nx/`: same-board
  INT8 vs BF16 / W8A16 TTS quality evaluations, probe JSON/logs, scripts, and
  the orin1 source snapshot used for the precision investigation.
- `tts_int8_src/`: source excerpts used for the TTS INT8/EOS investigation.
- Root `AGENTS.md` merged with the repository's LLM-only and TTS quality rules.

## Excluded from Git (size / duplication / generated artifacts)

- Nested local clones/worktrees: `repo/`, `repo-pr261/`, `repo-whisper-v2/`.
- `scratch/` generated experiments and exported headers.
- Heavy historical eval artifacts under `devlocal/nx-eval/`:
  `reports/`, `delivery14/`, `binaries14/`, `asr/`, `inputs15/`, `final46/`,
  `final47/`, bulk `runs/` outside the selected runs above, and model/binary
  extensions (`.so`, `.pcm`, bulk `.wav` outside selected runs and docs).
- Bulk PCM/WAV audio under `devlocal/tts_sampling_nx/` (JSON/logs/scripts and
  source snapshot are included; PCM waveform dumps are not).
- `asr_probe/w.safetensors` and large temporary/local files.

## Security / hygiene

- No credentials, API tokens, or private keys are included (secret scan re-run on this update).
- Production NX artifacts/models were not uploaded; this repository contains
  source, configs, reports, and small evidence files only.
- The canonical workspace remains on the local machine and NX; this repository
  is a cloud snapshot for review/sharing.
