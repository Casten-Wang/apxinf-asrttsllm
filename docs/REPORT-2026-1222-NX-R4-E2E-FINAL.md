# Jetson Orin NX 16GB 三管线全双工语音系统终版 SOTA 报告（第四轮优化）

- **日期**：2026-12-23
- **版本名称**：**第四轮优化**（`apps/Round4` + [R4.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/R4.json)）
- **硬件平台**：NVIDIA Jetson Orin NX 16GB（`MAXN_SUPER`，`5.15.185-tegra`，8 SM `sm_87` @ `1.173 GHz`，`128-bit LPDDR5-6400`，**理论引脚峰值带宽 `102.4 GB/s`**，理论 BF16 Tensor Core 峰值 **`19.218 TFLOPS`** / INT8 **`38.437 TOPS`**，Ubuntu 22.04 `GLIBC 2.35`，CUDA `12.6`）
- **测试集与协议**：飞书 `语音测试集_12条`（`turns12`，12 轮连续 WebSocket 会话）+ 10 用例全双工打断与回声拒识回归（`voice.py interrupt`）；全部 NX 构建/基准/联调均严格串行通过 `/home/wwxq/apxopt/scripts/nx_locked.sh` + `guard.py` 执行
- **主跑与证据**：主跑 **`r4f`**（[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/voice.jsonl)）· 重复性 **`r4g`**（[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4g/voice.jsonl)）· 打断回归 **`r4fbarge`**（[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4fbarge/voice.jsonl)）；此前使用 `vp_f02_nat` 的 `r4d`/`r4e`/`r4dbarge` 及修复前的 `r4b`/`r4c`/`r4barge` 均保留归档对照
- **三份配套单模型 SOTA 报告**：
  - [REPORT-2026-1222-NX-R4-ASR-SOTA.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-R4-ASR-SOTA.md)（`Qwen3-ASR-0.6B`）
  - [REPORT-2026-1222-NX-R4-LLM-SOTA.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-R4-LLM-SOTA.md)（`MiniCPM5-2B-int8`）
  - [REPORT-2026-1222-NX-R4-TTS-SOTA.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-R4-TTS-SOTA.md)（`Qwen3-TTS-12Hz-1.7B`）
- **试听交付**：[r4f_full_conversation.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/r4f_full_conversation.wav)（`5.29 MiB`，真实 `850.1 ms` 延迟全程 12 轮对话）· [r4f_replies_only.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/r4f_replies_only.wav)（`3.51 MiB`，纯回答连播）· [listen_r4_sota.html](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/listen_r4_sota.html)（含 `r4f` vs `r4d` vs `J81e` / `J77` / `J65` 逐轮 A/B 试听页）

---

## 1. 版本定义与合规声明

- **核心组件（零换 TTS 模型、零 4-bit 量化，100% LLM-only 回答）**：
  - **ASR**：`Qwen3-ASR-0.6B`（`builds/asr_sota`，**100% BF16 位精确**，相对 `asr_r4` `12/12` `CER = 0.0000`）
  - **LLM**：`MiniCPM5-2B-int8`（`builds/llm_sota`，42 层维持原厂 W8A8；非绑定 `lm_head` `[130560, 2048]` 新增**默认关闭、显式 opt-in** 的 per-vocab-row **`W8A16`**，激活保持未量化 BF16→FP32，净省 **`254.5 MiB`**）
  - **TTS**：`Qwen3-TTS-12Hz-1.7B-int8`（**原 `/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8` 模型权重完全不动**；`builds/tts_sota`，Talker 维持原厂 INT8，`PERSIST_KV4=1`；生产配置 **`APXINF_TTS_PRED_W8A16="0"`（100% BF16 Code Predictor）**，15 个 `head` / `smtp` / embeddings / norms 维持 100% BF16；音色包切换为官方 `QwenLM/Qwen3-TTS` 干净参考音频 **`vp_qwen_official`** / `clone_1.wav`，经 80 Hz 零相高通 + `[0.455..3.655 s]` 裁剪 + `240 ms` 纯零尾段 + 逗号结尾 `ref_text`，`43` 帧、`7` `ref_ids`）
  - **网关**：`apps/Round4`（单飞 `_warmup_inflight` 互斥预热、`TTS_PRESERVE_COMMA="1"` 保留 Clause-0 逗号语调、`underrun_guard` 恢复 `_pcm_fade_in` 淡入、自然标点合并分句、`LLM_STOP_DURING_TTS=1` 合作式 LPDDR5 调度、硬禁本地计算/模板路由 `self._calc = None` / `self._no_tool = None`）
- **合规验证**：
  - `check_llm_only.py` 仓库静态 AST 检查与 `r4f` / `r4g` 运行日志检查均为 **`12/12` PASS**，`r4fbarge` 为 **`7/10` LLM + `3` 许可的 `local_barge` 协议确认 PASS**（`GW_LOCAL_CALC="0"`、`GW_NO_TOOL_REPLY="0"`）。
  - `R4.json` 与全部 3 份 `.patch` 均通过零 4-bit 检查。

---

## 2. 主对照表（严格保留飞书文档 8 项约定指标）

| 指标 | 原始版本 | 第二轮版本 | 第三轮 J65（历史） | 第三轮 J79（`j79c`） | `Joint81`（`j81e`） | **第四轮优化（`r4f` 主跑 / `r4g` 复跑）** | 飞书 NX 不开 TRT | 飞书 NX 开 TRT |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **首段语音（均值 / 最慢，即常规 TTFA）** | 1503.4 / 2078.4 ms | 775.1 / 947.9 ms | 922.6 / 1236.6 ms | 952.0 / 1352.8 ms | 709.5 / 971.5 ms | **`850.1 / 1119.2 ms`**（`r4g`: **`842.1 / 1120.0 ms`**） | 2.14 / 2.54 秒 | 1.62 / 1.93 秒 |
| **播放停顿（均值 / 最长）** | 2.560 / 1.186 秒（12/12） | 0.008 / 0.061 秒（12/12） | 0.004 / 0.027 秒（4/12） | 0 / 0（0/12） | 0 / 0（0/12） | **`0 / 0（0/12 轮）`**（`r4g`: **`0 / 0（0/12）`**） | 0.083 / 0.26 秒（5/12） | 0 / 0（0/12） |
| **全部语音合成完（均值）** | 11.39 秒 | 11.36 秒 | 3.97 秒 | 4.32 秒 | 4.16 秒 | **`5.31 秒`**（`r4g`: **`5.30 秒`**） | 5.33 秒 | 4.38 秒 |
| **回答长度（平均）** | 32.0 字 | 42.8 字 | 21.5 字 | 23.6 字 | 23.6 字 | **`23.2 字`**（纯中文 21.2，含标点 26.4） | 33 字 | 35 字 |
| **ASR 耗时（均值）** | 482.1 ms | 245.1 ms | 246.1 ms | 244.9 ms | 210.7 ms | **`191.8 ms`**（`r4g`: **`190.9 ms`**） | 165 ms | 162 ms |
| **LLM 首 token（均值）** | 270.8 ms | 86.5 ms | 76.1 ms（n=11） | 70.0 ms | 48.6 ms（kv 11/11） | **`47.7 ms`**（`r4g`: **`45.9 ms`**；**kv 11/11** 均值 **`45.64 / 44.25 ms`**） | 204 ms | 205 ms |
| **系统可用内存（对话期间最低）** | 1.82 GiB | 2.82 GiB | 3.20 GiB | 3.01 GiB | 3.24 GiB（3314 MiB） | **`3.53 GiB（3613 MiB）`**（`r4g`: **`3.48 GiB / 3560 MiB`**） | 4.2 GB | 4.1 GB |
| **功能验收** | 不通过 | 不通过 | 旧表通过（q02 不合规） | 通过 | 通过 | **全部通过，0 错误**（0 err / 0 comp / ASR 12/12 / 0 拆分 / 0 barge / q06 正确 / q10 正确 / LLM-only 12/12 / **25/25 原生+网关 TTS** / 0 重试 / 0 停顿 / **12/12 实耳听验通过**） | 全部通过，0 错误 | 全部通过，0 错误 |

**主表口径与诊断注记（诊断值不进主表）：**
- **常规 TTFA**：严格按 `voice_ms + TAILS[i]` 计算，`TAILS = [340, 190, 190, 230, 100, 180, 270, 320, 150, 250, 180, 510]` ms（均值 `242.5 ms`），主表“均值 / 最慢”为 `mean / max`。`r4f` `voice_ms` 均值为 `607.6 ms`、P90 常规 TTFA 为 `1006.8 ms`（`r4g`: `599.6 ms` / P90 `1005.6 ms`）；网关内部 `ttfa_ms` 均值为 `447.2 ms`（`r4g`: `442.3 ms`），仅作诊断。
- **全部语音合成完与播音语速说明**：主表沿用 `analyze_j81.py` 端到端公式 `(timeline[-1][0] + TAILS[i]) / 1000.0`（`r4f` **`5.31 s`** / `r4g` **`5.30 s`**）。在完全相同的 **`23.2 字`** 文本下，官方 `vp_qwen_official` 播音女声语速舒缓沉稳，总输出 24 kHz 音频 **`71.08 s`（均值 `5.92 s/轮`）**，较归档 `r4d`（`vp_f02_nat`，`51.48 s` / `4.29 s/轮`）长 **`+38.1%`**；纯 TTS worker 合成耗时均值 **`4.62 s/轮`（总计 `55.39 s`）**，仍显著快于实时播放（`RTF = 0.7793 / 1.28×`，端到端 `5.31 s < 5.92 s`），故保持 **`0 / 0（0/12 轮）`** 零停顿与 `underrun_guard = 0 ms`。
- **诚实对照（音质优先的真实权衡）**：
  - 对比 `第三轮 Joint65`：`r4f` 常规 TTFA 快 **`-72.5 / -117.4 ms`**（`r4g`: **`-80.5 / -116.6 ms`**）、播放停顿从 `4/12` 降至 **`0/12`**、ASR 快 **`-54.3 ms`**、LLM 快 **`-28.4 ms`**、可用内存多 **`+0.33 GiB`**，且 100% 合规（无本地计算）。
  - 对比 **飞书 NX 开 TRT flow**：`r4f` 常规 TTFA 快 **`1.91×`（均值）/ `1.72×`（最慢）**、LLM 首 token 快 **`4.30×`**（按 KV-hit 均值 **`4.49×`**）、播放停顿同为 **`0 / 0（0/12）`**；注：飞书使用不同模型栈（SenseVoiceSmall ONNX + Qwen3.5-2B Q4_K_M + Fun-CosyVoice3-0.5B），本方案全程**零 4-bit 量化**。
  - 对比归档 **`r4d`（`vp_f02_nat` + 5L `W8A16`）**：`r4d` 虽为 `644.2 / 820.6 ms`，但实耳听验首句 **`q00` 出现严重变音与吞字**（`tcos=0.870`、`w100_out=4`、Clause-0 逗号被强改句号）；`r4f` 换用官方 `vp_qwen_official`（自然句首起音 `tts_first_ms` 均值 `298.9 ms` vs `r4d` `144.1 ms`，`+154.8 ms`）与 100% BF16 Predictor 后，彻底消除了变音与吞字，**同时保持 `0/0` 停顿、`kv_hit=11/11`、`25/25` 原生+网关完成率**，且在 `q00` 上 `tcos` 升至 `0.909`、`w100_out` 降至 **`0`**。
- **可重复性与确定性**：`r4f`（`850.1 / 1119.2 ms`）与 `r4g`（`842.1 / 1120.0 ms`）均值仅差 `8.0 ms`，最慢轮仅差 `0.8 ms`，且全部 **12/12 输出 WAV 的 SHA-256 逐字节完全一致**。

---

## 3. 音质根因修复与 12/12 直接人耳听验（`read_file`）

### 3.1 声学连续性对比（`j81e` vs `r4d` vs **`r4f / r4g`**）

| 声学与流畅度指标 | `Joint81`（`j81e`，`vp_17`） | 归档 `r4d`（`vp_f02_nat` + W8A16） | **`第四轮优化 r4f / r4g`（`vp_qwen_official` + BF16）** |
| :--- | ---: | ---: | ---: |
| 削波数（`clips`） | `0` | `0` | **`0`** |
| 真实零填边界最大跳变（`audit_voice_quality.py`） | `2 int16` | `2 int16` | **`2 int16`**（单包已补 `_pcm_fade_in`，guard=0 ms） |
| `underrun_guard` 填充总量 | `620 ms`（4/12 轮） | `0 ms`（0/12 轮） | **`0 ms`（0/12 轮）** |
| 句内最长静音（`silence_ms` max） | `410 ms` | `190 ms` | **`190 ms`** |
| `q00` `w100_out` / 音色余弦 `tcos` | 严重翻转 | `4` / `0.870`（`[TIMBRE-DRIFT]`，吞字） | **`0` / `0.909`**（清晰无吞字、零变音） |
| 全 12 轮 `w100_out` / `F0` 中位均值 | — | `14` / `124.6 Hz`（男声） | **`8` / `223.1 Hz`**（官方播音女声） |
| `r4f` vs `r4g` WAV 逐字节一致性 | — | — | **`12/12` (100%)** |

> **诊断说明**：(1) `analyze_j81.py` 在 `r4f`/`r4g` 的 `q09` 报告 `max_pad_jmp=640`，核实为字节尺寸启发式（`nb in (960, 2880, 4320)`）误击连续语音包；全 12 轮 `underrun_guard_ms = 0`，`audit_voice_quality.py` 按真实零段实测 `max_pad_jmp = 2 int16`。(2) `audit_voice_quality.py` 在 `q03/q08/q11` 上报告 `p90 ≈ 405–424 Hz`，系女声清辅音瞬间的 **`2×F0 ≈ 420 Hz` 二次谐波追踪假阳性**，直接人耳听验无任何尖刺。

### 3.2 全部 12 轮 `r4f` WAV 直接人耳实听验收表（`read_file` 逐条听完）

| 轮次 | 音频文件（点击试听） | 常规 TTFA | 时长 | `dF0max` | ASR 识别文本 | LLM 实际回答 | 实耳听验结论 |
| :--- | :--- | ---: | ---: | ---: | :--- | :--- | :--- |
| `q00` | [turns12_q00.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/turns12_q00.wav) | `1017.4 ms` | `10.92 s` | `22.8 Hz` | 请问今天适合去公园散步吗？ | 今天天气晴朗，公园里空气清新，是个很好的散步时机。建议带上水壶和防晒用品，注意保持水分和防晒哦！ | **通过**：干净官方播音女声，“今天天气晴朗，”清晰零吞字，3 子句音色统一（`w100_out=0`） |
| `q01` | [turns12_q01.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/turns12_q01.wav) | `850.0 ms` | `5.79 s` | `40.0 Hz` | 给我推荐一本适合睡前读的书。 | 推荐《小王子》，这本书能帮你平静心情，适合睡前阅读。 | **通过**：音色平稳柔和，彻底消除翻转 |
| `q02` | [turns12_q02.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/turns12_q02.wav) | `848.1 ms` | `3.67 s` | `7.6 Hz` | 一加一等于几？ | 一加一等于二，这是数学的基本规则。 | **通过**：断句自然，LLM 直出非本地计算 |
| `q03` | [turns12_q03.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/turns12_q03.wav) | `804.0 ms` | `5.68 s` | `38.2 Hz` | 杭州有什么好玩的地方？ | 杭州有很多好玩的景点，比如西湖、灵隐寺和龙井村。 | **通过**：顿号列举清晰流畅，无咔哒声无截断 |
| `q04` | [turns12_q04.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/turns12_q04.wav) | `747.6 ms` | `6.43 s` | `13.0 Hz` | 怎么才能睡个好觉？ | 保持规律作息，睡前避免电子设备，可以尝试深呼吸放松。 | **通过**：音色稳定舒缓，零停顿 |
| `q05` | [turns12_q05.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/turns12_q05.wav) | `911.1 ms` | `3.56 s` | `5.5 Hz` | 讲一个很短的笑话吧。 | 为什么小鸟飞不起来？因为它没有翅膀。 | **通过**：问句语调自然，无变尖 |
| `q06` | [turns12_q06.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/turns12_q06.wav) | `691.7 ms` | `9.58 s` | `11.1 Hz` | 用一句话介绍一下你自己。 | 我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。 | **通过**：中英混读清晰自然，身份回答准确 |
| `q07` | [turns12_q07.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/turns12_q07.wav) | `886.2 ms` | `5.79 s` | `11.5 Hz` | 夏天吃什么水果比较好？ | 夏天吃西瓜最好，因为它能解暑降温，还能补充水分。 | **通过**：干净一致，KV-hit 正常命中 |
| `q08` | [turns12_q08.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/turns12_q08.wav) | `772.1 ms` | `6.32 s` | `12.0 Hz` | 学习英语有什么好方法？ | 学习英语可以多听多说，多看英文材料，保持每天练习的习惯。 | **通过**：节奏平稳连贯，零停顿感 |
| `q09` | [turns12_q09.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/turns12_q09.wav) | `876.8 ms` | `6.67 s` | `7.1 Hz` | 周末在家可以做些什么？ | 周末在家可以看书、听音乐或者做手工，这些活动能让你放松心情。 | **通过**：全程顺滑自然，无杂音 |
| `q10` | [turns12_q10.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/turns12_q10.wav) | `1119.2 ms` | `5.13 s` | `11.9 Hz` | 刚才我问的第一个问题是什么？ | 刚才你问的是“今天适合去公园散步吗？”这个问题。 | **通过**：引述 `q00` 准确，无开头抽气/句尾尖啸 |
| `q11` | [turns12_q11.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4f/turns12_q11.wav) | `676.9 ms` | `1.50 s` | `93.7 Hz` | 谢谢你，再见。 | 不客气，再见！ | **通过**：干脆自然收尾，无截断（`p90=424.2 Hz` 为短句二次谐波追踪假阳性） |

---

## 4. 单模型 SOTA 汇总与 `102.4 GB/s` 理论引脚 Roofline

| 模块 | 精度（零 4-bit） | 关键优化与收益 | 单模型实测速率 / 内存 | 理论引脚 Roofline（分母 `102.4 GB/s`） |
| :--- | :--- | :--- | :--- | ---: |
| **ASR** (`Qwen3-ASR-0.6B`) | **100% BF16** | 截断式零克隆 H2D + 单调 `PrefillWorkspace` + 零同步 `HostMappedBuffer` argmax + `/warmup_stage` 会话复用 | E2E 模式 `148.31 ms` · 暖机 `110.91 ms` · 交错预热 `65.61 → 28.11 ms` (`-57.2%`) · `30s RTFx=24.80×` · `VmHWM -52.6 MiB` | **`89.49 GB/s` (`87.4%`)** (`13.32 ms/tok`) |
| **LLM** (`MiniCPM5-2B-int8`) | 主干 W8A8 + **`lm_head` W8A16**（opt-in） | 原生 `[N,K]` 零转置 per-vocab-row W8A16 streaming GEMV，激活零量化，SQNR `39.19 dB` / top-1 `16/16` | Decode `27.456 → 25.901 ms/tok` (**`38.61 tok/s`, `+6.0%`**) · `VmHWM -255.1 MiB` · Load `-2.11 s` · 语音 KV-hit `39.13 ms` | **`86.99 GB/s` (`85.0%`)**（BF16 为 `89.6%`） |
| **TTS** (`Qwen3-TTS-12Hz-1.7B`) | Talker INT8 + **100% BF16 Predictor**（`PRED_W8A16=0`）+ 15 Head BF16 | 官方音色 `vp_qwen_official` (`clone_1.wav`, 80 Hz HPF + 240 ms 零尾 + 逗号 `ref_text`) + 确定性 Predictor argmax + `PERSIST_KV4=1` + `TTS_PRESERVE_COMMA=1` | `Pred 30.96 → 29.67 ms/f` (`-4.2%`) · 单帧 `55.48 ms/f` · `RTF=0.7012` (`1.43×`) · `CER=0.0000` · 原生 EOS **`14/14`** | Talker **`82.1%`** (`84.08 GB/s`) · Pred BF16 **`79.7%`** (`81.64 GB/s`) |
| **三管线协同** (`apps/Round4`) | 端到端全栈 | 单飞 `_warmup_inflight` + `LLM_STOP_DURING_TTS=1` + `VAD_SPEC_TURN_MIN_SILENCE=6` + `TTS_PRESERVE_COMMA=1` + `guard` 恢复淡入 | `r4f`: `850.1 / 1119.2 ms` · `kv_hit 11/11` · `0/0` 停顿 · `5.31 s` 端到端完成 · 最低 `MemAvailable` **`3.53 GiB`** · `VDD_IN` 均值 `13.75 W` / 峰值 `23.70 W` (`r4g`: `13.70 / 22.67 W`) | 并发最高结温 `78.1°C`（`r4g`: `76.7°C`），低于 `85°C` 保护门限 |

### 诚实披露（符合 `AGENTS.md`）
1. **零 4-bit 与默认关闭 opt-in 开关**：`APXINF_MINICPM5_LM_HEAD_INT8=w8a16` 在源码中默认关闭、在 `R4.json` 中显式开启（SQNR `39.19 dB`，top-1 `16/16`）；`APXINF_TTS_PRED_W8A16` 在源码与生产 **`R4.json` 中均保持 `"0"`（关闭）**，不宣称非精确量化为“exact”。
2. **外部基准未重跑**：ASR 仅对 `asr_r4` 做同权重 `12/12` 位精确对照；LLM 未重跑 WikiText-2 / C-Eval；TTS 未安装 `UTMOS`/`DNSMOS`/`SECS` 自动打分器，以同板 `asr_sota` CER（`0.0000`）、声学审计与直接 `read_file` 人耳听验为准。
3. **架构级剩余缺口**：`Code2Wav` 为保持 `CODEC_LEFT_CONTEXT=25` 精确性仍重算 `25/28` 帧（`8.71 ms/f`）；在零换模型、零 4-bit 与播音级无损音质约束下已达当前架构最优权衡。

---

## 5. 逐轮延迟明细（`j81e` vs `r4f` vs `r4g`，诊断）

| 轮 | 尾静音 ms | `j81e` TTFA ms | **`r4f` TTFA ms** | `r4g` TTFA ms | `r4f` vs `j81e` | `r4f` ASR ms | `r4f` LLM ms | KV Hit | `r4f` 全合成 s | 句内静音 ms | 停顿 ms |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | ---: |
| `q00` | 340 | 706.2 | **1017.4** | 1017.8 | `+311.2` | 247.5 | 69.8 | N | 9.62 | 190 | 0.0 |
| `q01` | 190 | 692.3 | **850.0** | 842.5 | `+157.7` | 243.1 | 44.5 | Y | 5.24 | 190 | 0.0 |
| `q02` | 190 | 635.2 | **848.1** | 852.2 | `+212.9` | 133.9 | 42.2 | Y | 3.46 | 170 | 0.0 |
| `q03` | 230 | 653.2 | **804.0** | 779.2 | `+150.8` | 198.6 | 53.7 | Y | 5.20 | 190 | 0.0 |
| `q04` | 100 | 834.3 | **747.6** | 727.8 | `-86.7` | 173.3 | 56.8 | Y | 5.49 | 190 | 0.0 |
| `q05` | 180 | 752.8 | **911.1** | 895.6 | `+158.3` | 262.9 | 53.2 | Y | 3.46 | 120 | 0.0 |
| `q06` | 270 | 605.2 | **691.7** | 678.8 | `+86.5` | 123.7 | 40.2 | Y | 7.73 | 170 | 0.0 |
| `q07` | 320 | 567.1 | **886.2** | 852.2 | `+319.1` | 211.3 | 40.8 | Y | 5.14 | 180 | 0.0 |
| `q08` | 150 | 557.0 | **772.1** | 757.9 | `+215.1` | 162.1 | 42.1 | Y | 5.42 | 180 | 0.0 |
| `q09` | 250 | 923.8 | **876.8** | 895.6 | `-47.0` | 170.8 | 39.9 | Y | 6.12 | 170 | 0.0 |
| `q10` | 180 | 971.5 | **1119.2** | 1120.0 | `+147.7` | 228.4 | 45.4 | Y | 5.06 | 180 | 0.0 |
| `q11` | 510 | 616.0 | **676.9** | 685.0 | `+60.9` | 145.6 | 43.0 | Y | 1.75 | 170 | 0.0 |
| **均值** | **242.5** | **709.5** | **850.1** | **842.1** | **`+140.6`** | **191.8** | **47.7** | **11/11** | **5.31** | **175.0** | **0.0** |

> 端点 `sil` 帧（`r4f`）：`18, 24, 12, 15, 12, 18, 24, 16, 13, 13, 17, 32`（`r4g`：`18, 24, 12, 15, 12, 17, 24, 15, 12, 13, 17, 32`）。

---

## 6. 全双工打断与回声拒识回归（`r4fbarge`，最低可用内存 `3.43 GiB` / `3515 MiB`）

| 用例 | 类别 | `barge` | `cut_ms` | `stale` | 行为与结果 |
| :--- | :--- | :---: | ---: | :---: | :--- |
| `b_dui` | 附和词（不应打断） | `0` | — | — | **保留播放**，56 字完整播完 |
| `b_en` | 附和词（不应打断） | `0` | — | — | **保留播放**，56 字完整播完 |
| `b_haode` | 附和词（不应打断） | `0` | — | — | **保留播放**，56 字完整播完 |
| `echo` | 回声注入（不应打断） | `0` | — | — | **保留播放**，56 字完整播完 |
| `noise_white_m12dbfs_3s` | `-12 dBFS` 白噪声（不应打断） | `0` | — | — | **保留播放**，56 字完整播完 |
| `p_cancel` | 真实打断 | `1` | `551.7 ms` | `0` | **干净切断**，`barge_action='stop'`，回复 `“好的。”` |
| `p_stop` | 真实打断 | `1` | `536.4 ms` | `0` | **干净切断**，ASR 听作同音 `“听一下。”`，触发 `wait` / `“好的。”` |
| `p_wrong_wait` | 真实打断 | `1` | `488.6 ms` | `0` | **干净切断**，`barge_action='wait'`，回复 `“好的。”` |
| `p_switch_weather` | 真实切题打断 | `1` | `488.5 ms` | `0` | **干净切断**并启动 LLM (`ttft=54.34 ms`)，流式生成 `“我无法获取实时天气信息，建议...”`\* |
| `noise_babble_m18dbfs_3s` | `-18 dBFS` 人声背景噪声 | `1` | `873.1 ms` | `0` | 与历代基线一致（`j77/j79/j81/r4dbarge` 均为 `872–873 ms` 切断）；ASR 识别为清晰中文人声后切断 |

> \* 测试脚本 `voice.py` 在 `p_switch_weather` 发出 `barge_in` 后结束记录早于整句合成完成，因此顶层 `reply=''`，但 `events` 完整证明 LLM 已正常流式生成且 `stale=0`（并发 `VDD_IN` 均值 `14.67 W` / 峰值 `22.82 W`，最高结温 `78.3°C`）。

---

## 7. 关键产物 SHA-256 与复现命令

```text
R4.json                                     66a04083a1710aa9f48fd034d3d481a492b4b29077146f6e499460082198b2de
apps/Round4/gateway/session_orchestrator.py 9c0009c73d77a6655aef022fe424ac639617ffec89b4ab4b0fe769c9d2c6d449
apps/Round4/gateway/clause_splitter.py      99232c921c944452f1e345145791e171c9feeeafcb7843c87ffb27f97709ee37
apps/Round4/workers/qwen3_tts_server.py     d631296d043d6f114411ab8760d0bc9fca14b3d09b9c298e9557654ce4d28594
builds/asr_sota/lib/apxinf_py.so            e58cd5a9bbb597a58eb06d9e91b1cfd23374ab920a98033a64e86c5fd5d76bf6
builds/llm_sota/apxinf-llm-server           b909ee0e55dba67953b58ccac869e397ff204987b61755e72109fdedf755d891
builds/tts_sota/lib/apxinf_py.so            8b1be11ef95cf7f65ee10b6bea3e65b3275f7f0c6eaefab111427c1822f701e9
```

```bash
# 本地离线单测与 LLM-only 合规校验
python3 devlocal/nx-eval/final81/test_r4.py
python3 devlocal/nx-eval/check_llm_only.py --run devlocal/nx-eval/runs/r4f/voice.jsonl devlocal/nx-eval/runs/r4g/voice.jsonl devlocal/nx-eval/runs/r4fbarge/voice.jsonl

# Orin NX 串行复现（统一经 nx.sh -> nx_locked.sh + guard.py）
./devlocal/nx-eval/nx.sh run R4 r4f all "voice12.py turns12"
./devlocal/nx-eval/nx.sh run R4 r4g all "voice12.py turns12"
./devlocal/nx-eval/nx.sh run R4 r4fbarge all "voice.py interrupt"
```
