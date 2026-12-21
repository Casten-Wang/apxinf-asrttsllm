# NX 语音管线边界输入 / 协议会话鲁棒性 / 长时稳定性测试报告（2026-12-18）

> Orin NX 16GB，2026-12-18，全部数字为 NX 实测。隔离栈端口 **18400–18404**（网关 18400 / ASR 18401 / LLM 18402 / TTS HTTP 18403 / TTS stream 18404），全部经 `/home/wwxq/apxopt/scripts/nx_locked.sh` 串行执行；未触碰生产 8100–8104、`/home/wwxq/apxopt/nx_stack/app`、生产库/模型/进程；未重编模型/库，未 git push；未改动历史运行与既有报告。补丁全部默认 OFF，仅环境变量开启。**没有 MOS 主观听感结论，也不做 SOTA/整体 PASS 声明**（失败门禁与残余风险见 §8）。

## 1. 矩阵定义（先定矩阵，再执行）

### 1.1 变体与补丁

| 变体 | 补丁 | 关键 env（除公共 `TTS_TEXT_SAFE=1,TTS_TRIM_LEAD=1,TTS_RETRY_SILENT=1` 外） |
|---|---|---|
| **A 基线** | 无 | `LLM_STOP_DURING_TTS=0`；TTS 流式默认 `APXINF_QWEN3TTS_STREAM_FRAMES=1,MAX_WINDOW=16` |
| **E 当前最优** | `gateway_session_orchestrator + asr_worker_raw_pcm + gateway_spec_turn + gateway_llm_hold + gateway_clause_split + combined gateway_text_endpoint/gateway_tts_punct`（combined SHA256 `cdee2975…b6ddd9`） | `VAD_SPEC_TURN=1,VAD_SPEC_TURN_MIN_SILENCE=8,SPEC_PCM_MAX_BYTES=96000,SPEC_MAX_CLAUSES=1,VAD_SPEC_ASR_FRAMES=2,VAD_TEXT_ENDPOINT=1,TTS_PUNCT_DEDUP=1,LLM_STOP_DURING_TTS=1,LLM_STOP_HOLD_CLAUSE=1,CLAUSE_NEXT_MIN_CHARS=8,CLAUSE_NEXT_SOFT_MIN_CHARS=4,CLAUSE_CONT_PUNCT=1,APXINF_QWEN3TTS_STREAM_FRAMES=2,APXINF_QWEN3TTS_MAX_WINDOW=3` |
| **G = E + 新修复** | E + `docs/patches/nx-robustness-edge/gateway_edge_robustness.patch`（SHA256 `5ffe7368…121a5a6`） | E + `EDGE_WS_GUARD=1,EDGE_PCM_ALIGN=1,EDGE_MAX_BUFFER_SECONDS=28` |

### 1.2 边界输入（28 条确定性 WAV，`edge_gen.py` 生成；清单与哈希见 `docs/assets/edge_protocol_manifest.json`）

默认 16 kHz mono s16le（格式变体另标），除特别说明外探针发送 512-sample 帧、实时节奏；`no_turn*` 用 800 ms 尾静音+显式 EOS，其余用 1500 ms 尾静音、**无显式 EOS**（考察文本端点）。

| 名称 | 类别 | 时长 | 期望 | 参考文本 |
|---|---|---:|---|---|
| e01_silence_3s | silence_only | 3.0 s | no_turn | — |
| e02_noise_3s | noise_only | 3.0 s | no_turn | —（seed 白噪 σ=320，约 -40 dBFS） |
| e03_click_30ms | very_short | 0.05 s | no_turn | —（30 ms 阻尼 1 kHz click） |
| e04_cough_180ms | very_short | 0.2 s | no_turn_or_blip | —（180 ms shaped noise burst） |
| e05_word_short_lt300ms | very_short | 0.28 s | turn_or_blip | 好 |
| e06_ultralong_35s_pauses300 | ultra_long | 33.709 s | one_turn_capped | 33.7 s、7 处 300 ms 停顿的长复句（Qwen3-ASR 单请求 30 s 上限） |
| e07_rapid_1_open_light | rapid_short | 0.76 s | one_turn | 打开灯。 |
| e07_rapid_2_time_q | rapid_short | 1.17 s | one_turn | 现在几点了？ |
| e07_rapid_3_play_music | rapid_short | 0.94 s | one_turn | 放一首歌。 |
| e07_rapid_4_math_q | rapid_short | 1.38 s | one_turn | 三加五等于几？ |
| e08_two_q_contig | two_questions | 3.38 s | one_turn | 今天天气怎么样？明天天气怎么样？（自然停顿实测 220 ms） |
| e08b_two_q_pause80 | two_questions | 3.26 s | one_turn | 同上，插入 80 ms 停顿（实测 100 ms） |
| e09_two_q_pause400 | two_questions | 3.58 s | one_turn | 同上，插入 400 ms 停顿（实测 420 ms） |
| e10_self_correct_natural | self_correction | 6.50 s | one_turn | 请帮我订明天去上海的机票，不是，我是说后天去北京的机票。（自然停顿 300/280 ms） |
| e10b_self_correct_pause300 | self_correction | 6.49 s | one_turn | 同上，重启前插入 300 ms 停顿（340/300 ms） |
| e11_code_switch | code_switch | 10.73 s | one_turn | 请把 GPU 的 clock 调到 2.4 GHz，然后告诉我 1024 MB 等于多少 GB？ |
| e12_homophones | homophones | 4.98 s | one_turn | 四是四，十是十，十四是十四，四十是四十。 |
| e13_no_punct_statement | punctuation | 1.68 s | one_turn | 北京是中国的首都（无句号） |
| e13b_punct_statement | punctuation | 1.68 s | one_turn | 北京是中国的首都。 |
| e14_trailing_open | punctuation | 3.09 s | one_turn | 我本来想今天去爬山，但是 |
| e15_base_weather_q | normal_ref | 1.60 s | one_turn | 今天天气怎么样？ |
| e16_quiet_x0p03 | extreme_gain | 1.60 s | no_turn_or_turn | 今天天气怎么样？（×0.03，约 -30 dBFS；VAD 可拒绝） |
| e17_clip_x8 | clipping | 1.60 s | one_turn | 今天天气怎么样？（×8 硬削波） |
| e18_fmt_8k | format | 1.60 s | one_turn | 今天天气怎么样？（8 kHz mono） |
| e19_fmt_44k1 | format | 1.60 s | one_turn | 今天天气怎么样？（44.1 kHz mono） |
| e20_fmt_48k | format | 1.60 s | one_turn | 今天天气怎么样？（48 kHz mono） |
| e21_fmt_16k_stereo | format | 1.60 s | one_turn | 今天天气怎么样？（16 kHz stereo） |
| e22_fmt_48k_stereo | format | 1.60 s | one_turn | 今天天气怎么样？（48 kHz stereo） |

- 探针 `load_pcm` 与既有 `nx_system_probe` 一致：downmix mono + 线性重采样到 16 kHz s16le；网关协议本身只收 16 kHz mono raw PCM，因此格式变体验证的是客户端侧预处理输入兼容，不代表网关自动重采样。
- 另有同一 WS 连接连续 4 个快速短句场景（`e07_rapid_1..4`，各 800 ms 尾静音+显式 EOS，间隔 150 ms）在 A/E 上各跑一次。

### 1.3 协议/会话鲁棒性（`protocol_tests.py`，22 项）

覆盖：非法/空白/NUL/非 JSON 文本、未知/空/end_of_speech/reset 控制、`[]`/`"str"`/`null`/`42`/`true` 非对象 JSON、`text_turn` 非字符串 `123` 与 `["x"]`、空二进制帧、0 字节、3 B/257 B 奇数分片、`[1,2,3,5,7,257]` 不规则实时分片、101 B 奇数前缀+reset 后正常轮、256 KiB 单帧、17 MiB 超限帧（>16 MiB → 期望 1009 关闭）、播放中三阶段断连（mid_pcm / after_eos_thinking / after_first_pcm_speaking）、2 与 4 并发 WS 客户端、12 次反复连接-abort、未节流 512 B 突发、75 s+ 空闲后同连接发轮。每项包含同连接存活检测与/或新连接恢复轮；前后采样各进程 RSS/fd/线程，结束健康检查。

### 1.4 长时浸泡（`soak.py`）

E 变体单套栈，顺序混合 36 轮（循环 20 条 `expected=one_turn` 非超长边界输入），目标 **≥21.5 min（1290 s）**（轮间自适应间隔补齐到目标时长）；每轮记录 TTFA/文本首字/gap/underrun/clause 不匹配/ASR CER/重试/严格 replay；每 6 轮保存输出 PCM；独立监视器每 2 s 采样 gateway/asr/tts/llm 的 RSS/线程/fd、MemAvailable/SwapUsed、CPU/GPU/SoC 温度与频率、`/proc/pressure`。

### 1.5 离线客观音频检查（`audio_analysis.py`）

对保存的 24 kHz s16le 原始 TTS PCM（soak 每 6 轮 + 部分边界输出 + 只读既有 suite2/suite2_ep/ttsfix 小 PCM）检查：偶数字节/格式、峰值 dBFS、削波比例、RMS、DC 偏置、20 ms 帧静音比/首尾静音/内部停顿分位数（≥100/300/500 ms 计数）、重复前缀启发式、经隔离 ASR（`/transcribe_pcm?sample_rate=16000&format=s16le`，线性重采样）回环识别的 CER/逐字一致。**不做 MOS。**

## 2. 核心结果摘要

| 测试域 | A 基线 | E 当前最优 | G = E + 新补丁 | 结论 |
|---|---|---|---|---|
| 边界输入 28 条（§3） | **21/28**（NX 原始脚本输出 22/28，其旧门禁漏判 `no_turn` 的意外 ASR/PCM 活动；按修正门禁重算 21/28） | **26/28** | 抽查 8 条 **7/8** | A 失败：e02/e08/e09/e10/e10b/e12/e14；E 失败：e02/e09；G 仍失败 e09（继承 E）；详见 §3、§8 |
| 协议/会话 22 项（§4） | — | **11/22**（guard 11/22；同连接存活 3；异常 4/22） | **22/22 guard 通过**（plain 15，另 7 项按 guard 语义通过；同连接存活 13；异常 0） | 网关日志 11 个未捕获异常（5 非 dict JSON + 2 非字符串 text_turn + 4 奇数 PCM 分片）在 G 上归零；超限帧仍由协议库 1009 关闭 |
| 长时浸泡 36 轮（§5） | — | E：**1290.0 s / 21.5 min**；功能 Gate **34/36**（2 次 e09）；**replay strict 14/36**（22 失败） | — | 无崩溃、/health ok、无渐进资源泄漏迹象；replay strict 与 e09 失败见 §5/§8 |
| 离线音频检查（§6） | 只读既有 6 条：格式/无削波/回环文本正常 | 7 soak + 7 edge_E：24 条无削波/DC≤6.2e-5；16/16 有效回环 CER=0；e11×2 HTTP 400 | 4 条回环 CER=0 | 无 MOS；e11 35.81 s 超过隔离 ASR 30 s 限制见 §6/§8 |
| 总体判定 | 不做 SOTA/整体 PASS 声明 | — | — | E 边界与 A 对比净改善（去 5 项、增 0 项），但 e02 噪声误触发、e09 问号后 420 ms 停顿被提前切断仍未解决；见 §8 |

关键对比（边界 28 条，按修正门禁；所有 TTFA/gap 单位为 ms）：

- **TTFA**：A p50/p90/max = 739.0 / 889.6 / 1132.4；E = 679.6 / 974.0 / 1308.6（E 中位更低，长句/开放句尾触发使尾部更慢）。
- **音频缺口/欠载**：`max_gap` A p50/p90/max = 815.0 / 2776.5 / 3109.6，E = 624.0 / 1587.2 / 2516.7；`max_underrun` A p50/p90/max = 416.9 / 1255.0 / 2869.6，E = 0.0 / 1011.5 / 1400.6（E 中位与尾部明显改善）。
- **TTS 重试**：A 6 次（5 轮）；E 13 次（6 轮，含 e12 同音句 7 次重试 + 1 次 tail-cut、e11 2 次）；E 在长/复杂回复上重试更多（§8 记残余）。
- **ASR CER**（有参考文本的 24 条）：A mean/p50/max = 0.200 / 0.000 / 0.900；E = 0.100 / 0.000 / 0.900；e06 因长句截断/尾段计 CER≈0.9，e11 中英混读为 0.0571（两侧一致，ASR 模型格式问题，详见 §3.3）。

## 3. 边界输入结果（A vs E vs G）

### 3.1 逐条结果（28 条 WAV；A/E 全量，G 抽查 8 条）

> 说明：`no_turn*`/`turn_or_blip`/`no_turn_or_turn` 使用 2.2 s 安静观察窗（`expect_turn=False`）；若响应音频/TTFA 已出现但 `llm_final` 晚于 2.2 s 到达，探测端会先关闭连接，表现为 `final_received=None / no_turn=True`。判定按修正门禁：`no_turn` 任何 ASR final / PCM / delta 活动即失败；`turn_or_blip` / `no_turn_or_turn` 接受任一侧但要求无错误。A 的旧脚本门禁未检查意外活动，故原始 JSON 报 22/28，修正后为 21/28。

| 名称 | 期望 | A gate / finals / 关键 ASR | E gate / finals / TTFA / 关键 ASR | G gate / TTFA / ASR / 触发 | E gap / under |
|---|---|---|---|---|---:|
| e01_silence_3s | no_turn | True / 0 / 无活动 | True / 0 / — / 无活动 | True / — / 无活动 | 0.0 / 0.0 |
| e02_noise_3s | no_turn | **False** / 1 / `嗯。`（vad_hangover，audio 1220 ms） | **False** / 1 / -1895.2 / `嗯。`（text_neutral，整轮回复） | — | 824.3 / 553.8 |
| e03_click_30ms | no_turn | True / 0 / 无活动 | True / 0 / — / 无活动 | — | 0.0 / 0.0 |
| e04_cough_180ms | no_turn_or_blip | True / 0 / 无活动 | True / 0 / — / 无活动 | — | 0.0 / 0.0 |
| e05_word_short_lt300ms | turn_or_blip | True / 1 / 819.2 / `好。` | True / 1 / 1108.1 / `好。`（2.2 s 窗内已出 ASR/音频，未等到 final；explicit_eos） | — | 662.9 / 393.3 |
| e06_ultralong_35s_pauses300 | one_turn_capped | True / **6** / 867.6 / 尾段 `并且准备一下周五的汇报。`（barge 9，vad_hangover 10 次触发） | True / 1* / 787.2 / `要看完，并且准备一下周五的汇报。`（gateway max_speech_len+text_neutral，barge 1） | True / 786.9 / 尾段 `晚上计划把剩下的资料看完，并且准备一下周五的汇报。` / `edge_max_buffer`+`text_neutral`，barge 1 | 396.7 / 0.0 |
| e07_rapid_1_open_light | one_turn | True / 1 / `打开灯。` | True / 1 / 785.0 / `打开灯。`（text_neutral） | True / 785.7 / `打开灯。` | 220.8 / 0.0 |
| e07_rapid_2_time_q | one_turn | True / 1 / `现在几点了？` | True / 1 / 679.6 / `现在几点了？`（text_question） | — | 635.3 / 0.0 |
| e07_rapid_3_play_music | one_turn | True / 1 / `放一首歌。` | True / 1 / 786.3 / `放一首歌。` | — | 651.7 / 0.0 |
| e07_rapid_4_math_q | one_turn | True / 1 / `三加五等于几？` | True / 1 / 616.1 / `三加五等于几？`（text_question，retry 1） | — | 1326.2 / 1011.5 |
| e08_two_q_contig | one_turn | **False** / 2 / 仅 `明天天气怎么样？` | True / 1 / 669.1 / `今天天气怎么样？明天天气怎么样？`（text_question） | True / 641.8 / 同 E | 580.2 / 73.7 |
| e08b_two_q_pause80 | one_turn | True / 1 / 两句完整 | True / 1 / 642.2 / 两句完整 | — | 580.9 / 72.5 |
| e09_two_q_pause400 | one_turn | **False** / 2 / 仅 `明天天气怎么样？` | **False** / 2 / 515.0 / 仅 `明天天气怎么样？`（text_question 两次） | **False** / 515.5 / 仅 `明天天气怎么样？`（text_question 两次） | 847.1 / 174.6 |
| e10_self_correct_natural | one_turn | **False** / 2 / 仅 `我是说后天去北京的机票。` | True / 1 / 785.8 / 完整含 `不是，我是说…`（text_request） | — | 586.6 / 317.0 |
| e10b_self_correct_pause300 | one_turn | **False** / 3 / 仅尾段 | True / 1 / 801.3 / 完整含 `不是，我是说…`（text_request） | — | 585.9 / 316.0 |
| e11_code_switch | one_turn | True / 1 / 1132.4 / `请把 G P U 的 clock 调到 2.4 G Hz，然后告诉我 1024 纬兆等于多少 G B。` | True / 1 / 974.0 / 同 A（retry 2；CER 0.0571） | — | 1157.6 / 183.2 |
| e12_homophones | one_turn | **False** / 4 / 仅 `四十是四十。` | True / 1 / 787.9 / `四是四，十是十，十四是十四，四十是四十。`（retry 7，tail-cut 1） | — | 2516.7 / 1400.6 |
| e13_no_punct_statement | one_turn | True / 1 / 529.4 / `北京是中国的首都。` | True / 1 / 787.5 / `北京是中国的首都。`（retry 1） | — | 1697.4 / 1165.0 |
| e13b_punct_statement | one_turn | True / 1 / 492.6 / 同文 | True / 1 / 787.4 / 同文（retry 1） | — | 1699.6 / 1146.3 |
| e14_trailing_open | one_turn | **False** / 2 / 仅 `但是。` | True / 1 / 1308.6 / `我本来想今天去爬山，但是。`（text_open，retry 1） | — | 1587.2 / 473.6 |
| e15_base_weather_q | one_turn | True / 1 / 741.8 / `今天天气怎么样？` | True / 1 / 649.1 / `今天天气怎么样？` | True / 722.4 / `今天天气怎么样？` | 623.3 / 0.0 |
| e16_quiet_x0p03 | no_turn_or_turn | True / 1 / 762.2 / ASR `今天天气怎么样？`（2.2 s 窗截断） | True / 1 / 679.6 / ASR `今天天气怎么样？`（text_question，2.2 s 窗截断） | True / 680.0 / ASR `今天天气怎么样？` | 301.2 / 0.0 |
| e17_clip_x8 | one_turn | True / 1 / 715.4 / `今天天气怎么样？` | True / 1 / 653.8 / `今天天气怎么样？`（text_question） | True / 651.4 / `今天天气怎么样？` | 624.2 / 0.0 |
| e18_fmt_8k | one_turn | True / 1 / 746.4 / 正确 | True / 1 / 648.0 / 正确 | — | 624.0 / 0.0 |
| e19_fmt_44k1 | one_turn | True / 1 / 713.1 / 正确 | True / 1 / 628.8 / 正确 | — | 624.0 / 0.0 |
| e20_fmt_48k | one_turn | True / 1 / 715.3 / 正确 | True / 1 / 580.1 / 正确 | — | 624.0 / 0.0 |
| e21_fmt_16k_stereo | one_turn | True / 1 / 674.3 / 正确 | True / 1 / 619.8 / 正确 | — | 623.0 / 0.0 |
| e22_fmt_48k_stereo | one_turn | True / 1 / 715.2 / 正确 | True / 1 / 621.0 / 正确 | — | 622.6 / 0.0 |

\* E/G e06 探测端记录的 `asr_final_count=1` 是尾段最终轮；gateway 日志/`turn_end_triggers` 显示首段在 28 s 上限处触发（E：`max_speech_len:1`；G：`edge_max_buffer:1`）后因持续输入语音发生 barge-in/第二轮，客户端最终收到尾段回答。

补充（同一 WS 连接 4 个快速短句场景 `scenario_rapid_short_turns_same_conn`）：A/E 均 **gate=True**，4 轮 ASR 逐字 CER=0：
- A TTFA = 665.0 / 756.5 / 749.9 / 624.9 ms，日志 TTS retry=1、`[q3tts] request failed`=1；
- E TTFA = 784.3 / 684.2 / 787.5 / 631.6 ms，日志 TTS retry=1、`[q3tts] request failed`=1。

### 3.2 聚合指标（28 条）

| 指标 | A | E | G 抽查 8 条 |
|---|---:|---:|---:|
| 修正门禁通过 | 21/28 | **26/28** | 7/8 |
| 探测端 error | 0 | 0 | 0 |
| TTFA p50 / p90 / max (ms) | 739.0 / 889.6 / 1132.4 | 679.6 / 974.0 / 1308.6 | 680.0 / 785.7 / 786.9 |
| `max_gap` p50 / p90 / max (ms) | 815.0 / 2776.5 / 3109.6 | 624.0 / 1587.2 / 2516.7 | 474.4 / 624.5 / 845.1 |
| `max_underrun` p50 / p90 / max (ms) | 416.9 / 1255.0 / 2869.6 | 0.0 / 1011.5 / 1400.6 | 0.0 / 73.2 / 165.7 |
| clause-audio 失配 max (ms) | 1200.0 | 1400.0（e05 2.2 s 截断，非整轮） | 600.0（e16 2.2 s 截断） |
| TTS retry 总数（涉及轮数） | 6（5） | 13（6） | 0（0） |
| TTS tail-cut | 0 | 1（e12） | 0 |
| `[q3tts] request failed` | 10 | 17 | 2（协议+抽查合并日志） |
| ASR CER mean / max | 0.200 / 0.900 | 0.100 / 0.900 | 0.200 / 0.800 |
| 端点触发分布 | vad_hangover 25 | text_neutral 7 / text_question 13 / text_request 3 / text_open 1 / explicit_eos 1 | text_neutral 2 / text_question 5 |

### 3.3 边界场景结论

- **静音/短促声/咔嗒/咳嗽**：e01/e03/e04 两侧均零活动通过。
- **白噪（e02）**：两侧均失败（A：VAD→ASR 幻觉 `嗯。` + 1220 ms 音频；E：text_neutral 触发整轮回复 `好的，没问题。有什么我可以帮你的吗？`）。-40 dBFS 稳态噪声不是“真静音”，当前 VAD/ASR 无噪声门控；未在本次补丁中修复，列为残余风险（§8）。
- **极短有效词（e05，280 ms）**：两侧均识别 `好。` 并输出音频；探测端 2.2 s 观察窗未等到 LLM final（E 可见 ASR/音频/TTFA=1108.1 ms），属于可选 gate 的测量窗口截断，不是丢轮。
- **超长（e06，33.7 s + 7×300 ms 停顿）**：A 被 192 ms vad_hangover 切成 6 个 ASR final、9 次 speech barge-in；E 以文本端点保持整段直到 `max_speech_len`（按语音帧 28 s 上限）触发并保留尾段；G 的 `EDGE_MAX_BUFFER_SECONDS=28` 按总缓冲（含停顿/预卷）在 28 s 触发 `edge_max_buffer`。三者都不能把 >28 s 的单个语音语义合并为一次 ASR（Qwen3-ASR 30 s 请求限制），G 只是让上限确定且不被停顿绕过（§7）。
- **快速短句（e07_1..4 及同连接场景）**：A/E 全部逐字正确（CER=0），同连接场景均通过；E TTFA 与 A 同量级（中位 ~680 vs ~739 ms）。
- **双问句（e08/e08b/e09）**：自然 220 ms（e08）与 80 ms（e08b）停顿下，E/G 靠 `text_question` 将两句合并，A 在 e08 切成两轮失败；但 400 ms 停顿（e09，实测 420 ms）时 E/G 在首问后 ~240 ms 静音（`text_question(sil=15)`）就提前收尾，切成两轮并只保留第二问回答，**与 A 一样失败**。这是 E 的 `VAD_TEXT_QUESTION_FRAMES=12`（问号后短路）与“等待用户是否继续”之间的固有权衡，未在本次补丁修复，列为残余风险（§8）。
- **自纠/重启（e10/e10b）**：A 切成 2–3 轮（`不是。` 单独成轮 / 尾部丢失前文）；E/G 通过 `text_request` 保持整句，完整 ASR 与连贯 LLM 回答，CER=0。
- **中英混合/数字单位（e11）**：A/E 均跑通且 TTFA 974–1132 ms，但 ASR 输出把 GPU/GHz/GB 拆成带空格字母并写错 MB→“纬兆”，归一化 CER=0.0571（两侧完全一致，属 ASR 模型/后处理边界，不是网关切轮问题）。
- **同音绕口令（e12）**：A 被切成 4 轮（4 次 final，末轮 `四十是四十。`，CER=0.6875）；E 合并完整识别（CER=0，但 TTS 对长复句触发 7 次重试 + 1 次 tail-cut，gap/underrun 升至 2516.7/1400.6 ms）。
- **标点/无标点/开放句尾（e13/e13b/e14）**：标点与无标点两侧均逐字正确；开放句尾 `我本来想今天去爬山，但是` 在 A 被切成两轮失败（只答 `但是。`），E 通过 `text_open` 延长等待（80 帧）后整句识别并回答，CER=0（TTFA 1308.6 ms 为 E 最大，体现等待开放语法的时延代价）。
- **极端增益/削波（e16×0.03、e17×8）**：e17 硬削波两侧均识别正确；e16 约 -30 dBFS 低音量仍被 VAD 捕获并识别正确（E 在 2.2 s 窗内出 ASR/音频；A/E 也在窗内出 ASR）。
- **格式变体（e18..e22：8k/44.1k/48k/立体声）**：全部通过且 CER=0；这是探针侧按既有 `nx_system_probe` 规则 downmix+线性重采样到 16 kHz 后的兼容性结论；网关协议本身仍只接受 16 kHz mono raw PCM。

## 4. 协议/会话鲁棒性（E pre-fix vs G post-fix）

### 4.1 汇总

| 指标 | E（pre-fix，`EDGE_*` 未开） | G（post-fix，`EDGE_WS_GUARD=1,EDGE_PCM_ALIGN=1,EDGE_MAX_BUFFER_SECONDS=28`） |
|---|---:|---:|
| 测试项 | 22 | 22 |
| `pass`（严格） | **11** | **15** |
| `pass_with_guard` | **11** | **22** |
| 同连接存活 `alive_same_conn` | 3 | **13** |
| `n_exceptions`（客户端连接异常） | 4 | **0** |
| 网关日志 Traceback / 未捕获异常 | **11** | **0** |
| `edge_ws_guard` 日志 | 0 | 5（5 个非 dict JSON） |
| 结束健康检查 `/health` | ok | ok |

22 项中 7 项在 G 上属于 `pass_with_guard`（`pass` 为空/None 表示测试契约允许“安全拒绝并保持连接”，即 guard 路径）：5 个非对象 JSON（`[]`、`"str"`、`null`、`42`、`true`）与 2 个错误类型 `text_turn`（int/list）。其余 15 项严格通过。

### 4.2 逐项结果

| 测试 | E pre `pass`/`pass_with_guard` | E pre alive / 异常 | G post `pass`/`pass_with_guard` | G post alive / 细节 |
|---|---|---|---|---|
| malformed_unknown_empty_controls | True / True | True / — | True / True | True；恢复轮 ok |
| non_dict_json:[] | None / **False** | **False** / 连接被异常关闭 | None / **True** | **True**；guard 忽略 + 恢复轮 ok |
| non_dict_json:"str" | None / **False** | **False** / 异常关闭 | None / **True** | **True**；同上 |
| non_dict_json:null | None / **False** | **False** / 异常关闭 | None / **True** | **True**；同上 |
| non_dict_json:42 | None / **False** | **False** / 异常关闭 | None / **True** | **True**；同上 |
| non_dict_json:true | None / **False** | **False** / 异常关闭 | None / **True** | **True**；同上 |
| wrong_type_text_turn:int | None / **False** | **False** / 异常关闭 | None / **True** | **True**；空文本安全忽略 + 恢复轮 ok |
| wrong_type_text_turn:list | None / **False** | **False** / 异常关闭 | None / **True** | **True**；同上 |
| odd_chunks_3B_unpaced | **False** / False | None / `ConnectionClosedError` | **True** / True | True；ASR=`打开灯。`，TTFA 317.6 ms |
| chunk_pattern_1_2_3_5_7_257_paced | **False** / False | None / `ConnectionClosedError` | **True** / True | True；ASR=`现在几点了？`，TTFA 772.9 ms |
| odd_chunks_257B_unpaced | **False** / False | None / `ConnectionClosedError` | **True** / True | True；ASR=`放一首歌。`，TTFA 378.3 ms |
| odd_prefix_101B_then_reset_then_normal | **False** / False | None / `ConnectionClosedError` | **True** / True | True；ASR=`现在几点了？`（reset 清字节尾） |
| large_silence_frame_262144B | True / True | True / — | True / True | True；恢复轮 ok |
| oversized_silence_frame_17825792B | True / True | False / `closed=1009` | True / True | False / `closed=1009`（>16 MiB 由 websockets/uvicorn 拒绝；恢复轮 ok） |
| disconnect_mid_pcm | True / True | — / — | True / True | 恢复轮 ok |
| disconnect_after_eos_thinking | True / True | — / — | True / True | 恢复轮 ok |
| disconnect_after_first_pcm_speaking | True / True | — / — | True / True | 恢复轮 ok |
| concurrent_clients_2 | True / True | — / — | True / True | 2 客户端均完成（TTFA 530.3 / 1895.7 ms） |
| concurrent_clients_4 | True / True | — / — | True / True | 4 客户端全部完成（TTFA 648.0 / 5516.7 / 2195.4 / 9416.8 ms，串行排队） |
| repeated_disconnects_12 | True / True | — / — | True / True | 12 次连接/中断后恢复轮 ok |
| burst_unpaced_512s_pcm_then_eos | True / True | True / — | True / True | True；ASR=`现在几点了？`，TTFA 577.5 ms |
| idle_then_turn | True / True | — / — | True / True | True；空闲 98.3 s 后同连接 `打开灯。`，TTFA 523.3 ms |

### 4.3 进程资源前后快照（协议测试前后；`/proc/pid` 采样）

| 进程 | E pre RSS kB（前→后 / Δ） | E pre fds（前→后 / Δ） | E pre threads（Δ） | G post RSS kB（前→后 / Δ） | G post fds（前→后 / Δ） | G post threads（Δ） |
|---|---:|---:|---:|---:|---:|---:|
| gateway | 131800→166420 / +34620 | 17→49 / **+32** | 14→14 / 0 | 85924→145196 / +59272 | 17→27 / +10 | 13→14 / +1 |
| asr | 2933968→2923704 / -10264 | 48→48 / 0 | 14→14 / 0 | 2766696→2770176 / +3480 | 48→48 / 0 | 14→14 / 0 |
| tts | 5281240→5281236 / -4 | 38→38 / 0 | 9→9 / 0 | 5207812→5208504 / +692 | 38→38 / 0 | 9→9 / 0 |
| llm | 3835236→3835236 / 0 | 38→38 / 0 | 2→2 / 0 | 3832436→3832936 / +500 | 38→38 / 0 | 2→2 / 0 |

- 协议测试后立即采样显示 gateway RSS/fd 有增长（G fds +10、RSS +59 MB；E pre fds +32 伴随 4 次未捕获异常断连）。RSS 增长部分包含 Python/模型连接预热与分配器缓存；长期趋势以 §5 的 21.5 min 浸泡监控为准（看首末/分位与是否有单调泄漏）。
- 两次采样内存可用量/MemAvailable 与 Swap 见 §5；协议测试结束时 `/health` 均 ok。


## 5. 长时浸泡与稳定性（E，36 轮）

### 5.1 工作负载与运行概况

- 单套隔离栈（18400–18404）、E 变体；顺序循环 20 条 `expected=one_turn` 非超长边界输入，共 **36 轮**，实际耗时 **1290.0 s（21.5 min）**，达到目标 1290 s；轮间自适应间隔补齐到目标时长（探针轮超时 90 s；尾静音/显式 EOS 按 `soak.py` 规则）。
- 轮次：t00–t20 为前 21 条（`e07_1..4, e08, e08b, e09, e10, e10b, e11, e12, e13, e13b, e14, e15, e17, e18..e22`），t21–t35 重复前 15 条（t21↔t00 … t35↔t14），便于同项前后对比。
- 监视器 2 s 周期采样 643 次，覆盖 1289.7 s；四个进程（gateway/asr/tts/llm）**全部采样存活**；结束 `/health` 返回 ok（gateway/tts/asr/llm 全部 ok）；无崩溃、无重启。
- 浸泡窗口网关日志 1023 行：`gw_traceback=0`、`asr_error=0`、`edge_guard` 告警 0；`tts_retry=26`、`tts_tail_cut=2`、`q3_request_failed=30`、`q3_warning_no_eos=0`。端点触发：`text_question=20`、`text_neutral=10`、`text_request=6`、`explicit_eos=2`。
- 每 6 轮保存 PCM，共 7 个（含 e11 两份 35.81 s 输出，见 §6）。

### 5.2 汇总指标（单位 ms，另注明除外）

| 指标 | n | min | p50 | p90 | max | mean |
|---|---:|---:|---:|---:|---:|---:|
| TTFA (`client_ttfa_ms`) | 36 | 514.9 | 763.2 | 909.8 | 977.9 | 733.9 |
| 文本首字 (`ttfb_text_ms`) | 36 | 167.0 | 576.8 | 787.5 | 946.5 | 535.5 |
| `max_gap_ms` | 36 | 230.2 | 631.0 | 1724.9 | 2526.4 | 963.0 |
| `max_underrun_ms` | 36 | 0.0 | 118.7 | 1227.0 | 1416.2 | 373.0 |
| clause-audio 失配 | 36 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| `min_arrival_margin_ms` | 36 | -1407.9 | -62.7 | 205.9 | 208.6 | -273.2 |
| ASR CER（有参考） | 36 | 0.0 | 0.0 | 0.1 | 0.5 | 0.031 |

- 功能 Gate **34/36** 通过；2 个失败均为 `e09_two_q_pause400`（t06、t27）：与 §3 一致，问号后 420 ms 停顿被 `text_question` 提前收尾，只识别第二问 `明天天气怎么样？`（CER=0.5），且 `barge_in_count=1`（`speech_barge_in`）导致功能 Gate 失败；无其他错误。
- ASR 逐字归一化一致 **32/36 = 0.8889**：仅 e09×2（CER 0.5）与 e11×2（CER 0.0571，`G P U`/`G Hz`/`纬兆` 格式问题，与 §3 一致）不是逐字一致；其他 32 轮 CER=0。
- 轮时长（wall s）：min 2.6 / p50 10.2 / p90 32.9 / max 45.1 / mean 12.8（n=36）。
- **replay strict** 定义：`replay_n_gaps == 0 && replay_n_gaps_ge_50 == 0 && (min_arrival_margin_ms is None 或 >= 0)`。结果 **14/36 通过、22/36 失败**；失败全部是带多分句/重试的轮次：
  - t03 / t24 `e07_rapid_4_math_q`：rpg=2/2、2/2，margin -997.2 / -1002.6；
  - t04 / t25 `e08_two_q_contig`：rpg=1/1、1/1，margin +185.9 / +184.7；
  - t05 / t26 `e08b_two_q_pause80`：rpg=1/1、1/1，margin +184.4 / +186.7；
  - t06 / t27 `e09_two_q_pause400`：rpg=3/2、3/2，margin -141.9 / -145.5；
  - t07 / t28 `e10_self_correct_natural`：rpg=2/1、2/2，margin -296.2 / -298.6；
  - t08 / t29 `e10b_self_correct_pause300`：rpg=2/2、2/2，margin -297.1 / -297.1；
  - t09 / t30 `e11_code_switch`：rpg=2/2、2/2，margin -163.2 / -164.3；
  - t10 / t31 `e12_homophones`：rpg=4/3、4/3，margin -1407.9 / -1401.2；
  - t11 / t32 `e13_no_punct_statement`：rpg=1/1、1/1，margin -1214.5 / -1207.0；
  - t12 / t33 `e13b_punct_statement`：rpg=1/1、1/1，margin -1140.8 / -1150.3；
  - t13 / t34 `e14_trailing_open`：rpg=2/1、2/1，margin -768.1 / -725.1。
  - 通过的 14 轮为 t00–t02、t14–t23、t35（通常为单短句/t1 单分句场景）；`e08/e08b` 虽然 margin 为正，但仍有 1 个 gap（rpg=1），replay strict 仍为失败。**报告不作 replay strict 通过声明**，这是多分句/重试输出连续性的主要残余门禁失败。

### 5.3 逐轮明细

> Gate = 端点/ASR/音频/无 barge-in 等综合；Replay = strict 门禁（gap=0、gap≥50ms=0、margin≥0）。TTFA/gap/under/margin 单位 ms；`rpg/ge50` 为 `replay_n_gaps / replay_n_gaps_ge_50`。

| # | 名称 | wall s | Gate | Replay | CER | ASR 文本 | TTFA | gap | under | rpg/ge50 | margin |
|---:|---|---:|---|---|---:|---|---:|---:|---:|---|---:|
| 0 | e07_rapid_1_open_light | 2.6 | True | True | 0.0000 | 打开灯。 | 785.4 | 231.7 | 0.0 | 0/0 | 194.7 |
| 1 | e07_rapid_2_time_q | 5.8 | True | True | 0.0000 | 现在几点了？ | 683.2 | 635.3 | 0.0 | 0/0 | 61.8 |
| 2 | e07_rapid_3_play_music | 4.7 | True | True | 0.0000 | 放一首歌。 | 785.1 | 652.4 | 3.5 | 0/0 | 16.5 |
| 3 | e07_rapid_4_math_q | 4.2 | True | False | 0.0000 | 三加五等于几？ | 639.5 | 1322.6 | 1005.2 | 2/2 | -997.2 |
| 4 | e08_two_q_contig | 10.6 | True | False | 0.0000 | 今天天气怎么样？明天天气怎么样？ | 673.2 | 582.0 | 75.4 | 1/1 | 185.9 |
| 5 | e08b_two_q_pause80 | 10.4 | True | False | 0.0000 | 今天天气怎么样？明天天气怎么样？ | 665.3 | 585.7 | 73.0 | 1/1 | 184.4 |
| 6 | e09_two_q_pause400 | 9.9 | False | False | 0.5000 | 明天天气怎么样？ | 514.9 | 844.9 | 161.9 | 3/2 | -141.9 |
| 7 | e10_self_correct_natural | 14.0 | True | False | 0.0000 | 请帮我订明天去上海的机票。不是，我是说后天去北京的机票。 | 787.1 | 585.9 | 316.2 | 2/1 | -296.2 |
| 8 | e10b_self_correct_pause300 | 14.0 | True | False | 0.0000 | 请帮我订明天去上海的机票。不是，我是说后天去北京的机票。 | 787.1 | 586.8 | 317.1 | 2/2 | -297.1 |
| 9 | e11_code_switch | 45.1 | True | False | 0.0571 | 请把 G P U 的 clock 调到 2.4 G Hz，然后告诉我 1024 纬兆等于多少 G B。 | 909.8 | 1158.0 | 183.2 | 2/2 | -163.2 |
| 10 | e12_homophones | 32.9 | True | False | 0.0000 | 四是四，十是十，十四是十四，四十是四十。 | 787.7 | 2526.4 | 1416.2 | 4/3 | -1407.9 |
| 11 | e13_no_punct_statement | 13.6 | True | False | 0.0000 | 北京是中国的首都。 | 786.6 | 1698.0 | 1234.5 | 1/1 | -1214.5 |
| 12 | e13b_punct_statement | 13.5 | True | False | 0.0000 | 北京是中国的首都。 | 788.5 | 1698.9 | 1160.8 | 1/1 | -1140.8 |
| 13 | e14_trailing_open | 9.6 | True | False | 0.0000 | 我本来想今天去爬山，但是。 | 947.7 | 1726.2 | 788.1 | 2/1 | -768.1 |
| 14 | e15_base_weather_q | 10.1 | True | True | 0.0000 | 今天天气怎么样？ | 650.3 | 626.0 | 0.0 | 0/0 | 201.0 |
| 15 | e17_clip_x8 | 10.2 | True | True | 0.0000 | 今天天气怎么样？ | 712.3 | 624.7 | 0.0 | 0/0 | 205.4 |
| 16 | e18_fmt_8k | 10.2 | True | True | 0.0000 | 今天天气怎么样？ | 741.3 | 624.1 | 0.0 | 0/0 | 205.9 |
| 17 | e19_fmt_44k1 | 10.0 | True | True | 0.0000 | 今天天气怎么样？ | 579.0 | 625.9 | 0.0 | 0/0 | 205.3 |
| 18 | e20_fmt_48k | 10.1 | True | True | 0.0000 | 今天天气怎么样？ | 583.3 | 625.6 | 0.0 | 0/0 | 203.1 |
| 19 | e21_fmt_16k_stereo | 10.1 | True | True | 0.0000 | 今天天气怎么样？ | 647.6 | 626.8 | 0.0 | 0/0 | 205.9 |
| 20 | e22_fmt_48k_stereo | 10.1 | True | True | 0.0000 | 今天天气怎么样？ | 642.6 | 623.5 | 0.0 | 0/0 | 205.1 |
| 21 | e07_rapid_1_open_light | 2.6 | True | True | 0.0000 | 打开灯。 | 785.4 | 230.2 | 0.0 | 0/0 | 207.9 |
| 22 | e07_rapid_2_time_q | 5.8 | True | True | 0.0000 | 现在几点了？ | 679.8 | 635.3 | 0.0 | 0/0 | 62.9 |
| 23 | e07_rapid_3_play_music | 4.6 | True | True | 0.0000 | 放一首歌。 | 785.5 | 651.4 | 0.0 | 0/0 | 56.2 |
| 24 | e07_rapid_4_math_q | 4.2 | True | False | 0.0000 | 三加五等于几？ | 636.4 | 1327.2 | 1010.7 | 2/2 | -1002.6 |
| 25 | e08_two_q_contig | 10.5 | True | False | 0.0000 | 今天天气怎么样？明天天气怎么样？ | 632.2 | 582.9 | 74.1 | 1/1 | 184.7 |
| 26 | e08b_two_q_pause80 | 10.4 | True | False | 0.0000 | 今天天气怎么样？明天天气怎么样？ | 646.8 | 583.9 | 73.0 | 1/1 | 186.7 |
| 27 | e09_two_q_pause400 | 9.9 | False | False | 0.5000 | 明天天气怎么样？ | 547.7 | 845.1 | 165.5 | 3/2 | -145.5 |
| 28 | e10_self_correct_natural | 14.0 | True | False | 0.0000 | 请帮我订明天去上海的机票。不是，我是说后天去北京的机票。 | 786.9 | 587.3 | 318.6 | 2/2 | -298.6 |
| 29 | e10b_self_correct_pause300 | 14.0 | True | False | 0.0000 | 请帮我订明天去上海的机票。不是，我是说后天去北京的机票。 | 791.8 | 586.9 | 317.0 | 2/2 | -297.1 |
| 30 | e11_code_switch | 45.1 | True | False | 0.0571 | 请把 G P U 的 clock 调到 2.4 G Hz，然后告诉我 1024 纬兆等于多少 G B。 | 977.9 | 1160.7 | 184.2 | 2/2 | -164.3 |
| 31 | e12_homophones | 32.9 | True | False | 0.0000 | 四是四，十是十，十四是十四，四十是四十。 | 787.6 | 2520.6 | 1408.9 | 4/3 | -1401.2 |
| 32 | e13_no_punct_statement | 13.6 | True | False | 0.0000 | 北京是中国的首都。 | 790.5 | 1696.2 | 1227.0 | 1/1 | -1207.0 |
| 33 | e13b_punct_statement | 13.5 | True | False | 0.0000 | 北京是中国的首都。 | 787.1 | 1698.9 | 1170.3 | 1/1 | -1150.3 |
| 34 | e14_trailing_open | 9.6 | True | False | 0.0000 | 我本来想今天去爬山，但是。 | 948.7 | 1724.9 | 745.1 | 2/1 | -725.1 |
| 35 | e15_base_weather_q | 10.2 | True | True | 0.0000 | 今天天气怎么样？ | 737.9 | 624.9 | 0.0 | 0/0 | 208.6 |

### 5.4 资源、热/频率与漂移

| 进程 | RSS 首 / p50 / max / 末 (MiB) | RSS Δ首→末 | fds min / p50 / max（末） | threads min / p50 / max（末） | alive |
|---|---|---:|---|---|---|
| gateway | 83.3 / 129.7 / 133.7 / 132.5 | +49.2 MiB | 17 / 17 / 21（17） | 13 / 14 / 17（14） | 643/643 |
| asr | 2710.7 / 2787.7 / 2875.9 / 2787.7 | +77.0 MiB | 48 / 48 / 49（48） | 14 / 14 / 14（14） | 643/643 |
| tts | 5088.4 / 5162.7 / 5165.3 / 5162.7 | +74.3 MiB | 38 / 38 / 39（38） | 9 / 9 / 9（9） | 643/643 |
| llm | 3742.9 / 3743.4 / 3743.4 / 3743.4 | +0.5 MiB | 38 / 38 / 39（38） | 2 / 2 / 2（2） | 643/643 |

- **RSS 时间趋势（10 等分桶均值，MiB）**：gateway `[126.3, 127.6, 127.9, 128.6, 129.7, 130.0, 131.9, 132.7, 132.9, 132.7]`（首采样 83.3，早期预热后末 30% 基本平台）；asr `[2716.7, 2739.5, 2801.5, 2815.6, 2790.8, 2787.4, 2783.9, 2798.9, 2841.6, 2802.0]`（随请求波动，无单调上升）；tts `[5088.8, 5089.1, 5092.8, 5163.4, 5163.2, 5163.0, 5162.8, 5162.9, 5163.4, 5163.6]`（约前 30–40% 预热到位后完全平台）；llm `[3743.0, 3743.3, 3743.4, 3743.4, 3743.4, 3743.4, 3743.4, 3743.4, 3743.4, 3743.4]`。fds/threads 五等分均值也稳定（gateway fds 17.6→18.8、threads 恒 14；asr fds 48.1→48.2、threads 恒 14；tts fds 38.1→38.4、threads 恒 9；llm fds 38.1→38.4、threads 恒 2）。**结论：21.5 min 窗口内仅见早期预热内存增长，未见渐进 RSS/fd/线程泄漏；不能据此证明数小时以上长期无泄漏。**
- **内存/交换**：`MemAvailable` 首 3,187,488 kB（3112.8 MiB）/ 末 2,794,668 kB（2729.2 MiB）/ min 2,774,624 kB / max 3,187,488 kB，Δ **-392,820 kB（-383.6 MiB）**（与 4 进程预热/缓存一致，非持续单调下降）；`SwapUsed` 首 251,392 kB / 末 250,624 kB / min 250,624 / max 251,392，Δ **-768 kB**（无 swap 增长）。
- **温度/频率**：GPU 温度 min 60.093 / max 74.625 / 首 64.968 / 末 66.375 °C；CPU 温度 min 57.593 / max 67.937 / 首 63.187 / 末 63.750 °C；GPU 频 306–1173 MHz（首/末 306），CPU 频 729.6–1984 MHz（末为 idle 729.6）。**未观察到热节流**（温度峰值 74.6 °C、首末接近，GPU/CPU 频率均可升到各自 max；未额外读取节流计数器）。
- **延迟漂移**：原始首/末 1/3 对比 TTFA 733.7→756.0（+3.0%）、max_gap 950.8→1161.6（+22.2%）、max_underrun 398.8→557.9（+39.9%）、clause 失配 0→0，但两段轮次组合不同（首段含 3 个极短 `e07_rapid_1..3`）。按相同轮次配对（t00–t14 vs t21–t35，n=15）：TTFA 均值 746.1→754.8 ms（+8.7 ms）、`max_gap` 均值 1030.7→1030.4 ms（-0.3 ms）、`max_underrun` 均值 449.0→446.3 ms（-2.7 ms）、`ttfb_text` 均值 601.7→601.5 ms（-0.1 ms），**无系统性时延漂移**。
- 残余：21.5 min 仅为 ≥20 min 门槛，未覆盖小时级泄漏；e09 功能失败×2 与 replay strict 22/36 失败（见 §8）。


## 6. 离线客观音频检查

> 仅客观声学与回环 ASR 检查，**不做 MOS 或主观听感结论**。原始输出均为 24 kHz s16le mono 原始 PCM；24 条样本全部偶数字节、非空。

### 6.1 测量口径修正（重要）

- 原始 `edge_driver.py` 生成 `audio_items.json` 时把 `expected_text` 填成了**输入参考文本**（如 `打开灯。`），因此原始 `audio_analysis.json` 中的 `asr_cer`/`asr_exact_norm` 是把“系统回复音频的回环 ASR”与“用户输入”比较，**数值无效**（例：soak_t00 报 2.3333）。
- 已修正 `edge_driver.py`（改用 `rec.llm_text` 作为期望回复文本），并按同一归一化规则（去空白/标点、小写、Levenshtein CER）离线重算：结果保存为 `results/analysis/audio_corrected.json`，并写入 manifest 的 `results_summary.audio`。下文**只引用修正后的 `asr_cer_vs_llm` / `asr_exact_norm_vs_llm`**。
- 回环 ASR 方法：隔离栈 ASR（18401，`/transcribe_pcm?sample_rate=16000&format=s16le`），PCM 从 24 kHz 线性重采样到 16 kHz 后发送；同 §1.5。

### 6.2 汇总

- 24 条：7 条 soak 保存输出、7 条 edge_E 输出、4 条 edge_G 输出、6 条既有只读 PCM（suite2_ep / suite2 的 `default_p1_ABE_A_i0` cold/warm 各 2 条 + ttsfix 的 `greedy_p1_ADE_A_i0` cold/warm 各 2 条；只读未改动）。既有 6 条在原始 `audio_analysis.json` 中 `label` 被截断为末 4 段导致重名，实际 `path` 不同（见 manifest 中 `path`）。
- **格式/削波/DC/重复前缀**：24/24 偶数字节，`clip_frac = 0.0` 全部（peak 范围 **-7.91 ~ -1.85 dBFS**，RMS **-25.17 ~ -21.00 dBFS**），`|dc_offset| ≤ 6.2e-5`，重复前缀启发式 `False` 全部；静音比 0.0441–0.2029，首/尾静音 0–20 / 0–80 ms。
- **内部停顿**（20 ms 帧静音检测）：短回复内部 pause p50 60–100 ms；最大内部停顿 620 ms（e11 35.81 s 长回复，≥300 ms 共 4 处）、480 ms（soak_t12 同音绕口令回复，1 处）、360 ms（天气回复等，1 处）；其余短句 ≤120 ms。仅作客观统计，不能据此评价自然度/MOS。
- **回环 ASR CER（对 LLM 回复文本）**：有期望回复的 18 条中 **16 条有效，全部 CER=0.0 / exact_norm=True**；另 2 条为同一 `e11_code_switch` 输出（`edge_E/e11` 与 `soak_t30`，均 35.81 s），隔离 ASR `/transcribe_pcm` 返回 **HTTP 400 Bad Request**（超过 Qwen3-ASR 单请求 30 s 限制），无回环文本、无法计算 CER（列失败门禁，见 §8）。既有只读 6 条回环 ASR 均返回非空正常中文（无参考文本）：4 条 default 为 `我无法获取实时天气信息。建议您查看当地气象预报。…`，2 条 greedy 为 `好的，那我们改个时间吧，或者换个地点。`
- 输出 PCM 中 e08/e09/e15/e17/e18–e22 等短/同源问题回复的长度、峰值、内部停顿高度一致（同一 LLM/TTS 输出；e15/e17/e18–e22 等对应 PCM 字节一致或哈希相同见 `soak_E.json`/`edge_E.json` 的 `pcm_sha256`）。

### 6.3 逐条客观指标（24 条）

| 样本 | 类别 | 时长 s | peak dBFS | clip | RMS dBFS | DC | 静音比 | 首/尾 ms | 内部 pause p50/max (≥300ms 数) | dup | 回环 vs LLM 回复 |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|---|---|
| soak/soak_t00_e07_rapid_1_open_light.pcm | soak | 1.73 | -7.3 | 0.0 | -23.06 | 4.7e-05 | 0.093 | 0/80 | 80.0/80.0 (0) | False | CER=0.0 exact=True |
| soak/soak_t06_e09_two_q_pause400.pcm | soak | 6.38 | -3.97 | 0.0 | -21.9 | 6.2e-05 | 0.0564 | 20/20 | 90.0/120.0 (0) | False | CER=0.0 exact=True |
| soak/soak_t12_e13b_punct_statement.pcm | soak | 11.77 | -3.61 | 0.0 | -21.0 | 4.1e-05 | 0.1446 | 0/60 | 80.0/480.0 (1) | False | CER=0.0 exact=True |
| soak/soak_t18_e20_fmt_48k.pcm | soak | 9.33 | -1.85 | 0.0 | -21.76 | 5.1e-05 | 0.1137 | 20/0 | 80.0/360.0 (1) | False | CER=0.0 exact=True |
| soak/soak_t24_e07_rapid_4_math_q.pcm | soak | 1.35 | -7.91 | 0.0 | -25.17 | 1.6e-05 | 0.1642 | 20/60 | 70.0/120.0 (0) | False | CER=0.0 exact=True |
| soak/soak_t30_e11_code_switch.pcm | soak | 35.81 | -2.41 | 0.0 | -22.41 | 3.8e-05 | 0.114 | 0/40 | 60.0/620.0 (4) | None | **HTTP 400** |
| soak/soak_t35_e15_base_weather_q.pcm | soak | 9.33 | -1.85 | 0.0 | -21.76 | 5.1e-05 | 0.1137 | 20/0 | 80.0/360.0 (1) | False | CER=0.0 exact=True |
| edge_E/e06_ultralong_35s_pauses300.pcm | edge | 8.32 | -2.36 | 0.0 | -22.63 | 3e-05 | 0.0938 | 0/60 | 80.0/120.0 (0) | False | CER=0.0 exact=True |
| edge_E/e08_two_q_contig.pcm | edge | 7.48 | -6.65 | 0.0 | -22.22 | 3.8e-05 | 0.0802 | 20/0 | 90.0/360.0 (1) | False | CER=0.0 exact=True |
| edge_E/e09_two_q_pause400.pcm | edge | 6.38 | -3.97 | 0.0 | -21.9 | 6.2e-05 | 0.0564 | 20/20 | 90.0/120.0 (0) | False | CER=0.0 exact=True |
| edge_E/e10_self_correct_natural.pcm | edge | 7.26 | -3.82 | 0.0 | -22.18 | 2.8e-05 | 0.0441 | 0/60 | 80.0/100.0 (0) | False | CER=0.0 exact=True |
| edge_E/e11_code_switch.pcm | edge | 35.81 | -2.41 | 0.0 | -22.41 | 3.8e-05 | 0.114 | 0/40 | 60.0/620.0 (4) | None | **HTTP 400** |
| edge_E/e15_base_weather_q.pcm | edge | 9.33 | -1.85 | 0.0 | -21.76 | 5.1e-05 | 0.1137 | 20/0 | 80.0/360.0 (1) | False | CER=0.0 exact=True |
| edge_E/e17_clip_x8.pcm | edge | 9.33 | -1.85 | 0.0 | -21.76 | 5.1e-05 | 0.1137 | 20/0 | 80.0/360.0 (1) | False | CER=0.0 exact=True |
| edge_G/e06_ultralong_35s_pauses300.pcm | edge_fix | 5.45 | -2.5 | 0.0 | -21.22 | 4.7e-05 | 0.0588 | 0/0 | 80.0/80.0 (0) | False | CER=0.0 exact=True |
| edge_G/e08_two_q_contig.pcm | edge_fix | 7.48 | -6.65 | 0.0 | -22.22 | 3.8e-05 | 0.0802 | 20/0 | 90.0/360.0 (1) | False | CER=0.0 exact=True |
| edge_G/e09_two_q_pause400.pcm | edge_fix | 6.38 | -3.97 | 0.0 | -21.9 | 6.2e-05 | 0.0564 | 20/20 | 90.0/120.0 (0) | False | CER=0.0 exact=True |
| edge_G/e15_base_weather_q.pcm | edge_fix | 9.33 | -1.85 | 0.0 | -21.76 | 5.1e-05 | 0.1137 | 20/0 | 80.0/360.0 (1) | False | CER=0.0 exact=True |
| suite2_ep/default_p1_ABE_A_i0_cold_t01 | existing_readonly | 9.62 | -2.59 | 0.0 | -21.79 | 5.6e-05 | 0.1455 | 20/60 | 100.0/300.0 (1) | False | 无参考文本 |
| suite2_ep/default_p1_ABE_A_i0_warm_t01 | existing_readonly | 9.62 | -2.59 | 0.0 | -21.79 | 5.6e-05 | 0.1455 | 20/60 | 100.0/300.0 (1) | False | 无参考文本 |
| suite2/default_p1_ABE_A_i0_cold_t01 | existing_readonly | 9.62 | -2.59 | 0.0 | -21.79 | 5.6e-05 | 0.1455 | 20/60 | 100.0/300.0 (1) | False | 无参考文本 |
| suite2/default_p1_ABE_A_i0_warm_t01 | existing_readonly | 9.62 | -2.59 | 0.0 | -21.79 | 5.6e-05 | 0.1455 | 20/60 | 100.0/300.0 (1) | False | 无参考文本 |
| ttsfix/greedy_p1_ADE_A_i0_cold_t01 | existing_readonly | 2.77 | -5.43 | 0.0 | -22.22 | 6e-06 | 0.2029 | 20/60 | 240.0/360.0 (1) | False | 无参考文本 |
| ttsfix/greedy_p1_ADE_A_i0_warm_t01 | existing_readonly | 2.77 | -5.43 | 0.0 | -22.22 | 6e-06 | 0.2029 | 20/60 | 240.0/360.0 (1) | False | 无参考文本 |

> `e11` 两条均 35.81 s、峰值 -2.41 dBFS、内部停顿 ≥300 ms 4 处（最大 620 ms），不能做 30 s 回环；该风险已记入 §8。不做 MOS 结论。


## 7. 根因与修复

新增补丁：`docs/patches/nx-robustness-edge/gateway_edge_robustness.patch`（7707 B，SHA256 `5ffe736808f8d75196f04acd4d9fa0f33dbb0de9e4e0a5f0d43c287cc121a5a6`），应用于 E（`gateway_session_orchestrator.patch + asr_worker_raw_pcm.patch + gateway_spec_turn.patch + gateway_llm_hold.patch + gateway_clause_split.patch + combined gateway_text_endpoint/gateway_tts_punct`），全部 env 默认 OFF；在干净 E 上 `git apply --check`/`patch` 与 `py_compile` 通过。README 见 `docs/patches/nx-robustness-edge/README.md`。

| 环境变量 | 默认 | 位置 | 作用 |
|---|---|---|---|
| `EDGE_WS_GUARD=1` | OFF | `gateway/app.py`、`gateway/session_orchestrator.py` | WS loop 忽略非对象 JSON 并打印 `[gw] edge_ws_guard ignored non-dict JSON: <type>`；捕获单条 PCM/控制消息处理异常并记录 `[gw] edge_ws_guard control/pcm error`，连接与进程保持存活；`handle_control` 对非 dict 防御，`text_turn` 的非字符串 `text` 视为空串 |
| `EDGE_PCM_ALIGN=1` | OFF | `gateway/session_orchestrator.py` | 用 `_pcm_byte_tail` 在任意/奇数长度 WS 二进制 PCM 分片间保留 1 个尾字节，避免 `np.frombuffer(..., int16)` 抛 `ValueError`；`reset` 清空字节尾；偶数字节分片路径不变 |
| `EDGE_MAX_BUFFER_SECONDS=28` | 0/OFF | `gateway/session_orchestrator.py` | 统计**总缓冲帧数**（语音+停顿+预卷，预卷移除旧帧时扣减），到上限触发 `edge_max_buffer` finalize，避免停顿掩盖总时长导致 >30 s 音频送入 Qwen3-ASR |

### 7.1 协议/会话缺陷（E pre 失败 11 项 → G post 22/22 guard 通过）

网关日志 `gateway_E_pre.log` 中 11 个未捕获异常逐一对应：

1. **`handle_control` 假设消息是 dict**（5 个 traceback：`'list'/'str'/'NoneType'/'int'/'bool' object has no attribute 'get'`，`gateway_E_pre.log` 第 243/301/359/417/475 行附近）：`gateway/app.py` 把任意合法 JSON 传给 `session.handle_control(data)`，`data.get("type")` 直接崩溃，异常逃出 WS 循环导致 uvicorn ASGI 异常并断开连接。修复：`EDGE_WS_GUARD=1` 下 app 先判 `isinstance(data, dict)`，否则记录日志 `continue`；`handle_control` 自身也加防御。G 日志出现 5 条 `[gw] edge_ws_guard ignored non-dict JSON`，5 个测试均保持连接并通过恢复轮。
2. **`text_turn` 非字符串 text**（2 个 traceback：`'int'/'list' object has no attribute 'strip'`，`gateway_E_pre.log` 第 533/591 行附近）：`text = (msg.get("text") or "").strip()` 对数字/列表崩溃。修复：`EDGE_WS_GUARD=1` 下非 str 归一为 `""`，空文本不触发轮次；G 两项 guard 通过且连接存活。
3. **奇数/任意字节 PCM 分片**（4 个 traceback：`ValueError: buffer size must be a multiple of element size`，`gateway_E_pre.log` 第 649/707/765/823 行附近）：`handle_pcm_chunk` 直接 `np.frombuffer(pcm_bytes, dtype=np.int16)`；`3B`、`257B`、`[1,2,3,5,7,257]`、`101B 前缀+reset` 4 项测试全部 `ConnectionClosedError` 失败。修复：`EDGE_PCM_ALIGN=1` 跨分片拼接奇数字节尾；G 上 4 项全部严格通过并得到正确 ASR 文本（`打开灯。`/`现在几点了？`/`放一首歌。`/`现在几点了？`）。
4. **总体兜底**：`EDGE_WS_GUARD=1` 还在 app 层对 `handle_pcm_chunk`/`handle_control` 加 per-message try/except，防止其他未预期单条消息异常杀死连接。G post：`n_exceptions=0`、`Traceback=0`、`alive_same_conn=13`（pre 为 3）。
5. **未改变项（按契约保留）**：单帧 256 KiB 静音正常处理；17 MiB (>16 MiB max_size) 由 websockets/uvicorn 以 close `1009` 拒绝（两侧一致，服务器存活并恢复）；三次不同阶段断连、2/4 并发、12 次反复断连、未节流突发、98 s 空闲后同连接发轮在 E/G 均通过。

### 7.2 超长停顿句上限（E/G e06）

- 根因：E 的 `max_speech_len` 只累计“被 VAD 判为语音”的帧（`_speech_frames`），300 ms 内部停顿不计数（或部分不计入），总缓冲可远超 28 s 语音帧数；G 补丁额外计数总缓冲（含停顿/预卷）并在 `EDGE_MAX_BUFFER_SECONDS=28` 触发 `edge_max_buffer`。
- 验证：G e06 gateway `turn_end_triggers={edge_max_buffer:1, text_neutral:1}`，日志确认 28 s 上限触发；但持续输入仍在继续，触发后剩余语音造成 1 次 speech barge-in，第二段被识别并回答（尾段 ASR `晚上计划把剩下的资料看完，并且准备一下周五的汇报。`，TTFA 786.9 ms，wall 39.87 s）。未出现 >30 s 的 ASR 超限请求/错误。语义上仍不是“单轮合并 >28 s 语音”，见 README 与 §8。

### 7.3 未修复/未打补丁的边界缺陷（明确列为残余）

- **e09 问号后 420 ms 停顿被提前切轮**：E 的文本端点用 `VAD_TEXT_QUESTION_FRAMES=12`（16 ms hop 下 ~192 ms，加帧对齐触发 `text_question(sil=15)`≈240 ms）在首问后立即收尾，早于 420 ms 停顿结束；G 继承同一逻辑。已存在的 env `VAD_TEXT_QUESTION_FRAMES` 可调大（例如 28–32，约 448–512 ms 静音），但会线性增加所有问句的 TTFA；本次未改 E 固定配置，也未新增补丁，残留为已知权衡。
- **e02 -40 dBFS 白噪误触发**：稳态噪声被 VAD/ASR 判成语音并幻觉 `嗯。`，A/E 都失败（E 甚至完成整轮回复）；G 未改 VAD 噪声门限/ASR 置信度过滤，仍会失败。
- **e11 ASR 格式**：GPU→`G P U`、GHz→`G Hz`、MB→`纬兆` 在 A/E 一致出现，属 ASR 模型/后处理层，非本轮网关/端点补丁范围。
- **e05/e16 2.2 s 可选观察窗**：探测端在 `llm_final` 前关闭连接导致 `final_received=None`，但 ASR、PCM、TTFA 均已观测到；判定允许可选轮。属测量窗口设置，不是服务端丢轮。

## 8. 失败门禁与残余风险

> 以上与以下均不构成 SOTA 或整体 PASS 声明；按各域门禁逐条列出失败与未覆盖项。

### 8.1 明确的失败门禁

| 域 | 门禁结果 | 失败项 / 说明 |
|---|---|---|
| 边界输入 28 条（修正门禁） | A **21/28**；E **26/28**；G 抽查 **7/8** | E 失败 `e02_noise_3s`（-40 dBFS 稳态白噪触发整轮回复）、`e09_two_q_pause400`（420 ms 停顿提前切轮，仅第二问）；G 继承 e09；A 另失败 e08/e10/e10b/e12/e14，原始脚本旧门禁 22/28 已按修正口径 21/28 |
| 协议/会话 22 项 | E pre 11/22 guard（4 客户端异常、网关 11 Traceback）；G post **22/22 guard 通过**（15 严格 + 7 guard 语义），0 异常、0 Traceback，`/health` ok | G 下 17 MiB 超限帧按协议库预期 close 1009（服务器存活）；无应用层协议失败门禁。残余：4 并发客户端串行排队尾端 TTFA 9.4 s；协议后即时快照 gateway RSS/fd 增长（见 §4.3），非长时泄漏结论依据 §5 |
| 长时浸泡 36 轮（E） | 功能 Gate **34/36**；**replay strict 14/36（22/36 失败）** | 功能失败：t06/t27 `e09_two_q_pause400`（CER 0.5，`barge_in_count=1`）。**replay strict 失败 22 轮全部为多分句/重试轮**：t03/t24、t04/t25、t05/t26、t06/t27、t07/t28、t08/t29、t09/t30、t10/t31、t11/t32、t12/t33、t13/t34（各轮 `rpg/ge50/margin` 明细见 §5.2；`e08/e08b` margin 正但仍 rpg=1/1 失败）。无崩溃、全部进程存活、`/health` ok；资源 21.5 min 观察未见渐进泄漏，但窗口不足以排除小时级泄漏 |
| 离线音频客观/回环 | 格式/无削波/DC/重复前缀 **24/24 通过**；回环 ASR 有效 **16/16 全部 CER=0**；**e11×2 回环 HTTP 400** | `edge_E/e11_code_switch` 与 `soak_t30_e11_code_switch` 输出 35.81 s，超过隔离 ASR 30 s 请求上限，HTTP 400 / 无回环文本，无法计算 CER；只读既有 6 条无参考文本（回环文本正常）。不做 MOS 结论 |


### 8.2 残余风险与限制

- **残余功能缺陷**：e02 低幅稳态噪声误触发（A/E 均失败，E 会整轮回复）；e09 问号后 ≥~240 ms 停顿被提前切轮（A/E/G 均失败，只答第二问）；e06 >28 s 单句无法语义合并（仅保证 28 s 上限触发、避免 30 s ASR 限制，持续语音仍会 barge-in/第二轮）。
- **A 基线边界失败面**：A 在 e08/e09/e10/e10b/e12/e14/e02 共 7 项失败（自然停顿即切轮、自纠/同音/开放句尾丢上下文），且 e06 切成 6 个 ASR final/9 次 barge-in。
- **E/G 重试与抖动**：E 边界运行 TTS retry 13 次（A 6 次）、tail-cut 1 次（e12 长绕口令句 retry 7）；复杂长句的 max_gap/underrun 仍可达 2.5 s/1.4 s；G 抽查中 TTFA 515–787 ms、underrun max 165.7 ms（仅 8 条样本，不代表全量）。
- **协议资源观测**：协议测试后即时快照 gateway fds +10（G）/ +32（E pre，伴随异常断连）、RSS +59 MB（G）/+34.6 MB（E pre）；单次快照不能区分缓存与泄漏，长期趋势以 §5 soak 首末/分位为准；超限帧 (>16 MiB) 仍由 uvicorn/websockets 以 1009 关闭，未新增应用层限流；并发 4 客户端为串行 LLM/TTS 排队，尾端 TTFA 可达 ~9.4 s。
- **输入格式范围**：8k/44.1k/48k/立体声是探针客户端 downmix+重采样后测试；网关 wire protocol 仍固定 16 kHz mono s16le。
- **浸泡重放与连续性**：E 在 36 轮浸泡中 replay strict 仅 14/36 通过；22 个失败全部落在多分句/重试轮（含 `e10/e10b/e12/e13/e13b/e14/e08/e08b` 及 `e07_rapid_4`），出现 1–4 个分句/重试间隙、margin 最低 -1407.9 ms；`max_gap` 最大 2526.4 ms、`max_underrun` 最大 1416.2 ms；`tts_retry=26`、`tts_tail_cut=2`。这属于 E 既有分句/重试流式缺陷，本轮未改，不能宣称 replay strict 通过。
- **长时浸泡负载与资源**：仅 21.5 min（1290 s）；预热阶段 gateway/asr/tts RSS 分别增加约 49/77/74 MiB，`MemAvailable` 下降 383.6 MiB；之后各桶平台/波动、fds/threads 稳定、swap 未增长、温度 max 74.6 °C 且无频率塌陷；无法由此排除数小时以上缓慢泄漏。e09 在浸泡中重复 2 次功能失败。
- **音频回环超限**：e11 code-switch 回复输出 35.81 s，使隔离 ASR `/transcribe_pcm` 返回 HTTP 400（>30 s 请求限制），回环 CER 无法覆盖这两条样本；另外 e11 回复文本自身含异常字符 `10�`，属 LLM/文本边界问题。
- **测量口径**：`no_turn*`/可选 blip 的 2.2 s 观察窗可能截断 `llm_final`；修正门禁对 A e02 与原始脚本结果不同（21 vs 22），本报告采用修正口径并保留原始差异说明。`audio_analysis.json` 原始 `expected_text` 误填输入文本导致原始 `asr_cer` 无效，已改用 `rec.llm_text` 重算（§6.1），原始文件保留作审计。
- **音频判定限制**：离线检查仅客观声学/回环 ASR 指标，不做 MOS 或主观自然度结论；回环 ASR 受 ASR 模型自身错误影响（如 e11 格式）。
- **环境隔离**：所有 NX 运行经 `nx_locked.sh` 串行，仅使用隔离端口 18400–18404 与自有目录；未触碰生产 8100–8104、生产 app/模型/进程；未重编模型/库；未 git push。


## 9. 数据、复现与清理证据

### 9.1 数据与产物路径

- NX 隔离运行目录（状态根，测试后清理）：`/home/wwxq/apxopt/results/nx_system/final_v2/edge_20261218`（含 `stack/{A_part1,E_part1,G_part1,E_soak}`、`results/{part1,soak}`）；远端工作目录 `/tmp/nx_edge_20261218`。
- 本机会话临时副本：`/tmp/nx_edge_20261218/results/part1`（`edge_A.json`、`edge_E.json`、`edge_G_subset.json`、`protocol_pre_E.json`、`protocol_post_G.json`、`gateway_E_pre.log`、`gateway_G_post.log`、`tts_G_post.log`、`pcm_A/E/G` 等）、`results/soak`（`soak_E.json`、`soak_monitor.jsonl`、`gateway_E_soak.log`、`tts_E_soak.log`、`asr_E_soak.log`、`audio_analysis.json`、`audio_items.json`、`pcm_soak/`）、`results/analysis`（`summary.json`、`tables.md`、`audio_corrected.json`）、`results/cleanup/*.json`。
- 工作区交付物（均在 `/Users/wwxq/Documents/ApxInf_December/` 下）：
  - `docs/REPORT-2026-1218-NX-edge-protocol-soak.md`（本报告）
  - `docs/assets/edge_protocol_manifest.json`（28 输入 WAV 元数据与哈希、变体/环境变量、22 项协议测试说明、36 轮浸泡工作负载、结果摘要、脚本 SHA256、清理证据）
  - `docs/patches/nx-robustness-edge/gateway_edge_robustness.patch`（7707 B，SHA256 `5ffe736808f8d75196f04acd4d9fa0f33dbb0de9e4e0a5f0d43c287cc121a5a6`）、`README.md`、`edge_gen.py`、`scripts/`（11 个脚本，见下）
  - `docs/assets/audio/edge_protocol/`（5 个 WAV，共 1.7 MB；由实测 24 kHz mono s16le PCM 加 WAV 头生成）：`E_e15_base_weather_q.wav`（447,884 B，SHA256 `23e6a750…`）、`E_e08_two_q_contig.wav`（359,084 B，`0aa5155c…`）、`E_e10_self_correct_natural.wav`（348,524 B，`ad7c403e…`）、`E_e09_two_q_pause400_false_cut.wav`（306,284 B，`4307aaf7…`）、`G_e06_ultralong_capped.wav`（261,644 B，`8538ed18…`）。
  - 工作区原有音频 `docs/assets/audio/A_warm_t02.*`、`B_warm_t02.*`、`multiturn/` 及其他 agent 文件未改动；历史只读 PCM（suite2/suite2_ep/ttsfix）只读检查未修改。
- 脚本清单（`docs/patches/nx-robustness-edge/scripts/` 与远端运行副本一致）：`edge_probe.py`、`edge_matrix.py`、`protocol_tests.py`、`soak.py`、`audio_analysis.py`、`edge_driver.py`、`verify_cleanup.py`、`analyze_results.py`、`gen_tables.py`、`build_manifest.py`、`pcm_to_wav.py`；另有顶层 `edge_gen.py` 与 `gateway_edge_robustness.patch`。各脚本字节数/SHA256 见 manifest `scripts_provenance`。

### 9.2 复现方式（摘要）

- 全部 NX/GPU 命令仅通过 `ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh '<cmd>'"` 串行执行；隔离栈只使用端口 18400–18404，状态根仅 `.../edge_20261218`；未触碰生产 8100–8104、`/home/wwxq/apxopt/nx_stack/app`、生产库/模型/进程；未重编模型/库；未执行 git push。
- 边界 WAV：`edge_gen.py` 确定性生成 28 个 WAV（macOS `say -v Tingting` + `afconvert` + 固定 seed numpy 噪声/click/burst/增益/削波/格式变体）；清单、格式、SHA256 见 manifest `edge_inputs` 及 §1.2。
- 运行入口：`edge_driver.py` 负责启动隔离栈并串联 A/E/G part1 边界、G 抽查、协议 E pre / G post、E soak（1290 s）、离线 audio_analysis 与清理；探针 `edge_probe.py` 负责 16 kHz mono 客户端 downmix/线性重采样、实时帧发送与指标采集；`edge_matrix.py`、`protocol_tests.py`、`soak.py`、`audio_analysis.py` 可单独复跑；分析 `analyze_results.py`、`gen_tables.py`、`build_manifest.py`、`pcm_to_wav.py`。
- 变体 env 见 §1.1 与 manifest `variants`（A 基线无补丁；E 为指定补丁组合；G = E + `EDGE_WS_GUARD=1,EDGE_PCM_ALIGN=1,EDGE_MAX_BUFFER_SECONDS=28`）。补丁默认 OFF。
- 口径注意：§3.1 对 A 原始 gate 重算（旧脚本 22/28 → 修正 21/28）；§6.1 对 `audio_analysis.json` 的 `expected_text` 误填做离线修正（用 `rec.llm_text` 重算，原始 `audio_analysis.json` 保留作审计）。

### 9.3 清理证据

每次变体运行结束时的隔离栈清理（`stop_stack` 仅依据自有 stack run 目录 PID 文件，stop_rc=0，端口 18400–18404 等待释放成功，未创建 `active_run` 标记）：

| run | pids_before | alive_after | stop_rc | ports_free | active_run marker created |
|---|---|---|---:|---|---|
| A / part1 (A_part1_cleanup.json) | `{"gateway": 125326, "asr": 125308, "tts": 125289, "llm": 125272}` | all false ({"gateway": false, "asr": false, "tts": false, "llm": false}) | 0 | True / elapsed 59.55 s | False |
| E / part1 (E_part1_cleanup.json) | `{"gateway": 126941, "asr": 126915, "tts": 126895, "llm": 126878}` | all false ({"gateway": false, "asr": false, "tts": false, "llm": false}) | 0 | True / elapsed 59.04 s | False |
| E / soak (E_soak_cleanup.json) | `{"gateway": 129159, "asr": 129107, "tts": 128841, "llm": 128757}` | all false ({"gateway": false, "asr": false, "tts": false, "llm": false}) | 0 | True / elapsed 59.55 s | False |
| G / part1 (G_part1_cleanup.json) | `{"gateway": 127922, "asr": 127904, "tts": 127874, "llm": 127865}` | all false ({"gateway": false, "asr": false, "tts": false, "llm": false}) | 0 | True / elapsed 58.55 s | False |

最终清理与验证（`verify_cleanup.py --delete`，`nx_locked.sh` 内执行；仅删除自有 `STATE_ROOT` 与 `WORK_ROOT`）：

- 时间戳（UTC）：`2026-12-18T05:07:08Z`；`verify_cleanup.py --delete` 输出保存为本地 `cleanup_evidence.json` 并嵌入 manifest `cleanup_evidence`。
- 自有栈 PID（删除前扫描 pid 文件）：`{}`（stop_stack 已清理 PID 文件，无残留 PID 文件）；`n_stack_pids_alive = 0`；各次运行的 4 进程均已确认 dead（见上表）。
- 自有目录/工作目录内 `active_run` 标记：`[]`（空）；全局 harness/tmp 深度 2 只读扫描：`[]`。
- 残留进程匹配（`edge_20261218|nx_edge_20261218`）：`[]`（空，排除 verify 脚本自身）。
- 隔离端口 18400–18409 bindable（删除前）：`{"18400": true, "18401": true, "18402": true, "18403": true, "18404": true, "18405": true, "18406": true, "18407": true, "18408": true, "18409": true}`；`isolated_ports_all_free = True`；删除后再次 bindable：`isolated_ports_all_free_after_delete = True`。
- 生产端口 8100–8104 只读快照（`ss -ltnp`）：`[]`（测试全程未触碰生产 app/模型/进程，未做任何生产操作）。
- 远端自有目录删除：`removed_dirs = ["/home/wwxq/apxopt/results/nx_system/final_v2/edge_20261218", "/tmp/nx_edge_20261218"]`；删除后仍存在状态：`exists_after_delete = {"/home/wwxq/apxopt/results/nx_system/final_v2/edge_20261218": false, "/tmp/nx_edge_20261218": false}`（均为 false）。


---

# 附录 A：后续 bounded fix 验证（2026-12-18 增量，原始正文未改动）

> 本附录仅追加，§1–§9 正文、原始 36 轮 soak、原 5 个音频交付物与历史只读资料均未改动。本次未新增音频 WAV（保持产物有界），未做 MOS；不宣称整体 PASS/SOTA。

## A.1 范围、补丁与变体

- 补丁：`docs/patches/nx-robustness-edge/gateway_edge_followup.patch`（9,100 B，SHA256 `5d01bcbd32496db8844e09db569c9233971f09958a287ed012121303b8235970`），仅修改 `gateway/session_orchestrator.py`，适用于 `app_G`（E + `gateway_edge_robustness.patch`）→ `app_H`；对 `app_G` 副本 `patch -p1 --dry-run` 通过。新增行为均 env 门控且默认 OFF（`EDGE_NOISE_GUARD=0`、`EDGE_TTS_PREBUFFER_MS=0`）；`VAD_TEXT_QUESTION_FRAMES` 默认仍为 12。
- 隔离栈：仅端口 18400–18404，状态根 `/home/wwxq/apxopt/results/nx_system/final_v2/edge_20261218b`，工作根 `/tmp/nx_edge2_20261218`；全程经 `nx_locked.sh` 串行。未触碰生产 8100–8104/`/home/wwxq/apxopt/nx_stack/app`/模型/库/其他 agent 目录；未 git push。
- 运行环境：驱动需使用 harness venv Python `/home/wwxq/Projects/users/wangchaofan/apxinf-voice/.venv/bin/python`。首次尝试误用 `/usr/bin/python3`（缺 `soundfile`）在启动栈阶段 33.86 s 内失败并自动清理，无残留；改用 venv 后全阶段 `rc=0`。此为测试环境失误，不是源码缺陷，已记录在 manifest。

| stage | app / 额外 env | n | gate_pass | error | replay_strict | elapsed_s |
|---|---|---:|---:|---:|---:|---:|
| `E_baseline` | `app_E` + E_ENV | 17 | 15 | 0 | 7 | 157.57 |
| `H_guard` | `app_H` + `EDGE_NOISE_GUARD=1` | 10 | 10 | 0 | 7 | 91.30 |
| `H_q30` | `app_H` + `VAD_TEXT_QUESTION_FRAMES=30` | 7 | 7 | 0 | 3 | 57.32 |
| `H_prebuf500` | `app_H` + `EDGE_TTS_PREBUFFER_MS=500` | 7 | 6 | 0 | 3 | 95.69 |

各阶段 `tts_retry` 总数：baseline 10、guard 7、q30 1、prebuf500 10；`gw_traceback=0`、`asr_error=0`、`edge_guard=0` 全程。

## A.2 e02_noise_3s（-40 dBFS 稳态白噪声误触发）

**根因**：3.0 s 稳态白噪声触发 VAD 误判语音约 0.30 s；旧逻辑在 `text_neutral(sil=48)` 终轮并启动临时 ASR，Qwen3-ASR 幻觉出 `嗯。`，随后完整 LLM/TTS 响应（131,520 B PCM / 2,740 ms）。

**修复（`EDGE_NOISE_GUARD=1`，默认 OFF）**：在 `_launch_spec` 与 `_finalize_user_turn` 对 32 ms 帧（16 ms hop，仅 RMS ≥ -50 dBFS 活动帧，≥3 帧）计算中位谱平坦度与中位过零率；满足 `flatness >= 0.25 and zcr >= 0.20` 时判定噪声类，跳过临时 ASR 并在终轮 `epoch++` 之前丢弃（不改动已有 active 响应），记录 `[gw] edge_noise_guard drop speech=... flat=... zcr=... active=... trigger=...`。全部 28 个边界 WAV 特征扫查中语音类平坦度 0.000–0.013、ZCR 0.046–0.208（无一误伤），e02 为 flat 0.562 / zcr 0.501。

| 指标 | E baseline | H_guard post |
|---|---|---|
| `gate_pass` | False | **True** |
| `no_turn` | False | **True** |
| ASR | `嗯。`（1 次 final，t=888.9 ms，`text_neutral(sil=48)`） | 空（0 次 final） |
| LLM 文本 | `好的，没问题。有什么我可以帮你的吗？` | 空 |
| PCM | 131,520 B / 2,740 ms | 无 |
| `gw_asr_spec` / `gw_turn_end` | 1 / 1 | 0 / 0 |
| guard 丢弃日志 | 0 | 1（见下） |

实际网关日志：`[gw] edge_noise_guard drop speech=0.30s flat=0.566 zcr=0.500 active=18 trigger=text_no_asr(sil=12)`。注意 followup_matrix 的通用 trigger 正则会把该丢弃日志里的 `trigger=text_no_asr(sil=12)` 计入 `log_delta.turn_end_triggers`；实际 `gw_turn_end=0`、无 ASR/LLM/TTS。

**无回归（其余 9 条共同行）**：`e01/e03/e04/e05/e08/e12/e15/e16/e17` 全部 gate_pass=True；ASR、LLM 文本与 PCM 字节数与 baseline 完全一致；语音行 `edge_noise_guard` 触发数均为 0；TTFA 差值 -2.3 / +6.9（中位）/ +85.1 ms（均值 +18.5 ms，属正常运行波动）。残余风险：这是能量/频谱启发式，若真实输入本身呈平坦宽带噪声特征（≥-50 dBFS、flatness≥0.25、ZCR≥0.20）会被丢弃；对本次 28 个语音样本无误伤，但未测真实噪声下弱语音（极低 SNR）混入场景。

## A.3 e09_two_q_pause400（首问后 420 ms 停顿被提前切轮）

**根因**：`VAD_TEXT_ENDPOINT=1` 下 `VAD_TEXT_QUESTION_FRAMES` 默认 12（16 ms/帧，名义 192 ms；帧对齐 + 文本分类轮询后实际 `sil=15–17`）即对问号结尾文本收尾；420 ms 停顿约 26 帧时首问已被切走，仅第二问被回答（`multi_asr_final=true`、CER 0.5、barge_in=1）。

**选项（已有 env，opt-in，仅建议显式开启，不静默修改默认）**：`VAD_TEXT_QUESTION_FRAMES=30`（名义 ~480 ms）。7 条问句/相关行实测：

| 指标 | E baseline `e09` | H_q30 `e09` |
|---|---|---|
| `gate_pass` | False | **True** |
| ASR finals | 2：`今天天气怎么样？`(1902.2 ms, sil=17) + `明天天气怎么样？`(3932.3 ms, sil=16) | 1：`今天天气怎么样？明天天气怎么样？`(4153.9 ms, `text_question(sil=30)`) |
| CER / exact_norm | 0.5 / False | **0.0 / True** |
| `covers_both_questions` / `multi_asr_final` | True / True | True / **False** |
| LLM 回答 | 仅回答明天 | 完整回答两问 |
| `barge_in_count` | 1 | 0 |
| `client_ttfa_ms` | 515.0 | 635.3 (+120.3) |
| `ttfb_text_ms`（末语音→ASR final） | 264.6 | 491.3 (+226.7) |
| PCM / margin / max_gap | 306,240 B / -148.9 / 845.9 | 359,040 B / +185.0 / 581.8 |
| replay strict | False（rpg 3/2） | False（rpg 1，未开 prebuffer） |

| 7 条 focused 行 | gate base→post | TTFA ms base→post (Δ) | ttfb_text ms base→post (Δ) | ASR final 数 post | ASR post |
|---|---|---|---|---|---|
| `e07_rapid_2_time_q` | True→True | 704.5→710.8 (+6.3) | 264.7→491.9 (+227.2) | 1 | 现在几点了？ |
| `e07_rapid_4_math_q` | True→True | 648.5→617.1 (-31.4) | 329.7→491.8 (+162.1) | 1 | 三加五等于几？ |
| `e08_two_q_contig` | True→True | 671.8→666.7 (-5.1) | 363.1→492.1 (+129.0) | 1 | 今天天气怎么样？明天天气怎么样？ |
| `e08b_two_q_pause80` | True→True | 665.9→633.9 (-32.0) | 363.6→491.3 (+127.7) | 1 | 今天天气怎么样？明天天气怎么样？ |
| `e09_two_q_pause400` | False→True | 515.0→635.3 (+120.3) | 264.6→491.3 (+226.7) | 1 | 今天天气怎么样？明天天气怎么样？ |
| `e15_base_weather_q` | True→True | 644.9→648.0 (+3.1) | 231.9→459.8 (+227.9) | 1 | 今天天气怎么样？ |
| `e16_quiet_x0p03` | True→True | 756.6→712.1 (-44.5) | 297.5→491.7 (+194.2) | 1 | 今天天气怎么样？ |

**权衡结论**：7/7 gate pass（baseline 6/7），e09 修复；代价是末语音到 ASR final 统一延后至 459.8–492.1 ms（Δ +127.7..+227.9 ms，最坏约 +228 ms；e09 +226.7 ms）。在本 spec-turn 预合成栈中，首 PCM `client_ttfa_ms` 实测 Δ -44.5..+120.3 ms（中位 -5.1 ms，均值 +2.4 ms；e09 +120.3 ms），因为加长的停顿等待被临时 LLM/TTS 预生成重叠抵消；无 spec 预合成的栈会直接承受完整 +~230 ms 文本端点延迟。因此保持默认 12，作为 `VAD_TEXT_QUESTION_FRAMES=30` 显式 opt-in。

## A.4 长时 soak replay strict 14/36 根因与 prebuffer 权衡

原始 36 轮 soak（1290 s）：gate 34/36，**replay strict 14/36**，22 条失败最小 margin -1407.9 ms。按日志/时间线分解：

- **12/22 条含 TTS retry**（`tts_retry > 0`，网关 `[gw-tts] retry ... (no speech onset)` / `(speech then >600 ms silence)`，含 abort/重合成停顿 0.7–1.5 s）：
  - `e07_rapid_4`×2（ry=1，margin -997.2/-1002.6）；`e11`×2（ry=2，-163.2/-164.3）；`e12`×2（ry=7 + tail-cut 1，-1407.9/-1401.2）；`e13`×2（ry=1，-1214.5/-1207.0）；`e13b`×2（ry=1，-1140.8/-1150.3）；`e14`×2（ry=1，-768.1/-725.1）。
- **10/22 条无 retry**：
  - `e08/e08b`×4：clause margin 实际为正（+184.4..+186.7 ms），失败源于 clause 内初始流缺口（复现 baseline e08：chunk1 处 75.3 ms gap，首 chunk 仅 60 ms 后隔 165.3 ms 才到下一包；max_gap 582.3 ms 被已有缓冲覆盖，max_underrun 75.2 ms）。
  - `e09`×2：margin -141.9/-145.5 ms，rpg=3，含 clause 边界与 clause 内启动缺口。
  - `e10/e10b`×4：margin -296.2..-298.6 ms，rpg=2；复现 baseline e10：clause0 `好的，` 仅 460 ms，因 `LLM_STOP_HOLD_CLAUSE=1` 串行化，clause1 首包晚 588 ms，边界欠载 319.1 ms + clause 内 104.7 ms 缺口。

**预缓冲评估（`EDGE_TTS_PREBUFFER_MS=500`，默认 0/OFF）**：仅对 7 条代表行做 focused 前后对比（未重跑完整 36 轮 soak）；测试把初始/首 clause PCM 累计到 500 ms 后再发首包。

| 行（focused 7） | baseline rpg | post rpg | margin ms base→post | TTFA ms base→post (Δ) | max_gap ms | max_underrun ms | replay strict base→post |
|---|---|---|---|---|---|---|---|
| `e07_rapid_4_math_q` | 2/2 | 2/2 | -1008.0→-680.6 | 648.5→967.4 (+318.9) | 1327.0→1331.3 | 1011.8→700.6 | False→False |
| `e08_two_q_contig` | 1/1 | 0/0 | +181.8→+437.4 | 671.8→968.8 (+297.0) | 582.3→583.2 | 75.2→0.0 | False→**True** |
| `e09_two_q_pause400` | 3/2 | 0/0 | -148.9→+106.9 | 515.0→844.9 (+329.9) | 845.9→845.1 | 168.9→0.0 | False→**True** |
| `e10_self_correct_natural` | 2/2 | 0/0 | -299.1→+478.1 | 801.1→1671.9 (+870.8) | 588.1→476.6 | 319.1→0.0 | False→**True** |
| `e12_homophones` | 4/3 | 4/3 | -1410.9→-1424.7 | 788.7→1002.8 (+214.1) | 2524.1→2529.7 | 1418.9→1431.9 | False→False |
| `e13b_punct_statement` | 1/1 | 1/1 | -1148.2→-1123.4 | 787.3→862.1 (+74.8) | 1700.3→1703.3 | 1168.2→1143.3 | False→False |
| `e14_trailing_open` | 2/1 | 2/1 | -459.1→-324.2 | 1308.7→1441.6 (+132.9) | 1590.8→1590.7 | 479.1→344.2 | False→False |

- 7 行 gate_pass 均为 6/7（`e09` 均因文本端点切轮失败）；replay strict **0/7→3/7**（仅 `e08`、`e09`、`e10`；`e09` 仍 gate fail）。
- TTFA 代价：Δ min +74.8 / 中位 +297.0 / 均值 +319.8 / max +870.8 ms。`e10` 的 clause0 `好的，` 仅 460 ms < 500 ms 阈值，缓冲一直等到 clause1 首包（1671.9 ms）才连同 flush，导致 +870.8 ms 最大代价；`e14` 同为 460 ms 但 clause1 更早到达，Δ +132.9 ms。
- **retry 行（`e07_rapid_4`、`e12`、`e13b`、`e14`）完全未修复**：最大缺口约 1425–1445 ms（e12）；用 prebuffer 硬覆盖需 >1.4 s 预缓冲与同量级 TTFA 增加，不可接受。
- **结论**：`EDGE_TTS_PREBUFFER_MS` 实现保留但默认 0/OFF；它只对无 retry 的 clause 内启动/clause 启动缺口（e08/e10）有界有效，且对短首 clause 代价可能很大；不能替代 TTS retry 侧收敛（独立范围），也不改变原始 soak strict 14/36 的结论（未做全量 soak 复跑）。

## A.5 e11 35.81 s 输出分块回读（原 HTTP 400）

- **根因**：`edge_E/e11_code_switch.pcm` 与 `soak_t30_e11_code_switch.pcm` 均 35.81 s（24 kHz s16le，1,718,880 B），超过 Qwen3-ASR 单请求约 30 s 限制，原始 `audio_analysis` 报 HTTP 400。
- **分块方法**：在目标 18 s 附近 ±2.5 s 内搜索最安静 100 ms 窗口切分，重采样到 16 kHz，分别 POST 隔离 ASR `/transcribe_pcm?sample_rate=16000&format=s16le`。两个输出均切成 2 块：`0.000–19.850 s`（19.85 s）与 `19.850–35.810 s`（15.96 s）。
- **结果**：4 次请求均 HTTP 200、无 error（chunk0 http_ms 1294.7/1257.0；chunk1 http_ms 939.1/936.0）；两份输出回读文本完全一致，覆盖完整 35.81 s。
- **CER 口径警示**：对 `llm_text` 原始 CER 均为 **0.7943**（`exact_norm=false`；归一化后 ref 175 字、hyp 207 字、编辑距离 139）。主要差异不是 ASR 服务失败，而是 TTS 将数字/公式口语化（`1024`→`一千零二十四`、`2.4`→`二点四`、`×`/`/`/`≈` 等被读出），且源 `llm_text` 本身含替换字符 `U+FFFD`（`10�`）导致参考文本损坏（回读中对应片段为`九点三一乘以十`、`太番`）。因此 chunked readback 证明长输出可在 30 s 限制下正常回读，但 raw CER 0.7943 不可作为该公式类回答的质量分数；不做 MOS 声明。

## A.6 明确失败门禁与残余风险

1. **默认行为未改**：`EDGE_NOISE_GUARD=0`、`EDGE_TTS_PREBUFFER_MS=0`、`VAD_TEXT_QUESTION_FRAMES=12`；默认 E/G 下 e02、e09 仍失败（边界 26/28 gate pass 不变），需显式开启上述 env 才分别修复。
2. **Soak replay strict 仍为 14/36**：未做 36 轮全量复跑；12/22 retry 相关失败未修复；focused prebuffer 7 行仅 3/7 replay pass（`e09` gate 仍失败），且 TTFA 代价大（中位 +297.0 ms、max +870.8 ms），不可默认开启；`e10` 暴露短首 clause 跨越阈值等待的结构问题。retry 缺口需 TTS retry 优化（由 `nx-robustness-tts` 范围处理，本目录未改）。
3. **q30 权衡**：`VAD_TEXT_QUESTION_FRAMES=30` 使末语音→ASR final 延后至 ~460–492 ms（Δ +128..+228 ms）；虽有 spec 预合成把首 PCM TTFA Δ 压到 -44.5..+120.3 ms，但无预合成/非 spec 场景需承担完整端点延迟，故仅作为 opt-in。
4. **噪声守卫启发式**：`flatness≥0.25 && zcr≥0.20`（活动帧 RMS≥-50 dBFS、≥3 帧）可能拒绝本身呈宽带噪声特征的合成/强退化输入；仅对 28 个既有 WAV 验证无误伤。
5. **e11 回读**：HTTP 200 有效，但 raw CER 0.7943 受口语化与源文本 `U+FFFD` 影响，不能当作可用的文本保真度数值；无 MOS。
6. **复跑规模**：本次为 focused 复验（17/10/7/7 条），不是全量 28+22 协议+36 轮 soak 重跑；未新增音频 WAV，无听感/MOS 结论；不宣称 SOTA/整体 PASS。

## A.7 产物、脚本与最终清理证据

- 新增/更新产物：`docs/patches/nx-robustness-edge/gateway_edge_followup.patch`；`docs/patches/nx-robustness-edge/scripts/` 新增 `followup_matrix.py`、`chunked_readback.py`、`followup_driver.py`、`followup_cleanup.py`、`analyze_followup.py`、`update_manifest.py`；`docs/patches/nx-robustness-edge/README.md` 追加 follow-up 环境变量与权衡；`docs/assets/edge_protocol_manifest.json` 新增 `followup_20261218` 与脚本 SHA256（保留原有字段）；本附录。原 5 个 WAV 音频未改动。
- 阶段清理（driver 对每次栈运行结束后按自有 run_dir PID 文件 stop_stack）：四阶段 `stop_rc=0`，`pids_alive_after` 四进程均 false，`isolated_ports_free.ok=true`（18400–18404，耗时约 58–60 s），`active_run_marker_created=false`。

- **最终清理与验证**（`followup_cleanup.py --delete`，于 `nx_locked.sh` 内执行；`CLEANUP_JSON` 保存于本地 `cleanup_evidence.json` 并嵌入 manifest `followup_20261218.final_cleanup_evidence`）：
  - 时间戳（UTC）：`2026-12-18T06:53:52Z`。
  - 自有栈 PID 文件扫描（删除前）：`stack_pids={}`；`n_stack_pids_alive=0`；`stack_pids_alive={}`。
  - 自有目录内 `active_run` 标记：`[]`；harness/tmp 深度 2 只读扫描：`[]`。
  - 残留进程匹配（`edge_20261218b|nx_edge2_20261218`，排除脚本自身）：`[]`。
  - 隔离端口 18400–18409 bindable：`{"18400": true, "18401": true, "18402": true, "18403": true, "18404": true, "18405": true, "18406": true, "18407": true, "18408": true, "18409": true}`；`isolated_ports_all_free=True`；删除后 `isolated_ports_all_free_after_delete=True`。
  - 生产端口 8100–8104 只读快照（`ss -ltnp`）：`[]`（全程未触碰生产）。
  - 远端自有目录删除：`removed_dirs=["/home/wwxq/apxopt/results/nx_system/final_v2/edge_20261218b", "/tmp/nx_edge2_20261218"]`；删除后存在性：`{"/home/wwxq/apxopt/results/nx_system/final_v2/edge_20261218b": false, "/tmp/nx_edge2_20261218": false}`。
  - 同一锁定命令中已 `rm -f` 删除自有暂存文件 `/tmp/followup_cleanup_20261218b.py`、`/tmp/nx_edge2_stage.tgz`、`/tmp/nx_edge2_stage2.tgz`；工作区原始交付物与历史只读资料未修改。
