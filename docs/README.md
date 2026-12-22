# ASR / TTS / LLM Voice Pipeline Docs

This directory holds maintained reports, QA captures, diagrams, patches, and
selected artifacts for the Jetson Orin NX voice pipeline.

## Latest Feishu 12-case comparison (2026-12-22)

- [Final report (Round 4): Joint81 全栈优化、精度与 Roofline 复核](REPORT-2026-1222-NX-FEISHU12-J81.md)
- [Prior report (Round 3): Joint79 最终候选实测、TTS 精度与端到端复核](REPORT-2026-1222-NX-FEISHU12-J79.md)
- [Prior report: Joint77 最终候选实测、TTS 精度与端到端复核](REPORT-2026-1221-NX-FEISHU12-J77.md)
- [Report: 原始版本 / 第二轮版本 / 第三轮版本 实测与优化复核](REPORT-2026-1221-NX-FEISHU12-ABC.md)
- [QA: 12 条问题与实际回答对照](QA-2026-1221-FEISHU12-ABC.md)
- Raw eval configs/apps/selected runs live under `devlocal/nx-eval/`:
  - `J65.json`–`J81.json` and `apps/Joint65`–`apps/Joint81` (current final candidate: `J81.json` / `apps/Joint81`)
  - `asr/{build_r4.sh,asr_r4.patch}`, `tts/{build_r4.sh,tts_r4.patch}`, `build_r4.log`, `parity_gate_r4.log`, `parity_gate_tts_r4.log`
  - `runs/t12-orig3`, `runs/t12-r2`, `runs/t12-j65`, `runs/t12-j66`, `runs/t12-j67`, `runs/t12-j74`
  - `runs/j77b`, `runs/j77c`, `runs/j77d` (prior final), `runs/j77barge` (interrupt regression)
  - `runs/j78d` (intermediate), `runs/j79a`, `runs/j79b`, `runs/j79c` (prior natural baseline), `runs/j79barge` (interrupt regression)
  - `runs/j80b` (prior WIP experiment; not delivered)
  - `runs/j81b`, `runs/j81c`, `runs/j81d` (repeatability), `runs/j81e` (Round 4 final primary), `runs/j81barge`, `runs/j81dbarge` (interrupt regression)
  - Probe summaries/logs: `runs/probe_q10`, `runs/probe-natural1`–`probe-natural5`, `runs/probe-actual-*` (incl. `probe-actual-sch7`)
  - TTS EOS/precision probe: `runs/eos_precision/{int8,bf16deq}.{json,log}`
  - TTS precision/sampling evidence: `devlocal/tts_sampling_orin1/`, `devlocal/tts_sampling_nx/`

## TTS and pipeline reports

- [TTS single-model benchmark and optimization limits](REPORT-2026-1218-NX-tts-single-model.md)
- [TTS robustness fix](REPORT-2026-1218-NX-tts-robustness-fix.md)
- [Combined regression](REPORT-2026-1218-NX-combined-regression.md)
- [Degraded audio / barge-in](REPORT-2026-1218-NX-degraded-audio-bargein.md)
- [Edge protocol soak](REPORT-2026-1218-NX-edge-protocol-soak.md)
- [Multiturn audio quality](REPORT-2026-1218-NX-multiturn-audio-quality.md)
- [Independent review](REPORT-2026-1218-NX-independent-review.md)
- [A vs C](REPORT-2026-1221-NX-A-vs-C.md) and [AC exec](REPORT-2026-1221-NX-AC-EXEC.md)

## Workspace notes

- `workspace/` contains earlier handover/ledger notes and small ASR probe artifacts.
- `assets/`, `diagrams/`, and `patches/` contain supporting figures and patches.
- Model and source-checkout history lives at the repository root (`doc/` has
  the maintained ApxInf implementation documentation).
