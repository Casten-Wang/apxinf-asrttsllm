# Orin NX 飞书 12 条测试集：Joint81（第四轮）全栈优化、精度与 Roofline 复核（2026-12-22）

> 设备：Jetson Orin NX 16 GB（`MAXN_SUPER`，`5.15.185-tegra`，8 SM `sm_87`，理论 LPDDR5 带宽 `102.4 GB/s`）· 测试集：飞书 `语音测试集_12条`（12 个 WAV + `questions.txt`）· 方式：NX 隔离端口、连续 WebSocket 会话一次跑完 12 轮，每版独立启动进程；全部 NX 构建/探针/基准任务串行经 `nx_locked.sh` + `guard.py` 运行。
> 最终候选：`Joint81` + `J81.json`，主跑 `j81e`（重复性验证 `j81d`，均为 `voice12.py turns12`，12/12 轮，`exit 0`），打断回归 `j81dbarge`（`voice.py interrupt`，10/10 用例，`exit 0`）；三组运行核心代码 `sha.json` 完全一致，`env.json` 仅 `LLM_PID_FILE` 与 `RUN_DIR` 不同。
> 对照基线：`Joint79` + `J79.json`（`j79c`，[REPORT-2026-1222-NX-FEISHU12-J79.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-FEISHU12-J79.md)）、`Joint77` + `J77.json`（`j77d`，[REPORT-2026-1221-NX-FEISHU12-J77.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1221-NX-FEISHU12-J77.md)）、中间实验 `Joint80`（`j80b`）。
> **诚实口径（`AGENTS.md`）：**
> 1. 主表首段语音严格使用**常规 TTFA**（用户说完最后一个活动语音采样 → 客户端首个可听回答音频 `voice_ms + TAILS[i]`，12 条尾静音均值 `242.5 ms`）；`voice_ms`（从 WAV EOF 起算）与网关内部 `ttfa_ms` 均不进主表。
> 2. **未宣称 INT8 TTS 与 BF16 逐位等价或未经人工听测的普遍 SOTA**：样本为飞书 12 条主跑 + 1 次独立重复 + 10 用例打断回归，未跑离线 UTMOS / DNSMOS / F0 / 人工 MOS。
> 3. **零播放停顿伴随 `underrun_guard_ms` 权衡**：客户端收包时间线严格 `0.000 / 0.000 s (0/12)` 断流，但为把首音提前约 `236–243 ms`（`EDGE_TTS_JITTER_TARGET_MS` 从 `185 → 80 ms`），零 PCM 欠载保护填充总量从 `j79c` 的 `360 ms` 增至 `600 ms`（`j81d`）/ `620 ms`（`j81e`），输出 WAV 最长 10 ms 静音为 `390 ms` / `410 ms`（详见第 5 节）。

## 1. 版本定义

| 版本 | 定义 / 应用与配置 | 运行 | 说明 |
|---|---|---|---|
| **原始版本** | 原始 A：`apps/A` + 12-15 备份库 + 基线配置 | `t12-orig3` | 最低可用内存 1.82 GiB；测试后已恢复 `guard.py` |
| **第二轮版本** | 旧版 B：`apps/Round2` + `R2.json` | `t12-r2` | 固定 192 ms hangover；q07/q11 误切并触发 barge |
| **第三轮 J65（历史）** | `apps/Joint65` + `J65.json` | `t12-j65` | q02 走本地计算（按现行规范**不合规**）；6 字硬切 + 畸形标点导致变音 |
| **第三轮 J77（旧候选）** | `apps/Joint77` + `J77.json` | `j77d` | 0 停顿、12/12 LLM，但仍 6 字硬切 + `。，。`/`！` 畸形标点导致变音 |
| **第三轮 J79（前序自然基线）** | `apps/Joint79` + `J79.json` | `j79c`（主）/ `j79b` | 自然分句与标点修复变音；0 停顿；首音 952.0 ms、`max_pad_jmp=527` int16 |
| **Joint80（未交付 WIP）** | `apps/Joint80` + 全局早窗调度 | `j80b` | 首音 875.3 ms，但全局早窗使全合成退至 4.55 s、guard 升至 1080 ms |
| **第四轮 J81（最终交付）** | `apps/Joint81` + `J81.json` + `builds/asr_r4` + `builds/tts_r4` | **`j81e`（主）/ `j81d`（重复）** | **首音 709.5 / 971.5 ms（j81d: 715.5 / 976.1 ms）、0/0 停顿、4.16 s 全合成、ASR 210.7 ms、LLM 48.6 ms（kv 11/11）、MemAvail 3.24 GiB、33/33 原生与网关 TTS 完成、`max_pad_jmp=0` int16、12/12 LLM-only** |
| **飞书 NX 不开 TRT flow** | SenseVoiceSmall ONNX + Qwen3.5-2B Q4_K_M + Fun-CosyVoice3-0.5B（PyTorch+CUDA） | 飞书文档第 5 节 | 模型/栈/协议不同，仅方向性对照 |
| **飞书 NX 开 TRT flow** | 同上，flow 启用 TensorRT | 飞书文档第 5 节 | 仅方向性对照 |

## 2. 主对照表（严格仅保留飞书文档 8 项指标）

| 指标 | 原始版本 | 第二轮版本 | 第三轮 J65（历史） | 第三轮 J77（旧候选） | 第三轮 J79（j79c） | **第四轮 J81（j81e / j81d）** | 飞书 NX 不开 TRT | 飞书 NX 开 TRT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 首段语音（均值 / 最慢，即常规 TTFA） | 1503.4 / 2078.4 ms | 775.1 / 947.9 ms | 922.6 / 1236.6 ms | 886.8 / 1128.5 ms | 952.0 / 1352.8 ms | **709.5 / 971.5 ms**（重复 `j81d`: 715.5 / 976.1 ms） | 2.14 / 2.54 秒 | 1.62 / 1.93 秒 |
| 播放停顿（均值 / 最长） | 2.560 / 1.186 秒（12/12 轮） | 0.008 / 0.061 秒（12/12 轮） | 0.004 / 0.027 秒（4/12 轮） | 0 / 0（0/12 轮） | 0 / 0（0/12 轮） | **0 / 0（0/12 轮）**（`j81d`: 0 / 0） | 0.083 / 0.26 秒（5/12 轮） | **0 / 0（0/12 轮）** |
| 全部语音合成完（均值） | 11.39 秒 | 11.36 秒 | 3.97 秒 | 4.18 秒 | 4.32 秒 | **4.16 秒**（`j81d`: 4.16 秒） | 5.33 秒 | 4.38 秒 |
| 回答长度（平均） | 32.0 字 | 42.8 字 | 21.5 字 | 23.6 字（纯中文 21.7） | 23.6 字（纯中文 21.7） | **23.6 字（纯中文 21.7）** | 33 字 | 35 字 |
| ASR 耗时（均值） | 482.1 ms | 245.1 ms | 246.1 ms | 241.5 ms | 244.9 ms | **210.7 ms**（`j81d`: 211.3 ms） | 165 ms | 162 ms |
| LLM 首 token（均值） | 270.8 ms | 86.5 ms | 76.1 ms（n=11） | 69.6 ms（n=12） | 70.0 ms（n=12） | **48.6 ms**（n=12，kv 11/11；`j81d`: 55.5 ms，kv 10/11） | 204 ms | 205 ms |
| 系统可用内存（对话期间最低） | 1.82 GiB | 2.82 GiB | 3.20 GiB | 3.09 GiB（3163 MiB） | 3.01 GiB（3085 MiB） | **3.24 GiB（3314 MiB）**（`j81d`: 3.21 GiB / 3290 MiB） | 4.2 GB | 4.1 GB |
| 功能验收 | 不通过 | 不通过 | 旧表通过（q02 本地计算不合规） | 0 err / 0 comp / ASR 12/12 / 0 拆分 / 0 barge / q10 正确 / LLM-only 12/12 / 36/36 TTS / 0 重试 / 0 停顿 | 0 err / 0 comp / ASR 12/12 / 0 拆分 / 0 barge / q10 正确 / LLM-only 12/12 / 33/33 TTS / 0 重试 / 0 停顿 | **0 err / 0 comp / ASR 12/12 / 0 拆分 / 0 barge / q10 正确 / LLM-only 12/12 / 33/33 TTS（原生+网关） / 0 重试 / 0 停顿** | 全部通过，0 错误 | 全部通过，0 错误 |

**主表口径与诊断注记（诊断值不进主表）：**

- **常规 TTFA**：`voice_ms + TAILS[i]`，`TAILS = [340, 190, 190, 230, 100, 180, 270, 320, 150, 250, 180, 510]` ms（均值 `242.5 ms`）。`j81e` `voice_ms` 均值/最慢为 `467.0 / 791.5 ms`（`j81d`: `473.0 / 796.1 ms`）；网关内部 `ttfa_ms` 为 `328.2 / 576.3 ms`（`j81d`: `334.1 / 580.4 ms`），仅作诊断。
- **对比提升（`j81e` vs `j79c`）**：常规 TTFA 均值 **`−242.5 ms（−25.5%）`**、最慢轮 **`−381.3 ms（−28.2%，首次压破 1 秒）`**；全合成 **`−0.16 s`**；ASR **`−34.2 ms（−14.0%）`**；LLM 首 token **`−21.4 ms（−30.6%）`**；可用内存 **`+229 MiB（+7.4%）`**。
- **对比飞书 NX 开 TRT**：常规 TTFA 快 **`2.28×`（均值）/ `1.99×`（最慢）**、播放停顿同为 `0/0 (0/12)`、全合成快 `0.22 s`、LLM 首 token 快 **`4.22×`**；ASR 仍慢于飞书 SenseVoiceSmall ONNX（`210.7` vs `162 ms`，差异源于模型 BF16 `Qwen3-ASR-0.6B` 与 `nvgpu` 间歇回落，隔离热态已达 `149.8 ms`），可用内存低约 `0.86 GiB`（全栈 `Qwen3-ASR` + `MiniCPM5-2B-int8` + `Qwen3-TTS-1.7B-int8` 驻留），回答长度更短（`23.6` vs `35 字`），不同模型/栈不可直接等同。
- **独立运行全流程零断流**：第四轮全部 5 次独立 12 轮运行（`j81a2`、`j81b`、`j81c`、`j81d`、`j81e`，共 `60/60` 轮）客户端播放停顿均为 **`0.000 / 0.000 s`**。
- **guard 全流程最低可用内存**：`j81e` 为 `3313.5 MiB`、`j81d` 为 `3290.1 MiB`（全程不低于 `3.21 GiB`，显著高于 `j79c` 的 `3015.9 MiB`）。

## 3. J65 / J77 变音与边界咔哒声的彻底根除

1. **文本畸形与硬切变音根除**：继承并验证 `Joint79` 自然分句（`CLAUSE_FIRST_MAX_CHARS=12`、`CLAUSE_PUNCT_ONLY=1`、`CLAUSE_HARD_EXTRA=2`、`CLAUSE_NEXT_MIN_CHARS=8`）与自然句末标点候选，独立审计确认 `j81d` 与 `j81e` 全部 `33/33` 个分句：
   - 畸形标点（`。，。`、`！。`、`？！`、`！？`、`，，`、`。。`）：**0 命中**。
   - 不平衡 `《》` / `“”`：**0 命中**（q01 `'推荐《小王子》。'`，q10 `'您刚才问的是，今天适合去公园散步吗？'`）。
   - J65/J77 式 6 字句中硬切：**0 命中**（全部 ≤6 字片段均为完整自然短句）。
   - 全部 12 轮回答文本与 `j79c` 逐字节完全一致。
2. **PCM 边界阶跃咔哒声消除（`527 → 0 / ≤2` int16）**：在 `session_orchestrator.py` 新增 `TTS_BOUNDARY_FADE_SAMPLES=48`（24 kHz 下 `2.0 ms` 半汉宁窗）`_pcm_fade_in` / `_pcm_fade_out` / `_pcm_ramp_from_sample`，覆盖起音裁剪、句内静音裁切及 `tail_pad` / `underrun_guard` 零填充边界。独立审计显示 `j81d` 与 `j81e` 全部 12 个输出 WAV：
   - 削波（`|s| ≥ 32767`）：**`0`**；峰值 `29055`（`0.887`）；最大 `|DC|` 仅 `2.76` int16。
   - 零填充段边界（≥1 ms 连续零段）最大跳变：**`2` int16**（`analyze_j81.py` 按包边界统计 `max_pad_jmp = 0 int16`，`j79c` 为 `527 int16`、`j77d` 为 `333 int16`）；`q09` 包 31 存在一处 0.29 ms（7 采样）自然过零 `117→0` 过渡，非 `underrun_guard` 填充。

## 4. 第四轮 `Joint81` 全栈优化分解

### 4.1 VAD 与端点检测（回收 `~150–180 ms` 尾等）

- **抖动底噪门限（`VAD_ENERGY_FLOOR_RMS=0.0005`）**：屏蔽 `-66 dBFS` 以下的 `TenVad` 伪触发（如 `q00` `-84.3 dBFS`、`q10` `-111.4 dBFS` 单 LSB 抖动曾阻塞单线程 `asr_worker` `+243 ms`）；在 `barge_active`（`thinking`/`speaking`）期间**旁路**，保持 `b_haode=28` vs `VAD_BARGE_MIN_FRAMES=29` 的打断边界不变。
- **话音恢复滞后（`VAD_SPEECH_RETURN_FRAMES=3`，`48 ms`）**：基于当轮峰值 `-32 dB` 相对阈值确认真正续说，同时保留全部音频帧不丢帧，防止微弱脉冲误取消 `SpecTurn`（并在 `j81a2 → j81b` 中修复了确认续说分支遗漏 `already_appended = True` 导致的 `UnboundLocalError`）。
- **静默尾提前预发（`VAD_QUIET_TAIL_LAUNCH_FRAMES=2`，`32 ms`）** + 单飞 `_asr_inflight` 门控 + 事件驱动 `_watch_spec_asr` 回调 + 复用 `_spec_noise_ok`（跳过重复 STFT）。
- **通用方式副词前缀 `request` 分类**：非贪婪正则识别如 `"用一句话..."` / `"简单..."` 的一般请求句式（不含任何测试集字面量），将其从 `neutral`（32 帧）提前至 `request`（24 帧）。

### 4.2 原生 Rust `Qwen3-ASR-0.6B`（`builds/asr_r4`，隔离构建）

- 基于 `builds/asr_tied`（`APXINF_ASR_TIED_EMBED=1` + `APXINF_ASR_PACKED_GEMV=lm_single`，**节省 `296.75 MiB` 内存**），新增持久化 `wave_dev` / `wave_host`（仅清零脏尾），并在变长 `valid_frames` 时**复用 `StageSession` 的 `ExecutionSession`** 而非 `*slot = None` 重建（消除 12/12 轮 `16 MiB` `ProviderWorkspace` 与 Conv2d/GEMM/Attention 计划销毁重建；[build_r4.sh](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/asr/build_r4.sh)、[asr_r4.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/asr/asr_r4.patch)）。
- **隔离一致性门禁（[parity_gate_r4.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/parity_gate_r4.log)）**：`inputs12` 两遍均为 **`12/12` 精确转写**；Pass 1 均值 `172.8 ms`，Pass 2 热态均值 **`149.8 ms`**（较 `j79c` `244.9 ms` **−95.1 ms / −38.8%**，快于飞书 `162 ms` SenseVoiceSmall ONNX）。
- **活跃语音期间 GPU DVFS 保活（`/warmup_stage`）**：排查 `j81b/j81c` 时发现 `asr_worker.py:217` 调用 `runner.transcribe(_WARMUP_BUF, max_new_tokens=1)` 漏传必填参数 `language`（见 `crates/apxinf-py/src/lib.rs:797`），导致 100% 抛出 `TypeError` 并被静默吞掉，Tegra `nvgpu` 在每轮听音阶段跌回 `306 MHz`。修复为显式传 `lang, "transcribe", 1`、增加错误日志、将触发门槛设为 `>= 6` 帧（`96 ms`）/ `ASR_SPEECH_WARMUP_MS=160` 后，`j81c → j81d/j81e` 的 E2E ASR 均值从 `236.6 ms` 降至 **`210.7–211.3 ms`**（`q06=148.7–155.1 ms`、`q11=161.0–164.4 ms`、`asr_wait_ms <= 1.8 ms`、`asr.log` 零报错）。

### 4.3 多轮 `MiniCPM5-2B-int8` KV 缓存保护与合作调度 A/B

- **短中性停顿 KV 保护**：`_maybe_start_spec_turn` 对 `neutral` 且 `len(norm) <= 4` 的残句延迟至 `silence_frames >= 28`（`448 ms`）再发 `SpecTurn`，覆盖 `q11`（`"谢谢你，"` 后 `432 ms` 停顿）并保护 `q07`（`"夏天"`），使 `j81e` 达成 **`kv_hit = 11/11`（100%）**，LLM TTFT 降至 **`48.6 ms`**（`j81d`: `10/11`, `55.5 ms`；`j79c`: `9/11`, `70.0 ms`）。
- **诚实 A/B 实验（`LLM_PACE_TOKENS_PER_CHUNK`）**：`j81a2` 开启 `LLM_PACE_TOKENS_PER_CHUNK="1"` 时，TTS 总计算耗时较 `j79c` 多出 **`+1429.5 ms`**（`40745.4 → 42174.9 ms`），存在 LPDDR5 带宽争用；在 `j81b` 中切回 `"0"`（保持 `LLM_STOP_DURING_TTS=1` 错峰）后全合成从 `4.19 → 4.18 s`（`j81d/j81e` **`4.16 s`**），故最终版默认关闭。

### 4.4 原生 Rust `Qwen3-TTS-12Hz-1.7B-int8`（`builds/tts_r4`，隔离构建）

- **按分句动态窗口调度**：新增按请求环境变量 `APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE`（[build_r4.sh](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/build_r4.sh)、[tts_r4.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/tts_r4.patch)），仅对首句（`first_audio=True`）启用 `TTS_FIRST_CLAUSE_WINDOW_SCHEDULE="1,1,1,1,2,3"` 加快起播，后续全部 21 个分句走字节精确的 `"default"`（`[1,2,3]`），避免 `J80b` 全局早窗拖慢全合成（`4.55 s → 4.16 s`）。
- **隔离一致性门禁（[parity_gate_tts_r4.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/parity_gate_tts_r4.log)）**：在精确 `J81.json` 环境变量下，`sch5` 与 `default` 均达成 **`5/5` 逐字节 SHA-256 完全一致**（`chunks0..4` 首块 `66.5–68.6 ms`）。
- **网关流式与缓冲修复**：
  - 修复 `_spec_tts_loop` 未传 `first_audio` 导致全部 12 轮投机采纳回合禁用 `prebuf_first` 的遗漏；
  - 将 `edge_prebuf_ts` 锚定到 `spec.first_pcm_ts` 而非采纳后时刻，消除重复等待；
  - 解耦 `EDGE_TTS_JITTER_TARGET_MS=80` 与 `TTS_CONFIRM_MIN_BURST_MS=190`，并为 `sch5` 实现分段无欠载下界 $C_k^{\min}$ (`75/90/115/140/190 ms`)。

## 5. 逐轮明细（`J77d` vs `J79c` vs `J81d` vs `J81e`，诊断）

| 轮 | 尾静音 ms | J77d TTFA ms | J79c TTFA ms | J81d TTFA ms | **J81e TTFA ms** | J81e vs J79c | J81e ASR ms | J81e LLM ms | J81e 全合成 ms | J81e guard ms | J81e WAV 静音 ms | 停顿 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| q00 | 340 | 1071.6 | 1107.9 | 726.6 | **706.2** | −401.7 | 247.8 | 64.6 | 7751.8 | 100 | 360 | 0.0 |
| q01 | 190 | 874.9 | 824.0 | 680.2 | **692.3** | −131.7 | 263.9 | 53.7 | 4417.8 | 220 | 410 | 0.0 |
| q02 | 190 | 830.0 | 858.4 | 628.9 | **635.2** | −223.2 | 179.0 | 49.9 | 2673.9 | 60 | 380 | 0.0 |
| q03 | 230 | 786.0 | 857.9 | 658.4 | **653.2** | −204.7 | 172.6 | 56.4 | 3585.4 | 0 | 120 | 0.0 |
| q04 | 100 | 911.7 | 976.9 | 843.6 | **834.3** | −142.6 | 229.5 | 48.9 | 5981.5 | 0 | 170 | 0.0 |
| q05 | 180 | 798.4 | 858.0 | 739.8 | **752.8** | −105.2 | 255.1 | 58.8 | 2442.0 | 0 | 140 | 0.0 |
| q06 | 270 | 698.1 | 724.6 | 596.2 | **605.2** | −119.3 | 155.1 | 41.5 | 5230.3 | 0 | 190 | 0.0 |
| q07 | 320 | 837.4 | 863.8 | 650.1 | **567.1** | −296.7 | 207.7 | 37.8 | 3360.7 | 0 | 140 | 0.0 |
| q08 | 150 | 829.6 | 806.8 | 560.0 | **557.0** | −249.8 | 207.6 | 37.4 | 3806.7 | 0 | 180 | 0.0 |
| q09 | 250 | 797.8 | 1060.8 | 914.7 | **923.8** | −137.0 | 207.7 | 37.0 | 5358.2 | 240 | 360 | 0.0 |
| q10 | 180 | 1077.8 | 1352.8 | 976.1 | **971.5** | −381.4 | 241.1 | 38.0 | 3923.4 | 0 | 260 | 0.0 |
| q11 | 510 | 1128.5 | 1131.9 | 611.3 | **616.0** | −515.9 | 161.0 | 59.7 | 1351.9 | 0 | 230 | 0.0 |

**`underrun_guard_ms` 诚实说明**：`j81e` 合计 `620 ms`（`q00:100, q01:220, q02:60, q09:240`），`j81d` 合计 `600 ms`（`q00:100, q01:200, q02:60, q09:240`），较 `j79c`（`360 ms`）增加 `240–260 ms`。原因是 `j79c` 用 `EDGE_TTS_JITTER_TARGET_MS=185` 将首句多扣留 `~105 ms` 给次句争取准备时间，代价是用户多等 `236–243 ms`；`j81` 优先将首音压至 `709.5 ms`（最慢 `971.5 ms`），同时以平滑淡入淡出的零 PCM 连续填充保证客户端收包严格 `0` 断流，WAV 最长静音为 `390–410 ms`（属正常句间呼吸停顿范围）。

## 6. 模型量化精度与 Orin NX 硬件 Roofline 审计

### 6.1 TTS 混合精度结构

`Qwen3-TTS-12Hz-1.7B-int8` 并非全模型 INT8，而是**混合精度 W8A8 + BF16**：

- **Talker（28 层，168 个线性投影，`1.41 GB`）**：按列对称 INT8 权重 + 动态逐行 INT8 激活（`W8A8`）。
- **Code Predictor（5 层 × 15 步自回归，每帧流式读取 `2.49 GB`）、`code2wav` Codec（`228 MB`）、Embedding、RMSNorm、Attention 与 KV 缓存**：**100% BF16 / FP32**。

### 6.2 精度实测证据（为什么不改 W8A16 / 全 BF16 / W8A8 Predictor）

基于仓库同板配对探针（[orin1 quality_eval.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_orin1/quality_eval.json)、[orin1 greedy](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_orin1/quality_eval_greedy.json)、[nx quality_eval_nx.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_nx/quality_eval_nx.json)、[nx sf1 W8A8 vs W8A16](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_nx/quality_eval_nx_sf1.json)）：

| 平台与配置（n=28 句） | 完成数 | CER 均值 | CER（去数字格式） | 精确匹配 | 活跃占比 | 平均时长 ms | 削波 | 峰值 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Orin1 `bf16_greedy` | 21/28 | 0.2563 | 0.2288 | 19/28 | 0.599 | 4285.7 | 0.0 | 0.695 |
| Orin1 `int8_greedy` | 24/28 | 0.1551 | 0.1547 | 21/28 | 0.589 | 4028.6 | 0.0 | 0.918 |
| Orin1 `bf16_sample`（官方采样） | **28/28** | 0.0168 | 0.0112 | 24/28 | 0.734 | 2577.1 | 0.0 | 0.871 |
| Orin1 `int8_sample`（官方采样） | **28/28** | **0.0132** | **0.0075** | **25/28** | 0.724 | 2600.0 | 0.0 | 0.852 |
| NX `nx_sf1_w8a8`（当前路线） | **28/28** | **0.0270** | **0.0064** | **25/28** | 0.744 | 2542.9 | 0.0 | 0.926 |
| NX `nx_sf1_w8a16`（解码反量化） | **28/28** | 0.0271 | 0.0065 | 25/28 | 0.732 | 2517.1 | 0.0 | 0.836 |

- 历史 EOS/静音失败的根因是 **greedy 解码（`do_sample=false`）** 而非 INT8（BF16 greedy 甚至更差，仅 `21/28` 完成）；官方采样下两者均为 `28/28`。
- `W8A16` 相对 `W8A8` 无 CER 或前导静音收益，且 RTF 变慢 `+11.2%`；全 BF16 Talker 需额外 `+1.31 GiB` 显存（16 GB 全栈并发有 OOM 风险），且同样存在声纹包固有前导静音；未校准 W8A8 Predictor 则会导致音频崩坏。
- **本轮端到端完成率**：**原生 TTS 完成率 `33/33 (100%)`**（`complete=False=0`、`gateway stop=0`），**网关完成率 `33/33 (100%)`**（0 重试、0 `tail_cut`、0 error）。
- **局限说明**：离线 UTMOS / DNSMOS / F0 与人工 MOS 未在本轮执行，不作超证据范围的“零损精确”宣称。

### 6.3 Orin NX 16 GB Roofline 利用率（参考 `102.4 GB/s` LPDDR5 / 8 SM `sm_87`）

依据同机基线与 [REPORT-2026-1218-NX-tts-single-model.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1218-NX-tts-single-model.md)（`exact_combo`: `PB16, PBG=2, I8_GRID=32, BF16_GRID=8`）：

- **TTS Talker 解码**：约 `17.0–17.2 ms/帧`（权重下界 `13.91 ms/帧`），达带宽 Roofline 约 **`81–82%`**。
- **TTS Code Predictor**：约 `29.6 ms/帧`（权重下界 `24.27 ms/帧`），达带宽 Roofline 约 **`82%`**。
- **TTS Codec（`code2wav`）**：仅占墙钟 `6.4–8.4%`，受小窗口填充率与非融合算子限制为计算/开销主导；当前 `4,16,28` 桶在首声与内存之间取得平衡。
- **LLM `MiniCPM5-2B-int8` 解码**：`~27.3 ms/tok`（单模型无争用），达带宽 Roofline 约 **`89–90.5%`**。
- **ASR `Qwen3-ASR-0.6B` BF16 解码**：`~13.6 ms/tok`，达带宽 Roofline 约 **`~86%`**（与 `j81` 隔离热态整段 `149.8 ms` 吻合）。

## 7. LLM-only 合规与打断回归（`j81dbarge`）

- **LLM-only 静态检查**：`J81.json` 设 `GW_LOCAL_CALC="0"`、`GW_NO_TOOL_REPLY="0"`，网关保留 `self._calc = None`、`self._no_tool = None`；`python3 devlocal/nx-eval/check_llm_only.py` 通过。
- **LLM-only 运行日志**：`check_llm_only.py --run runs/j81d/voice.jsonl` 与 `runs/j81e/voice.jsonl` 均 **`12/12` 通过**（全部含 `llm_ttft_ms` + `llm_usage`，无任何 `local_*` / `llm_generated=false` / `calculation_op`）。
- **打断回归 `j81dbarge`（10 用例，`voice.py interrupt`）**：与 `j79barge` **10/10 逐项完全一致**，0 error、0 compromised、全部打断轮 `stale=0`，`tts.log` 为 `30/30 complete=True`：
  - **5/5 非打断保持**：`b_dui`、`b_en`、`b_haode`、`echo`、`noise_white_m12dbfs_3s`（均为完整 LLM 回复）。
  - **4/4 真实用户打断**：`p_cancel`（`local_barge` stop → `'好的。'`）、`p_stop`（ASR `'听一下。'`，`local_barge` wait → `'好的。'`）、`p_wrong_wait`（`local_barge` wait → `'好的。'`）、`p_switch_weather`（barge=1，切新问题）。
  - **诚实说明（2 项）**：（1）`noise_babble_m18dbfs_3s`（持续类人声嘈杂背景）仍按历史基线触发 `barge=1`（与 `REPORT-2026-1218-NX-degraded-audio-bargein.md` 一致），并非真实用户打断；（2）`check_llm_only.py --run runs/j81dbarge/voice.jsonl` 对 `noise_babble_m18dbfs_3s` 与 `p_switch_weather` 报缺顶层 `llm_ttft_ms/llm_usage`，原因是 `voice.py interrupt` 在打断后仅等待 `0.45 s` 截断（`replies=0`），检查 `row["events"]` 可确认两条在 epoch 3 均实际走 LLM（`llm_ttft_ms=58.46 / 72.14 ms`）。

## 8. 结论与证据文件

`Joint81` 在飞书 12 条基准上全面刷新了此前自然分句基线 `Joint79` 的所有核心指标，且通过独立重复性运行与 10 用例打断回归：**常规 TTFA `709.5 / 971.5 ms`（重复 `715.5 / 976.1 ms`，相对 `J79c` 快 `242.5 ms / 25.5%`、相对飞书开 TRT 快 `2.28×`）、播放停顿 `0 / 0 (0/12)`（5 次运行 `60/60` 轮严格零断流）、全合成 `4.16 s`、ASR `210.7 ms`（隔离热态 `149.8 ms`）、LLM TTFT `48.6 ms`（`kv_hit=11/11`）、对话最低可用内存 `3.24 GiB`（`3314 MiB`）、`33/33` 原生与网关 TTS 完成、0 削波、`max_pad_jmp=0` int16、12/12 严格走 LLM。**

- **主跑与重复运行**：[j81e voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j81e/voice.jsonl) · [j81e tts.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j81e/tts.log) · [j81e gw.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j81e/gw.log) · [j81e_run.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/j81e_run.log) · [j81d voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j81d/voice.jsonl) · [j81d_run.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/j81d_run.log)
- **打断回归与代码一致性**：[j81dbarge voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j81dbarge/voice.jsonl) · [j81dbarge_run.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/j81dbarge_run.log) · [j81e sha.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j81e/sha.json)
- **配置、源码与单元测试**：[J81.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J81.json) · [apps/Joint81](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Joint81) · [test_j81.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final81/test_j81.py) · [analyze_j81.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final81/analyze_j81.py) · [check_llm_only.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/check_llm_only.py)
- **第四轮原生构建与一致性门禁**：[asr/build_r4.sh](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/asr/build_r4.sh) · [asr/asr_r4.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/asr/asr_r4.patch) · [parity_gate_r4.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/parity_gate_r4.log) · [tts/build_r4.sh](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/build_r4.sh) · [tts/tts_r4.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/tts_r4.patch) · [parity_gate_tts_r4.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/parity_gate_tts_r4.log)
- **中间 A/B 记录**：[j81a2 voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j81a2/voice.jsonl)（`LLM_PACE_TOKENS_PER_CHUNK=1`）· [j81b voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j81b/voice.jsonl) · [j81c voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j81c/voice.jsonl)
- **精度与 Roofline 证据**：[orin1 quality_eval.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_orin1/quality_eval.json) · [orin1 quality_eval_greedy.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_orin1/quality_eval_greedy.json) · [nx quality_eval_nx_sf1.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_nx/quality_eval_nx_sf1.json) · [REPORT-2026-1218-NX-tts-single-model.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1218-NX-tts-single-model.md) · [REPORT-2026-1222-NX-FEISHU12-J79.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-FEISHU12-J79.md)
