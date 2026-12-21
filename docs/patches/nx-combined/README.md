# nx-combined — 统一鲁棒性补丁集成（app_E 基线，全部 env 默认 OFF）

本目录把 2026-12-18 三个鲁棒性子任务（degraded 降质/回声/短附和/TTS 重试、TTS 流式鲁棒、edge 协议/边界/followup）的 6 个默认 OFF 补丁按固定顺序合并为**单个可对干净 app_E 一次性应用的补丁**：

- `gateway_all_robustness.patch`：相对于干净 app_E（改动 `gateway/app.py`、`gateway/session_orchestrator.py`），1393 行。
- `nx_system_probe_speech_metrics.patch`：探测脚本 `nx_system_probe.py` 的语音/子句元数据补丁（来自 `docs/patches/nx-robustness-tts/`，原样复制，单独对 base probe 应用）。

> 口径声明：NX 无物理麦克风/扬声器，回声/噪声/barge-in 均为确定性帧注入/回放仿真，不是物理声学验收。**未修改其它 agent 的补丁目录、历史运行结果、旧报告正文、生产目录 `/home/wwxq/apxopt/nx_stack/app`、生产 libs/models/进程或 8100–8104 端口；未 `git push`。**

## 1. 基线与哈希

基线树：**干净 app_E**（含 `gateway_session_orchestrator`、`gateway_spec_turn`、`gateway_llm_hold`、`gateway_clause_split`、`gateway_text_endpoint`、`gateway_tts_punct`，以及 `asr_worker_raw_pcm`）。本地 `/tmp/deg_audio/app_E` 与 NX fix4 快照 `20261218T075849Z_degraded_fix4/work/apps/E` 对应文件哈希一致：

| 文件 | 干净 app_E SHA256 |
|---|---|
| `gateway/app.py` | `08d221f3f2846be24607cda918c15db6dd14798c74b3b79eeedae4de8b7d955c` |
| `gateway/session_orchestrator.py` | `b82768659cd9cf389c0053eff10a666a588b779eeb5a0aa59ada672fcf475cc6` |
| `gateway/clause_splitter.py` | `5b460fce2e3571cd37a8d6041092d5f310c362037c5729a709d906665591d072` |
| `gateway/turn_detector.py` | `7a2e145f132b6212ca0c0b6b7bf1b9cc5a3d455428615541d9568d3e2b286ceb` |

合并后（`gateway_all_robustness.patch` 应用结果）：

| 文件 | 合并后 SHA256 |
|---|---|
| `gateway/app.py` | `ec5049d06bf24c26ca2df5d0223eb8ab8f9c7354a151ba4f56d5d1464b259e32` |
| `gateway/session_orchestrator.py` | `356c96891db7e6dc22dbf0c1b9014233b8f4858cbd96de4632e1da71d5a37a62` |
| `gateway/clause_splitter.py` / `turn_detector.py` | 未改动（哈希同 app_E） |

## 2. 原始 6 补丁应用顺序与冲突解决

按以下顺序对干净 app_E 执行 `patch -p1`：

1. `docs/patches/nx-robustness-degraded/0001-gateway-barge-echo-guard.patch`（RC=0）
2. `docs/patches/nx-robustness-degraded/0002-gateway-barge-min-frames.patch`（RC=0）
3. `docs/patches/nx-robustness-degraded/0003-gateway-tts-retry-no-dup-prefix.patch`（RC=0）
4. `docs/patches/nx-robustness-tts/gateway_tts_robustness.patch`（RC=0）
5. `docs/patches/nx-robustness-edge/gateway_edge_robustness.patch`（RC=0）
6. `docs/patches/nx-robustness-edge/gateway_edge_followup.patch`（8/9 hunk 应用；1 个 hunk reject，已解决）

**唯一冲突**：`gateway_edge_followup.patch` 的 hunk `@@ -2659,6 +2805,8 @@`（普通回合 TTS 循环中 `pcm_gen = self._tts_stream_clause(clause, epoch, clause_idx)` 后插入 `EDGE_TTS_PREBUFFER_MS` 包装）被第 4 步 `gateway_tts_robustness.patch` 改写同一调用点（改为多行调用并带 `meta=clause_meta if robust_mode else None`）导致 reject。

**解决**：保留 TTS 鲁棒补丁的多行调用（带 `meta`），在其后插入 prebuffer 包装：

```python
pcm_gen = self._tts_stream_clause(
    clause,
    epoch,
    clause_idx,
    meta=clause_meta if robust_mode else None,
)
if self._edge_tts_prebuffer_ms > 0.0 and clause_idx == 0:
    pcm_gen = self._edge_prebuffer_pcm(pcm_gen, sr)
```

`gateway_edge_followup.patch` 的另一处 spec-turn `emit_pcm` 包装（`emit_pcm_now` + 预缓冲）正常应用，未改动。合并后未改变任何补丁的默认 OFF 语义或 env 门控。

### 一键应用（干净 app_E 根目录）

```bash
patch -p1 --forward < docs/patches/nx-combined/gateway_all_robustness.patch
python3 -m py_compile gateway/app.py gateway/session_orchestrator.py
```

Probe 补丁（对原始 base `nx_system_probe.py`）：

```bash
patch -p1 < docs/patches/nx-combined/nx_system_probe_speech_metrics.patch
python3 -m py_compile nx_system_probe.py
```

### 全新副本验证

- 在 `/tmp/nx_combined_work/fresh`（app_E 的全新副本）执行合并补丁：`patch -p1 --forward` RC=0，`cmp` 与解决后的合并树两文件逐字节一致，`python3 -m py_compile gateway/app.py gateway/session_orchestrator.py` 通过。
- 在 `/tmp/nx_combined_work/nx_system_probe.base.py`（NX `nx_system_probe.py`，SHA256 `930df6c6338bd7296e9680079d2d008e5ab613e572c3bcb491197f24a506b20f`）应用 probe 补丁 RC=0，`py_compile` 通过；产物 SHA256 `c9ee243b3e16b4bb42e5b7e0db5e9a57dfedda95449094f506dad7bc5782f075`。

## 3. 环境变量门控（全部默认 OFF / 保持基线）

| 来源 | Env | 默认 | 生效点 / 行为 |
|---|---|---:|---|
| degraded 0001 | `BARGE_IN_ECHO_GUARD` | `0` | 服务端回声守卫主开关；在 VAD 之前抑制与助手参考 PCM 相关的麦克风帧 |
| degraded 0001 | `BARGE_IN_ECHO_PLAYOUT` | `1` | v4 虚拟实时顺序播放环形缓冲（仅主开关 ON 时生效） |
| degraded 0001 | `BARGE_IN_ECHO_{CORR_MIN,HALF_MIN,WEAK_MIN,HALF_WEAK_MIN,RING_MS,SEARCH_MS,WIN_MS,MIN_CONSEC,LAG_TOL,WEAK_TOL,BRIDGE_FRAMES,TAIL_S,DEBUG}` | 0.95 / 0.98 / 0.40 / 0.55 / 2500 / 900 / 32 / 2 / 192 / 384 / 4 / 0.6 / 0 | 回声匹配调参（默认即 v4 推荐值） |
| degraded 0002 | `VAD_BARGE_MIN_FRAMES` | `0` | `>0` 时 thinking/speaking 需连续 N 个语音帧才触发 `speech_barge_in`；finalize 时丢弃 `<= N*hop` 短缓冲（`barge_short_ignored`） |
| degraded 0002 | `VAD_BARGE_PROB_MIN` | `0.0` | 确认帧额外 VAD 概率阈值 |
| degraded 0003 | `TTS_RETRY_NO_DUP_PREFIX` | `0` | legacy TTS 路径已发射 PCM 后接受 tail-cut，不再重试重复前缀 |
| TTS | `TTS_ROBUST_STREAM` | `0` | 主开关；`1` 时 `_tts_stream_clause` 分派到 `_tts_stream_clause_robust` |
| TTS | `TTS_ROBUST_GAP_CAP_MS` | `180` | 内部/尾部静音缓冲上限 |
| TTS | `TTS_ROBUST_STALL_MS` | `1200` | 尾部静音停滞上限 `max(TTS_TAIL_ABORT_MS, this)` |
| TTS | `TTS_ROBUST_*`（其余内部常量） | — | 5 ms RMS 活动检测、候选文本规范化；无 speech onset 时失败标记 `failed=true` 不抛入回合循环 |
| edge | `EDGE_WS_GUARD` | `0` | 忽略非 dict JSON、非字符串 `text_turn.text`，逐消息捕获异常并打印 `[gw] edge_ws_guard ...`，保持连接/进程存活 |
| edge | `EDGE_PCM_ALIGN` | `0` | `_pcm_byte_tail` 跨任意/截断奇数字节 PCM 块携带单字节，`reset` 清空；避免 `np.frombuffer` ValueError |
| edge | `EDGE_MAX_BUFFER_SECONDS` | `0` | `>0` 时按总缓冲时长（语音+停顿+pre-roll）封顶，`trigger="edge_max_buffer"` |
| edge followup | `EDGE_NOISE_GUARD` | `0` | finalize / provisional ASR 前按谱平坦度/ZCR 丢弃稳态宽带噪声回合（`[gw] edge_noise_guard drop ...`） |
| edge followup | `EDGE_TTS_PREBUFFER_MS` | `0` | 首子句 PCM 缓存至该 ms 后发送（TTFA 换 lead；默认 OFF） |
| 既有 E | `VAD_TEXT_QUESTION_FRAMES` | `12` | 问句结尾静音阈值帧数（16 ms/帧）；`30` 为可选修复 e09 420 ms 停顿 |

其余既有 E 基线 env 保持原值（`VAD_SPEC_TURN=1, VAD_SPEC_TURN_MIN_SILENCE=8, SPEC_PCM_MAX_BYTES=96000, SPEC_MAX_CLAUSES=1, VAD_SPEC_ASR_FRAMES=2, VAD_TEXT_ENDPOINT=1, LLM_STOP_DURING_TTS=1, LLM_STOP_HOLD_CLAUSE=1, CLAUSE_NEXT_MIN_CHARS=8, CLAUSE_NEXT_SOFT_MIN_CHARS=4, CLAUSE_CONT_PUNCT=1, TTS_TEXT_SAFE=1, TTS_TRIM_LEAD=1, TTS_RETRY_SILENT=1, TTS_PUNCT_DEDUP=1, GW_TRACE=1, GW_LLM_TEMPERATURE=0`；TTS 进程 env `APXINF_QWEN3TTS_STREAM_FRAMES=2, APXINF_QWEN3TTS_MAX_WINDOW=3`）。

## 4. 语义重叠与兼容性说明

1. **`TTS_RETRY_NO_DUP_PREFIX` vs `TTS_ROBUST_STREAM`**：0003 只改 legacy `_tts_stream_clause` 的 tail-abort 重试分支；`TTS_ROBUST_STREAM=1` 会先分派到 `_tts_stream_clause_robust`，该路径一旦发射 speech 即永不重试（尾部停滞直接丢弃并标 `tail_cut=true` / 日志 `[gw-tts] tail-cut`）。因此 FULL/SAFE 同时开启时由 robust 路径主导，0003 冗余但无害；当仅开 legacy 路径（`TTS_ROBUST_STREAM=0` + `TTS_RETRY_SILENT=1`）时 0003 仍防止已播前缀重复。两者默认 OFF，OFF profile 仍为 legacy 重试行为。
2. **`VAD_BARGE_MIN_FRAMES` vs echo guard**：`_process_frame` 先执行 `_is_assistant_echo(frame_s16)`，命中即清零未完成的语音累计并 `return`（打印 `barge_echo_suppressed`），因此回声帧不会计入 `VAD_BARGE_MIN_FRAMES` 的连续语音帧。echo guard 负责“像助手自己的声音”，min-frames 负责“短真实人声/噪声 blip”；两者叠加在 FULL 中互补，但也意味着 FULL 下真实打断需约 `28×16 ms ≈ 448 ms` 连续语音帧（相对基线 4 帧约 +384–390 ms 停止延迟），且 `<=448 ms` 的短命令（如单字“停”、415 ms“好啊”）在助手说话期间会被丢弃而非打断。
3. **`EDGE_NOISE_GUARD` vs VAD**：噪声守卫只在 `_finalize_user_turn` 与 provisional ASR 启动前检查（`_launch_spec`），不阻止 speaking/thinking 期间 VAD 在语音帧上触发的 barge onset；它也不会让 echo guard 失效。稳态白噪声（高平坦度+高 ZCR）可在端点后丢弃，但若噪声先触发 barge，则仍需 echo guard/min-frames/后续端点保护。
4. **`EDGE_MAX_BUFFER_SECONDS` vs ASR 30 s 限制**：既有 `VAD_MAX_SPEECH_SECONDS`（默认约 28 s）只累计语音帧，停顿长的音频总时长可超过 Qwen3-ASR 30 s 请求上限；`EDGE_MAX_BUFFER_SECONDS=28` 累计总帧数（语音+停顿+pre-roll），到顶以 `trigger="edge_max_buffer"` finalize，避免 >30 s 请求失败，但不语义合并 >30 s 单句；剩余仍在继续的语音可能被当作新回合/barge。
5. **`VAD_TEXT_QUESTION_FRAMES=30` 权衡**：把问句结尾静音阈值从 12 帧（~192 ms）提高到 30 帧（~480 ms），修复 e09 两问 420 ms 停顿被切成两回合/只答后一问；代价是 `asr_final`/`ttfb_text_ms` 后移约 +128..+228 ms，e09 实测 TTFA +120.3 ms（speculative TTS 可部分掩盖）。SAFE 保持 12（无此权衡）。
6. **`EDGE_TTS_PREBUFFER_MS` 权衡**：仅当 `>0` 时在 spec-turn `emit_pcm` 与普通回合 clause 0 包装 `pcm_gen`/`_edge_prebuffer_pcm`，以 TTFA 换 lead；edge followup 实测 500 ms 可改善部分 underrun 但 TTFA 平均 +319.8 ms、最多 +870.8 ms，默认 0，FULL/SAFE 均显式设 0。
7. **`EDGE_PCM_ALIGN` 细节**：只缓存单个尾部奇字节；若客户端以奇数字节结束且不发 `reset` 就继续下一段，字节配对会偏移 1 字节，`reset` 会清空 `_pcm_byte_tail`（不清 `_pcm_tail` 余样）。
8. **spec-turn `clause_done` 元组兼容**：TTS 补丁在 robust OFF 时也发 8 元组（末尾 `{}`），`emit_clause_done` 接受 `len(ev) >= 8`，probe 对缺省字段保持兼容；legacy 路径 `tts_clause` 不含 `speech_ms`，故 probe 的 clause speech mismatch 仅在 robust 路径计算。
9. **`EDGE_WS_GUARD` OFF 行为**：非 dict JSON（`[]`/`"s"`/`null`/`42`/`true`）、非字符串 `text_turn.text` 或奇数字节 PCM 在 OFF 下仍会抛异常并关闭当前 WS 连接（进程由 uvicorn 保持存活）；FULL/SAFE 下连接保持存活并记录 guard 日志。默认 OFF 保留该基线缺陷。

## 5. 合并回归 Profile（详见 `docs/REPORT-2026-1218-NX-combined-regression.md`）

- **OFF**：仅 base E env，combined patch 全部门控默认 OFF。
- **FULL（含 e02/e09 可选门控）**：base E env + `TTS_ROBUST_STREAM=1,TTS_ROBUST_GAP_CAP_MS=180,TTS_ROBUST_STALL_MS=1200` + `TTS_RETRY_NO_DUP_PREFIX=1` + `BARGE_IN_ECHO_GUARD=1,BARGE_IN_ECHO_PLAYOUT=1` + `VAD_BARGE_MIN_FRAMES=28` + `EDGE_WS_GUARD=1,EDGE_PCM_ALIGN=1,EDGE_MAX_BUFFER_SECONDS=28` + `EDGE_NOISE_GUARD=1` + `VAD_TEXT_QUESTION_FRAMES=30` + `EDGE_TTS_PREBUFFER_MS=0`。
- **SAFE（无权衡重的门控）**：base E env + `TTS_ROBUST_STREAM=1,TTS_ROBUST_GAP_CAP_MS=180,TTS_ROBUST_STALL_MS=1200` + `TTS_RETRY_NO_DUP_PREFIX=1` + `BARGE_IN_ECHO_GUARD=1,BARGE_IN_ECHO_PLAYOUT=1` + `EDGE_WS_GUARD=1,EDGE_PCM_ALIGN=1,EDGE_MAX_BUFFER_SECONDS=28` + `EDGE_NOISE_GUARD=1` + `VAD_BARGE_MIN_FRAMES=0` + `VAD_TEXT_QUESTION_FRAMES=12` + `EDGE_TTS_PREBUFFER_MS=0`。

## 6. 回归结果与清理证据

完整报告见 `docs/REPORT-2026-1218-NX-combined-regression.md`，逐案例数值/脚本哈希/清理前后证据见 `docs/assets/combined_regression_manifest.json`。本次 NX 隔离合并回归（2026-12-18 UTC 08:22:45–08:43:01，总墙钟 1215.81 s，端口 18400–18409）关键结果：

| 指标 | OFF | FULL | SAFE |
|---|---:|---:|---:|
| clean_w00 ASR / TTFA ms / max_underrun ms | 精确 / 646.2 / 0.0 | 精确 / 673.2 / 130.0 | 精确 / 687.4 / 125.1 |
| 真实打断 stop_onset ms | 40.3 | 429.4 | 41.9 |
| 嗯/好啊 附和 barge 次数 | 1 / 1 | **0 / 0** | 1 / 1 |
| 回声 -12 dB loopback barge 次数 | 3 | **0** | **0** |
| edge 4 例通过（e02/e09 等） | 2/4 | **4/4** | 3/4 |
| 协议 10 项通过 / traceback | 2/10 / 8 | **10/10 / 0** | **10/10 / 0** |
| 多轮 9 轮 strict_failures / 关键词检查 | 0 / 全过 | 0 / 全过 | 0 / 全过 |
| 多轮 max_underrun 均值 / 最大 ms | 491.71 / 1245.9 | 864.79 / 1449.1 | 866.81 / 1450.6 |
| 多轮 TTS retry / tail_cut 日志 | 29 / 9 | 3 / 9 | 3 / 9 |

- 默认 OFF 功能/日志保持 E 基线（clean 控制无新增触发/错误），并原样复现 echo barge=3、短附和误切、e02 误回复、e09 切半、协议 8 traceback 等基线缺陷。
- FULL 修复回声/短附和误切/e02/e09/协议，但 min-frames 28 带来 +~389 ms 真实打断延迟并丢弃 ≤448 ms 短命令；q30 使 e09 ttfb_text +239.3 ms、TTFA +158.5 ms。
- SAFE 保持 ~42 ms 打断响应，但未修复短附和误切与 e09；white 噪声 -12 dBFS 仍误切旧回复（noise guard 仅在 finalize 丢弃噪声轮）。
- babble -18 dBFS 三档均仍打断；TTS robust（FULL/SAFE）带来真实 underrun/max_gap 回退（clean 0→125–130 ms；多轮均值 491.71→~865 ms，最大 1245.9→1449–1451 ms），但子句元数据 `clauses_failed=0 / speech_mismatch=0.0 / speech_low=0`、probe strict 全通过、无重复前缀。
- 清理：`marker_exists_before=false`；停止后 18400–18409 全 free/不可连接、无残留 pidfile/worker、marker 不存在；自有远程目录已删除；生产 8100–8104 / `nx_stack/app` 未触碰。

本目录文件哈希见 `MANIFEST.json`。

