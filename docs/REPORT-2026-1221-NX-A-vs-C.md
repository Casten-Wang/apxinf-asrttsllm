# Orin NX 端到端语音助手 A / C 对照测试报告（2026-12-21）

> 设备：Jetson Orin NX 16 GB（MAXN_SUPER）· 单设备、单用户、流式三模型（Qwen3-ASR-0.6B / MiniCPM5-2B INT8 / Qwen3-TTS-12Hz-1.7B INT8）· 五场景 110 个计分输入（常规 25 + 连续对话 24 + 困难 44 + 按键结束 8 + 会议口语 9）。
>
> 最终候选 **C = Joint60**（配置 [J60.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J60.json)，SHA256 `16d65ad9f1c192f888e4efde532846355d322b0d7646d29007c60134ea2eb573`；应用 `apps/Joint60`）。C 是在 Joint59 上仅新增 `TTS_FAST_ONSET=1` 的窄改进；`CLAUSE_FIRST_MAX_CHARS=5` 消融臂 C61 已在原板实测中被否决（多轮 P50/P95 963.5/1937.9 ms、联合限时 13/24，均差于 J60 且出现词中切分，见 [C 定义](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final64/C_DEFINITION.md)）。

## 0. 结论摘要

按本报告的全量 110 矩阵，C（Joint60）是当前已测最完整、综合指标最好的统一组合候选，但 **不能宣称整机 SOTA**：可计时仅 105/110、播放合格 84/110、合格且 ≤350 ms 为 0/110、仍有 21 条长断流、累计断流 29.52 s、回读精确 84/99、输入转写精确 78/110。

- **全量 C 实测：** 可计时 **105/110**，首声 P50/P95 **964.3/1716.3 ms**，播放合格 **84/110**，合格且 ≤1 s **47/110**，合格且 ≤350 ms **0/110**，长断流 **21** 条，累计断流 **29.52 s**；回读精确 **84/99**；输入转写精确 **78/110**。
- **A 侧限制：** 原始 A 三模型同时驻留时可用内存降至约 2140 MiB，触发 NX 内存保护，无法完成 110 条整机矩阵。本报告中的 **Ah 是 A 侧代理**（A 网关/LLM/TTS + B ASR，并调整容量/编解码桶），必须与原始 A 分开引用。A 历史 6 条网关日志中位 TTFA 887.5 ms 是不同口径、不同测试音频的历史参考，**不能**与末音首声直接相减。
- **参考版本：** B（生产基线）：可计时 96/110，P50/P95 935.1/2145.8 ms，播放合格 46/110，合格且 ≤1 s 29/110，长断流 38，累计断流 68.32 s。F32（上一轮候选）：可计时 105/110，P50/P95 968.6/1750.7 ms，播放合格 78/110，合格且 ≤1 s 40/110，长断流 25，累计断流 41.12 s。Ah 代理：可计时 54/110，P50/P95 1103.6/2448.9 ms，播放合格 0/110。
- **350 ms 口径纠正：** 上周 `ab3` 的 **351.9 ms 是真实用户首声**（`client_ttfa_ms = t_first_pcm - t_last_speech`），不是网关 TTFA；但它是旧配置、旧音频（1.081 s 语音 + 固定 500 ms 尾静音 + `explicit_eos`）、旧端点和旧回复下的单问结果。当前全量测试默认 1.6 s 尾静音、自动文本端点（`text_question` 约 `sil=21~22`）以及当前鲁棒门控，共同把首声推到约 0.9 s；不能把旧值直接与当前末音口径相减，也不能为追 350 ms 无条件回退已由全面测试证明必要的安全/停顿/噪声保护。
- **资源安全：** C 五个整机批次均通过 guard 与快照准入（最低可用 ≥2614 MiB > 2400 MiB、峰温 ≤79.59 °C < 84 °C、最大新增交换 ≤0.25 MiB < 32 MiB，全部进程回收）。打断/取消 `cutC60`：markers=1，发送→确认 **3.3 ms**，前 17 段完整、后续追问首声 709.3 ms。

## 1. 版本定义、血缘与 A 代理说明

| 版本 | 定义与来源 | 在本报告中的角色 |
|---|---|---|
| A（原始） | 12 月 15 日备份还原的三执行文件与关键应用；三模型同驻触发内存保护（约 2140 MiB），110 条整机矩阵缺失 | 目标对照；仅保留受阻事实与历史 TTFA 参考，不与末音口径混算 |
| Ah | A 网关/LLM/TTS + B ASR，调整容量和编解码桶；行为/时延与原始 A 有差异 | **A 侧可完成五场景的代理**；报告所有 “A vs C” 以 Ah 明确标注 |
| B | 生产基线（已优化基线） | 现网主参照 |
| F32 | 上一轮综合优化候选（Edge28 等；沿用 B 对话风格） | 上一轮综合候选参照 |
| **C = Joint60** | F32 + H42 + U48 + Q45 + S47 + L56 + List57 + `TTS_FAST_ONSET=1`（`J60.json` / `apps/Joint60`） | **本次最终候选** |
| C61（否决） | J60 + `CLAUSE_FIRST_MAX_CHARS=5`；实测多轮 P50/P95 963.5/1937.9 ms、联合限时 13/24、出现词中切分 | 消融失败证据；不进入 C |

C 相对 J59 仅新增 `TTS_FAST_ONSET=1`（默认 OFF）：在原有 10 窗 4 活动确认之外，若最近 20 个 5 ms 窗内已有 ≥2 个活动窗则提前放行已缓冲首声；单孤立 click 仍拒绝；输出 PCM 字节与 trim 不变。离线 `final60/test_fast_onset.py` 5/5 通过，`final60/replay_confirm.py` 38 有效行 0 字节不一致、0 结果不一致、0 静音误接受。详见 [final60 报告](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final60/REPORT.md) 与 [C 定义与选择依据](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final64/C_DEFINITION.md)。

## 2. 测试口径与指标定义

- **输入集合：** 110 条 = 常规 25 + 连续对话计分 24（两段各 14 轮，前 2 轮建历史不计分）+ 困难 44 + 按键结束控制 8 + 会议口语 9。每版每场景在同机隔离端口串行运行，进程按批次重启，安全门禁不放宽。
- **首声（用户感知）：** `final47/clock.py` 以输入文件最后一个活动语音采样为起点，加回输入尾部静音，至客户端持续可听（活动 10 ms 窗、50 ms 内至少 3 个完整活动窗且不跨断流）的耗时；主表 `actual.ms`。分位数为全部场景合并的逐条实测值，缺测不进入分位数但仍计入 110 分母。
- **长断流：** 单轮 `max_stall_ms > 300 ms` 的输入数；**累计断流 s** = 可计时轮 `web_underrun_ms` 之和（来自快照 `rows.csv`，按 `(label,id)` 关联），不是 `max_stall_ms` 之和。
- **播放合格：** 技术/历史有效、可观测、持续出声、无失败分句/截尾、无替换字符、计时非负且最长单次断流 ≤300 ms；“合格且 ≤1 s / ≤350 ms”另要求对应首声时限；另有纯时延 ≤350 / ≤1000 列。
- **回读：** 仅统计有归档回读证明且可评分的轮次；会议 9 条未归档回读，故所有版本会议回读分母为 0，Ah 无新版回读记 0/0。编辑数来自 `snapshot/<scene>/readback_proof.json` 的 `scored/reply_score.edits`。
- **输入转写：** `integration32/recognition35.py` 同口径重算（NFKC 归一、忽略标点空白），完全一致/可评条数。
- **阶段诊断：** 快照 `rows.csv` 中 `asr_final_ms`（识别定稿）、`delta_ms`（定稿到客户端首包附加）、`pcm_ms`（文件末到首包）、`web_sustained_ms`（文件末到持续出声）、`ttfa_ms`（网关 ASR 文本→首 PCM）、`llm_ttft_ms`、`first_clause_ready_ms`、`tts_first_ms`。客户端分段从输入文件结束起算，`web_sustained_ms + 文件尾静音 ≈ 表 1 末音首声`；网关内部阶段口径不同，不直接相加。
- **A 侧声明：** 原始 A 无法完成整机矩阵；本报告所有 “A” 数据均指 **Ah 代理**，不得表述为原始 A 的实测提升倍数。

## 3. 全量 110 条总表（A 对照 C，并列出 B / F32 参考）

| 版本 | 首声 P50 / P95 ms | 可计时/110 | 长断流 | 累计断流 s | 播放合格 | 合格且 ≤1s | 合格且 ≤350ms | 纯 ≤350 / ≤1000 | 回读精确/可比 | 输入转写精确/可评 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Ah | 1103.6 / 2448.9 | 54/110 | 55 | 184.97 | 0 | 0 | 0 | 0 / 11 | 0/0 | 49/110 |
| J60 | 964.3 / 1716.3 | 105/110 | 21 | 29.52 | 84 | 47 | 0 | 1 / 57 | 84/99 | 78/110 |
| B | 935.1 / 2145.8 | 96/110 | 38 | 68.32 | 46 | 29 | 0 | 0 / 54 | 57/88 | 76/110 |
| F32 | 968.6 / 1750.7 | 105/110 | 25 | 41.12 | 78 | 40 | 0 | 1 / 57 | 79/99 | 78/110 |

注：`回读精确/可比` 中 Ah 无新版回读归档记 0/0；会议无回读归档，四个版本的回读分母均只覆盖其余 101 个可归档输入中状态 ok 的轮次。`输入转写精确/可评` 分母均为 110（来自对应各版运行 `voice.jsonl`）。

## 4. 分场景对照

| 场景 | 版本 | 可计时/计分 | 首声 P50 / P95 ms | 纯 ≤350 / ≤1000 | 播放合格 | 合格且 ≤1s | 长断流 | 累计断流 s | 回读精确/可比 | 输入转写精确/可评 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 常规 25 | Ah | 14/25 | 1107.4 / 2448.9 | 0 / 3 | 0 | 0 | 14 | 57.74 | 0/0 | 15/25 |
| 常规 25 | J60 | 25/25 | 944.5 / 1856.2 | 0 / 14 | 21 | 12 | 4 | 7.54 | 21/25 | 23/25 |
| 常规 25 | B | 25/25 | 907.4 / 2136.7 | 0 / 18 | 15 | 10 | 8 | 15.98 | 16/24 | 23/25 |
| 常规 25 | F32 | 25/25 | 933.4 / 1845.1 | 0 / 15 | 18 | 10 | 5 | 11.87 | 18/25 | 23/25 |
| 连续对话 24 | Ah | 14/24 | 1077.9 / 3159.3 | 0 / 2 | 0 | 0 | 14 | 32.46 | 0/0 | 10/24 |
| 连续对话 24 | J60 | 24/24 | 950.0 / 1529.3 | 0 / 15 | 23 | 14 | 1 | 1.63 | 21/24 | 20/24 |
| 连续对话 24 | B | 24/24 | 891.8 / 2357.0 | 0 / 16 | 8 | 7 | 5 | 10.41 | 13/24 | 20/24 |
| 连续对话 24 | F32 | 24/24 | 938.6 / 1711.8 | 0 / 14 | 19 | 10 | 5 | 5.14 | 20/24 | 20/24 |
| 困难 44 | Ah | 21/44 | 1122.6 / 2348.9 | 0 / 6 | 0 | 0 | 22 | 78.62 | 0/0 | 19/44 |
| 困难 44 | J60 | 39/44 | 890.6 / 1716.3 | 1 / 21 | 28 | 15 | 11 | 15.65 | 35/42 | 24/44 |
| 困难 44 | B | 30/44 | 1036.6 / 2146.5 | 0 / 12 | 14 | 7 | 17 | 34.13 | 22/32 | 21/44 |
| 困难 44 | F32 | 39/44 | 892.1 / 1751.1 | 1 / 21 | 29 | 14 | 10 | 17.32 | 35/42 | 24/44 |
| 按键结束 8 | Ah | 3/8 | 1115.4 / 1131.6 | 0 / 0 | 0 | 0 | 3 | 11.30 | 0/0 | 3/8 |
| 按键结束 8 | J60 | 8/8 | 773.6 / 1353.8 | 0 / 6 | 6 | 5 | 2 | 2.80 | 7/8 | 8/8 |
| 按键结束 8 | B | 8/8 | 729.9 / 2056.3 | 0 / 7 | 5 | 5 | 3 | 4.05 | 6/8 | 8/8 |
| 按键结束 8 | F32 | 8/8 | 779.7 / 1374.4 | 0 / 6 | 6 | 5 | 2 | 4.96 | 6/8 | 8/8 |
| 会议口语 9 | Ah | 2/9 | 1312.5 / 1336.0 | 0 / 0 | 0 | 0 | 2 | 4.85 | 0/0 | 2/9 |
| 会议口语 9 | J60 | 9/9 | 1141.4 / 1717.2 | 0 / 1 | 6 | 1 | 3 | 1.89 | 0/0 | 3/9 |
| 会议口语 9 | B | 9/9 | 1278.9 / 1619.1 | 0 / 1 | 4 | 0 | 5 | 3.74 | 0/0 | 4/9 |
| 会议口语 9 | F32 | 9/9 | 1141.7 / 1750.7 | 0 / 1 | 6 | 1 | 3 | 1.84 | 0/0 | 3/9 |

## 5. C 相对 Ah / F32 的逐条变化

- **C vs Ah**（同场景同输入 110 条）：可计时 54 → 105；播放合格新增/丢失 **84/0**；合格且 ≤1s 新增/丢失 **47/0**；两侧均可计时中 C 更快/更慢 **46/8**，配对差中位数 **-191.2 ms**；回读精确新增/丢失 0/0；转写精确新增/丢失 30/1。

- **C vs F32**（同场景同输入 110 条）：可计时 105 → 105；播放合格新增/丢失 **9/3**；合格且 ≤1s 新增/丢失 **9/2**；两侧均可计时中 C 更快/更慢 **49/56**，配对差中位数 **0.3 ms**；回读精确新增/丢失 5/0；转写精确新增/丢失 0/0。

补充（逐条方向与明细）：

- C vs Ah 播放合格新增：common/n01_short_statement、common/n02_short_command、common/n03_math_question、common/n05_s_pause600、common/n06_open_pause1000、common/n07_open_trailing、common/p04_long_pause600、common/q_e08、common/q_f02、common/q_y03、common/w00_weather、common/w01_greet、common/w02_sky、common/w03_fruits、common/w05_cpu_gpu、common/w06_long_input、common/w_10s、common/w_1s、common/w_1s_boundary、common/w_2s、common/w_30s、controls/n02_short_command、controls/n05_s_pause600、controls/n06_open_pause1000、controls/n07_open_trailing、controls/w00_weather、controls/w03_fruits、hard/SSB01390365_mixed、hard/SSB01970030_noise0、hard/SSB03750348_clean、hard/SSB03750348_lp800、hard/SSB03750348_noise0、hard/SSB04070406_clean、hard/SSB04070406_lp800、hard/SSB04070406_mixed、hard/SSB04070406_noise0、hard/SSB04340422_clean、hard/SSB04340422_lp800、hard/SSB05390268_clean、hard/SSB05390268_lp800、hard/SSB05390268_mixed、hard/SSB05390268_noise0、hard/SSB07460029_clean、hard/SSB07460029_lp800、hard/SSB07460029_mixed、hard/SSB07490091_clean、hard/SSB07490091_lp800、hard/SSB07490091_mixed、hard/SSB07490091_noise0、hard/clip_hard20db_w00_weather、hard/drop_w03_fruits_150ms、hard/echo_delay80ms_09db_w03_fruits、hard/noise_music_s00_n01_short_statement、hard/noise_tv_s05_w00、hard/noise_white_s10_w00、meeting/as4_L_R004S01C01_001-M_0026、meeting/as4_L_R004S01C01_002-M_0062、meeting/as4_L_R004S01C01_003-M_0032、meeting/as4_L_R004S01C01_004-M_0016、meeting/as4_L_R004S01C01_007-M_0008、meeting/as4_S_R004S02C01_004-F_0238、turns/s1_t03、turns/s1_t04、turns/s1_t05、turns/s1_t06、turns/s1_t07、turns/s1_t08、turns/s1_t09、turns/s1_t10、turns/s1_t11、turns/s1_t12、turns/s1_t13、turns/s1_t14、turns/s2_t03、turns/s2_t04、turns/s2_t05、turns/s2_t06、turns/s2_t07、turns/s2_t08、turns/s2_t09、turns/s2_t11、turns/s2_t12、turns/s2_t13、turns/s2_t14；丢失：无。
- C vs F32 播放合格新增：common/p04_long_pause600、common/w01_greet、common/w06_long_input、hard/SSB04070406_noise0、turns/s2_t03、turns/s2_t06、turns/s2_t08、turns/s2_t13、turns/s2_t14；丢失：hard/SSB01970030_clean、hard/SSB01970030_lp800、turns/s2_t10。
- C vs F32 合格且 ≤1 s 新增：common/p04_long_pause600、common/w01_greet、common/w06_long_input、hard/SSB04070406_noise0、turns/s2_t03、turns/s2_t06、turns/s2_t08、turns/s2_t13、turns/s2_t14；丢失：common/w00_weather、turns/s2_t10。
- C vs Ah 合格且 ≤1 s 新增：common/n02_short_command、common/n03_math_question、common/n05_s_pause600、common/n06_open_pause1000、common/p04_long_pause600、common/w01_greet、common/w03_fruits、common/w05_cpu_gpu、common/w06_long_input、common/w_1s、common/w_1s_boundary、common/w_2s、controls/n02_short_command、controls/n05_s_pause600、controls/n06_open_pause1000、controls/n07_open_trailing、controls/w03_fruits、hard/SSB01390365_mixed、hard/SSB03750348_clean、hard/SSB03750348_lp800、hard/SSB03750348_noise0、hard/SSB04070406_clean、hard/SSB04070406_mixed、hard/SSB04070406_noise0、hard/SSB05390268_clean、hard/SSB05390268_noise0、hard/SSB07490091_noise0、hard/clip_hard20db_w00_weather、hard/drop_w03_fruits_150ms、hard/echo_delay80ms_09db_w03_fruits、hard/noise_tv_s05_w00、hard/noise_white_s10_w00、meeting/as4_L_R004S01C01_003-M_0032、turns/s1_t03、turns/s1_t04、turns/s1_t05、turns/s1_t07、turns/s1_t11、turns/s2_t03、turns/s2_t04、turns/s2_t05、turns/s2_t06、turns/s2_t08、turns/s2_t11、turns/s2_t12、turns/s2_t13、turns/s2_t14；丢失：无。
- C vs Ah 最慢退步：common/w02_sky +1015.5 ms、turns/s1_t12 +543.7 ms、hard/SSB01970030_noise0 +226.7 ms、hard/SSB07490091_lp800 +154.6 ms、turns/s1_t08 +112.6 ms、common/n01_short_statement +56.7 ms、hard/noise_music_s00_n01_short_statement +48.9 ms、hard/SSB01970030_clean +47.3 ms。
- C vs F32 最慢退步：turns/s2_t13 +182.0 ms、hard/SSB07490091_noise0 +135.0 ms、turns/s2_t04 +106.7 ms、common/q_e08 +96.2 ms、hard/noise_tv_s05_w00 +75.3 ms、turns/s2_t05 +69.9 ms、turns/s2_t03 +67.6 ms、turns/s1_t03 +58.3 ms、common/w00_weather +58.1 ms、hard/clip_hard20db_w00_weather +57.9 ms。

完整逐条变化、每个输入 ID 及源记录见 [cFinalAC 详细报告](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalAC/report.md) 与 [summary.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalAC/summary.json)。

## 6. 首声分阶段诊断与 350 ms 差距

| 版本 | 可计轮 | 识别文本 | 首文本 | 首包 | 持续出声 | 网关 TTFA | LLM TTFT | 首句就绪 | TTS 首块 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Ah | 54 | 287.2 | 435.6 | 882.0 | 1017.2 | 743.5 | 155.3 | 455.7 | 287.3 |
| J60 | 105 | 466.4 | 493.4 | 710.8 | 812.0 | 239.8 | 58.8 | 0.0 | 144.1 |
| B | 96 | 487.2 | 553.8 | 755.2 | 835.0 | 200.8 | 63.1 | 0.0 | 144.3 |
| F32 | 105 | 455.6 | 496.1 | 715.1 | 821.1 | 246.4 | 57.0 | 0.0 | 144.4 |

- 当前 C 的首声中位数仍约 **964.3 ms**，明显高于 350 ms。核心结构与历史拆账一致：① **端点等待**：`VAD_TEXT_ENDPOINT=1` 需等 provisional ASR 返回后分类，短问实际在 `sil=21~22`（约 345–360 ms）才触发 `text_question`，`turn_end` 较 ab3 的约 132 ms 增加约 200+ ms；② **ASR 耗时**：当前约 214–240 ms（ab3 为 141.85 ms）；③ **LLM/首句**：TTFT 约 95 ms、首句就绪约 210 ms（ab3 为 44.67/74.17 ms）；④ **TTS 首块**：鲁棒流式确认 + 前导/重试使首块约 323–325 ms（ab3 为 143.78 ms；`TTS_FAST_ONSET` 仅对稀疏双活动窗提前约 240 ms 子集生效）；⑤ **输入尾部**：当前测试默认 1.6 s 尾静音 + 自动端点，ab3 为 500 ms 固定尾静音 + `explicit_eos`。因此，整机 350 ms 需要同栈 ASR 提速、端点/投机重新平衡与 TTS predictor/首块优化的组合，而不是回退安全开关。
- **为什么优化点被改成现在这样：** 2026-12-17 suite2 25 条中固定 12 帧 hangover 导致 9/25 误切，启用 `VAD_TEXT_ENDPOINT=1` 后 25/25 逐字一致、CER 0、误切 0；后续又暴露 TTS 静音/标点重试、回声/附和误打断、长输入误切等真实缺陷。当前保留 `VAD_TEXT_ENDPOINT=1`、取消/否定/噪声/回声/trim/retry/stop 等保护；cap5 消融（C61）因词中切分和指标退步被否决。
- **目标可达性：** C 的全量 `合格且 ≤350 ms = 0/110`，`纯 ≤350 ms = 1/110`。在 350 ms 起声这一项上仍未达标，诚实结论是“未达成整机 SOTA”。

## 7. C 的剩余问题（逐项实证）

### 7.1 不可计时/未形成完整出声：5/110

| 场景 | 输入 | 排除原因 | 源记录 |
|---|---|---|---|
| hard | reverb_rt80_w00_weather | 不可观测、技术或历史失败 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L5) |
| hard | gain_m30db_w03_fruits | — | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L7) |
| hard | gap_900ms_at450ms_w00_weather | 不可观测、技术或历史失败 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L11) |
| hard | SSB07460029_noise0 | 不可观测、技术或历史失败、故障 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L15) |
| hard | SSB03750348_mixed | 不可观测、技术或历史失败 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L44) |

### 7.2 长断流（单次 >300 ms）：21/110

| 场景 | 输入 | 首声 ms | 最大断流 ms | 播放合格 | 排除/说明 | 源记录 |
|---|---|---:|---:|---|---|---|
| common | w04_story | 785.2 | 1479.4 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L5) |
| hard | SSB01390365_noise0 | 732.9 | 1352.7 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L27) |
| hard | SSB01390365_clean | 869.3 | 1272.2 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L25) |
| hard | SSB01390365_lp800 | 866.9 | 1271.4 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L26) |
| hard | SSB01970030_clean | 1579.0 | 897.6 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L33) |
| hard | SSB01970030_lp800 | 1275.2 | 897.4 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L34) |
| common | n04_q_pause350 | 809.6 | 827.2 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L20) |
| controls | n04_q_pause350 | 747.5 | 826.4 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-controls/voice.jsonl#L4) |
| hard | SSB04340422_noise0 | 303.6 | 639.0 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L39) |
| hard | band_telephone_q_f09 | 1484.1 | 625.8 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L9) |
| controls | p01_qf09_pause660 | 1353.8 | 624.4 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-controls/voice.jsonl#L8) |
| hard | hum_60hz_m18db_q_f09 | 1401.9 | 624.3 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L12) |
| common | q_f09 | 1434.2 | 622.6 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L10) |
| common | p01_qf09_pause660 | 1414.8 | 622.3 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L24) |
| hard | noise_babble_s00_w03_fruits | 761.4 | 554.5 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L2) |
| hard | SSB04340422_mixed | 782.1 | 549.0 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L40) |
| meeting | as4_S_R004S02C01_002-F_0004 | 1717.2 | 406.3 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/meetingJ60/voice.jsonl#L9) |
| meeting | as4_S_R004S02C01_003-F_0014 | 1636.4 | 351.5 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/meetingJ60/voice.jsonl#L7) |
| meeting | as4_S_R004S02C01_005-F_0004 | 1084.2 | 327.6 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/meetingJ60/voice.jsonl#L8) |
| hard | SSB01970030_mixed | 1345.1 | 327.4 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L36) |
| turns | s2_t10 | 831.4 | 309.0 | 0 | 长断流 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-turns/voice.jsonl#L24) |

### 7.3 播放合格但首声 >1s：37/110

| 场景 | 输入 | 首声 ms | 最大断流 ms | 源记录 |
|---|---|---:|---:|---|
| common | w02_sky | 2025.4 | 292.4 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L3) |
| turns | s1_t10 | 1989.8 | 64.7 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-turns/voice.jsonl#L10) |
| common | w_10s | 1856.2 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L12) |
| hard | SSB07460029_lp800 | 1745.3 | 116.4 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L14) |
| hard | SSB07460029_clean | 1716.3 | 36.5 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L13) |
| hard | SSB07490091_clean | 1594.3 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L17) |
| common | w_30s | 1586.3 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L16) |
| turns | s1_t09 | 1529.3 | 96.2 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-turns/voice.jsonl#L9) |
| hard | SSB05390268_mixed | 1528.9 | 61.6 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L32) |
| turns | s1_t12 | 1498.8 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-turns/voice.jsonl#L12) |
| hard | SSB07490091_lp800 | 1441.5 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L18) |
| hard | SSB04070406_lp800 | 1417.9 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L22) |
| common | n07_open_trailing | 1394.3 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L23) |
| meeting | as4_L_R004S01C01_001-M_0026 | 1392.2 | 111.2 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/meetingJ60/voice.jsonl#L1) |
| hard | SSB07460029_mixed | 1280.9 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L16) |
| meeting | as4_L_R004S01C01_002-M_0062 | 1268.5 | 82.6 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/meetingJ60/voice.jsonl#L5) |
| turns | s1_t13 | 1262.7 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-turns/voice.jsonl#L13) |
| turns | s1_t14 | 1192.1 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-turns/voice.jsonl#L14) |
| turns | s1_t08 | 1185.8 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-turns/voice.jsonl#L8) |
| meeting | as4_L_R004S01C01_007-M_0008 | 1141.4 | 36.3 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/meetingJ60/voice.jsonl#L4) |
| common | q_e08 | 1133.2 | 96.8 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L8) |
| common | q_y03 | 1115.0 | 106.8 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L11) |
| common | q_f02 | 1110.2 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L9) |
| hard | SSB04340422_lp800 | 1107.4 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L38) |
| meeting | as4_L_R004S01C01_004-M_0016 | 1088.8 | 117.1 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/meetingJ60/voice.jsonl#L2) |
| hard | SSB01970030_noise0 | 1083.8 | 262.4 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L35) |
| meeting | as4_S_R004S02C01_004-F_0238 | 1081.3 | 297.8 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/meetingJ60/voice.jsonl#L6) |
| turns | s2_t07 | 1077.6 | 52.4 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-turns/voice.jsonl#L21) |
| hard | SSB07490091_mixed | 1062.2 | 120.7 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L20) |
| hard | SSB05390268_lp800 | 1055.3 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L30) |
| hard | SSB04340422_clean | 1044.8 | 122.3 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L37) |
| common | w00_weather | 1043.4 | 194.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L1) |
| controls | w00_weather | 1040.3 | 194.6 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-controls/voice.jsonl#L1) |
| turns | s2_t09 | 1026.9 | 118.8 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-turns/voice.jsonl#L23) |
| turns | s1_t06 | 1023.6 | 0.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-turns/voice.jsonl#L6) |
| hard | noise_music_s00_n01_short_statement | 1005.8 | 69.0 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl#L4) |
| common | n01_short_statement | 1003.9 | 132.1 | [voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl#L17) |

### 7.4 回读不一致（可评分且 edits>0）：15

| 场景 | 输入 | edits | 回答 | 回读 |
|---|---|---:|---|---|
| common | w05_cpu_gpu | 1 | CPU和GPU是计算机中两种重要的处理单元，它们在设计和用途上有很大区别。

CPU（中央处理器）负责处理日常计算任务，比如运行操作系统、处理简单指令等。它像大脑，负责协调和控制整个系统的操作。

GPU（图形处理器）最初是为了图形渲染而设计的，现在也用于加速各种计算任务，比如人工智能训练、科学模拟等。它擅长并行处理大量数据，适合处理复杂计算。

简单来说，CPU更适合处理逻辑控制，而GPU更擅长处理大规模并行计算。在现代计算中，两者经常协同工作，以提高整体效率。 | CPU和GPU是计算机中两种重要的处理单元，他们在设计和用途上有很大区别。CPU中央处理器，负责处理日常计算任务，比如运行操作系统、处理简单指令等。它像大脑，负责协调和控制整个系统的操作。GPU图形处理器最初是为了图形渲染而设计的，现在也用于加速各种计算任务，比如人工智能训练、科学模拟等。它擅长并行处理大量数据，适合处理复杂计算。简单来说，CPU更适合处理逻辑控制，而GPU更擅长处理大规模并行计算。在现代计算中，两者经常协同工作，以提高整体效率。 |
| common | q_f02 | 2 | 好的，剪辑确实可以简化操作。跟着教程一步步来，很快就能掌握基本技巧。如果遇到具体问题，随时可以再问我。 | 好的，键集确实可以简化操作。跟着教程一步步来，很快就能掌握基本技巧。如果遇到具体问题，随时可以再问我。 |
| common | q_f09 | 1 | 那一刻，温度透过碗壁传进心里。  
粥的热气模糊了眼，却让眼泪有了形状。  
父亲不再需要言语，只是安静地坐着。  
而儿子终于明白——爱不是言语，是一碗粥的温度。  

这画面像一盏灯，照亮所有被忽略的日常。  
愿我们都能在忙碌中，为所爱的人留一碗热粥。 | 那一刻，温度透过碗壁传进心里，粥的热气模糊了眼，却让眼泪有了形状。父亲不再需要言语，只是安静地坐着。二儿子终于明白，爱不是言语，是一碗粥的温度。这画面像一盏灯，照亮所有被忽略的日常。愿我们都能在忙碌中，为所爱的人留一碗热粥。 |
| common | p01_qf09_pause660 | 1 | 那一刻，温度透过碗壁传进心里。  
粥的热气模糊了眼，却让眼泪有了形状。  
父亲不再需要言语，只是安静地坐着。  
而儿子终于明白——爱不是言语，是一碗粥的温度。  

这画面像一盏灯，照亮所有被忽略的日常。  
愿我们都能在忙碌中，为所爱的人留一碗热粥。 | 那一刻，温度透过碗壁传进心里，粥的热气模糊了眼，却让眼泪有了形状。父亲不再需要言语，只是安静地坐着。二儿子终于明白，爱不是言语，是一碗粥的温度。这画面像一盏灯，照亮所有被忽略的日常。愿我们都能在忙碌中，为所爱的人留一碗热粥。 |
| turns | s1_t11 | 1 | 好的，小刚。 | 好的，笑刚。 |
| turns | s2_t08 | 1 | 第二步最早叫“整理笔记”。 | 第二部最早叫《整理笔记》。 |
| turns | s2_t10 | 2 | 刚才新增的限制条件是整个计划不能超过两个小时。 | 钢材新增的限制条件是：整个计划不能超过两个小时。 |
| hard | noise_babble_s00_w03_fruits | 4 | 冬天穿衬衫要注意保暖和舒适度。  
1. 羊毛混纺衬衫：保暖性好，透气性也合适。  
2. 轻薄棉质衬衫：适合室内空调环境，不易闷热。  
3. 针织开衫：柔软亲肤，可搭配不同外套。  
记得根据天气调整穿着哦。 | 冬天穿衬衫要注意保暖和舒适度。羊毛混纺衬衫，保暖性好，透气性也合适。轻薄棉质衬衫，适合室内空调环境，不易闷热。针织开衫，柔软轻肤，可搭配不同外套。记得根据天气调整穿着哦。 |
| hard | band_telephone_q_f09 | 1 | 那一刻，温度透过碗壁传进心里。  
粥的热气模糊了眼，却让眼泪有了形状。  
父亲不再需要言语，只是安静地坐着。  
而儿子终于明白——爱不是言语，是一碗粥的温度。  

这画面像一盏灯，照亮所有被忽略的日常。  
愿我们都能在忙碌中，为所爱的人留一碗热粥。 | 那一刻，温度透过碗壁传进心里，粥的热气模糊了眼，却让眼泪有了形状。父亲不再需要言语，只是安静地坐着。二儿子终于明白，爱不是言语，是一碗粥的温度。这画面像一盏灯，照亮所有被忽略的日常。愿我们都能在忙碌中，为所爱的人留一碗热粥。 |
| hard | hum_60hz_m18db_q_f09 | 1 | 那一刻，温度透过碗壁传进心里。  
粥的热气模糊了眼，却让眼泪有了形状。  
父亲不再需要言语，只是安静地坐着。  
而儿子终于明白——爱不是言语，是一碗粥的温度。  

这画面像一盏灯，照亮所有被忽略的日常。  
愿我们都能在忙碌中，为所爱的人留一碗热粥。 | 那一刻，温度透过碗壁传进心里，粥的热气模糊了眼，却让眼泪有了形状。父亲不再需要言语，只是安静地坐着。二儿子终于明白，爱不是言语，是一碗粥的温度。这画面像一盏灯，照亮所有被忽略的日常。愿我们都能在忙碌中，为所爱的人留一碗热粥。 |
| hard | SSB07460029_clean | 1 | 这确实是个问题。如果汤米的建议没有被重视，可能意味着我们需要更主动地关注健康议题。建议多与相关机构沟通，确保信息不被遗漏。 | 这确实是个问题。如果汤米的建议没有被重视，可能意味着我们需要更主动的关注健康议题，建议多与相关机构沟通，确保信息不被遗漏。 |
| hard | SSB07490091_clean | 1 | 这个说法需要谨慎看待。业绩预测往往受多种因素影响，包括市场环境、公司战略和外部经济状况等。建议您参考更多可靠信息后再做判断。 | 这个术法需要谨慎看待。业绩预测往往受多种因素影响，包括市场环境、公司战略和外部经济状况等。建议您参考更多可靠信息后再做判断。 |
| hard | SSB07490091_noise0 | 1 | 您提到的“测公司”具体指哪家企业？不同行业和公司的业绩拐点可能因市场环境、政策变化等因素而异。如果您能提供更多背景信息，我可以帮您分析可能的趋势或影响因素。 | 您提到的“策”，公司具体指哪家企业？不同行业和公司的业绩拐点可能因市场环境、政策变化等因素而异。如果您能提供更多背景信息，我可以帮您分析可能的趋势或影响因素。 |
| hard | SSB05390268_mixed | 3 | 你说得对，13公分的身材确实很难被注意到。但这并不意味着它没有意义——在某些场合下，它可能带来意想不到的效果。关键在于如何看待和利用它，而不是被它的存在所限制。 | 你说的对，十三公分的身材确实很难被注意到。但这并不意味着它没有意义，在某些场合下，它可能带来意想不到的效果。关键在于如何看待和利用它，而不是被它的存在所限制。 |
| controls | p01_qf09_pause660 | 1 | 那一刻，温度透过碗壁传进心里。  
粥的热气模糊了眼，却让眼泪有了形状。  
父亲不再需要言语，只是安静地坐着。  
而儿子终于明白——爱不是言语，是一碗粥的温度。  

这画面像一盏灯，照亮所有被忽略的日常。  
愿我们都能在忙碌中，为所爱的人留一碗热粥。 | 那一刻，温度透过碗壁传进心里，粥的热气模糊了眼，却让眼泪有了形状。父亲不再需要言语，只是安静地坐着。二儿子终于明白，爱不是言语，是一碗粥的温度。这画面像一盏灯，照亮所有被忽略的日常。愿我们都能在忙碌中，为所爱的人留一碗热粥。 |

### 7.5 输入转写不完全一致（可评）：32

| 场景 | 输入 | 条件 | 参考 | 识别 | edits | absent/multiple |
|---|---|---|---|---|---:|---|
| common | q_e08 | degraded | 这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家庭加起来还不到两年半的收入。 | 这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家底加起来还不到两年半的收入。 | 1 | 0/0 |
| common | w_30s | degraded | 这个人年收入八万四千美元，两套房子摆在他面前，一套三十一万，一套二十万。换你选了一套。评论区打一个字：大或者小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手。 | 这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪一套？评论区打一个字：大或小。这些不是富人的邻居，平均每年的收入。超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天，就能上手了。 | 3 | 0/0 |
| turns | s1_t09 | degraded | 请总结一下我的情况：名字、城市和忌口分别是什么？ | 请总结一下我的情况：名字、城市和籍口分别是什么？ | 1 | 0/0 |
| turns | s2_t03 | degraded | 现在第二步是什么？ | 现在第二部是什么？ | 1 | 0/0 |
| turns | s2_t04 | degraded | 第三步是什么？ | 第三部是什么？ | 1 | 0/0 |
| turns | s2_t08 | degraded | 第二步最早叫什么？ | 第二部最早叫什么？ | 1 | 0/0 |
| hard | noise_babble_s00_w03_fruits | degraded | 请推荐三种适合冬天吃的水果。 | 请推荐三种适合冬天的衬衫。 | 3 | 0/0 |
| hard | drop_w03_fruits_150ms | degraded | 请推荐三种适合冬天吃的水果。 | 请推荐三适合冬天吃的水果。 | 1 | 0/0 |
| hard | gap_900ms_at450ms_w00_weather | degraded | 今天天气怎么样？ | 今天天。 / 成绩怎么样？ | 2 | 0/1 |
| hard | SSB07460029_lp800 | lp800 | 公共健康机关完全忽略了汤米的话 | 公共健康机关完全忽略了他们的话。 | 2 | 0/0 |
| hard | SSB07460029_noise0 | noise0 | 公共健康机关完全忽略了汤米的话 | 无转写 | 15 | 1/0 |
| hard | SSB07460029_mixed | mixed | 公共健康机关完全忽略了汤米的话 | 公共健康主管，说完全忽略了他们的话。 | 5 | 0/0 |
| hard | SSB07490091_lp800 | lp800 | 多家机构仍预测公司在二零一六年有望迎来业绩拐点 | 多家机构人士预测，公司在二零一六年有望迎来业绩拐点。 | 2 | 0/0 |
| hard | SSB07490091_noise0 | noise0 | 多家机构仍预测公司在二零一六年有望迎来业绩拐点 | 多家机构研估，测公司在二零一六年有望迎来业绩拐点。 | 2 | 0/0 |
| hard | SSB07490091_mixed | mixed | 多家机构仍预测公司在二零一六年有望迎来业绩拐点 | 多家机构和预测公司在二零一六年有望迎来业绩拐点。 | 1 | 0/0 |
| hard | SSB04070406_lp800 | lp800 | 挺好玩儿的吧 | 苹果油的。 | 5 | 0/0 |
| hard | SSB04070406_noise0 | noise0 | 挺好玩儿的吧 | 挺好玩儿的。 | 1 | 0/0 |
| hard | SSB04070406_mixed | mixed | 挺好玩儿的吧 | 挺好，好玩儿的吧。 | 1 | 0/0 |
| hard | SSB01390365_mixed | mixed | 电脑很干净 | 电脑表很干净。 | 1 | 0/0 |
| hard | SSB05390268_mixed | mixed | 十三公分的身材劣势似乎完全起不到任何影响 | 十三公分的身材率，就是似乎完全起不到任何影响。 | 3 | 0/0 |
| hard | SSB01970030_noise0 | noise0 | 北科大展示羽毛球机器人与新生进行比赛 | 北科大展示羽毛球机器人与猩猩进行比赛。 | 2 | 0/0 |
| hard | SSB01970030_mixed | mixed | 北科大展示羽毛球机器人与新生进行比赛 | 北科大展示羽毛球机器，人与机器人进行比赛。 | 3 | 0/0 |
| hard | SSB04340422_lp800 | lp800 | 头发湿漉漉的 | 头发是绿绿的。 | 3 | 0/0 |
| hard | SSB04340422_noise0 | noise0 | 头发湿漉漉的 | 头发是露露的。 | 3 | 0/0 |
| hard | SSB04340422_mixed | mixed | 头发湿漉漉的 | 头发是露露的。 | 3 | 0/0 |
| hard | SSB03750348_mixed | mixed | 别那么看我 | 学那么。 | 3 | 0/0 |
| meeting | as4_L_R004S01C01_001-M_0026 | meeting_ch1 | 行，这个我了解了，嗯那别的其他部门儿呢 | 行，这个我了解了。嗯，有在其他部门呢。 | 4 | 0/0 |
| meeting | as4_L_R004S01C01_004-M_0016 | meeting_ch1 | 像这些人应该给予一定的处罚 | 那这些人应该给予一定的处罚。 | 1 | 0/0 |
| meeting | as4_L_R004S01C01_003-M_0032 | meeting_ch1 | 进行一下儿这个 | 进行一下这个。 | 1 | 0/0 |
| meeting | as4_L_R004S01C01_007-M_0008 | meeting_ch1 | 洗发水儿和洗衣液这种这种就是 | 洗发水和洗衣液这种，这种东西。 | 3 | 0/0 |
| meeting | as4_S_R004S02C01_003-F_0014 | meeting_ch1 | 嗯就是有嗯可以有一些成人舞蹈也有一些少儿舞蹈嘛 | 嗯，就是有，呃，可以有一些成人舞蹈，也有一些少儿舞蹈嘛。 | 1 | 0/0 |
| meeting | as4_S_R004S02C01_002-F_0004 | meeting_ch1 | 我们声乐班儿这边呢是还是采用最传统的就是发传单儿的方式 | 我们声乐班这边呢是还是采用最传统的，就是发传单的方式。 | 2 | 0/0 |

## 8. 打断/取消测试（cutC60）

- 在 `w06_long_input` 迟到重试首包时注入 `barge_in`：markers **1**，发送→确认 **3.3 ms**，打断事件 1 次。
- 已提交分句 **17**（clause_idx 0..16，全部成功且无截尾），重试前音频包 149 个；后续轮回复非空、仅 1 次回复、无多 epoch/误打断：`我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。`。
- 后续轮首声 `voice_ms`：**709.3 ms**；测试进程完成并回收。 运行期最低可用 3162 MiB、峰温 77.31°C、最大新增交换 0.00 MiB（83.5 s）。
- 证据：[cancel.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/cutC60/cancel.json)

## 9. 资源、温度与安全门禁

以下为快照各版本资源门禁表（来自 [cFinal/results.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinal/results.json)）：

| 场景 | 版本 | 有效/计划 | 通过 | 最低可用 MiB | 最高温 °C | 最大新增交换 MiB | 平均/峰值 W |
|---|---|---:|---:|---:|---:|---:|---:|
| 常规 25 | Ah | 14/25 | 14 | 2661.8 | 79.7 | 0.00 | 17.0 / 21.6 |
| 常规 25 | J60 | 25/25 | 25 | 2614.0 | 78.2 | 0.00 | 18.1 / 23.1 |
| 常规 25 | B | 24/25 | 24 | 2481.2 | 82.6 | 0.00 | 17.7 / 23.7 |
| 常规 25 | F32 | 23/25 | 23 | 2791.1 | 80.6 | 0.00 | 18.0 / 23.1 |
| 连续对话 24 | Ah | 0/28 | 0 | 3038.5 | 76.9 | 0.00 | 15.1 / 21.2 |
| 连续对话 24 | J60 | 28/28 | 26 | 3051.3 | 72.6 | 0.25 | 12.6 / 22.7 |
| 连续对话 24 | B | 17/28 | 16 | 2707.2 | 76.8 | 0.50 | 13.6 / 23.3 |
| 连续对话 24 | F32 | 28/28 | 24 | 3041.0 | 73.5 | 0.50 | 12.8 / 22.5 |
| 困难 44 | Ah | 22/44 | 22 | 3061.9 | 78.5 | 0.00 | 17.3 / 21.3 |
| 困难 44 | J60 | 40/44 | 40 | 3045.7 | 79.6 | 0.00 | 18.0 / 23.1 |
| 困难 44 | B | 30/44 | 30 | 2882.2 | 82.3 | 0.25 | 16.5 / 23.6 |
| 困难 44 | F32 | 40/44 | 40 | 3107.0 | 80.1 | 0.00 | 18.0 / 23.0 |
| 按键结束 8 | Ah | 3/8 | 3 | 3057.0 | 77.1 | 0.25 | 16.8 / 20.9 |
| 按键结束 8 | J60 | 8/8 | 8 | 3128.5 | 77.2 | 0.00 | 17.1 / 23.0 |
| 按键结束 8 | B | 8/8 | 8 | 2885.8 | 77.6 | 0.25 | 17.2 / 23.3 |
| 按键结束 8 | F32 | 8/8 | 8 | 3194.6 | 77.1 | 0.00 | 17.1 / 22.8 |
| 会议口语 9 | Ah | 2/9 | 2 | 3096.4 | 75.6 | 0.00 | 16.0 / 20.6 |
| 会议口语 9 | J60 | 9/9 | 9 | 3080.8 | 75.9 | 0.00 | 15.5 / 22.8 |
| 会议口语 9 | B | 9/9 | 9 | 2834.0 | 77.2 | 0.00 | 16.1 / 23.4 |
| 会议口语 9 | F32 | 9/9 | 9 | 3176.3 | 76.1 | 0.75 | 15.5 / 22.7 |

各整机批次均通过 `guard.py` 安全门禁（初始可用 ≥11500 MiB、最低可用 >2150 MiB、最高温 ≤85°C、新增交换 ≤64 MiB）；快照构建另按 `admission/compare16` 要求最低可用 >2400 MiB、峰温 <84°C、新增交换 <32 MiB。

- C 全量五批次最低可用 ≥2614 MiB、峰温 ≤79.59 °C、最大新增交换 ≤0.25 MiB，全部通过 guard 与快照准入（>2400 MiB / <84 °C / <32 MiB）并回收全部子进程。
- 原始 A 受阻与 C61 被否均是实测结论，未覆盖旧标签/旧报告；失败证据保留在 `runs/`、`reports/` 与相关日志中。

## 10. 局限与结论

1. **不能宣称全量 SOTA：** 即使 C 在播放合格/限时/断流/回读等方面优于 Ah/B/F32 中的多数指标，`合格且 ≤350 ms` 仍为 **0/110**，且仍有 21 条长断流、29.52 s 累计断流、5 条不可计时；应如实标注为“当前最佳统一候选”，而不是 SOTA。
2. **A 原始数据缺失：** A 原始三模型同驻触发内存保护；Ah 是代理，不是 A 本体。A 历史 887.5 ms 网关 TTFA 与当前末音首声不可相减。
3. **离线回放模型：** 本报告首声/断流由离线 PCM 回放与客户端收包时间重建，不含实体麦克风末端检测、声卡/扬声器延迟、浏览器调度和人工听感；噪声可能掩盖人声末点。回读/ASR 仅自动筛查，不替代人工盲听与语义评判。
4. **后续优先级：** ① 350 ms 专项：同栈 ASR 214→约 142 ms 归因、`EDGE_TTS_PREBUFFER_MS=0` 门控实验（已知增断流风险）、TTS predictor（约占解码 57%）与首块优化，并保留全部安全/否定/停顿/噪声保护；② 清理剩余长断流、回读编辑与 ASR 错误；③ 人工盲听、真实麦克风/扬声器端到端与数小时热/内存稳定性。

## 11. 证据文件与复现命令

- 候选定义：[C_DEFINITION.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final64/C_DEFINITION.md) · [J60.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J60.json) · [apps/Joint60](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Joint60) · [final60 报告](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final60/REPORT.md)
- 全量验证快照：[reports/cFinal/index.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinal/index.md) · [results.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinal/results.json) · [proof.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinal/proof.json) · [plan.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinal/plan.json)
- 时钟复算：[cFinalClock/report.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalClock/report.md) · [rows.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalClock/rows.json) · [checksums.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalClock/checksums.json)
- 转写合并：[cFinalASR/report.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalASR/report.md) · [rows.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalASR/rows.json)
- A/C 报告与校验：[cFinalAC/report.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalAC/report.md) · [summary.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalAC/summary.json) · [checksums.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cFinalAC/checksums.json)
- 关键运行：[joint60-common](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-common/voice.jsonl) · [joint60-hard](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-hard/voice.jsonl) · [joint60-controls](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-controls/voice.jsonl) · [joint60-turns](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/joint60-turns/voice.jsonl) · [meetingJ60](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/meetingJ60/voice.jsonl) · [rbJ60full](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbJ60full/readback_summary.json) · [cutC60/cancel.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/cutC60/cancel.json)
- 核心命令（在 `devlocal/nx-eval` 下执行）：
  1. `bash final64/run_c_chain.sh`（NX 串行全量 C 五场景 + 回读 + cutC60；guard 拒绝或失败不绕过）
  2. `python3 -B final64/make_snapshot.py --arm J60 --prefix joint60 --meeting meetingJ60 --fit fitJ60 --readback rbJ60full --out reports/cFinal`
  3. `python3 -B final47/clock.py reports/cFinal reports/cFinalClock --scenes common turns hard controls meeting`
  4. `python3 -B integration32/recognition35.py reports/cFinal reports/cFinalASR`
  5. `python3 -B final64/ac_report.py --snapshot reports/cFinal --clock reports/cFinalClock --asr reports/cFinalASR --out reports/cFinalAC --c-arm J60 --c-title 'C（Joint60）' --c-config J60.json`
  6. `python3 -B final64/make_docs_report.py`
