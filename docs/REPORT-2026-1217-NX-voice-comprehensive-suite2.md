# NX 语音管线全面测试报告（suite2：25 条输入 / 文本端点 / 欠载 / 内存 / TTS 标点修复）

> Orin NX 16GB，2026-12-17，全部数字为 NX 实测。主套件 `20261217T114313Z_suite2`（A/B/E × 25 wav × 1 轮 warm，共 81 行 metrics，0 errors）；无显式 EOS 端点复验 `20261217T114313Z_suite2_ep`（A/B/E × 12 wav，42 行，0 errors）；TTS 标点修复焦点 greedy 复验 `20261217T122907Z_ttsfix`（A/D/E × n07+p04，0 errors）。默认采样为 temp 0.7 随机，ttsfix 为 greedy。所有补丁默认 OFF，仅 env 开启，未重编模型/库，未碰生产 8100–8104。

## 1. 结论（先看数字）

### 1.1 主套件（25 条输入，default sampling，warm 行）

| 变体 | ASR 逐字 exact | CER 均值/最大 | 误切 wav（multi-final / barge） | strict `clause_audio_mismatch` | 干净 16 条 TTFA 均值/p50/p90 ms | `total_underrun` 均值/p50/最大 ms | `max_gap` 均值/最大 ms |
|---|---:|---:|---:|---:|---|---:|---:|
| A 基线 | 16/25 | 0.2077 / 0.9375 | 9/25（9 / 9） | 3 行（150/80/80 ms） | 740.8 / 711.0 / 876.1 | 2717.2 / 1101.8 / 26453.3 | 1697.1 / 7341.6 |
| B 优化（投机轮+LLM 暂停+短句切分+TTS 2/3 流式） | 16/25 | 0.2077 / 0.9375 | 9/25（9 / 9） | 4 行（70/140/400/160 ms） | 626.8 / 636.1 / 814.9 | 1057.8 / 242.7 / 6805.3 | 1269.5 / 4281.1 |
| E = B + 文本感知端点 `VAD_TEXT_ENDPOINT=1` | **25/25** | **0.0000 / 0.0000** | **0/25（0 / 0）** | **0 行** | 637.2 / 643.9 / 794.1 | **491.4 / 175.9 / 4824.7** | **930.6 / 3800.9** |

- **E 把 A/B 的 9 个误切全部修掉**：`q_f09, w_10s, w_30s, n04_q_pause350, n05_s_pause600, n06_open_pause1000, n07_open_trailing, p01_qf09_pause660, p04_long_pause600`。A/B 这 9 条 multi-final=2–3、barge=1–2，A/B exact 只有 16/25；E 25/25 逐字一致、CER=0、无多 final、无 barge。
- **A/B 的负 TTFA 是误切污染，不是“更快”**：A 最小 -3614.3 ms、B 最小 -3768.7 ms；因前一段回复在整条 wav 尚未播完时就开始播。上表 TTFA 只用 A/B/E 都未误切的干净 16 条；全 25 行 E 的 `client_ttfa_ms` 为均值 757.2 / p50 674.6 / p90 928.5 / max 2257.9 ms（max 是 30 s 长 ASR 的 `w_30s`）。
- **E 触发与端点**：主套件默认 probe（尾静音 500 ms + 显式 EOS）下 E 为 8 次 `text_question(sil=12..26)`（192–416 ms 静音，TTFA 均值 562.7 / p50 590.6 / min 392.2 / max 678.2 ms）+ 17 次 `explicit_eos`（TTFA p50 758.5 / max 2257.9 ms）。真正“不靠 EOS”的阈值验证见 §4：12 条 no-EOS 输入 E 全部正确，触发为 question 3 / neutral 6 / request 2 / open 1，0 误切。
- **TTS 标点 bug（新发现并修复）**：`TTS_TEXT_SAFE=1` 对已有句末标点的分句无条件再追加 `。`，产生 `。。`、`？。`、`！。`、`，。`；Qwen3-TTS 在这些文本上常无语音起始或长静音尾，触发 4–5 次候选重试，直接造成长欠载。主套件 warm 网关日志重试行数 A 16 / B 20 / E 23（无起始 A 11/B 13/E 14，长静音尾 A 5/B 7/E 9）。新补丁 `gateway_tts_punct.patch`（env `TTS_PUNCT_DEDUP=1`，默认 OFF）清洗尾部软标点、合并重复/混合句终标点、用清洗后 core 生成不重复候选。NX greedy 焦点复验（A/D/E × n07+p04，D=旧端点补丁无 `TTS_PUNCT_DEDUP`，E=端点补丁+`TTS_PUNCT_DEDUP=1`）：D/E ASR 逐字 2/2、strict 0 失败且二者 ASR/LLM 文本 SHA 完全相同；网关门控 warm 日志重试 D 9 行 → **E 2 行（-78%）**，`n07_open_trailing` 重试 D 多次 → **E 0 次**；`total_underrun` 均值 D 2736.7 → **E 490.2 ms（-82.1%）**（n07 2422.4→146.3，p04 3051.0→834.2），`max_gap_ms` 均值 D 3303.0 → **E 1007.2 ms（-69.5%）**（n07 2597.5→311.9，p04 4008.5→1702.5）；`n07` 子句 1 TTS 3209.4→870.9 ms。E 在 p04 仍有 2 次重试（一处无起始、一处长尾静音，约 1.5–4.2 s 分句），非零但显著收敛。
- **门禁诚实结果（不是全绿）**：
  - 主套件 `overall_pass=false`：① `probe_health=false` 来自 A/B strict `clause_audio_mismatch`（是误切打断回复的后果；E strict 0 失败）；② 内存门禁因 **swap 增长 1280 kB > 1024 kB** 失败，虽然 `MemAvailable` 最低 **2141.9 MiB ≥ 2048 MiB**（余量 93.9 MiB），且无进程 RSS 泄漏（steady→final：gateway 129.3→118.8、asr 2862→2861、tts 5156→5081、llm 3733→3729 MiB）；③ 严格 replay 门禁三个变体全失败（要求 `min_arrival_margin≥0`），包括基线 A（A 最差 -4320.9、B -2248.9、E -3288.1 ms；总 gap A 67931 / B 26434.7 / E 12265.2 ms）；④ `strong_terminal_no_regression` 为 NOT_EVALUABLE（harness 认旧触发名 `strong_terminal`，实际名为 `text_question(...)`）。时钟门禁 pass（合并中位 1173 MHz，min 306 MHz）。
  - 无 EOS 复验（ep）内存/时钟均 pass（MemAvailable 最低 2496.8 MiB，swap 增长 0 kB），E strict 0 失败；ep 仍因严格 replay 门禁（E min margin -3214.3 ms，总 gap 8963.9 ms，但显著低于 A 47626.4 / B 24048.8 ms）等 `overall_pass=false`。
  - 默认采样（temp 0.7）下跨变体 ASR/LLM/PCM 相等性仅为 advisory：E 与 A 的差异来自随机性与端点/false-cut 变化，不作为正确性 gate。

### 1.2 关键残余风险

- **停顿阈值余量偏小**：实测 neutral/request 阈值 768 ms（48 帧），通过的最大内部停顿为 672 ms（`p01` 余量 108 ms、`p04` 624 ms 余量 144 ms、`n05` 592 ms 余量 176 ms）；若普通陈述中段停顿 >768 ms 且临时 ASR 文本未命中 open 规则，仍可能误切。open 1280 ms（80 帧）实测通过 `n06` 1104 ms（余量 176 ms）。question 192 ms（12 帧）对带停顿问句依赖“前缀判 open”才幸存。
- **`w_30s` 没真正打到 `max_speech_len`**：30.0 s wav 的 VAD 有声帧 1735 < `max_speech_frames` 1750（约 28 s 有声），E 仍逐字正确（ASR 1.894 s，触发 `explicit_eos`，回复 `'大。'` 310 ms），但真正的 30 s 有声上限路径未被覆盖；且 `max_speech_frames` 计的是有声帧，不是缓冲总时长，长静音/多段场景仍有边界风险。
- **TTS 重试重复已播前缀**：旧报告已记录的“检测到尾部静音前已流出的前缀在重试时重复”根因仍在（本次仅修标点；标点修复可大幅减少触发，但不能从协议上消除重复）。
- **测试覆盖边界**：25 条仍为单轮、无明显背景噪声/回声、无播放中真实用户打断（barge 均为停顿被误判为语音的误切事件）、无人工 MOS/听感、默认采样随机；Feishu 参考报告为不同模型栈，不能直接比绝对数字。
- **新 TTS 补丁验证范围**：仅 NX greedy 2 条 wav 焦点试验（n07+p04）验证标点清洗与重试减少；未重跑完整 25 条 × 默认采样，默认 OFF。

## 2. Feishu 参考报告与可比性

- 参考文档：[Jetson 本地语音助手 v1.3 全链路测试报告](https://infinigence.feishu.cn/docx/VOwKdn4l1oPm4HxAfFwc7z6Nnod)
- 该文档主测 Orin Nano Super 8GB：SenseVoiceSmall（ONNX INT8 CPU）+ Silero VAD v5、Qwen3.5-2B Q4_K_M（llama.cpp）、Fun-CosyVoice3-0.5B；另有 Orin NX 16GB 补充（12-09）：首段语音平均 **1.62 s**、最慢 **1.93 s**，12 轮无停顿，对话期间可用内存约 **4.1 GB**。
- **不可直接比**：模型完全不同（本处 Qwen3-ASR-0.6B + MiniCPM5-2B-int8 + Qwen3-TTS-1.7B-int8，TensorRT/自研引擎 vs ONNX/llama.cpp/PyTorch），TTFA/端点定义、回复长度与测试轮次也不同。该报告也没有本报告的逐句 ASR 文本/CER、停顿误切、端点触发分级、30 s 边界、replay 欠载等细项；本套件在输入覆盖与错误拆解上更细。

## 3. 测试集构成（25 条）

完整清单与参考文本见 `docs/assets/suite2_manifest.json`。来源：
- **7 条 ab6 合成**（`w00_weather` … `w06_long_input`）：短问天气/身份/知识、请求列表/故事/解释/长输入。
- **9 条 NX 遗留 ASR wav**（复用 `/home/wwxq/apxopt/nx_harness/data/asr/wavs/`）：`q_e08, q_f02, q_f09, q_y03, w_10s, w_1s, w_1s_boundary, w_2s, w_30s`；`w_5s_ref.wav` 与 `q_f09.wav` md5 相同已跳过。
- **9 条新合成/派生**：TINGTING TTS 合成 7 条（`n01_short_statement, n02_short_command, n03_math_question, n04_q_pause350(实测336 ms), n05_s_pause600(592 ms), n06_open_pause1000(1104 ms), n07_open_trailing`）；插入静音派生 2 条（`p01_qf09_pause660(672 ms), p04_long_pause600(624 ms)`）。
- 期望端点类别：neutral 9、question 7、request 6、open 2、question/open_prefix 1。覆盖短陈述/短命令/数学题、内部停顿 336/592/624/660/672/1104 ms、句尾未完成“但是”、多停顿长句、1 s / 1.04 s / 2 s / 10 s / 30 s 边界。

## 4. 无 EOS 端点复验（`suite2_ep`）

设置：`PROBE_TRAILING_SILENCE_MS=1500`、`PROBE_NO_EXPLICIT_EOS=1`；12 条 wav（`w00_weather, n01..n07, q_f09, p01, w_10s, p04`）；A/B/E 各 12 warm 行，0 errors。

| 变体 | exact | CER 均值/最大 | 误切（multi/barge） | strict 失败行 | TTFA 均值/p50/最大 ms | underrun 均值/p50/最大 ms | 实际触发 |
|---|---:|---:|---:|---:|---:|---:|---|
| A | 4/12 | 0.4066 / 0.9375 | 8/12（8/8） | 3（150/80/80 ms） | -175.7 / 524.2 / 1438.3（负值污染） | 3968.9 / 966.7 / 26662.3 | `vad_hangover` 12 |
| B | 4/12 | 0.4066 / 0.9375 | 8/12（8/8） | 4（70/140/400/160 ms） | -539.7 / 467.2 / 839.3（负值污染） | 2005.3 / 845.0 / 6763.2 | `vad_hangover` 12 |
| E | **12/12** | **0.0000 / 0.0000** | **0/12（0/0）** | **0** | 824.9 / 788.0 / 1308.2 | **748.2 / 369.4 / 4149.2** | question 3 / neutral 6 / request 2 / open 1 |

E 逐条实际触发（无 EOS，仅靠文本阈值/尾静音）：
- `w00_weather` `text_question(sil=14)` → TTFA 418.0 ms；`n03_math_question` `text_question(sil=24)` → 647.1 ms；`n04_q_pause350` `text_question(sil=25)` → 638.0 ms（说明数学/长问句会等 provisional ASR，sil 24/25 ≈ 384–400 ms，而非 12 帧即切；w00 短问 sil14 = 224 ms）。
- `n01_short_statement` `text_neutral(sil=48)` 787.5 ms；`n05_s_pause600` `text_neutral(sil=48)` 788.9 ms；`n06_open_pause1000` `text_neutral(sil=48)` 787.6 ms（1104 ms 内部停顿幸存，未被 768 ms 阈值切掉）；`q_f09` 943.8；`p01_qf09_pause660` 886.9；`w_10s` `text_neutral(sil=55)` 1116.7。
- `n02_short_command` `text_request(sil=48)` 787.6；`p04_long_pause600` `text_request(sil=48)` 788.5。
- `n07_open_trailing` `text_open(sil=80)` 1308.2（未完成尾句等到 1280 ms 才切，完整 ASR 逐字）。
- E 12/12 行均 `spec_attempted/adopt=1`（无 discard）；A/B 各 8 条被停顿误切。ep 网关 warm 日志 TTS 重试行数 A 15 / B 12 / E 15（E 的 n07/p04 等仍有标点重试，正是 §6 修复目标）。

## 5. 主套件逐条结果（25 条，warm）

说明：A/B 的“误切”指 `asr_final_count>1` 或 `barge_in_count>0`；A/B 的 `asr_text` 为误切后最后一段文本；E 全部单 final、single barge=0。E 的 `explicit_eos` 行是主 probe 默认 500 ms 尾静音+显式 EOS 的表现（非 E 文本阈值的完整代表；实际文本阈值见 §4）。

| wav | 类别 / 期望端点 | 参考文本（节选） | A 最终/误切 | B 最终/误切 | E 最终/误切 | E 触发 | E TTFA ms |
|---|---|---|---|---|---|---|---:|
| w00_weather.wav | question_short / question | 今天天气怎么样？ | ✓ | ✓ | ✓ | text_question(sil=14) | 417.8 |
| w01_greet.wav | question_identity / question | 你好，你是谁？ | ✓ | ✓ | ✓ | text_question(sil=16) | 649.2 |
| w02_sky.wav | question_knowledge / question | 为什么天空是蓝色的？ | ✓ | ✓ | ✓ | text_question(sil=18) | 560.5 |
| w03_fruits.wav | request_list / request | 请推荐三种适合冬天吃的水果。 | ✓ | ✓ | ✓ | explicit_eos | 642.1 |
| w04_story.wav | request_story / request | 请用三句话讲一个关于小猫的故事。 | ✓ | ✓ | ✓ | explicit_eos | 681.5 |
| w05_cpu_gpu.wav | request_explain / request | 请介绍一下CPU和GPU的区别。 | ✓ | ✓ | ✓ | explicit_eos | 645.7 |
| w06_long_input.wav | request_long / request | 请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要… | ✓ | ✓ | ✓ | explicit_eos | 758.5 |
| q_e08.wav | declarative_long / neutral | 这些不是富人的邻居，平均每年的收入超过自己全部家当的百分… | ✓ | ✓ | ✓ | explicit_eos | 796.9 |
| q_f02.wav | declarative_long / neutral | 其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程… | ✓ | ✓ | ✓ | explicit_eos | 877.6 |
| q_f09.wav | declarative_pause368 / neutral | 这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上… | ✗+误切（'年迈的父亲…'） | ✗+误切（'年迈的父亲…'） | ✓ | explicit_eos | 941.3 |
| q_y03.wav | declarative_casual / neutral | 我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没… | ✓ | ✓ | ✓ | explicit_eos | 791.3 |
| w_10s.wav | declarative_multi_pause / neutral | 这个人年收入八万四千美元，两套房子摆在他面前：一套三十一… | ✗+误切（'或者小。'） | ✗+误切（'或者小。'） | ✓ | explicit_eos | 1113.9 |
| w_1s.wav | question_boundary_1s / question | 今天天气怎么样？ | ✓ | ✓ | ✓ | text_question(sil=15) | 539.4 |
| w_1s_boundary.wav | question_boundary_1p04s / question | 今天天气怎么样？ | ✓ | ✓ | ✓ | text_question(sil=12) | 392.2 |
| w_2s.wav | question_repeat2 / question | 今天天气怎么样？今天天气怎么样？ | ✓ | ✓ | ✓ | text_question(sil=19) | 620.7 |
| w_30s.wav | edge_30s_max_speech / neutral | 这个人年收入八万四千美元，…（30 s） | ✗+误切（'不是富人的邻居…'） | ✗+误切（'不是富人的邻居…'） | ✓ | explicit_eos | 2257.9 |
| n01_short_statement.wav | declarative_short / neutral | 北京是中国的首都。 | ✓ | ✓ | ✓ | explicit_eos | 525.8 |
| n02_short_command.wav | request_short_command / request | 请把客厅的灯打开。 | ✓ | ✓ | ✓ | explicit_eos | 617.3 |
| n03_math_question.wav | question_math / question | 请计算一百二十三加四百五十六等于多少？ | ✓ | ✓ | ✓ | text_question(sil=26) | 678.2 |
| n04_q_pause350.wav | question_pause336 / question/open_prefix | 如果明天天气好的话，我们去公园散步，好不好？ | ✗+误切（'好不好？'） | ✗+误切（'好不好？'） | ✓ | text_question(sil=25) | 643.8 |
| n05_s_pause600.wav | declarative_pause592 / neutral | 我今天早上去了趟超市，买了很多水果和蔬菜。 | ✗+误切（'买了很多水果和蔬菜。'） | ✗+误切（'买了很多水果和蔬菜。'） | ✓ | explicit_eos | 674.0 |
| n06_open_pause1000.wav | open_pause1104 / open | 因为明天可能会下雨，所以我们决定把野餐改到下周末。 | ✗+误切（'所以我们决定…'） | ✗+误切（'所以我们决定…'） | ✓ | explicit_eos | 736.8 |
| n07_open_trailing.wav | open_trailing_incomplete / open | 我本来想今天去爬山，但是 | ✗+误切（'但是。'） | ✗+误切（'但是。'） | ✓ | explicit_eos | 674.6 |
| p01_qf09_pause660.wav | declarative_pause672 / neutral | 这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上… | ✗+误切（'年迈的父亲…'） | ✗+误切（'年迈的父亲…'） | ✓ | explicit_eos | 909.2 |
| p04_long_pause600.wav | request_pause624 / request | 请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要… | ✗+误切（'包括需要的材料和步骤。'） | ✗+误切（'包括需要的材料和步骤。'） | ✓ | explicit_eos | 783.6 |

其他主套件细节：
- strict `clause_audio_mismatch`：A 3 行 150/80/80 ms，B 4 行 70/140/400/160 ms，E 0 行；A/B 这些行正是被打断回复造成的流出/音频不一致，不是 E 的 TTS 问题。
- 欠载/缺口 E 全 25 行：`total_underrun_ms` 均值 491.4 / p50 175.9 / p90 1032.6 / max 4824.7；`max_gap_ms` 均值 930.6 / p50 632.1 / p90 1805.2 / max 3800.9。最大两条为 `n07_open_trailing`（4824.7 / 3800.9，由 `。。`/`？。` 重试引起）与 `q_f09`/`p01`（约 1.2 s 欠载，长回复首句慢）。
- replay 指标（runner 口径）：A `items_with_gaps=25, total gaps 67931.0 ms, max 5727.6, min_margin -4320.9`；B `22, 26434.7 ms, max 4043.2, -2248.9`；E `21, 12265.2 ms, max 3308.1, -3288.1`（单位 ms；严格门禁要求 min margin≥0，三者均 fail，包括基线 A）。
- 投机/采纳：摘要 gateway JSONL 口径 B 3/3、E 2/2（`adopt_rate=1.0`，无 discard，waste 空）；probe warm 行里 E 有 17 行带 `spec_attempted=1/spec_adopt=1`（其余 8 行为长句未记录该字段），无 discard。
- 资源：主套件 MemAvailable 最低 2141.9 MiB（gate 2048，余量 93.9）；swap 增长 1280 kB（tol 1024）→ 内存 gate fail；无 RSS 泄漏（见 §1.1）。ep 内存 pass（最低 2496.8 MiB，swap 0）。时钟 gate pass（主 20537 样本中位 1173 MHz、min 306；ep 9399 样本中位 1173 MHz）。
- `w_30s`：E ASR 逐字对齐、CER 0，TTS 仅 `'大。'` 310 ms PCM；ASR 1.894 s，触发 explicit_eos；VAD 有声 1735 帧 <1750，所以 `max_speech_len` 路径未触发（见残余风险）。

## 6. 发现的问题与修复

### 6.1 文本感知端点 `gateway_text_endpoint.patch`（已存在，suite2 验证）
- env：`VAD_TEXT_ENDPOINT=1`（默认 OFF），配合 `VAD_SPEC_ASR_FRAMES=2`、`VAD_TEXT_QUESTION_FRAMES=12`、`VAD_TEXT_REQUEST_FRAMES=48`、`VAD_TEXT_NEUTRAL_FRAMES=48`、`VAD_TEXT_OPEN_FRAMES=80`、`VAD_TEXT_ASR_TIMEOUT_FRAMES=90`；在虚假/临时 ASR 返回后分类为 question/request/neutral/open，等待对应静音帧数；ASR 未就绪则等待到有界上限，不按固定 12 帧 hangover 直接切。
- 主套件证明：A/B 的 9 个停顿误切全部消除；E 25/25 exact、CER 0、0 multi-final、0 barge、0 strict mismatch。ep 无 EOS 证明真实阈值生效（question 3 / neutral 6 / request 2 / open 1，0 误切）。
- 默认 OFF：A/B 行为完全保留（AB 三次 a915? no—本套件 A 16/25、B 16/25 同旧行为；env gate 不改变 `VAD_TEXT_ENDPOINT!=1` 路径）。

### 6.2 新发现：TTS 标点重复导致静音重试 `gateway_tts_punct.patch`
- 根因：`TTS_TEXT_SAFE=1` 的 `_tts_terminal_safe` 无条件 `text + suffix`（suffix 默认 `。`），当分句本身已以 `。！？` 或 `，` 结尾时生成 `。。`、`？。`、`！。`、`，。`；`_tts_clause_candidates` 的候选也在这些脏文本上追加，导致 Qwen3-TTS 多次无语音起始/长尾静音重试。
- 直接证据（主套件 E 网关门）：`n07_open_trailing` 的 `clause=3 attempt=1/4 text='比如散步或者室内运动。。' (no speech onset)`，`clause=4` 连续重试 `'你觉得怎么样？。'`、`'你觉得怎么样？！'`、`'你觉得怎么样？，。'`；该条 TTS 分句累计 3.39 s / 4.12 s，`max_gap=3800.9 ms`、`total_underrun=4824.7 ms`。全主套件 warm 日志重试行 A 16 / B 20 / E 23（其中 no onset 11/13/14，长静音尾 5/7/9）；ep warm 日志 A 15 / B 12 / E 15。
- 修复：`TTS_PUNCT_DEDUP=1`（默认 OFF）。`_tts_punct_clean` 去尾部软标点 `[，,、；;：:\s]+$`，把句终标点后的重复/混合标点折叠为第一个；`_tts_terminal_safe` 已带句终标点时不重复追加；`_tts_clause_candidates` 用清洗后的 core 生成单标点候选（如 `你觉得怎么样？` 候选 `你觉得怎么样？/！/。` 等）。AST 单测覆盖 `'你觉得怎么样？。' -> '你觉得怎么样？'`、`'比如散步或者室内运动。。' -> '比如散步或者室内运动。'`、`'并保持简单易操作。。' -> '并保持简单易操作。'`、`'可以考虑其他活动，' -> '可以考虑其他活动。'`、`'材料：' -> '材料。'`、`'123，' -> '123。'`；`TTS_PUNCT_DEDUP` OFF 时保持旧输出（`'你觉得怎么样？。。'`）。
- 焦点 NX greedy 验证（`20261217T122907Z_ttsfix`，2 条 wav n07+p04；bundle 的 `patches/gateway_text_endpoint.patch` = 原 text_endpoint + 新 punct 串联，SHA256 `cdee2975e020af0379a3fe03122f4b23841603b999d59750d3d0fe0da5b6ddd9`；变体 A=base，D=`text_endpoint` 不含 `TTS_PUNCT_DEDUP`，E=`text_endpoint` + `TTS_PUNCT_DEDUP=1`；均 TTS 2/3 流式、greedy、warm 各 2 行 = n07+p04）：
  - 正确性：A 2/2 误切（n07 内部停顿切为 `但是。`、p04 切为 `包括需要的材料和步骤。`，CER 均值 0.7576，strict 1 行 70 ms）；**D 与 E 均 2/2 逐字 exact、CER 0、无误切、strict 0 失败**。D/E 的 `asr_text` 与 `llm_text` SHA 完全相同（同 prompt 对比有效），PCM 因标点清洗不同属预期（n07 PCM 1750→1660 ms，p04 35780→36080 ms）。
  - 重试与欠载（D→E）：warm 网关日志 `[gw-tts] retry` **9 → 2 行**（`n07` 的 `'那我们改天再约吧。。'`/`。！` 重试消失；E 仅 p04 残留 2 行：`'并保持规律。以下是一些简单又健康的早餐建议。'` no speech onset、`'首先。'` speech then >600ms silence）；`n07` 子句 1 TTS 时长 **3209.4 → 870.9 ms**；`total_underrun_ms` 均值 **2736.7 → 490.2 ms（-82.1%）**（n07 2422.4→146.3、p04 3051.0→834.2）；`max_gap_ms` 均值 **3303.0 → 1007.2 ms（-69.5%）**（n07 2597.5→311.9、p04 4008.5→1702.5）；replay 总 gap（2 行合计）**5471.4 → 979.0 ms（-82.1%）**，最差 arrival margin D -2941.4 → E -732.0 ms。
  - 门禁：memory pass（MemAvailable 最低 2663.8 MiB，swap 增长 0）、clock pass（中位 1173 MHz）；probe strict A 失败 1 行、D/E pass；replay 严格门禁 D/E 仍 fail（E 最差 -732.0 ms）；greedy exactness 硬门禁 fail 是 A 对 D/E 的预期差异（A 误切致 ASR/LLM 文本不同 + E 标点清洗改 PCM），D/E 二者 ASR/LLM 一致；非 E 回归。
- 补丁已放 `docs/patches/nx-voice-endpoint/gateway_tts_punct.patch`（2588 B，SHA256 `33c26e807fec309d6d99e4e310ab65c8a29da2a0b5ed61f0192cd0149a1e4cf5`）；`gateway_text_endpoint.patch` SHA256 `ffced477d3cb53fc1468686851557a468b63d908234f67355da43494fb65d533` 未改。默认 OFF，不改模型/库。

## 7. 覆盖缺口与后续建议
1. 将 neutral/request 停顿阈值从 768 ms 提到 800–1000 ms，并补充 700–1000 ms 普通陈述停顿样本验证余量；当前余量仅 108 ms（`p01`）。
2. 增加带背景噪声/回声/真实麦克风、多轮上下文、播放中用户真实打断、TTS 失败句前缀重复检测、人工 MOS 的测试；本套件 barge 仅为停顿误判。
3. 用 >28 s 连续有声/多段 30 s 输入真正触发 `max_speech_frames`（且评估“有声帧 vs 缓冲总时长”上限策略）；当前 `w_30s` 未触发。
4. 解决 replay 严格门禁（要求 max gap ≤ 0 到达余量）需要首块预缓冲/更稳 TTS 供给；当前基线 A 也失败，E 已把总缺口降到 A 的 ~18%。
5. 若采纳 TTS 标点修复，将其与文本端点一起在完整 25 条默认采样与 greedy 套件重跑，确认听感/PCM 变化及无回归。

## 8. 数据与复现路径
- 工作区：
  - 本报告 `docs/REPORT-2026-1217-NX-voice-comprehensive-suite2.md`
  - 测试清单 `docs/assets/suite2_manifest.json`
  - 补丁 `docs/patches/nx-voice-endpoint/gateway_text_endpoint.patch`、`docs/patches/nx-voice-endpoint/gateway_tts_punct.patch`
- NX 运行目录（保留证据，已清理隔离进程与端口）：
  - 主套件 `/home/wwxq/apxopt/results/nx_system/final_v2/runs/20261217T114313Z_suite2/`（`summary.md/json`、`metrics.jsonl`、`cells/*/warm.json`、`logs/*gateway_delta.log`、`work/wavs`）
  - 无 EOS 复验 `/home/wwxq/apxopt/results/nx_system/final_v2/runs/20261217T114313Z_suite2_ep/`
  - TTS 标点焦点 `/home/wwxq/apxopt/results/nx_system/final_v2/runs/20261217T122907Z_ttsfix/`（`work/bundle/patches/` 为合并补丁，`work/patches_provenance/` 为旧端点与 punct 原补丁）
- 所有运行均在 NX 经 `/home/wwxq/apxopt/scripts/nx_locked.sh` 执行，仅用隔离端口 18400–18404；未触碰生产 8100–8104、`/home/wwxq/apxopt/nx_stack/app` 或生产进程；跑完验证所有隔离服务已停、端口释放、active marker 已移除。
