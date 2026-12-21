# 候选 C 定义与选择依据（Joint60）

> 更新：2026-12-21。C 采用已通过离线测试与 NX 连续对话验证的 **Joint60**（`J60.json` + `apps/Joint60`），不采用 `CLAUSE_FIRST_MAX_CHARS=5` 消融臂（C61）。

## 1. C 的配置与来源

- **C = Joint60**：在 Joint59（F32 + 列表标签/引号首句/第二感叹句/用户步骤更新/迟到重试/数字保护等修复）之上，仅新增 env 门控 `TTS_FAST_ONSET=1`（默认 OFF；`final60/fast_onset.patch` 只改 `gateway/session_orchestrator.py::_tts_stream_clause_robust`）。
- 配置：[J60.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J60.json) SHA256 `16d65ad9f1c192f888e4efde532846355d322b0d7646d29007c60134ea2eb573`。
- 应用：`apps/Joint60`（57 files，tree hash `3b22a641b6c5c717e3e340400885fc60a6b4d85a2b9c049ce32019c0196f47d4`，见 [final60/REPORT.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final60/REPORT.md)）。
- 三模型不变：Qwen3-ASR-0.6B / MiniCPM5-2B-int8 / Qwen3-TTS-12Hz-1.7B-int8；`LLM_BIN=builds/kv/utf8/apxinf-llm-server`。

## 2. 相对 F32 / J59 的改动

| 项 | F32 | J59 | J60（C） |
|---|---|---|---|
| 列表标签/引号首句/第二感叹句 | 无 | `CLAUSE_LIST_LABELS=1`, `CLAUSE_QUOTE_FIRST=1`, `CLAUSE_SECOND_BANG=1` | 同 J59 |
| 用户步骤更新/迟到重试/数字保护 | 无 | `GW_UPDATED_STEPS=1`, `TTS_LATE_ONSET_RETRY=1`, `TTS_PROTECT_NUMBERS=1` | 同 J59 |
| TTS 首声确认 | 4/10 窗（20 ms） | 4/10 窗 | **`TTS_FAST_ONSET=1`**：2/20 窗（两活动 5 ms 窗在 100 ms 内）即放行已缓冲首声；单点 click 仍拒绝；输出 PCM 字节与 trim 不变，仅提前 yield |
| 安全/鲁棒开关 | 基础 | 全部保留 | 全部保留（`VAD_TEXT_ENDPOINT=1`、噪声/回声/打断/否定/trim/retry/stop 等） |

## 3. 离线与窄范围 NX 验证

- `python3 -B final59/test_compose.py`：15 项通过（列表/引号/步骤/迟到重试/数字等组合断言）。
- `python3 -B final60/test_fast_onset.py`：`ALL FAST ONSET TESTS PASSED`（单点 click 拒绝、稀疏双窗提前放行且 PCM 字节一致、超 100 ms 不放行、正常首音不变、全静音拒绝）。
- `python3 -B final60/replay_confirm.py`（hold33F32）：48 行中 38 有效，0 字节不一致、0 结果不一致、0 静音误接受；fast rule 影响 6/38 有效行，中位提前 240.3 ms，最大 323.3 ms。
- NX 28 轮（Joint59 vs Joint60，同配置仅 fast onset）：P50 924.6→950.0 ms（噪声级抖动），P95 1527.2→1529.3 ms，播放 22→**23/24**，长断流 2→**1**，重试 4→**3**，回读精确 21/24 不变，KV 命中 18/5573 tokens；`s2_t08` 断流 525.2→1.75 ms。详见 [reports/dialogue60Final/report.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/dialogue60Final/report.md)。

## 4. 被否决的 cap5 消融（C61）

`C61.json` = J60 + `CLAUSE_FIRST_MAX_CHARS=5`，在 NX 同 28 轮实测（`runs/c61-turns`，2026-12-21）：

| 指标 | J59 | J60（C） | C61（cap5，否决） |
|---|---:|---:|---:|
| 首声 P50 / P95 ms | 924.6 / 1527.2 | 950.0 / 1529.3 | **963.5 / 1937.9** |
| 播放合格 | 22/24 | **23/24** | 23/24 |
| 合格且 ≤1s | 14/24 | **14/24** | **13/24** |
| 长断流 | 2 | **1** | 1 |
| 累计断流 s | — | 1.14 | 1.17 |
| 分句变化 | — | — | 10 轮变化，出现词中切分/丢标点 |

典型问题：`s1_t05` “你最喜欢芒果” 被切成 “你最喜欢芒 / 果。”；`s1_t04` “你住在北京。” 变为无标点 “你住在北京”；`s2_t08` “第二步最早叫 / “整理笔记”。” 变为 “第二步最早 / 叫“整理笔记”。”。因此 cap5 不仅无 P50 收益，还引入分句/语义风险，**不进入 C**。

## 5. 全量 110 条验证结果（2026-12-21，已完成）

C（Joint60）已在 NX 完成全量五场景（常规 25 + 连续对话 24 + 困难 44 + 按键结束 8 + 会议口语 9 = 110）串行实测、回读、打断与快照校验。统一口径为输入末音到客户端持续出声（`final47/clock.py`）；证据：[cFinal 快照](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinal/index.md)、[cFinalClock](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalClock/report.md)、[cFinalASR](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalASR/report.md)、[cFinalAC 详细报告](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalAC/report.md)。

### 5.1 全量总表（A 代理 Ah vs C，并列 B / F32）

| 版本 | 首声 P50/P95 ms | 可计时/110 | 播放合格 | 合格且 ≤1s | 合格且 ≤350ms | 长断流 | 累计断流 s | 回读精确/可比 | 输入转写精确/可评 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Ah（A 代理） | 1103.64 / 2448.87 | 54/110 | 0 | 0 | 0 | 55 | 184.97 | 0/0 | 49/110 |
| **C（J60）** | **964.34 / 1716.31** | **105/110** | **84** | **47** | **0** | **21** | **29.52** | **84/99** | **78/110** |
| B（基线） | 935.11 / 2145.81 | 96/110 | 46 | 29 | 0 | 38 | 68.32 | 57/88 | 76/110 |
| F32（上一轮） | 968.64 / 1750.70 | 105/110 | 78 | 40 | 0 | 25 | 41.12 | 79/99 | 78/110 |

- **C vs Ah 代理：** 可计时 54→105，播放合格 0→84，合格且 ≤1s 0→47，长断流 55→21，累计断流 184.97→29.52 s，首声 P50/P95 1103.64/2448.87→964.34/1716.31 ms。原始 A 三模型同驻约 2140 MiB 触发内存保护无法完成矩阵，**Ah 仅为 A 侧代理**，不能表述为原始 A 本体实测；A 历史 887.5 ms 网关 TTFA 与末音首声口径不同，不能直接相减。
- **C vs F32：** P50/P95 968.64/1750.70→964.34/1716.31 ms，播放 78→84，合格且 ≤1s 40→47，长断流 25→21，累计断流 41.12→29.52 s，回读精确 79/99→84/99（编辑 60→22），输入转写 78/110 持平。整体指标改善但逐条并非全胜：播放合格新增 9 / 丢失 3（`hard/SSB01970030_clean`、`hard/SSB01970030_lp800`、`turns/s2_t10` 长断流），合格且 ≤1s 新增 9 / 丢失 2（`common/w00_weather` 985.3→1043.4 ms、`turns/s2_t10`），两侧均可计时 49 更快 / 56 更慢、配对差中位 +0.3 ms；详见 cFinalAC。
- **C vs B：** 播放 46→84、合格且 ≤1s 29→47、长断流 38→21、累计断流 68.32→29.52 s、P95 2145.81→1716.31 ms、回读精确 57/88→84/99；但 P50 935.11→964.34 ms 慢约 29 ms，输入转写 76→78 仅小幅变化。
- **未达 SOTA：** `合格且 ≤350 ms` 仍为 **0/110**，`纯 ≤350 ms` 仅 1/110（困难组 `SSB04340422_noise0` 303.57 ms 但播放不合格）；仍有 21 条长断流、29.52 s 累计断流、5 条不可计时（均在困难组：`reverb_rt80_w00_weather`、`gain_m30db_w03_fruits`、`gap_900ms_at450ms_w00_weather`、`SSB07460029_noise0`、`SSB03750348_mixed`）。因此 C 是**当前综合最佳、证据最完整的统一候选**，但不能宣称整机 SOTA。

### 5.2 C 分场景结果

| 场景 | 可计时/计分 | 首声 P50/P95 ms | 播放合格 | 合格且 ≤1s | 长断流 | 累计断流 s | 回读精确/可比 | 输入转写精确/可评 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 常规 25 | 25/25 | 944.50 / 1856.15 | 21 | 12 | 4 | 7.54 | 21/25 | 23/25 |
| 连续对话 24 | 24/24 | 950.00 / 1529.34 | 23 | 14 | 1 | 1.63 | 21/24 | 20/24 |
| 困难 44 | 39/44 | 890.64 / 1716.31 | 28 | 15 | 11 | 15.65 | 35/42 | 24/44 |
| 按键结束 8 | 8/8 | 773.60 / 1353.84 | 6 | 5 | 2 | 2.80 | 7/8 | 8/8 |
| 会议口语 9 | 9/9 | 1141.40 / 1717.23 | 6 | 1 | 3 | 1.89 | 0/0（未归档） | 3/9 |

### 5.3 资源与打断

- C 五批次最低可用内存 ≥2614 MiB、最高温 ≤79.59 °C、新增交换均 <32 MiB，全部进程回收，通过 guard 与 `admission/compare16` 快照门禁（>2400 MiB / <84 °C / <32 MiB）。
- 打断/取消 `cutC60`：在长回答第 18 段迟到重试首包注入 `barge_in`，markers=1，发送→确认 **3.32 ms**，前 17 段完整无截尾，后续天气追问正常（`voice_ms=709.33 ms`）；运行期最低可用 3162 MiB。详见 [cutC60/cancel.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/cutC60/cancel.json)。
- 仍有 350 ms 对齐、剩余长断流/回读差异、人工盲听与数小时热/内存稳定性未完成；不能把 28 轮局部改进或离线验证外推为整机 SOTA。
