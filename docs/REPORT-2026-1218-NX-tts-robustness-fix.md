# NX 语音 TTS 流式健壮性修复报告（2026-12-18）

- **任务**：针对上一轮多轮/音频质量补测（`docs/REPORT-2026-1218-NX-multiturn-audio-quality.md`）发现的两个 TTS 流式缺陷做有界修复与 NX 前后对照验证：
  1. 关键缺陷 `s2 E t14` 整句静音/句尾缺失与 `clause_audio_mismatch_ms=0.0` 漏报盲区；
  2. `s1 F t09/t14` 残留内部 gap >300/500 ms、重复已播前缀、欠载/长尾问题。
- **约束遵守**：所有 NX 任务经 `/home/wwxq/apxopt/scripts/nx_locked.sh` 串行排队执行；隔离端口仅 `18400–18404` 与读回 ASR `18409`；**未触碰生产端口 8100–8104、`/home/wwxq/apxopt/nx_stack/app`、生产进程/模型/库**；未修改历史 run 与旧报告正文；补丁仅放在自有目录 `docs/patches/nx-robustness-tts/`；所有新增 gateway env gate **默认 OFF**；无 `git push`、无大包下载。
- **交付物**
  - 本报告：`docs/REPORT-2026-1218-NX-tts-robustness-fix.md`
  - 补丁与清单：`docs/patches/nx-robustness-tts/gateway_tts_robustness.patch`（550 行，sha256 `a34ab9ee...cf79c8f9`）、`nx_system_probe_speech_metrics.patch`（155 行，sha256 `0f996e76...a6b9896`）、`README.md`、`MANIFEST.json`
  - 指标 JSON：`docs/assets/nx_tts_robustness_fix_metrics.json`（job4b 完整分析结果）与 `docs/assets/nx_tts_robustness_fix_metrics_job5.json`（job5 完整分析结果）
  - 代表性输出 WAV（6 条，24 kHz int16 单声道）：`docs/assets/audio/multiturn/fix_mt_*.wav` 与索引 `fix_selected_wav_index.json`
  - **NX 主验证 run（job4b）**：
    - `20261218T050815Z_mt_robust_s2r2`：s2 场景，`default_p1_AE_A_i0`（修复前 E，`TTS_ROBUST_STREAM` 未设）vs `default_p1_AE_E_i1`（修复后 E，`TTS_ROBUST_STREAM=1,TTS_ROBUST_GAP_CAP_MS=180,TTS_ROBUST_STALL_MS=1200`）
    - `20261218T050815Z_mt_robust_s1r2`：s1 场景，`default_p1_AF_A_i0`（修复前 F，含 `TTS_PUNCT_DEDUP=1`）vs `default_p1_AF_F_i1`（修复后 F，含 `TTS_PUNCT_DEDUP=1` + robust env）
    - NX 根目录：`/home/wwxq/apxopt/results/nx_system/final_v2/runs/`
    - 每 cell 同一 WebSocket 连接连续 14 轮（1 连接，T01–T02 warmup 剔除，T03–T14 共 **12 measured 轮**），`connections_used=1`、`same_connection_verified=true`、`distinct_ws_obj_ids=1`、`errors=[]`；四 cell 共 48 measured 轮 + 16 warmup 轮，另离线读回全部 56 条输出 PCM。
  - **补充验证 run（job5，spec-turn 元数据桥接补丁，已完成）**：`20261218T060538Z_mt_robust_meta_s2`、`20261218T060538Z_mt_robust_meta_s1`（同一 A/E、A/F 配置与 14 轮同连接流程；robust_E 44/44、robust_F 72/72 clause 元数据全部上报、`clause_speech_mismatch_ms=0.0`、`strict_failures=[]`，见 §4.6）。
  - **首次失败尝试（已弃用，不纳入指标）**：`20261218T045633Z_mt_robust_s2/s1` 因 probe `UnboundLocalError: pcm_act_sr` 失败，随后在 probe 补丁加 `nonlocal done, pcm_act_sr` 修复后在 job4b 重跑；失败 run 目录仍留在 NX（未被引用）。

## 0. 诚实总评（先看结论）

| 问题 | 结论 | 关键 NX 实测证据（job4b，12 measured 轮/cell） |
|---|---|---|
| ① `s2 E t14` 整句静音/第二句缺失是否修复？ | **已修复（行为与可懂度均恢复）** | 修复前：clause2 文本 `第四步是检查作业。` 4 次候选全部无语音起始（3 次 no-onset 重试 + 第 4 次 tail-cut），最终 clause2 `audio_ms=1360 ms` 全是静音（PCM 3350 ms 中 active 仅 1335 ms、尾部静音 probe 1405 ms/离线 1370 ms），读回 CER **0.5**（只剩“第二步，是练习口语。”），`total_underrun=3647.8 ms`、`max_gap=4219.0 ms`。修复后：同轮 0 次重试/0 FAILED/0 tail-cut，3 clause 正常（`第二步`/`是练习口语，`/`第四步是检查作业。`），PCM 3025 ms/active 2500 ms/尾静音 55 ms，readback CER **0.0** 逐字读回“第二步是练习口语，第四步是检查作业。”，`underrun 226.0 ms/max_gap 326.5 ms` |
| ② `clause_audio_mismatch_ms=0.0` 盲区是否补上？ | **已补（robust 路径 + 新严格检查）；legacy 路径仍有固有限制** | 修复前 t14：clause `audio_ms` 550+1440+1360=3350 与总 PCM 3350 相等，故 `clause_audio_mismatch_ms=0.0`；旧 strict 检查不感知语音内容 → `strict_failures=[]`。新 probe 增加 5 ms RMS `pcm_active_ms`、`clauses_failed`、`clauses_speech_low`、`|clause_speech_mismatch_ms|>120 ms`、整段全静音检查；robust 网关每 clause 上报 `failed/speech_ms/attempts/tail_cut`。**诚实限制**：legacy(robust OFF) 不上报 clause `speech_ms`，且 t14 整段 active=1335>50 ms，所以旧路径该行仍无法被“整段静音”检查抓到（`failed/low_speech` 仅 robust 路径可判）；`clause_audio_mismatch_ms` 本身只是时长记账，不是语音内容校验 |
| ③ `s1 F t09/t14` 残留内部 gap >300/500 ms 与重复前缀是否消除？ | **离线内部 gap 达标（0 个 >300/>500 ms）；实时到达欠载反而变差，未达到“实时流畅 OK”** | 修复前 s1 pre_F：内部 gap >300 ms **3 个**、>500 ms **2 个**，最大 **630 ms**（t09 600 ms@5430 ms、630 ms@8050 ms；t14 360 ms@1060 ms），t09 出现 `speech_then_silence` 重试并重复已播前缀（读回“名字小明，**小明**，城市上海”）。修复后 s1 robust_F：>300/>500 ms 均 **0 个**，最大内部 gap **150 ms**（t09 140 ms、t14 140 ms），无 `speech_then_silence` 重试。**但**到达侧 `total_underrun` p90 659.1→**1295.9 ms**、max 1103.6→**1892.5 ms**（t09 659.1→1892.5），因为 cap 180 ms 删去旧静音填充、暴露中段 no-onset 重试 ~900 ms 的到达停顿；runner replay gate 仍失败（修复前/后均失败） |
| ④ F/s2 其它指标是否回退？ | **TTFA 基本不变；离线音频质量改善；robust_F 读回 CER 均值略升（同音字随机性/格式符号），无整句缺失/重复** | TTFA p50：s2 686.4→684.9 ms、s1 803.3→803.8 ms；离线静音比 mean s2 0.139→0.079、s1 0.086→0.060；削波/近削波 0；尾部 >200 ms 行由 s2 修复前 t14（1370 ms）降为 0；读回 CER mean：s2 0.055→**0.028**（exact 9→10，max 0.5→0.3）；s1 0.040→**0.046**（exact 9→8，max 0.215→0.203；差异来自 t14 同音字“香菜→湘菜”及 t03/t11 格式符号/同音字，非缺句或重复前缀） |
| ⑤ spec-turn 路径是否漏掉 robust 元数据？ | **发现并修复，job5 NX 实测通过** | job4b 中 robust cell 仅非 spec/live 的 T01 有 `speech_ms/attempts/failed`，T02–T14 的 probe clause 字段为 `null`、`clause_speech_mismatch_ms=None`：根因是 `gateway_spec_turn.patch` 的 `_spec_tts_loop` 调用 `_tts_stream_clause` 未传 `meta` 且只用 7 元组 `clause_done`；已在 `gateway_tts_robustness.patch` 增加 spec-loop bridge。job5 实测：robust_E 44/44、robust_F 72/72 个 measured clause 全部带 `failed=false/speech_ms/attempts/tail_cut=false`；12/12 轮 `clause_speech_mismatch_ms=0.0`、`clauses_speech_low=0`、`clauses_failed=0`、`clauses_tail_cut=0`、`strict_failures=[]`、`probe_health pass=true`（见 §4.6） |
| ⑥ 多轮上下文失败能否用 prompt/history 格式安全改善？ | **不能据本轮证据宣称可改善；主要是 MiniCPM5-2B 模型能力/指令遵循问题，非历史未传入** | prompt_tokens 随轮增长（s1 83→616(t13)→605(t14)，s2 89→447）证明 `self.history` 确实送入 LLM；修复前后 LLM 文本逐轮一致；s1 6/12 pass（t03 自称 DeepSeek、t04/t08 位置否认、t06 未答香菜）与 s2 11/12 pass+1 partial 的失败模式是模型角色/历史利用弱；`_trim_history` 1500 字符滑窗是长会话残余风险，本轮未改 prompt，未验证格式调整收益 |
| ⑦ 人工听感/MOS 与重型客观指标 | **未做 / 不可得（如实标注）** | 无人工听音（不可由本会话完成），已保留输出 WAV 供试听；NX 上未安装 UTMOS/DNSMOS/PESQ，未下载大模型/大包；仅用隔离 Qwen3-ASR（18409）做输出音频读回 CER 作为可懂度代理（ASR 自身有同音/格式误差） |

## 1. 根因分析

### 1.1 `s2 E t14`：整句静音/第二句缺失 + `clause_audio_mismatch_ms=0.0` 盲区

1. **标点叠加触发候选全失败**：E 变体未启用 `TTS_PUNCT_DEDUP`（F 才启用）。t14 LLM 文本为 `第二步是练习口语，第四步是检查作业。`，clause2 进入 legacy `_tts_clause_candidates` 后生成 `第四步是检查作业。。`、`。！`、`。，。`、`。。，。` 等重复终止标点候选；日志显示前 3 个候选均 `no speech onset`（每次约 900 ms `TTS_RETRY_ABORT_MS` 后放弃），第 4 个候选 `tail-cut`。
2. **legacy 最终候选静音兜底被当作有效音频**：legacy 路径在最后一个候选发生 no-onset / 触顶后，用 `max_lead_ms` 静音填充走“成功”分支，yield 纯静音 PCM；随后 tail abort 又输出约 1360 ms 静音。网关仍记录 clause `audio_ms=1360.0`，且 clause0(550)+clause1(1440)+clause2(1360)=3350 = 总 PCM 3350 ms，`clause_audio_mismatch_ms` 恰为 **0.0**。
3. **旧 probe 无语音内容校验**：旧 probe 只校验 `clause_audio_mismatch_ms` 与 clause 缺失/计数，不检查 PCM 是否真的有语音、也不从 `tts_clause` 读取 `failed/speech_ms/tail_cut`，因此 `strict_failures=[]`，缺陷被静默放过；离线读回 CER 0.5 才暴露。
4. **TTS worker 侧**：同轮网关日志有 `[gw-tts] retry`/`tail-cut`；TTS worker 日志同一测试出现 BrokenPipe/request failed（整个 s2 修复前 8 次；读回/断开副作用，不是根因）。

### 1.2 `s1 F t09/t14`：残留内部 gap 与重复前缀

1. **legacy 静音即时外发**：legacy `TTS_RETRY_SILENT=1` 在语音起始前的静音、以及句尾静音都会直接流给客户端（上限 `TTS_TAIL_ABORT_MS=600 ms` 才 tail abort）。t09 clause4 `小明  \n- 城市：` 已说出“小明”后遇到长静音 → `speech_then_silence` 触发，legacy 重试**整条 clause** → 再次合成并播出“小明”，读回出现重复前缀“名字小明，**小明**，城市上海”；同时重试/句间静音在 PCM 中留下 **600 ms @5430 ms** 与 **630 ms @8050 ms** 两段内部静音。
2. **no-onset 重试的静音填充与到达停顿**：t09 clause8、t10 等 no-onset 重试在 legacy 下把等待期间的静音作为 PCM 发出（造成 600–630 ms 内部 gap、离线 pcm_max_silence 675 ms），但在到达流中“看起来连续”；一旦去掉静音填充，真实到达停顿（约 900 ms 重试等待）会表现为播放欠载/max_gap 增大（见 §5 残余问题）。
3. **t14 360 ms 内部 gap**：t14 3 个 clause 无重试，但 legacy 每 clause 边界/尾静音未裁剪（clause1→clause2 之间 360 ms 内部静音）留下 >300 ms 间隙。

### 1.3 spec-turn 路径元数据盲区（job4b 发现）

- `gateway_spec_turn.patch` 为投机预合成建立了独立的 `SpecTurn` 与 `_spec_tts_loop`：
  - 调用 `self._tts_stream_clause(clause, spec.epoch, clause_idx)` 未传 `meta`，robust 函数无法写回 `failed/attempts/tail_cut`；
  - `clause_done` 事件为 7 元组，`emit_clause_done` 无 robust 字段；
  - 若 robust clause 全部失败（无 PCM），spec loop 仍因 `first_ms is None` 抛 `RuntimeError("tts stream produced no audio")`。
- 该盲区导致 job4b 中 spec-live 的 measured 轮 `failed/speech_ms/attempts/tail_cut=null`、`clause_speech_mismatch_ms=None`、`clauses_speech_low=None`，probe 检测盲区在真实 spec 路径上仍存在。已在 `gateway_tts_robustness.patch` 打桥（见 §2），并通过 job5 NX 实测验证（见 §4.6）。

### 1.4 上下文回答失败归因（非 TTS）

- 网关 `self.history` 在同一 WS 会话内持续 append user/assistant，`prompt_tokens` 逐轮增长（s1 robust_F：T01 83 → T03 167 → T09 464 → T13 616 → T14 605；s2 robust_E：89→174→363→447），证明历史确实进入 LLM。
- 修复前后 LLM 输出逐轮完全一致（相同 default 采样轨迹）。s1 失败集中在 T03（“我是DeepSeek”）、T04/T08（自称无位置信息）、T06（泛谈忌口未说香菜），T05/T10 partial；s1 人工 pass 6/12、partial 2/12、fail 4/12；s2 pass 11/12、partial 1/12（T09 未复述“两个小时”约束）。这是 MiniCPM5-2B-int8 的角色/指令/历史利用能力问题，而非历史缺失。
- `session_orchestrator.py` 的 `_trim_history(budget_chars=1500)` 在消息 >21 条时保留 system+最近20条并丢弃超字符预算的最旧项，长会话理论上有早期约束丢失风险；本轮 12 measured 轮内 prompt 增长与失败模式未显示裁剪导致（s1 T13 616→T14 605 轻微回落），但未做长会话 >20 轮验证。**不建议/未声称**仅改 prompt/history 格式即可安全修复；如需改善应评估模型升级或在 prompt 层加结构化摘要并单独回归，避免过拟合测试集。

## 2. 修复设计与 env gate（默认 OFF）

### 2.1 `gateway_tts_robustness.patch`（550 行，patch `gateway/session_orchestrator.py`）

- 适用基线：`app_base` + suite3 E/F 栈（`gateway_session_orchestrator`, `gateway_spec_turn`, `gateway_llm_hold`, `gateway_clause_split`, `gateway_text_endpoint`，F 另有 `gateway_tts_punct`）；已在本地干净 `app_base` 拷贝按顺序应用并 `py_compile` 验证，与 NX bundle 内补丁 sha 一致。
- **默认 OFF**：仅当 `TTS_ROBUST_STREAM=1` 时 `_tts_stream_clause` 转入 `_tts_stream_clause_robust`；未设或非 `1` 时走原 legacy 代码路径；spec loop 仅在 `spec_robust_mode` 为真时传 `meta`/发 8 元组。
- 关键行为：
  1. **规范化候选**：清理 Markdown/换行/列表 `-`，去重复终止标点，补单一 `。`（保留 `？`）；再有限 fallback（`！`、`，。`、`。，。`、无标点、legacy 候选），最多 8 个候选（日志 max_attempt 7–8）。
  2. **5 ms RMS 活动检测**（threshold `TTS_TRIM_THRESHOLD=0.010`）：绝不把全静音 PCM 当有效语音；无语音起始则在候选间重试，每次 `TTS_RETRY_ABORT_MS=900 ms`；候选耗尽时记录 `[gw-tts] FAILED clause=... attempts=... text=... (no_speech_onset)`，返回 `failed=true, speech_ms=0, audio_ms=0`，不把 turn 抛成 RuntimeError。
  3. **一旦有语音输出不再重试该 clause**：避免重复已播前缀；若句尾静音持续超过 `max(TTS_TAIL_ABORT_MS=600, TTS_ROBUST_STALL_MS=1200) = 1200 ms`，丢弃持有尾部并记 `tail_cut=true` / `[gw-tts] tail-cut`。
  4. **静音上限**：内部/尾部静音最多持有 `TTS_ROBUST_GAP_CAP_MS=180 ms` 后 flush/裁剪，替代 legacy 无界静音填充。
  5. **遥测字段**：`tts_clause` JSON 增加 `failed`、`speech_ms`、`attempts`、`tail_cut`（失败时 `error`）；turn metrics 计数 `tts_failed_clauses`/`tts_tail_cuts_clauses`；`_tts_stream_clause` 增加 `meta` 输出参数。
  6. **spec-loop 桥接**：`_spec_tts_loop` 传 `meta=spec_clause_meta`，允许 `first_ms is None and failed`，用实际 `audio_bytes/sr` 计算 `speech_ms` 并组装 8 元组 `clause_done`；`emit_clause_done` 兼容 7/8 元组，将字段并入 `tts_clause` 并累计失败/tail-cut 计数。

| Env var | 默认 | 作用 |
|---|---|---|
| `TTS_ROBUST_STREAM` | `0` OFF | 总开关（`=1` 才启用 robust + spec 桥） |
| `TTS_ROBUST_GAP_CAP_MS` | `180` | 内部/尾部持有静音上限 ms |
| `TTS_ROBUST_STALL_MS` | `1200` | 有语音后的尾静音 stall 上限 = max(600, 本值) |
| `TTS_RETRY_ABORT_MS`（既有） | `900` | 每次 no-onset 重试放弃时间 |
| `TTS_TAIL_ABORT_MS`（既有） | `600` | legacy 尾静音 abort 底限，与 stall 取 max |
| `TTS_TRIM_THRESHOLD` / `TTS_TRIM_PREROLL_MS`（既有） | `0.010` / `30` | 5 ms RMS 语音阈值 / 保留预卷 |

### 2.2 `nx_system_probe_speech_metrics.patch`（155 行，patch `nx_system_probe.py`）

- 每轮记录 5 ms RMS（>0.010）PCM 统计：`pcm_active_ms`、`pcm_silence_ms`、`pcm_max_silence_ms`、`pcm_trailing_silence_ms`、`pcm_silence_ratio`（probe 的静音判定比离线 `audio_analysis.py` 10 ms/max≤100 更敏感，故绝对值偏大；两者趋势一致）。
- 透传 clause 的 `failed/speech_ms/attempts/tail_cut`；计算 `clauses_failed`、`clauses_tail_cut`、`clauses_speech_low`（speech/audio < 阈值）、`clause_speech_mismatch_ms = pcm_active_ms - sum(clause.speech_ms)`。
- **新增 strict 失败条件**：`failed_clauses>0`、`low_speech_clauses>0`、`|clause_speech_mismatch_ms| > 120 ms`、整段全静音（`pcm_audio_ms>300 且 pcm_active_ms<50`）。
- 局限（诚实）：legacy 路径 clause 无 `speech_ms`，故 per-clause 语音比对只在 robust cells 可算；probe 始终计算 PCM 活动统计，但像 pre_E t14 这种“前两句有语音、最后一句静音”的整段并非全静音，legacy 下不会被 strict 抓到。

## 3. NX 验证设置

- **执行方式**：`ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh '...'"` 排队取得全局锁；所有测试栈使用隔离端口（gateway 18400、asr 18401、llm 18402、tts 18403、指标/其他 18404；读回 ASR 独立 18409）；测试 app 从 `app_base` 拷贝到 run 目录打补丁，不触碰生产 app/模型/进程。
- **同连接多轮**：`run_p1_ab.py --execute --pairs 1 --warm-rounds 12 --warmup 2 --per-conn 14 --sampling default --timeout 120`；每个 cell 复用同一 WebSocket 连续发 14 轮（每轮等该轮回复结束再发下一轮 WAV），warmup T01–T02 剔除，T03–T14 计入统计；`connections_used=1`、`same_connection_verified=true`、`distinct_ws_obj_ids=1`、`errors=[]`、`asr_final_count=1`（12/12 轮）、`barge_in=0`。
- **env 核验**（各 cell `env.txt`）：
  - pre_E / pre_F：`TTS_ROBUST_STREAM` 缺失；均含 `VAD_TEXT_ENDPOINT=1`、`SPEC_ENV...`、`LLM_STOP_*`、`CLAUSE_*`、`TTS_TEXT_SAFE=1,TTS_TRIM_LEAD=1,TTS_RETRY_SILENT=1`；s1 pre_F/robust_F 额外 `TTS_PUNCT_DEDUP=1`。
  - robust_E：上述 E env + `TTS_ROBUST_STREAM=1,TTS_ROBUST_GAP_CAP_MS=180,TTS_ROBUST_STALL_MS=1200`。
  - robust_F：上述 F env（含 `TTS_PUNCT_DEDUP=1`）+ 同 robust env。
- **离线分析口径**：
  - `audio_analysis.py`：24 kHz int16 PCM 切 10 ms 帧，帧 max|int16| ≤100 记静音；统计内部静音段（>100/300/500/1000 ms）、首句→第二句间隙 `first_to_second_gap_ms`（前两语音簇）、尾部静音、静音比、峰值/RMS/削波（≥32767）/近削波（≥32000）。
  - 读回：隔离 Qwen3-ASR（`qwen3-asr-1.7b-apxinf`，端口 18409，从 run 目录 `bundle/app_base` 启动、跑完 kill），对全部 56 条输出 PCM 转写并与 LLM 文本归一化计算 CER/exact/len_ratio/repeat_ge8。
  - `total_underrun_ms`/`max_underrun_ms`/`max_gap_ms` 是 probe 基于 **到达 WebSocket PCM 时间戳**的模拟播放欠载与最大到达间隔（实时性），不是 PCM 内容里的静音；离线 `max_internal_gap_ms` 是实际 PCM 内部静音，两者需区分。


## 4. NX job4b 前后对照结果

> 下表中所有统计均为 **T03–T14 measured 12 轮**（warmup T01–T02 剔除）；“上下文(人工)”依据场景 manifest 的期望关键词/必须答出信息人工判定。`pre_E` = 修复前 E baseline（与 suite3 E 同补丁/env，robust OFF），`robust_E` = 加 robust 补丁 + env ON；`pre_F` = 修复前 F baseline（`TTS_PUNCT_DEDUP=1`，robust OFF），`robust_F` = 加 robust 补丁 + env ON。

### 4.1 四 cell 汇总表

|场景/变体|TTFA p50/p90/max|TTFA(服务端) p50/p90/max|总欠载 p50/p90/max|max_gap p50/p90/max|PCM active/总时长/尾静音(probe mean,max)|离线内部gap >100/>300/>500(max)|首→二句 p50/p90/max|离线尾静音max|离线静音比 mean/max|峰值/削波|日志重试 no_onset/speech_then|日志FAILED/tail-cut|读回CER mean/max/exact|
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
|s2:pre_E|686.4/768.9/1819.5|322.4/368.3/1294.1|12.8/138.8/3647.8|280.4/558.6/4219.0|3289.2 / 4619.2 / 178.3,1405.0|16/0/0 (max 210)|50.0/60.0/60.0|1370.0|0.139/0.457|28287/0/0|6/0|0/1|0.055/0.5/9/12|
|s2:robust_E|684.9/775.3/1788.9|317.3/368.2/1491.2|218.0/1093.0/1146.9|334.6/1377.8/1405.5|3396.7 / 4192.9 / 62.9,95.0|3/0/0 (max 160)|35.0/70.0/80.0|65.0|0.079/0.145|27007/0/0|7/0|0/0|0.028/0.3/10/12|
|s1:pre_F|803.3/1174.3/1684.3|422.9/712.8/1386.7|115.7/659.1/1103.6|566.0/1484.0/1728.2|6906.7 / 8646.7 / 50.4,85.0|17/3/2 (max 630)|65.0/80.0/80.0|60.0|0.086/0.171|23935/0/0|4/1|0/0|0.04/0.215/9/12|
|s1:robust_F|803.8/1206.4/1694.0|424.7/719.5/1428.6|250.8/1295.9/1892.5|565.2/1485.8/1731.4|6861.2 / 8146.2 / 50.4,85.0|10/0/0 (max 150)|65.0/70.0/70.0|65.0|0.06/0.105|23935/0/0|4/0|0/0|0.046/0.203/8/12|

- **TTFA（`client_ttfa_ms`）**：四 cell p50 684.9–803.8 ms，修复前后几乎不变（s2 −1.5 ms，s1 +0.5 ms）；p90/max 差异由单轮 LLM/首 clause TTS 到达波动与重试次数决定（robust_E max 1788.9 ms 在 T04 no-onset 重试轮，pre_E max 1819.5 ms 在 T06；s1 max 1694.0 ms 在 T03）。
- **到达欠载/最大到达间隔**：修复前 s2 的 p90/max 被 t14 整句静音拉爆（3647.8/4219.0 ms）；排除 t14，pre_E 其余 11 轮 `total_underrun` p50 12.4/p90 93.1/max 138.8 ms、`max_gap` p50 274.2/p90 369.8/max 558.6 ms。robust_E 除 t14 修复为 226.0/326.5 ms 外，其余轮因去掉静音填充，p50 218.0/p90 1093.0/max 1146.9 ms、`max_gap` p50 334.6/p90 1377.8/max 1405.5 ms（见 §5 残余）。
- **离线音频（内部 gap/尾静音/静音比/削波）**：修复后两场景内部 gap >300/>500 ms 均为 **0**；最大内部 gap s2 210→160 ms、s1 630→150 ms；离线尾静音 max s2 1370→65 ms、s1 60→65 ms；离线静音比 mean s2 0.139→0.079、s1 0.086→0.060；四 cell 削波/近削波样本均为 0，峰值 12,927–28,287（未触顶）。
- **TTS 重试/失败/tail-cut**：`[gw-tts] retry` 行数修复后 6→7（s2）、4→4（s1），即可见重试并未消失，但均转为 no-onset 且有界重试（max_attempt 7–8）；`speech_then_silence` 重试 s1 1→**0**；`FAILED` 行修复前后均 0；`tail-cut` 行 s2 1→**0**、s1 0→0。TTS worker 日志 BrokenPipe/request failed 数 s2 8→8、s1 5→4（连接关闭/取消副作用，s2 对应 8 个失败请求但无 request 崩溃；非本轮目标）。
- **读回可懂度**：s2 读回 CER mean 0.055→0.028、exact 9→10/12、max 0.5→0.3（t14 由 0.5 修到 0.0；剩余 max 0.3 在 t08 是 ASR 读回插入书名号 `《整理笔记》` 造成，LLM/音频本身完整）；s1 mean 0.040→0.046、exact 9→8/12、max 0.215→0.203（差异为 TTS/读回随机同音字：“香菜→湘菜”“小刚→肖刚”等与 Markdown 格式符号归一化，非缺句/重复前缀）。全部 56 条读回（含 warmup）：pre_E mean 0.0469/max 0.5、robust_E 0.0239/max 0.3、pre_F 0.0373/max 0.2152、robust_F 0.0425/max 0.2025；56/56 读回 ok，0 条 `repeat_ge8`。

### 4.2 关键轮逐一对照（修复前 vs 修复后）

#### A. s2 t14（整句静音/第二句缺失）

| 指标 | s2 pre_E t14（修复前） | s2 robust_E t14（修复后） |
|---|---|---|
| ASR | `最后确认一下，第二步和第四步分别是什么？`（逐字 exact，CER 0.0） | 同左（exact） |
| LLM | `第二步是练习口语，第四步是检查作业。`（上下文 pass） | 同左（上下文 pass） |
| clauses | 3 条：`第二步` 550ms / `是练习口语，` 1440ms / `第四步是检查作业。` **1360ms** | 3 条：`第二步` 560ms / `是练习口语，` 1110ms / `第四步是检查作业。` 1355ms（`tts_ms` 440.9/999.15/1001.17） |
| 网关日志重试/tail-cut/FAILED | no-onset 重试 **3 次**（`第四步是检查作业。。`/`。！`/`。，。`）+ tail-cut 第 4 候选（`第四步是检查作业。。，。`）；FAILED 0 | **0 重试 / 0 tail-cut / 0 FAILED** |
| PCM 总 / active / 尾静音（probe） | 3350.0 / 1335.0 / **1405.0 ms** | 3025.0 / 2500.0 / **55.0 ms** |
| 离线尾静音 / 静音比 / 内部 max gap | 1370.0 ms / 0.4567 / 60 ms | 45.0 ms / 0.0497 / 50 ms |
| total_underrun / max_gap | **3647.8 / 4219.0 ms** | **226.0 / 326.5 ms** |
| clause_audio_mismatch_ms / clause_speech_mismatch_ms | 0.0 / —（legacy 不报） | job4b: 0.0 / —（spec 路径未桥接）；**job5: 0.0 / 0.0**（3 clause speech 395+870+1235=2500=pcm_active） |
| strict_failures | `[]`（**旧检查盲区**） | `[]`（无失败 clause） |
| 读回 ASR / CER / exact / len_ratio | `第二步，是练习口语。` / **0.5** / False / 0.5（缺第二句） | `第二步是练习口语，第四步是检查作业。` / **0.0** / True / 1.0 |

#### B. s1 t09（600/630 ms 内部 gap + 重复前缀）

| 指标 | s1 pre_F t09（修复前） | s1 robust_F t09（修复后） |
|---|---|---|
| ASR / LLM | ASR `请总结一下我的情况：名字、城市和进口分别是什么？`（1 字错：忌口→进口，CER 0.0476）；LLM 含 `小明/上海/不能吃香菜/芒果`（上下文 pass） | 同左（ASR 同 1 字错，LLM 逐字一致） |
| 网关重试 | **2 次**：clause4 `小明，- 城市。` **speech_then_silence** + clause8 `芒果，如果你需要进一步调整这些信息。` no_onset | **1 次**：仅 clause8 no_onset；**0 speech_then_silence** |
| clauses 数 / PCM 总 / active / 尾静音 | 11 clauses / 15130.0 / 10755.0 / 25.0 ms | 11 clauses / 12675.0 / 10195.0 / 25.0 ms |
| 离线内部 gap（>100/>300/>500，max） | 5/2/2，max **630 ms**；>300 明细：**600 ms@5430 ms**、**630 ms@8050 ms** | 3/0/0，max **140 ms**（无 >300/>500） |
| probe pcm_max_silence_ms | 675.0 | 180.0 |
| 离线尾静音 / 静音比 | 0.0 ms / 0.15 | 5.0 ms / 0.0647 |
| total_underrun / max_underrun / max_gap | **659.1 / 658.9 / 1728.2 ms** | **1892.5 / 1260.5 / 1731.4 ms**（到达欠载变差，见 §5） |
| 读回 ASR / CER / len_ratio | `…名字小明，**小明**，城市上海，闭口不能吃香菜…` / 0.2152 / 0.823（含重复前缀“小明”） | `…名字小明，城市上海，忌口不能吃香菜…` / 0.2025 / 0.797（**重复前缀已消除**；CER 主要来自 Markdown/符号归一化与读回同音字“闭口/忌口”） |
| strict_failures | `[]`（legacy 盲区；无 failed 检测） | `[]` |

#### C. s1 t14（360 ms 内部 gap）

| 指标 | s1 pre_F t14（修复前） | s1 robust_F t14（修复后） |
|---|---|---|
| ASR / LLM | ASR exact `最后确认一下，我叫什么，住在哪里，不能吃什么。`；LLM `你现在叫小刚，住在上海，不能吃香菜。`（上下文 pass） | 同左（LLM 逐字一致） |
| clauses / PCM 总 / active / 尾静音 | 3 clauses / 2980.0 / 2270.0 / 60.0 ms | 3 clauses / 2750.0 / 2270.0 / 60.0 ms |
| 离线内部 gap（>100/>300/>500，max） | 1/1/0，max **360 ms**（360 ms@1060 ms） | 1/0/0，max **140 ms**（无 >300/>500） |
| probe pcm_max_silence_ms | 400.0 | 180.0 |
| total_underrun / max_gap | 7.7 / 397.3 ms | 104.5 / 397.0 ms |
| 读回 CER / 文本 | 0.0667（`肖刚` 同音）；`你现在叫肖刚，住在上海，不能吃香菜。` | 0.1333（`肖刚` + `湘菜` 同音）；`你现在叫肖刚，住在上海，不能吃湘菜。`（同音随机差异，非缺句） |
| strict_failures | `[]` | `[]` |

### 4.3 逐轮 measured 明细（T03–T14，四 cell）

### 逐轮 measured 表 (T3–T14)

#### s2:pre_E
|T|ASR 逐字/CER|上下文(人工)|TTFA|总欠载/最大欠载|max_gap|PCM总/active/尾静音|离线max_gap(>100/>300/>500)|f2s|峰值|重试(no-onset/st-sil)|FAILED/tail-cut|读回CER(exact)|
|---|---|---|---|---|---|---|---|---|---|---|---|---|
|3|N/0.125|pass|657.0|12.4/12.4|179.9|1530.0/1270.0/75.0|20(0/0/0)|20|27519|0(0/0)|0/0|0.0(Y)|
|4|Y/0.0|pass|561.3|13.1/13.1|194.9|1680.0/1465.0/20.0|60(0/0/0)|60|12927|0(0/0)|0/0|0.0(Y)|
|5|Y/0.0|pass|671.8|21.8/21.8|274.2|3900.0/2440.0/90.0|150(2/0/0)|50|20479|0(0/0)|0/0|0.0(Y)|
|6|Y/0.0|pass|1819.5|12.1/12.1|231.0|4450.0/3255.0/25.0|130(3/0/0)|60|18175|1(1/0)|0/0|0.0(Y)|
|7|Y/0.0|pass|698.6|22.7/22.7|286.5|3020.0/1875.0/75.0|80(0/0/0)|50|25855|0(0/0)|0/0|0.0(Y)|
|8|N/0.125|pass|665.7|4.0/4.0|236.2|2400.0/1495.0/85.0|140(2/0/0)|0|28287|0(0/0)|0/0|0.1(N)|
|9|Y/0.0|partial|768.9|138.8/92.4|558.6|10300.0/7505.0/80.0|100(1/0/0)|60|25727|0(0/0)|0/0|0.0(Y)|
|10|Y/0.0|pass|661.0|2.5/2.5|369.8|3840.0/3060.0/105.0|50(0/0/0)|50|21887|0(0/0)|0/0|0.0(Y)|
|11|N/0.05|pass|743.9|93.1/93.1|287.0|11240.0/8455.0/65.0|210(5/0/0)|60|23423|0(0/0)|0/0|0.0566(N)|
|12|Y/0.0|pass|676.5|12.2/12.2|358.2|3270.0/2320.0/85.0|140(1/0/0)|40|14143|0(0/0)|0/0|0.0(Y)|
|13|Y/0.0|pass|696.2|12.3/12.3|250.4|6450.0/4995.0/30.0|140(2/0/0)|0|17407|0(0/0)|0/0|0.0(Y)|
|14|Y/0.0|pass|762.9|3647.8/3635.9|4219.0|3350.0/1335.0/1405.0|60(0/0/0)|10|27519|3(3/0)|0/1|0.5(N)|

#### s2:robust_E
|T|ASR 逐字/CER|上下文(人工)|TTFA|总欠载/最大欠载|max_gap|PCM总/active/尾静音|离线max_gap(>100/>300/>500)|f2s|峰值|重试(no-onset/st-sil)|FAILED/tail-cut|读回CER(exact)|
|---|---|---|---|---|---|---|---|---|---|---|---|---|
|3|N/0.125|pass|593.8|3.4/3.4|179.2|1600.0/1175.0/80.0|30(0/0/0)|30|18303|0(0/0)|0/0|0.0(Y)|
|4|Y/0.0|pass|1788.9|187.6/180.2|325.7|1935.0/1525.0/50.0|80(0/0/0)|0|16319|1(1/0)|0/0|0.0(Y)|
|5|Y/0.0|pass|629.9|418.0/415.5|487.9|3135.0/2360.0/95.0|80(0/0/0)|0|20095|0(0/0)|0/0|0.0(Y)|
|6|Y/0.0|pass|663.3|1146.9/970.8|1351.4|4150.0/3395.0/35.0|80(0/0/0)|10|18303|1(1/0)|0/0|0.0(Y)|
|7|Y/0.0|pass|696.6|234.5/234.5|324.5|2520.0/1920.0/25.0|160(1/0/0)|50|19711|0(0/0)|0/0|0.0(Y)|
|8|N/0.125|pass|663.0|7.0/7.0|234.0|2285.0/1555.0/80.0|140(1/0/0)|80|27007|0(0/0)|0/0|0.3(N)|
|9|Y/0.0|partial|775.3|819.0/434.6|1377.8|9495.0/7475.0/65.0|110(1/0/0)|70|21375|1(1/0)|0/0|0.0(Y)|
|10|Y/0.0|pass|669.2|29.9/27.6|369.8|3310.0/3050.0/60.0|40(0/0/0)|40|14527|0(0/0)|0/0|0.0(Y)|
|11|N/0.05|pass|741.7|1093.0/677.7|1405.5|10345.0/8700.0/85.0|80(0/0/0)|70|20735|2(2/0)|0/0|0.0(Y)|
|12|Y/0.0|pass|708.7|3.8/3.8|342.6|2795.0/2390.0/45.0|50(0/0/0)|50|19455|0(0/0)|0/0|0.0(Y)|
|13|Y/0.0|pass|673.2|210.0/197.7|325.0|5720.0/4715.0/80.0|70(0/0/0)|30|16639|0(0/0)|0/0|0.0345(N)|
|14|Y/0.0|pass|764.3|226.0/222.5|326.5|3025.0/2500.0/55.0|50(0/0/0)|30|18559|0(0/0)|0/0|0.0(Y)|

#### s1:pre_F
|T|ASR 逐字/CER|上下文(人工)|TTFA|总欠载/最大欠载|max_gap|PCM总/active/尾静音|离线max_gap(>100/>300/>500)|f2s|峰值|重试(no-onset/st-sil)|FAILED/tail-cut|读回CER(exact)|
|---|---|---|---|---|---|---|---|---|---|---|---|---|
|3|Y/0.0|fail|1684.3|46.3/44.5|544.8|8510.0/6790.0/85.0|90(0/0/0)|60|18303|1(1/0)|0/0|0.0(Y)|
|4|Y/0.0|fail|611.8|157.8/154.7|552.5|9980.0/8335.0/55.0|100(1/0/0)|70|21503|0(0/0)|0/0|0.0(Y)|
|5|Y/0.0|partial|699.8|73.5/73.5|579.6|6310.0/5260.0/80.0|150(2/0/0)|40|20735|0(0/0)|0/0|0.0(Y)|
|6|Y/0.0|fail|579.8|292.6/220.6|540.6|8210.0/6670.0/40.0|100(1/0/0)|70|17791|0(0/0)|0/0|0.0(Y)|
|7|Y/0.0|pass|744.4|333.7/150.2|677.2|7420.0/6200.0/40.0|110(1/0/0)|80|17791|0(0/0)|0/0|0.0(Y)|
|8|Y/0.0|fail|832.1|0.0/0.0|636.4|11510.0/10405.0/15.0|60(0/0/0)|40|22143|0(0/0)|0/0|0.0(Y)|
|9|N/0.0476|pass|775.8|659.1/658.9|1728.2|15130.0/10755.0/25.0|630(5/2/2)|60|21375|2(1/1)|0/0|0.2152(N)|
|10|Y/0.0|partial|830.8|1103.6/990.5|1484.0|12150.0/9895.0/70.0|80(0/0/0)|70|23935|1(1/0)|0/0|0.0(Y)|
|11|Y/0.0|pass|739.4|334.5/232.5|597.0|12890.0/9895.0/15.0|240(3/0/0)|80|20735|0(0/0)|0/0|0.2(N)|
|12|Y/0.0|pass|888.9|13.2/12.2|399.2|5670.0/4340.0/60.0|180(2/0/0)|50|17791|0(0/0)|0/0|0.0(Y)|
|13|Y/0.0|pass|1171.8|0.0/0.0|396.1|3000.0/2065.0/60.0|120(1/0/0)|40|15039|0(0/0)|0/0|0.0(Y)|
|14|Y/0.0|pass|1174.3|7.7/7.7|397.3|2980.0/2270.0/60.0|360(1/1/0)|70|17791|0(0/0)|0/0|0.0667(N)|

#### s1:robust_F
|T|ASR 逐字/CER|上下文(人工)|TTFA|总欠载/最大欠载|max_gap|PCM总/active/尾静音|离线max_gap(>100/>300/>500)|f2s|峰值|重试(no-onset/st-sil)|FAILED/tail-cut|读回CER(exact)|
|---|---|---|---|---|---|---|---|---|---|---|---|---|
|3|Y/0.0|fail|1694.0|57.5/50.1|532.4|8145.0/6790.0/85.0|70(0/0/0)|60|18303|1(1/0)|0/0|0.0192(N)|
|4|Y/0.0|fail|585.2|208.2/153.7|550.4|9745.0/8335.0/55.0|100(1/0/0)|70|21503|0(0/0)|0/0|0.0(Y)|
|5|Y/0.0|partial|676.2|170.6/97.4|580.1|6165.0/5260.0/80.0|150(1/0/0)|40|20735|0(0/0)|0/0|0.0(Y)|
|6|Y/0.0|fail|628.0|293.5/220.8|524.2|7905.0/6670.0/40.0|100(1/0/0)|70|17791|0(0/0)|0/0|0.0(Y)|
|7|Y/0.0|pass|742.5|333.1/148.8|661.7|7160.0/6215.0/40.0|110(1/0/0)|70|17791|0(0/0)|0/0|0.0(Y)|
|8|Y/0.0|fail|826.0|0.0/0.0|636.0|11500.0/10405.0/15.0|50(0/0/0)|50|22143|0(0/0)|0/0|0.0(Y)|
|9|N/0.0476|pass|771.2|1892.5/1260.5|1731.4|12675.0/10195.0/25.0|140(3/0/0)|50|21375|1(1/0)|0/0|0.2025(N)|
|10|Y/0.0|partial|818.1|1295.9/948.1|1485.8|11640.0/9895.0/70.0|80(0/0/0)|70|23935|1(1/0)|0/0|0.0(Y)|
|11|Y/0.0|pass|789.4|331.4/234.2|582.1|12230.0/9895.0/15.0|100(1/0/0)|70|20735|0(0/0)|0/0|0.2(N)|
|12|Y/0.0|pass|890.3|321.9/310.3|397.6|5160.0/4340.0/60.0|120(1/0/0)|50|17791|0(0/0)|0/0|0.0(Y)|
|13|Y/0.0|pass|1206.4|98.2/74.2|396.5|2680.0/2065.0/60.0|90(0/0/0)|40|15039|0(0/0)|0/0|0.0(Y)|
|14|Y/0.0|pass|1147.5|104.5/46.9|397.0|2750.0/2270.0/60.0|140(1/0/0)|70|17791|0(0/0)|0/0|0.1333(N)|

### 4.4 多轮上下文 / ASR 汇总（修复前后一致）

| 场景/变体 | ASR 逐字 exact | ASR CER mean/max | 上下文人工 pass/partial/fail | 上下文关键词失败轮 | prompt_tokens（T01→T14） | asr_final_count | barge_in | 触发器分布 |
|---|---|---|---|---|---|---|---|---|
| s2 pre_E | 9/12（错 T03、T08、T11） | 0.025 / 0.125 | 11 / 1 / 0（partial T09） | [9] | 89→136→174→198→227→260→301→329→363→413→420→430→427→447 | 全 1 | 0 | explicit_eos 4；text_question 8 |
| s2 robust_E | 9/12（同 T03、T08、T11） | 0.025 / 0.125 | 11 / 1 / 0（partial T09） | [9] | 同上（完全一致） | 全 1 | 0 | explicit_eos 4；text_question 8 |
| s1 pre_F | 11/12（错 T09 进口/忌口） | 0.004 / 0.048 | 6 / 2 / 4（partial T05,T10；fail T03,T04,T06,T08） | [3,4,6,8,10] | 83→134→167→214→261→303→355→398→464→542→577→605→616→605 | 全 1 | 0 | explicit_eos 2；text_question 10 |
| s1 robust_F | 11/12（同 T09） | 0.004 / 0.048 | 6 / 2 / 4（同 fail 轮） | [3,4,6,8,10] | 同上（完全一致） | 全 1 | 0 | explicit_eos 2；text_question 10 |

- **失败轮原始文本（两变体一致）**：
  - s1 T03 ASR `我叫什么名字？` → LLM `你好，我是DeepSeek，由深度求索公司创造的AI助手。…`（未答小明）；
  - s1 T04 `我住在哪个城市？` → `我无法确定你所在的城市，因为我是一个人工智能助手，没有地理位置信息。…`（未答北京/上海，尽管 T01/T02 已告知）；
  - s1 T06 `我不能吃什么。` → 泛泛说忌口，未提香菜；
  - s1 T08 `那我现在住在哪里？` → `我目前无法获取你的具体位置信息。…`（未用 T07 已确认的上海）；
  - s2 T09 `因为周末时间比较紧，所以整个计划不能超过两个小时。` → 列出三步计划并说“这样既能保证效率，又不会超时”，未明说“两个小时”（partial）；T10 追问时正确答出“周末时间不能超过两个小时”。
- **结论**：同一 WS 多轮历史确实生效（prompt_tokens 随轮增长、跨轮能正确回答大量上下文题，如 s2 T06 改第二步、T08 回忆旧名、T11 新增第四步、T14 第二步/第四步；s1 T07/T09/T11–T14）；上下文答错是模型能力/指令遵循问题，修复补丁对文本/历史无影响（也不声称改善）。`self.history` 的 20 条/1500 字裁剪见 §1.4 残余风险。

### 4.5 严格检查 / 门禁 / 内存 / 清理

- **Probe strict failures**：四 cell `strict_failures=[]`、`probe_health pass=true`、`errors=[]`。但必须如实说明：
  - job4b 中 robust cells 的 spec-live measured 轮 clause 元数据均为 `null`（`clauses_failed=0` 只是因缺失默认 0，`clause_speech_mismatch_ms=None`），所以 job4b 的 `n_rows_clause_speech_mismatch_gt120=0` 并非真正完成了逐 clause 语音比对；这是 §1.3 发现的 spec 路径桥接缺失，已修复并在 **job5 实测验证**（robust_E 44/44、robust_F 72/72 clause 元数据齐全，12/12 轮 `clause_speech_mismatch_ms=0.0`，`strict_failures=[]`，见 §4.6）。
  - legacy pre_E t14 的 `strict=[]` 证明旧 strict 无法发现该缺陷（盲区存在）；新 probe 的 `failed/low_speech` 检查依赖 robust 网关字段，legacy 路径下只有“整段 active<50 ms”可由 PCM 活动检查捕获。
- **Runner 门禁**：两个 run `rc=1` 原因相同且仅一项硬失败：`replay gate failed: min_arrival_margin>=0 and no worse than baseline A`（default/A 与 default/E 或 F 均失败；与欠载/max_gap 一致，修复前 baseline 本身也不通过）。`strong_terminal_no_regression` 状态 `not_evaluable`（无 strong-terminal trigger group，仅 explicit_eos/text_question）。`clock_gate pass=true`（pooled active median 1.173 GHz，min gate 1.16 GHz；s2 2867 samples，s1 4822 samples）。`memory pass=true`：MemAvailable min s2 2656.5 MiB / s1 2761.0 MiB（gate 2048 MiB）；swap growth s2 256 KB / s1 768 KB（容忍 1024 KB）。
- **内存/RSS（`mem_ledger.tsv` steady→final，KB）**：
  - s2 run：gateway RSS 126512→128032（+1520；PSS 115476→116894，+1418）；asr 2868168→2868168（0）；tts 5209668→5209696（+28）；llm 3823532→3823532（0）。`stack_started→steady` 增量主要来自启动/预热（gateway 84728→126512，asr 2771952→2868168，tts/llm 因换 pid 重载后基本稳定）；`after_alternating_default` 与 `final` 相同（稳态后无增长）。
  - s1 run：gateway 122808→123108（+300）；asr 2830868→2830868（0）；tts 5225760→5225800（+40）；llm 3852200→3852228（+28）；after_alternating 与 final 相同。
  - 结论：steady→final 无内存泄漏趋势；RSS 采样 s2 2688 行、s1 3333 行（含启动 ramp）。swap/内存门禁均通过。
- **NX 清理（job4b）**：`active_marker absent`；端口 18400/18401/18402/18403/18404/18409 全部 `free=True`；`summary.cleanup` 四服务 `stopped=true`、`ports_free` 全 true、`active_marker_removed=true`；runner/readback 进程退出；payload2 已删除；未触碰生产（生产端口/目录/进程未操作）。
- 失败尝试 run `20261218T045633Z_mt_robust_s2/s1` 目录仍在 NX `runs/` 下（未清理、未被指标引用；保留供审计）。

### 4.6 补充验证 job5（spec-loop 桥接补丁，已完成）

- **执行**：经 `nx_locked.sh` 排队（06:34:54Z–06:49:46Z），完成后已通过 `scp` 取回 fetch tar（11 MB）并本地分析（`/tmp/suite5/analyze_fix.py`、`/tmp/suite5/fix_metrics.json`；副本 `docs/assets/nx_tts_robustness_fix_metrics_job5.json`）。
- **Run/cell**：`20261218T060538Z_mt_robust_meta_s2`（`default_p1_AE_A_i0` pre_E vs `default_p1_AE_E_i1` robust_E）、`20261218T060538Z_mt_robust_meta_s1`（`default_p1_AF_A_i0` pre_F vs `default_p1_AF_F_i1` robust_F）；每 cell 同一 WS 连续 14 轮（`connections_used=1`、`same_connection_verified=true`、`distinct_ws_obj_ids=1`，T01–T02 warmup 剔除，T03–T14 共 12 measured 轮），`errors=[]`、`asr_final_count=1` 12/12、`barge_in=0`；env 与 job4b 相同（robust_E `TTS_ROBUST_STREAM=1,GAP_CAP=180,STALL=1200`，无 `TTS_PUNCT_DEDUP`；robust_F 额外 `TTS_PUNCT_DEDUP=1`）。
- **spec-loop 元数据桥接验证（核心目标）**：
  - robust_E：12 measured 轮共 **44/44** clause 元数据齐全（`failed=false`、`speech_ms` 为数值、`attempts`=1/2、`tail_cut=false`）；pre_E legacy 仍为 `null`（符合默认 OFF 预期）。
  - robust_F：12 measured 轮共 **72/72** clause 元数据齐全；pre_F legacy 仍为 `null`。
  - 四 cell 所有 12 measured 轮 `clause_speech_mismatch_ms`：robust_E 与 robust_F 均为 **0.0**（`pcm_active_ms == sum(clause.speech_ms)`，证明 clause 语音时长与输出 PCM 活动时长完全对账；如 s2 robust_E t14 active 2500 = 395+870+1235、s1 robust_F t14 active 2270 = 610+925+735）；pre_E/pre_F 该字段为 `None`（legacy 不报）。`clause_audio_mismatch_ms` 四 cell 均 0.0。
  - robust_E/F 所有 measured 轮 `clauses_failed=0`、`clauses_tail_cut=0`、`clauses_speech_low=0`，probe/cell 级 `strict_failures=[]`、`probe_health.pass=true`。至此 job4b 的 spec-live 元数据盲区已在 NX 真实 spec 路径验证关闭；新 probe 的 `failed/low_speech/|speech_mismatch|>120` 检查在 robust cell 上真正执行并通过。
  - 关键轮 job5：s2 robust_E t14 3 clause（`第二步`/`是练习口语，`/`第四步是检查作业。`）audio 560/1110/1355 ms、speech 395/870/1235 ms、attempts 1/1/1、0 重试/0 tail-cut，PCM 3025 ms/active 2500 ms/尾静音 55 ms，`clause_speech_mismatch_ms=0.0`，读回 `第二步是练习口语，第四步是检查作业。` CER 0.0；s1 robust_F t09 仅 clause8 1 次 no-onset 重试、0 speech_then，读回仍无重复“小明”（CER 0.2025），全部 11 clause 均有 speech_ms；s1 robust_F t14 3 clause speech 610/925/735=2270 ms，max_internal_gap 140 ms，`clause_speech_mismatch_ms=0.0`。
- **行为复现**：job5 的逐轮 ASR/LLM/读回文本及 clause 切分与 job4b 逐字一致（default 采样轨迹可复现），仅 TTFA/欠载有运行间小幅波动：
  - s2 robust_E：TTFA p50 684.6/p90 767.9/max 1709.5 ms；total_underrun p50 215.0/p90 1091.0/max 1138.3 ms；max_gap p50 334.1/p90 1375.4/max 1405.5 ms；pcm_active mean 3396.7 ms；离线互 gap >100/>300/>500 = 3/0/0（max 160 ms）；首→二句 p50 35/p90 70/max 80 ms；尾静音 max 65 ms；静音比 mean 0.079；读回 CER mean 0.028/max 0.3/exact 10/12；日志重试 7（全 no-onset）/FAILED 0/tail-cut 0。
  - s1 robust_F：TTFA p50 780.2/p90 1172.3/max 1729.8 ms；total_underrun p50 257.5/p90 1303.8/max 1914.9 ms；max_gap p50 567.0/p90 1486.9/max 1732.6 ms；pcm_active mean 6861.2 ms；离线互 gap >100/>300/>500 = 10/0/0（max 150 ms）；首→二句 p50 65/p90 70/max 70 ms；尾静音 max 65 ms；静音比 mean 0.060；读回 CER mean 0.046/max 0.203/exact 8/12；日志重试 4（全 no-onset，speech_then 0）/FAILED 0/tail-cut 0。
  - 读回 56/56 条全部 ok，CER 汇总与 job4b 相同：pre_E 0.0469/max 0.5、robust_E 0.0239/max 0.3、pre_F 0.0373/max 0.2152、robust_F 0.0425/max 0.2025，`repeat_ge8=0`。
- **门禁/内存/清理（job5）**：
  - 两个 run 的 `runner rc=1`（job5 脚本末尾 `JOB5_RC=1` 仅是传播 runner rc，不是清理失败）原因与 job4b 相同且仅 replay gate 失败；`strong_terminal_no_regression` 仍 `not_evaluable`；`clock_gate pass=true`（median 1.173 GHz；s2 2868 / s1 4832 samples）；`memory pass=true`（MemAvailable min s2 2686.1 / s1 2703.7 MiB；swap growth 0 / 512 KB）。
  - `mem_ledger.tsv` steady→final RSS（KB）：s2 gateway 127916→129512（+1596；PSS 117618→119267），asr 2864384→2859664（−4720），tts 5216452→5211968（−4484），llm 3827840→3823436（−4404）；s1 gateway 125636→127176（+1540；PSS 114831→116267），asr 2831316→2831316（0），tts 5208780→5208820（+40），llm 3852996→3853108（+112）；两 run `after_alternating_default == final`（稳态后无泄漏增长趋势）。
  - 清理：log 显示 `active_marker absent`，端口 18400/18401/18402/18403/18404/18409 全部 `free=True`；两个 run `summary.cleanup` 四服务 `stopped=true`、`ports_free` 全 true、`active_marker_removed=true`、`all_verified_stopped=true`；job5 脚本删除远端 payload 目录；未触碰生产。tar 出现一次 `work: file changed as we read it`（RSS sampler 并发写），解压分析完整。

## 5. 音频连贯性/流畅性判定（修复后是否“流畅 OK”）

- **离线 PCM 内部静音（明确指标）**：
  - 修复后 robust_E/robust_F 在 12 measured 轮中 **>300 ms 内部 gap = 0、>500 ms 内部 gap = 0、>1000 ms = 0**；最大内部 gap 分别 **160 ms**（s2 robust_E，T07）和 **150 ms**（s1 robust_F，T05）；修复前 s1 pre_F 有 3 个 >300 ms（2 个 >500 ms，max 630 ms），s2 pre_E 最大 210 ms。
  - 首句→第二句间隙（飞书口径）：s2 p50 35 ms / p90 70 ms / max 80 ms（修复前 50/60/60 ms）；s1 p50 65 ms / p90 70 ms / max 70 ms（修复前 65/80/80 ms）；长回复子集 s1 10 条 p50 65/p90 70/max 70 ms、s2 3 条 p50 70/max 70 ms。全部远低于 100 ms 级。
  - 尾部静音：s2 修复前 t14 离线 1370 ms（probe 1405 ms），修复后全 cell max 65 ms（probe 95 ms）；s1 全 cell 离线 max 65 ms（probe 85 ms）；无 >200/>500 ms 尾静音行。
  - 基础质量：削波/近削波样本 0，峰值 12,927–28,287（int16 上限 32767），无异常长尾；离线静音比 mean 0.079（s2 robust_E）/0.060（s1 robust_F），含正常 clause 间停顿。
  - 重复前缀/时长异常：s1 robust_F t09 读回无重复“小明”，len_ratio 0.797（相比修复前 0.823 反而略低，是 Markdown 符号/Markdown 列表语音化归一化差异，不是缺句；音频 active 10195 ms vs pre_F 10755 ms，因去掉 630 ms 静音填充与重复前缀后更短）；s2 robust_E t14 读回 len_ratio 1.0（修复前 0.5）。全 56 条 `repeat_ge8=0`。
- **明确判定**：
  1. **离线音频内容/内部静音口径**：robust_E 与 robust_F **通过严格口径**（无 >300/>500 ms 内部 gap、无尾部长静音、无缺句/重复前缀、无削波）。s2 t14 整句静音缺陷修复。
  2. **实时播放连贯口径**：**未完全达标**——到达侧欠载反而变差（s2 robust_E `total_underrun` p90 1093.0/max 1146.9 ms，pre_E 排除 t14 后 p90 93.1/max 138.8；s1 robust_F p90 1295.9/max 1892.5 vs pre_F 659.1/1103.6；max_gap 同样增大），runner replay gate 仍失败。根因是 robust 不再把 no-onset 重试等待期间的静音填充当音频发送，180 ms gap cap 只保留极短静音；而 TTS 单候选 no-onset 重试需 ~900 ms（`TTS_RETRY_ABORT_MS`）且中段 clause 重试会在到达流中形成 1.3–1.9 s 停顿。修复前这些停顿被“假静音填充”掩盖但产生 600 ms 级 PCM 内部 gap/重复前缀；修复后 PCM 内容干净但到达实时性暴露。**这是修复后最需要诚实标注的残余缺陷**，不是“全部流畅 OK”。
  3. **读回 CER**：s2 0.055→0.028（t14 0.5→0.0）；s1 0.040→0.046（同音/格式随机差异，重复前缀消除）；全 56 条 robust_E 0.0239/robust_F 0.0425。读回 CER 受 ASR 同音字与 Markdown 符号影响，只是可懂度代理，不等同人工听感。
  4. **人工听感/MOS**：未做（无法由本会话完成）；UTMOS/DNSMOS/PESQ 在 NX 本地不可用且未下载安装。已保存代表性 WAV 供人工试听（见 §7）。

## 6. 残余风险与未覆盖项

1. **到达欠载/max_gap 回退（中高风险，实时体验）**：如上，robust 路径下 no-onset 重试等待（~900 ms/次）在移除静音填充后变成明显到达停顿；本轮未缩短 `TTS_RETRY_ABORT_MS`，也未做并行预取/重试期间填充合法短静音；s1 robust_F t09 `total_underrun` 1892.5 ms、t10 1295.9 ms，s2 robust_E t06/t11 1146.9/1093.0 ms 仍需后续优化。runner replay gate 在基线与修复后均失败，未达成“全门禁通过”。
2. **spec-loop bridge 已在 job5 NX 实测验证**：job4b 中 robust measured 轮 `clause_speech_mismatch_ms` 实际未计算（None）；job5 已确认 robust_E 44/44、robust_F 72/72 clause 元数据齐全、12/12 轮 `clause_speech_mismatch_ms=0.0`、`strict_failures=[]`。但 legacy(robust OFF) 路径仍缺少 per-clause `speech_ms`，该新检查不会在 legacy 上生效（见 #3）。
3. **legacy 路径盲区**：robust 默认 OFF，旧 run/legacy 模式下整段非全静音的“单句静音”仍不可由新 probe strict 检出（依赖 robust 的 clause speech 元数据或日志 FAILED 解析）；若生产不开启 `TTS_ROBUST_STREAM=1`，缺陷仍存在。
4. **读回 ASR 误差与样本量**：每 cell 仅 12 measured 轮（n=12，采样 default 随机），CER 受同音字/标点/书名号等 ASR 归一化噪声影响（如 t08 0.3、t14 湘菜）；无法替代人工听感。s1 robust_F mean CER 0.046 略高于 pre_F 0.040，已如实列出。
5. **失败/尾静音严格门禁尚未成为 runner 硬失败**：probe `strict_failures` 输出新字段，但 `run_p1_ab.py` 既有门禁仍只看 replay/margin 等；新增 `failed_clauses/low_speech/mismatch>120/all_silent` 未接入 runner 顶层 gate，因此即便出现单 clause 失败，runner 也未必汇总为硬失败（需后续接线）。
6. **长会话 history 裁剪**：`_trim_history` 20 条/1500 字限制；12 measured 轮内 prompt 已近 600 tokens，更长会话早期约束可能丢失，未覆盖 >20 轮。
7. **上下文回答能力**：s1 仅 6/12 pass，属 MiniCPM5-2B-int8 能力/角色遵循限制；未改 prompt，不宣称可通过 prompt 安全修复。
8. **TTS worker BrokenPipe/request failed**：s2 robust 仍有 8 次 BrokenPipe/request failed（s1 4 次，修复前 8/5 次），来自取消/断开连接；未纳入本轮目标，未验证是否影响后续请求。
9. **首次失败尝试目录**：`20261218T045633Z_mt_robust_s2/s1` 留在 NX；job4b tar 曾出现 `work: file changed as we read it` 警告（sampler 写入），已人工核对 fetch 文件完整，无解压错误。
10. **其他 agent 并发**：job5 排队期间 NX 锁被其他子会话占用（degraded/edge）；本任务未干扰其进程/端口，也未清理非本任务文件。

## 7. 交付路径与复现

- **报告**：`/Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1218-NX-tts-robustness-fix.md`
- **补丁/清单**：
  - `docs/patches/nx-robustness-tts/gateway_tts_robustness.patch`（550 行，sha256 `a34ab9ee7be2fcb97fd76273cb7264f9e461f09de0243f0bb5d847adcf79c8f9`）
  - `docs/patches/nx-robustness-tts/nx_system_probe_speech_metrics.patch`（155 行，sha256 `0f996e7691a6b4ce79f461138a5e707f95b5989dc05c39cc6a2f65405a6b9896`）
  - `docs/patches/nx-robustness-tts/README.md`、`MANIFEST.json`
- **指标 JSON**：`docs/assets/nx_tts_robustness_fix_metrics.json`（job4b 完整分析结果，源 `/tmp/suite4/fix_metrics.json`）与 `docs/assets/nx_tts_robustness_fix_metrics_job5.json`（job5 完整分析结果，源 `/tmp/suite5/fix_metrics.json`）；均含 cell summary、逐轮 rows/clauses/log/readback/audio metrics
- **代表性输出 WAV**（`docs/assets/audio/multiturn/`，索引 `fix_selected_wav_index.json`）：
  - `fix_mt_s2_pre_E_t14.wav`（修复前整句静音/缺第二句，3350 ms，CER 0.5）
  - `fix_mt_s2_robust_E_t14.wav`（修复后完整，3025 ms，CER 0.0）
  - `fix_mt_s1_pre_F_t09.wav`（修复前 600/630 ms gap + 重复“小明”，15130 ms）
  - `fix_mt_s1_robust_F_t09.wav`（修复后 140 ms max gap、无重复，12675 ms）
  - `fix_mt_s1_pre_F_t14.wav`（修复前 360 ms gap，2980 ms）
  - `fix_mt_s1_robust_F_t14.wav`（修复后 140 ms max gap，2750 ms）
  - 另有旧 suite3 WAV 保留未改动；人工试听请直接播放上述 WAV。
- **NX 数据路径**：
  - job4b：`/home/wwxq/apxopt/results/nx_system/final_v2/runs/20261218T050815Z_mt_robust_s2r2`、`..._s1r2`（含 cells/logs/pcm/wavs；fetch 归档 `work/suite4_fetch.tar.gz`，本地 `/tmp/suite4/fetch/`）
  - job5：`/home/wwxq/apxopt/results/nx_system/final_v2/runs/20261218T060538Z_mt_robust_meta_s2`、`..._s1`（fetch `..._s2/work/suite4_fetch.tar.gz`，已取回本地 `/tmp/suite5/fetch/`）
  - aborted attempt：`.../runs/20261218T045633Z_mt_robust_s2`、`..._s1`
- **复现/脚本**：本任务临时脚本在 `/tmp/suite4/`：`analyze_fix.py`、`fix_metrics.json`、`fix_metrics.log`、`report_tables.md`、`s16_to_wav.py`；NX 执行脚本 `/tmp/suite4_payload3/job5.sh`（job4b 为同目录 `job4b.sh`）。补丁应用顺序：`app_base` → `gateway_session_orchestrator` → `gateway_spec_turn` → `gateway_llm_hold` → `gateway_clause_split` → `gateway_text_endpoint` →（F）`gateway_tts_punct` → `gateway_tts_robustness`；probe 补丁应用到 `nx_system_probe.py`；E/F 变体在 robust cell 额外设 `TTS_ROBUST_STREAM=1,TTS_ROBUST_GAP_CAP_MS=180,TTS_ROBUST_STALL_MS=1200`。
