# Sync Notes (v4.0 — 2026-12-23, 第四轮优化终版)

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
  - `REPORT-2026-1222-NX-R4-E2E-FINAL.md` (**第四轮优化 / Round4 fixed F02 final**: conventional TTFA **608.9/771.3 ms** (`r4i`: **605.1/753.4 ms**), 0/0 stalls, 3.83 s E2E total synth (3.14 s pure TTS for 4.33 s natural audio), ASR 191.9/191.3 ms, LLM TTFT 45.9/45.7 ms (**kv 11/11** hit mean 44.37/44.32 ms), 3.52/3.51 GiB MemAvail, 25/25 native+gateway TTS complete, clips=0, actual zero-run padjmp=3, `q00 w100_out=0, F0=121.0 Hz (p90=139.4 Hz)`, 12/12 byte-identical WAVs across `r4h`/`r4i`, 12/12 direct ear-listening verified, TTS model untouched, 100% BF16 Code Predictor, zero 4-bit, 100% LLM-only)
  - `REPORT-2026-1222-NX-R4-ASR-SOTA.md` (`Qwen3-ASR-0.6B` 100% BF16, 12/12 exact parity `CER=0.0000`, interleaved `/warmup_stage` 65.61 → 28.11 ms (-57.2%), 89.49 GB/s = 87.4% of 102.4 GB/s)
  - `REPORT-2026-1222-NX-R4-LLM-SOTA.md` (`MiniCPM5-2B-int8` opt-in `lm_head` W8A16 `-254.5 MiB`, SQNR 39.19 dB, `kv_hit=11/11`, 38.61 tok/s `+6.0%`, 85.0% of 102.4 GB/s)
  - `REPORT-2026-1222-NX-R4-TTS-SOTA.md` (`Qwen3-TTS-12Hz-1.7B` untouched model + conditioned natural voicepack `vp_f02_clean_pad80` + `TTS_PRESERVE_COMMA=1` + `TTS_SOFTEN_BANG=1` + `T=0.55/K=30` + 100% BF16 Code Predictor `PRED_W8A16=0`, native EOS 36/36 / 14/14 / 14/14, `CER=0.0000`, `q00 w100_out=0`, RTF 0.7070)
  - `REPORT-2026-1222-NX-FEISHU12-J81.md` (prior Round 4 candidate Joint81: conventional TTFA 709.5/971.5 ms, 0/0 stalls, 4.16 s total synth, ASR 210.7 ms, LLM TTFT 48.6 ms kv 11/11, 3.24 GiB MemAvail)
  - `REPORT-2026-1222-NX-FEISHU12-J79.md` (prior Round 3 final Joint79 candidate: natural clause/punctuation fix, zero playout stalls, LLM-only and TTS precision evidence)
  - `REPORT-2026-1221-NX-FEISHU12-J77.md` (prior Joint77 final-candidate report)
  - `REPORT-2026-1221-NX-FEISHU12-ABC.md` (updated with Joint77/Joint79 pointers and numbers)
  - `QA-2026-1221-FEISHU12-ABC.md` (12-case question/answer QA and LLM-only notes)
  - `REPORT-2026-1218-NX-tts-single-model.md` and related reports/diagrams/patches
  - `docs/workspace/`: earlier handover/ledger notes and small ASR probe artifacts
- `devlocal/nx-eval/`: maintained eval configs, scripts, apps (including
  `Joint65`–`Joint81` and final **`Round4` / `R4.json`**), `inputs12`,
  `catalog12.json`, `final77/test_j77.py`–`final81/{test_j81,test_r4,parity_gate,analyze_j81}.py`,
  `asr/{build_r4.sh,asr_r4.patch,build_sota.sh,bench_asr_sota.py,asr_sota.patch}`,
  `llm/{build_sota.sh,bench_llm_sota.py,bench_llm_voice_kv.py,eval_lmhead_w8a16_precision.py,llm_sota.patch}`,
  `tts/{build_r4.sh,tts_r4.patch,build_sota.sh,bench_tts_sota.py,audit_voice_quality.py,ablate_f02_fix_nx.py,ablate_qwen_clone1_nx.py,tts_sota.patch,vp_f02_nat/,vp_f02_clean_pad80/,vp_qwen_official/,orin1_lab/apply_r4_tts_lab.py,orin1_lab/export_voicepack.py}`,
  `listen_r4_sota.html`, `build_r4.log`, `parity_gate_r4.log`, `parity_gate_tts_r4.log`,
  `check_llm_only.py`, and selected evidence:
  - **`runs/sota_asr`, `runs/sota_llm`, `runs/sota_tts`** (guard.py-wrapped single-model SOTA benchmarks & WAV evidence)
  - **`runs/r4h`** (**第四轮优化 final fixed F02 primary**, incl. stitched `r4h_full_conversation.wav` / `r4h_replies_only.wav`), **`runs/r4i`** (repeatability, 12/12 byte-identical WAVs), **`runs/r4hbarge`** (10-case interrupt regression); prior `runs/{r4d,r4e,r4dbarge}` (unfixed `vp_f02_nat`), `runs/{r4f,r4g,r4fbarge}` (`vp_qwen_official` broadcast anchor), and pre-review `runs/{r4b,r4c,r4barge}` retained for audit history
  - `runs/t12-orig3`, `runs/t12-r2`, `runs/t12-j65`, `runs/t12-j66`, `runs/t12-j67`, `runs/t12-j74`
  - `runs/j77b`, `runs/j77c`, `runs/j77d` (prior final), `runs/j77barge` (interrupt regression)
  - `runs/j78d` (intermediate), `runs/j79a`, `runs/j79b`, `runs/j79c` (prior natural baseline), `runs/j79barge` (interrupt regression)
  - `runs/j80b` (prior WIP early-window schedule experiment)
  - `runs/j81b`, `runs/j81c`, `runs/j81d` (repeatability), `runs/j81e` (Round 4 final primary), `runs/j81barge`, `runs/j81dbarge` (interrupt regression)
  - Probe summaries/logs only (raw PCM excluded): `runs/probe_q10`, `runs/probe-natural1`–`probe-natural5`, `runs/probe-actual-base3`, `runs/probe-actual-sch2`, `runs/probe-actual-sch3`, `runs/probe-actual-sch5`, `runs/probe-actual-sch7`
  - `runs/eos_precision/{int8,bf16deq}.{json,log}`
  - TTS precision/sampling evidence under `devlocal/tts_sampling_orin1/`, `devlocal/tts_sampling_nx/`
- **Canonical release (`v4.0`):** `Round4` / `R4.json` (runs `r4h`, `r4i`, `r4hbarge`, voicepack `vp_f02_clean_pad80`) is the canonical production release tagged `v4.0`. Prior `Joint65`–`Joint81` configs and runs are retained purely as historical baselines for audit and A/B comparison.
- **Out-of-the-box Jetson Orin NX deployment (`deploy/orin-nx-v4/`):**
  - Portable launcher (`launch_v4.py`, `start_v4.sh`, `stop_v4.sh`), minimal `requirements.txt`, `env.example`, self-contained Feishu 12-turn evaluator (`eval_v4.py`, `eval_v4.sh`), Release binary downloader (`download_release_bins.sh`), standalone source builder (`build_from_source.sh`), and Chinese quick-start guide (`deploy/orin-nx-v4/README.md`).
  - Prebuilt `sm_87` runtime (`apxinf-v4.0-orin-nx-jp6-sm87-bins.tar.gz`: 3 verified `ApxInf` binaries + `Qwen3-ASR-1.7B-hf` tokenizer + `smart-turn-v3.2-cpu.onnx` + `vp_f02_clean_pad80` + Feishu 12-turn test audio) and patched Rust/CUDA source archive (`apxinf-v4.0-sota-rust-sources.tar.gz`) are attached to GitHub Release `v4.0` rather than committed to Git.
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
