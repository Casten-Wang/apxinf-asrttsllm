# ASR / TTS / LLM Voice Pipeline Docs

This directory holds maintained reports, QA captures, diagrams, patches, and
selected artifacts for the Jetson Orin NX 16GB real-time voice pipeline.

## 第四轮优化终版（`v4.0` · `Round4` / `R4.json`，2026-12-23）

> **Release `v4.0`**：Tag `v4.0` · **开箱即用部署指南：[deploy/orin-nx-v4/README.md](../deploy/orin-nx-v4/README.md)** · 主跑/复跑/打断回归 `r4h` / `r4i` / `r4hbarge` · 音色包 `vp_f02_clean_pad80` · 100% BF16 Code Predictor（`APXINF_TTS_PRED_W8A16=0`）· 零换 TTS 模型 · 零 4-bit · 100% LLM-only · 试听页 [listen_r4_sota.html](../devlocal/nx-eval/listen_r4_sota.html)

- **[端到端三管线终版 SOTA 报告：`REPORT-2026-1222-NX-R4-E2E-FINAL.md`](REPORT-2026-1222-NX-R4-E2E-FINAL.md)**
  — 常规 TTFA **`608.9 / 771.3 ms`**（`r4i` 复跑 **`605.1 / 753.4 ms`**）、播放停顿 **`0 / 0（0/12）`**、端到端全合成 **`3.83 s`**、ASR **`191.9 ms`**（`r4i` **`191.3 ms`**）、LLM TTFT **`45.9 ms`**（`r4i` **`45.7 ms`**，**kv 11/11** 均值 **`44.37 / 44.32 ms`**）、最低可用内存 **`3.52 GiB`**（`r4i` **`3.51 GiB`**）、**`25/25` 原生+网关 TTS 完成**、**12/12 逐条直接人耳听验通过（精修 `vp_f02_clean_pad80` 真人自然对话男声 + 100% BF16 Predictor）**、**`r4h` vs `r4i` WAV 逐字节一致**、**零换模型 / 零 4-bit / 100% LLM-only**。
- **[单模型 SOTA 报告 #1：`Qwen3-ASR-0.6B`（`REPORT-2026-1222-NX-R4-ASR-SOTA.md`）](REPORT-2026-1222-NX-R4-ASR-SOTA.md)** — 100% BF16 位精确，`12/12 CER=0.0000`，交错 `/warmup_stage` **`65.61 → 28.11 ms (-57.2%)`**，`decode` **`89.49 GB/s`（`87.4%` 理论引脚峰值 `102.4 GB/s`）**。
- **[单模型 SOTA 报告 #2：`MiniCPM5-2B-int8`（`REPORT-2026-1222-NX-R4-LLM-SOTA.md`）](REPORT-2026-1222-NX-R4-LLM-SOTA.md)** — 非绑定 `lm_head` per-vocab-row **`W8A16`**（opt-in，净省 **`254.5 MiB`**），SQNR **`39.19 dB`** / top-1 `16/16`，**`38.61 tok/s (+6.0%)`**，`85.0%` of `102.4 GB/s`。
- **[单模型 SOTA 报告 #3：`Qwen3-TTS-12Hz-1.7B`（`REPORT-2026-1222-NX-R4-TTS-SOTA.md`）](REPORT-2026-1222-NX-R4-TTS-SOTA.md)** — 零换模型，精修自然男声 `vp_f02_clean_pad80`（`F02-自然流男.wav` 80 Hz HPF + `80 ms` 零尾）+ `TTS_PRESERVE_COMMA=1` + `TTS_SOFTEN_BANG=1` + `T=0.55/K=30` + 100% BF16 Code Predictor（`PRED_W8A16=0`），原生 EOS **`14/14` (100%)**，`CER=0.0000`，`q00 w100_out=0`（`F0=121.0 Hz, p90=139.4 Hz`），`RTF=0.7070` (`1.41×`)，彻底根除 `q00` 变音吞字与 `r4f` 播报人机感。

### 关键产物与证据（`devlocal/nx-eval/`）

- `R4.json`、`apps/Round4/`、`final81/test_r4.py`、`check_llm_only.py`、`listen_r4_sota.html`
- `asr/{build_sota.sh,bench_asr_sota.py,asr_sota.patch}` + `runs/sota_asr/`
- `llm/{build_sota.sh,bench_llm_sota.py,bench_llm_voice_kv.py,eval_lmhead_w8a16_precision.py,llm_sota.patch}` + `runs/sota_llm/`
- `tts/{build_sota.sh,bench_tts_sota.py,audit_voice_quality.py,ablate_f02_fix_nx.py,ablate_qwen_clone1_nx.py,tts_sota.patch,vp_f02_clean_pad80/,orin1_lab/apply_r4_tts_lab.py,orin1_lab/export_voicepack.py}` + `runs/sota_tts/`
- `runs/r4h/`（终版主跑，含 `r4h_full_conversation.wav`、`r4h_replies_only.wav`、`r4h_conversation_index.txt`）、`runs/r4i/`（复跑，12/12 WAV 与 `r4h` 逐字节一致）、`runs/r4hbarge/`（10 例打断回归）；归档 `runs/{r4d,r4e,r4dbarge}/`（修复前 `vp_f02_nat`）与 `runs/{r4f,r4g,r4fbarge}/`（官方播音女声对照）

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
