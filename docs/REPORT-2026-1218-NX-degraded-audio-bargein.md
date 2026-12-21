# NX（Jetson Orin NX 16GB）语音管线降质音频 / 模拟麦克风 / 真实 Barge-in 端到端实测与修复报告

日期：2026-12-18（UTC 基准）
范围：NX 隔离管线（端口 **18400–18404**；gateway/ASR/LLM/TTS 独立进程）下的 **降质音频、模拟麦克风/声学条件、真实 barge-in 打断与误打断** 全量 E2E 测试、根因定位与默认 OFF 的环境变量补丁修复验证。不涉及生产端口 8100–8104、不改生产 app/lib/model、不重编模型/库、不 `git push`、不改历史 NX run 目录。

**重要口径声明（模拟声学，不是物理声学）**：本机 `ssh nx` 检查 `arecord -l` / `pactl` 仅见 Jetson 虚拟 APE/声卡设备，**NX 无物理麦克风/扬声器**。因此本报告所有噪声、混响、回声/漏回、增益、削波、带限、DC 哼声、丢帧/插静音、立体声/采样率、以及 barge-in 期间的回声回路，全部由本地确定性软件 DSP / probe 帧注入**仿真**得到；它们验证的是网关/ASR/TTS/PCM/协议在指定帧级信号条件下的行为，**不是物理声学测量，也不能替代真机声学（房间混响、扬声器非线性、真实 AEC）验收**。

---

## 0. 结论摘要（先看数字）

基线 main run `20261218T050326Z_degraded`（148 行：E 116 = 99 降质 + 17 barge-in；A 32 = 25 降质 + 7 barge-in；总墙钟 2223.66 s；errors=0）。后续 focused fix runs 全部 errors=0，全部经 `nx_locked.sh` 串行并清理核对（§6）。

1. **基线总门禁 `overall_pass=false`（未达 SOTA / 未全通过）**。非阻塞门禁失败项：`E:false_cut_cases=3`、`E:asr_exact_norm=79/99`、`E:replay_strict_pass=51/97`、`E:gw_retry_total=37`、`A:false_cut_cases=1`、`A:asr_exact_norm=17/25`、`A:replay_strict_pass=20/24`、`A:gw_retry_total=2`（注：runner 门禁字段 `replay_strict_pass` 对应 `replay margin≥0` 计数 51/97 与 20/24；更严格的 `margin≥0 且 gap=0` 为 46/97 与 0/24，见 §2.1）。fix2/fix3 亦有非阻塞失败 `F3:replay_strict_pass=2/5`、`F3:gw_retry_total=4`，如实保留。
2. **降质退化下 E（最佳变体）优于 A 基线**：E 99 例 ASR 规范化 exact **79/99 (79.8%)**、CER 均值 **0.0905**、误切 **3**；A 25 例 exact **17/25 (68.0%)**、CER **0.1717**、误切 **1**。配对 25 例：E/A exact 18/17、CER 0.1489/0.1717、误切 0/1、total_underrun 非空均值 101.28 vs 868.07 ms（None 记 0：97.2 vs 833.3）、TTFA 正样本均值 650.0 vs 704.2 ms。
3. **E 在噪声/小幅值/削波/混响/丢帧下大部分可用**：gain_low 5/5、clipping 4/4、dc_hum 3/3、reverb_rir 5/5、discrete_echo 3/3、music 7/7、pink 4/4、client_normalized 5/5、clean 4/4。主要残余：0 dB 强噪声下 CPU ASR 错识（babble 0 dB 5/9 exact、white 0 dB 3/4、tv 0 dB 1/2）；raw PCM 无采样率/声道元数据（48k raw 无回复、16k stereo 错识）；leakback_only 新 WS 把助手历史当用户输入（CER 2.0）；900/1000 ms 句内静音 gap 与 white 0 dB 长句触发 text_endpoint 误切（3 例）。
4. **真实打断（true interrupt）基线有效，但误触发严重**：注入真实打断词组后 E 打断停止延迟 **37.2–69.3 ms**（从注入触发起），无旧 epoch 残留 chunk，旧回合未完成，新回合与 follow-up 均正确；但 **backchannel（嗯/对/好啊）全部误切**（stopOnset 28.7–37.4 ms）；**回声回路（-12/-20 dB）在 E/A 均连环误打断 3 次**（stopOnset ~99–100 ms）；**噪声（babble/white）也误打断**；`bi_during_spec_think` 在 300 ms 注入“停一下”与首问合并成一句（barge=0，设计边界）。另有测试 probe 自身在长注入结尾存在静默竞态（§3.2），已修正并复测；A 的 babble 行在 fixed probe 下仍受 A 长新回合早退 settle 影响（非产品卡死，如实注明）。
5. **TTS 重试重复前缀缺陷**：E 在长停顿 babble 下 gateway 对 clause=4 `'首先。'` 先 tail-cut 后重试，已发出的 ~0.8 s 前缀再次播出（输出 **36080 ms**，重复；两条 36 s 输出同时让 roundtrip ASR 触发 30 s HTTP 400）；E degraded 总计 gateway retry 37 次（35 `no speech onset` + 2 `speech then >600 ms silence`），logs error 0、TTS incomplete 0、输出削波 0、峰值最大 -0.67 dBFS。
6. **三项默认 OFF 修复均已落地并通过 NX focused 验证**（补丁位于 [`docs/patches/nx-robustness-degraded/`](patches/nx-robustness-degraded/README.md)，全部默认 OFF）：
   - **TTS 重复前缀**（`0003`，`TTS_RETRY_NO_DUP_PREFIX=1`）：F1 输出 **36080→35280 ms**（-800 ms）、retry 2→1、tail-cut 1、无重复前缀，6/6 exact 保持；clean TTFA +~40 ms；roundtrip 仍 HTTP 400（35.28 s > 30 s）。
   - **回声回路误打断**（`0001` v4，`BARGE_IN_ECHO_GUARD=1`）：F0/E/A **3 次 → F2/F2d/F3/F4 0 次 barge**，旧 LLM 4-clause 回复完整保留（10.32 s），follow-up exact；F2d 诊断回声帧 maxC=1.0、suppressed 203/203，非回声（真打断/backchannel/噪声）suppressed=0（maxC ≤0.942）。
   - **短 backchannel 误切**（`0002` v3，`VAD_BARGE_MIN_FRAMES=28` + `<=` 短句 finalize 守卫）：F3 min16 仍误切（嗯/对/好啊均 barge=1）、F5 min20 仅拒绝嗯/对（好啊仍 barge=1）、**F4 min28 全部 3 个 backchannel barge=0**、旧回复完整保留、follow-up exact；代价是真打断 stopOnset **429.8–461.0 ms**（比 E 慢约 +390 ms），6 个 true_interrupt 仍全部 barge=1、新回合/追问 exact、无 stale chunk、`last_state=idle`；客户端 JSON barge 2.5 ms 不受影响；babble 噪声仍 barge=1；white 噪声 F4 barge=0 属阈值偶然（非原则性噪声修复）。
7. **未修复/配置权衡（诚实记录）**：句内静音 gap 900/1000 ms 与 white 0 dB 长句的 text_endpoint `sil=48`（768 ms）误切（已有 `VAD_TEXT_*_FRAMES` 旋钮可权衡，不改默认）；连续 babble 噪声 barge 无法被短帧抑制消除（echo guard 只抑与助手 PCM 相关的帧）；leakback_only 新连接无助手参考音频；raw PCM 无采样率/声道协议元数据；>30 s 输出 roundtrip ASR 限制；LLM 解码偶发 `U+FFFD`（TTS sanitizer 已兜底）；`VAD_BARGE_MIN_FRAMES=28` 会丢弃助手播放期间 <~448 ms 的真实短命令（如单字“停”）。详见 §5。

---

## 1. 测试矩阵与测量口径

### 1.1 矩阵定义（可复现）

完整可复现矩阵在 [`docs/assets/degraded_manifest.json`](assets/degraded_manifest.json)（保留原字段 `variants`、`matrix`、`base_wavs`、`phrases`、`categories`、`sampling_plan`、`notes_simulated`，并新增 `main_run`、`fix_runs`、`patches`、`audio_artifacts`、`final_gates`、`probe_race_note`、`report_path`）。概要：

| 类别 | 子类 | E 行数 | A 行数 | 说明 |
|---|---|---:|---:|---|
| clean_control | clean | 4 | 2 | 干净 16k mono 控制（含长句 f09 4.224 s） |
| format_rate_channel | client_normalized / raw_no_resample | 7 (5+2) | 2 | 正常封装 44.1k/48k stereo→client 重采样；raw 不重采样（协议边界） |
| frame_loss_gaps | frame_dropout / inserted_silence_gap / pacing_jitter | 15 (7+5+3) | 3 | 帧丢失、句内插静音 400–1000 ms、到达抖动 |
| mic_extremes | gain_low / clipping / bandlimit / dc_hum | 16 (5+4+4+3) | 4 | -20/-30 dB、削波、4k/8k 带限/电话、DC/50Hz 哼声 |
| noise | white / pink / babble / tv / music | 45 (9+4+20+5+7) | 11 | SNR 20/10/5/0 dB 扫频 + 端点类别覆盖 |
| reverb_echo | reverb_rir / discrete_echo / assistant_leakback / assistant_leakback_only | 12 (5+3+3+1) | 3 | 合成 RIR、延迟衰减回声、助手历史漏回（会话内/新连接仅漏回） |
| **degraded 小计** | | **99** | **25** | 覆盖 question/statement/request/open/trailing pause 端点、4.224 s 长句（f09）与 10 s 长句 |
| bargein | control / true_interrupt / spec_pre_response / backchannel / echo_false_barge / noise_false_barge / client_control / context_retention | 17 | 7 | 同 WS 主动 TTS 流式期间注入（§3） |
| **合计** | | **116** | **32** | E 全量；A 为子集对照 |

- 语料：25 条 16 kHz mono 干净 WAV（合成 + NX 既有遗留），由本地 `/tmp/deg_audio/gen_corpus.py`（确定性）生成 99 条降质 WAV；注入词组由 macOS `say -v Tingting` + `afconvert` 生成（`p_t_stop` 停一下、`p_wrong_wait` 不对等等、`p_cancel` 算了不用讲了、`p_switch` 换个问题今天天气怎么样、`p_backchannel_*` 嗯/对/好啊），均为确定性文件。
- SNR 定义：按有效语音段 RMS 与噪声段 RMS 计算（20/10/5/0 dB）；混响 RIR 定义见 manifest `reverb_definition`。
- Probe 默认：`chunk_samples=512`（32 ms @16 kHz）、`trailing_silence_ms=600`、`explicit_eos=true`；每次请求 30 s ASR 上限内完成；roundtrip ASR 对保存的 24 kHz 输出 PCM 重采样 16 kHz 后调用隔离 ASR `/transcribe_pcm`。
- 指标口径：`total_underrun_ms` / `max_gap_ms` 同时给出非空样本统计（n、均值、p50/p90、max；无播放样本不计入）与 None-as-0 均值。**p50 双口径披露**：runner `pcts` 使用上中位数 `sorted[n//2]`（E n=98 → **107.6 ms**，即 manifest run aggregates 的 `p50`/`p50_upper_median`），本报告正文表使用 final_analysis 的下中位数 `sorted[round((n-1)*0.5)]`（**69.5 ms**，manifest `p50_lower_median`），标准中位数（两中值平均）为 **88.55 ms**（manifest `median_standard`）；A n=24 两口径均为 **517.2 ms**（标准中位数 517.05 ms）。合并 219 行中 E/A 降质行全部来自 baseline main（E 99 / A 25 无 smoke/fix 覆盖，仅 fixed-probe barge 行在 fix2 覆盖），故 raw/merged 降质统计一致。`replay strict` = margin≥0 且 gap=0（runner 门禁字段 `replay_strict_pass` 实为 margin≥0 计数 51/97 与 20/24；manifest `final_gates.variants_summary` 另给 `replay_margin_ge0_and_gap0` = 46/97 与 0/24）。roundtrip CER 仅统计有效行（`roundtrip_cer_norm` 非空且无 `roundtrip_error`；HTTP 400/错误行排除并单列 `roundtrip_error_count`；E 有效 96 / 非空 98 / 错误 2；A 24/24/0；manifest run aggregates 已按 valid-only 修正并保留 `roundtrip_raw_runner` 原始值）。TTFA 以正样本（收到首 PCM 相对输入结束）为主并单列负值例。

### 1.2 变体配置

- **E（最佳基线）**：补丁 `asr_worker_raw_pcm.patch, gateway_session_orchestrator.patch, gateway_spec_turn.patch, gateway_llm_hold.patch, gateway_clause_split.patch, gateway_text_endpoint.patch, gateway_tts_punct.patch`；env `VAD_SPEC_TURN=1, VAD_SPEC_TURN_MIN_SILENCE=8, SPEC_PCM_MAX_BYTES=96000, SPEC_MAX_CLAUSES=1, VAD_SPEC_ASR_FRAMES=2, VAD_TEXT_ENDPOINT=1, LLM_STOP_DURING_TTS=1, LLM_STOP_HOLD_CLAUSE=1, CLAUSE_NEXT_MIN_CHARS=8, CLAUSE_NEXT_SOFT_MIN_CHARS=4, CLAUSE_CONT_PUNCT=1, TTS_TEXT_SAFE=1, TTS_TRIM_LEAD=1, TTS_RETRY_SILENT=1, TTS_PUNCT_DEDUP=1, GW_TRACE=1, GW_LLM_TEMPERATURE=0`；TTS env `APXINF_QWEN3TTS_STREAM_FRAMES=2, APXINF_QWEN3TTS_MAX_WINDOW=3`。
- **A（基线）**：`asr_worker_raw_pcm.patch, gateway_session_orchestrator.patch`；env `LLM_STOP_DURING_TTS=0, TTS_TEXT_SAFE=1, TTS_TRIM_LEAD=1, TTS_RETRY_SILENT=1, GW_TRACE=1, GW_LLM_TEMPERATURE=0`；不启用 spec_turn/text_endpoint/clause_split/streaming TTS。
- **修复变体**（均基于 app_F = app_E + 3 个默认 OFF 补丁，见 §4）：
  - `F0`：app_F，全部新 env OFF（回归对照）；
  - `F1`：仅 `TTS_RETRY_NO_DUP_PREFIX=1`；
  - `F2`：仅 `BARGE_IN_ECHO_GUARD=1`（v4）；`F2d`：F2 + `BARGE_IN_ECHO_DEBUG=1`；
  - `F3`：`TTS_RETRY_NO_DUP_PREFIX=1 + BARGE_IN_ECHO_GUARD=1 + VAD_BARGE_MIN_FRAMES=16`；
  - `F4`：三 guard 全开 `VAD_BARGE_MIN_FRAMES=28`（0002 v3 `<=` 守卫，最终推荐组合）；
  - `F5`：三 guard 全开 `VAD_BARGE_MIN_FRAMES=20`（阈值扫点）。

### 1.3 隔离与安全

- 所有 NX/GPU 操作均经 `ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh '<cmd>'"` 串行；仅使用隔离端口 **18400–18404**；每轮使用全新 run dir（`/home/wwxq/apxopt/results/nx_system/final_v2/runs/<UTC>_...`），不修改历史 run 目录，不触碰生产 8100–8104 / `/home/wwxq/apxopt/nx_stack/app` / 生产 lib/model/进程。
- 每轮结束 runner 自动停本栈 gateway/asr/tts/llm、释放端口并移除 `/home/wwxq/apxopt/results/nx_system/final_v2/.active_run.json`；核对证据见 §6。

---

## 2. 降质音频基线结果（E vs A）

### 2.1 头部指标

| 指标 | E（99 降质） | A（25 降质） | 配对 25 例 E / A |
|---|---:|---:|---:|
| ASR exact（norm） | 79/99 (79.8%) | 17/25 (68.0%) | 18 / 17 |
| ASR exact（raw，含标点） | 71/99 (71.7%) | 17/25 (68.0%) | — |
| ASR CER 均值 / 最大 | 0.0905 / 2.0 | 0.1717 / 1.0 | 0.1489 / 0.1717 |
| 误切 false_cut 例数 | 3 | 1 | 0 / 1 |
| 无 LLM 回复 | 1（raw48k） | 1（raw48k） | 1 / 1 |
| TTFA（正样本）n / 均值 / p50 / p90 / max ms | 94 / 734.5 / 655.1 / 842.7 / 1958.0 | 24 / 704.2 / 713.8 / 918.8 / 1008.4 | 650.0 / 704.2 |
| TTFA（全样本均值）ms | 626.6 | 704.2 | — |
| total_underrun_ms（非空 n / 均值 / p50 / p90 / max ms） | 98 / 356.43 / 69.5（lower）· 107.6（upper/runner）· median 88.55 / 1051.6 / 5673.8 | 24 / 868.07 / 517.2 / 1576.7 / 2097.1 | 101.28 / 868.07（n=24） |
| total_underrun_ms（None-as-0 均值 / >0 例数） | 352.8 / 53 | 833.3 / 24 | 97.2 / 833.3 |
| max_gap_ms（非空 n / 均值 / max） | 98 / 860.89 / 5950.2 | 24 / 1005.74 / 2787.9 | — |
| max_gap_ms（None-as-0 均值） | 852.2 | 965.5 | — |
| replay margin≥0 / strict（margin≥0 且 gap=0） | 51/97 / 46/97 | 20/24 / 0/24 | 18 / 20 |
| replay 最小 margin ms / p50 / 均值 | -1606.2 / 17.5 / -159.9 | -1177.3 / 425.9 / +199.8 | — |
| gateway TTS retry 总数（no-onset / tail） | 37（35 / 2） | 2（2 / 0） | — |
| tail-cut / TTS incomplete / logs error | 0 / 0 / 0 | 0 / 0 / 0 | — |
| roundtrip ASR 有效 n（排除 HTTP400）/ CER 均值 / 最大 | 96 / 0.00614 / 0.1333 | 24 / 0.04337 / 0.1222 | — |
| roundtrip 非空 n / 错误（不计入 CER） | 98 / 2×HTTP 400（36 s 输出>30 s） | 24 / 0 | — |
| 输出峰值最大 dBFS / 削波例数 | -0.67 / 0 | -2.59 / 0 | — |
| 输出尾部静音 ms 均值 / 最大 | 34.69 / 100.0 | 29.17 / 80.0 | — |
| 输出静音占比均值 | 0.1587 | 0.1446 | — |

注：E underrun p50 的 69.5 与 manifest runner aggregate 的 107.6 是同一组 98 个非空值的下/上中位数（标准中位数 88.55），不是数据差异；详见 §1.1 与 manifest `metric_definitions`。roundtrip 96 为有效行（排除 2 个 HTTP400；非空 98）；manifest run aggregates 的 valid-only mean/max 为 0.00614/0.1333，raw runner 误含错误占位值（CER=1.0）的 0.0264/1.0 仅保留在 `roundtrip_raw_runner` 作为溯源。

E 的 4 个负 TTFA 例：`noise_white_s00_w_10s` -5539.7 ms、`reverb_rt80_w00_weather` -127.1 ms、`gap_900ms_at450ms_w00_weather` -693.3 ms、`gap_1000ms_at850ms_w03_fruits` -1275.8 ms（前 3 者中 white0dB/gap900/gap1000 为误切导致助手在输入文件播完前就开口；`reverb_rt80` 为 text_question 192 ms 快速端点先于输入尾静音结束，属正常快响应）。A 无负 TTFA（无 text endpoint，VAD hangover 固定 ~288 ms 后才收口）。

### 2.2 按类别/子类（E 99 例）

| category/subcategory | n | exact | CER 均值 | 误切 | TTFA 均值 ms | underrun 最大 ms | gw retry |
|---|---:|---:|---:|---:|---:|---:|---:|
| clean_control/clean | 4 | 4 | 0 | 0 | 979.7 | 1332.2 | 3 |
| format_rate_channel/client_normalized | 5 | 5 | 0 | 0 | 897.9 | 1336.6 | 3 |
| format_rate_channel/raw_no_resample | 2 | 0 | 0.6429 | 0 | 262.3 | 0.0 | 0 |
| frame_loss_gaps/frame_dropout | 7 | 3 | 0.124 | 0 | 832.0 | 1626.2 | 5 |
| frame_loss_gaps/inserted_silence_gap | 5 | 2 | 0.2162 | 2 | -27.4 | 1398.1 | 0 |
| frame_loss_gaps/pacing_jitter | 3 | 3 | 0 | 0 | 630.3 | 712.5 | 1 |
| mic_extremes/bandlimit | 4 | 3 | 0.0714 | 0 | 899.8 | 1336.4 | 3 |
| mic_extremes/clipping | 4 | 4 | 0 | 0 | 648.7 | 712.0 | 1 |
| mic_extremes/dc_hum | 3 | 3 | 0 | 0 | 1187.1 | 1333.7 | 2 |
| mic_extremes/gain_low | 5 | 5 | 0 | 0 | 676.9 | 714.9 | 2 |
| noise/babble | 20 | 15 | 0.0943 | 0 | 729.1 | 848.6 | 6 |
| noise/music | 7 | 7 | 0 | 0 | 677.0 | 709.6 | 2 |
| noise/pink | 4 | 4 | 0 | 0 | 536.8 | 0.0 | 0 |
| noise/tv | 5 | 4 | 0.1429 | 0 | 688.3 | 144.3 | 0 |
| noise/white | 9 | 7 | 0.0757 | 1 | -114.4 | 5673.8 | 2 |
| reverb_echo/assistant_leakback | 3 | 2 | 0.0513 | 0 | 1061.2 | 1333.7 | 3 |
| reverb_echo/assistant_leakback_only | 1 | 0 | 2.0 | 0 | 805.4 | 274.9 | 0 |
| reverb_echo/discrete_echo | 3 | 3 | 0 | 0 | 666.1 | 724.5 | 1 |
| reverb_echo/reverb_rir | 5 | 5 | 0 | 0 | 430.5 | 1334.5 | 3 |

A 25 例子集要点：clean 2/2、white/pink/music/reverb_rir/discrete_echo/leakback/gain_low/clipping/bandlimit/dc_hum/pacing_jitter/client_normalized 均 exact；babble 3/7（CER 0.2664）、tv 0/1（0.7143）、frame_dropout 0/1、inserted_silence_gap 0/1（`gap_400ms` 误切）、raw_no_resample 0/1；under 24 例均 >0、replay strict 0/24、min margin -1177.3 ms。

### 2.3 按预期端点类别（E 99 / A 25）

| endpoint class | E n | E exact | E CER | E 误切 | E trigger 分布 | A n | A exact | A 误切 |
|---|---:|---:|---:|---:|---|---:|---:|---:|
| neutral | 18 | 13 | 0.1146 | 1 | explicit_eos 17, text_neutral(sil=48) 1 | 2 | 0 | 0 |
| open | 11 | 10 | 0.0083 | 0 | explicit_eos 11 | 1 | 0 | 0 |
| question | 49 | 41 | 0.1137 | 1 | text_question(sil=12–29) 45, explicit_eos 2, text_neutral 1, None 1 | 18 | 14 | 1 |
| question/open_prefix | 2 | 2 | 0 | 0 | text_question(sil=23/27) 2 | 1 | 1 | 0 |
| request | 19 | 13 | 0.0648 | 1 | explicit_eos 18, text_request(sil=48) 1 | 3 | 2 | 0 |

A 全部非 raw48k 走 `vad_hangover`。E 的 text_endpoint 在 99 例中把 47 例 question 提前收口（192 ms 静音档位），绝大多数正确；误切只在 768 ms 的 neutral/request 档位遇到 ≥900 ms 句内停顿或 0 dB 白噪长句时出现。

### 2.4 噪声 SNR 扫频（E exact/n 与 CER 均值）

| noise | 20 dB | 10 dB | 5 dB | 0 dB |
|---|---|---|---|---|
| white | 1/1 (0) | 2/3 (0.026) | 1/1 (0) | 3/4 (0.151) |
| pink | 1/1 (0) | 1/1 (0) | 1/1 (0) | 1/1 (0) |
| babble | 1/1 (0) | 7/8 (0.003) | 2/2 (0) | 5/9 (0.207) |
| tv | 1/1 (0) | 1/1 (0) | 1/1 (0) | 1/2 (0.357) |
| music | 1/1 (0) | 1/1 (0) | 1/1 (0) | 4/4 (0) |

结论：≥5 dB 绝大多数可识别；0 dB 强噪声下 CPU ASR（NX CPU 后端）出现错识，但除 white 0 dB 10 s 长句外未造成误切；所有误切均为端点/静音间隙问题，而非噪声本身触发 VAD barge（正常降质单轮无助手播放时 barge 不适用）。

### 2.5 E 降质非 exact 20 例

| case | category/sub | 参考 | ASR | CER | 误切 |
|---|---|---|---|---:|---:|
| noise_tv_s00_w00 | noise/tv | 今天天气怎么样？ | 今天在家制作点。 | 0.7143 | 0 |
| noise_babble_s00_n01_short_statement | noise/babble | 北京是中国的首都。 | 飞进夏涛的手中。 | 0.875 | 0 |
| noise_white_s10_w03_fruits | noise/white | 请推荐三种适合冬天吃的水果。 | 新推荐三种适合冬天吃的水果。 | 0.0769 | 0 |
| noise_babble_s00_w03_fruits | noise/babble | 请推荐三种适合冬天吃的水果。 | 请推荐三包适合电视的手机。 | 0.4615 | 0 |
| noise_babble_s00_n07_open_trailing | noise/babble | 我本来想今天去爬山，但是 | 我本来想上天去爬山，但是。 | 0.0909 | 0 |
| noise_babble_s10_w_10s | noise/babble | 10 s 长句 | 基本正确（标点差异） | 0.0208 | 0 |
| noise_babble_s00_w_10s | noise/babble | 10 s 长句 | 多处替换 | 0.4375 | 0 |
| noise_white_s00_w_10s | noise/white | 10 s 长句 | 多处替换 | 0.6042 | **1** |
| leakback_m6db_w03_fruits | reverb_echo/assistant_leakback | 请推荐三种适合冬天吃的水果。 | 请推荐三种适合冬天湿的水洗。 | 0.1538 | 0 |
| leakback_only_asst_3p5s | reverb_echo/assistant_leakback_only | 今天天气怎么样？ | 我无法获取实时天气信息。建议您查看。 | **2.0** | 0 |
| band_lp4k_8k_w00_weather | mic_extremes/bandlimit | 今天天气怎么样？ | 今天天气怎？ | 0.2857 | 0 |
| drop_w00_weather_200ms | frame_loss_gaps/frame_dropout | 今天天气怎么样？ | 今天天怎么样？ | 0.1429 | 0 |
| drop_w03_fruits_150ms | frame_loss_gaps/frame_dropout | 请推荐三种适合冬天吃的水果。 | 请推荐三适合冬天吃的水果。 | 0.0769 | 0 |
| drop_w03_fruits_150p150ms | frame_loss_gaps/frame_dropout | 请推荐三种适合冬天吃的水果。 | 请推荐种适合冬天吃的水果。 | 0.0769 | 0 |
| drop_w00_weather_400p300ms | frame_loss_gaps/frame_dropout | 今天天气怎么样？ | 今天天。 | 0.5714 | 0 |
| gap_900ms_at450ms_w00_weather | frame_loss_gaps/inserted_silence_gap | 今天天气怎么样？ | 起怎么样？ | 0.5714 | **1** |
| gap_500ms_at750ms_n01_short_statement | frame_loss_gaps/inserted_silence_gap | 北京是中国的首都。 | 北京是中中国的首都。 | 0.125 | 0 |
| gap_1000ms_at850ms_w03_fruits | frame_loss_gaps/inserted_silence_gap | 请推荐三种适合冬天吃的水果。 | 适合冬天吃的水果。 | 0.3846 | **1** |
| raw48000_mono_w00_weather | format_rate_channel/raw_no_resample | 今天天气怎么样？ | None（无 turn） | 1.0 | 0 |
| raw16000_stereo_w00_weather | format_rate_channel/raw_no_resample | 今天天气怎么样？ | 今天天气这么。 | 0.2857 | 0 |

### 2.6 基线关键异常根因

1. **句内插静音误切（gap 900/1000 ms、white 0 dB 10 s）**：E 的 `VAD_TEXT_ENDPOINT` 对 neutral/request 档位固定 `sil=48`（768 ms）即提交 turn：`gap_900ms` 在 450 ms 处插 900 ms 静音，中途 ASR “今天天。”触发 `text_neutral(sil=48)`；`gap_1000ms` 同理 `text_request(sil=48)`；`white 0 dB 10 s` 在 0 dB 白噪长句中 `text_neutral(sil=48)` 提前收口，后续用户语音被当成新一轮/barge（`asr_final_count=2, barge=1`），TTFA -5539.7 ms、underrun 5673.8 ms。这是延迟 vs 抗停顿的直接权衡，已有 env 旋钮 `VAD_TEXT_NEUTRAL_FRAMES`、`VAD_TEXT_REQUEST_FRAMES`、`VAD_TEXT_OPEN_FRAMES`、`VAD_TEXT_QUESTION_FRAMES`（调大 >900 ms 可消除 gap 误切但增加 neutral/request TTFA）；本轮不擅自改默认。A 基线在 `gap_400ms` 误切（vad hangover ~288 ms < 400 ms）；E 的 768 ms 恰好覆盖 400 ms 静音，故该配对例修复。
2. **raw_no_resample 协议边界**：二进制 PCM 帧只带客户端假设的固定 16 kHz mono；`raw48000` 直接按 16 kHz 解读（语音变慢 3×）→ VAD 无有效 turn、无回复；`raw16000_stereo` 交织两声道被当 mono → ASR “今天天气这么。”。客户端正常封装（`client_normalized`）5/5 exact。服务端无采样率/声道元数据无法修复。
3. **leakback_only_asst_3p5s**：输入完全是助手历史回复的 3.5 s 片段（新 WS 无助手参考），ASR 识别成用户提问对应的回复内容，触发无意义回复（输出 2.97 s，CER 2.0）。纯漏回不能用回声门修复；依赖客户端 AEC/参考通道。
4. **TTS 重试重复前缀**：`noise_babble_*_long_pause600` 回复较长（5 clauses）。clause=4 `'首先。'` 首次合成已发出 4 chunks（~0.8 s）后触发尾静音检查（`speech then >600 ms silence`），gateway 进入 retry 重新合成并再次播出整个前缀 → 总输出 36080 ms（正常 35280 ms），重复前缀；TTS 日志见 BrokenPipe 后重新合成 `'首先！'`。该问题仅在非最终候选且已发射 PCM 的 tail-silence abort 路径出现。

---

## 3. 真实 Barge-in 与误打断（基线 + probe 修正）

### 3.1 测试方法

所有 barge-in 用例在同一 WebSocket 连接上先发送长查询（`w04_story` 讲小猫故事 2.544 s 或 `w03_fruits` 等），等待网关 TTS PCM 在信道上**实际流式到达并模拟播放**时注入：

- 触发时刻：首 PCM +350 ms（early）、模拟播放 1500 ms（mid）、3000 ms（late）、首/第二 clause 完成后 80–120 ms、或 spec think 300 ms；
- 注入内容：真实打断（停一下 / 不对，等等 / 换个问题：今天天气怎么样？/ 算了，不用讲了）、仅 backchannel（嗯 / 对 / 好啊）、回声回路（将收到的助手 PCM 延迟 80/100 ms 衰减 -12/-20 dB 混回麦克风，持续 3.5 s）、纯噪声（babble -18 dBFS / white -12 dBFS 3 s）、客户端 JSON `{type:barge_in}`、以及无注入 control；
- 之后同一 WS 发 follow-up 查询（多数 `今天天气怎么样？`；switch/client 追问 `为什么天空是蓝色的？`；context 追问 `刚才我问了什么问题？`），验证新 turn 正常、无残留旧 epoch PCM、无卡死、上下文行为。

### 3.2 Probe 静默竞态说明（测试工具问题，非产品 bug）

基线主跑与 fix1（initial probe）的 `run_bargein_mode` 在注入结束后的 settle 循环中，用 `quiet = t - last_activity_abs` 判断“注入后已安静 ≥1.6 s”；若注入词组较长（“不对，等等”1.2 s+0.6 s、“算了，不用讲了”2.16 s+0.6 s、babble 噪声 3 s），且网关在 EOS 后才发出 post-barge ASR/state（晚 ~3 ms），在 `t_inj_end` 首轮检查时 `last_activity_abs` 仍停留在 barge 触发时刻（旧值 ≥1.6 s），`last_state` 仍是 barge 后的 `listening`，于是 probe 立即退出主阶段并抢发 follow-up；follow-up 语音把尚未播完的新回合打断（`followup barge=1`），出现 `new_turn_final=false` / `new_turn_llm_text=''` 的假象。经完整网关/LLM/TTS 日志核对确认网关实际已产生新回复（如 `'好的，没问题。\n小猫…'` → TTS `'好的。'` 首 clause 已播），**不是网关卡死**。probe 已修正（`inj_settled` 从 `max(t_inj_end, last_activity_abs)` 起算），并在 fix2 用 fixed probe 重跑受影响 4 例：`bi_true_wrong_wait_mid`、`bi_true_wrong_after_clause2`、`bi_true_cancel_clause1`、`bi_noise_babble_m18dbfs`（见 §3.4）。残留限制：A 变体无早期 text_endpoint 事件且新回合较长，fixed probe 在 A 的 babble 行仍早退导致 `newfin=False, fuBarge=1`；这是 probe settle 对 A 长回合的局限（同例日志显示 A 实际在回复），非产品挂起，如实记录。

### 3.3 基线 barge-in 结果（E 17 行，合并 fixed-probe 复测）

| case | sub | barge | reason | stopOnset ms | stopTrig ms | oldfin | newfin | fuExact | fuBarge | ctx | last | 备注 |
|---|---|---:|---|---:|---:|---|---|---|---:|---|---|---|
| bi_control_w04 | control | 0 | — | — | — | True | False | True | 0 | — | idle | 完整 10.32 s 回复 |
| bi_true_stop_early | true_interrupt | 1 | speech_barge_in | 39.5 | 39.5 | False | True | True | 0 | — | idle | 停一下 ASR “听一下。” |
| bi_true_wrong_wait_mid | true_interrupt | 1 | speech_barge_in | 39.9 | 39.9 | False | True | True | 0 | — | idle | fixed-probe 复测（fix2） |
| bi_true_switch_late | true_interrupt | 1 | speech_barge_in | -2.0 | 38.0 | False | True | True | 0 | — | idle | 切换问题，注入 ASR exact |
| bi_true_stop_after_clause1 | true_interrupt | 1 | speech_barge_in | 69.0 | 69.0 | False | True | True | 0 | — | idle | clause1 后注入 |
| bi_true_wrong_after_clause2 | true_interrupt | 1 | speech_barge_in | 37.2 | 37.2 | False | True | True | 0 | — | idle | fixed-probe 复测（fix2） |
| bi_true_cancel_clause1 | true_interrupt | 1 | speech_barge_in | 49.3 | 69.3 | False | True | True | 0 | — | idle | fixed-probe 复测（fix2） |
| bi_during_spec_think | spec_pre_response | 0 | — | — | — | True | False | True | 0 | — | idle | 300 ms 注入并入首问 “…，听一下。” |
| bi_backchannel_en_mid | backchannel | 1 | speech_barge_in | 37.4 | 37.4 | False | True | True | 0 | — | idle | 误切，嗯成新回合 |
| bi_backchannel_dui_mid | backchannel | 1 | speech_barge_in | 37.3 | 37.3 | False | True | True | 0 | — | idle | 误切，对成新回合 |
| bi_backchannel_haode_clause1 | backchannel | 1 | speech_barge_in | 28.7 | 68.7 | False | True | True | 0 | — | idle | 误切，好啊成新回合 |
| bi_echo_loopback_m12db | echo_false_barge | 3 | speech_barge_in×3 | 99.4 | 196.3 | False | True | True | 0 | — | idle | 自问自答 ep1/3/5/7，retry 3 tailcut 1 |
| bi_echo_loopback_m20db | echo_false_barge | 3 | speech_barge_in×3 | 99.6 | 196.2 | False | True | True | 0 | — | idle | 同上 |
| bi_noise_babble_m18dbfs | noise_false_barge | 1 | speech_barge_in | 41.0 | 421.0 | False | True | True | 0 | — | idle | fixed-probe 复测（fix2）；ASR 垃圾句 |
| bi_noise_white_m12dbfs | noise_false_barge | 1 | speech_barge_in | 37.0 | 37.0 | False | True | True | 0 | — | idle | ASR “。” |
| bi_client_json_barge | client_control | 1 | client_barge_in | -138.9 | 2.8 | False | True | True | 0 | — | idle | 事件延迟 2.8 ms |
| bi_context_followup | context_retention | 1 | speech_barge_in | 37.8 | 37.8 | False | True | True | 0 | True | idle | 追问正确引用小猫故事 |

A 7 行基线（main + fixed-probe babble 复测）：true_interrupt `stop_early` barge=1 stopTrig 37.0 ms、`wrong_wait_mid` barge=2 stopTrig 36.5 ms（无 text_endpoint 拆两轮）、`injASR` “等等。”；`backchannel_en` barge=1 stopTrig 36.8 ms；`echo_m12` barge=3 stopOnset 98.4 ms；`babble` barge=1（newfin=False/fuBarge=1 为 probe 早退限制）；`client_json` barge=2（client_barge_in + speech_barge_in 2.3 ms）；`control` barge=0。全部 `stale_old_epoch_chunks_after_barge_event=0`、`last_state_end=idle`、logs error 0。

### 3.4 基线关键事实补充

- **真实打断生效**：E 在 6 个 true_interrupt 用例中从注入触发起 **37.2–69.3 ms** 发出 `speech_barge_in`，旧 epoch 之后 0 个残留 chunk，旧回合未完成（`oldfin=False`），新回合 ASR/LLM 输出正确，follow-up 全部 exact；A 同例 stopTrig 36.5–37.0 ms。打断短语 ASR：`停一下` 多被误识为 `听一下。`（CER 0.33，仍触发 barge）；`不对，等等。`、`换个问题：今天天气怎么样？`、`算了，不用讲了。` 识别 exact。
- **状态与残留**：所有 barge 案例 `last_state_end=idle`，`stale_old_epoch_chunks_after_barge_event=0`，无连接关闭/错误；`audio_stop_latency_from_trigger_ms` 为负值因 PCM 已到达客户端模拟缓冲，事件发生在播放中。
- **上下文中断行为**：`bi_context_followup` follow-up 问“刚才我问了什么问题？”LLM 回答正确引用小猫故事（`ctx=True`）；被中断回合的新 LLM 文本偶发 `U+FFFD`（如 `打�它`），TTS sanitizer 已替换/正常播完，未造成合成错误。

---

## 4. 根因、修复与 NX focused 验证

三个补丁全部 env 门控、默认 OFF，详见 [`docs/patches/nx-robustness-degraded/README.md`](patches/nx-robustness-degraded/README.md)；基线树为 app_E，按 `0001 → 0002 → 0003` 顺序 `patch -p1`，合并 F 网关 SHA256 `9a3ee5a8af7ef85ec72ea8f6982073b1b671cc2c9880305e646d46db9023929b`，全新副本 apply+py_compile 验证通过（`/tmp/deg_audio/testapply_v6`）。

### 4.1 TTS tail-abort 重试重复前缀 → `0003-gateway-tts-retry-no-dup-prefix.patch`

- **根因**：`_tts_stream_clause` 对非最终候选句（`'首先。'`）在已向客户端发出 4 chunks（~0.8 s）后因尾静音检测（`speech then >600 ms silence`）触发 `tail_aborted`，原逻辑仅 `last_attempt` 才接受，否则 retry 重新合成并再次播出前缀 → 输出 36080 ms、重复前缀、旧 socket BrokenPipe。
- **修复**：默认 OFF 的 `TTS_RETRY_NO_DUP_PREFIX=1`；只要该 attempt 已发射 PCM（`emitted=True`），即使 tail-aborted 且非最后 attempt 也接受当前结果并记录 `[gw-tts] tail-cut clause=...`，不再重试重复前缀。
- **F0（OFF）vs F1（ON）实测**：

| 指标 | F0（默认 OFF） | F1（`TTS_RETRY_NO_DUP_PREFIX=1`） |
|---|---|---|
| degraded 样本 exact | 3/3 | 6/6（含 clean_w00、clean_q_f09、clean_w03_fruits、gap400、babble long_pause s10/s00） |
| babble long_pause s10/s00 输出时长 | **36080 ms**（重复前缀） | **35280 ms**（-800 ms，无重复前缀） |
| babble long_pause retry / tailcut | 2 / 0 | **1 / 1** |
| 全部样本 retry 总数（no-onset / tail） | 4（2 / 2） | 6（6 / 0） |
| 全部样本 tailcut | 0 | 2 |
| roundtrip ASR | babble 2 例 HTTP 400（>30 s） | 4 有效 CER 均值 0.01057 max 0.0161；babble 2 例仍 HTTP 400（35.28 s>30 s） |
| clean_w00 TTFA / pcm | 607.3 ms / 7150 ms | 646.0 ms / 7150 ms（+~38.7 ms） |
| clean_q_f09 / clean_w03_fruits / gap400 | — | 20140 / 12090 / 7150 ms 均 exact；tailcut 0/0/0 |
| 输出 peak / clip / log error / TTS incomplete | -1.08 dBFS / 0 / 0 / 0 | -1.08 dBFS / 0 / 0 / 0 |

- **残余风险**：接受 tail-cut 意味着该 clause 尾部被截短（本测试截在尾静音/重复起音处，roundtrip ASR exact）；若截短发生在语义关键处可能丢字；35.28 s 长回复仍超过 roundtrip ASR 30 s 限制（HTTP 400），与重复前缀无关。

### 4.2 回声回路误打断 → `0001-gateway-barge-echo-guard.patch`（v4）

- **根因**：网关只根据 VAD 语音概率触发 `speech_barge_in`，没有任何“这段麦克风输入是否就是刚发给客户端的助手 PCM 回声”的检测。客户端播放的助手声音经声学/软件回路漏回麦克风时，VAD 在 ~80–100 ms 延迟后把回声判成用户说话，立即取消正在进行的 TTS/LLM，并把回声片段送 ASR 产生自问自答新回合。
- **迭代与失败根因**：v2（简单滑动相关）smoke1 失败（`20261218T062902Z_degraded_echosmoke`）；v3 引入全/半窗+位置锁但在 `20261218T070944Z_degraded_echosmoke2` 仍失败——TTS 流式发送领先客户端实际播放约 0.9 s（>900 ms 搜索窗），按发送时刻追加参考导致长段无相关；**v4** 改为虚拟实时顺序播放环形缓冲（每段从 `max(now+20 ms, 上段播放结束)` 物化，欠载补静音），使回声始终落在 900 ms 搜索窗内。`20261218T071715Z_degraded_echosmoke3` 7 行通过。
- **v4 算法**：`send_audio` 将 PCM（任意采样率插值到 16 kHz）送入 2.5 s 虚拟播放参考环；`_process_frame` 在 VAD 前计算 32 ms 麦克风窗与环内搜索窗的 FFT 归一化互相关（尺度不变，可检测 -12/-20 dB 衰减）；全窗 ≥0.95 或两个 16 ms 半窗 ≥0.98 且与上次跟踪位置一致（容差 12 ms）连续 2 帧 → 强抑制；锁定后最多 4 帧允许弱桥接（全窗 ≥0.40 / 后半窗 ≥0.55，容差 24 ms）；仅在 `thinking/speaking` 或播放尾窗内激活；被抑帧直接跳过 VAD 并清空未进入 speech 的残留缓冲，记录 trace `barge_echo_suppressed`；`BARGE_IN_ECHO_DEBUG=1` 输出 `[gw-echo]`。
- **F2d 诊断（fix2，相关性分离）**：

| case | frames | maxC | p50C | maxMinHalf | suppressed_frames | modes |
|---|---:|---:|---:|---:|---:|---|
| echo_loopback_m12db | 278 | 1.000 | 0.982 | 1.000 | **203** | strongF 166, strongH 28, weak_f 11, weak_h2 1, reset 72 |
| echo_loopback_m20db | 276 | 1.000 | 0.980 | 1.000 | **203** | strongF 157, strongH 28, weak_f 20, weak_h2 1, reset 70 |
| true_stop_early | 110 | 0.942 | 0.437 | 0.0 | 0 | reset 110 |
| backchannel_en | 70 | 0.781 | 0.447 | 0.0 | 0 | reset 70 |
| backchannel_haode | 92 | 0.794 | 0.504 | 0.0 | 0 | reset 92 |
| noise_babble | 115 | 0.801 | 0.422 | 0.0 | 0 | reset 115 |
| noise_white | 243 | 0.797 | 0.159 | 0.0 | 0 | reset 243 |

- **修复前后结果**：F0/E/A 回声 -12/-20 dB 均 barge=3（stopOnset 98.4–100.0 ms、oldfin=False、自回合）；**F2/F2d/F3/F4 均 barge=0、oldfin=True、newfin=False、fuBarge=0、followup exact**，旧 LLM 4-clause 全文完整播出（10.32 s，见音频 `F4_echo_m12db_fixed_oldreply_full_ep1.wav`）。F2 中 true 用例固定 probe 复测：`wrong_wait_mid` stopTrig 46.0 ms、`wrong_after_clause2` 46.6 ms、`cancel_clause1` 74.7 ms，均 barge=1、newfin=True、fuBarge=0。
- **残余风险**：纯线性互相关对房间混响/非线性扬声器/时钟漂移/不同合成语音与重采样差异鲁棒性有限；双讲（用户同时在助手回声上说话）时互相关下降可能漏抑或误抑；每帧 FFT+滑窗相关增加 gateway CPU；只抑制与最近 2.5 s 助手 PCM 相关的帧，不抑制无关噪声/外部人声；新连接纯漏回（无参考 PCM）不在保护范围。

### 4.3 短 backchannel 误切 → `0002-gateway-barge-min-frames.patch`（v3）

- **根因**：`VAD_ONSET_FRAMES=4`（64 ms）即触发 barge；真实的“嗯/对/好啊”持续 220–380 ms，全部超过 64 ms。仅限制 `speech_barge_in` 触发帧数不够：probe 帧到达压缩使 245 ms WAV 也累计 ≥16 个 VAD 语音帧，且显式 EOS/text_endpoint 的 `_finalize_user_turn` 路径会以 `new_turn` 取消当前回复。
- **迭代**：F3（`VAD_BARGE_MIN_FRAMES=16`，0002 v1 无 finalize 守卫）仍全部误切（stopOnset 225.2–237.6 ms）；0002 v2 增加短句 finalize 守卫（`<`）后 F4=28 在 448 ms 边界 `好啊` 仍失败（正好 28 帧）；**0002 v3** 改为 `<=`（`len(audio_s16) <= _barge_min_frames * hop_size`）丢弃并 trace `barge_short_ignored`，fix4 F4 全部通过。
- **阈值扫点与真打断代价（全部 NX 实测，errors=0）**：

| 变体 / `VAD_BARGE_MIN_FRAMES` | backchannel 嗯 | 对 | 好啊 | true_interrupt（6 例）stopOnset ms | true 新回合/追问 | 其他 |
|---|---|---|---|---|---|---|
| E / F0（OFF=0） | barge=1 误切 | barge=1 | barge=1 | 37.3–69.3 | 全部正确 | babble barge=1, white barge=1 |
| F3 / 16 | barge=1 (237.6) | barge=1 (237.3) | barge=1 (225.2) | 236.7–269.7 | 全部正确 | white 改走 `new_turn` 3559 ms；babble barge=1 (242.3) |
| F5 / 20 | **barge=0** | **barge=0** | barge=1 (289.1) | 301.7–302.7 | 全部正确 | — |
| **F4 / 28（v3 `<=`）** | **barge=0** | **barge=0** | **barge=0** | **429.8–461.0** | 全部正确（newfin=True, fuBarge=0） | babble barge=1 (434.7)；white barge=0（偶然） |

- F4 backchannel 行：三者 `oldfin=True, newfin=False, fuBarge=0, fuExact=True`，旧回复完整保留（ep1 10.32 s；`好啊` 对应 w03_fruits 12.09 s），follow-up TTFA 677.0 / 716.7 / 737.8 ms；`bi_client_json_barge` barge=1 `client_barge_in` 2.5 ms、newfin=True、followup exact；`bi_context_followup` barge=1、ctx=True、followup exact。
- F3/F4 降质 sanity：F3 5/5 exact（clean_w00 7150 ms TTFA 643.8、clean_q_f09 20140 ms TTFA 1894.5 retry 2 underrun 1338.3 replay margin -1318.3、babble long_pause s10/s00 35280 ms retry 1 tailcut 1 roundtrip HTTP400、gap400 7150 ms exact）；F4 clean_w00 exact（TTFA 610.0 ms、underrun 0、gap 494.2、replay margin +209.0）。非阻塞门禁失败 `F3:replay_strict_pass=2/5`、`F3:gw_retry_total=4` 如实保留。
- **权衡/残余风险**：固定帧数阈值是“短附和词/短噪声误切”与“真实打断停止延迟”的直接权衡；`VAD_BARGE_MIN_FRAMES=28`（~448 ms）会丢弃助手播放期间**真实但极短**的命令（如单字“停”），并把打断延迟从 ~40 ms 提高到 ~430 ms；更长 backchannel（“好的没问题”）或持续 babble 噪声仍会触发；F4 对 white 噪声的 barge=0 是 VAD 未连续 28 帧的偶然效果，不是通用噪声抑制。更优方案需 ASR 语义判别/双工 AEC，本轮未实现。

---

## 5. 无法/不宜用代码补丁修复的项（残余风险与门禁诚实记录）

1. **句内静音 gap 误切**（`gap_900/1000`、`white 0 dB 10 s`）：text_endpoint neutral/request 768 ms 与真实停顿冲突；提供已有 env 旋钮而非改默认：`VAD_TEXT_NEUTRAL_FRAMES`、`VAD_TEXT_REQUEST_FRAMES`、`VAD_TEXT_OPEN_FRAMES`、`VAD_TEXT_QUESTION_FRAMES`（增大可容忍停顿但增加延迟；本轮未在固定 matrix 中做新默认 A/B）。A 基线在 400 ms gap 误切（vad ~288 ms），E 768 ms 修复，显示端点阈值与本语料停顿分布强相关。
2. **raw PCM 无采样率/声道元数据**：二进制流没有 metadata，48 kHz raw 被按 16 kHz 解读必错，stereo raw 被当 mono；需客户端先封装重采样/降混（`client_normalized` 5/5 exact），或协议升级新增 metadata（超出本补丁范围）。
3. **assistant_leakback_only（新连接仅历史漏回）**：没有本会话助手参考 PCM 无法做回声相关；需客户端 AEC/参考信号回传或会话外回放缓存。
4. **连续噪声误 barge**：babble/white 噪声在播放中持续超过 VAD 阈值；echo guard 只匹配助手 PCM，min_frames 只延迟不能区分连续噪声与持续命令（F3/F4 仍 babble barge=1，white 为偶然通过）。
5. **0 dB 强噪声 ASR 错识**：CPU ASR 在 0 dB babble/tv/white 长句上错误；属模型/前端上限，非网关 bug；可由前端降噪/近讲/提高 SNR 改善（未改模型/库）。
6. **>30 s 输出 roundtrip ASR HTTP 400**：测试用隔离 ASR 服务 30 s 上限；F1 修复重复前缀后仍 35.28 s，故该两例 roundtrip 错误仍存在（输入 ASR 本身 exact）。
7. **LLM 文本偶发 `U+FFFD`**（如“打�它”）：MiniCPM5 tokenizer/解码边界产物；TTS sanitizer `TTS_TEXT_SAFE` 已兜底未影响音频，本轮不改 LLM。
8. **Barge-in 延迟/误切权衡与 probe 限制**：F4 min28 真打断延迟 +~390 ms；极短真实命令可能被丢弃；A 变体 babble fixed-probe 仍因长新回合 settle 早退产生 newfin=False（非产品卡死）。所有修复均默认 OFF，启用与否需产品按延迟预算与误切容忍度决定；**不宣称 SOTA 或整体门禁全通过**。

---

## 6. NX 资源与清理核对

所有 run 均经 `nx_locked.sh` 串行；每轮 summary `cleanup` 全部 `all_verified_stopped=True`、`ports_all_free=True`、`marker_removed=True`、`marker_exists_after=False`、`runtime_exists_after=False`，端口 18400/18401/18402/18404 `free=True, connectable=False`。

| run（role） | run_id | rows | wall s | errors | mem avail min/mean MiB | swap used first→last/max KB | GPU MHz min/p50/max | RSS max MB（llm/tts/asr/gw） | 非阻塞门禁失败 |
|---|---|---:|---:|---:|---|---|---|---|---|
| baseline_main | 20261218T050326Z_degraded | 148 | 2223.66 | 0 | 2442.1 / 2971.4 | 249856→249856 / 250368 | 306 / 729.6 / 1173 | 5541/5302/3091/128.5 | E×4, A×4（§0） |
| fix1 | 20261218T055455Z_degraded_bargefix1 | 41 | 1143.21 | 0 | 2549.5 / 3376.6 | 249344→248832 / 249344 | 306 / 729.6 / 1173 | 5514/5223/3078/124.8 | F0: replay 1/3, retry 4；F1: replay 1/6, retry 6 |
| smoke_echo_v2 FAIL | 20261218T062902Z_degraded_echosmoke | 7 | 240.09 | 0 | 2717.2 / 4559.1 | 248832→249600 / 249600 | 306 / 729.6 / 1173 | 5560/5214/3057/122.3 | 检测器未通过（v2） |
| smoke_echo_v3 FAIL | 20261218T070944Z_degraded_echosmoke2 | 7 | 231.00 | 0 | 2732.5 / 3789.6 | 249088→249344 / 249344 | 306 / 729.6 / 1173 | 5689/5248/3054/123.4 | lead 窗问题（v3） |
| smoke_echo_v4 PASS | 20261218T071715Z_degraded_echosmoke3 | 7 | 226.83 | 0 | 2734.6 / 3797.1 | 249344→249344 / 249344 | 306 / 729.6 / 1173 | 5468/5220/3047/127.2 | 无 |
| fix2 | 20261218T072120Z_degraded_fix2 | 54 | 1603.16 | 0 | 2514.2 / 3186.1 | 249344→249344 / 249344 | 306 / 729.6 / 1173 | 6050/5251/3073/126.9 | F3: replay 2/5, retry 4 |
| fix3 | 20261218T075038Z_degraded_fix3 | 15 | 406.75 | 0 | 2618.6 / 3358.4 | 249344→249600 / 249600 | 306 / 729.6 / 1173 | 5470/5230/3048/128.3 | 无（overall_pass=true，小样本 focused） |
| fix4 | 20261218T075849Z_degraded_fix4 | 12 | 331.64 | 0 | 2648.2 / 3543.0 | 249600→249856 / 249856 | 306 / 729.6 / 1173 | 5515/5222/3054/121.9 | 无（overall_pass=true，小样本 focused） |

**最终 NX 只读核对**（`ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh '...'"`，2026-12-18T08:06:35Z，日志 `/home/wwxq/apxopt/logs/nx_locked_20261218T080635Z_153368.log`）：

- `LOCK_OK`；`/home/wwxq/apxopt/results/nx_system/final_v2/.active_run.json` **不存在**；
- `pgrep` 仅匹配当前 `nx_locked` shell 自身，无本任务残留 gateway/asr/tts/llm/runner 进程；
- 端口 18400/18401/18402/18403/18404 全部 `not-connectable`；无监听进程输出；未触碰生产 8100–8104 与生产目录；
- 本任务所有 NX run 目录保持原样，未修改历史目录或旧报告正文。

---

## 7. 补丁、清单、音频产物与复现

### 7.1 补丁与文档

- 补丁说明：[`docs/patches/nx-robustness-degraded/README.md`](patches/nx-robustness-degraded/README.md)
- [`0001-gateway-barge-echo-guard.patch`](patches/nx-robustness-degraded/0001-gateway-barge-echo-guard.patch)（v4，396 行，SHA256 `28ad4d129c3a7bfe9d2784d07294e798aa601af3b6c8e398bc44f4e4a3ac62e2`）
- [`0002-gateway-barge-min-frames.patch`](patches/nx-robustness-degraded/0002-gateway-barge-min-frames.patch)（v3，87 行，SHA256 `03099b0757d215cb41e637dcaa21300544cead00392d023a6a4bf16c4ca827e5`）
- [`0003-gateway-tts-retry-no-dup-prefix.patch`](patches/nx-robustness-degraded/0003-gateway-tts-retry-no-dup-prefix.patch)（25 行，SHA256 `89e3418608bf407f3d1b8ad5923651e394221c236628635334ccffb28e34586d`）
- 应用顺序（在 app_E 根目录）：`patch -p1 < 0001...` → `patch -p1 < 0002...` → `patch -p1 < 0003...`；合并 F 网关 SHA256 `9a3ee5a8af7ef85ec72ea8f6982073b1b671cc2c9880305e646d46db9023929b`；全新副本 apply + `py_compile` 通过。

### 7.2 清单与音频产物

- 可复现矩阵 + 全部 run/fix/patch/audio/final_gates 元数据：[`docs/assets/degraded_manifest.json`](assets/degraded_manifest.json)（39 条音频索引，全部文件存在校验通过，0 missing；`generated_utc=2026-12-18T04:08:12Z` 为原始矩阵/语料生成时间，`updated_utc` 与 `provenance` 记录后续 fix runs/audio/final_gates/NX 核对及本次文档一致性修正；`metric_definitions` 明示 p50 双口径、replay gate 标签与 roundtrip valid-only 口径；run aggregates 的 roundtrip CER 已排除 HTTP400 错误行并保留 `roundtrip_raw_runner` 溯源）。
- 音频产物目录：[`docs/assets/audio/degraded/`](assets/audio/degraded/)（39 个 WAV，总计 **16.31 MB**；整个 `docs/assets/audio/` 23 MB，远低于 80 MB 上限）。代表文件：
  - 基线误切：`E_noise_white_s00_w_10s_falsecut_underrun5674ms.wav`、`E_gap_900ms_at450ms_falsecut.wav`、`E_gap_1000ms_at850ms_falsecut.wav`、`E_raw16000_stereo_wrong_asr.wav`、`E_leakback_only_asst_self_turn.wav`；
  - 基线 TTS 重复前缀 vs F1 修复：`E_noise_babble_s10_p04_long_pause600_duplicate_prefix_36s.wav`、`F1_noise_babble_s10_long_pause600_fixed_35280ms.wav`；
  - 基线回声 3 次误打断：`E_echo_loopback_m12db_falsebarge_ep1/3/5/7.wav`；修复后完整旧回复：`F4_echo_m12db_fixed_oldreply_full_ep1.wav` + `F4_echo_m12db_fixed_followup.wav`；
  - 基线 backchannel 误切：`E_backchannel_haode_falsecut_ep1.wav`；F4 保留完整旧回复：`F4_backchannel_en_preserved_oldreply_ep1.wav`、`F4_backchannel_en_preserved_followup.wav`、`F4_backchannel_haode_preserved_oldreply_ep1.wav`；
  - 基线真实打断与上下文：`E_barge_stop_early_oldturn_cut_ep1.wav`、`E_barge_stop_early_newturn_ep3.wav`、`E_barge_context_followup_reply.wav`；F4 真打断：`F4_true_stop_early_newturn_ep3.wav` + `F4_true_stop_early_followup.wav`。

### 7.3 复现要点

- 所有 NX 命令仅经 `ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh 'bash <run_dir>/launch.sh'"` 在隔离端口 18400–18404、全新 run dir 下执行；未触碰生产 8100–8104。
- 本地确定性语料/DSP 生成器：`/tmp/deg_audio/gen_corpus.py`；矩阵：`docs/assets/degraded_manifest.json`（基线）与 `/tmp/deg_audio/upload_fix2/{fix2,fix3,fix4}_manifest.json`（focused fix）；probe：`/tmp/deg_audio/bundle/degraded_probe.py`（已修正 settle 竞态，SHA256 `2e24076b...`）。
- 运行结果本地副本：`/tmp/deg_audio/results_{main,fix1,echosmoke,echosmoke2,echosmoke3,fix2,fix3,fix4}`；汇总脚本 `/tmp/deg_audio/final_analysis.py`、`/tmp/deg_audio/build_combined.py`（合并 219 行：E 116、A 32、F0 8、F1 6、F2 6、F2d 7、F3 22、F4 16、F5 6）。
