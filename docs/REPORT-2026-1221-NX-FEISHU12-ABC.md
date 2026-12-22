# Orin NX 飞书 12 条测试集：原始版本 / 第二轮版本 / 第三轮版本 实测与优化复核（2026-12-21）

> 设备：Jetson Orin NX 16 GB（MAXN_SUPER）· 测试集：飞书文档配套 `语音测试集_12条`（12 个 WAV + `questions.txt`，本地副本 `/Users/wwxq/Downloads/语音测试集_12条/`，总长 28.56 s）· 方式：NX 隔离端口、连续 WebSocket 会话一次跑完 12 轮，每版独立启动进程。本次**只测飞书 12 条用例**，未跑 110 条回归。
> 对照文档：飞书《Jetson 本地语音助手 v1.3 全链路测试报告》NX 16GB 第 5 节（[原文提取](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final61/feishu_doc_extract.txt)）。
> 本轮更新：按“所有用户问题必须走 LLM”的新规范，第三轮历史基线 `Joint65` 的 q02 本地计算已判定不合规；当前合规候选为 `Joint67`（`Joint66` 为去预缓冲激进实验）。同时完成 TTS 无 EOS/精度排查与第 3 轮等待优化复核。**当前 TTS INT8 仍不是 SOTA，第三轮也仍不是已证明的最终形态。**
> **后续更新（2026-12-21）：** 最终候选 `Joint77` 已在本 12 条上将播放停顿降至 **0/0（0/12 轮）**、36/36 原生 TTS 完成、12/12 走 LLM，首声均值 **886.8 ms（最慢 1128.5 ms，已含输入尾静音；不含输入尾静音的 `voice_ms` 均值/最慢为 644.3 / 897.8 ms，仅作诊断）**、全合成 **4.18 s**；详见 [REPORT-2026-1221-NX-FEISHU12-J77.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1221-NX-FEISHU12-J77.md)。本文件保留原始/第二轮/Joint67 与飞书对照的历史记录。

## 1. 版本定义

| 版本 | 定义 / 应用与配置 | 运行 | 说明 |
|---|---|---|---|
| **原始版本** | 原始 A：`apps/A` + 12-15 备份库（`backup_sota_20261215` 的 LLM/TTS/ASR）+ 基线配置 | `t12-orig3`（临时关闭 2150 MiB 门限后完成；测试后已恢复） | 最低可用内存 **1.82 GiB（1867.6 MiB）**，低于 2150 MiB 门限；测试后已恢复 `guard.py` |
| **第二轮版本** | 2026-12-17~18 `ab3` 单问天气测出 **351.9 ms** 的旧版 B：`apps/Round2` + `R2.json`（`GW_LLM_TEMPERATURE=0.7`）；旧固定 `vad_hangover`（12 帧 × 16 ms ≈ 192 ms）、`VAD_SPEC_TURN=1`、`LLM_STOP_DURING_TTS=1`、TTS `MAX_WINDOW=3`/`STREAM_FRAMES=2` | `t12-r2` | 旧 351.9 ms 为暖态单问天气旧协议，与本次 12 条自动端点口径不同 |
| **第三轮历史基线（Joint65）** | `apps/Joint65` + `J65.json`：语义端点（question 12 / request 40 / neutral 46 / open 80）、`EDGE_TTS_PREBUFFER_MS=150`、`STREAM_FRAMES=2`、`LLM_RESUME_AUDIO_MS=0`、`TTS_RETRY_ABORT_MS=440` | `t12-j65` | 历史综合最佳；但 **q02 走 `local_calculation`**，不符合新 LLM-only 规范，不能再作为交付候选 |
| **第三轮新规范候选（Joint67）** | `apps/Joint67` + `J67.json`：在 `Joint65` 基础上去掉本地计算/no-tool 路由（`self._calc=None`、`self._no_tool=None`、配置 `GW_LOCAL_CALC=0`/`GW_NO_TOOL_REPLY=0`），`EDGE_TTS_PREBUFFER_MS=150`、`STREAM_FRAMES=2`、`VAD_TEXT_REQUEST_FRAMES=32`、`VAD_TEXT_NEUTRAL_FRAMES=36`，保留 `I8_GRID=32`/`BF16_GRID=8`，新增 TTS 精确优化 `PB16` + `PBG2` | `t12-j67` | 当前 **LLM-only 合规候选**；12/12 走 LLM；仍非最终形态（见 §5.2） |
| **第三轮激进实验（Joint66）** | `apps/Joint66` + `J66.json`：同 `Joint67`，但 `EDGE_TTS_PREBUFFER_MS=0`、`STREAM_FRAMES=3` | `t12-j66` | 普通轮首声更快，但播放停顿明显回退；保留为对照证据，不建议交付 |
| **飞书文档 NX 16GB** | 飞书 v1.3 标签 `28faa98`：SenseVoiceSmall ONNX CPU + Silero VAD v5；Qwen3.5-2B Q4_K_M（llama.cpp GPU）；Fun-CosyVoice3-0.5B（PyTorch+CUDA+TRT flow）；overlap HTTP/SSE | 文档第 5 节 | 模型/栈/协议/音频生成方式均不同，只做端到端方向性对照 |

> **命名说明：** 旧报告里的 A 是 Ah 代理、B 是生产基线（`apps/B` + `B.env`），均不是本表的「原始版本 / 第二轮版本」；旧报告里的 C 是 Joint65，即本表的第三轮历史基线。

## 2. 主对照表（只保留飞书文档表中的指标）

| 指标 | 原始版本（原始 A） | 第二轮版本（351.9 ms 旧版 B） | 第三轮版本（Joint67，LLM-only 合规候选） | 飞书 NX 不开 TRT flow | 飞书 NX 开 TRT flow |
|---|---:|---:|---:|---:|---:|
| 首段语音（均值 / 最慢，即我们口径 TTFA） | 1503.4 / 2078.4 ms | **775.1 / 947.9 ms** | 954.1 / 1246.2 ms | 2.14 / 2.54 秒 | 1.62 / 1.93 秒 |
| 播放停顿（均值 / 最长） | 2.560 / 1.186 秒（12/12 轮） | **0.008 / 0.061 秒（12/12 轮）** | 0.064 / 0.256 秒（4/12 轮；无 >300 ms 单次） | 0.083 / 0.26 秒（5/12 轮） | **0 / 0（0/12 轮）** |
| 全部语音合成完（均值） | 11.39 秒 | 11.36 秒 | **4.48 秒** | 5.33 秒 | **4.38 秒** |
| 回答长度（平均） | 32.0 字 | 42.8 字 | 23.6 字（纯中文 21.7 字） | 33 字 | 35 字 |
| ASR 耗时（均值） | 482.1 ms | 245.1 ms | 245.6 ms | 165 ms | 162 ms |
| LLM 首 token（均值） | 270.8 ms | 86.5 ms | **69.0 ms**（n=12） | 204 ms | 205 ms |
| 系统可用内存（对话期间最低） | 1.82 GiB（1867.6 MiB，临时关门限） | 2.82 GiB | **3.04 GiB** | 4.2 GB | 4.1 GB |
| 功能验收 | 不通过（2 次 barge、q11 ASR 拆分、q10 历史错、q06 身份错） | 不通过（2 次 barge、q07 后 4 轮 compromised、q10 历史错、q06 身份错） | **0 error / 0 compromised / ASR 12/12 / 0 拆分 / 0 barge / q10 正确 / LLM-only 12/12**；停顿见上 | 全部通过，0 错误 | 全部通过，0 错误 |

**口径说明：**

- **首段语音 = 常规 TTFA**：输入最后一个活动语音采样 → 客户端首个可听活动窗（10 ms 窗 RMS > 1%，按收包时间线排播；不含物理声卡/扬声器/麦克风延迟）；已加回该条输入尾静音（12 条尾静音 100–510 ms）。即 `voice_ms`（输入文件末尾 → 首个可听活动窗）加回输入尾静音；主表不再单列网关 TTFA、P50/P95 等额外指标。
- **播放停顿**：单轮断流总时长（`stall_ms`）均值 / 最大单次断流（`worst_ms`）；客户端收包时间线只要有 >0 ms 空档即计入（毫秒级抖动也严格计入），括号为有断流轮数。飞书“0/0”是其自身口径，不能直接等同。
- **全部语音合成完**：输入最后一个活动语音采样 → 最后一个 PCM 包到达客户端（已加回该条输入尾静音，由收包时间线重建）；回答长度不同时不能直接比较。
- **阶段指标**：ASR、LLM 首 token 来自网关 `metrics`；与飞书定义/栈不同，仅作方向性对照。
- **内存**：本表取 `voice12.py` 对话阶段 `memory.tsv` 最低 `MemAvailable`；飞书测试前停掉了 `llama-qwen.service`（约 6.9 GB），本机环境不同。
- 飞书表中的 TTS 单独合成 RTF、flow 耗时、语音 token 生成、LLM 单独生成速度、进程常驻内存、TTS 冷启动本轮未测，故未列入。

> **第三轮口径提示：** 主表采用 `Joint67`，因为 `Joint65` 的 q02 本地计算违反新规范。`Joint65` 历史数值（首声 922.6/1236.6 ms、停顿 0.004/0.027 s、全合成 3.97 s、回答 21.5 字）仅作优化前后对照，见 §5.2。

## 3. 逐轮明细（Joint67 当前候选；首段语音 / 停顿累计 / 最长单次 ms）

| 轮 | 原始版本 | 第二轮版本 | 第三轮 Joint67（LLM-only） | 备注 |
|---|---:|---:|---:|---|
| q00 | 1522.8 / 2686.4 / 1024.3 | 716.4 / 3.7 / 3.7 | 1198.8 / 0.0 / 0.0 | 原始首轮 2.69 s 断流；Joint67 0 断流 |
| q01 | 1654.6 / 3154.4 / 896.0 | 769.7 / 3.4 / 3.4 | 979.5 / 0.0 / 0.0 | Joint67 request 阈值 40→32，trigger sil=32 |
| q02 | 1417.6 / 1606.5 / 554.5 | 805.6 / 4.0 / 4.0 | 750.8 / 267.1 / 137.3 | **Joint67 改走 LLM**（「一加一等于二，这是数学的基本规则。」）；首句分割出 160/30/25 ms 小块，预缓冲耗尽导致两段断流 |
| q03 | 1445.4 / 4045.7 / 1105.7 | 722.3 / 4.4 / 4.4 | 870.4 / 0.0 / 0.0 | 原始最大单次断流 1.106 s |
| q04 | 2078.4 / 3377.0 / 1031.6 | 947.9 / 4.5 / 4.5 | 896.1 / 488.3 / 256.1 | **TTS retry**：clause2「营造舒适睡眠环境！」no-onset / BrokenPipe 重试 + 分句边界空档 |
| q05 | 1319.7 / 4109.2 / 1186.5 | 767.7 / 1.8 / 1.8 | 915.0 / 0.0 / 0.0 | 原始 3 条截断告警；第二轮笑话 62 字、末包 30.6 s |
| q06 | 1262.6 / 1864.4 / 558.4 | 700.1 / 2.0 / 2.0 | 810.3 / 10.3 / 5.5 | 原始/第二轮答 DeepSeek；Joint67 neutral 阈值 46→36（sil=36） |
| q07 | 1149.1 / 2763.1 / 638.1 | 655.4 / 1.6 / 1.6 | 745.8 / 1.4 / 1.4 | 原始/第二轮固定 hangover 在「夏天。」后误切；Joint67 整句识别、0 barge |
| q08 | 1478.2 / 2303.6 / 632.7 | 786.4 / 2.5 / 2.5 | 898.8 / 0.0 / 0.0 | 第二轮 q07 重连后 compromised；Joint67 正常 |
| q09 | 1350.3 / 2322.0 / 953.0 | 671.9 / 3.8 / 3.8 | 1033.4 / 0.0 / 0.0 | 无停顿，但首句 `tts_first=468.8 ms` 离群 + clause3「保持生活充实！。」retry 1 次，TTFA 627.6 ms |
| q10 | 1861.4 / 1566.5 / 541.1 | 931.7 / 1.0 / 1.0 | 1104.8 / 0.0 / 0.0 | 原始答 q02、第二轮答 q08；Joint67 正确答「今天适合去公园散步吗？」 |
| q11 | 1500.7 / 919.5 / 467.3 | 825.9 / 64.6 / 61.4 | 1246.2 / 0.0 / 0.0 | 原始/第二轮误拆两段并 barge；Joint67 整句「谢谢你，再见。」、0 断流（尾静音 510 ms 抬高首段口径） |

> Joint67 严格口径：4/12 轮有断流（q02 267.1 ms、q04 488.3 ms、q06 10.3 ms、q07 1.4 ms），最大单次 256.1 ms，无 >300 ms；所有 ms 级抖动均计入。ASR 12/12 整条一致、0 拆分。

## 4. 原始版本实测（临时关闭 2150 MiB 门限一次）

- 早先两次正常 guard 下尝试（`t12-a-orig` 最低 2003 MiB、`t12-orig2` 最低 2064 MiB）均因低于 2150 MiB 在完成任何一轮前被中止，无 `voice.jsonl`。
- 按您要求临时关闭门限一次：仅移除 `guard.py` 中 `m < 2150*1024` 条件，保留 swap 增长 >64 MiB、温度 >85°C、超时 >5400 s、磁盘余量 <8 GiB、`STOP` 文件等保护；运行 `A t12-orig3`，12/12 轮完成，exit_code=0。测试后已恢复 `guard.py`。
- 实测最低可用内存 **1867.6 MiB（1.82 GiB）**，低于门限 282 MiB；swap 增长 0 KiB，最高温度 74.9°C，无 OOM。
- 结果：首段语音 1503.4/2078.4 ms；播放停顿 2.560/1.186 s（12/12 轮）；全合成 11.39 s；回答 32.0 字；ASR 482.1 ms；LLM 首 token 270.8 ms。
- 质量：q07 固定 hangover 误切并 barge（丢失「夏天。」，ASR 11/12）、q11 拆分并 barge（末轮 session compromised 事件）、q10 历史错答「一加一等于几？」、q06 答「我是 DeepSeek」、TTS 3 条 `no EOS` 截断告警（q05）。
- 证据：[t12-orig3.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/t12-orig3.log) · [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-orig3/voice.jsonl) · [memory.tsv](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-orig3/memory.tsv)

## 5. 结论与专项核查（汇报口径）

### 5.1 三版核心结论

1. **原始版本最差**：临时关门限后完成 12 轮，但首声最慢、12/12 轮断流（2.560/1.186 s）、全合成 11.39 s、2 次 barge、q07 丢首段、q11 拆分、q10 历史错、q06 身份错，最低可用内存 1.82 GiB。正常 guard 下无法完成 12 轮。
2. **第二轮版本首声最快但不适合交付**：TTFA 775.1/947.9 ms，但固定 192 ms 端点导致 q07/q11 误切并触发 2 次 barge，q07 后 `session compromised` 4 轮，q10 历史错，q06 答 DeepSeek；回答平均 42.8 字、全合成 11.36 s；TTS 出现 9 条 `no EOS ... truncated (runaway guard)` 告警（q05 单轮末包 30.6 s）。其首声优势主要来自更早的固定端点，不是后端更快。
3. **第三轮历史 Joint65 综合表现最好但已不合规**：TTFA 922.6/1236.6 ms、停顿 0.004/0.027 s（4/12 毫秒抖动）、全合成 3.97 s、回答 21.5 字、最低内存 3.20 GiB、0 error/0 compromised/0 拆分/0 barge/q10 正确；但 **q02 走本地计算 `等于二。`（未调用 LLM）**，按“所有问题必须走 LLM”的新规范不能继续作为交付版。
4. **第三轮新规范候选 Joint67**：12/12 走 LLM，q02 改为 LLM 回答「一加一等于二，这是数学的基本规则。」；0 error、0 compromised、ASR 12/12、0 拆分、0 barge、q10 正确、最低内存 3.04 GiB。代价是 q02 回答变长且出现 267.1 ms 断流，q04 因 TTS 重试/no-onset 出现 488.3 ms 断流，TTFA 均值 954.1 ms 反而慢于 Joint65 历史值（922.6 ms）；`q09` 首句 TTS 468.8 ms 离群也拉高长尾。**它只是“合规 + 可用”的当前候选，不是最终形态。**
5. **与飞书 NX 文档仅做方向性对照**：Joint67 TTFA 954.1/1246.2 ms 低于飞书不开 TRT 的 2.14/2.54 s 和开 TRT 的 1.62/1.93 s；播放停顿 0.064/0.256 s 与飞书不开 TRT 的 0.083/0.26 s 接近，但不如飞书开 TRT 的 0/0；全合成 4.48 s 与飞书 5.33/4.38 s 接近，但 Joint67 回答更短（23.6 字 vs 33/35 字），不能直接比较；ASR 245.6 ms 慢于飞书 162–165 ms；LLM 首 token 69.0 ms 优于飞书 204–205 ms。**模型、协议、音频生成、计时起点、回答长度、停顿口径均不同，不能相减或宣称全面领先。**

### 5.2 第三轮做了哪些优化、为什么还没到最终形态

| 诊断指标（不进飞书主表） | Joint65 历史（q02 本地计算） | Joint66 激进实验（LLM-only） | Joint67 平衡候选（LLM-only） |
|---|---:|---:|---:|
| 首段语音均值 / 最慢 ms | 922.6 / 1236.6 | 920.7 / 1395.0 | 954.1 / 1246.2 |
| 播放停顿均值 / 最长 s | **0.004 / 0.027**（4/12） | 0.077 / 0.306（7/12，1 轮 >300 ms） | 0.064 / 0.256（4/12，0 轮 >300 ms） |
| 全部语音合成完均值 | 3.97 s | 4.49 s | 4.48 s |
| 回答长度均值 | 21.5 字 | 23.6 字 | 23.6 字 |
| ASR / LLM 首 token 均值 | 246.1 / 76.1 ms（n=11） | 241.1 / 70.9 ms（n=12） | 245.6 / 69.0 ms（n=12） |
| 最低可用内存 | 3.20 GiB | 3.02 GiB | 3.04 GiB |
| TTS 重试 / 长尾 | 0 显式重试 | 3 次（q04 c2、q09 c0/c3） | 2 次显式（q04 c2、q09 c3）+ q09 首句 468.8 ms |
| 功能 | 0 error，但 q02 本地计算违规 | 0 error，但停顿 7/12 轮回退 | 0 error、LLM-only，但停顿集中在 q02/q04 |

**参数变化：**

- `Joint66`（激进）：`EDGE_TTS_PREBUFFER_MS=0`、`STREAM_FRAMES=3`、`REQUEST/NEUTRAL=32/36`、`PB16` + `PBG2`、LLM-only 硬关闭。
- `Joint67`（平衡）：恢复 `EDGE_TTS_PREBUFFER_MS=150`、`STREAM_FRAMES=2`，保留 `REQUEST/NEUTRAL=32/36`、`PB16` + `PBG2`、LLM-only 硬关闭。
- `Joint65`（历史）：`EDGE_TTS_PREBUFFER_MS=150`、`STREAM_FRAMES=2`、`REQUEST/NEUTRAL=40/46`，无 `PB16/PBG2`，且当时未硬关闭本地计算。

**实测归因（结合业界主流做法）：**

1. **语义端点/降低固定等待阈值只能解决一部分问题。** Joint67 把 request 40→32、neutral 46→36 后，`trigger` 的 `sil` 确实下降（q01 request sil=32 vs Joint65 sil=40；q06/q11 neutral sil=36 vs 46），q06 首声从 621.6→540.3 ms（−81.3 ms），q00/q03/q07/q10 也有 15–30 ms 改善；但 `spec_adopt=1`、`spec_waste=0` 表明投机 ASR→LLM→TTS 在 `turn_end` 前已经启动，`turn_end` 提前主要减少 `spec_lead_ms`，并不等价于等量降低绝对首声，q01/q11 甚至因分句/TTS 波动略慢。这符合业界“语义端点/转轮检测 + 提前投机启动”的方向：**阈值本身不是唯一瓶颈，必须和下游流式节奏一起优化。**
2. **直接去掉预缓冲并不免费。** Joint66 去 `PREBUFFER=0` 并改 `STREAM_FRAMES=3` 后，普通轮首声明显下降（如 q00 voice 888.4→732.7 ms、q03 666.6→522.9 ms、q06 621.6→485.1 ms、q08 746.4→629.2 ms，约 −120~155 ms），均值仍 920.7 ms；但断流从 4/12 轮到 7/12 轮、最大 306.4 ms。原因是 TTS 输出是突发分块（首块约 160–190 ms、后续小块/重试 gap），没有预缓冲 cushion 后立刻 underrun；q04/q09 又叠加 no-onset/BrokenPipe 重试。行业做法不是简单去 buffer，而是 **小的首包 + 稳定后续窗口 + 自适应 jitter buffer/overlap**，需要逐块时延模型和 stall 门限共同约束。
3. **Joint67 的停顿来自两类不同问题：** q02 是 LLM 回答首句「一加一等于二」被切出 160/30/25 ms 小块，150 ms 预缓冲在首块后只剩约 60 ms，随后两段空档合计 267.1 ms；q04 是 clause2「营造舒适睡眠环境！」首次尝试 no-onset，网关中止后 worker 报 BrokenPipe，再重试成功，叠加分句边界空档造成 488.3 ms（最大单次 256.1 ms）。q09 没有停顿，但首句 `tts_first=468.8 ms` 离群和 c3 重试把 TTFA 拉高。
4. **TTS 速度/稳定性是当前首声与长尾的硬约束。** TTS 正常首块中位约 142 ms，但会因文本/分句触发 no-onset、重试、首块离群（q04 303.6 ms、q09 468.8 ms、q10 301.2 ms）。仅调端点或预缓冲不能根治，需要 §5.5/§5.6 的 TTS 精度与内核优化。
5. **结论：** Joint67 是当前 LLM-only 合规候选，但不是“最终形态/已证明最优”；下一步优先级应是 **TTS 精度/内核/codec 吞吐 → 流式分块与自适应 jitter buffer → 语义端点/投机策略回归（含 110 条）**，而不是继续单向下调端点 timer。

### 5.3 为什么第三轮历史上比第二轮 TTFA 慢

- **不是后端变慢，而是端点判定更保守。** 第二轮固定 12 帧 `vad_hangover`（约 192 ms 静音就切句）；第三轮 `VAD_TEXT_ENDPOINT=1` 先等临时 ASR 文本分类（question 12 / request 32–40 / neutral 36–46 / open 80 帧），避免句中停顿误切。
- **诊断拆解（不进主表）：** 第二轮约 49 ms 端点等待 + 417 ms 判定后首包；Joint65 约 320 ms + 341 ms，即端点多等约 0.27 s，判定后首包反而快约 0.08 s。Joint67 仍保持语义端点，投机提前启动使 `spec_lead_ms` 变化，但绝对首声仍受 TTS 首块与重试影响。
- **飞书 12 条确实以干净短单句为主**，没有噪声/回声/真实打断/长回答等大 case 场景，第三轮面向大回归的语义端点、barge 回滚、历史提交、回声/噪声防护、长句分句、TTS 重试/鲁棒流式在这里大多只体现为正确性/稳定性，不一定转化为 TTFA 优势。
- **但飞书 12 条并非完全没有断句风险**：q07（「夏天」后约 290 ms 停顿）和 q11（「谢谢你」后约 440 ms 停顿）带句中停顿。第二轮 192 ms 固定 hangover 落在停顿内误切，导致 q07 barge/重连、q08–q11 compromised、q10 历史错 q08；q11 再拆分并 barge。第三轮这两条整句识别、0 barge、q10 正确。
- **关于此前「336 ms」：** 单次静音没有 336 ms；旧阈值正确值是 192 ms，q07 句中停顿约 290 ms。第二轮从首段 `asr_final` 到第二段 `asr_final` 约 2.19 s 是「误切→barge/重连→后段重新识别」的整链路耗时，不是音频静音长度。Joint67 最大单次断流 256 ms，没有 336 ms 播放间隔。

### 5.4 LLM-only 强制规范与验证

- **代码硬关闭：** `Joint65`/`Joint66`/`Joint67` 的 `gateway/session_orchestrator.py` 已固定 `self._calc = None`、`self._no_tool = None`；`GW_LOCAL_CALC`、`GW_NO_TOOL_REPLY` 在 `J65/J66/J67.json` 均为 `0`。仅保留打断/状态协议应答（如 barge ack），不回答用户问题。
- **项目规范：** 根目录 [AGENTS.md](file:///Users/wwxq/Documents/ApxInf_December/AGENTS.md) 与 [devlocal/nx-eval/AGENTS.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/AGENTS.md) 已写明所有用户问题必须走 LLM；[check_llm_only.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/check_llm_only.py) 检查活动配置/网关，并支持 `--run <voice.jsonl>` 校验逐轮字段。
- **验证结果：**
  - `python3 devlocal/nx-eval/check_llm_only.py --run .../t12-j67/voice.jsonl .../t12-j66/voice.jsonl`：**通过，两个运行均 12/12 轮走 LLM 路径**（`llm_ttft_ms` 非空 + `llm_usage` 存在，无 `reply_source=local_*`/`llm_generated=false`/`calculation_op`）。
  - 对 `t12-j65/voice.jsonl` 运行同一检查会准确报出 `q02: reply_source=local_calculation, llm_generated=false, calculation_op=add`，证明历史违规已被识别。
  - **实际回答验证：** Joint66/Joint67 q02 回答「一加一等于二，这是数学的基本规则。」（15 字；含标点 17 字符），`llm_ttft_ms=54.58 / 60.58 ms`，`llm_usage` 完整；不再是 Joint65 的「等于二。」3 字本地直答。其余 11 轮同样有 `llm_ttft_ms`/`llm_usage`。
- **口径提醒：** 正常 LLM 路径不会输出 `llm_generated=true`（只有本地路径显式写 `llm_generated=false` 和 `reply_source=local_*`）；因此“证明走了 LLM”应看 `llm_ttft_ms` + `llm_usage` 且无 local 标记，不能要求不存在的 `llm_generated=true`。

### 5.5 TTS 无 EOS / 精度排查（问题存在，已定位主因，尚未在运行版修复）

**复现与对照探针：** 在 NX 上用同一生产 TTS 库（md5 `488dd74af3d8d9bc00420d267f2f4de0`，未改动）测试 9 条历史上直连失败句 + 2 条正常句，对比：
- `int8`：现有 `Qwen3-TTS-12Hz-1.7B-int8` + W8A8 动态激活量化；
- `bf16deq`：把同一份 INT8 权重反量化回 BF16（`q*scale` 舍入后的近似权重，**不是原始 FP/BF16 checkpoint；无外网、无原始 FP 权重**），只为移除每行动态激活量化，做代理对照。

| 句子 | INT8 frames / complete / active5 ms | BF16-deq frames / complete / active5 ms | 结论 |
|---|---:|---:|---|
| h_story01 | 240 / False / 0 | 240 / False / 16570 | 变有声但仍不吐 EOS（240 帧截断） |
| h_entity01 | 120 / False / 5 | **32 / True / 2325** | 修复 |
| h_daily02 | 120 / False / 0 | 120 / False / 0 | 仍失败 |
| h_story02 | 240 / False / 0 | **94 / True / 5795** | 修复 |
| h_pause02 | 200 / False / 0 | **57 / True / 3340** | 修复 |
| h_story03 | 240 / False / 0 | **86 / True / 5585** | 修复 |
| h_pause03 | 214 / False / 1455 | 214 / False / 12390 | 仍有声但不吐 EOS（截断） |
| h_pause04 | 164 / False / 0 | 164 / False / 0 | 仍失败 |
| h_neg04 | 149 / False / 5 | **40 / True / 2570** | 修复 |
| h_num02（对照） | 57 / True / 2225 | 40 / True / 2285 | 正常句也发生帧数漂移 |
| h_short03（对照） | 8 / True / 295 | 7 / True / 305 | 正常句也发生帧数漂移 |

**结论：**

1. **9 条直连失败中 5 条被去激活量化修复**，说明动态 W8A8 的 per-row 激活量化/累加精度是主因之一；源码 `crates/apxinf-model/src/qwen3_tts/int8_ckpt.rs` 使用每行 `amax/127` 动态激活量化 + I32 累加，目前没有提高激活精度的环境开关。
2. **4 条仍失败**（h_story01/h_daily02/h_pause03/h_pause04），说明权重量化舍入、文本/音色包等仍有影响；正常对照句也出现帧数漂移（57→40、8→7），INT8 与 BF16 行为不完全等价。
3. `bf16deq` 模型更大（talker 约 3.83 GB）、更慢，且仍 4/9 失败，**不能作为部署方案**；生产运行库未改动，也没有把精度修复冒充已交付。
4. **生产网关靠鲁棒流式兜底：** 分句 + 起音确认 + no-onset 重试（`TTS_ROBUST_STREAM=1`、`TTS_LATE_ONSET_RETRY=1`、`TTS_RETRY_ABORT_MS=440`、`TTS_TAIL_ABORT_MS=600`、`TTS_CONFIRM_ONSET=1`、`TTS_FAST_ONSET=1`）。此前 `clause09CapP` 压测为 66 attempts / 48 complete / 18 retries / 0 tail truncation。飞书 12 条上 Joint65 0 重试；Joint66 3 次（q04 c2、q09 c0/c3）；Joint67 2 次显式（q04 c2、q09 c3）+ q09 首句 468.8 ms 离群。BrokenPipe 是网关主动中止坏尝试后关闭本地 socket，不是断网。
5. **未完成：** 尚未做混合精度/更高精度激活 kernel 的修复与质量门禁（PCM parity、ASR、客观音频指标、无 EOS 回归），不能称为已修复。

### 5.6 TTS 是否 SOTA：明确不是

- **现有 INT8 TTS 不是 SOTA。** 依据此前同板报告 [REPORT-2026-1218-NX-tts-single-model.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1218-NX-tts-single-model.md)（同库 md5 `488dd74af3d8d9bc00420d267f2f4de0`）：warm p50 RTF 0.665/0.646/0.639/0.639（短/中/长/超长），距离同 harness 理想 composite floor 约 0.50–0.51 还有约 24% 空间；talker/predictor 约 80–81% 为 weight-bound；prefill 占 52–66%；codec 耗时是 composite floor 的 3.07–3.35 倍，有效/填充效率仅 0.26–0.33。
- **已验的精确环境优化（不改数值）：** `APXINF_QWEN3TTS_PREFILL_BUCKET=16` + `APXINF_TTS_I8_GRID=32` + `APXINF_TTS_BF16_GRID=8` + `APXINF_TTS_PREFILL_GRAPH_BUCKETS=2`（PB16+PBG2）在 4 个代表文本上 **PCM 逐字节一致**，总耗时 1211.4/2864.0/4712.2/8585.3 ms vs base 1227.0/2902.1/4750.7/8679.3 ms（约 −0.8%~−1.3%）；超长首块 88.54→82.12 ms（−7.25%），prefill 42.67→36.71 ms；PBG2 增加约 64.6 MB（PB16 约 +13.8 MB）。Joint66/Joint67 已采用这套环境优化，但这只带来约 1% 级改善，**不能把 INT8 称为 SOTA**。
- **已否决/未采用：** codec overlap 模式 1–5 总耗时基本不变；`QK_PACK=1` 中性；`GEMV_TILED` 更慢；`m23c4` codec 快 19–25% 但 SNR 16–26 dB；`c4` codec 总耗时 −1.1%~−1.5% 但 SNR 43–45 dB 且非逐字节一致；`b6/b7/bfine` 有内存风险（bfine MemAvailable 1.92 GiB）；W8A8 predictor 虽使 pred/f 29.8→19.4 ms、长句总耗时 −21.7%，但 PCM 严重漂移（短句 SNR −1.88 dB/corr 0.09，长句 −2.63 dB/corr 0.033），默认关闭。
- **要真正到 SOTA 需要：** talker/predictor 混合精度与更快 kernel（含更高精度激活）、codec 融合/减少 padding、校准/音色包与权重质量修复，以及 EOS/完成率门禁；不是改一个环境变量可完成。

### 5.7 回答长度与「全部语音合成完」差异

- **回答长度：** Joint67 平均 **23.6 字**（纯中文 21.7 字），Joint65 历史 21.5 字（纯中文 19.6），原始 32.0 字，第二轮 42.8 字，飞书 NX 33/35 字。三版同一 MiniCPM5-2B-int8、同一默认系统提示词，未开 `GW_VOICE_BRIEF`/`GW_SPEECH_STYLE`；差值来自：
  1. `GW_LLM_TEMPERATURE=0` 贪心解码（原始/第二轮 0.7 随机采样波动大，第二轮 q08/q09 各 90/91 字）；
  2. Joint65 的 q02 本地直答仅 3 字；Joint67/Joint66 改走 LLM 后 q02 为 15 字（这是新规范要求的必要变化）；
  3. completion tokens 总计：原始 270、第二轮 342、Joint65 172、Joint67/Joint66 188；剔除 q02 后第三轮仍明显少于原始/第二轮。
- **全部语音合成完：** 是「输入末音 → 最后一个 PCM 包到达」，随回答音频时长增长，也会被 TTS `no EOS` 截断显著拉长：
  - 原始 11.39 s：q05 单轮 39.52 s（3 个 clause 全 `no EOS`，音频 37.44 s）；剔除 q05 后 8.83 s。
  - 第二轮 11.36 s：q05 单轮 30.77 s（4 个 clause 全 `no EOS`）；q08/q09 各 15.65/15.07 s（90/91 字正常语速）；共 9 条告警；剔除 q05 后 9.60 s。
  - Joint67 4.48 s：回答更短（23.6 字）、0 条 `no EOS`；q04/q09 有 TTS 重试，q09 首块离群。
- **不能直接拿 4.48 s 对比飞书 5.33/4.38 s：** Joint67 约 **0.190 s/字**，飞书不开/开 TRT 约 **0.162 / 0.125 s/字**，第二轮 0.266、原始 0.356；若按飞书 33/35 字粗估，Joint67 全合成约 6.3 s。飞书文档也注明 v1.3 回答偏短会让「全合成完」和「播放停顿」偏乐观。

## 6. 局限

- 每组仅一次 12 轮（飞书 NX 每组也一次，首段语音约 0.1 s 波动）；样本量小，且 TTS 的 no-onset/重试具有随机性（Joint65 0 次 vs Joint66/67 2–3 次）。
- Joint65 历史 q02 为本地计算，与 Joint66/Joint67 的 LLM q02 工作负载不同；主表采用 Joint67 合规口径，不能把 954.1 vs 922.6 ms 简单当作纯优化退化。
- TTS 精度探针为反量化近似权重（`q*scale`）代理，不是原始 FP checkpoint；只能证明“移除动态激活量化能修复 5/9 直连失败”，不能替代正式混合精度方案。
- 本测试首段语音/断流由客户端收包时间线重建，不含实体声卡/扬声器/麦克风延迟和人工听感；飞书文档为完整验收套件口径；毫秒级空档（<27 ms）被严格计入 `stall_ms`。
- 飞书 12 条音频由 `tests/make_test_audio.py` 生成，文档无附件；本次用飞书文件夹 `语音测试集_12条` 本地副本，未验证与飞书 NX 当时音频逐字节一致。
- 第二轮 351.9 ms 来自暖态单问天气旧协议（`input_zh_weather.wav` + 固定 500 ms 尾静音 + `explicit_eos`、旧固定 hangover、旧回复 42 字），与本次自动端点不同，不能直接相减。
- 原始版本 12 轮数据在临时移除 2150 MiB 门限后跑出（最低 1867.6 MiB、swap 增长 0、最高 74.9°C）；正常门限下无法完成 12 轮，测试后已恢复 guard。
- 尚未完成语义端点阈值系统消融、TTS 混合精度/kernel 修复、110 条回归、多轮方差统计和正式延迟 SLO 签字；Joint67 只能称当前合规候选，不能称最终/SOTA。

## 7. 证据文件

- **Joint67（当前 LLM-only 候选）**：[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j67/voice.jsonl) · [gw.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j67/gw.log) · [tts.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j67/tts.log) · [env.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j67/env.json) · [invocation.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j67/invocation.json) · [t12-j67.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/t12-j67.log) · [J67.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J67.json) · [apps/Joint67](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Joint67)
- **Joint66（激进实验）**：[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j66/voice.jsonl) · [gw.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j66/gw.log) · [tts.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j66/tts.log) · [t12-j66.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/t12-j66.log) · [J66.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J66.json) · [apps/Joint66](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Joint66)
- **Joint65（第三轮历史）**：[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j65/voice.jsonl) · [t12-j65.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/t12-j65.log) · [env.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j65/env.json) · [J65.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J65.json) · [apps/Joint65](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Joint65)
- **第二轮版本**：[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-r2/voice.jsonl) · [t12-r2.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/t12-r2.log) · [gw.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-r2/gw.log) · [tts.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-r2/tts.log) · [R2.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/R2.json) · [apps/Round2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Round2)
- **原始版本**：[t12-orig3.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/t12-orig3.log) · [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-orig3/voice.jsonl) · [tts.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-orig3/tts.log) · [memory.tsv](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-orig3/memory.tsv) · [t12-a-orig.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/t12-a-orig.log) · [runs/t12-a-orig](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-a-orig) · [t12-orig2.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/t12-orig2.log) · [runs/t12-orig2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-orig2)
- **TTS 精度探针**：[int8.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/eos_precision/int8.json) · [bf16deq.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/eos_precision/bf16deq.json) · [int8.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/eos_precision/int8.log) · [bf16deq.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/eos_precision/bf16deq.log) · [TTS 同板报告](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1218-NX-tts-single-model.md)
- **LLM-only 规范与检查**：[AGENTS.md](file:///Users/wwxq/Documents/ApxInf_December/AGENTS.md) · [devlocal/nx-eval/AGENTS.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/AGENTS.md) · [check_llm_only.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/check_llm_only.py)
- **统计与测试集**：[final3_stats.json](file:///Users/wwxq/.gemini/antigravity/brain/953de4c0-6e5b-4383-a9c6-7d8be5bf66b9/scratch/final3_stats.json) · [final3_stats.py](file:///Users/wwxq/.gemini/antigravity/brain/953de4c0-6e5b-4383-a9c6-7d8be5bf66b9/scratch/final3_stats.py) · [catalog12.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/catalog12.json) · [feishu_doc_extract.txt](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final61/feishu_doc_extract.txt) · [飞书文档截图](file:///Users/wwxq/.gemini/antigravity/brain/953de4c0-6e5b-4383-a9c6-7d8be5bf66b9/browser_evidence/15e4669f-861d-4b38-a55b-89272a1ec943/final_step_28.png)
- **历史 351.9 ms 来源**：NX `/home/wwxq/apxopt/results/nx_system/final_v2/runs/20261217T064500Z_ab3/`（`summary.md`、`metrics.jsonl`、`env.txt`、`cells/default_p1_AB_B_i1/env.txt`）
