# Orin NX 语音助手 A / C 对照测试汇报摘要（2026-12-21）

> 设备：Jetson Orin NX 16 GB（MAXN_SUPER）· 单设备、单用户、流式三模型（Qwen3-ASR-0.6B / MiniCPM5-2B INT8 / Qwen3-TTS-12Hz-1.7B INT8）· 五场景 110 个计分输入。
> 完整报告：[REPORT-2026-1221-NX-A-vs-C.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1221-NX-A-vs-C.md) · 详细数据：[cFinalAC/report.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalAC/report.md) · 候选定义：[C_DEFINITION.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final64/C_DEFINITION.md)

## 1. 测试完成情况

- **C（Joint60）全量 110 条已完成**：常规 25 + 连续对话 24 + 困难 44 + 按键结束 8 + 会议口语 9；配置 [J60.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J60.json)，应用 `apps/Joint60`。
- **A 侧已完成代理版 Ah 的全量 110 条**：原始 A 三模型同时驻留时可用内存降至约 2140 MiB，触发 NX 内存保护，无法完成 110 条整机矩阵。报告中的 **Ah 是 A 侧代理**（A 网关/LLM/TTS + B ASR，并调整容量/编解码桶），**必须与原始 A 分开引用**。
- 同时列出生产基线 B、上一轮候选 F32 作为参考。
- **统一口径**：输入最后一个活动语音采样 → 客户端持续可听（`final47/clock.py`，加回输入尾静音），不是网关内部 TTFA；输入集合每版同机隔离端口串行运行、进程按批次重启。

## 2. 全量 110 条总表（A 对照 C）

| 版本 | 首声 P50 / P95 ms | 可计时/110 | 长断流 | 累计断流 s | 播放合格 | 合格且 ≤1s | 合格且 ≤350ms | 回读精确/可比 | 输入转写精确/可评 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Ah（A 代理） | 1103.6 / 2448.9 | 54/110 | 55 | 184.97 | 0 | 0 | 0 | 0/0 | 49/110 |
| **C（Joint60）** | **964.3 / 1716.3** | **105/110** | **21** | **29.52** | **84** | **47** | **0** | **84/99** | **78/110** |
| B（生产基线） | 935.1 / 2145.8 | 96/110 | 38 | 68.32 | 46 | 29 | 0 | 57/88 | 76/110 |
| F32（上一轮） | 968.6 / 1750.7 | 105/110 | 25 | 41.12 | 78 | 40 | 0 | 79/99 | 78/110 |

## 3. C（Joint60）分场景结果

| 场景 | 可计时/计分 | 首声 P50 / P95 ms | 播放合格 | 合格且 ≤1s | 长断流 | 累计断流 s | 回读精确/可比 | 输入转写精确/可评 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 常规 25 | 25/25 | 944.5 / 1856.2 | 21 | 12 | 4 | 7.54 | 21/25 | 23/25 |
| 连续对话 24 | 24/24 | 950.0 / 1529.3 | 23 | 14 | 1 | 1.63 | 21/24 | 20/24 |
| 困难 44 | 39/44 | 890.6 / 1716.3 | 28 | 15 | 11 | 15.65 | 35/42 | 24/44 |
| 按键结束 8 | 8/8 | 773.6 / 1353.8 | 6 | 5 | 2 | 2.80 | 7/8 | 8/8 |
| 会议口语 9 | 9/9 | 1141.4 / 1717.2 | 6 | 1 | 3 | 1.89 | 0/0（未归档） | 3/9 |

## 4. 汇报要点（可直接引用）

1. **C 相对 Ah 代理全面改善**：可计时 54→105、播放合格 0→84、合格且 ≤1s 0→47、长断流 55→21、累计断流 184.97→29.52 s、首声 P50/P95 1103.6/2448.9→964.3/1716.3 ms、输入转写精确 49→78/110；C vs Ah 逐条配对 46 更快 / 8 更慢，配对差中位 −191.2 ms。
2. **C 相对 B / F32 综合最佳**：
   - vs B：播放合格 46→84、合格且 ≤1s 29→47、长断流 38→21、累计断流 68.32→29.52 s、P95 2145.8→1716.3 ms、回读精确 57/88→84/99；但 P50 935.1→964.3（慢约 29 ms），输入转写 76→78。
   - vs F32：P50/P95 968.6/1750.7→964.3/1716.3 ms、播放合格 78→84、合格且 ≤1s 40→47、长断流 25→21、累计断流 41.12→29.52 s、回读精确 79/99→84/99；逐条配对 49 更快 / 56 更慢、中位 +0.3 ms，并非全胜。
3. **不能宣称整机 SOTA**：`合格且 ≤350 ms` 为 **0/110**（纯 ≤350 ms 仅 1/110，且播放不合格）；仍有 21 条长断流、29.52 s 累计断流、5 条不可计时（均在困难组）、回读精确 84/99、输入转写精确 78/110。准确表述为：**当前综合指标最好、证据最完整的统一候选**。
4. **为什么不是 350 ms**：上周 `ab3` 的 351.9 ms 是真实用户首声，但属于旧配置、旧音频（1.081 s 语音 + 固定 500 ms 尾静音 + `explicit_eos`）、旧端点和旧回复下的单问暖态结果；当前 110 条为默认 1.6 s 尾静音、自动文本端点（`text_question` 约 `sil=21~22`）和保留鲁棒门控，端点等待、ASR、TTS 首块共同把中位数推到约 0.96 s。完整拆账见详细报告 §6。业界调研（[industry-voice-agent-practices.md](file:///Users/wwxq/.gemini/antigravity/brain/0d72b672-587c-4991-abb2-1d67d255464c/industry-voice-agent-practices.md)）也表明：文本/语义端点、约 0.5 s 打断门限、编排层起音确认/重试/预缓冲属于主流工程做法，当前保护开关不是多余；但 350 ms 需要同栈 ASR、端点/投机与 TTS 首块联合优化，而不是回退安全开关。
5. **资源与打断**：C 五批次最低可用内存 ≥2614 MiB、最高温 ≤79.59 °C、最大新增交换 ≤0.25 MiB，全部进程回收并通过安全门禁；打断/取消 `cutC60` 发送→确认 **3.3 ms**，前 17 段完整，后续追问首声 709.3 ms。
6. **A 侧限制**：原始 A 无法完成整机矩阵；所有 A 数据均为 Ah 代理，不得表述为原始 A 本体实测或提升倍数。

## 5. 证据文件

- 完整报告：[REPORT-2026-1221-NX-A-vs-C.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1221-NX-A-vs-C.md)
- 候选 C 定义：[C_DEFINITION.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final64/C_DEFINITION.md) · [J60.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J60.json)
- 全量快照：[cFinal/index.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinal/index.md) · [results.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinal/results.json)
- 时钟复算：[cFinalClock/report.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalClock/report.md)
- 识别转写：[cFinalASR/report.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalASR/report.md)
- A/C 详细对照：[cFinalAC/report.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalAC/report.md) · [summary.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalAC/summary.json)
- 打断测试：[cutC60/cancel.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/cutC60/cancel.json)

## 6. 附：飞书 12 条测试集 A / B / C 对照与飞书文档 NX 结果

完整报告：[REPORT-2026-1221-NX-FEISHU12-ABC.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1221-NX-FEISHU12-ABC.md)。测试集为飞书文件夹 `语音测试集_12条` 的本地 12 个 WAV（与 `questions.txt` 一致），NX 同一连续 WebSocket 会话跑完 12 轮；飞书文档 NX 数据为另一套栈（SenseVoiceSmall + Qwen3.5-2B + Fun-CosyVoice3-0.5B，overlap HTTP/SSE，12-09 验收口径），**只能做端到端方向性对照，不能直接相减**。

| 指标 | A（Ah 代理） | B（基线） | C（Joint60） | 飞书 NX 不开 TRT | 飞书 NX 开 TRT |
|---|---:|---:|---:|---:|---:|
| 首段语音（末音→可听）均值 / 最慢 ms | 1171.4 / 1939.2 | **959.4 / 2162.7** | 1201.1 / 2213.0 | 2140 / 2540 | 1620 / 1930 |
| 播放停顿 单轮均值 / 最长 s | 3.052 / 2.073 | 0.693 / 3.286 | **0.122 / 0.597** | 0.083 / 0.26（5/12） | **0 / 0（0/12）** |
| 长断流（>300 ms）轮数 | 12/12 | 3/12 | **2/12** | — | 0/12 |
| 累计断流 s | 36.62 | 8.32 | **1.46** | — | — |
| 全部语音合成完均值 / 最慢 s | 13.47 / 39.13 | 5.12 / 8.57 | 4.42 / 8.66 | 5.33（均值） | 4.38（均值） |
| 回答长度均值（字符） | 42.8 | 23.2 | 21.5 | 33 字 | 35 字 |
| ASR 均值 ms | 237.9 | 246.1 | 239.9 | 165 | 162 |
| LLM 首 token 均值 ms | 205.7 | 115.6 | **77.9** | 204 | 205 |
| 对话期最低可用内存 GiB | 3.03 | 2.86 | 3.08 | 4.2 GB | 4.1 GB |
| 会话/历史 | q07 拆分重连，q10 历史错 | q10 历史错 | **q10 历史正确，0 compromised** | 0 错误 | 0 错误 |

- 原始 A 也在该 12 条集尝试过（`t12-a-orig`）：完成任何一轮前可用内存降到 2003 MiB < 2150 MiB 触发安全停止，无法完成 12 轮；A 侧对照使用 Ah 代理。
- C 的 12 条集尾延迟来自 q02/q10 的 TTS onset 重试（TTS 首块 1502/1225 ms）；B 的首段语音均值更快，但 q02/q03 单次断流 3.29/1.93 s 且 q10 历史回答错误。
- 证据：[runs/t12-ah/voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-ah/voice.jsonl) · [runs/t12-b/voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-b/voice.jsonl) · [runs/t12-j60/voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j60/voice.jsonl) · [飞书文档提取](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final61/feishu_doc_extract.txt)
