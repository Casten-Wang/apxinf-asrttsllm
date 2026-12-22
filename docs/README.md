# ASR / TTS / LLM Voice Pipeline Docs

This directory holds maintained reports, QA captures, diagrams, patches, and
selected artifacts for the Jetson Orin NX 16GB real-time voice pipeline.

## 第四轮优化（Round4 / `R4.json`）终版 SOTA 报告（2026-12-22）

- **[端到端三管线终版 SOTA 报告：`REPORT-2026-1222-NX-R4-E2E-FINAL.md`](REPORT-2026-1222-NX-R4-E2E-FINAL.md)**
  — 常规 TTFA **`644.2 / 820.6 ms`**（`r4e` 复跑 **`645.0 / 816.6 ms`**）、播放停顿 **`0 / 0（0/12）`**、全合成 **`3.66 s`**、ASR **`189.8 ms`**（`r4e` **`192.5 ms`**）、LLM TTFT **`48.6 ms`**（`r4e` **`47.4 ms`**，**kv 11/11** 均值 **`47.05 / 45.78 ms`**）、最低可用内存 **`3.64 GiB`**（`r4e` **`3.59 GiB`**）、**`25/25` 原生+网关 TTS 完成**、**12/12 逐条直接人耳听验通过**、**`r4d` vs `r4e` WAV 逐字节一致**、**零 4-bit / 100% LLM-only**。
- **[单模型 SOTA 报告 #1：`Qwen3-ASR-0.6B`（`REPORT-2026-1222-NX-R4-ASR-SOTA.md`）](REPORT-2026-1222-NX-R4-ASR-SOTA.md)** — 100% BF16 位精确，`12/12 CER=0.0000`，交错 `/warmup_stage` **`65.61 → 28.11 ms (-57.2%)`**，`decode` **`89.49 GB/s`（`87.4%` 理论引脚峰值 `102.4 GB/s`）**。
- **[单模型 SOTA 报告 #2：`MiniCPM5-2B-int8`（`REPORT-2026-1222-NX-R4-LLM-SOTA.md`）](REPORT-2026-1222-NX-R4-LLM-SOTA.md)** — 非绑定 `lm_head` per-vocab-row **`W8A16`**（opt-in，净省 **`254.5 MiB`**），SQNR **`39.19 dB`** / top-1 `16/16`，**`38.61 tok/s (+6.0%)`**，`85.0%` of `102.4 GB/s`。
- **[单模型 SOTA 报告 #3：`Qwen3-TTS-12Hz-1.7B`（`REPORT-2026-1222-NX-R4-TTS-SOTA.md`）](REPORT-2026-1222-NX-R4-TTS-SOTA.md)** — 干净参考音色 `vp_f02_nat` + 确定性 Predictor argmax + 5 层 `W8A16`（opt-in），原生 EOS **`14/14` (100%)**，`CER=0.0000`，`Predictor 29.96 → 26.43 ms/f (-11.8%)`，`RTF=0.6645` (`1.50×`)，彻底根除变声/突然变尖。

### 关键产物与证据（`devlocal/nx-eval/`）

- `R4.json`、`apps/Round4/`、`final81/test_r4.py`、`check_llm_only.py`、`listen_r4_sota.html`
- `asr/{build_sota.sh,bench_asr_sota.py,asr_sota.patch}` + `runs/sota_asr/`
- `llm/{build_sota.sh,bench_llm_sota.py,bench_llm_voice_kv.py,eval_lmhead_w8a16_precision.py,llm_sota.patch}` + `runs/sota_llm/`
- `tts/{build_sota.sh,bench_tts_sota.py,audit_voice_quality.py,tts_sota.patch,vp_f02_nat/,orin1_lab/apply_r4_tts_lab.py}` + `runs/sota_tts/`
- `runs/r4d/`（终版主跑，含 `r4d_full_conversation.wav`、`r4d_replies_only.wav`、`r4d_conversation_index.txt`）、`runs/r4e/`（复跑，12/12 WAV 与 `r4d` 逐字节一致）、`runs/r4dbarge/`（10 例打断回归）

## Historical Feishu 12-case reports

- [Prior report: Joint81 全栈优化、精度与 Roofline 复核](REPORT-2026-1222-NX-FEISHU12-J81.md)
- [Prior report: Joint79 最终候选实测、TTS 精度与端到端复核](REPORT-2026-1222-NX-FEISHU12-J79.md)
- [Prior report: Joint77 最终候选实测、TTS 精度与端到端复核](REPORT-2026-1221-NX-FEISHU12-J77.md)
- [Report: 原始版本 / 第二轮版本 / 第三轮版本 实测与优化复核](REPORT-2026-1221-NX-FEISHU12-ABC.md)
- [QA: 12 条问题与实际回答对照](QA-2026-1221-FEISHU12-ABC.md)

## Earlier TTS and pipeline reports

- [TTS single-model benchmark and optimization limits](REPORT-2026-1218-NX-tts-single-model.md)
- [TTS robustness fix](REPORT-2026-1218-NX-tts-robustness-fix.md)
- [Combined regression](REPORT-2026-1218-NX-combined-regression.md)
- [Degraded audio / barge-in](REPORT-2026-1218-NX-degraded-audio-bargein.md)
- [Edge protocol soak](REPORT-2026-1218-NX-edge-protocol-soak.md)
- [Multiturn audio quality](REPORT-2026-1218-NX-multiturn-audio-quality.md)
- [Independent review](REPORT-2026-1218-NX-independent-review.md)
- [A vs C](REPORT-2026-1221-NX-A-vs-C.md) and [AC exec](REPORT-2026-1221-NX-AC-EXEC.md)
