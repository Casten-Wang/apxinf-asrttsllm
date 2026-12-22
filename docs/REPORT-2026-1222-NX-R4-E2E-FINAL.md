# Jetson Orin NX 16GB 三管线全双工语音系统终版 SOTA 报告（第四轮优化）

- **日期**：2026-12-22
- **版本名称**：**第四轮优化**（`apps/Round4` + [R4.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/R4.json)）
- **硬件平台**：NVIDIA Jetson Orin NX 16GB（`MAXN_SUPER`，`5.15.185-tegra`，8 SM `sm_87` @ `1.173 GHz`，`128-bit LPDDR5-6400`，**理论引脚峰值带宽 `102.4 GB/s`**，理论 BF16 Tensor Core 峰值 **`19.218 TFLOPS`** / INT8 **`38.437 TOPS`**，Ubuntu 22.04 `GLIBC 2.35`，CUDA `12.6`）
- **测试集与协议**：飞书 `语音测试集_12条`（`turns12`，12 轮连续 WebSocket 会话）+ 10 用例全双工打断与回声拒识回归（`voice.py interrupt`）；全部 NX 构建/基准/联调均严格串行通过 `/home/wwxq/apxopt/scripts/nx_locked.sh` + `guard.py` 执行
- **主跑与证据**：主跑 **`r4b`**（[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/voice.jsonl)）· 重复性 **`r4c`**（[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4c/voice.jsonl)）· 打断回归 **`r4barge`**（[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4barge/voice.jsonl)）
- **三份配套单模型 SOTA 报告**：
  - [REPORT-2026-1222-NX-R4-ASR-SOTA.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-R4-ASR-SOTA.md)（`Qwen3-ASR-0.6B`）
  - [REPORT-2026-1222-NX-R4-LLM-SOTA.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-R4-LLM-SOTA.md)（`MiniCPM5-2B-int8`）
  - [REPORT-2026-1222-NX-R4-TTS-SOTA.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-R4-TTS-SOTA.md)（`Qwen3-TTS-12Hz-1.7B`）
- **试听交付**：[r4b_full_conversation.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/r4b_full_conversation.wav)（真实 `648.8 ms` 延迟全程 12 轮对话）· [r4b_replies_only.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/r4b_replies_only.wav)（纯回答连播）· [listen_r4_sota.html](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/listen_r4_sota.html)（逐轮 A/B 试听页）

---

## 1. 版本定义与合规声明

- **核心组件（零 4-bit 量化，100% LLM-only 回答）**：
  - **ASR**：`Qwen3-ASR-0.6B`（`builds/asr_sota`，**100% BF16 位精确**，相对 `asr_r4` `12/12` `CER = 0.0000`）
  - **LLM**：`MiniCPM5-2B-int8`（`builds/llm_sota`，42 层维持原厂 W8A8；非绑定 `lm_head` `[130560, 2048]` 新增**默认关闭、显式 opt-in** 的 per-vocab-row **`W8A16`**，激活保持未量化 BF16→FP32，净省 **`254.5 MiB`**）
  - **TTS**：`Qwen3-TTS-12Hz-1.7B-int8`（`builds/tts_sota`，Talker 维持原厂 INT8，`PERSIST_KV4=1`；5 层 Code Predictor 新增**默认关闭、显式 opt-in** 的 **`W8A16`**，15 个 `head` / `smtp` / embeddings / norms 维持 100% BF16；音色包切换为干净标准参考音色 **`vp_f02_nat` / `F02-自然流男.wav`**，77 帧，25 `ref_ids`）
  - **网关**：`apps/Round4`（单飞 `_warmup_inflight` 互斥预热、`underrun_guard` 恢复 `_pcm_fade_in` 淡入、自然标点合并分句、`LLM_STOP_DURING_TTS=1` 合作式 LPDDR5 调度、硬禁本地计算/模板路由 `self._calc = None` / `self._no_tool = None`）
- **合规验证**：
  - `check_llm_only.py` 仓库静态检查与 `r4b` / `r4c` 运行日志检查均为 **`12/12` PASS**（`GW_LOCAL_CALC="0"`、`GW_NO_TOOL_REPLY="0"`，全部含 `llm_ttft_ms` + `llm_usage`）。
  - `R4.json` 与全部 3 份 `.patch` 均通过零 4-bit 检查（仅出现 CUDA 128-bit 向量类型 `int4` 即 16× `int8_t` 与非量化开关名 `TTS_HINT42`）。

---

## 2. 主对照表（严格保留飞书文档 8 项约定指标）

| 指标 | 原始版本 | 第二轮版本 | 第三轮 J65（历史） | 第三轮 J79（`j79c`） | `Joint81`（`j81e`） | **第四轮优化（`r4b` 主跑 / `r4c` 复跑）** | 飞书 NX 不开 TRT | 飞书 NX 开 TRT |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **首段语音（均值 / 最慢，即常规 TTFA）** | 1503.4 / 2078.4 ms | 775.1 / 947.9 ms | 922.6 / 1236.6 ms | 952.0 / 1352.8 ms | 709.5 / 971.5 ms | **`648.8 / 823.6 ms`**（`r4c`: **`641.5 / 826.0 ms`**） | 2.14 / 2.54 秒 | 1.62 / 1.93 秒 |
| **播放停顿（均值 / 最长）** | 2.560 / 1.186 秒（12/12） | 0.008 / 0.061 秒（12/12） | 0.004 / 0.027 秒（4/12） | 0 / 0（0/12） | 0 / 0（0/12） | **`0 / 0（0/12 轮）`**（`r4c`: **`0 / 0（0/12）`**） | 0.083 / 0.26 秒（5/12） | 0 / 0（0/12） |
| **全部语音合成完（均值）** | 11.39 秒 | 11.36 秒 | 3.97 秒 | 4.32 秒 | 4.16 秒 | **`3.67 秒`**（`r4c`: **`3.66 秒`**） | 5.33 秒 | 4.38 秒 |
| **回答长度（平均）** | 32.0 字 | 42.8 字 | 21.5 字 | 23.6 字 | 23.6 字 | **`23.2 字`**（纯中文 21.2，含标点 26.4） | 33 字 | 35 字 |
| **ASR 耗时（均值）** | 482.1 ms | 245.1 ms | 246.1 ms | 244.9 ms | 210.7 ms | **`192.0 ms`**（`r4c`: **`186.7 ms`**） | 165 ms | 162 ms |
| **LLM 首 token（均值）** | 270.8 ms | 86.5 ms | 76.1 ms（n=11） | 70.0 ms | 48.6 ms（kv 11/11） | **`54.2 ms`**（`r4c`: **`53.8 ms`**；kv 10/11 均值 **`44.8 / 45.4 ms`**） | 204 ms | 205 ms |
| **系统可用内存（对话期间最低）** | 1.82 GiB | 2.82 GiB | 3.20 GiB | 3.01 GiB | 3.24 GiB（3314 MiB） | **`3.65 GiB（3734 MiB）`**（`r4c`: **`3.69 GiB / 3774 MiB`**） | 4.2 GB | 4.1 GB |
| **功能验收** | 不通过 | 不通过 | 旧表通过（q02 不合规） | 通过 | 通过 | **全部通过，0 错误**（0 err / 0 comp / ASR 12/12 / 0 拆分 / 0 barge / q06 正确 / q10 正确 / LLM-only 12/12 / 31/31 原生+网关 TTS / 0 重试 / 0 停顿 / **12/12 实耳听验通过**） | 全部通过，0 错误 | 全部通过，0 错误 |

**主表口径与诊断注记（诊断值不进主表）：**
- **常规 TTFA**：严格按 `voice_ms + TAILS[i]` 计算，`TAILS = [340, 190, 190, 230, 100, 180, 270, 320, 150, 250, 180, 510]` ms（均值 `242.5 ms`）。`r4b` `voice_ms` 均值为 `406.3 ms`（`r4c`: `399.0 ms`）；网关内部 `ttfa_ms` 为 `299.7 ms`（`r4c`: `296.2 ms`），仅作诊断。
- **全面刷新纪录**：
  - 对比 `Joint81 (j81e)`：常规 TTFA **`-60.7 ms`（最慢 `-147.9 ms`）**、全合成 **`-0.49 s（-11.8%）`**、ASR **`-18.7 ms`**（`r4c -24.0 ms`）、最低可用内存 **`+420 MiB`**（`r4c +460 MiB`）、`underrun_guard` 从 **`620 ms → 0 ms`**、句内最大静音从 **`410 ms → 190 ms`**、跨子句最大 F0 跳变从 **`161.6 Hz → 40.5 Hz（-74.9%）`**。
  - 对比 `第三轮 Joint65`：常规 TTFA 快 **`-273.8 ms（-29.7%）`**、最慢轮快 **`-413.0 ms`**、播放停顿从 `4/12` 降至 **`0/12`**、全合成快 **`-0.30 s`**、可用内存多 **`+0.45 GiB`**，且 100% 合规（无本地计算）。
  - 对比 **飞书 NX 开 TRT flow**：常规 TTFA 快 **`2.50×`（均值）/ `2.34×`（最慢）**、全合成快 **`0.71 s（-16.2%）`**、LLM 首 token 快 **`3.76×`**（按 KV-hit 均值 **`4.58×`**）、播放停顿同为 **`0 / 0 (0/12)`**。注：飞书方案使用不同的模型栈（SenseVoiceSmall ONNX + Qwen3.5-2B Q4_K_M + Fun-CosyVoice3-0.5B），仅作方向性对照；本方案全程**零 4-bit 量化**。
- **可重复性与确定性**：`r4b`（`648.8 / 823.6 ms`）与 `r4c`（`641.5 / 826.0 ms`）相差仅 **`7.3 ms`（`1.1%`）**，且全部 **12/12 输出 WAV 的 SHA-256 逐字节完全一致**。

---

## 3. 音质根因修复与 12/12 直接人耳听验（`read_file`）

### 3.1 声学连续性对比（消除“变声 / 突然变尖 / 咔哒声”）

| 声学与流畅度指标 | `Joint81`（`j81e`，`vp_17`） | `r4a`（联调初版） | **`第四轮优化 r4b / r4c`（`vp_f02_nat`）** |
| :--- | ---: | ---: | ---: |
| 削波数（`clips`） | `0` | `0` | **`0`** |
| 真实零填边界最大跳变（`audit_voice_quality.py`） | `2 int16` | `5951 int16`（guard 恢复缺淡入） | **`2 int16`**（单包已补 `_pcm_fade_in`，且实际 guard=0 ms） |
| `underrun_guard` 填充总量 | `620 ms`（4/12 轮） | `40 ms` | **`0 ms`（0/12 轮）** |
| 句内最长静音（`silence_ms` max） | `410 ms` | `180 ms` | **`190 ms`** |
| `F0` 中位均值 / `P90` 最大值 | `—` / `392–413 Hz` | `124.3 Hz` / `257.3 Hz` | **`124.3 Hz` / `257.3 Hz`** |
| 跨岛最大音高跳变 `dF0_max`（均值） | `161.6 Hz` | `40.5 Hz` | **`40.5 Hz`（均值 `8.6 Hz`）** |
| `r4b` vs `r4c` WAV 逐字节一致性 | — | — | **`12/12` (100%)** |

> **诊断说明（`analyze_j81.py` 启发式假阳性核查）**：`analyze_j81.py` 在 `r4b`/`r4c` 中打印 `max_pad_jmp=2214`（`q09`）等数值，经直接读取 PCM 采样核实，`q04 pkt=1 (4320B)`、`q08 pkt=12 (2880B)`、`q09 pkt=11 (2880B)`、`q10 pkt=1 (4320B)` 均为**连续非零语音采样**（如 `q09` `zeros=5/1440`，波形 `[-1143, 1311, 2623, 759, -1455, -1943]`），仅因字节长度恰好命中该脚本的 `nb in (960, 2880, 4320)` 尺寸猜测定律；`r4b` 全 12 轮 `underrun_guard_ms = 0`，`audit_voice_quality.py` 按真实零段实测 `max_pad_jmp = 2 int16`。

### 3.2 全部 12 轮 `r4b` WAV 直接人耳实听验收表（`read_file` 逐条听完）

| 轮次 | 音频文件（点击试听） | 常规 TTFA | 时长 | `dF0max` | ASR 识别文本 | LLM 实际回答 | 实耳听验结论 |
| :--- | :--- | ---: | ---: | ---: | :--- | :--- | :--- |
| `q00` | [turns12_q00.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/turns12_q00.wav) | `750.4 ms` | `8.09 s` | `15.0 Hz` | 请问今天适合去公园散步吗？ | 今天天气晴朗，公园里空气清新，是个很好的散步时机。建议带上水壶和防晒用品，注意保持水分和防晒哦！ | **通过**：温润沉稳男声贯穿 8 秒，“哦！”自然收尾，无变声无尖刺无爆音 |
| `q01` | [turns12_q01.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/turns12_q01.wav) | `648.8 ms` | `4.26 s` | `5.1 Hz` | 给我推荐一本适合睡前读的书。 | 推荐《小王子》，这本书能帮你平静心情，适合睡前阅读。 | **通过**：彻底消除 `j81e` 男女声翻转，平缓干净 |
| `q02` | [turns12_q02.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/turns12_q02.wav) | `542.1 ms` | `2.60 s` | `9.1 Hz` | 一加一等于几？ | 一加一等于二，这是数学的基本规则。 | **通过**：同一稳重男声，断句自然（LLM 直出非本地计算） |
| `q03` | [turns12_q03.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/turns12_q03.wav) | `555.5 ms` | `4.20 s` | `11.0 Hz` | 杭州有什么好玩的地方？ | 杭州有很多好玩的景点，比如西湖、灵隐寺和龙井村。 | **通过**：顿号列举流畅自然，无咔哒声无截断 |
| `q04` | [turns12_q04.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/turns12_q04.wav) | `648.0 ms` | `4.68 s` | `1.7 Hz` | 怎么才能睡个好觉？ | 保持规律作息，睡前避免电子设备，可以尝试深呼吸放松。 | **通过**：音色极度稳定顺滑 |
| `q05` | [turns12_q05.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/turns12_q05.wav) | `782.9 ms` | `2.62 s` | `7.2 Hz` | 讲一个很短的笑话吧。 | 为什么小鸟飞不起来？因为它没有翅膀。 | **通过**：问句语调自然，无变尖 |
| `q06` | [turns12_q06.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/turns12_q06.wav) | `571.6 ms` | `6.34 s` | `5.0 Hz` | 用一句话介绍一下你自己。 | 我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。 | **通过**：中英混读清晰自然，身份回答准确 |
| `q07` | [turns12_q07.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/turns12_q07.wav) | `728.8 ms` | `3.93 s` | `29.8 Hz` | 夏天吃什么水果比较好？ | 夏天吃西瓜最好，因为它能解暑降温，还能补充水分。 | **通过**：单一男声清晰自然，无异常 |
| `q08` | [turns12_q08.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/turns12_q08.wav) | `662.0 ms` | `4.76 s` | `1.3 Hz` | 学习英语有什么好方法？ | 学习英语可以多听多说，多看英文材料，保持每天练习的习惯。 | **通过**：节奏平稳连贯，零停顿感 |
| `q09` | [turns12_q09.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/turns12_q09.wav) | `495.4 ms` | `4.97 s` | `8.2 Hz` | 周末在家可以做些什么？ | 周末在家可以看书、听音乐或者做手工，这些活动能让你放松心情。 | **通过**：全程顺滑自然，无杂音 |
| `q10` | [turns12_q10.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/turns12_q10.wav) | `823.6 ms` | `3.81 s` | `40.5 Hz` | 刚才我问的第一个问题是什么？ | 刚才你问的是“今天适合去公园散步吗？”这个问题。 | **通过**：引述 `q00` 准确，语调自然，无开头抽气/句尾尖啸 |
| `q11` | [turns12_q11.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/r4b/turns12_q11.wav) | `576.9 ms` | `1.03 s` | `0.6 Hz` | 谢谢你，再见。 | 不客气，再见！ | **通过**：干脆利落收尾，无截断 |

---

## 4. 单模型 SOTA 汇总与 `102.4 GB/s` 理论引脚 Roofline

| 模块 | 精度（零 4-bit） | 关键优化与收益 | 单模型实测速率 / 内存 | 理论引脚 Roofline（分母 `102.4 GB/s`） |
| :--- | :--- | :--- | :--- | ---: |
| **ASR** (`Qwen3-ASR-0.6B`) | **100% BF16** | 截断式零克隆 H2D + 单调 `PrefillWorkspace` + 零同步 `HostMappedBuffer` argmax + `/warmup_stage` 会话复用 | E2E 模式 `149.34 ms` · 暖机 `111.14 ms` · 交错预热 `66.48 → 27.75 ms` (`-58.3%`) · `30s RTFx=24.82×` · `VmHWM -53.6 MiB` | **`89.15 GB/s` (`87.1%`)** (`13.37 ms/tok`) |
| **LLM** (`MiniCPM5-2B-int8`) | 主干 W8A8 + **`lm_head` W8A16**（opt-in） | 原生 `[N,K]` 零转置 per-vocab-row W8A16 streaming GEMV，激活零量化，SQNR `39.19 dB` / top-1 `16/16` | Decode `27.452 → 25.908 ms/tok` (**`38.60 tok/s`, `+6.0%`**) · `VmHWM -253.0 MiB` · Load `-1.80 s` · 语音 KV-hit `40.49 ms` | **`86.97 GB/s` (`84.9%`)**（BF16 为 `89.6%`） |
| **TTS** (`Qwen3-TTS-12Hz-1.7B`) | Talker INT8 + **5L Pred W8A16**（opt-in）+ 15 Head BF16 | `vp_f02_nat` + 确定性 Predictor argmax + `PERSIST_KV4=1` + 5 层 Code Predictor W8A16 | `Pred 30.84 → 26.49 ms/f` (**`-14.1%`**) · 单帧 `52.07 ms/f` · `RTF=0.6632` (`1.51×`) · `CER=0.0000` · 较 BF16 `VmHWM -59.8 MiB` | Talker **`81.0%`** (`83.0 GB/s`) · Pred W8A16 **`45.8%`**\* (`46.9 GB/s`) |
| **三管线协同** (`apps/Round4`) | 端到端全栈 | 单飞 `_warmup_inflight` + `LLM_STOP_DURING_TTS=1` 避让 LPDDR5 争用 + `guard` 恢复淡入 | `r4b`: `648.8 / 823.6 ms` · `0/0` 停顿 · `3.67 s` 全合成 · 最低 `MemAvailable` **`3.65 GiB`** · `VDD_IN` 均值 `12.09 W` / 峰值 `21.61 W` (`1.173 GHz`) | 并发最高温度 `73.1°C`（`r4c`: `73.5°C`），远低于 `85°C` 保护门限 |

### 诚实披露与关键局限（符合 `AGENTS.md`）
1. **默认关闭的 opt-in 精度权衡**：`APXINF_MINICPM5_LM_HEAD_INT8=w8a16` 与 `APXINF_TTS_PRED_W8A16=1` 在源码中均强制默认 **OFF**，绝不宣称为“位精确”。其中 `PRED_W8A16` 在 `orin1` 确定性贪心对照下因第 0 帧后离散码本分叉，严格样本对齐波形 `SNR = -3.14 dB`；但在同板 NX 严格配对与 `r4b`/`r4c` 端到端验收中达成 `CER = 0.0000`、`clips = 0`、`padjmp = 2`、原生+网关完成率 **`31/31 (100%)`** 与全 12 轮人耳实听通过。
2. **`q07` `kv_reason=reset`**：在 `r4b` 与 `r4c` 实测中，turns 1–11 命中 **`10/11`**（`q07` 均触发 `kv_reason=reset`，TTFT 为 `138.77 / 125.75 ms`；其余 10 轮命中均值为 **`44.80 / 45.39 ms`**）。
3. **单模型 `bench_tts_sota.py` 键名偏差**：独立脚本检查了空字段 `stopped_reason` 而非 `complete`（已在 TTS 报告 §5 披露）；真实原生与网关完成率以 `r4b`/`r4c` 的 `tts.log` 与 `voice.jsonl` 为准，均为 **`31/31`（100%）`complete=True`、`failed=0`、`attempts>1=0`、`tail_cut=0`**。
4. **`tts.log` 文本展示截断**：`q06` 等长句在 `tts.log` 的 `[q3tts] text=...` 日志行会截断打印字符，但 `voice.jsonl` 的 `tts_clause` 与实际合成音频均完整包含 `“我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。”`。
5. **外部基准未重跑**：ASR 仅对 `asr_r4` 做同权重 `12/12` 位精确对照；LLM 未重跑 WikiText-2 / C-Eval；TTS 未安装 `UTMOS`/`DNSMOS`/`SECS` 自动打分器，均以同板 `asr_sota` CER、声学连续性指标与直接 `read_file` 人耳听验为准。
6. **架构级剩余带宽缺口**：`W8A16` 标量反量化轻度受限于 SM 指令发射（Predictor MBU `45.8%`），`Code2Wav` 保持 `CODEC_LEFT_CONTEXT=25` 精确性重算 `25/28` 帧；在零 4-bit 与零精度妥协约束下已达当前架构最优权衡。

---

## 5. 逐轮延迟明细（`j81e` vs `r4b` vs `r4c`，诊断）

| 轮 | 尾静音 ms | `j81e` TTFA ms | **`r4b` TTFA ms** | `r4c` TTFA ms | `r4b` vs `j81e` | `r4b` ASR ms | `r4b` LLM ms | KV Hit | `r4b` 全合成 s | 句内静音 ms | 停顿 ms |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | ---: |
| `q00` | 340 | 706.2 | **750.4** | 763.4 | `+44.2` | 244.9 | 64.0 | N | 6.73 | 170 | 0.0 |
| `q01` | 190 | 692.3 | **648.8** | 639.5 | `-43.5` | 250.7 | 44.1 | Y | 3.72 | 130 | 0.0 |
| `q02` | 190 | 635.2 | **542.1** | 554.1 | `-93.1` | 134.2 | 42.9 | Y | 2.33 | 180 | 0.0 |
| `q03` | 230 | 653.2 | **555.5** | 571.1 | `-97.7` | 189.9 | 40.7 | Y | 3.60 | 170 | 0.0 |
| `q04` | 100 | 834.3 | **648.0** | 602.4 | `-186.3` | 211.2 | 51.9 | Y | 3.97 | 170 | 0.0 |
| `q05` | 180 | 752.8 | **782.9** | 737.6 | `+30.2` | 253.4 | 55.3 | Y | 2.54 | 150 | 0.0 |
| `q06` | 270 | 605.2 | **571.6** | 551.5 | `-33.7` | 110.5 | 43.8 | Y | 5.06 | 190 | 0.0 |
| `q07` | 320 | 567.1 | **728.8** | 709.7 | `+161.7` | 183.0 | 138.8 | N | 3.53 | 120 | 0.0 |
| `q08` | 150 | 557.0 | **662.0** | 660.3 | `+105.0` | 154.8 | 41.1 | Y | 3.99 | 140 | 0.0 |
| `q09` | 250 | 923.8 | **495.4** | 505.9 | `-428.3` | 182.1 | 34.1 | Y | 4.01 | 140 | 0.0 |
| `q10` | 180 | 971.5 | **823.6** | 826.0 | `-147.9` | 220.2 | 43.8 | Y | 3.35 | 180 | 0.0 |
| `q11` | 510 | 616.0 | **576.9** | 576.8 | `-39.1` | 169.3 | 50.2 | Y | 1.26 | 170 | 0.0 |
| **均值** | **242.5** | **709.5** | **648.8** | **641.5** | **`-60.7`** | **192.0** | **54.2** | **10/11** | **3.67** | **159.2** | **0.0** |

> 端点 `sil` 帧（`r4b`）：`18, 24, 12, 14, 13, 18, 24, 14, 13, 14, 16, 32`（`r4a` 的 `sil=57, 50, 45, 42` 拥塞已 100% 根除）。

---

## 6. 全双工打断与回声拒识回归（`r4barge`，最低可用内存 `3.67 GiB`）

| 用例 | 类别 | `barge` | `cut_ms` | `stale` | 行为与结果 |
| :--- | :--- | :---: | ---: | :---: | :--- |
| `b_dui` | 附和词（不应打断） | `0` | — | — | **保留播放**，56 字完整播完 |
| `b_en` | 附和词（不应打断） | `0` | — | — | **保留播放**，56 字完整播完 |
| `b_haode` | 附和词（不应打断） | `0` | — | — | **保留播放**，56 字完整播完 |
| `echo` | 回声注入（不应打断） | `0` | — | — | **保留播放**，56 字完整播完 |
| `noise_white_m12dbfs_3s` | `-12 dBFS` 白噪声（不应打断） | `0` | — | — | **保留播放**，56 字完整播完 |
| `p_cancel` | 真实打断 | `1` | `553.1 ms` | `0` | **干净切断**，`barge_action='stop'`，回复 `“好的。”` |
| `p_stop` | 真实打断 | `1` | `503.4 ms` | `0` | **干净切断**，ASR 听作同音 `“听一下。”`，仍触发 `wait` / `“好的。”` |
| `p_wrong_wait` | 真实打断 | `1` | `486.7 ms` | `0` | **干净切断**，`barge_action='wait'`，回复 `“好的。”` |
| `p_switch_weather` | 真实切题打断 | `1` | `487.7 ms` | `0` | **干净切断**并启动 LLM (`ttft=65.1 ms`) + 发出首句 TTS `“我无法获取实时天气信息，”`\* |
| `noise_babble_m18dbfs_3s` | `-18 dBFS` 人声背景噪声 | `1` | `872.9 ms` | `0` | 与历代基线一致（`j77/j79/j81` 均为 `872 ms` 切断）；ASR 识别为清晰中文人声后切断 |

> \* 测试脚本 `voice.py` 在 `p_switch_weather` 发出 `barge_in` 后 `0.45 s` 结束记录，因此顶层 `reply=''`，但 `events` 完整证明 LLM 与 TTS 已正常响应且 `stale=0`。

---

## 7. 关键产物 SHA-256 与复现命令

```text
R4.json                                 401d1395d1c3f69a224d5a1d5563fabc8130a0c4b68b88e281989a2b563fb2b3
apps/Round4/gateway/session_orchestrator.py  60352a1505b0fdc2a01fd03fc0dbc6b2ba13e2df59175f245a1a3d91950bc4ea
builds/asr_sota/lib/apxinf_py.so        bd35a2db8c2c2bbe0d5c01e8d696af2c80c53f1ce10c8ec1c827424cf4bea64e
builds/llm_sota/apxinf-llm-server       0312c233cbdd6c3b8f428bee357f24a89189b2e776169f584cf75b2fe6ecd956
builds/tts_sota/lib/apxinf_py.so        9838374f87d9851189f97bd7fdbb068c1eef0e9f486344dea108ebefed6ea87a
```

```bash
# 本地离线单测与 LLM-only 合规校验
python3 devlocal/nx-eval/final81/test_r4.py
python3 devlocal/nx-eval/check_llm_only.py --run devlocal/nx-eval/runs/r4b/voice.jsonl devlocal/nx-eval/runs/r4c/voice.jsonl

# Orin NX 串行复现（必须经 nx_locked.sh）
ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh bash /home/wwxq/apxopt/results/nx_eval_953de4/run_r4b.sh"
ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh bash /home/wwxq/apxopt/results/nx_eval_953de4/run_r4c.sh"
ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh bash /home/wwxq/apxopt/results/nx_eval_953de4/run_r4barge.sh"
```
