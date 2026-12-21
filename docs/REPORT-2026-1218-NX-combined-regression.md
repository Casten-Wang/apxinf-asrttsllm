# REPORT-2026-1218-NX-combined-regression — 统一鲁棒性补丁集成与合并回归

- 日期：2026-12-18（UTC 运行窗口 `08:22:45Z`–`08:43:01Z`，总墙钟 `1215.81 s ≈ 20m19s`）
- 平台：NX（Jetson Orin，aarch64），仅通过 `ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh '<cmd>'"` 执行
- 隔离端口：`18400–18409`（实际栈：gateway 18400 / asr 18401 / llm 18402 / tts 18404）；生产端口 `8100–8104`、`/home/wwxq/apxopt/nx_stack/app`、libs/models/生产进程**未触碰**
- 基线：干净 **app_E**（含 `spec_turn`, `llm_hold`, `clause_split`, `text_endpoint`, `tts_punct`, `asr_worker_raw_pcm`）
- 交付补丁：`docs/patches/nx-combined/gateway_all_robustness.patch`（SHA256 `74494ed4cb2d210ca426a96dbbf46b30a60a81429178dd407e032d38e8851eb3`，1393 行）+ `nx_system_probe_speech_metrics.patch`（SHA256 `0f996e7691a6b4ce79f461138a5e707f95b5989dc05c39cc6a2f65405a6b9896`）
- 数据清单：`docs/assets/combined_regression_manifest.json`（278 KB，含逐案例/逐轮次精简原始数值、日志计数、清理证据与脚本哈希）
- 口径声明：NX 无物理麦克风/扬声器，回声/噪声/打断/协议场景均为确定性帧/WAV 注入仿真，不是物理声学验收。本回归只读/写入本命名空间及自有临时目录，未修改其它 agent 补丁目录、历史运行或旧报告正文，未 `git push`。

## 0. 结论摘要（数字优先）

| 指标/场景 | OFF（全部门控默认 OFF） | FULL（全开；含 +389 ms 打断/丢弃 ≤448 ms 短命令/实时 underrun 回退权衡） | SAFE（去掉权衡重门控） |
|---|---:|---:|---:|
| 干净控制 `clean_w00_weather` ASR/错误 | `今天天气怎么样？` 精确 / 0 | `今天天气怎么样？` 精确 / 0 | `今天天气怎么样？` 精确 / 0 |
| clean_w00 TTFA / max_gap / max_underrun (ms) | 646.2 / 493.0 / **0.0** | 673.2 / 477.9 / **130.0** | 687.4 / 477.0 / **125.1** |
| 真实打断 `bi_true_stop_early` 停止延迟 onset (ms) | 40.3 | **429.4（+389.1）** | 41.9 |
| 真实打断 new_turn_final / follow-up ASR 精确 | True / True | True / True | True / True |
| 短附和 嗯/好啊 是否误打断（barge 次数） | 1 / 1（误切） | **0 / 0（保留旧回复）** | 1 / 1（误切） |
| 回声回放 -12 dB loopback（barge / 旧回复保留） | **3** / False | **0** / True | **0** / True（echo_suppressed=190） |
| 噪声 babble -18 dBFS（barge / onset 延迟） | 1 / 41.8 ms | **1** / 434.0 ms | **1** / 49.4 ms |
| 噪声 white -12 dBFS（barge / 旧回复保留） | 1 / False | **0** / True（min28 附带抑制） | **1** / False（噪声轮被 drop 但已切旧回复） |
| Edge 门控通过数（4 例：e01/e02/e09/e15） | 2/4 | **4/4** | 3/4 |
| `e02_noise_3s` 纯噪 | 失败（ASR 嗯，发 4100 ms 回复） | **通过 no-turn**（`edge_noise_guard=1`） | **通过 no-turn**（`edge_noise_guard=1`） |
| `e09_two_q_pause400` 两问 420 ms 停顿 | 失败 CER 0.5，2 次 ASR final，barge=1 | **通过 CER 0.0**，1 次 final，barge=0 | 失败 CER 0.5，2 次 final，barge=1 |
| e09 TTFA / ttfb_text (ms) | 680.2 / 265.3 | 838.7 (+158.5) / 504.6 (+239.3) | 781.1 (+100.9) / 304.1 (+38.8) |
| e15 单问 TTFA / ttfb_text (ms) | 740.2 / 265.7 | 677.5 / 465.4 (+199.7) | 684.3 / 271.9 |
| 协议 10 项通过 / 同连接存活 / traceback | **2/10 / 2 / 8** | **10/10 / 10 / 0** | **10/10 / 10 / 0** |
| 多轮同 WS（s1 4 轮 + s2 5 轮 = 9 轮）strict_failures | 0 | 0 | 0 |
| 多轮关键词检查（t4 小明/上海/香菜；t5 练习口语/检查作业） | 全通过 | 全通过 | 全通过 |
| 多轮 max_underrun 均值 / 最大值 (ms) | 491.71 / 1245.9 | **864.79 / 1449.1** | **866.81 / 1450.6** |
| 多轮 max_gap 均值 / 最大值 (ms) | 991.96 / 1515.5 | **1215.47 / 1835.0** | **1216.82 / 1835.4** |
| 多轮子句元数据 failed / speech_low / speech_mismatch | 0 / 0 / 无 legacy 字段 | **0 / 0 / 全部 0.0** | **0 / 0 / 全部 0.0** |
| 多轮 TTS 日志 retry / tail_cut（s1+s2） | 29 / 9（legacy 已播后重试） | **3 / 9**（retry 仅 no-speech-onset） | **3 / 9** |
| Profile 墙钟 / 栈启动 / TTS 重启 | 409.99 s / 56.91 s / 21.77 s | 363.79 s | 362.29 s |

**总判断**：合并补丁对干净 app_E 一次性 `patch -p1 --forward` + `py_compile` 通过；默认 OFF 完整保留 E 基线行为（也原样复现基线缺陷）；FULL 修复回声误打断、短附和误打断、纯噪 e02、两问 e09、协议畸形/奇数字节，但付出 min-frames 打断延迟 +~389 ms、q30 文本/首音延迟 +~160–240 ms、以及 TTS robust 带来的实时 underrun/max_gap 回退；SAFE 不含 min28/q30，因此保留了短打断响应但**未修复**短附和误切与 e09。babble 噪声三档均仍会打断。

---

## 1. 合并补丁与 Profile 定义

### 1.1 补丁集成

6 个源补丁按固定顺序应用到干净 app_E（`gateway/app.py` SHA256 `08d221f3…d955c`，`session_orchestrator.py` `b8276865…75cc6`）：

1. `nx-robustness-degraded/0001-gateway-barge-echo-guard.patch` — RC=0
2. `nx-robustness-degraded/0002-gateway-barge-min-frames.patch` — RC=0
3. `nx-robustness-degraded/0003-gateway-tts-retry-no-dup-prefix.patch` — RC=0
4. `nx-robustness-tts/gateway_tts_robustness.patch` — RC=0
5. `nx-robustness-edge/gateway_edge_robustness.patch` — RC=0
6. `nx-robustness-edge/gateway_edge_followup.patch` — 8/9 hunk 干净应用，1 个 hunk reject

**唯一冲突**：`gateway_edge_followup.patch` 的 `@@ -2659,6 +2805,8 @@`（普通回合 `_tts_stream_clause` 调用后插入 `EDGE_TTS_PREBUFFER_MS` 包装）与第 4 步 TTS 鲁棒补丁改写同一调用点为多行 `meta=` 调用冲突。解决方式：保留鲁棒多行调用，在其后插入 prebuffer 包装（`if self._edge_tts_prebuffer_ms > 0.0 and clause_idx == 0: pcm_gen = self._edge_prebuffer_pcm(pcm_gen, sr)`）。spec-turn `emit_pcm` 处 prebuffer 包装正常应用。合并后两文件 SHA256：`app.py` `ec5049d0…59e32`，`session_orchestrator.py` `356c9689…7a62`；`clause_splitter.py`/`turn_detector.py` 未改动。全新副本 `patch -p1 --forward` RC=0，`cmp` 与合并树逐字节一致，`python3 -m py_compile` 通过。Probe 补丁对原始 base probe（`930df6c6…b20f`）RC=0、`py_compile` 通过，产物 `c9ee243b…2f075`。

### 1.2 三档 Profile（显式 env）

三档均保留 base E env：`VAD_SPEC_TURN=1, VAD_SPEC_TURN_MIN_SILENCE=8, SPEC_PCM_MAX_BYTES=96000, SPEC_MAX_CLAUSES=1, VAD_SPEC_ASR_FRAMES=2, VAD_TEXT_ENDPOINT=1, LLM_STOP_DURING_TTS=1, LLM_STOP_HOLD_CLAUSE=1, CLAUSE_NEXT_MIN_CHARS=8, CLAUSE_NEXT_SOFT_MIN_CHARS=4, CLAUSE_CONT_PUNCT=1, TTS_TEXT_SAFE=1, TTS_TRIM_LEAD=1, TTS_RETRY_SILENT=1, TTS_PUNCT_DEDUP=1, GW_TRACE=1, GW_LLM_TEMPERATURE=0`；TTS 进程 env `APXINF_QWEN3TTS_STREAM_FRAMES=2, APXINF_QWEN3TTS_MAX_WINDOW=3`。

| 门控 | OFF | FULL | SAFE |
|---|---:|---:|---:|
| `TTS_ROBUST_STREAM` | 未设(0) | 1 | 1 |
| `TTS_ROBUST_GAP_CAP_MS` | 未设 | 180 | 180 |
| `TTS_ROBUST_STALL_MS` | 未设 | 1200 | 1200 |
| `TTS_RETRY_NO_DUP_PREFIX` | 未设(0) | 1 | 1 |
| `BARGE_IN_ECHO_GUARD` | 未设(0) | 1 | 1 |
| `BARGE_IN_ECHO_PLAYOUT` | 未设(默认1) | 1 | 1 |
| `VAD_BARGE_MIN_FRAMES` | 未设(0) | **28** | **0** |
| `EDGE_WS_GUARD` | 未设(0) | 1 | 1 |
| `EDGE_PCM_ALIGN` | 未设(0) | 1 | 1 |
| `EDGE_MAX_BUFFER_SECONDS` | 未设(0) | 28 | 28 |
| `EDGE_NOISE_GUARD` | 未设(0) | 1 | 1 |
| `VAD_TEXT_QUESTION_FRAMES` | base 12 | **30** | **12** |
| `EDGE_TTS_PREBUFFER_MS` | 未设(0) | 0 | 0 |

> 说明：FULL 含 e02/e09 两个可选门控（`EDGE_NOISE_GUARD=1`、`VAD_TEXT_QUESTION_FRAMES=30`）及 min-frames 28；SAFE 仅去掉权衡重的 min-frames/q30，保留 TTS robust/retry-no-dup、echo guard/playout、EDGE_WS_GUARD/PCM_ALIGN/MAX_BUFFER=28、EDGE_NOISE_GUARD=1、PREBUFFER=0。

---

## 2. 干净控制与多轮同 WS（正确性 + 子句元数据 + probe strict）

### 2.1 干净控制 `clean_w00_weather`（degraded probe）

| Profile | ASR | TTFA (ms) | ttfb_text (ms) | tts_first (ms) | max_gap (ms) | max_underrun / total (ms) | PCM audio (ms) / bytes | clauses / audio_mismatch | 日志 retry / tailcut / err |
|---|---|---:|---:|---:|---:|---:|---:|---|---|
| OFF | 今天天气怎么样？ 精确 | 646.2 | 231.6 | 304.8 | 493.0 | 0.0 / 0.0 | 7150 / 343200 | 3 / 0.0 | 0 / 0 / 0 |
| FULL | 今天天气怎么样？ 精确 | 673.2 | 424.1 | 307.4 | 477.9 | 130.0 / 252.1 | 6610 / 317280 | 3 / 0.0 | 0 / 0 / 0 |
| SAFE | 今天天气怎么样？ 精确 | 687.4 | 202.0 | 311.1 | 477.0 | 125.1 / 243.9 | 6610 / 317280 | 3 / 0.0 | 0 / 0 / 0 |

- OFF 默认无新增触发/日志错误（`extra_log_counts` 全 0；ASR 精确、LLM 回复与基线一致）；TTFA 646.2 ms 与历史 E 基线 607.3 ms / F1 retry-no-dup 646.0 ms 同量级（NX 抖动内），**功能与日志行为保持基线**，同时保留 E 基线已知缺陷见下节。
- FULL/SAFE 在 clean 控制上 TTFA 相近（+27.0 / +41.2 ms），但 TTS robust 去掉静音填充使总音频从 7150→6610 ms，并出现 ~125–130 ms 实时 underrun（OFF 0 ms）。

### 2.2 多轮同 WS（同一连接 s1 4 轮 + s2 5 轮，patched `nx_system_probe.py --strict`）

| Profile | strict_failures | 轮数 / ASR final | 关键词检查 | barge 总数 | TTFA mean/min/max (ms) | max_gap mean/max (ms) | max_underrun mean/max (ms) | total_underrun mean/max (ms) | clauses failed / speech_low | speech_mismatch / audio_mismatch | retry / tail_cut 日志 | s1 / s2 墙钟 (s) |
|---|---|---:|---|---:|---|---|---|---|---|---|---|---:|
| OFF | [] ×2 序列 | 9 / 全 1 | 全通过 | 0 | 751.89 / 628.0 / 889.7 | 991.96 / 1515.5 | 491.71 / 1245.9 | 1532.08 / 3402.4 | 0 / 0 | 无 legacy `speech_ms` / 全 0.0 | 29 / 9 | 49.66 / 94.38 |
| FULL | [] ×2 序列 | 9 / 全 1 | 全通过 | 0 | 766.42 / 644.9 / 929.8 | **1215.47 / 1835.0** | **864.79 / 1449.1** | 1604.29 / 3775.8 | **0 / 0** | **全 0.0 / 全 0.0** | **3 / 9** | 37.93 / 66.37 |
| SAFE | [] ×2 序列 | 9 / 全 1 | 全通过 | 0 | 767.23 / 628.0 / 931.7 | **1216.82 / 1835.4** | **866.81 / 1450.6** | 1607.93 / 3777.9 | **0 / 0** | **全 0.0 / 全 0.0** | **3 / 9** | 38.02 / 66.31 |

- 内容正确性：s1 4 轮与 s2 5 轮（同 WS、无 warmup）在 OFF/FULL/SAFE 均 `strict_failures=[]`、ASR 逐轮精确、LLM 文本与 ASR delta 匹配、每轮 `asr_final_count=1`、`barge_in_count=0`；s1 第 4 轮命中 `小明/上海/香菜`，s2 第 5 轮命中 `练习口语/检查作业`；FULL 在 s1 t4 与 s2 t5 均按 `text_question(sil=30)` 正常收尾；SAFE 保持 q12，实测 s1 t4 为 `text_question(sil=29)`、s2 t5 为 `text_question(sil=24)`，两者 `strict_failures=[]` 同样成立。
- 子句元数据（patched probe）：FULL/SAFE 34 个子句 `clauses_failed=0`、`clauses_speech_low=0`、`clause_speech_mismatch_ms=0.0`（9 轮全 0）、`clause_audio_mismatch_ms=0.0`；9 个 `tail_cut` 标记对应 robust 路径尾部静音截断（s1 3 + s2 6），所有 `speech_ms` 与 PCM 活动时长严格一致，未出现失败子句或重复前缀。OFF legacy 路径不输出 `speech_ms`（probe 兼容为 None），日志中 legacy `retry` 29 次（多为“speech then >600 ms silence”在已播后重试，文本出现 `！`/`，。`/`。，。` 变体）最终 tail-cut 9 次。
- 多轮真实播放器指标回退（需诚实记录）：FULL/SAFE 相比 OFF，`max_underrun` 均值 491.71 → 864.79/866.81 ms（+373 ms），最大 1245.9 → 1449.1/1450.6 ms；`max_gap` 均值 991.96 → 1215.47/1216.82 ms，最大 1515.5 → 1835.0/1835.4 ms；最差来自 s1 t1（underrun 498.2→1426.0/1427.6 ms，gap 1020.2→1606.1/1607.2 ms）与 s2 t2/t3/t4（underrun 359–751→1352–1450 ms）。根因是 robust 流式 TTS 去除了 legacy 的大段静音 padding（例如 s1 t1 总音频 6580→1920 ms），上游 burst 间隙更真实但更紧；TTS 生成总墙钟反而缩短（s1 49.66→37.93 s，s2 94.38→66.37 s）。
- TTS retry 差异：FULL/SAFE 仅 3 次 retry，日志全部为 `(no speech onset)`（尚未发射音频，无重复前缀风险）；OFF 29 次中含已播后重试，正是 `TTS_RETRY_NO_DUP_PREFIX` / robust 路径要规避的行为。

---

## 3. Barge-in / 回声 / 短附和 / 噪声（7 例 × 3 profile）

停止延迟同时列出 `stop_onset`（注入语音起点到停止，毫秒）与 `stop_trigger`（注入触发事件到停止；t_barge 基准不同）。所有 profile 均无 gateway error/traceback，follow-up ASR 均精确识别 `今天天气怎么样？`（exact=True, CER 0.0）。

| 案例 | Profile | barge 次数 | stop_onset (ms) | stop_trigger (ms) | new_turn_final | 旧回复未被打断 | follow-up TTFA (ms) | 关键日志/备注 |
|---|---|---:|---:|---:|---|---|---:|---|
| `bi_true_stop_early`（p_stop 停一下 705 ms，注入 ASR 为 听一下。 CER 0.3 三档一致） | OFF | 1 | 40.3 | 40.3 | True | False | 668.9 | 正常打断；旧输出 30240 B |
| | FULL | 1 | **429.4** | **429.4** | True | False | 700.8 | min28 延后 +389.1 ms；旧输出 35760 B |
| | SAFE | 1 | 41.9 | 42.0 | True | False | 630.7 | 与 OFF 同量级 |
| `bi_backchannel_en_mid`（嗯 245 ms） | OFF | 1 | 37.6 | 37.6 | True | False | 659.1 | 误打断 |
| | FULL | **0** | — | — | False | **True** | 718.5 | `barge_short_ignored speech_ms=272 need_frames=28`；保留旧回复 |
| | SAFE | 1 | 46.0 | 46.0 | True | False | 693.8 | min0 未抑制短附和 |
| `bi_backchannel_haode_clause1`（好啊 415 ms） | OFF | 1 | 29.1 | 69.1 | True | False | 693.5 | 误打断 |
| | FULL | **0** | — | — | False | **True** | 693.4 | 415 ms < 28×16=448 ms，`barge_short_ignored=1`；保留旧回复（545520 B） |
| | SAFE | 1 | 32.9 | 72.9 | True | False | 662.3 | min0 仍误切 |
| `bi_echo_loopback_m12db`（-12 dB 回声回放） | OFF | **3** | 100.0 | 196.7 | True | False | 730.6 | 4 段 PCM，retry=3 / tail-cut=1；反复误打断 |
| | FULL | **0** | — | — | False | **True** | 612.3 | `barge_echo_suppressed=188`；旧回复完整（450720 B）；retry=1 为 no-onset clause3 |
| | SAFE | **0** | — | — | False | **True** | 690.5 | `barge_echo_suppressed=190`；旧回复完整；retry=1 为 no-onset clause3 |
| `bi_noise_babble_m18dbfs`（-18 dBFS babble 3 s） | OFF | 1 | 41.8 | 421.8 | True | False | 629.5 | 噪声误打断 |
| | FULL | **1** | 434.0 | 814.1 | True | False | 625.7 | min28 使 onset 延后 ~392 ms，但仍打断（残余风险） |
| | SAFE | 1 | 49.4 | 429.4 | True | False | 709.2 | min0 仍误打断 |
| `bi_noise_white_m12dbfs`（-12 dBFS white 3 s） | OFF | 1 | 37.0 | 37.0 | True | False | 612.9 | 噪声误打断 |
| | FULL | **0** | — | — | False | **True** | 684.4 | 仅 272 ms 语音帧 <28，附带抑制；旧回复完整 |
| | SAFE | 1 | 42.6 | 42.6 | **False** | False | 555.7 | 误切旧回复（只发 34080 B）；噪声轮 `edge_noise_guard=1` 被 drop，但 follow-up 出现幻觉回复（今天天气晴朗…），gap 1475.9 / underrun 1130.0 / tail-cut=1 |

结论：
- **真实打断**：三档均 `barge=1`、`new_turn_final=True`、follow-up 精确；FULL 的 min-frames 28 将停止延迟从 ~40 ms 提高到 ~429 ms（+389 ms），SAFE 保持 ~42 ms。
- **回声**：`BARGE_IN_ECHO_GUARD=1` 在 FULL/SAFE 均完全消除 -12 dB 回放误打断（OFF barge=3 → 0），旧回复逐字保留、follow-up 正常；与 min-frames 叠加时 echo 帧先被 guard 抑制，不参与连续帧计数。
- **短附和**：仅 FULL（min28）抑制 嗯/好啊 并保留旧回复；SAFE 与 OFF 均误切（barge=1）。代价是任何 <448 ms 的真实短命令（如 415 ms 好啊）在助手说话期间都会被忽略，不会打断。
- **噪声**：babble 三档都会打断（FULL 只是延后 ~392 ms）；white 噪声在 FULL 被 min28 偶然抑制，在 SAFE 仍误切并引发后续异常回复；`EDGE_NOISE_GUARD` 只在端点/finalize 生效，无法阻止已经发生的 barge onset（与 README §4 说明一致）。

---

## 4. Edge 边界案例（4 例 × 3 profile）

WAV 输入来自 `docs/patches/nx-robustness-edge/edge_gen.py` 确定性生成（SHA256 与既有 `docs/assets/edge_protocol_manifest.json` 一致）：`e01_silence_3s` 3.0 s 纯静音、`e02_noise_3s` 3.0 s 纯噪、`e09_two_q_pause400` 3.58 s 两问 400 ms 停顿、`e15_base_weather_q` 1.6 s 单问控制。

| 案例 | Profile | gate_pass | ASR / CER | 关键行为 | TTFA (ms) | ttfb_text (ms) | max_gap / max_underrun (ms) | 日志计数 |
|---|---|---:|---|---|---:|---:|---|---|
| `e01_silence_3s` | OFF/FULL/SAFE | True/True/True | 空 | no_turn，无响应活动 | — | — | 0 / 0 | 无 |
| `e02_noise_3s` | OFF | **False** | `嗯。` | 误触发 `text_neutral(sil=48)`，发 4100 ms / 196800 B 回复；`unexpected_response_activity=True` | **-1916.2**（提前响应伪值） | -2202.3 | 585.7 / 316.2（replay_n_gaps=2，margin -296.2） | gw_turn_end=1, gw_asr_spec=1, edge_noise_guard=0, tts_retry=1 |
| | FULL | **True** | 空 | no_turn；`trigger=text_no_asr`；`edge_noise_guard=1`，无 ASR/无回复 | — | — | 0 / 0 | gw_turn_end=0, gw_asr_spec=0, edge_noise_guard=1 |
| | SAFE | **True** | 空 | 同 FULL | — | — | 0 / 0 | 同上 |
| `e09_two_q_pause400` | OFF | **False** | `明天天气怎么样？` CER 0.5 | 切成两回合：2 次 ASR final、barge=1、`text_question(sil=16)`；只答第二问 | 680.2 | 265.3 | 493.8 / 0.0 | gw_turn_end=2, gw_asr_spec=2, gw_ttfa=1 |
| | FULL | **True** | `今天天气怎么样？明天天气怎么样？` CER 0.0 | 单回合覆盖两问：1 次 ASR final、barge=0、`text_question(sil=30)` | **838.7 (+158.5)** | **504.6 (+239.3)** | 478.9 / 132.0 | gw_turn_end=1, gw_asr_spec=1 |
| | SAFE | **False** | `明天天气怎么样？` CER 0.5 | q12 仍切两半：2 次 final、barge=1、`sil=18` | 781.1 (+100.9) | 304.1 (+38.8) | 478.8 / 135.2 | gw_turn_end=2, gw_asr_spec=2 |
| `e15_base_weather_q` | OFF | True | `今天天气怎么样？` CER 0.0 | 单问控制 | 740.2 | 265.7 | 492.4 / 0.0 | gw_turn_end=1 |
| | FULL | True | 同上 CER 0.0 | 单问控制，q30 使 ttfb_text +199.7 ms | 677.5 | 465.4 | 477.0 / 127.7 | gw_turn_end=1 |
| | SAFE | True | 同上 CER 0.0 | 单问控制 | 684.3 | 271.9 | 476.7 / 129.9 | gw_turn_end=1 |

- `n_gate_pass`：OFF 2/4（e02、e09 失败），FULL 4/4，SAFE 3/4（e09 失败）。
- `n_replay_strict_pass`：OFF 3/4，FULL/SAFE 2/4——FULL/SAFE 的 e09/e15 因 robust TTS 去静音填充出现 1–2 个 replay gap 与 ~128–135 ms underrun（OFF e09/e15 underrun=0、replay gaps=0）；与多轮结论一致，属 TTS robust 已知权衡。
- `e02_noise_3s` 的 OFF 负 TTFA 反映端点提前响应：在 3 s 噪声尚未播完时 ASR 已触发（sil=48），属基线误触发；FULL/SAFE 通过 `EDGE_NOISE_GUARD` 在端点丢弃噪声回合（`edge_noise_guard drop ... trigger=text_no_asr`）。
- `e09` q30 收益：ASR CER 0.5→0.0、ASR final 2→1、barge 1→0；代价：ttfb_text +239.3 ms（e09）/ +199.7 ms（e15），TTFA e09 +158.5 ms（SAFE 因无 q30 亦 +100.9 ms，来自 TTS robust 首音/流式时序变化；历史 edge 报告单跑 e09 TTFA +120.3 ms，量级一致）。

---

## 5. 协议/畸形输入回归（10 项 × 3 profile）

测试内容：畸形 JSON/未知/空控制；非 dict JSON（`[]`、`"str"`、`null`、`42`、`true`）；`text_turn.text=123`；257 字节奇数长度 PCM 块；101 字节奇数前缀 + `reset` + 正常回合；新连接最终干净控制。

| Profile | n_pass / n_tests | alive_same_conn | recovery_ok | exceptions | extra 日志 | gateway traceback / ERROR 行 | 关键失败/行为 |
|---|---:|---:|---:|---:|---|---:|---|
| OFF | **2 / 10** | 2 | 9 | 1 | 协议片段外额外计数=0；协议片段内 traceback=8 / ERROR=8（`gw_traceback=8` / `gw_error_line=8`） | **8 / 8** | 5 个非 dict JSON → `AttributeError: 'list'/'str'/'NoneType'/'int'/'bool' object has no attribute 'get'` 并关闭连接；`text_turn=123` → `'int' object has no attribute 'strip'`；257B 奇数块与 101B 前缀 → `ValueError: buffer size must be a multiple of element size`（奇块客户端见 `ConnectionClosedError`）；仅畸形/未知/空控制与最终干净控制通过；新连接 9 次 recovery 回合均成功 |
| FULL | **10 / 10** | 10 | 8 | 0 | `edge_ws_guard=5` | **0 / 0** | 5 个非 dict JSON 记录 `[gw] edge_ws_guard ignored non-dict JSON: list/str/NoneType/int/bool` 并忽略；`text_turn=123` 被 guard 静默降为空串不崩；257B 奇块与 101B+reset 均正常识别 `今天天气怎么样？` 并返回回复（TTFA 535.2 / 619.6 ms，PCM 317280 B，同连接存活）；最终干净控制通过（TTFA 581.1 ms） |
| SAFE | **10 / 10** | 10 | 8 | 0 | `edge_ws_guard=5` | **0 / 0** | 同 FULL（odd chunks TTFA 532.9，odd prefix 662.8，最终控制 586.0 ms，PCM 317280 B） |

- OFF 的 8 次异常均被 uvicorn 隔离，gateway 进程存活、新连接可恢复，但原连接被关闭且日志大量 traceback；FULL/SAFE 使用 `EDGE_WS_GUARD=1`+`EDGE_PCM_ALIGN=1` 后全部 10 项在同连接存活通过、0 traceback/0 ERROR。
- `EDGE_PCM_ALIGN` 只携带单个尾部奇字节；`reset` 会清零缓存（101B 前缀 + reset 案例通过）。若客户端以奇数字节结束且不 reset 直接续发，字节配对会偏移 1 字节（既定语义，见补丁 README §4）。

---

## 6. 语义重叠与兼容性说明（含本次实测证据）

1. **`TTS_RETRY_NO_DUP_PREFIX` vs `TTS_ROBUST_STREAM`**：FULL/SAFE 同时开启时由 robust 路径主导；实测 FULL/SAFE 多轮 retry 仅 3 次且全部为 `(no speech onset)`（未发射任何 PCM），已播后一律 `tail-cut`（9 个子句标记，speech_ms/audio_ms 严格一致），未出现重复前缀；OFF（legacy）出现 29 次 retry（含已播后且文本被改写为 `！`/`，。`/`。，。`）与 9 次 tail-cut。运行收益来自 robust，0003 在仅 legacy 路径时仍作为保护。
2. **`VAD_BARGE_MIN_FRAMES` vs echo guard**：`_process_frame` 中 echo guard 先于 VAD 连续帧累计，命中即清零并返回；实测回声 -12 dB 下 FULL `barge_echo_suppressed=188` 且 barge=0，即使 min28 也不会被回声帧误凑满（SAFE 同样 barge=0、`echo_suppressed=190`）。真实打断（p_stop 705 ms）在 FULL 需 28 帧连续语音，stop onset 429.4 ms（OFF 40.3 ms，+389.1 ms）；短于 ~448 ms 的 嗯（245 ms）/好啊（415 ms）被 `barge_short_ignored` 忽略，不会打断也不会进入新回合。
3. **`EDGE_NOISE_GUARD` vs VAD**：noise guard 只在 `_finalize_user_turn`/provisional ASR 启动前生效，不阻止 speaking 期间 VAD 触发 barge。实测 SAFE（min0 + noise guard=1）在 white 噪声 -12 dBFS 下仍 barge=1 切掉旧回复（`new_turn_final=False`，噪声轮被 `edge_noise_guard=1` 丢弃），随后 follow-up 出现异常幻觉回复与 tail-cut/underrun；只有 FULL（叠加 min28）才未被 white 噪声打断。e02 纯噪无正在播放的助手回合，FULL/SAFE 均在端点直接 `text_no_asr` 丢弃，通过 no-turn。
4. **`EDGE_MAX_BUFFER_SECONDS` vs ASR 30 s 限制**：FULL/SAFE 显式设 28 s 封顶总缓冲（语音+停顿+pre-roll），`trigger="edge_max_buffer"`；本次合并回归所有 WAV ≤3.58 s（多轮最长 8 s 音频），未实际触发 28 s 上限（日志 `edge_max_buffer=0`，未列入本次验证门控），>30 s 单句语义仍不合并，详见 `REPORT-2026-1218-NX-edge-protocol-soak.md`。
5. **`VAD_TEXT_QUESTION_FRAMES=30` 权衡**：FULL 修复 e09（CER 0.5→0、ASR final 2→1、barge 1→0），但 e09 ttfb_text +239.3 ms、TTFA +158.5 ms；e15 单问 ttfb_text +199.7 ms；多轮问题轮（s1 t4 / s2 t5）仍正常收尾且 `strict_failures=[]`。SAFE 保持 12，e09 仍失败（CER 0.5），无 q30 延迟代价。
6. **`EDGE_TTS_PREBUFFER_MS` 权衡**：三档均显式 `0`，本次未验证 >0；历史 edge followup 500 ms 实测 TTFA 平均 +319.8 ms、最大 +870.8 ms，仅部分改善 underrun，默认保持 0。
7. **`EDGE_PCM_ALIGN` 细节**：只处理单尾部奇字节，`reset` 清空；见 §5 奇块/前缀案例通过；跨段奇字节不 reset 的字节配对偏移是既定边界语义。
8. **spec-turn `clause_done` 元组兼容**：TTS 补丁 robust OFF 时也发 8 元组（末项 `{}`），`emit_clause_done` 兼容 `len>=8`；OFF legacy `tts_clause` 无 `speech_ms`，probe 输出 None 且不做 speech mismatch；FULL/SAFE 全部 9 轮 34 子句 speech_ms 严格匹配 0.0 ms、`clauses_failed=0`、`clauses_speech_low=0`。
9. **`EDGE_WS_GUARD` OFF 行为**：8/10 协议项抛异常断连（8 traceback / 8 ERROR，新连接可恢复）；FULL/SAFE 10/10 同连接存活、0 traceback（非 dict 记 5 条 guard 日志，`text_turn=123` 静默降为空串，奇块对齐）。
10. **默认 OFF 基线保持**：OFF clean_w00 功能/日志正常且 `extra_log_counts` 全 0；echo barge=3、backchannel barge=1、e02 误回复、e09 切半、协议 2/10、多轮 legacy retry 29/tailcut 9 等 E 基线缺陷逐项复现，证明所有新门控默认不影响基线行为；需注意以上缺陷也正是生产启用时应打开对应门控的原因。

---

## 7. 失败门控、权衡与残余风险（诚实清单）

1. **FULL 真实打断延迟 +~389 ms**：`VAD_BARGE_MIN_FRAMES=28` 使 `bi_true_stop_early` stop onset 429.4 ms（OFF 40.3 ms / SAFE 41.9 ms），且 ≤448 ms 短命令/短附和会被忽略（好啊 415 ms 在 FULL 被 `barge_short_ignored`）。若业务需要 ~40 ms 即时打断且不能容忍短附和误切，需在两者间取舍（当前只有 ON/OFF 整数帧阈值）。
2. **SAFE 未修复短附和与 white 噪声误切**：`VAD_BARGE_MIN_FRAMES=0` 下 嗯/好啊均 barge=1 切断旧回复；white -12 dBFS 亦 barge=1，虽然 `EDGE_NOISE_GUARD=1` 在 finalize 丢弃噪声回合，但旧回复已被切且后续 follow-up 出现幻觉回复（gap 1475.9 ms / underrun 1130.0 ms / tail-cut 1）。SAFE 同时未启用 q30，e09 仍 CER 0.5。
3. **babble 噪声仍误打断**：-18 dBFS babble 在 OFF/FULL/SAFE 均 barge=1，FULL 仅把 onset 从 41.8 延后到 434.0 ms（stop trigger 814.1 ms），未消除误打断；`EDGE_NOISE_GUARD` 对本场景无效（babble 谱平坦度/ZCR 不满足噪声判据，且 barge 发生在端点前）。
4. **TTS robust 实时 underrun / replay 回退**：FULL/SAFE 在 clean（0→125–130 ms）、e15（0→128–130 ms，replay gaps 0→2）、多轮（均值 491.71→864.79/866.81 ms，最大 1245.9→1449.1/1450.6 ms，max_gap 均值 991.96→1215.47/1216.82 ms）均出现播放器 underrun/max_gap 回退；edge replay_strict 3/4→2/4。音频总时长显著缩短（clean 7150→6610 ms；s1 t1 6580→1920 ms）且子句 speech_ms 全匹配、无失败/重复前缀，属于去静音填充后的真实生成节奏暴露，需要播放器缓冲/预取或后续 TTS 节奏优化兜底。
5. **OFF 默认即基线缺陷全暴露**：回声 barge=3（旧回复被切且多次 retry）、短附和 barge=1、e02 误回复（ASR 嗯，4100 ms，负 TTFA -1916.2 ms）、e09 CER 0.5、协议 2/10 + 8 traceback、legacy retry 29/tailcut 9——默认 OFF 仅用于回归对照，不应作为生产配置。
6. **注入短命令 ASR 基线误差**：`bi_true_stop_early` 注入 `停一下` 在三档均被识别为 `听一下。`（CER 0.3，exact=False），属 ASR 对短语音的基线误差，非鲁棒门控引入；新回合仍正确建立并 follow-up 成功。
7. **未在本次短回归覆盖的门控**：`EDGE_MAX_BUFFER_SECONDS=28` 的 >30 s/28 s 封顶行为未被短音频触发（`edge_max_buffer=0`）；`EDGE_TTS_PREBUFFER_MS>0` 未测（保持 0）；`BARGE_IN_ECHO_*` 细粒度调参、>30 s 长语流、十字节对齐/持续奇流等仅在 edge/degraded 专项报告中覆盖。
8. **仿真边界**：无物理麦克风/扬声器/声学耦合，回声为 PCM 回放环回注入，噪声为合成 WAV；真实设备声学延迟、非线性回声与硬件 AEC 交互仍需实机验证。

---

## 8. 清理与隔离证据

- 运行前 marker：`/home/wwxq/apxopt/results/nx_system/final_v2/.active_run.json` **不存在**（`marker_exists_before=false`）。
- 驱动 `finally` 停栈：gateway/asr/llm/tts 全部 `stopped=True`，`all_verified_stopped=true`；`runtime_exists_after=false`。
- 驱动清理结果（`cleanup.json`）：`ports_all_free=true`（18400–18409 全部 `free=true, connectable=false`）、`leftover_pidfiles=[]`、`leftover_workers=[]`、`marker_exists_after=false`。
- 远程自有目录清理：`rm -rf /home/wwxq/apxopt/results/nx_system/final_v2/combined_20261218 /tmp/nx_combined_20261218` 后复查（`nx_locked.sh` 输出 `CLEANUP_JSON`）：
  - `marker_exists=false`，`runtime_exists=false`；
  - 18400–18409 全部 `free=true, connectable=false`，`ports_all_free=true`；
  - 自有远程目录 `own_remote_dirs` 两项均为 `false`（已删除）；
  - `proc_matches` 仅剩当时正在执行清理的 `nx_locked.sh` 包装 shell 自身命令行（含清理命令字符串），无任何 app/worker 进程残留；
  - 生产 `/home/wwxq/apxopt/nx_stack/app` 仍存在（`prod_app_dir_exists=true`），未触碰；生产端口 8100–8104 未被使用。
- 隔离栈仅使用 18400–18409 端口，app 路径为自有快照 `.../combined_20261218/run/work/apps/combined`（文件哈希已在运行日志打印并与合并补丁产物一致），不使用生产 app/libs/models。

---

## 9. 复现方式与交付物

```bash
# 干净 app_E 根目录
patch -p1 --forward < docs/patches/nx-combined/gateway_all_robustness.patch
python3 -m py_compile gateway/app.py gateway/session_orchestrator.py

# 原始 base probe
patch -p1 < docs/patches/nx-combined/nx_system_probe_speech_metrics.patch
python3 -m py_compile nx_system_probe.py
```

- 交付文件：
  - `docs/patches/nx-combined/gateway_all_robustness.patch`
  - `docs/patches/nx-combined/nx_system_probe_speech_metrics.patch`
  - `docs/patches/nx-combined/README.md`
  - `docs/patches/nx-combined/MANIFEST.json`
  - `docs/assets/combined_regression_manifest.json`
  - `docs/REPORT-2026-1218-NX-combined-regression.md`（本文件）
- 运行脚本/输入哈希、逐案例原始精简结果（含日志计数、PCM 分段、probe 子句元数据、协议逐项结果）、三档完整 env 与清理前后 JSON 均在 `docs/assets/combined_regression_manifest.json`；所有数值来自 2026-12-18 UTC 08:22:45–08:43:01 的单次 NX 隔离运行（每场景每档仅 1 次采样，无重复统计，不能据此估计 NX 负载/抖动或置信区间，数值差异可能包含单次采样波动；如需方差需多次重复采样）。
