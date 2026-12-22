# ASR / TTS / LLM Voice Pipeline Docs

This directory holds maintained reports, QA captures, diagrams, patches, and
selected artifacts for the Jetson Orin NX voice pipeline.

## Latest Feishu 12-case comparison (2026-12-22)

- [Final report: Joint79 最终候选实测、TTS 精度与端到端复核](REPORT-2026-1222-NX-FEISHU12-J79.md)
- [Prior report: Joint77 最终候选实测、TTS 精度与端到端复核](REPORT-2026-1221-NX-FEISHU12-J77.md)
- [Report: 原始版本 / 第二轮版本 / 第三轮版本 实测与优化复核](REPORT-2026-1221-NX-FEISHU12-ABC.md)
- [QA: 12 条问题与实际回答对照](QA-2026-1221-FEISHU12-ABC.md)
- Raw eval configs/apps/selected runs live under `devlocal/nx-eval/`:
  - `J65.json`–`J80.json` and `apps/Joint65`–`apps/Joint80` (current final candidate: `J79.json` / `apps/Joint79`; `J80.json` / `apps/Joint80` is an in-progress early-window TTS candidate)
  - `runs/t12-orig3`, `runs/t12-r2`, `runs/t12-j65`, `runs/t12-j66`, `runs/t12-j67`, `runs/t12-j74`
  - `runs/j77b`, `runs/j77c`, `runs/j77d` (prior final), `runs/j77barge` (interrupt regression)
  - `runs/j78d` (intermediate), `runs/j79a`, `runs/j79b`, `runs/j79c` (final), `runs/j79barge` (interrupt regression)
  - `runs/j80b` (in-progress J80 early-window schedule experiment; not a final candidate)
  - Probe summaries/logs: `runs/probe_q10`, `runs/probe-natural1`–`probe-natural5`, `runs/probe-actual-*`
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
