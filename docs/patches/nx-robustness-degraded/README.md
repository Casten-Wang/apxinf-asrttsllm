# nx-robustness-degraded：降质/回声/短附和词/TTS 重试修复补丁（全部 env 默认 OFF）

本目录包含 3 个**环境变量门控、默认 OFF** 的网关补丁，用于修复 2026-12-18 NX 隔离管线降质音频/真实 barge-in 测试中发现的 3 类问题：

1. `0001-gateway-barge-echo-guard.patch`：助手 PCM 回声回路误触发 barge-in（v4 检测器）；
2. `0002-gateway-barge-min-frames.patch`：短 backchannel（嗯/对/好啊）与短噪声误切助手回复（v3，含短句 finalize 守卫）；
3. `0003-gateway-tts-retry-no-dup-prefix.patch`：TTS tail-abort 重试导致已播前缀重复。

所有补丁的默认行为与原版完全一致（`BARGE_IN_ECHO_GUARD=0`、`VAD_BARGE_MIN_FRAMES=0`、`VAD_BARGE_PROB_MIN=0`、`TTS_RETRY_NO_DUP_PREFIX=0`）。**未修改生产目录 `/home/wwxq/apxopt/nx_stack/app`、生产库/模型/进程或 8100–8104 端口；未 `git push`。**

> 口径声明：NX 无物理麦克风/扬声器，回声/噪声/barge-in 均为本地确定性 DSP/probe 帧注入**仿真**，不是物理声学验收。

## 1. 基线、应用顺序与 SHA256

基线树：**app_E**（E 变体网关 `gateway/session_orchestrator.py`：含 `gateway_session_orchestrator.patch`、`gateway_spec_turn.patch`、`gateway_llm_hold.patch`、`gateway_clause_split.patch`、`gateway_text_endpoint.patch`、`gateway_tts_punct.patch`）。

按序应用（`patch -p1`，从 app_E 根目录执行）：

```bash
patch -p1 < docs/patches/nx-robustness-degraded/0001-gateway-barge-echo-guard.patch
patch -p1 < docs/patches/nx-robustness-degraded/0002-gateway-barge-min-frames.patch
patch -p1 < docs/patches/nx-robustness-degraded/0003-gateway-tts-retry-no-dup-prefix.patch
```

| 补丁 | 行数 | SHA256 |
|---|---:|---|
| `0001-gateway-barge-echo-guard.patch` | 396 | `28ad4d129c3a7bfe9d2784d07294e798aa601af3b6c8e398bc44f4e4a3ac62e2` |
| `0002-gateway-barge-min-frames.patch` | 87 | `03099b0757d215cb41e637dcaa21300544cead00392d023a6a4bf16c4ca827e5` |
| `0003-gateway-tts-retry-no-dup-prefix.patch` | 25 | `89e3418608bf407f3d1b8ad5923651e394221c236628635334ccffb28e34586d` |

顺序应用后的合并 `session_orchestrator.py`（F 变体，用于 fix2/fix3/fix4 NX 实测）SHA256：

`9a3ee5a8af7ef85ec72ea8f6982073b1b671cc2c9880305e646d46db9023929b`

已用全新副本 `/tmp/deg_audio/testapply_v6` 从 app_E 顺序 `patch -p1` 验证 3 个补丁无冲突应用，并对结果执行 `python3 -m py_compile` 通过。

## 2. 环境变量（全部默认 OFF / 安全默认）

| 补丁 | 环境变量 | 默认 | 说明 |
|---|---|---:|---|
| 0001 | `BARGE_IN_ECHO_GUARD` | `0` | 主开关；`1` 启用服务端助手 PCM 回声抑制（在 VAD 之前跳过回声帧） |
| 0001 | `BARGE_IN_ECHO_PLAYOUT` | `1` | v4：虚拟实时顺序播放环形缓冲（修复 TTS 发送领先于实际播放 >900 ms 搜索窗的问题）；仅主开关 ON 时生效 |
| 0001 | `BARGE_IN_ECHO_CORR_MIN` | `0.95` | 32 ms 全窗归一化互相关强匹配阈值 |
| 0001 | `BARGE_IN_ECHO_HALF_MIN` | `0.98` | 两个 16 ms 半窗互相关强匹配阈值 |
| 0001 | `BARGE_IN_ECHO_WEAK_MIN` | `0.40` | 已锁定跟踪时的全窗弱桥接阈值 |
| 0001 | `BARGE_IN_ECHO_HALF_WEAK_MIN` | `0.55` | 已锁定跟踪时的半窗弱桥接阈值 |
| 0001 | `BARGE_IN_ECHO_RING_MS` | `2500` | 助手参考环形缓冲时长（ms） |
| 0001 | `BARGE_IN_ECHO_SEARCH_MS` | `900` | 回声延迟搜索窗（ms） |
| 0001 | `BARGE_IN_ECHO_WIN_MS` | `32` | 匹配窗口（ms，2 帧） |
| 0001 | `BARGE_IN_ECHO_MIN_CONSEC` | `2` | 强匹配连续帧数（≥2 帧才抑制，抗孤立巧合） |
| 0001 | `BARGE_IN_ECHO_LAG_TOL` | `192` | 位置锁容差（samples @16k，12 ms） |
| 0001 | `BARGE_IN_ECHO_WEAK_TOL` | `384` | 弱桥接位置容差（samples @16k，24 ms） |
| 0001 | `BARGE_IN_ECHO_BRIDGE_FRAMES` | `4` | 锁定后允许连续弱帧桥接数 |
| 0001 | `BARGE_IN_ECHO_TAIL_S` | `0.6` | 发送结束后的尾部保持窗口（s） |
| 0001 | `BARGE_IN_ECHO_DEBUG` | `0` | `1` 打印 `[gw-echo] corr=... h1=... h2=... mode=... suppressed=...` |
| 0002 | `VAD_BARGE_MIN_FRAMES` | `0` | `>0` 时，thinking/speaking 状态需连续 N 个 VAD 语音帧才触发 `speech_barge_in`；并在 finalize 时丢弃 `<= N*hop` 的短缓冲话语（不产生取消当前回复的 `new_turn`）；普通 listening 端点仍用 `VAD_ONSET_FRAMES` |
| 0002 | `VAD_BARGE_PROB_MIN` | `0.0` | `>0` 时确认帧额外要求 VAD 概率 ≥ 该值 |
| 0003 | `TTS_RETRY_NO_DUP_PREFIX` | `0` | `1` 时，若某 clause attempt 已发射 PCM，则接受 tail-abort（`tail-cut`）而不再重试并重复播出前缀 |

F 变体实测推荐组合（均显式设置）：`TTS_RETRY_NO_DUP_PREFIX=1`、`BARGE_IN_ECHO_GUARD=1`、`BARGE_IN_ECHO_PLAYOUT=1`、`VAD_BARGE_MIN_FRAMES=28`（见 §4 延迟代价）。

## 3. 实现要点

### 3.1 0001：回声守卫 v4（虚拟实时播放环 + 全/半窗互相关 + 位置锁）

- **根因**：网关只按 VAD 触发 barge；客户端播放的助手声音经回声/漏回路径回到麦克风后，VAD 在 ~80–100 ms 后判为语音，取消正在进行的回复并把回声送 ASR 产生自问自答新回合。
- **v4 修复**：`send_audio` 将 24 kHz（任意采样率线性插值到 16 kHz）PCM 送入按**虚拟实时顺序播放时间线**物化的参考环（每段从 `max(now+20ms, 上段播放结束)` 开始，欠载补静音），不再按 TTS 发送时刻追加——解决 TTS 流式领先实际播放 ~0.9 s 导致回声落在 900 ms 搜索窗外的问题。
- `_process_frame` 在 VAD 前调用 `_is_assistant_echo`：对 32 ms 麦克风窗在参考环搜索窗内做 FFT 归一化互相关（尺度不变，可检测 -12/-20 dB 衰减回声）；满足全窗 ≥0.95 或两个 16 ms 半窗 ≥0.98 且位置与上次跟踪位置一致（容差 12 ms）连续 2 帧 → 强抑制；锁定后最多 4 帧允许弱桥接（全窗 ≥0.40 / 后半窗 ≥0.55，位置容差 24 ms）；未通过则重置跟踪。仅在 `thinking/speaking` 或播放尾窗内激活，避免普通 listening 端点被误抑。
- 被抑制帧直接 `return`，不送 VAD；若未处于 `_in_speech` 还会清空 `_speech_frames`/`_speech_buf` 防止回声残片进入下一句用户缓冲，并记录 trace `barge_echo_suppressed`。

### 3.2 0002：barge 最小帧数 v3（含短句 finalize 守卫）

- **根因**：`VAD_ONSET_FRAMES=4`（64 ms）即打断；backchannel 嗯/对/好啊（220–380 ms 活性）全部超过 64 ms。仅限制 `speech_barge_in` 触发还不够：probe 帧到达压缩使 245 ms WAV 也累计 ≥16 个 VAD 语音帧，且显式 EOS/text_endpoint 的 `_finalize_user_turn` 路径会以 `new_turn` 取消当前回复。
- **v3 修复**：thinking/speaking 时 `speech_barge_in` 需要连续 `VAD_BARGE_MIN_FRAMES` 帧（可选概率阈值）；并在 `_finalize_user_turn` 增加守卫：若 thinking/speaking 且缓冲 `len(audio_s16) <= _barge_min_frames * hop_size`，取消 spec 任务并丢弃该短句（trace `barge_short_ignored`），不递增 epoch、不取消当前回复。使用 `<=` 边界是因为 `好啊` 活跃 380 ms 在 16 ms 帧对齐下正好覆盖 28 帧（448 ms 缓冲）。

### 3.3 0003：TTS 已发射后不重试重复前缀

- **根因**：`_tts_stream_clause` 对非最终候选（如 `'首先。'`）在已发出 4 chunks（~0.8 s）后触发 tail-silence abort，原逻辑 `tail_aborted and not last_attempt` 不允许接受，进入 retry 重新合成并再次播出前缀 → 输出 36080 ms（重复），且旧 socket BrokenPipe。
- **修复**：`emitted and (no_dup_prefix or not (tail_aborted and not last_attempt))`，已发射即接受并打印 `[gw-tts] tail-cut ...`。

## 4. 修复前后实测（NX 隔离端口 18400–18404，全部 run errors=0）

| 项 | 修复前（F0 / 基线 E） | 修复后 | 说明 |
|---|---|---|---|
| TTS 重复前缀（`noise_babble_s10/s00_p04_long_pause600`） | F0/E：输出 **36080 ms**，retry 2，tailcut 0，重复前缀；roundtrip HTTP 400（>30 s） | **F1**（`TTS_RETRY_NO_DUP_PREFIX=1`）：**35280 ms**（-800 ms），retry 2→**1**，tailcut **1**，无重复前缀，ASR exact 保持；roundtrip 仍 HTTP 400（35.28 s>30 s） | 6/6 exact 保持；clean_w00 TTFA 607.3→646.0 ms（+~40 ms）；`gap400` 仍 exact |
| 回声回路 -12/-20 dB barge | F0/E/A：**3 次** `speech_barge_in`（stopOnset ~99–100 ms），旧回合被切，产生自问自答回合 | **F2/F2d/F3/F4**（`BARGE_IN_ECHO_GUARD=1`）：**0 次 barge**，旧 LLM 4-clause 全文保留（ep1 10.32 s），followup exact，`fu_barge=0` | F2d 诊断：m12 278 帧 maxC=1.0，suppressed 203（strongF 166 / strongH 28 / weak_f 11 / weak_h2 1）；m20 276 帧 maxC=1.0，suppressed 203（strongF 157 / strongH 28 / weak_f 20 / weak_h2 1） |
| 非回声帧误抑检查（F2d） | — | 真打断 maxC 0.942、backchannel 0.781/0.794、babble 0.801、white 0.797；**suppressed_frames 全为 0** | 阈值分离明显（强匹配要求 ≥0.95 且连续 2 帧+位置锁） |
| 短 backchannel barge（嗯/对/好啊） | F0/E：三者均 barge=1（stopOnset 28.7–37.4 ms）；A 嗯 barge=1 | **F3**（min16）：仍 barge=1（16 帧不足，~245 ms 压缩 WAV 已达 16 帧；且旧 finalize 路径）；**F5**（min20）：嗯/对 barge=0，**好啊仍 barge=1**（stopOnset 289.1 ms）；**F4**（min28，0002 v3 `<=`）：**三者全部 barge=0**，旧回复完整保留，followup exact（TTFA 677.0/716.7/737.8 ms） | F4 还意外使 white -12 dBFS 噪声 barge=0（VAD 未连续 28 帧，非原则性修复）；babble -18 dBFS 仍 barge=1（stopOnset 434.7 ms） |
| 真打断（6 个 true_interrupt 用例） | F0/E：barge=1，stopTrigger 37.3–69.3 ms，旧回合切、新回合/追问 exact | **F4**：全部 barge=1（`speech_barge_in`），stopOnset **429.8–461.0 ms**（比 E 慢 ~+390 ms），oldfin=False、newfin=True、followup exact、无 stale chunk、`last_state=idle` | F3 stopTrig 236.7–269.7 ms（min16 仍失败 backchannel）；F5 ~302 ms（仍失败好啊）；延迟代价 = (N-4)×16 ms |
| 客户端 JSON barge | E/A：1/2 次，followup exact | F4：barge=1 `client_barge_in` 2.5 ms，newfin=True，followup exact | 不经过 VAD，min-frames 不影响 |
| 上下文保留（`bi_context_followup`） | E：ctx=True | F4：barge=1，ctx=True，followup exact | 打断后仍保留上下文 |
| 降质回归（F1/F3/F4 小样本） | — | F1 6/6 exact；F3 5/5 exact；F4 clean_w00 exact（TTFA 610.0 ms，underrun 0，replay margin +209 ms） | fix2/fix3 非阻塞门禁失败 `F3:replay_strict_pass=2/5`、`F3:gw_retry_total=4`（如实保留） |

> 指标口径（与 `docs/assets/degraded_manifest.json` 的 `metric_definitions` 一致）：roundtrip CER 均值/最大仅统计成功有效行，排除 HTTP400/错误行（E 基线 valid_n=96 / nonnull_n=98 / error_count=2；F0/F1/F3 各 2 个 long_pause babble HTTP400 不计入 CER）；underrun p50 同时给出 runner 上中位数 `sorted[n//2]`（E 107.6 ms）与 final_analysis 下中位数 `sorted[round((n-1)*0.5)]`（E 69.5 ms），标准中位数 88.55 ms；manifest `generated_utc` 为原始矩阵生成时间，`updated_utc`/`provenance` 为后续 fix runs、音频产物与 NX 核对时间。

对应 NX 运行：baseline `20261218T050326Z_degraded`（148 行）；fix1 `20261218T055455Z_degraded_bargefix1`；echo smoke v2/v3 失败与 v4 通过 `20261218T071715Z_degraded_echosmoke3`；fix2 `20261218T072120Z_degraded_fix2`（54 行，F2/F2d/F3/F4 + 修复 probe 复测）；fix3 `20261218T075038Z_degraded_fix3`（15 行，0002 v2）；fix4 `20261218T075849Z_degraded_fix4`（12 行，0002 v3，F4/F5）。所有 run 均经 `nx_locked.sh` 串行、全新 run dir、结束清理并验证端口/`.active_run.json`。

## 5. 权衡与残余风险

- **0001 回声守卫**：v4 只针对确定性线性衰减延迟回声（80/100 ms，-12/-20 dB）；对房间混响、扬声器非线性、时钟漂移、不同 TTS 语音/重采样差异、双讲（用户同时说话降低互相关）鲁棒性有限；每帧 FFT+滑窗相关增加 gateway CPU；新 WS 纯 `leakback_only`（无本会话助手参考 PCM）不受保护；单帧偶然强相关被 min_consec=2 与位置锁抑制但极端近静音/合成语音仍需真机 AEC 验证。
- **0002 最小帧数**：固定阈值是“短附和词/短噪声误切”与“真实打断停止延迟”的直接权衡；`VAD_BARGE_MIN_FRAMES=28`（~448 ms）会丢弃**真实但极短**的命令（如单字“停”在助手说话期间），并增加 ~390 ms 打断延迟；更长的 backchannel（如“好的没问题”）或持续 babble 噪声超过阈值仍会触发 barge；min28 对 white 噪声的通过属于偶然（VAD 帧不足 28），不是通用噪声抑制；更优方案需 ASR 语义判别/双工 AEC，本轮未实现。
- **0003 TTS 重试**：接受已发射后的 tail-cut 可能截掉语义关键尾部（本测试截在尾静音/重复起音处，roundtrip ASR exact）；>30 s 长回复仍超 roundtrip ASR 30 s 限制（HTTP 400），与重复前缀无关。
- 以上补丁未开启任何默认行为变更；是否启用 `VAD_BARGE_MIN_FRAMES=28` 需产品按打断延迟预算（+~390 ms）与误切容忍度决策。
