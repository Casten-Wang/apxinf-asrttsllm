# 语音三管线最终优化执行方案 v2（2026-12-16）

> 交接对象：负责改代码的会话/工程师。**本文只写"确定要做的事"和"为什么"，不写愿景。**
> 前提：**不换模型、不做 int4、不降低质量**。每个改动都要带 env 开关，能一条命令回滚，不回编译。
> 代码基线：`/tmp/wt-int`（`opt/int`，HEAD = `51d3bc6` + `2d0e11e` + `c7e50a4`/`b1ba8e5`/`1e368bc`）。生产 `main` 仍在 `4e141e8`。
> 本文所有行号、默认值、实测数字都经过二次核对；凡未能核到的，文中明确标注"未核到"。

---

## 0. v1 → v2 改了什么（必读，含被推翻的结论）

三个只读子 agent 独立审过 v1：代码事实、数据出处、系统架构。下面是**改了结论**的部分，不是措辞调整。

| # | v1 的说法 | 实际情况 | 影响 |
|---|---|---|---|
| 1 | "ASR 完全不在关键路径，压 ASR = 0 收益" | **错**。`asr_wait≈0.5ms` 只说明 ASR 在 `turn_end` **之前**完成；强终结路径的 `turn_end` 本身≈ASR 完成时刻（`max(20 帧=320ms, 16+asr_ms)`）。ASR 121–502ms ⇒ 它决定了 16/32 条回合何时能发 | 优先级变了，见 §2.2、§P2 |
| 2 | "P1 把 278ms 整段藏掉，646 → ~395" | **只对一部分回合成立**。余量 = `endpoint_wait − 16 − asr_ms`；强终结回合余量≈0。逐条估算：**均值 704→591（−113ms，22/32 受益），p50 653→~580** | 目标值下调，§2.2 给了逐条表 |
| 3 | `underrun_margin = produced − consumed` 新埋点 | **重复且会打架**。仓库已有 replay 口径：`analyze_acceptance.py` 用 `arr+20ms` 重建 `play_end`、算 `gaps` 与 `clause_margins.arrival_margin_ms`（Round5 `n_items_with_gaps=0`）。并存会永远对不上账 | 删掉新口径，直接验收 replay |
| 4 | 验收门 `underrun p99 ≥ +300` | **算不出来**。`pcts()` 只产 `n/mean/min/p50/p90/max`，无 p99；n=32 时 p99 就是 max | 改成 `n_gaps_ge_50 = 0` + `min_arrival_margin ≥ +80ms` + N≥200 |
| 5 | P1 在 `_finalize_user_turn` 里做 adopt | **那里没有最终文本**。文本来自 `await spec_task`，发生在 `_run_full_turn` 内、`t_turn_end` 之后（`:991` 摘出 → `:1032` 建 task → `:1047` await） | adopt 点改到 `_run_full_turn` |
| 6 | P3 第 2 项"Green Context 限 SM" | **Orin 上不可用**：green context 要求 compute capability ≥ 9.0，Orin 是 sm_87。stream priority 只影响 block 发射顺序，不分配 L2/DRAM 带宽 | 降级为"15 行探针 + 写结论"，不排工期 |
| 7 | 未提 TTS 单连接 | `workers/qwen3_tts_server.py:12–15` 写明 one request at a time，`main()` 同步跑 `serve_one` | 投机必须先过"无在途 TTS"准入 |
| 8 | 未提 `LLM model` 全局锁 | `llm-server/src/main.rs:68` `Mutex<LoadedModel>`，`:315` 整段生成持锁；SIGSTOP 停的正是持锁线程 | 预跑期间禁止 pause，见 §P1.4 |
| 9 | 未提客户端 epoch bug | `web/index.html:115` `currentEpoch` 模块级只初始化一次，`stopCall()` 不重置；`:143` 按 `epoch !== currentEpoch` 丢帧 | **同一页面第二次通话会没声音**。既有 bug，见 §B0 |
| 10 | `SPEC_PCM_MAX_MS=2000 ≈ 64KB` | 24kHz×s16×2s = **96,000 B** | 缓冲上限改用字节表达 |

> [!IMPORTANT]
> 第 1、2 条是被**逐条实测数据**推翻的，不是评审意见。24 页结论里只有这两条会改变你排期，其余都是实现细节。

---

## 1. 口径（先统一，否则后面全是争议）

### 1.1 四个目标

| 指标 | 定义 | 现状（Round5 / orin1） | 目标 |
|---|---|---|---:|
| **TTFA** | 用户最后一字 → 客户端收到首帧 PCM | 全体 p50 646.3（`speech_kind` n=32）/ 真人 896.5（n=8） | P1 后 **p50 ≤ 600、均值 ≤ 620**（非 400，见 §2.2） |
| **断音** | 已排程播放头是否被追平 | Round5 `n_items_with_gaps = 0`、`max_gap_ms = 0` | **保持 0**；`min_arrival_margin ≥ +80ms` |
| **t_final** | 用户最后一字 → 最后一句音频发完 | p50 3886.9 / p90 8142.0 | p90 ≤ 5000 |
| 打断 ACK | 用户开口 → 网关回 ack（**≠ 播放停止，后者从未测过**） | 183.9 ms（E2E 口径） | ≤ 300 ms |

> [!NOTE]
> 只管 TTFA 会做出错决策。**首句是延迟问题，其余是"生产速率 vs 播放速率"问题**。
> 判据：`Σ_{i≤k} P_i ≤ Σ_{i≤k} A_i − M`；实测 RTF 0.40（生产比播放快 2.5×），保证金会自动累积，要守的是"不为负"。

### 1.2 四条不能混的口径

1. **内存**：`nvmap + Pss_Anon` 是唯一诚实口径，**RSS 已含 nvmap，不可相加**。NX 无免密 sudo ⇒ 用 `MemAvailable(停服务) − MemAvailable(四服务稳态)`，标注 `[NX 替代口径]`。
2. **延迟**：`client_ttfa = endpoint_wait + server_ttfa`。两组配置**不可直接比**：
   - NX 12-15 实跑：`604.0 = 132.1(反推，未直接埋点) + 471.9`
   - orin Round5：`619.1 = 322.4 + 295.4`（orig_weather）
   - ⚠️ 旧轮 `ACCEPTANCE_REPORT.md` 的 `617.8 = 322.8 + 293.6` 是 Round3/round0 口径，**别拿来对比**
   - 归一化后 NX server 段是 orin 的 **1.6×**（471.9/295.4），从未"回退"
3. **下界**：只允许用理论下界算"还差多少"，不许当验收门。
   - orin1：理论 204.8 GB/s，实测 read **178.0** / copy 172
   - NX：理论 102.4 GB/s，实测 read **100.2** / copy 89
   - INT8 TOPS 在四份报告里**无实测出处** ⇒ 本文不做任何验收或百分比引用
4. **分组**：一律用 `summary.md` 原生 `speech_kind`（全体 32 / normal 30 / `human_real` 8）。凡引用按 `category` 重算的数（如 `real_human_statement` n=5），**必须标 n**，否则会把"真人"悄悄缩成 5 条陈述句。

### 1.3 新增硬要求：把实际 env 落盘

Round5 的 `endpoint_trigger` 是 `asr_strong_endpoint(silence=20/22/23)`，而 `scripts/start_qwen3_stack.sh:81` 写的是 `VAD_ASR_EARLY_MIN_FRAMES=8`。**说明验收不是用这个脚本起的**，两套启动器 env 不同。

⇒ 从这一轮开始，每次验收必须把 `env | grep -E '^(VAD|CLAUSE|LLM|SMART|TTS)_' | sort` 存进结果目录 `env.txt`。**没有 `env.txt` 的 run 一律不参与 A/B。**

---

## 2. 关键路径真相（用逐条数据重写）

### 2.1 三条路径，三种瓶颈

Round5 逐条（`results.json`，n=32，按 trigger 分组）：

| 路径 | trigger | 条数 | `endpoint_wait` 实测 | 真正决定 turn_end 的东西 |
|---|---|---:|---|---|
| 强终结（问句/问候/`？?`） | `asr_strong_endpoint` silence 20–23 | **16** | 227–362 | `max(20 帧 = 320ms, 16 + asr_ms)`；`asr_ms` 121–502 |
| 请求（`请/帮我/查一下…`） | `asr_request_endpoint` 36 | **8** | 515–580 | 固定 36 帧 = 576ms |
| 陈述（smart-turn 放行） | `smart_turn_complete` 44 | **8** | 131–740 | 固定 44 帧 = 704ms |

判据代码：`_endpoint_decision():631`、`min_frames = max(vad_hangover, asr_early_min):641`、静音分支 `:940–958`。
**关键**：静音到 `hangover(12)` 后若 `spec_task` 未完成，代码落回 `continuation_frames(44)`（`:953`）——所以"把强终结阈值压到 12 帧"不能单独做，ASR 慢了反而跳到 704ms。**这两件事是耦合的。**

### 2.2 编排能拿多少（逐条估算，不是拍脑袋）

余量 = `endpoint_wait − 16ms(首个静音帧启动 ASR) − asr_ms`。只有余量 > 0 的回合，P1 才藏得住 server 段。

```
现状：client p50 652.9 / p90 919.7 / mean 704.5（本组 32 条重算；summary 口径 p50 646.3，差在分位插值）
P1 后：client p50 ~580   / p90 ~756   / mean 591   （−113ms，22/32 条受益）
```

分档（估算，方法可复算）：

| 路径 | 条数 | 余量 | P1 后 |
|---|---:|---|---|
| 强终结 | 16 | **≈0（0–153ms）** | 基本不变 |
| 请求 | 8 | 122–331ms | −120~−330ms（多数可整段藏掉） |
| 陈述 | 6 | 190–384ms | −190~−256ms（基本整段藏掉） |

> [!WARNING]
> 一条样本（`real_wenet_aishell`，`endpoint_wait 130.7` / `asr_ms 177.3`）与公式不一致（按公式 `asr_wait` 应为 ~63ms，实测 0.9ms）。**该条不计入收益估算**，也说明"`t_last_speech_rel_ms` 的标注口径"本身是变量——这也是为什么 §1.3 要求把 env 与标注一起落盘。

### 2.3 于是优先级变了

| 手段 | 现实收益 | 代价 | 结论 |
|---|---:|---|---|
| **P1 投机重叠** | **−113ms 均值**（22/32 回合） | 2–3 天，纯异步改造 | **做，最高 ROI** |
| **ASR 321 → 200ms** | 强终结 16 条 **−100~120ms**（需同时把 20 帧下限降到 12，§P2） | 另一条线，已在做 | **继续做，但必须和 P2 一起收** |
| 模型侧（LLM ttft / TTS first） | −30~50ms（5%–8%） | 全部 kernel 工作 | 按"保证金/t_final/腾 GPU"计价，不按 TTFA |
| 端点阈值硬压 | 单做 ≈ **0 或负** | — | 必须与 ASR 提速联动 |
| 首句切 2 字 | −33~66ms | 切在词中间 | **不做** |

**一句话**：TTFA 的大头是"端点窗口 + ASR"这一对耦合项，其次是 server 段的隐藏；模型 SOTA 只值 30–50ms。

---

## 3. 明确不做（附否决依据）

| 手段 | 账面 | 否决依据 |
|---|---:|---|
| 首句切 2 字 | −33~66ms | 省的是重叠收益的 1/8，且会切在词中间（"我无法获取"→"我无"/"法获取"） |
| 把 `epoch` 拆成 `turn_id` 全量重构 | — | 见 §P1.2 方案 A：**不需要**改 epoch 语义就能 adopt，代价是 spec 必须零副作用 |
| Green Context 限 SM | 0 | Orin = sm_87 < CC 9.0，`cuGreenCtx*` 返回 `CUDA_ERROR_NOT_SUPPORTED` |
| CUDA stream priority 当资源隔离 | ≈0 | 只影响未驻留 block 的发射顺序，不分配带宽、不能抢占已驻留 block |
| 追"每 kernel ≥80% 理论带宽" | — | Jetson 实测 178/204.8 = 87%，M=1 的 launch/sync 开销不可消除 ⇒ 该门永不通过 |
| 单独把 `VAD_ASR_EARLY_MIN_FRAMES` 调 8 | 0~负 | ASR 未完成时落回 44 帧（`:953`），强终结 320ms → 704ms |
| LLM/TTS 全并发改造（先于 P1/P3） | 55–140ms | TTS 总时长是 LLM 的 4.2×，并发被 22% 争用膨胀吃掉，净收益 2–3% |
| `VAD_HANGOVER_FRAMES` 降到 8/10 | −60ms | Round4 已证伪：200/160ms 停顿被误切（P0=2） |

---

## 4. 执行顺序

```
B0（客户端 epoch bug）→ P-1（口径对齐）→ P0a（埋点）→ P1（投机重叠）→ P2（端点×ASR 联动）
                                                        ↘ P0b（NX 联排内存，只阻塞 P5）→ P5
                                              P3（去 SIGSTOP，可推迟）   P4（产品口径，截断规则需先冻结）
```

### B0 — 客户端 epoch 未复位（0.5 小时，先修）

**事实**：`web/index.html:115` `let currentEpoch = 0` 是模块级变量，只在页面加载时初始化；`stopCall():255–270` 只关 `ws/audioCtx`，**不重置 `currentEpoch`**；`:221–223` 只在 `msg.epoch >= currentEpoch` 时上调，**永不下降**；`:143` `if (epoch !== currentEpoch) return` 直接丢帧。

**后果**：同一次页面会话里第二次通话，服务端 epoch 从 0 重新计数，客户端仍停在上一轮的 5~7 ⇒ **文字正常、完全没声音**。

**改动**：`startCall()` 里 `currentEpoch = 0; playHead = 0;`。这条与 P1 无关，但 P1 会让 epoch 跳变更频繁，**先修掉再谈 A/B**。

### P-1 — 口径对齐（0.5 天，零代码）

1. 统一启动器：`run_round_orin.sh` 与 `start_qwen3_stack.sh` 的 `VAD_*` 必须一致，或**显式**在 run 里固化（推荐后者：验收脚本自己 export 全套，不依赖 start 脚本）。
2. 每次 run 落盘 `env.txt`（§1.3）+ `dataset manifest` 的 `t_last_speech` 口径说明。
3. 用 Round5 同集重跑一次 **纯基线**（`VAD_SPEC_TURN=0`），确认 `client_ttfa p50` 与 646.3 的偏差 ≤2%。偏差大就说明前面某轮的 env 写错，**先别动代码**。

### P0a — 埋点（0.5 天，只读 + 加日志；阻塞 P1）

**目标**：让"断音"和"`spec_adopt_rate`"能从文件里算，不从 WS 里猜。

1. **断音：不要新增口径**。直接用 `bench/acceptance/analyze_acceptance.py` 已有的 replay：
   - `gaps` / `max_gap_ms` / `n_gaps_ge_30|50|100`（`:327–345`，已含客户端 `arr + 20ms` 起播偏移）
   - `clause_margins[].arrival_margin_ms`（`:370–386`，负值 = 真断音）
   - 可选加一个 `min_arrival_margin_ms` 汇总字段，不做新定义。
2. **若要在 worker 侧看实时余量**：`workers/qwen3_tts_server.py:192–206` 的 `state["play_end"]` 就是客户端播放头（首帧 `now+0.020+dur`，后续累加），`min(play_end − now)` 写进 `[q3tts]` 摘要（`:384/:397`）即可。**这是交叉验证，不是验收口径。**
3. **严禁** `produced_ms += 80`：`STREAM_FRAMES=1` 只决定**首个** emit 窗口（1920 样本 = 80ms），之后倍增到 16 帧上限（~1.33s/块）；且前导静音裁 0.2–0.7s、尾部静音扣留丢弃（`:289–315`）。要算就按字节：`bytes/2/24000*1000`。
4. **metrics 落盘**：现在 metrics 走同一条 WS（`send_json` 吞异常 `:350–355`、`_send_json_bg` 静默丢弃 `:357–361`），采样缺失发现不了。加 `seq` 单调字段，每回合一行 JSONL 落盘，**验收从文件算**。
5. 新计数器：`_tts_inflight`（进入/退出 `_tts_stream_clause` ±1）、`_spec_state`（§P1.2 的五态）。

**验收**：一次基线 run 能产出 `env.txt`、`metrics.jsonl`、`gaps` 三件套，且 `n_items_with_gaps` 与 Round5 一致（=0）。

### P0b — NX 联排内存（并入 P5 前置，不阻塞 P1）

**目的**：确认"三模型 SOTA + Round5 网关"能否同时在 NX 15.28 GiB 常驻。**只阻塞 P5。**

```bash
# 1) 停全部服务，静置 60s
sudo systemctl stop        # 或 stop_all.sh
free -m | awk '/内存|Mem/ {print "idle",$7}'
# 2) 按 LLM → TTS → ASR → gateway 顺序起（最大峰值先起）
bash scripts/start_qwen3_stack.sh
sleep 90 && curl -s localhost:8100/health
free -m | awk '/内存|Mem/ {print "steady",$7}'
# 3) footprint = idle.Available − steady.Available（MiB）
# 4) 逐进程 Pss_Anon（无需 root）
for p in $(cat logs/*.pid); do awk '/^Pss_Anon:/{s+=$2} END{print FILENAME,s/1024" MiB"}' /proc/$p/smaps_rollup; done
```

**门**：`footprint ≤ 13,900 MiB` 且稳态 `MemAvailable ≥ 1,500 MiB`、压测不低于 1,200 MiB。
**不通过**：按 `TTS packed 权重副本 → LLM prefix KV → ASR 分桶 workspace` 顺序关 gated 优化（都有开关），结论写 §9。

> [!WARNING]
> 不要拿 orin 的 HWM 当 footprint：`/tmp/nx_results/post_snapshot.txt`（12-15 11:43）四个 `VmHWM` 求和 = 14,406,008 kB = 13.74 GiB，是 `sum of VmHWM`，含共享页重复计数。

### P1 — 投机重叠（2–3 天，最高 ROI）

#### P1.1 目的与预期

把 server 段藏进端点等待的**剩余窗口**。**预期不是 646→395**，而是：

```
均值 704.5 → ~591（−113ms）   p50 652.9 → ~580   受益回合 22/32
```
强终结回合（16 条）余量≈0，**不要指望它们变快**；它们的瓶颈是 §P2。

#### P1.2 设计：零副作用影子预跑（方案 A）

**为什么不用评审建议的 "拆 `turn_id` / 不递增 `epoch`"**：那要同时改 gateway 的 epoch 语义、客户端丢帧逻辑和重连语义（`web/index.html:143/221`），收益一样但风险面大得多。真正让 adopt"物理上不可能"的，是 **spec 路径调用了会按 `self.epoch` 自检的公共函数**（`send_audio` `:367`、`tts_consumer` `:1254`）。只要 spec **不调用它们**，epoch 就不需要动。

**方案 A 三条铁律**：
1. spec 阶段 **不调 `send_audio`**、不发任何 PCM、不写 `self.history`、不写任何 `self._*` 状态。PCM 只进 `SpecTurn.pcm_buf`。
2. spec 存活性判定**不用 epoch**，用对象身份：`alive = (self._spec is spec)`。所有 `epoch != self.epoch` 的自检在 spec driver 内替换为这个判断。
3. adopt 由**正式 turn** 完成：`_run_full_turn` 拿到 ASR 文本后，把 `pcm_buf` 用**新 epoch** 发出去，并从第 1 句继续。spec 的 PCM 只是字节，与 epoch 无关。

**唯一发起点**：`_launch_spec()`（`:777`，静音帧驱动、单一入口）。
**禁止**从 `_on_spec_done`（`:729`）回调里发起 —— 那里 `create_task(_early_finalize_guard)` 是延迟执行的，同一 tick 内 `_active_task is None` 恒为真；而 `_launch_spec()` 又是在 `_process_frame` 里**先于** finalize 判定被调用的（`:905` 早于 `:917`），从回调发起必然双跑。

**adopt 判定点**：`_run_full_turn` 内 `await spec_task` 之后（`:1047` 附近）。此时才有最终文本，`asr_wait` 实测 ≈0.5ms，不影响 TTFA。

#### P1.3 五态机与不变式

```
S0 LISTEN
  └─(静音帧 ≥ VAD_SPEC_TURN_MIN_SILENCE(8) ∧ spec_task 完成 ∧ 文本非空
     ∧ _active_task is None ∧ !_early_fin_scheduled ∧ _spec is None ∧ _tts_inflight==0)→ S1
S1 SPEC_RUNNING        # LLM 首句生成中（影子 history）
  ├─(首块 PCM 入 buf 或 buf 满)→ S2
  └─(任一丢弃条件)→ S4
S2 SPEC_READY          # 首句音频就绪
  ├─(正式 turn 拿到文本且 turn 身份未变)→ S3
  └─(任一丢弃条件)→ S4
S3 ADOPTED   # LLM 流继续复用，不重开；PCM 用新 epoch 发出
S4 DISCARDING # await 子任务收尾 + 关 socket；完成后才允许回 S0
```

**五条不变式**（启动时 `assert`）：
1. S1/S2 期间 `_active_task is None`；
2. 任意时刻至多一个 `SpecTurn`；
3. 进 S3 **不递增 epoch**；
4. S4 未完成前禁止 S0→S1；
5. `_spec` 不注册进 `_active_task`，但**必须**登记进 `_bg_tasks`，否则 `close()` 兜不住。

**五个丢弃点（全都要能触发 S4）**：语音回潮（`:868` 已有 `_drop_spec`）、`reset` 控制帧（`:411`，**现在只调 `_reset_vad_buffers`，不碰 spec**）、blip 丢弃（`:995–1002`）、`max_speech_len`（`:893`）、`close()`（`:335`）。

**闸门改造**：`_drop_spec()` 现在是 **sync**（`:548`），只 `.cancel()` 不 await ⇒ 子任务的 `finally`（关 TTS socket）何时跑不确定，而 TTS worker 是**单请求串行**，后果是"丢弃一次 spec = 下一轮首句排在旧请求后面"，比不预跑更慢。

⇒ 改 `async def _drop_spec(self, timeout=0.2)`，内部 `await asyncio.wait({...}, timeout)`；spec 子孙任务用 `asyncio.TaskGroup` 级联取消。
⇒ `_reset_vad_buffers()` 里补 `schedule_drop()`（或三处调用点分别补：`:411` reset、`:995` blip、`:897` max_speech_len）。

#### P1.4 两条硬约束（违反即负收益）

> [!WARNING]
> **① TTS 单连接**：`workers/qwen3_tts_server.py:12–15` one request at a time，`main():414–417` 同步 `serve_one`，`listen(8)` 只是 backlog。准入必须含 `_tts_inflight == 0`。会话被丢弃时靠关 socket 让 worker 在下次 write 抛 `BrokenPipeError`（`:433`）中止——代价是**当前那块 kernel 还要跑完**（首块 ~70–120ms），所以丢弃路径最坏 `+120ms`，必须计入 `spec_waste_ms`。

> [!WARNING]
> **② LLM 全局锁 + SIGSTOP**：`llm-server/src/main.rs:68` `model: Mutex<LoadedModel>`、`:315` 整段生成持锁。`LLM_STOP_EXCLUSIVE=1` 时 `SIGSTOP` 停住的正是持锁线程 ⇒ spec 的 LLM 流会**无界阻塞**，adopt 后也未必还活着（`aborted` 在写失败时置位）。
> ⇒ 写死：**spec 生成阶段禁止持有 pause**；pause 只允许出现在 S2 且无 pending HTTP 请求时；`LLM_STOP_WATCHDOG_S=2.0` 必须小于 spec 窗口上界。
> ⇒ `_LlmStopCoordinator` 的 holder 是 `f"session-{id(self)}"`（`:197`），CPython 会复用 `id` ⇒ 两个 session 同 holder 时 `release()` 会把别人的 hold 一起释放（隔离静默失效，`:92–109`）。**改 `uuid4`，并加 `hold_count` 断言日志。**

#### P1.5 影子 history

`_run_llm_and_tts()` 第一行就 `self.history.append({"role":"user"})` 并 `_trim_history()`（`:1220–1223`），后者会**真删**旧消息（`:1207–1210`）。spec 复用同一函数 ⇒ 丢弃后 user 消息重复、被 trim 的上下文无法恢复；adopt 后又追加一次。

⇒ spec 阶段用 `shadow = copy.deepcopy(self.history)`，在 shadow 上跑；**commit 时 `self.history = shadow`**，assistant 消息只在 commit 写。不写这条，"文本与基线逐字节一致"这条验收不可能通过。

#### P1.6 文本比对的真相

正常路径里 `_run_full_turn` await 的就是那个 `spec_task`，最终文本就是 provisional 文本（同一对象）⇒ **比对恒真，是安全网幻觉**。真正会不一致的场景（中途续说）那时 spec 已被 `_drop_spec` 清空，也不该 adopt。

⇒ 删掉"归一化比对"作为主判据，改成显式前置条件：`spec is self._spec ∧ not cancelled ∧ turn 未变 ∧ 期间无语音回潮`。
⇒ 但要堵两个"相等"的口子：`_spec_text()` 对 cancelled/异常 task 返回 `""`（`:719–720`）；纯标点归一化后全部归零（`:628`）。⇒ adopt 断言 `norm != "" and len(norm) >= 2`，`SpecTurn` 存 `norm_hash` 而非裸文本。
⇒ `spec_adopt_rate` 定义改成 **"被采纳的回合 / 触发过预跑的回合"**，否则这个数没有信息量。

#### P1.7 开关与缓冲

```
VAD_SPEC_TURN=1                 # 总开关，=0 即完全回退
VAD_SPEC_TURN_MIN_SILENCE=8     # 触发所需静音帧
SPEC_PCM_MAX_BYTES=96000        # 2000ms @24k s16 ⇒ 96,000 B（不是 64KB）
SPEC_MAX_CLAUSES=1              # 只预跑首句
```
`SPEC_PCM_MAX_BYTES` 用字节表达、与 `TTS_STREAM_SR` 解耦。

#### P1.8 验收

- `client_ttfa`：p50 ≤ 600、均值 ≤ 620（est. 580 / 591）；**分 trigger 报**，强终结组不得退化
- `spec_adopt_rate ≥ 0.8`；`spec_waste_ms p90 ≤ 300`
- `n_items_with_gaps = 0`、`min_arrival_margin ≥ +80ms`（replay 口径）
- adopt 路径 PCM 与基线逐字节一致；`history` 与基线逐 token 一致
- 首轮 warmup ≥3 轮剔除后再统计（KV 冷、TTS 未预热、`asr_raw_pcm` 可能还在 JSON 回退 `:565`）

**回滚**：`VAD_SPEC_TURN=0`，单 env，不重编译。

### P2 — 端点 × ASR 联动（1–2 天；**只做联动，不做早发**）

#### P2.1 现状（按代码实际，不按 v1 的写法）

| 项 | 实际值 | 出处 |
|---|---|---|
| `vad_hangover_frames` | 12（192ms） | `:196`，脚本同 |
| `asr_early_min_silence_frames` | **代码默认 20**；`start` 脚本写 8 | `:239`、`scripts:81` |
| `min_frames = max(hangover, early_min)` | 20（Round5 实际）→ 320ms | `:641`，由 trigger `silence=20` 反推 |
| `continuation_frames` | 44（704ms） | `:260` |
| `request_endpoint_frames` | 36（576ms） | `:272` |
| `smart_launch_frames` / `smart_grace` / `smart_extend_max` | 36 / 8 / 80 | `:299/:302/:289` |
| `VAD_EARLY_TURN` | **0**（关） | `scripts:79` |
| `VAD_ASR_EXTEND_NONTERMINAL` | 脚本 0 / 代码 1 ⇒ Round5 **关** | `scripts:83`、`:242` |
| `VAD_ASR_TERMINAL_PUNCT` | 脚本 `？?`（缺 `！`）/ 代码 `？?！!` | `scripts:82`、`:249` |
| smart-turn 推理 | CPU 实测 ~76ms（**不是代码常量**） | `:611` 的 `[prof] endpoint_done` |

**已经被误判的地方**：v1 写"`VAD_EARLY_TURN=1` 后 36 帧即发"。实际 `endpoint_frames` 只用于"是否**启动** smart-turn"（`:797`），真正 finalize 的是 `early_turn ∧ _endpoint_complete ∧ p ≥ VAD_EARLY_TURN_P(0.6) ∧ silence ≥ VAD_EARLY_TURN_MIN_SILENCE_FRAMES(2)`（`:917–926`），最早 ≈ 576 + 76 ≈ 650ms，**且完全不看文本**。开关名应理解为 `VAD_SMART_EARLY_TURN`。

#### P2.2 只做一件事：把"固定帧数"换成"ASR 完成即发，下限 hangover"

**问题**：强终结路径现在是"等 20 帧"，而这个数的唯一理由是"让 ASR 来得及"。东等西等：ASR 121ms 的回合白等 200ms；ASR 502ms 的回合又被迫落回 44 帧（`:953`）。

**改法**（`_endpoint_decision()` 与静音分支，约 30 行）：

```
强终结且 spec_task 已 done          → 立即 finalize（≥ hangover 12 帧）
强终结且 spec_task 未 done          → 等到 done 或 VAD_STRONG_MAX_FRAMES(=32)，不许落 44
陈述/请求                           → 逻辑不变
```
新增开关：`VAD_STRONG_ASR_GATED=1`、`VAD_STRONG_MAX_FRAMES=32`。

**为什么这样才对**：单独把 `EARLY_MIN_FRAMES` 调 8 会把 ASR 慢的回合推到 704ms（§3 已否决）；而 `MAX(12, asr_done)` 在 ASR 快时立刻发、慢时最多等到 512ms，**两头都不退化**。

> [!IMPORTANT]
> 这条改动的收益**依赖 ASR 提速**。ASR 停在 321ms 时，强终结组从"20 帧"变"ASR 完成"，期望收益只有 ~15ms；ASR 到 200ms 时才有 −100~120ms。所以 **P2 与 ASR 那条线共用一张验收单**，不要各自声称收益。

#### P2.3 文本判据：不要新增并行词表

`_endpoint_decision():631` 已经有四档：soft 标点延长、strong（`？?`/`！!`/句末语气词/问候全匹配）、request cue（`请/帮我/查一下/…`）、默认 continuation。v1 提议的 `VAD_TEXT_OPEN_PATTERN` 会与 `VAD_ASR_SOFT_PUNCT + VAD_ASR_EXTEND_MAX_FRAMES` 形成两套重叠机制。

⇒ 不新增词表。只做两件小事：
1. 把 `VAD_ASR_EXTEND_NONTERMINAL` 的语义从"标点"扩到"标点 + 结构词"（一个机制一个开关）；
2. 每次决策把 `(trigger, limit, p, silence)` 打进日志，便于离线标定 `VAD_SMART_TURN_P`。

**smart-turn 只保留否决权**：`smart_continuation` 已只作用于 `vad_continuation`（`:686`），别再扩大它的作用域。中文只有 8 条真人句验证过它，撑不起主判据。

#### P2.4 早发（revoke）本期不做

"早发后被续说"的缺口**不在 epoch，在协议层**：早发时 `asr_final`、`state=thinking`、`llm_delta`、`tts_clause`、PCM 都已下发，撤销要新增 `turn_revoke`（带 turn 身份）+ 客户端撤回气泡 + `stopPlayback()`，而现有 `barge_in` 只在 `had_active` 时补发（`:390–403`）。工作量 3–4 天，**不在本期**。

#### P2.5 验收

- 强终结组 `endpoint_wait` p50 ≤ 260ms（现在 320，前提 ASR ≤ 250ms）；`client_ttfa` 同组 ≤ 560
- 陈述 `endpoint_wait` p50 ≤ 600（当前 691.0，`speech_kind=human_real` n=8；若看 `category=real_human_statement` n=5 是 707.8，**两个都要报**）
- **误切 = 0**，样本 ≥100 条（现在 8 条真人 + 2 条合成，撑不起决策；语料从**第 0 天并行**启动，不在 P2 里等）
- 问句/请求路径的 trigger 分布不变（不允许偷偷落回 44 帧）

**回滚**：`VAD_STRONG_ASR_GATED=0`（回到固定 20 帧）。

### P3 — 去掉 SIGSTOP（1–2 天，**可整体推迟**）

**目的**：去脆弱性、解锁并发。**不承诺 TTFA 收益。**

0. **先探针，别先改架构**（0.5 天）：`cuDeviceGetAttribute(CU_DEVICE_ATTRIBUTE_GREEN_CONTEXT_SUPPORTED)` + 试 `cuGreenCtxCreate` 取错误码。Orin 是 sm_87，预期 `CUDA_ERROR_NOT_SUPPORTED`。**结论写 §9，然后这条线关掉。**
1. **CUDA stream priority**：只影响同一 context 内未驻留 block 的发射顺序，**不分配 L2/DRAM 带宽、不能抢占已驻留 block**。预期 ≈0。别把"调度优先级"当"资源配额"。
2. **保底（默认走这条）**：保留 `SIGSTOP`，但只暂停"首句"，且**等当前 token kernel 落地后再暂停**（消掉 `tts_first` 里的 ~31ms 抖动）；`_LlmStopCoordinator` 的 holder 改 `uuid4`，watchdog 收敛成单点。
3. LLM 必须保持**领先 1 句**（lookahead=1）。

**可测判据**（都在现有日志里能算）：
- `inter_token_gap_ms`：LLM 相邻 token 的 SSE 到达间隔（`[prof] llm_delta` `:1455–1464`），在 TTS 并发窗口内 p99 ≤ 独占基线 + 10ms
- `resume_gap_ms`：`SIGCONT` → 下个 token，p99 ≤ 15ms
- `tts_first_ms` p50 不退化（±5ms）
- 断音用 replay 口径

> [!NOTE]
> 真正该写进 P3 动机的是 `model: Mutex` 整段持锁（`main.rs:68/315`）：SIGSTOP 期间任何其它请求（含 spec LLM）无界阻塞。这既是 P3 的理由，也是 P1 的约束。

### P4 — 产品口径（1 天）

1. **不做 2 字切分**。保留 `CLAUSE_FIRST_MIN/MAX_CHARS = 3/5`。
2. **韵律感知切分（可选）**：合成第 $i$ 块时把第 $i{+}1$ 块前 10 字作为 context，让第 $i$ 块以续接语调收尾。**前提是 P1 已完成**，否则首块多算 ~50ms 反而更慢。
3. **回复长度收敛**：限 2–3 句 / ≤15s。`audio_total` p90 = 17434ms、`t_final` p90 = 8142ms，长回复是"什么时候闭嘴"的主因。
4. **兜底音频**：TTS 全候选失败时当前只回错误帧 —— 加固定 WAV 兜底（发布级风险项）。

> [!WARNING]
> P4 的截断规则会改变回复长度分布 ⇒ 直接改变 `spec_adopt_rate` / `t_final` / 断音分布。**必须在 P1 验收前冻结截断规则**，否则两阶段互相甩锅。P1 验收若跑在未冻结的规则上，等于没有基线。

### P5 — 落 NX（1–2 天，最后）

顺序不可颠倒：三模型各自在 NX 达标 → 联排（P0b）→ 系统级。

1. **NX 原生增量编译**（不可搬 orin 产物：glibc 2.35 vs 2.39，`GLIBC_2.38 not found`）：
   ```bash
   cd llm-server     # CUDA_PATH=/usr/local/cuda
   CUDA_PATH=/usr/local/cuda CUDA_HOME=/usr/local/cuda APXINF_CUDA_ARCH=sm_87 \
   APXINF_CUDNN_ROOT=$HOME/.nx16g/cudnn9 CARGO_BUILD_JOBS=2 APXINF_NVCC_PARALLELISM=2 \
   cargo build --release --offline
   cd ../apxinf-unified  # CUDA_PATH=/usr/local/cuda-12.6（两 target 的 nvcc stamp 不同，别混）
   CUDA_PATH=/usr/local/cuda-12.6 CUDA_HOME=/usr/local/cuda-12.6 APXINF_CUDA_ARCH=sm_87 \
   APXINF_CUDNN_ROOT=$HOME/.nx16g/cudnn9 CARGO_BUILD_JOBS=2 APXINF_NVCC_PARALLELISM=2 \
   cargo build --release --offline -p apxinf-py --features cuda,extension-module,nx-asr-06b
   readelf -V <产物> | grep -o 'GLIBC_2\.[0-9]*' | sort -u   # 必须 ≤ 2.35
   ```
2. **纪律**：一次只编一个模型；`CARGO_BUILD_JOBS=2`；**编译期间不跑任何 GPU 测试**；监控 `free -m`；`uptime` 显示重启过就重新核对服务状态。NX 时钟有偏移（曾差 5h36m），读日志先换算并标明是哪个时钟。
3. **按 NX 下界重算**（102.4 GB/s、read 100.2）；**不许拿 orin 的 ms 或占比宣称 NX SOTA**。

---

## 5. 验收流程

```bash
export APXINF_ACCEPT_ROOT=/home/wwxq/apxopt/acceptance
bash bench/acceptance/run_round_orin.sh round6_p1_spec VAD_SPEC_TURN=1 SPEC_MAX_CLAUSES=1
# 产物：results/round6_p1_spec/{summary.md,results.json,resources.json,barge.json,env.txt,metrics.jsonl}
python3 bench/acceptance/compare_rounds.py round5_smart44 round6_p1_spec
```

**每次都要贴全 7 个数（缺一即未验收）**：

1. `client_ttfa` p50/p90 —— **按 trigger 分组**（strong / request / declarative）
2. `endpoint_wait` p50/p90（同上分组）
3. `server_ttfa` p50/p90
4. 断音：`n_items_with_gaps`、`n_gaps_ge_50`、`min_arrival_margin_ms`
5. `t_final` p50/p90
6. `spec_adopt_rate`、`spec_waste_ms` p90
7. `n`（回合数）+ warmup 剔除说明

> [!IMPORTANT]
> 样本量：n=32 时 p90 已经是第 29 个值，**p99 等于 max，没有统计意义**。要报尾部门限必须 **≥200 回合**（合并 ≥6 轮）。中期只报 p90 + max。

---

## 6. 回滚矩阵

| 阶段 | 回滚动作 | 需重编 |
|---|---|---|
| B0 | 无（纯 bug 修，修了就不能回，非行为变更） | 否 |
| P1 | `VAD_SPEC_TURN=0` | 否 |
| P2 | `VAD_STRONG_ASR_GATED=0`（回固定 20 帧） | 否 |
| P3 | `LLM_STOP_EXCLUSIVE=1`（回 SIGSTOP） | 否 |
| P4 | `CLAUSE_FIRST_MIN/MAX_CHARS=3/5` + 关 context 传递 | 否 |
| P5 | `/home/wwxq/.nx16g/backup_sota_20261215/` 恢复 lib/binary/scripts | 否 |

> 硬约束：**任何改动都必须能在不改代码、不重编译的前提下回退**。做不到就重新设计。

---

## 7. 已知坑（写代码前必读）

1. `VAD_CONTINUATION_FRAMES` / `VAD_REQUEST_ENDPOINT_FRAMES` / `VAD_SMART_*` **不在** `start_qwen3_stack.sh` 里，走代码默认（44 / 36 / 开）。但 Round5 的 trigger 反推出 `asr_early_min=20`，而脚本写 8 ⇒ **验收器与 start 脚本 env 不一致**，见 §1.3。
2. `CLAUSE_FIRST_MIN_CHARS` 代码默认 **6/24**，脚本覆盖 **3/5**。直接跑 worker 不读脚本时行为不同。
3. `VAD_ASR_EXTEND_NONTERMINAL` 代码默认 `1`、脚本 `0`；`VAD_ASR_TERMINAL_PUNCT` 代码含 `！`、脚本不含。Round5 走脚本口径。
4. `VAD_ASR_EARLY_MIN_FRAMES` 代码默认 **20**、脚本 **8**；且 §2.1 证明它不能单独调（会落回 44 帧）。
5. `endpoint_frames` 默认 = `spec_asr_frames` = **1**（`:309`），只用于启动 smart-turn，别当 finalize 阈值。
6. `_finalize_user_turn` 会先把 `_spec_task` 摘出再调 `_drop_spec()`（`:991–993`），所以函数内 `self._spec_task` 恒为 `None`；任何"在这里读 spec 文本"的写法都不成立。
7. `_drop_spec()` 同时会 cancel `_endpoint_task`，并清 `_endpoint_complete/_endpoint_p`；给 spec 加清理时别把它一起搞坏。
8. 两个 target 的 nvcc stamp 不同（LLM 用 `/usr/local/cuda`，`apxinf-py` 用 `/usr/local/cuda-12.6`），`CUDA_PATH` 指错会触发 62 个 `.o` 全量重编。
9. `SIGSTOP` 状态下进程不响应 `SIGTERM`，停服务前必须先 `kill -CONT`（`stop_one()` 已修，新脚本照抄）。
10. ASR 单请求 ≤30s；`VAD_MAX_SPEECH_SECONDS=28` 是对齐保护，别动。
11. 静音超过 `max_wait_frames(96)` 会**无条件** finalize，位置在文本判断之前（`:929–931`）。`VAD_STRONG_MAX_FRAMES` 不得 ≥ 96。
12. 历史随机漏 EOS 风险仍在（本轮 49/49 通过），长期监控 `complete=False`。
13. **多轮已验证不衰减**：`session_multiturn_weather` turn 0/1/2 的 server ttfa = 290.7 / 295.0 / 277.2。不要在"多轮上下文变慢"上再投入。

---

## 8. 不要做的事

- ❌ 首句 2 字
- ❌ 单独调 `VAD_ASR_EARLY_MIN_FRAMES`（会把慢 ASR 回合推到 704ms）
- ❌ 新增 `produced − consumed` 断音口径（与 replay 打架）
- ❌ 报 `p99` 而 n < 200
- ❌ 在 P1/P2 之前做并发改造或 `turn_id` 重构
- ❌ 在 NX 上边编译边跑测试
- ❌ 把 orin 的 ms / 占比写进 NX 结论
- ❌ 拿 `sum of VmHWM` 当 footprint
- ❌ 用"≥80% 理论带宽"当验收门

---

## 9. 阶段结论记录（执行者填）

| 阶段 | 完成日期 | footprint | client_ttfa p50（分组） | endpoint_wait p50 | gaps | t_final p90 | 结论 |
|---|---|---:|---|---:|---:|---:|---|
| P-1 基线复现 | | | | | | | |
| P0a 埋点 | | | | | | | |
| P1 投机重叠 | | | | | | | |
| P2 端点×ASR | | | | | | | |
| P3 探针结论 | | | | | | | |
| P0b/P5 NX | | | | | | | |

**评审记录（v2 的来历）**

| 评审 | 结论 | 采纳的关键项 |
|---|---|---|
| 代码事实核对 | 有条件通过（1 项 P1 已修） | `produced_ms += 80` 不成立；`_tts_stream_clause` 每句新 socket |
| 数据出处审计 | 6 处数字错误 | 691.0 vs 707.8 分组；619.1 来源；13.74 GiB；TOPS 无出处；"打断 0.39s"无出处 |
| 系统架构批评 | 有条件通过，10 项 P0 | adopt 点错函数、epoch 冲突、TTS 单连接、`_drop_spec` 非 async、影子 history、Green Context 不可用、`pcts()` 无 p99、客户端 epoch bug |
| 本人复核（逐条数据） | 推翻 v1 两条主结论 | ASR 在强终结路径的关键路径上；P1 收益 113ms 而非 250ms |

---

## 附录 A：证据文件

| 内容 | 路径 |
|---|---|
| Round5 验收（基线） | `/tmp/wt-int/bench/acceptance/results/round5_smart44/` |
| Round3 / Round4 对照 | `.../results/round3/`、`.../round4_ep44/` |
| 逐条 TTFA 分解 | `.../round5_smart44/results.json` → `items[].timing` |
| replay 断音口径 | `bench/acceptance/analyze_acceptance.py:327–345`、`:370–386` |
| E2E 编排报告 | `/tmp/wt-int/REPORT_E2E_SOTA.md` |
| 三模型报告 | `/tmp/wt-int/REPORT_{LLM,TTS,ASR}_SOTA.md` |
| NX 三管线实测原始 | `/tmp/nx_results/e2e_opt.txt`、`e2e_baseline_nx.txt` |
| NX 部署/回滚 | `/home/wwxq/.nx16g/backup_sota_20261215/` |
| 内存口径踩坑 | `.../28168a3b-.../nx-ledger.md` §1、本仓库 `HANDOVER.md` §5 |
