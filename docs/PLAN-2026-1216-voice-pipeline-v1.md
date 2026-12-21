# 语音三管线最终优化执行方案 v1（2026-12-16）

> 交接对象：负责改代码的会话/工程师。
> 前提：**不换模型、不做 int4、不降低质量**。所有改动必须带 env 开关，默认值改动要留 A/B 路径，失败可一条命令回滚。
> 代码基线：`/tmp/wt-int`（分支 `opt/int`，HEAD 含 `51d3bc6` 四模型优化 + `2d0e11e` review 修复 + `c7e50a4`/`b1ba8e5`/`1e368bc`）。生产 `main` 仍在 `4e141e8`。
> 本方案只动 **编排 / 网关 / worker**，不动任何 CUDA kernel。三模型 kernel 优化那条线可以并行继续，但**不该再作为 TTFA 的主力**（依据见 §2）。

---

## 1. 目标与口径（先统一，否则后面全是争议）

### 1.1 三个目标，不是一个

| 指标 | 定义 | 现状（Round5 / orin1，speech_kind 分组） | 目标 |
|---|---|---:|---:|
| **TTFA** | 用户最后一个字 → 客户端收到首帧 PCM | 全体 p50 646.3（n=32）/ 真人 896.5（n=8） | 全体 ≤ 400，真人 ≤ 600 |
| **断音余量 `underrun_margin_ms`**（新增埋点） | 已产出音频时长 − 已消费音频时长（**正值 = 有富余**） | 独占调度下约 +348；并发争用下曾只剩 22ms | **p90 ≥ +150 且 min ≥ 0**（见下） |
| **t_final** | 用户最后一个字 → 最后一句音频发完 | p50 3886.9 / p90 8142.0 | p90 ≤ 5000 |
| 打断 ACK | 用户开口 → 网关回 ack（**≠ 播放停止，后者未测**） | 183.9 ms（E2E 口径） | ≤ 300 ms |

> [!IMPORTANT]
> 只盯 TTFA 会导致错误决策。**第一句是延迟问题，其余都是"生产速率 vs 播放速率"问题**。
> 判据：`Σ_{i≤k} P_i ≤ Σ_{i≤k} A_i − M`（P=生产耗时，A=音频时长，M=保证金）。
> 实测 RTF 0.40（生产比播放快 2.5×），保证金本来会自动累积；要守的是 **p99 不为负**，不是"平均更快"。

### 1.2 数据口径（三条不能混）

1. **内存**：`nvmap + Pss_Anon` 是唯一诚实口径，**RSS 已含 nvmap，不可相加**。NX 无免密 sudo，读不到 nvmap ⇒ 用 `footprint ≈ MemAvailable(停服务) − MemAvailable(四服务稳态)`，标注 `[NX 替代口径]`。
2. **延迟**：`client_ttfa = endpoint_wait + server_ttfa`。两组配置不可直接比较：
   - Round5 验收：自适应端点（问句 20–36 帧 / 陈述 44 帧，`VAD_HANGOVER=12`）
   - 12-15 NX 实跑：`endpoint_wait ≈ 132 ms` —— **这是 `604.0 − 471.9` 反推值，NX 未直接埋点**
   ⇒ **NX 的 604 ms 与 orin 的 646 ms 不是同一口径**。同一条 `input_zh_weather`：
   - NX：`604.0 = 132.1(反推) + 471.9`
   - orin Round5：`619.1 = 322.4 + 295.4`（orig_weather）
   - ⚠️ 旧轮 `ACCEPTANCE_REPORT.md` 里记的 `617.8 = 322.8 + 293.6` 是 Round3/round0 口径，**不要拿来和 NX 对比**（`REPORT_E2E_SOTA.md` 里另一个 293.6 是 early_ext_h12 的 client_ttfa，更易误引）
   归一化后 NX server 端是 orin 的 **1.6×**（471.9 / 295.4），从未"回退"。
3. **下界**：只允许用理论下界做"还差多少"的除法，不允许用它做验收门。
   - orin1：理论 **204.8 GB/s**，实测 read **178.0** / copy 172 GB/s（`REPORT_TTS_SOTA.md`）
   - NX：理论 **102.4 GB/s**，实测 read **100.2** / copy 89 GB/s（同上）
   - 算力峰值（INT8 TOPS）在现有四份报告里**没有实测出处**，属外部规格换算 ⇒ 本文不用它做任何验收或百分比，只做量级参考。
4. **分组口径**：一律用 `summary.md` 原生的 `speech_kind`（全体 n=32 / normal n=30 / 真人 `human_real` n=8）。**凡引用按 `category` 重算的数（如 `real_human_statement` n=5），必须显式标注 n 与子集**，否则会把"真人"悄悄缩成 5 条陈述句、掩盖 `real_human_public` 的 server 333.4 ms 表现。

---

## 2. 为什么主力不在模型（先给结论，避免返工）

Round5 实测分解（p50，n=32）：

```
client 646.3 = endpoint_wait 355.5 + server 277.9
三项 p50 之和 290.2 比 server p50 大 12.3 ms —— 各指标起点不同（ttfa 从 finalize、
  first_clause_ready 从 turn_end、tts_first 从首句请求），且 p50 不可加，不要解释成"重叠"
first_clause_ready 170.5 = llm_ttft 48.3 + 3 个 delta(~34ms/token) + ~20ms 解析/调度
```

- **ASR 已经完全不在关键路径**：`asr_wait = 0.5 ms`。ASR 从 321 压到 200，用户感知 = 0。
- **三模型全部变成 0 秒，client 也只能到 368 ms**（= endpoint_wait）。而"把 server 段藏进等待"能到 ~385 ms。**两条路终点相同，后者工程量是零头。**
- 模型侧真实剩余（按 E2E 口径，保守）：
  - `llm_ttft` 48.3 → 直连最优 **23.95**（该数出自 64-token 桶；E2E 实际 prompt 桶未知）⇒ 上限 **−24 ms**
  - `tts_first` 119.2 = 直连 71.7 + **~31 ms SIGSTOP 在途 kernel** + 争用 ⇒ 可省的主要是那 31 ms，**不是** 119→90
  ⇒ 合计现实收益 **−30~50 ms（−5%~−8%）**，且其中一半要靠 P3 去掉 SIGSTOP 才能拿到。

**结论（可写进对外口径）**：
- 模型 SOTA 继续做，但按"保证金/t_final/腾出 GPU"计价，**不按 TTFA 计价**。
- TTFA 的 43% 在编排（重叠 + 端点），7% 在模型。

---

## 3. 明确不做（附否决依据，别再试）

| 手段 | 账面 | 否决依据 |
|---|---:|---|
| **首句切 2 字** | −33~66 ms | 省的是重叠收益的 1/8；且会切在词中间（"我无法获取"→"我无"+"法获取"），是事故不是不自然 |
| 继续压 ASR 延迟 | 0 | `asr_wait 0.5 ms`，已被端点等待完全掩盖 |
| 追"每 kernel ≥80% 理论带宽" | — | Jetson 实测可达 178/204.8 = 87%；M=1 的 launch/sync 开销不可消除 ⇒ 该门永不通过 |
| LLM/TTS 全并发改造（先于 P1/P3） | 55~140 ms | TTS 总时长是 LLM 的 4.2×，并发收益被 22% 争用膨胀吃掉，净收益 ≈ 2–3% |
| 调小 `VAD_HANGOVER_FRAMES` 到 8/10 | −60 ms | Round4 已证伪：200/160ms 停顿被误切（P0=2） |
| 二字符首句 + 无韵律上下文 | — | 未做重叠前，韵律补偿要 +50ms，自相矛盾 |

---

## 4. 执行阶段（按顺序，P0 不做完不许进 P1）

### P0 — 联排内存硬门 + 指标埋点（0.5 天，只读 + 加日志）

**目的**：确认"三模型 SOTA 版 + Round5 网关"能不能同时在 NX 15.28 GiB 上常驻。**这是全部模型工作的落地开关。**

1. **加埋点**（两个位置，缺一不可）：
   - **首选：TTS worker 已经自带播放时钟**。`workers/qwen3_tts_server.py:192–206` 里 `state["play_end"]` 就是客户端播放头（首帧 `now + 0.020 + dur`，后续帧累加）。只需在每次 `flush_bytes` 后记 `margin = play_end − now`，取该请求的 `min`，写进 `[q3tts] ... complete=...` 那行摘要（`:384/:397`）。**这是最准确的断音余量，且改动最小。**
   - **备选（网关侧，仅作交叉验证）**：**不可**用"每帧 +80ms"。`STREAM_FRAMES=1` 只决定**首个** emit 窗口（1920 样本 @24kHz = 80ms），之后窗口倍增到 16 帧上限（稳态 ~1.33 s/块）；且前导静音会被裁 0.2–0.7 s、尾部静音会扣留丢弃。正确公式：
     ```python
     produced_ms = total_pcm_bytes / 2 / 24000 * 1000   # s16le mono @24kHz
     consumed_ms = (now - t_first_pcm_sent) * 1000      # 近似：假设客户端立即起播
     underrun_margin_ms = produced_ms - consumed_ms     # 正值=富余
     ```
     并同时输出 `spec_adopt_rate`、`spec_waste_ms`、`endpoint_wait_ms`。
2. **NX 内存测法**（NX 无 sudo，只用替代口径；**同一时刻只允许一套模型常驻**）：
   ```bash
   # 1) 停全部服务，静置 60s
   sudo systemctl stop  # 若已有脚本则用 stop_all.sh
   free -m | awk '/内存|Mem/ {print "idle",$7}'
   # 2) 按 LLM → TTS → ASR → gateway 顺序起（最大峰值先起）
   bash scripts/start_qwen3_stack.sh
   sleep 90 && curl -s localhost:8100/health
   free -m | awk '/内存|Mem/ {print "steady",$7}'
   # 3) footprint = idle.Available − steady.Available（MiB）
   # 4) 逐进程 Pss_Anon 可直接读，无需 root：
   for p in $(cat logs/*.pid); do awk '/^Pss_Anon:/{s+=$2} END{print FILENAME,s/1024" MiB"}' /proc/$p/smaps_rollup; done
   ```
3. **验收门**：`footprint ≤ 13,900 MiB` 且 `MemAvailable ≥ 1,500 MiB` 稳态、压测时不低于 1,200 MiB。
4. **不通过的处理**：**不要在 P1 上继续加内存**。按以下顺序关掉 gated 优化（每个都有开关）：TTS packed 权重副本 → LLM prefix KV → ASR 分桶 workspace（保留 active-chunk）。把结论写回本文档 §9。

> [!WARNING]
> 不要拿 orin 的 HWM 当 footprint。`/tmp/nx_results/post_snapshot.txt`（2026-12-15 11:43）四个 `VmHWM` 求和 = 14,406,008 kB = **13.74 GiB**，`pre_mem.txt` 那组是 14.09 GiB —— 这是 `sum of VmHWM`，**含共享库页重复计数，不等于真实 footprint**。必须实测 NX 替代口径。

---

### P1 — 投机重叠（最高 ROI，2–3 天）

**目的**：把 server 的 277.9 ms（NX 471.9 ms）整段藏进端点等待。这是唯一能把 646 → ~395 的动作。

**原理**：端点等待期（355 ms）GPU 是**完全空闲**的。而 `_spec_asr()` 在静音首帧就已发出，**provisional 转写与最终转写是同一段文本**（尾部静音不改变 token）。所以可以：预跑 LLM 首句 + 预合成 TTS 首块，**只算不播**；`turn_end` 到就立即吐 PCM；文本不一致或用户续说就丢弃。

> [!WARNING]
> **P1 有两条硬约束，违反任一条 P1 就是负收益：**
> 1. **TTS worker 是单请求串行的**（`workers/qwen3_tts_server.py:12–15` 写明 one request at a time；`srv.listen(8)` 只是 backlog，`serve_one()` 是同步阻塞）。而 `_tts_stream_clause():1115` 是**每句开一条新 socket**。所以投机合成**必须等上一轮的 TTS 连接已关闭**才能发起——否则投机请求排在别人后面，反过来把真实首句推后。准入条件除 `_active_task is None` 外，必须再加 `self._tts_inflight == 0`（新计数器，进入/退出 `_tts_stream_clause` 时 ±1）。
> 2. **投机请求发出后无法撤回，只能"断开止损"**。断开的代价是服务端当前那块 kernel 要跑完才轮到下一条连接（首块约 70–120 ms）。所以 `DISCARDED` 之后真实首句最坏是 **+120 ms**，这段必须体现在 `spec_waste_ms` 里，不许当作没有。

**改动点**：

0. **先写状态机，再写投机**。`_finalize_user_turn():1004–1006` 是 `self.epoch += 1` → `_cancel_active("new_turn")`，即**最终转写一到 epoch 就变了**。投机 turn 的 LLM/TTS 任务若还带旧的 epoch 自检（`:1062 / :1254 / :1299 / :1370 / :1394`），adopt 的瞬间就会被自己的 `epoch != self.epoch` 判死。所以：
   - **adopt 是"内容交接"，不是"任务交接"**：`SpecTurn` 自己持有 `clause_q` / LLM task / TTS generator，**不注册进 `_active_task`**（注册了就会在 adopt 前被 `_cancel_active` 杀掉）；
   - 采用时**不重跑** `_run_llm_and_tts()`，而是把 `SpecTurn` 当作"第 0 句已完成"的前缀传给它，从第 1 句继续；
   - 四个态必须显式实现并打点：
     ```
     IDLE ──(静音 ≥ VAD_SPEC_TURN_MIN_SILENCE 且 provisional 非空)──> SPEC_RUNNING
     SPEC_RUNNING ──(最终文本归一化相等)──> ADOPTED  ──> IDLE
     SPEC_RUNNING ──(文本不等 / epoch 变 / 用户续说 / barge-in / 超时)──> DISCARDED ──> IDLE
     ```
     `DISCARDED` 必须做三件事：close TTS socket（`_tts_stream_clause` 的 `finally` 会 `shutdown`，服务端下次 write 抛 `BrokenPipeError` 后中止合成，见 `qwen3_tts_server.py:414–441`）、cancel LLM task、清 `pcm_buf`。
1. `_spec_asr()`（`session_orchestrator.py:579`）完成回调里，若满足：
   - `len(provisional_text) > 0` 且不是纯标点
   - `self._silence_frames >= VAD_SPEC_TURN_MIN_SILENCE`（**新开关，默认 12 ≈ 192 ms**）
   - `self.epoch` 未变、无 barge-in、`_active_task is None`
   
   ⇒ 调 `self._start_spec_turn(provisional_text)`，创建 `SpecTurn` 对象（`clause_q` + LLM 生成 task + TTS 合成 task）。
2. `_run_llm_and_tts()`（`:1212`）拆出可复用的 `_drive_clauses(user_text, epoch, t_compute_start, emit: bool)`：
   - `emit=False` 时，PCM 帧写入 `SpecTurn.pcm_buf`（**上限 `SPEC_PCM_MAX_MS=2000`，约 64 KB**），不发 `send_audio`
   - `t_compute_start` 用于内部耗时统计；`t_turn_end` 仍用于对外 metrics，二者分开
3. `_finalize_user_turn()`（`:982`）拿到最终 ASR 文本后：
   - **归一化比对**（去标点/去空格）相等 ⇒ **adopt**：`emit=True`，把 `pcm_buf` 一次性冲刷，metrics 记 `spec_adopt=1`
   - 不相等 ⇒ **丢弃**：`self.epoch += 1`，cancel 所有 spec task，走原路径，metrics 记 `spec_adopt=0`、`spec_waste_ms`
4. `_reset_vad_buffers()` / `_drop_spec()`（`:548`）必须同时清 `SpecTurn`，防泄漏（这里历史上出过"失败一次永久泄漏 1 task"的 bug）。
5. 新开关（默认全开，可回退）：
   ```
   VAD_SPEC_TURN=1                 # 总开关
   VAD_SPEC_TURN_MIN_SILENCE=12    # 触发所需静音帧
   SPEC_PCM_MAX_MS=2000            # 预合成缓冲上限
   SPEC_MAX_CLAUSES=1              # 只预跑首句，不许贪多
   ```

**为什么安全**：
- 预跑期间**不发送任何音频**，用户听不到，最坏情况只是白烧一次 GPU（此时 GPU 本来就空）
- 采用率可用 `spec_adopt_rate` 直接量化；若 <70% 说明端点判定太早，退回只预跑 ASR 不预跑 LLM
- 只预跑 1 句，`SPEC_MAX_CLAUSES=1`，内存与 token 都可控

**验收**：
- `client_ttfa` p50：全部 ≤ 400、真人 ≤ 600（预期 ~385 / ~730）
- `spec_adopt_rate ≥ 0.8`；`spec_waste_ms` p50 ≤ 300
- 误切数不增加；`underrun_margin_ms` p90 ≥ +150 且 min ≥ 0（**n=32 时 p99 就是最大值，无统计意义**；要报 p99 必须 ≥4 轮合并 n≥128）
- ASR/LLM 文本、TTS PCM 与基线逐字节一致（adopt 路径）

**回滚**：`VAD_SPEC_TURN=0`，单 env 即可，无需重编。

---

### P2 — 端点判定三信号融合（1–2 天）

**目的**：真人（`human_real` n=8）陈述句 `endpoint_wait 691.0 → 550~600`；并把"误切=0"的死约束改成"误切可恢复"。

**现状**（`session_orchestrator.py:196–330` + `_smart_endpoint_gate():677`）：
- 快路径：问句 20–23 帧（320–368 ms）、请求 36 帧（576 ms）
- 慢路径：陈述句 44 帧（704 ms），smart-turn `p < VAD_SMART_TURN_P(0.5)` 时延到最多 80 帧（1280 ms）
- smart-turn 在 36 帧（576 ms）提前启动推理，CPU **约 76 ms（实测值，代码里无此常量）**，8 帧 grace 后决策

**问题**：把**最强的信号（ASR 文本/标点）当辅助**，把**最弱的信号（英文语料的声学模型）当主判据**。smart-turn v3.2 是 Whisper-encoder、主要英文训练，中文只有 8 条真人句验证。

**改动**：

1. **文本主判据（新增，优先于 smart-turn）**：`_endpoint_decision()` 已返回 `(frames, trigger)`，扩展为三分类：
   - **强终结**：结尾 `？?！!` 或命中"吗/呢/吧/嘛/呀/啊"等句末语气词 ⇒ 走 20–23 帧
   - **未完成**：结尾命中 `因为/但是/而且/然后/比如说/就是/如果/所以/、/，` 等开放结构 ⇒ 延长到 72 帧，且**不调用 smart-turn**
   - **中性**：其余陈述句 ⇒ 44 帧，可被 smart-turn 延长
   新增开关：`VAD_TEXT_TERMINAL_PUNCT`、`VAD_TEXT_OPEN_PATTERN`、`VAD_TEXT_NEUTRAL_FRAMES=44`
2. **smart-turn 降级为否决票**：只有"说话中"才允许延长；`p` 阈值从 0.5 提到 **0.35**（更保守地延长、更积极放行），并记录每次决策的 `p` 值到日志，便于离线标定。
3. **允许早发 + 快速恢复**：
   - `VAD_EARLY_TURN=1` 已有开关（默认 0），打开后 36 帧即发（576 ms）
   - 补齐"早发后被续说"的恢复路径：`epoch` 自增 + 已播音频 ≤1 句时发送 `interrupt` 状态 + 重新收音频（barge-in 已有 3/3 通过，复用同一路径）
   - 目标：误切后恢复 ≤300 ms，不产生"答非所问的整段回复"
4. **样本扩充（硬要求）**：现有 8 条真人句 + 2 条合成停忘记，撑不起产品决策。必须补到 **≥100 条**，覆盖停顿 300 / 600 / 1100 ms、长陈述、带语气词、方言口音。数据集并入 `bench/acceptance/dataset_v1/manifest.json`。

**验收**：
- 真人陈述 `endpoint_wait` p50 ≤ 600（当前 **691.0**，`speech_kind=human_real` n=8；若只看 `category=real_human_statement` n=5 则是 707.8，两者都要报）
- 100 条上误切（被拆成两轮）**= 0**；`syn_pause_1100` 仍单轮
- 问句路径不变（20–23 帧）

**回滚**：`VAD_TEXT_TERMINAL_PUNCT=""`、`VAD_SMART_CONTINUATION=0`、`VAD_EARLY_TURN=0`。

---

### P3 — 去掉 SIGSTOP，改资源隔离（1–2 天）

**目的**：消除 `SIGSTOP` 带来的脆弱性（`_LlmStopCoordinator` 多 holder、watchdog、`kill -CONT` 前置、PID 校验 `/proc/cmdline` 一整套补丁），并解锁并发。不降 TTFA。

**现状**：`LLM_STOP_EXCLUSIVE=1` 下，每句 TTS 合成期间 `SIGSTOP` LLM 进程。实测有效（TTS 总时长 4956 → 4057 ms，子句余量 −22 → −348 ms），但代价是 LLM 被逐句打断、`tts_first` 里多 31 ms 的在途 kernel 抖动、且**两路并发直接崩**。

**实现顺序（先探针，再改代码；每级都能原地退回）**：

0. **先探针，别先改架构**（0.5 天，只加启动日志）：读 `cudaDeviceGetAttribute(cudaDevAttrMultiProcessorCount)`；试 `cuGreenCtxCreate`（CUDA 12.6 有符号 ≠ Tegra 驱动支持，**Jetson 上未验证，本文不假设可用**）。结果写回 §9，再决定走 1 还是直接走 3。**探针不过就不要写 Green Context 代码。**
1. **CUDA stream priority**（可用，但别期待太多）：TTS 流高优先级、LLM 流低优先级。它只影响 **SM 上的 block 调度顺序**，**不隔离 L2 / DRAM 带宽**；而本轮争用的主因（TTS 总时长 `4956 → 4057 ms`）是带宽与缓存压力，所以这一级是**部分缓解**，不是解决。
2. **SM 上限（Green Context）**：探针通过后才做。即便可用，限的是 SM 并发度，**同样不分配带宽**，仍是部分缓解。
3. **保底（默认就走这条）**：保留 `SIGSTOP`，但改成只暂停"首句"，且**必须等当前 token kernel 落地后再暂停**（消掉那 31 ms 抖动）；同时把 `_LlmStopCoordinator` 的多 holder + watchdog + `/proc/cmdline` PID 校验收敛成单点——那是实现债，不是需求。
4. 无论哪条路径，LLM 必须保持 **领先 1 句**（lookahead=1），不得等 TTS 全部完成才继续生成。

> [!IMPORTANT]
> P3 的目标是**去掉脆弱性 + 解锁并发**，不是提 TTFA。本文**不承诺 P3 带来延迟收益**；它能兑现的只有"两路并发不崩"和"少 31 ms 抖动"。时间紧时 **P3 可整体推迟**，不影响 P1/P2 的收益。

**验收**：`underrun_margin_ms` p90 ≥ +150 且 min ≥ 0（口径同 §1.1）；`t_final` p90 ≤ 5000 或比 Round5 优 ≥100 ms；断音 0；两路并发压测不崩（若做）。

---

### P4 — 首句韵律与回复长度（产品口径，1 天）

**目的**：TTFA 不变，改善"听着是否自然"和"什么时候说完"。

1. **不做 2 字切分**。保留 `CLAUSE_FIRST_MIN_CHARS=3 / MAX_CHARS=5`。
2. **韵律感知切分（可选增强）**：合成第 $i$ 块时把第 $i+1$ 块前 10 字作为 context 传入，让第 $i$ 块以**续接语调**（逗号级）收尾而非句末语调。**前提：P1 已完成**（否则首块多算 50 ms 反而更慢）。
3. **回复长度收敛**：语音场景限制 2–3 句 / ≤15 s 音频。当前 `audio_total` p90 = 17434 ms、`t_final` p90 = 8142 ms，长回复是"什么时候闭嘴"的主要痛点。落点在 system prompt + 后处理截断，需产品 sign-off。
4. **兜底**：TTS 全候选失败时当前只回错误帧、无可听兜底 —— 加一句固定 WAV 兜底（发布级风险，非性能项）。

**验收**：`t_final` p90 ≤ 5000；子句回读 CER 不退化（当前 mean 0.0025 / max 0.0833）；`seams` 无新增。

---

### P5 — 落 NX（1–2 天，最后做）

**顺序不可颠倒**：三个模型各自在 NX 上单独达标 → 才做联排 → 才做系统级。

1. **NX 原生增量编译**（不可搬 orin 产物：glibc 2.35 vs 2.39，`GLIBC_2.38 not found`）：
   ```bash
   cd llm-server     # CUDA_PATH=/usr/local/cuda
   CUDA_PATH=/usr/local/cuda CUDA_HOME=/usr/local/cuda APXINF_CUDA_ARCH=sm_87 \
   APXINF_CUDNN_ROOT=$HOME/.nx16g/cudnn9 CARGO_BUILD_JOBS=2 APXINF_NVCC_PARALLELISM=2 \
   cargo build --release --offline
   cd ../apxinf-unified  # CUDA_PATH=/usr/local/cuda-12.6（两个 target 的 nvcc stamp 不同，别混）
   CUDA_PATH=/usr/local/cuda-12.6 CUDA_HOME=/usr/local/cuda-12.6 APXINF_CUDA_ARCH=sm_87 \
   APXINF_CUDNN_ROOT=$HOME/.nx16g/cudnn9 CARGO_BUILD_JOBS=2 APXINF_NVCC_PARALLELISM=2 \
   cargo build --release --offline -p apxinf-py --features cuda,extension-module,nx-asr-06b
   readelf -V <产物> | grep -o 'GLIBC_2\.[0-9]*' | sort -u   # 必须 ≤ 2.35
   ```
2. **纪律（NX 很脆弱，已掉两次）**：一次只编一个模型；`CARGO_BUILD_JOBS=2`；编译期间**不跑任何 GPU 测试**；监控 `free -m`；`uptime` 显示重启过就要重新核对服务状态。NX 时钟有偏移（曾差 5h36m），读日志先换算。
3. **按 NX 下界重算**：38.44 TOPS INT8 / 19.22 TF BF16 / 102.4 GB/s。**不许拿 orin 的 ms 或占比宣称 NX SOTA。**
4. **联排**：`P0` 的 footprint 报告为准，必要时关 gated 优化，然后跑完整验收。

---

## 5. 验收流程（每个阶段都要跑）

```bash
# orin1 隔离栈（8400–8404），不动生产 8100–8104
export APXINF_ACCEPT_ROOT=/home/wwxq/apxopt/acceptance
bash bench/acceptance/run_round_orin.sh round6_p1_spec \
    VAD_SPEC_TURN=1 SPEC_MAX_CLAUSES=1
# 产物：results/round6_p1_spec/{summary.md,results.json,resources.json,barge.json}
# 对比：python3 bench/acceptance/compare_rounds.py <old> <new>
```

**每个阶段必须同时贴出的 6 个数**：`client_ttfa`(p50/p90)、`endpoint_wait`、`server_ttfa`、`underrun_margin`(p50/p99)、`t_final`(p50/p90)、`spec_adopt_rate`。
缺任何一个都算没有验收。

---

## 6. 回滚矩阵

| 阶段 | 回滚动作 | 是否需重编 |
|---|---|---|
| P1 | `VAD_SPEC_TURN=0` | 否 |
| P2 | `VAD_TEXT_TERMINAL_PUNCT=""` + `VAD_SMART_CONTINUATION=0` + `VAD_EARLY_TURN=0` | 否 |
| P3 | `LLM_STOP_EXCLUSIVE=1`（回到 SIGSTOP） | 否 |
| P4 | `CLAUSE_FIRST_MIN/MAX_CHARS=3/5` + 关闭 context 传递 | 否 |
| P5 | 从 `/home/wwxq/.nx16g/backup_sota_20261215/` 恢复旧 lib/binary/scripts | 否 |

> 所有阶段都必须能在**不改代码**的前提下回退。这条是硬约束，任何改动做不到就重新设计。

---

## 7. 已知坑（写代码前必读）

1. `VAD_CONTINUATION_FRAMES` / `VAD_REQUEST_ENDPOINT_FRAMES` / `VAD_SMART_*` **不在** `scripts/start_qwen3_stack.sh` 里，走代码默认（44 / 36 / 开）。改默认值要同时改脚本，否则 A/B 会误判。
2. `CLAUSE_FIRST_MIN_CHARS` 代码默认 **6/24**，脚本覆盖成 **3/5**。直接跑 worker 不读脚本时行为不同。
3. `VAD_ASR_EXTEND_NONTERMINAL` 代码默认 `1`、脚本默认 `0`。Round5 走的是脚本口径。
4. 两个 target 的 nvcc stamp 不同（LLM 用 `/usr/local/cuda`，`apxinf-py` 用 `/usr/local/cuda-12.6`），`CUDA_PATH` 指错会触发 62 个 `.o` 全量重编。
5. `SIGSTOP` 状态下进程不响应 `SIGTERM`，停服务前必须先 `kill -CONT`（`stop_one()` 已修，新脚本照抄）。
6. ASR 单请求 ≤30 s；`VAD_MAX_SPEECH_SECONDS=28` 是对齐这个上限的保护，别动。
7. 历史随机漏 EOS 风险仍在（本轮 49/49 通过）。长期监控 `complete=False`。

---

## 8. 不要做的事（重复一遍，因为很容易被"顺手优化"带偏）

- ❌ 首句 2 字
- ❌ 继续压 ASR 延迟（当前 0 收益）
- ❌ 用"≥80% 理论带宽"当验收门
- ❌ 在 P1/P2 之前做并发改造
- ❌ 在 NX 上边编译边跑测试
- ❌ 把 orin 的 ms / 占比写进 NX 结论

---

## 9. 阶段结论记录（执行者填）

| 阶段 | 完成日期 | footprint | client_ttfa | endpoint_wait | underrun p99 | t_final p90 | 结论 |
|---|---|---:|---:|---:|---:|---:|---|
| P0 | | | | | | | |
| P1 | | | | | | | |
| P2 | | | | | | | |
| P3 | | | | | | | |
| P5 | | | | | | | |

---

## 附录 A：证据文件

| 内容 | 路径 |
|---|---|
| Round5 验收（最新基线） | `/tmp/wt-int/bench/acceptance/results/round5_smart44/` |
| Round3 / Round4 对照 | `.../results/round3/`、`.../round4_ep44/` |
| E2E 编排报告 | `/tmp/wt-int/REPORT_E2E_SOTA.md` |
| 三模型报告 | `/tmp/wt-int/REPORT_{LLM,TTS,ASR}_SOTA.md` |
| NX 三管线实测原始 | `/tmp/nx_results/e2e_opt.txt`、`e2e_baseline_nx.txt` |
| NX 部署/回滚 | `/home/wwxq/.nx16g/backup_sota_20261215/` |
| 内存口径踩坑 | `.../28168a3b-.../nx-ledger.md` §1、本仓库 `HANDOVER.md` §5 |
