# 本地语音助手 · 优化后（orin1）

**同一台机器、同一输入、同一口径：VAD → ASR → LLM → TTS｜主指标 TTFA（body）**

## 主要结果

| 指标 | 优化前 | 优化后 | 变化 |
| :--- | --: | --: | --: |
| **TTFA p50** | **1977.02 ms** | **362.9 ms** | **−81.6%** |
| TTFA min / max | 1957.5 / 2011.4 | 361.0 / 364.0 | 稳态 3 轮 |
| tts_first p50 | 1741.64 ms | 117.4 ms | −93.3% |
| turn p50 | 9307.55 ms | 3755.1 ms | −59.7% |
| TTS 单体 first p50 | 1308 ms | 163 ms | −87.5% |
| TTS RTF（9.44 s 音频） | 1.55 | 0.54 | −65% |

一轮对话的真实事件时间轴（ASR / LLM / TTS / 播放 四条泳道，含重叠与暂停）见
[timeline.svg](diagrams/timeline.svg)（优化后）与 [timeline_before.svg](diagrams/timeline_before.svg)（优化前，同机同输入），
数据来自 `bench/turn_bench.py --timeline` 的逐事件 + 逐音频包到达打点。

> `turn_ms` 的口径是「收句 → 最后一块音频生成完」，不含播放；6.96 s 音频播完要到自上传起 8.55 s。

## 变更

| # | 改动 | 位置 | 效果 |
| :-: | :--- | :--- | :--- |
| 1 | codec 整条 forward 用 `PreparedPhase` 捕获成 CUDA graph，之后 replay | `apxinf-model/src/qwen3_tts/code2wav.rs` | 去掉每 op 的 prepare + `ctx.synchronize()`（295 个节点一次 replay） |
| 2 | indices 按窗口缓存并原地覆写（地址恒定） | 同上 | graph 内 bindings 不再漂移，同一窗口可反复 replay |
| 3 | 窗口按桶归一（4/16/48/96，超出按 96 取整），尾部补零由调用方截断 | 同上 | 任意句长都命中已有 graph，不再逐句重新捕获 |
| 4 | 每桶独立 arena（≈12 MiB/帧 + 40 MiB），LRU 上限 4 张 | 同上 | 峰值内存可控，长句不再 OOM |
| 5 | 流式窗口调度由「首包 8 → 跳 32 → 翻倍」改为倍增 | `cuda_qwen3_tts/model_runner/mod.rs` | 4 → 8 → 16 → 32 → 64 → 96，codec 变便宜后无需跳过 8/16 |
| 6 | 首包窗口 8 帧 → 4 帧（`APXINF_QWEN3TTS_STREAM_FRAMES=4`） | 启动脚本 | 首包 −147 ms |
| 7 | VAD 尾部静音 18 帧（288 ms）→ 12 帧（192 ms）（`VAD_HANGOVER_FRAMES=12`） | 启动脚本 | 端到端 −96 ms |
| 8 | TTS(8104) 纳入 `scripts/start_qwen3_stack.sh` 统一启停 | 启动脚本 | 冷启动与 PID 管理一致 |
| 9 | **speculative ASR**：VAD 静音 2 帧（32 ms）就发 `/transcribe`，不等 hangover 走完；语音回来则 cancel 重来 | `gateway/session_orchestrator.py` | ASR 169 ms 完全藏进 192 ms hangover，端到端 **−180 ms** |
| 10 | smart-turn 判点从关键路径移出（原在 hangover 时刻同步 await，只可能推迟；现改为静音初期并行跑，`VAD_EARLY_TURN=1` 才用它提前收句） | 同上 | 去掉了关键路径上一次推理 |
| 11 | **首句合成时 `SIGSTOP` LLM、出首块后 `SIGCONT`**（`LLM_STOP_DURING_TTS=1`，带 2 s 看门狗） | `session_orchestrator.py` + 启动脚本 | TTS 首包 371 → **190 ms**，端到端 **−183 ms**；整轮不变 |
| 12 | 首包窗口 4 帧 → **2 帧**（`APXINF_QWEN3TTS_STREAM_FRAMES=2`） | 启动脚本 | TTS 首包 190 → **117 ms**，端到端再 −72 ms |
| 13 | 每帧去掉 codec-head logits 的 D2H（`decode_step_hidden`） | `qwen3_tts/model.rs` + `model_runner/mod.rs` | 每帧少一次全设备同步，≈0 ms，但消除隐患 |

## A. 全链 5 次（最终配置：spec ASR + 首句挂起 + 2 帧首包，丢 run 1）

| run | asr | llm_ttft | tts_first | ttfa | audio | turn |
| :-: | --: | --: | --: | --: | --: | --: |
| 2 | 171.56 | 70.31 | 117.98 | 360.87 | 6960.0 | 3753.2 |
| 3 | 171.05 | 70.31 | 118.13 | 361.09 | 6960.0 | 3750.6 |
| 4 | 170.66 | 73.44 | 118.40 | 364.44 | 6960.0 | 3761.0 |
| 5 | 167.45 | 70.31 | 118.37 | 361.67 | 6960.0 | 3755.6 |

| 指标 | min | p50 | max | std |
| :--- | --: | --: | --: | --: |
| asr_ms | 167.45 | 170.86 | 171.56 | 1.6 |
| llm_ttft_ms | 70.31 | 70.31 | 73.44 | — |
| tts_first_ms | 117.98 | 118.16 | 118.40 | 0.2 |
| **ttfa_ms** | **360.87** | **361.67** | **364.44** | **1.4** |
| turn_ms | 3750.6 | 3754.4 | 3761.0 | 3.9 |

## A0. 三个开关的边际收益（同一台机、同一输入）

| 配置 | TTS 首包 | TTFA p50 |
| :--- | --: | --: |
| 基线（优化前） | 1741.6 | 1977.0 |
| + codec graph / bucket / hangover 12 | 373.9 | 796.5 |
| + speculative ASR | 371.3 | 616.2 |
| + 首句 `SIGSTOP` LLM（首包 4 帧） | 190.5 | 433.8 |
| **+ 首包 2 帧（定版）** | **118.2** | **361.7** |


## A1. LLM 并行 vs 首句挂起（A/B）

| 模式 | TTS 首包 | TTFA p50 | turn p50 |
| :--- | --: | --: | --: |
| 并行（旧） | 371.3 ms | 616.2 ms | 3723.6 ms |
| 首句 `SIGSTOP`，首包 4 帧 | 190.5 ms | 433.8 ms | 3748.7 ms |
| **首句 `SIGSTOP` + 首包 2 帧（采用）** | **117.4 ms** | **362.9 ms** | 3755.1 ms |

并行时 TTS 首包多出 180 ms，与 LLM 继续 decode 抢显存带宽的假设一致；挂起后整轮只多 25 ms（被第二个分句的吸收）。首包从 4 帧减到 2 帧再 −72 ms，total 不变。

## A2. hangover 宽度对照（都已启用 speculative ASR）

| `VAD_HANGOVER_FRAMES` | 尾静音 | TTFA p50 | 结论 |
| --: | --: | --: | :--- |
| 12 | 192 ms | **616.2 ms** | **采用**：ASR 完全藏在 hangover 内，再压 hangover 反而更慢 |
| 8 | 128 ms | 658.8 ms | 更快收句 → ASR 来不及跑完，TTFA 反升 42 ms |
| 18（原默认） | 288 ms | 796.5 ms | 未启用 spec ASR 时使用 |

## B. TTS 单体（分段计时，`APXINF_QWEN3TTS_TIMING=1`）

| 段 | 空闲 | LLM 并行解码时 | 说明 |
| :--- | --: | --: | :--- |
| prompt（分词+text_projection） | 7–8 | 12–14 | — |
| prefill（107 行） | 26 | 46–50 | 2.83 GB 权重走一遍的带宽底 |
| 首帧（pred 17.9 + talker 17.9） | 36 | ~60 | 两者串行，均≈189 GB/s（屋顶 204） |
| codec 首窗口 | 7–13 | 49 | bucket 图 replay |
| **first_chunk** | **164–166** | **371** | 207 ms 全部是 GPU 争用 |

首包 2 帧后 `first` = 91.7 / 93.2 / 92.3 ms（三种文本，`complete=True`，chunks 4→5，total 不变）。


| 文本 | 音频 | chunks | first | total | rtf |
| :--- | --: | :-: | --: | --: | --: |
| 好的。 | 0.48 s | 2 | 92.9 | 264.6 | 0.55 |
| 今天天气不错，适合出门散步。 | 2.56 s | 5 | 93.2 | 1253.9 | 0.49 |
| 长测试句 | 4.96 s | — | 92.5 | 2357.4 | 0.48 |

首包 2 帧后 `first` 稳定 92–93 ms（4 帧时为 164–166）；`complete=True`，`request failed` 0 次。冷启首轮 506 ms（首个 rows 建 prefill shape + codec 4 帧图），第二轮起稳定。

## C. codec 捕获后的图

| 桶（帧） | 图节点 | 实测 arena | 预留 arena |
| :-: | --: | --: | --: |
| 4 | 297 | 47.8 MB | 92 MB |
| 16 | 295 | 190.5 MB | 243 MB |
| 48 | 296 | 571.1 MB | 646 MB |
| 96 | 296 | 1142.0 MB | 1250 MB |

## D. 端到端分解（p50，网关自带打点实测）

| 段 | ms | 占 TTFA | 依据 |
| :--- | --: | --: | :--- |
| 收句 → ASR 文本 | **0.5** | 0.1% | `asr spec=True wait=0.5ms used=True` |
| LLM TTFT | 70.2 | 19.4% | `llm_start at=0.5ms` → 首 token |
| LLM 吐到第一个逗号（12 字） | 142 | 39.3% | 分句器需等标点，≈11.8 ms/字 |
| TTS 首句首包（2 帧） | 117.8 | 32.6% | `first=117.4` |
| 首帧生成 → 客户端拿到 | 31 | 8.6% | 网关 `send_audio` + ws 收包 |
| **合计** | **361.5** | | |

> 上一版把这段记成「等逗号 173 ms」，其中 31 ms 实际是首帧送出到客户端收到；
> 逐事件时间轴（`diagrams/timeline.json`）里 TTS 开工时刻是 `turn_end+142`、首帧到客户端是 `+361`，两者之差即这 31 ms。

两个容易误判的点（已用打点证伪）：

| 旧结论 | 实测 |
| :--- | :--- |
| 网关入站队列积压 186 ms | `turn_end lag=0.3 ms`，无积压；那 186 ms 是**分句器等标点** |
| ASR 仍有 169 ms 暴露 | spec ASR 在 hangover 内跑完，`wait=0.5 ms` |

剩余可降空间：首句不等逗号（8 字切）≈ −65 ms，代价是断句在词中间；其余已到带宽地板。

## E. 冷启动

| 组件 | 优化前 | 优化后 | 说明 |
| :--- | --: | --: | :--- |
| TTS（8104） | 16.0 s | 17.8 s | 多一次 codec graph 捕获（warmup 内完成） |
| ASR（8101） | 11.5 s | 11.5 s | 未改 |
| LLM（8102） | 119.9 s | 119.9 s | 未改 |
| 网关（8100） | < 1 s | < 1 s | — |

## F. 未做 / 结论

| # | 项 | 状态 | 结论 |
| :-: | :--- | :--- | :--- |
| 1 | talker + cp 两遍 AR 合并 | 未做 | 需重构 `model_runner` 的逐帧双次前向，收益上限约 16 ms/帧 |
| 2 | bf16 → fp16 | 未做 | sm87 无原生 bf16 tensor core，但改造面涉及全部 kernel 选择器 |
| 3 | ASR 流式（段内增量解码） | 未做 | 上限约 120 ms；需 ASR 侧支持部分结果 |
| 4 | 三进程合一 / 共享 CUDA context | 未做 | 稳态 TTFA 无直接收益，主要省显存与启动；`SpeechRunner` 是 unsendable PyO3 对象，需同线程同解释器 |
| 5 | 网关入站队列 186 ms | 部分 | VAD hangover 已收紧，队列本身仍在事件循环内 |
| 6 | LLM 冷启动 119.9 s | 未做 | 权重加载 + CUDA graph 捕获，需按层预取/持久化 |
| 7 | 句间播放连续性与起播欠载 | 已实测 | 句2 首块音频 3.01 s 到、句1 播完 3.51 s，**句间无空档**；但前几包是 160/320/640 ms 突发，首包即起播时前 0.9 s 有 **167 + 283 ms 两处欠载**，预缓冲 ≥ 283 ms 即消除。见 `diagrams/timeline.svg` |

### codec 固定 shape 方案 A/B

两种做法都能消掉「每句一个新 shape」，实测选分档 bucket。

| 方案 | 句子粒度 | 图数 | arena | 稳态首包 | 长句 total |
| :--- | :--- | --: | :--- | --: | --: |
| 分档 bucket 4/16/48/96（**采用**） | 按桶上取整，右补零 | 4 | 92/243/646/1250 MB | **164–167 ms** | 2659 ms（5.6 s 音频） |
| 恒 8 帧单图 | 恒 8 帧 | 1 | 1 GiB | 312–319 ms | 4601 ms（9.4 s 音频） |

恒 8 帧反而慢：每窗口必带 `CODEC_LEFT_CONTEXT=25`，首包实际 replay 33 帧，走的是 48 桶，小图优势不成立。bucket 的首包桶是 4 帧、无上下文，才是最小图。长句 total 恒 8 帧略优（少一次 96 桶切换），但首包是主指标。

A/B 开关 `APXINF_QWEN3TTS_FIXED_WINDOW` 保留在代码里（默认关闭），仅用于复现上表。

## 备注

| 项 | 值 |
| :--- | :--- |
| 内存（TTS 起来后） | used ≈ 55 GB / 61 GB，available ≈ 4–6 GB（4 张 codec 图 + 权重） |
| 复现 | `bash scripts/start_qwen3_stack.sh`，之后 `.venv/bin/python bench/turn_bench.py --wav bench/input_zh_weather.wav --rounds 11` |
| 原始数据 | `apxinf-voice/logs/bench_final.log`、`logs/q3tts.log` |
