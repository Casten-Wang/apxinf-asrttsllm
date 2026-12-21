# final62 候选规格（离线草案，未在 NX 实测）

> 约束：本目录只新增草案文件；不改任何现有 `apps/`、`runs/`、`reports/`、`J*.json`、`B.env`。
> 本文所有数字均来自已有本地记录（2026-12-17 ab3 与 2026-12-18~21 现存报告/日志），**不是新实测**。

## 1. 结论先行

1. `ab3` 的 `client_ttfa=351.9 ms`（warm 第 2 轮）与当前 F32/Joint59 的 `voice_ms≈0.90~0.93 s` **不是同口径、同测试音频、同回复**：
   - ab3：`t_last_speech → 首个原始 PCM`，音频 `input_zh_weather.wav`（语音 1.081 s，固定尾静音 500 ms + `explicit_eos=True`）；无 `TTS_TRIM_LEAD` / `TTS_CONFIRM_ONSET` / `TTS_ROBUST_STREAM` / `EDGE_TTS_PREBUFFER_MS`。
   - 当前：`runs/fitF32/voice.jsonl` 的 `voice_ms` 是 WAV 结束 → 客户端 24 kHz 回放中首个有声 10 ms 窗（含 `TTS_TRIM_PREROLL_MS=30` 的 30 ms 前置；首包 `pcm_ms=896.86 ms`）；`w00_weather` 是 1.04 s 合成音，无 EOS，尾部为 `voice.py` 的 1.6 s 静音；回复也不同（ab3 42 字/6 句，当前 37 字/3 句）。
2. 从 351.9 ms 到当前约 0.90 s 的增量中，**一部分是口径/端点协议，一部分是 12-18 后的鲁棒性门控，不能笼统归因于“模型变慢”**：
   - 文本端点必须等 provisional ASR 完成才分类（问题目标 12 帧，但实际在 `sil=17~22` 才触发），使 `turn_end` 从 ab3 的约 132 ms 增至约 358 ms（+226 ms），同时把问题类的投机提前量从 32.4 ms 压到 2.4~10 ms。
   - 首块 `tts_first_ms` 在当前网关鲁棒路径为 ~302~323 ms（worker `tts.log` 首块仍仅 ~140~188 ms），而 suite2 E 同天气为 `tts_first=144.0 ms`；这 ~180 ms 并非 ASR/LLM 模型变慢，而属 TTS 鲁棒/确认有声/trim 等待路径及运行抖动。
   - 首句分句 `CLAUSE_FIRST_MAX_CHARS=6`（旧为 5）使“我无法获取”等 5 字首句多等 1 个 token（约 +33 ms），叠加首轮 LLM `llm_ttft` 96 ms vs ab3 44.7 ms 的冷启动/差异。
   - ASR `asr_ms` 在 ab3 为 141.85 ms，当前 F32 w00 为 214.09 ms、J59 问题轮 202~242 ms（+60~100 ms）。在“文本端点等 ASR”的设计下，这会直接推迟端点并吃掉投机提前量；需同栈 A/B 排查，不能归为纯策略。
3. **不建议整体回滚**到 ab3 的固定 12 帧 hangover。仅可在隔离 profile 中做小范围、env-gated 的 A/B：
   - 保持 `VAD_TEXT_ENDPOINT=1` 及 request/neutral/open 长阈值，保留噪声/回声/打断/迟到重试/否定路由等全部安全开关。
   - 优先验证的低风险 env 变量：`CLAUSE_FIRST_MAX_CHARS=5`；可选独立臂验证 `EDGE_TTS_PREBUFFER_MS=0`、`TTS_FAST_ONSET=1`（仅 Joint60 已实现）；不单独靠降低 `VAD_TEXT_QUESTION_FRAMES` 取巧（ASR 未完成时无触发效果）。
   - 真正的 351.9 ms 复现依赖“ASR 在 ~192 ms hangover 前返回”，否则固定 hangover 也会被 ASR 耗时顶住；若强行在 ASR 前按 12 帧定端点，会回归 400~600 ms 停顿/请求/陈述误切（如 `e09/q_f09`），不建议进入默认配置。

## 2. 候选配置（Phase A：仅 env，零改代码）

基线：`Joint59` / `Joint60` 现有配置（`runs/joint59-turns/env.json`、`J59.json`、`J60.json`）。
候选臂（每次只变 1 项，隔离栈运行，报告与基线同口径）：

| 臂 | env 变更 | 预期收益（待测） | 主要风险 / 必测回归 |
|---|---|---|---|
| F62-A0 | 基线不变 | — | 对照 |
| F62-A1 | `CLAUSE_FIRST_MAX_CHARS=5`（6→5，回到 ab3） | 5 字首句（如“我无法获取”）少等 1 token，约 −30 ms | 首句更短、语义/词边界；需跑 `CLAUSE_AVOID_DANGLING`、列表标签/引号/感叹号、长回复欠载与可懂度检查 |
| F62-A2 | A1 + `EDGE_TTS_PREBUFFER_MS=0`（150→0） | 短首句/立即有声场景可省 ~150 ms 级预缓冲等待（w00 上仅 0.07 ms） | 多句回复更易欠载/断音；需 `max_underrun/max_gap/underrun` 门禁与多轮长回复回归；若任一回归，保持 150 |
| F62-A3 | A1 + `TTS_FAST_ONSET=1`（**仅 Joint60 源码实现**；Joint59 无此开关） | onset 确认由 4/10 改为 2/20 个 5 ms 窗（孤点仍不确认），理论只省 ~10 ms 级 | 需复验静音/点击误确认、重试/去重、trim 字节不变；以主线程后台 Joint60 结果为准 |
| F62-A4（低优先） | `VAD_SPEC_ASR_FRAMES=1`（2→1） | 投机 ASR 最多提前 16 ms | 可能截断短语音/改变 ASR 文本；CER/首字准确率必须 0 回归；收益小，默认不启用 |

建议显式固定但**不要**在本轮改动的开关（保留现有安全值）：
- `VAD_TEXT_ENDPOINT=1`、`VAD_TEXT_QUESTION_FRAMES=12`、`VAD_TEXT_REQUEST_FRAMES=40`、`VAD_TEXT_NEUTRAL_FRAMES=46`、`VAD_TEXT_OPEN_FRAMES=80`、`VAD_TEXT_ASR_TIMEOUT_FRAMES=90`
- `VAD_HANGOVER_FRAMES=12`、`VAD_SPEC_TURN=1`、`VAD_SPEC_TURN_MIN_SILENCE=8`、`VAD_SPEC_ASR_FRAMES=2`
- `EDGE_NOISE_GUARD=1`、`EDGE_MODULATED_VOICE=1`、`EDGE_MAX_BUFFER_SECONDS=36`
- `BARGE_IN_ECHO_GUARD=1`、`BARGE_IN_ECHO_PLAYOUT=1`、`VAD_BARGE_MIN_FRAMES=29`、`VAD_BARGE_INTENT=1`、`GW_BARGE_REPLY=1`
- `TTS_ROBUST_STREAM=1`、`TTS_TRIM_LEAD=1`、`TTS_CONFIRM_ONSET=1`、`TTS_STOP_SILENCE=1`、`TTS_RETRY_SILENT=1`、`TTS_RETRY_NO_DUP_PREFIX=1`、`TTS_LATE_ONSET_RETRY=1`、`TTS_COMPLETION_V1=1`
- `ASR_RAW_PCM=1`、`ASR_LONG_TURN=1`、`ASR_EARLY_PREFIX=1`、`LLM_STOP_DURING_TTS=1`、`LLM_STOP_HOLD_CLAUSE=1`

## 3. Phase B（可选、需另行评审的极小补丁草案；本次未改代码）

只有离线/NX 证据表明“ASR 返回 > 192 ms”且业务明确愿意为干净短问牺牲部分停顿容错时，才考虑新增 env 开关（默认 OFF）：
- 建议名：`VAD_TEXT_EARLY_HANGOVER=1`（仅影响 `VAD_TEXT_ENDPOINT=1` 且 provisional ASR 未完成时）。
- 语义草案：若 `silence_frames >= VAD_TEXT_QUESTION_FRAMES` 且 `vad_hangover_frames` 已到、provisional ASR 仍未返回，可尝试用现有 smart-turn/端点概率或静音前短语音条件提前收口；**不得**无条件对所有语音在 12 帧收口。
- 已知不可回避：没有 ASR 文本就无法区分“真问完”与“句中停顿”；若只是无条件恢复固定 hangover，`VAD_TEXT_QUESTION_FRAMES` 会失效，直接重新引入 ab6 前的停顿误切问题。若 smart-turn 复判在 e09/q_f09/噪声集上不达标，则放弃该补丁，改为优化 ASR 延迟（同栈 A/B：ASR 二进制/队列、`ASR_LONG_TURN`/`ASR_EARLY_PREFIX`/`ASR_NATIVE_TOKENIZER`、trim 后识别）使 provisional ASR 回到 hangover 之前，现有 `text_question` 逻辑即可自然恢复 ~30 ms 投机提前量。

## 4. 离线验证顺序（先离线，后由主线程排 NX）

1. **只读解析**：写离线脚本逐帧回放 `w00_weather.wav`、`input_zh_weather.wav`（若本地存在）、`q_e08/q_f02/q_f09/q_y03/n04_q_pause350/n05_s_pause600/n06_open_pause1000/n07_open_trailing` 以及白噪/ Babble/回声/短插话夹具；不连 NX，不写现有 runs。
2. **状态机断言**：
   - 干净短问：`text_question` 触发帧/`sil`、`spec_lead_ms`、`first_clause_ready_ms`、`tts_first_ms`、`pcm_ms/voice_ms` 与基线的差值分解；验证 cap=5 时首句不产生残词/词中切分。
   - 停顿/开放句：`n04/q_f09` 等不得提前误切；`request/neutral/open` 触发帧不下降。
   - 噪声/回声：`EDGE_NOISE_GUARD` 命中时不发 provisional ASR/不误停；回声循环不 barge；`-12 dB` 白噪仍是已知残余风险，需确认不恶化。
   - 打断/否定：`_barge_reply` 仅 stop/wait；否定取消/纠错不误答；`VAD_BARGE_MIN_FRAMES=29` 不放松。
   - TTS：`TTS_TRIM_LEAD`/`TTS_CONFIRM_ONSET`/`TTS_LATE_ONSET_RETRY` 对静音/重试/首音不重复；`TTS_FAST_ONSET` 下单点 click 仍 abort。
   - 协议：`explicit_eos` 单独归类，不与自动端点混合报 p50。
3. **新文件自检**：仅 `devlocal/nx-eval/final62/` 下新增文件；`git status`/差异确认未触碰既有 app/run/report/J* 文件；Python 草案 `py_compile`。
4. **之后再由主线程安排隔离 NX**：新 profile（例 `F62A`/`F62B`），与 Joint59/Joint60 同栈交替 A/B；每轮至少报 `trigger(sil)`、`asr_ms`、`spec_lead_ms`、`first_clause_ready_ms`、`tts_first_ms`、`ttfa_ms`、`pcm_ms`、`voice_ms`、`lead_ms`、`underrun/max_gap`、CER/误切；禁止把不同 trigger/测试集的 p50 直接相减。
