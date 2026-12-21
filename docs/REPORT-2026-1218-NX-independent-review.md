# ApxInf 独立审查报告（2026-12-18 NX 语音系列报告、补丁与门禁；含组合回归复审）

- 审查角色：独立审查 / 审计子代理（不参与实现，不修改任何其他代理交付物；未执行 NX GPU 作业、未访问生产端口/服务、未 `git push`；仅做本地文件、JSON/manifest、WAV 元数据、哈希与隔离 scratch 目录补丁试应用检查）。
- 审查时间：初审 2026-12-18 16:00–16:20（+08:00，UTC 08:00–08:20）；组合回归交付后复审 16:50–17:10（+08:00，UTC 08:50–09:10）。
- 审查范围：
  - `docs/REPORT-2026-1218-NX-tts-single-model.md` + `docs/patches/nx-voice-tts-single/`
  - `docs/REPORT-2026-1218-NX-multiturn-audio-quality.md` + `docs/assets/multiturn_{manifest,metrics}.json` + `docs/assets/audio/multiturn/`
  - `docs/REPORT-2026-1218-NX-edge-protocol-soak.md` + `docs/assets/edge_protocol_manifest.json` + `docs/patches/nx-robustness-edge/`
  - `docs/REPORT-2026-1218-NX-degraded-audio-bargein.md` + `docs/assets/degraded_manifest.json` + `docs/patches/nx-robustness-degraded/`
  - `docs/REPORT-2026-1218-NX-tts-robustness-fix.md` + `docs/assets/nx_tts_robustness_fix_metrics*.json` + `docs/patches/nx-robustness-tts/`
  - 既有基线报告 `docs/REPORT-2026-1217-NX-voice-comprehensive-suite2.md` 与 `docs/patches/nx-voice-endpoint/`、`docs/patches/nx-voice-ab6/`
  - 组合集成 `docs/REPORT-2026-1218-NX-combined-regression.md` + `docs/assets/combined_regression_manifest.json` + `docs/patches/nx-combined/`（复审时已完整交付）

---

## 0. 结论先行（Verdict）

**可信，可作为隔离 NX 实验/回归证据与默认 OFF 候选补丁归档；组合集成（报告、manifest、MANIFEST、补丁、清理证据）本次复审通过完整性与数值复核；但仍不可作为生产就绪、SOTA 或“整体门禁通过”验收。**

- **可信的部分**：
  1. 五份新报告的核心数值绝大多数可从原始 JSON / 本地镜像 metrics / WAV 清单复核一致，未发现伪造通过或隐瞒主要失败。
  2. **组合回归已完整交付并复核通过（仅两处正文小错见下）**：`REPORT-2026-1218-NX-combined-regression.md`（242 行/30208 B，sha256 `689524f5…d1ddbe`）、`combined_regression_manifest.json`（9871 行/278121 B，sha256 `fd2db3bb…f2a5`）、`nx-combined/{gateway_all_robustness.patch,nx_system_probe_speech_metrics.patch,README.md,MANIFEST.json}` 均存在且哈希/字节/行数与 MANIFEST 一致；干净 app_E 副本应用合并补丁 `patch -p1 --forward` rc=0、`py_compile` rc=0，产物哈希 `app.py ec5049d0…` / `session_orchestrator.py 356c9689…` 与 README/MANIFEST 及运行快照一致；probe 补丁对 base probe（`930df6c6…`）应用 rc=0、`py_compile` rc=0，产物 `c9ee243b…` 一致。运行窗口 `08:22:45Z–08:43:01Z`、总墙钟 `1215.81 s`、errors `[]`、清理与端口释放证据均与 manifest 一致（详见 §2.7、§8）。
  3. 报告明确披露关键失败与限制：`overall_pass=false`、replay strict 门禁失败、`e02`/`e09` 边角失败、s2 E t14 整句静音/`CER=0.5`、模型上下文遵循 6/12 fail/partial、无 MOS/UTMOS/DNSMOS/PESQ、物理声学未测、TTS W8A8 非精确且 SNR 为负、TTS robust 实时到达欠载反而变差、长时 soak 仅 21.5 min、默认 OFF 需 opt-in；组合报告亦诚实列出 FULL/SAFE 权衡与失败（FULL +389 ms 打断延迟/丢弃短命令/TTS underrun 回退；SAFE 短附和与 e09 未修、white 噪声仍误切并产生幻觉 follow-up；babble 三档均仍打断；`EDGE_MAX_BUFFER_SECONDS`/prebuffer>0 未在短组合回归触发）。
  4. 补丁哈希、行数、字节数与 README/MANIFEST 核对一致；所有新增 gateway / Rust 实验开关默认 OFF（唯一需注意的语义陷阱仍是 `codec_profile` 的 presence-based 开关，见 §3、§4）；`nx-combined/gateway_all_robustness.patch` 已正确合并 spec-live TTS 调用点（保留 `meta=clause_meta if robust_mode else None` 并在其后插入 prebuffer 包装），解决了分体补丁文本冲突。
  5. 真实增益存在边界：同 WS 多轮已验证（含组合回归 9 轮 `strict_failures=[]`）；edge 后续补丁确实修复 `e02`/`e09` 等；TTS robustness job5 修复 spec-live 元数据盲区并使 s2 E t14 恢复 `CER=0`；degraded 回声/短 backchannel 判别在小样本上有效；单模型 profiling 与 W8A8 非精确性披露诚实。
  6. 2026-12-17 历史基线报告正文未被覆盖（mtime 仍为 Dec 17 20:36），新增报告均为独立文件；`docs/assets/audio` 总计约 23 MB，WAV/索引哈希与字节数校验通过，无缺失资产（个别报告使用简写文件名，不构成缺失）。
  7. 交付方声称的文档修复均已复核：edge 报告重复 `### 8.1` 已只剩一行（行 397）；`degraded_manifest.json` 已加 `updated_utc=2026-12-18T08:27:36Z`、`provenance`、`metric_definitions`，`p50=107.6` 同时给出上/下中位与标准中位（69.5/88.55），roundtrip 改为 valid-only（n=96/mean 0.00614/max 0.1333）并保留 raw runner  provenance；`nx-voice-tts-single/MANIFEST.json:45` 已改为实际字节顺序，报告 §7.1 校验和表与文件一致。

- **不可信 / 未完成 / 不接受的部分**：
  1. **组合报告存在两处正文与 manifest 不一致（LOW，但应修正）**：
     - `docs/REPORT-2026-1218-NX-combined-regression.md:101` 写“FULL/SAFE 在 s1 t4 的 `text_question(sil=30)` 与 s2 t5 的 `text_question(sil=30)` 均按 q30 正常收尾”。实测 manifest：FULL s1 t4/s2 t5 均为 `sil=30`（q30），但 **SAFE 为 q12，s1 t4=`text_question(sil=29)`、s2 t5=`text_question(sil=24)`**；三档 `strict_failures=[]` 仍成立，报告行 186 亦正确写 SAFE 保持 12。行 101 需改为“FULL 按 q30 正常收尾；SAFE 保持 q12 亦正常收尾（sil=29/24），三档 strict_failures=[]”。
     - 同报告 `:171` OFF 行“extra 日志”列写 `` `gw_traceback=0`（协议片段外） ``，但同 manifest `results.protocol.OFF.extra_log_counts={"gw_traceback":8,"gw_error_line":8}`，同行右侧也写 8/8，原始日志确有 8 次 traceback。应改为明确“协议片段外额外计数=0；本协议片段内 gateway traceback/ERROR=8/8”，避免自相矛盾。
  2. **未达到生产就绪/推荐生产配置**：全部修复默认 OFF，生产行为未被本次实验改变；也没有一个已固定、已完整重跑并通过全门禁的生产组合。组合回归的 FULL 与 SAFE 均存在明确未修复项/权衡（详见 §0.3、§5）：FULL +389.1 ms 真实打断延迟并丢弃 `≤448 ms` 短命令/短附和、q30 使 `ttfb_text +199.7–239.3 ms`（e09 TTFA +158.5 ms）、TTS robust 带来实时 underrun/max_gap 回退；SAFE 短附和仍误切、e09 仍 `CER=0.5`、white −12 dBFS 仍切旧回复且后续出现幻觉回复（gap 1475.9 ms / underrun 1130.0 ms / tail-cut 1）；babble 三档均仍打断；OFF 原样复现 E 基线缺陷（echo barge=3、协议 2/10 + 8 traceback、legacy retry 29/tailcut 9）。报告标题列 `FULL（推荐全开）`（行 13）属过度简化措辞，应加代价限定或改为“功能最全（有代价）”。
  3. **分体补丁文本冲突仍是手工叠加风险**：`nx-robustness-tts/gateway_tts_robustness.patch` 与 `nx-robustness-edge/gateway_edge_followup.patch` 在 spec-live TTS 调用点仍互相排斥（任一顺序失败 1 hunk 并留 `.rej`）。正式合并补丁 `nx-combined/gateway_all_robustness.patch:1318-1328` 已解决并验证；但部署/安装说明必须明确“使用合并补丁，不要逐补丁无脑 `patch -p1`”，或提供有序自动化 merge。
  4. 新 probe strict 检查仍未接入 runner 顶层门禁（job5 runner `rc=1` 源于既有 replay strict 门禁，而 `strict_failures=[]`）；legacy OFF 路径仍存在元数据检测盲区（job4b spec-live 字段为 null）。报告已披露，但“门禁变绿”不能通过替换门禁口径或漏接线来宣称。
  5. 真实声学（物理麦克风/扬声器/房间混响/非线性回声/AEC）、主观或标准音频质量（MOS/UTMOS/DNSMOS/PESQ）、>20 轮历史与 `_trim_history` 长会话、>30 s 输出完整读回、数小时 soak 均未验证。组合回归为单次运行、每场景每档 1 次采样（行 242 的“NX 负载/抖动约 ±10–40 ms”并非本 run 实测统计，只是单样本推断，应降格为限制说明）；组合覆盖为子集（edge 4 例、protocol 10 项、多轮 9 轮、barge 7 例），未在最终组合配置上全量重跑 28 边角/22 协议/36 soak/12 轮多轮。`EDGE_MAX_BUFFER_SECONDS=28` 与 `EDGE_TTS_PREBUFFER_MS>0` 未在组合回归实际触发/验证（已披露）。
  6. 单项性能探索并非 SOTA：单模型 TTS 基线 RTF 0.639–0.665 仍距 harness 下界约 24%；W8A8 造成负 SNR（short `−1.879 dB`、long `−2.629 dB`）与时长/帧数漂移，报告已明确“实验性、默认 OFF、不入生产”。非精确 codec 同样默认 OFF 且缺 MOS。

---

## 1. 审查方法与证据复核结果

| 检查项 | 方法 | 结果 |
|---|---|---|
| 报告与资产存在性 | `ls` / 清单遍历 / WAV 头检查 | 五份新报告、历史基线、各 manifest、WAV、索引及组合报告/manifest/MANIFEST/README 均存在；`docs/assets/audio` 约 23 MB |
| 哈希 / 行数 / 字节数 | `shasum -a 256`、`md5`、`wc -l`、`wc -c` 对照 MANIFEST/README | 全部匹配（含 `nx-combined` 全部产物与 6 个源补丁；文档修复后 `MANIFEST.json`/README/报告哈希亦匹配）；详见 §8 |
| 数值一致性 | 用 Python 读取 `docs/assets/*.json`、`combined_regression_manifest.json`、本地镜像原始 metrics、`degraded_manifest.json`、`edge_protocol_manifest.json`、`multiturn_{manifest,metrics}.json`、`nx_tts_robustness_fix_metrics*.json` 对照正文 | 五份新报告核心数值一致；组合回归核心数值与 manifest/原始日志一致；发现组合报告两处正文小不一致（§4.1、§4.2）；此前 degraded manifest 口径/时间戳与 TTS/edge 文档瑕疵均已修复复核 |
| WAV 完整性 | 遍历 manifest `audio_artifacts`、`selected_wav_index.json`、`fix_selected_wav_index.json`、multiturn WAV 索引 | 数量/字节/sha256 全匹配；抽样 WAV 头为 16 kHz/1 ch/16-bit PCM，时长合理 |
| 补丁默认 OFF 与开关语义 | 审查每个 patch 的 env 解析代码与 README/MANIFEST | gateway/edge/degraded/Rust 新增功能默认 OFF；`codec_profile` 为环境变量存在即启用（已披露的陷阱） |
| 补丁可应用性与组合交互 | 在 scratch 副本（`/tmp/deg_audio/app_E` 等及本代理 artifact scratch）逐组 `patch -p1` / `--dry-run` / `py_compile` | E→G→H、E→T、E→0001→0002→0003、E→G→T/D 等成功；**T 与 G+H 任一顺序冲突 1 hunk**；`nx-combined/gateway_all_robustness.patch` 在全新 app_E 副本干净应用 rc=0 + `py_compile` rc=0，产物 SHA 与 README/MANIFEST 一致；probe 补丁对 base probe 应用 rc=0 + `py_compile` rc=0，产物 SHA 一致 |
| 历史报告未被覆盖 | mtime 与内容抽查 | `REPORT-2026-1217-NX-voice-comprehensive-suite2.md` mtime Dec 17 20:36 未改；新报告均独立文件 |
| 组合回归 | 复审读取报告/manifest/MANIFEST/README 与本地 `/tmp/nx_combined_work` 原始日志/摘要对照 | **PASS（带 §4.1/§4.2 两处 LOW 正文不一致）**：运行窗口 08:22:45Z–08:43:01Z，墙钟 1215.81 s，errors `[]`；关键指标、清理证据、冲突解决、语义重叠说明均与 manifest 对齐 |
| 文档修复复核 | 检查更新后文件与哈希/字段 | **PASS**：edge 重复 8.1 已修；degraded manifest p50/roundtrip/updated_utc/provenance 已修；TTS single MANIFEST 行 45 + 报告 checksum 表已修 |

---

## 2. 逐报告 / 逐声明审计表

> 标记说明：**PASS** = 数值/声明与可核对原始数据或补丁代码一致，或“不宣称”类诚实声明成立；**FAIL** = 存在实质缺漏/错误/门禁未过（报告若已诚实披露，同时注明“已披露”）；**UNVERIFIED** = 原始数据缺失、无法独立确认或属于未测试范围。

### 2.1 `REPORT-2026-1218-NX-tts-single-model.md` + `nx-voice-tts-single`

| 声明 / 检查点 | 结果 | 依据与说明 |
|---|---|---|
| 基线 warm p50：short total 1223.4 ms / RTF 0.665，med 2892.5 / 0.646，long 4757.0 / 0.639，xlong 8690.7 / 0.639；predictor/talker/codec 占比与相对 harness 下界 | **PASS** | 与 `scratch/tts_single/all_metrics.txt` 等本地镜像原始输出一致；基线与 NX 库 md5 `488dd74af3d8d9bc00420d267f2f4de0` 一致 |
| `conv_summary` 与 `prof` 4/4 精确；codec 变体逐字节结论；`b24` 仅 short 非精确（SNR≈45.3 dB） | **PASS** | 与原始汇总/`pcm_diff_all.json`（`scratch/tts_single/runs_local/pcm_diff_all.json`）一致；报告未把非精确变体宣称为 exact |
| W8A8 `pred/f` 19.37–19.41 ms（g64sp）/19.76–19.77 ms（g32），short total 1131.8 ms（−7.5% vs 基线），long 3725.5 ms，PCM 非精确：short SNR −1.879 dB/corr 0.0902/samples +7680；long SNR −2.629 dB/corr 0.0333/samples −1920 | **PASS** | 原始 g32 19.768 ms 与报告范围一致；负 SNR、长度/帧数漂移在 §3/§4 明确写出 |
| W8A8 默认 OFF、实验性、不入生产；“非 SOTA / 非精确”声明 | **PASS** | `w8a8_predictor.patch` 使用 env flag opt（默认 false）；报告 §1/§4 明确“默认 OFF、不入生产”；未宣称 SOTA |
| `codec_profile` 非精确探索默认 OFF 与质量风险 | **PASS（带陷阱）** | 报告/MANIFEST 已披露 `APXINF_QWEN3TTS_CODEC_PROFILE` 为 presence-based；但实现上设 `=0` 仍会启用（见 §3、§4），使用方必须 unset |
| 完整 paired A/B、更多模型、MOS/听感结论 | **UNVERIFIED / 未声称** | 报告明确仅单模型/筛选性实验（n=1 等），后续批次取消；无 MOS；报告未据此宣称听感安全 |
| 补丁哈希/行数/字节/应用 | **PASS** | MANIFEST 中 md5/sha256/bytes/lines 全部匹配；`tts_single_all.patch` 可在 `scratch/tts_single/nx_src` 干净应用；MANIFEST 第 45 行已修正为 `codec_profile.patch + w8a8_predictor.patch (actual byte order; 6 non-overlapping files)`；报告 §7.1 校验和表与 README/MANIFEST/补丁实际哈希一致 |

### 2.2 `REPORT-2026-1218-NX-multiturn-audio-quality.md` + `docs/assets/multiturn_*`

| 声明 / 检查点 | 结果 | 依据与说明 |
|---|---|---|
| 两个场景 × 4 变体（A/B/E/F），每 cell 14 轮（2 warmup + 12 measured），共 112 轮/96 measured；全部同 WS 单连接复用 | **PASS** | `docs/assets/multiturn_metrics.json` 与 manifest：所有 cell `connections_used=1`、`same_connection_verified=true`、`distinct_ws_obj_ids=1`、`errors=[]`；14 轮/ cell |
| s1 E/F 与 s2 E/F 的 TTFA、underrun/gap、retry、tail-cut、readback CER/exact 数值 | **PASS** | 对照 `multiturn_metrics.json`：s1 E ttfa p50 775.0、underrun p50 312.9/p90 2193.5/max 2712.0、max_gap 2712.9、retry 11；s1 F ttfa 782.5、underrun 118.4/713.3/1119.2、retry 4；s2 E ttfa 707.2、underrun 12.5/139.6/3643.4、max_gap 4216.2、retry 4、tailcut 1；s2 F ttfa 694.1、underrun 7.5/1049.1/1139.1、retry 5、tailcut 0；与正文一致 |
| s1 F 修复重试重复前缀/内部 gap 证据；s2 E t14 整句静音/`CER=0.5` 缺陷明确披露 | **PASS（失败已披露）** | s2 E t14 c2 1360 ms 静音 + 1370 ms 尾静音、读回缺后半句 `CER=0.5`（报告 §3.4 明确）；s1 F 仍有 gap>500 ms（t09 600/630、t14 360）并如实写明，未称为完美 |
| `overall_pass=false`、s1 swap 增长（913152 kB）、replay strict 失败、s2 warm t09 `clause_audio_mismatch_ms` 80/400 等失败门禁 | **PASS（诚实披露）** | JSON 中两场景 `overall_pass=false`、`errors=[]` 但 strict/replay/probe 失败项与报告一致；未宣称总体 PASS |
| 读回 CER/exact 数值与“仅 ASR 代理、无 MOS/UTMOS/DNSMOS/PESQ”声明 | **PASS（限制已披露）** | 汇总读回 n=56、mean≈0.0404、exact 42/56（含 warmup）与正文/JSON 一致；报告明确无 MOS/PESQ，不把读回等同听感 |
| E/F 是否真正隔离（harness 报“effective model env equals B”） | **PASS** | 报告 §1 明确说明 E/F 差异仅在 gateway env（`VAD_TEXT_ENDPOINT`/`TTS_PUNCT_DEDUP`），harness 告警为旧比较口径；实测 ASR/端点/音频确有差异 |
| >20 轮长期历史与 `_trim_history`（20 msgs/1500 chars）窗口影响 | **UNVERIFIED** | 本轮仅 12 measured turns；报告在 §3 明确将其列为结构性残余风险，但没有覆盖 >20 轮或 1500 字符裁剪的端到端测试 |
| 上下文遵循正确性（s1 6/12 fail/partial，s2 11/12 pass） | **FAIL（已披露）** | 非通过项如实列出（s1 实测 12 轮中仅 6 pass、部分错/失效）；报告未隐瞒 |

### 2.3 `REPORT-2026-1218-NX-edge-protocol-soak.md` + `edge_protocol_manifest.json` + `nx-robustness-edge`

| 声明 / 检查点 | 结果 | 依据与说明 |
|---|---|---|
| 边界输入 28 条：修正门禁 A 21/28、E 26/28、G 抽查 7/8；原始脚本 A `n_gate_pass=22/28` 与修正口径差异 | **PASS（差异已披露）** | 原始 `edge_A.json` 确为 22/28，manifest/报告采用修正门禁 21/28 并在正文说明；E 失败 `e02_noise_3s`、`e09_two_q_pause400`；G 继承 e09；未隐瞒失败 |
| 协议/会话测试 22 项：pre 11/22 pass（11 guard、3 alive same conn、4 exceptions）→ post G 15/22 pass（guard 22/22、13 alive same conn、0 exceptions）；17 MiB 超大帧被 close 1009 | **PASS（限制已披露）** | 原始 `/tmp/nx_edge_20261218/results` 与 manifest 一致；超大帧行为与关闭码明确写出 |
| soak 36 轮、elapsed ≈1290 s（21.5 min）、n_gate_pass 34、e09 indices 6/27 失败、replay strict 14/36、tts_retry 26、tail_cut 2、max_gap 2526.4 ms、max_underrun 1416.2 ms、无崩溃/泄漏趋势 | **PASS（限制已披露）** | 与 manifest/原始 JSON 一致；报告明确仅 21.5 min、单点 RSS/fd 观察不能证明数小时无泄漏 |
| 后续补丁 H（`EDGE_WS_GUARD`/`EDGE_PCM_ALIGN`/`EDGE_NOISE_GUARD`/`EDGE_TTS_PREBUFFER_MS`/`EDGE_MAX_BUFFER_SECONDS`）效果：E_baseline→H_guard 10/10 修复 e02（flatness .566/zcr .500、speech 0.30s）；H_q30 7/7 修复 e09（TTFB/asr_final +127.7…+227.9 ms，TTFA −44.5…+120.3 ms）；H_prebuf500 6/7、replay strict 0/7→3/7、TTFA +297 ms 中位/+870.8 ms max | **PASS（权衡已披露）** | manifest `followup` 阶段与原始 extracted/results 一致；报告明确 prebuffer 不修复 retry 行且非安全默认、q30 增加所有问句端点延迟 |
| 协议/边角真实音频 `audio_analysis`：期望文本 bug 已披露；修正后 16/16 有效 CER 0；e11 2×35.81 s 输出 HTTP 400（>30 s ASR 限制）；分块读回原始 CER 0.7943 受公式口述+源文本 `U+FFFD` 影响 | **PASS（caveat 明确）** | 与 manifest/原始分析一致；报告明确分块读回不等于完整正常读回 |
| 全部新增开关默认 OFF；无“整体 PASS/SOTA”宣称 | **PASS** | 代码中 `EDGE_*` 默认 `0`、`VAD_TEXT_QUESTION_FRAMES` 仅在显式设置时生效；报告 §8 明确失败门禁与残余风险，未宣称 SOTA/整体 PASS |
| 补丁/脚本哈希、README/MANIFEST；文档排版 | **PASS** | `gateway_edge_robustness.patch` 178 行/7707 B、`gateway_edge_followup.patch` 215 行/9100 B、`edge_gen.py` 与 README 哈希均匹配；脚本子目录存在（19 文件）；重复的 `### 8.1` 标题已删除，现仅行 397 一处（报告 sha256 `b78f1ec7…d82e`，595 行/78127 B） |
| 失败门禁诚实性 | **FAIL（已披露）** | A 21/28、E 26/28、G 7/8；e02/e09 未在未设 opt-in 时修复；replay strict 仍失败；报告明确列出并说明修正门禁与原始脚本差异 |
| 完整 28 条在 G/H 全量重跑、数小时 soak | **UNVERIFIED** | G 仅抽查 8 条，H 各阶段为 subsets；soak 仅 21.5 min，非长时稳定性证明；组合回归仅重跑 edge 4 例（见 §2.7） |

### 2.4 `REPORT-2026-1218-NX-degraded-audio-bargein.md` + `degraded_manifest.json` + `nx-robustness-degraded`

| 声明 / 检查点 | 结果 | 依据与说明 |
|---|---|---|
| 主 run：148 行（E 116 = 99 degraded+17 barge；A 32 = 25+7），wall 2223.66 s，errors `[]`，overall_pass=false；失败列表含 E false_cut 3、ASR exact 79/99、replay strict 51/97、retry 37；A 1、17/25、20/24、2 | **PASS（诚实披露）** | 与 `/tmp/deg_audio/results_main` 原始 metrics 及 manifest 一致；失败门禁明确列出 |
| E 99 条：exact 79/99（79.8%）、CER 均值 0.0905；false_cut 3 例（white_s00_w_10s、gap_900ms_at450ms_w00_weather、gap_1000ms_at850ms_w03_fruits）；no_llm_reply 1；A exact 17/25 | **PASS** | 原始 main run 一致；失败案例逐条命名、未掩饰 |
| E TTFA 正样本 n=94 mean 734.5/p50 655.1/p90 842.7/max 1958.0；underrun mean 356.43/max 5673.8；roundtrip 有效 n=96 mean 0.00614/max 0.1333 + 2×HTTP400；A 24/0.04337/0.1222 | **PASS（manifest 口径已修复复核）** | 正文数值与原始 main run 一致；`degraded_manifest.json` 已更新：`updated_utc=2026-12-18T08:27:36Z`、`provenance`/`generated_utc_note` 说明 `generated_utc=04:08:12Z` 为基线矩阵生成时间；`main_run.aggregates.E.turn.total_underrun_ms` 同时给出 `p50=107.6 (upper median)`、`p50_lower_median=69.5`、`median_standard=88.55` 及 `metric_definitions`；roundtrip 字段改为 valid-only（`roundtrip_valid_n=96`、`mean=0.00614`、`max=0.1333`、`error_count=2`），原始 runner 值（0.0264/1.0）保留在 `roundtrip_raw_runner` 供追溯；报告行 82/96 已同步标注两种口径与 valid-only |
| fix1（long_pause babble）：36.08 s→35.28 s、retry 2→1、tailcut 仍 1、exact true；roundtrip 仍 HTTP 400；clean TTFA +~40 ms | **PASS（未修复项已披露）** | 与 fix1 raw 一致；报告明确只修部分问题 |
| fix2/fix3/fix4 回声与 backchannel：echo loopback -12/-20 dB E/F0/A barge 3→F2/F2d/F3/F4 0，旧回复保留、follow-up exact；F2d 抑制 203/203 帧，非回声 maxC 0.942/backchannel 0.781/babble 0.794/white 0.797 未抑制；min16 仍误切，min20 weak，F4 min28 3/3 backchannel barge=0、true interrupt 仍 1（stopOnset 429.8–461.0 ms，+~390 ms）；client JSON 2.5 ms；white F4 barge=0 属偶然 | **PASS（权衡/限制已披露）** | 与 fix2/3/4 raw 及报告 §3–§5 一致；报告明确固定帧阈值是延迟/误切 trade-off，且 `<~448ms` 真实短命令会被丢弃 |
| 非阻塞门禁：F3 `replay_strict_pass=2/5`、`gw_retry_total=4` 等失败 | **PASS（已披露）** | 报告 §3.1/§5 及 manifest 中明确列出；未称 F3/F4 整体 PASS |
| `nx-robustness-degraded` 0001/0002/0003 默认 OFF、顺序 `0001→0002→0003` 应用后 SHA `9a3ee5a8…`；0001/0002/0003 行数/字节/sha256 匹配 README | **PASS（存在依赖/重复逻辑）** | 三补丁哈希与 README 匹配；按 README 顺序应用得到 `testapply_v6/gateway/session_orchestrator.py` SHA `9a3ee5a8…`；但 0002 单独依赖 0001，0003 与 `TTS_ROBUST_STREAM` 模式重复（§4.2、§4.3） |
| 清理与端口：final verification `checked_utc=2026-12-18T08:06:35Z`、lock_ok、ports 18400–18404 free、production 8100–8104 untouched | **PASS（交付方记录）** | manifest `final_gates.nx_final_verification` 记录一致；本次审查依约束未访问生产，未独立探测生产端口 |
| 无 SOTA/整体 PASS 宣称；所有修复默认 OFF | **PASS** | 报告开头与 §5 明确“不宣称 SOTA 或整体门禁全通过”；代码默认 OFF |

### 2.5 `REPORT-2026-1218-NX-tts-robustness-fix.md` + `nx_tts_robustness_fix_metrics*.json` + `nx-robustness-tts`

| 声明 / 检查点 | 结果 | 依据与说明 |
|---|---|---|
| 指标 JSON 与本地原始结果一致（job4b `nx_tts_robustness_fix_metrics.json` == `/tmp/suite4/fix_metrics.json`；job5 `..._job5.json` == `/tmp/suite5/fix_metrics.json`） | **PASS** | 文件逐字节/JSON 相等；报告数值与该 JSON 一致 |
| s2 E t14 修复前整句静音/读回 `CER=0.5`、underrun 3647.8/max_gap 4219.0；job4b robust_E t14 CER=0.0、0 retry/tail-cut、3 clauses 560/1110/1355 ms、PCM 3025 ms/active 2500/trailing 55 ms、underrun 226.0/max_gap 326.5 | **PASS** | 与 metrics 一致；修复行为可懂度恢复，报告未夸大 |
| job4b s1 pre_F→robust_F：内部 gap >300/>500 从 3/2 降为 0/0，max 150 ms，重复前缀消失；但实时到达 underrun p90 659.1→1295.9 ms、max 1103.6→1892.5 ms，replay gate 仍失败 | **PASS（退化已披露）** | 与 JSON 一致；报告 §1 第 ③ 条明确写“实时到达欠载反而变差，未达到‘实时流畅 OK’”，未掩盖 |
| job5：robust_E 44/44、robust_F 72/72 clause 元数据全部上报，12/12 `clause_speech_mismatch_ms=0.0`，`clauses_failed=0`，`clauses_tail_cut=0`，`strict_failures=[]`，probe_health pass；runner `rc=1` 仅因 pre-existing replay gate | **PASS（门禁接线缺口见 §4.8）** | 与 `_job5.json` 一致；报告 §2/§4.6 明确 job4b 的 spec-live 元数据盲区已修复，runner 仍失败 |
| job5 额外数据：robust_E `n_retry_attempts=5`、robust_F=3；job4b `retry=0` 因盲区；readback 56/56 ok mean 0.0376/exact 42/56 | **PASS** | 报告已列出 job5 数值差异，未简化为“全部提升” |
| `gateway_tts_robustness.patch` 与 `nx_system_probe_speech_metrics.patch` 哈希/行数/字节匹配 MANIFEST；默认 OFF；spec-loop bridge 仅 robust_mode 生效 | **PASS** | 哈希匹配：`gateway_tts_robustness.patch` 550 行/24532 B sha `a34ab9ee…`；probe patch 155 行/6589 B sha `0f996e76…`；`TTS_ROBUST_STREAM` 默认 `0` |
| 与 degraded 0003/edge 的交互及门禁 | **FAIL / 组合风险（部分已披露，合并补丁已解决文本冲突）** | 分体与 edge followup 文本冲突（§4.1）；与 degraded 0003 重复实现 retry-no-dup（§4.3）；新 probe strict 检查未接入 runner 顶层门禁、legacy OFF 路径仍有盲区（§4.8）；组合补丁已正确合并调用点并验证 |

### 2.6 既有基线 `REPORT-2026-1217-NX-voice-comprehensive-suite2.md` / `nx-voice-endpoint`

| 检查点 | 结果 | 说明 |
|---|---|---|
| 历史报告未改写 | **PASS** | mtime Dec 17 20:36；新增内容均在独立 2026-12-18 报告 |
| `nx-voice-endpoint` 补丁哈希/应用 | **PASS** | `gateway_text_endpoint.patch` sha `ffced477…`、`gateway_tts_punct.patch` sha `33c26e80…` 与报告一致；应用后 `session_orchestrator.py` sha `b8276865…` 复现 app_E |
| 基线作为新回归基线 | **PASS（历史范围）** | 2026-12-18 报告以 app_E 为对照基线；历史报告本身未重跑/未修订（技能/协议部分不作为本次新证据） |

### 2.7 Combined regression `REPORT-2026-1218-NX-combined-regression.md` + `nx-combined`

| 检查点 | 结果 | 说明 |
|---|---|---|
| 组合回归报告、manifest、MANIFEST、README、补丁完整性 | **PASS** | 报告 242 行/30208 B sha256 `689524f5…`；manifest 9871 行/278121 B sha256 `fd2db3bb…`；README 140 行/14478 B sha256 `94c0d1f5…`；MANIFEST 280 行/10232 B sha256 `829ccbac…`；补丁 `74494ed4…`（1393 行/62395 B）与 `0f996e76…`（155 行/6589 B）；`MANIFEST.json` 中 `artifacts` 与 6 个 `source_patches` 哈希/行数全部与实际匹配 |
| 合并补丁应用与编译 | **PASS** | 干净 app_E（`app.py 08d221f3…`、`session_orchestrator.py b8276865…`、`clause_splitter.py 5b460fce…`、`turn_detector.py 7a2e145f…`）副本应用 `gateway_all_robustness.patch` rc=0，`py_compile` rc=0；产物 `app.py ec5049d0…`、`session_orchestrator.py 356c9689…`（另两文件未改），与 README/MANIFEST/运行快照一致；probe 补丁对 base probe `930df6c6…` 应用 rc=0、`py_compile` rc=0，产物 `c9ee243b…` 一致；合并补丁 `:1318-1328` 已合并 `meta=clause_meta if robust_mode else None` 与 `_edge_prebuffer_pcm` |
| 运行概况与清理证据 | **PASS** | 开始/结束 `08:22:45Z`/`08:43:01Z`，总墙钟 `1215.81 s`，栈启动 56.91 s、TTS 重启 21.77 s，errors `[]`；profile 墙钟 OFF/FULL/SAFE = 409.99/363.79/362.29 s；`marker_before_run=false`；`all_verified_stopped=true`；18400–18409 全 free/非 connectable；leftover pidfiles/workers `[]`；marker/runtime after false；自有远程目录两项已删；`prod_app_dir_exists=true`（本审查未访问生产，按交付方记录） |
| Clean 控制 `clean_w00_weather` | **PASS** | OFF/FULL/SAFE ASR 精确；TTFA 646.2/673.2/687.4 ms；max_gap 493.0/477.9/477.0；max_underrun 0.0/130.0/125.1；total underrun 0.0/252.1/243.9；PCM audio 7150/6610/6610 ms、bytes 343200/317280/317280；clauses 3/mismatch 0；retry/tailcut 0/0/0；OFF `extra_log_counts={}` |
| 多轮同 WS（s1 4 轮 + s2 5 轮 = 9 轮） | **PASS（正文行 101 有小错，见 §4.1）** | 三档 `strict_failures=[]`、ASR final 全 1、barge 0、关键词通过（s1 t4 小明/上海/香菜；s2 t5 练习口语/检查作业）；34 clauses failed 0/speech_low 0，FULL/SAFE tail_cut 9（OFF 0），speech_mismatch 全 0.0；max_underrun mean/max OFF 491.71/1245.9、FULL 864.79/1449.1、SAFE 866.81/1450.6；max_gap mean/max OFF 991.96/1515.5、FULL 1215.47/1835.0、SAFE 1216.82/1835.4；retry/tailcut 日志 OFF 29/9、FULL/SAFE 3/9；墙钟 s1/s2 OFF 49.66/94.38、FULL 37.93/66.37、SAFE 38.02/66.31；s1 t1 OFF max_underrun 498.2/gap 1020.2 → FULL 1426.0/1606.1、SAFE 1427.6/1607.2，PCM 6580→1920 ms，与报告 §2.2 一致；**唯 manifest 中 SAFE 问题轮触发为 q12 `sil=29`（s1 t4）/`sil=24`（s2 t5），非报告行 101 所称 q30/sil=30** |
| Barge-in 7 例 × 3 profile | **PASS** | `bi_true_stop_early`：barge 1 三档，stop onset OFF 40.3/FULL 429.4（+389.1）/SAFE 41.9，new_turn_final True，follow-up exact True，TTFA 668.9/700.8/630.7；`backchannel_en_mid`：OFF 1/37.6、FULL 0（`barge_short_ignored:1`、旧回复保留）、SAFE 1/46.0；`backchannel_haode_clause1`：OFF 1、FULL 0（旧回复 545520 B 保留）、SAFE 1；`echo_loopback_m12db`：OFF barge 3/onset 100.0/trig 196.7/retry 3/tailcut 1，FULL/SAFE barge 0/旧回复保留（450720 B）/suppressed 188/190；`babble_m18dbfs`：三档 barge 1（FULL onset 434.0/trig 814.1，SAFE 49.4/429.4）；`white_m12dbfs`：OFF barge 1/旧回复 false，FULL barge 0/旧回复 true（raw 日志 `speech_ms=272.0 need_frames=28`，min28 偶然抑制），SAFE barge 1/旧回复 false/`edge_noise_guard=1, edge_noise_guard_skip_spec=1, tts_tail_cut_clause=1`，follow-up 幻觉回复、gap 1475.9/underrun 1130.0/CER 0.12；与报告 §3/§7 一致 |
| Edge 4 例 × 3 profile | **PASS** | gate_pass OFF 2/4（e02/e09 fail）、FULL 4/4、SAFE 3/4（e09 fail）；replay_strict_pass OFF 3/4、FULL 2/4、SAFE 2/4；e02 OFF False（ASR 嗯、4100 ms/196800 B、TTFA -1916.2），FULL/SAFE True no_turn（`edge_noise_guard=1`、trigger `text_no_asr`）；e09 OFF/SAFE CER 0.5、2 finals/barge 1，FULL CER 0.0、1 final/barge 0、`text_question(sil=30)`；e09 TTFA 680.2/838.7(+158.5)/781.1(+100.9)，ttfb 265.3/504.6(+239.3)/304.1(+38.8)；e15 FULL/E09 q30 ttfb +199.7 ms，TTFA 740.2/677.5/684.3；与报告一致 |
| Protocol 10 项 × 3 profile | **PASS（报告行 171 文案有歧义，见 §4.2）** | OFF 2/10、alive 2、recovery_ok 9、exceptions 1、manifest `extra_log_counts={"gw_traceback":8,"gw_error_line":8}`、日志 `gw_error_count=16`、8 traceback raw；FULL/SAFE 10/10、alive 10、recovery_ok 8、exceptions 0、extra `edge_ws_guard=5`、0 error/traceback；odd_chunks_257B TTFA FULL 535.2/SAFE 532.9；odd prefix FULL 619.6/SAFE 662.8；final control FULL 581.1/SAFE 586.0；与报告数值一致 |
| 语义重叠与诚实 caveats | **PASS** | 与 manifest `honest_tradeoffs_and_failures`/`honest_caveats`/README §4 对齐：`TTS_RETRY_NO_DUP_PREFIX` 仅 legacy 有效、`TTS_ROBUST_STREAM=1` 下冗余无害（FULL/SAFE retry 仅 3 次全 no-onset；OFF 29 次含已播后重试）；echo guard 先清 VAD 计数，min28 +389 ms 延迟/丢弃 ≤448 ms 命令；SAFE white 噪声先 barge 后 noise guard 丢弃并出现幻觉；babble 全档仍 barge；`EDGE_MAX_BUFFER_SECONDS=28`/prebuffer>0 未在短组合输入触发；`EDGE_PCM_ALIGN` 单尾字节/reset 语义；`EDGE_WS_GUARD` 默认 OFF 保留 legacy 异常；`codec_profile` presence 陷阱仍未变 |
| 正文与 manifest 一致性 | **FAIL（LOW，2 处 + 2 处措辞）** | 行 101 SAFE q30/sil=30 与 manifest 不符；行 171 OFF `gw_traceback=0（协议片段外）` 与同 manifest extra 8/8 及同行 8/8 歧义；行 13 `FULL（推荐全开）` 未限定代价；行 242 ±10–40 ms 抖动无本 run 统计支撑（单样本） |
| 单次采样/负载抖动、子集覆盖、>30 s/28 s 封顶、prebuffer>0 | **UNVERIFIED** | 每场景每档 1 次采样；未重复运行统计抖动/并发负载；未在最终组合配置全量重跑 28 边角/22 协议/36 soak/12 轮多轮；`EDGE_MAX_BUFFER_SECONDS=28` 与 `EDGE_TTS_PREBUFFER_MS>0` 未触发（报告已披露） |

---

## 3. 补丁完整性、默认门控与交互审查

### 3.1 补丁集与哈希/默认门控总表

| 补丁集 | 文件 | 哈希/行数/字节校验 | 默认 OFF | 主要依赖/问题 |
|---|---|---|---|---|
| `nx-voice-tts-single` | `w8a8_predictor.patch`（268 行/10302 B，md5 `a785ce1e…`/sha `c2bff776…`）；`codec_profile.patch`（236 行/8661 B，md5 `0d725965…`/sha `a030fd08…`）；`tts_single_all.patch`（504 行/18963 B，sha `2f927841…`） | **PASS**（MANIFEST 与实际全部匹配；行 45 顺序描述已修；报告 checksum 表已核） | `w8a8` PASS；`codec_profile` **presence-based 陷阱**（见下） | 可在 `scratch/tts_single/nx_src` 干净 `patch --dry-run`；6 个非重叠文件 |
| `nx-voice-endpoint` | `gateway_text_endpoint.patch` sha `ffced477…`；`gateway_tts_punct.patch` sha `33c26e80…` | **PASS** | PASS（`VAD_TEXT_ENDPOINT`/`TTS_PUNCT_DEDUP`） | 是 E 基线的一部分；无 MANIFEST（哈希写在报告/README） |
| `nx-robustness-edge` | `edge_gen.py` sha `5f15981d…`；`gateway_edge_robustness.patch` 178 行/7707 B sha `5ffe7368…`；`gateway_edge_followup.patch` 215 行/9100 B sha `5d01bcbd…`；README 114 行 sha `b46586…` | **PASS** | PASS（`EDGE_WS_GUARD`/`EDGE_PCM_ALIGN`/`EDGE_MAX_BUFFER_SECONDS`/`EDGE_NOISE_GUARD`/`EDGE_TTS_PREBUFFER_MS` 默认 `0`；`VAD_TEXT_QUESTION_FRAMES` 仅显式设置/opt-in） | 依赖 app_E；G/H 应用后 SHA 分别 `5d9a4018…`/`b833cc45…` 与快照一致；与 TTS-robust 分体冲突（已由组合补丁解决） |
| `nx-robustness-degraded` | `0001-gateway-echo-guard.patch`（396 行/17610 B sha `28ad4d12…`）；`0002-gateway-barge-min-frames.patch`（87 行/4429 B sha `03099b07…`）；`0003-gateway-tts-retry-no-dup-prefix.patch`（25 行/1447 B sha `89e34186…`） | **PASS**（全部匹配 README） | PASS（`BARGE_IN_ECHO_GUARD=0`、`VAD_BARGE_MIN_FRAMES=0`、`TTS_RETRY_NO_DUP_PREFIX=0`） | 必须按 `0001→0002→0003` 应用；0002 单独依赖 0001；0003 与 TTS robust 重叠（§3.2、§4.3） |
| `nx-robustness-tts` | `gateway_tts_robustness.patch` 550 行/24532 B sha `a34ab9ee…`；`nx_system_probe_speech_metrics.patch` 155 行/6589 B sha `0f996e76…` | **PASS** | PASS（`TTS_ROBUST_STREAM` 默认 `0`；spec bridge 仅 `robust_mode`） | 与 edge followup 分体冲突；0003 重叠；probe 未接 runner 门禁（§4.8） |
| `nx-combined` | `gateway_all_robustness.patch` 1393 行/62395 B sha `74494ed4…`；`nx_system_probe_speech_metrics.patch` 155 行/6589 B sha `0f996e76…`；`README.md` 140 行/14478 B sha `94c0d1f5…`；`MANIFEST.json` 280 行/10232 B sha `829ccbac…` | **PASS**（MANIFEST artifacts 与 6 source patches 全部匹配；补丁/README/MANIFEST/报告/manifest 哈希互证） | PASS（`default_OFF_gates` 全部 0/既有默认；FULL/SAFE 为显式 opt-in） | 在干净 app_E 应用 rc=0 + py_compile rc=0，产物 `ec5049d0…`/`356c9689…` 与 README/MANIFEST 一致；probe 补丁应用 rc=0 + py_compile rc=0，产物 `c9ee243b…`；唯一分体冲突已解决并记录 |

### 3.2 已确认的组合/交互问题（按严重度）

1. **HIGH（已由合并补丁解决，但分体手工叠加仍冲突）— TTS robustness 与 edge followup 文本冲突**
   - `docs/patches/nx-robustness-tts/gateway_tts_robustness.patch:476-489` 在 spec-live 循环把 `pcm_gen = self._tts_stream_clause(clause, epoch, clause_idx)` 改为带 `meta=clause_meta if robust_mode else None`。
   - `docs/patches/nx-robustness-edge/gateway_edge_followup.patch:207-215` 在同一位置后插入 `if self._edge_tts_prebuffer_ms > 0.0 and clause_idx == 0: pcm_gen = self._edge_prebuffer_pcm(pcm_gen, sr)`。
   - 在隔离 scratch 测试：`E+T+D+G+H` 或 `G+H+T+D` 均失败 1 hunk（T 补丁该 hunk 报 reject；若先 T，则 edge followup 的 `@@ -2659,6 +2805,8 @@` hunk 失败）；其余 hunk 应用、`py_compile` 仍可通过，但留下 `.rej`。**不能宣称“逐补丁叠加即可组合”**；必须使用 `nx-combined/gateway_all_robustness.patch`（其 `:1318-1328` 已正确合并两行逻辑）或人工 merge 并重新校验 SHA。本次复审已确认合并补丁在全新 app_E 副本 `patch -p1 --forward` rc=0、`py_compile` rc=0、产物 SHA 与 README/MANIFEST 一致，且 `nx-combined/MANIFEST.json` 的 `conflict_resolution` 明确记录该 hunk 与合并片段、`semantics_changed=false`。
2. **MEDIUM — degraded `0002` 单独应用依赖 `0001`**
   - `docs/patches/nx-robustness-degraded/0002-gateway-barge-min-frames.patch:19-21` 的 hunk 上下文包含 `0001` 新增的 echo guard 注释行，故单独在 app_E 上应用会失败 1/3 hunk；只有按 README 的 `0001→0002→0003` 顺序应用才干净并得到 README 公布 SHA `9a3ee5a8…`。自动化安装脚本必须严格执行顺序，不能挑补丁。
3. **MEDIUM — TTS retry-no-dup 在 degraded 0003 与 robustness 补丁中重复实现（组合实测已澄清）**
   - `docs/patches/nx-robustness-degraded/0003-gateway-tts-retry-no-dup-prefix.patch:11,20-22` 在 legacy `_tts_stream_clause` 中加入 `TTS_RETRY_NO_DUP_PREFIX=1` 的“已发射则接受 tail-cut、不再重试”逻辑。
   - `docs/patches/nx-robustness-tts/gateway_tts_robustness.patch:455-464` 在 `TTS_ROBUST_STREAM=1` 时把 `_tts_stream_clause` 分派到 `_tts_stream_clause_robust`（独立实现 no-retry-after-speech、gap cap 默认 180 ms、stall 1200 ms 等）。
   - 组合实测：FULL/SAFE 同时开启时由 robust 路径主导，多轮 retry 仅 3 次且全部为 `(no speech onset)`（未发射任何 PCM），已播后一律 tail-cut（9 个 tail-cut 标记，`speech_ms`/audio 严格一致 0.0 mismatch）；OFF legacy 出现 29 次 retry（含已播后且文本改写 `！`/`，。`/`。，。`）与 9 次 tail-cut。**不应在验收/报告中声称两个修复独立叠加收益**；README §4.1 与组合报告 §6.1 已明确“0003 在 robust 路径冗余但无害，legacy 路径仍作为保护”，建议采用此口径。
4. **MEDIUM — 各 env 旋钮的非对称代价与组合实测边界**
   - `VAD_BARGE_MIN_FRAMES=28` + 0002 `<=` finalize 守卫：抑制 3/3 短 backchannel，但丢弃播放期间 `≤~448 ms` 真实短命令（如“停”），并把 true-interrupt `stopOnset` 从 ~40 ms 提高到 429.4 ms（+389.1 ms）；组合实测 OFF 40.3/FULL 429.4/SAFE 41.9 ms。echo guard 先清 VAD 计数，故 −12 dB 回声 FULL/SAFE 均 barge=0；但 babble −18 dBFS 三档均仍 barge=1；white −12 dBFS 在 FULL 仅因 272 ms 语音帧 <28 帧被偶然抑制，SAFE 仍 barge=1 切旧回复并触发后续幻觉回复。报告 §3/§6/§7 与 README §4.2–4.3 已披露，本审查确认其数据与代码一致。
   - `EDGE_NOISE_GUARD=1` 仅在端点/finalize 与 provisional ASR 前生效，不阻止 speaking 期间 VAD barge onset；对真实清辅音/摩擦音/低电平噪声误丢风险未覆盖；组合实测 e02 修复、white 噪声回合被 drop 但旧回复已被切。
   - `EDGE_TTS_PREBUFFER_MS=500` 固定首句预缓冲：历史 edge followup 修复部分 replay strict（0/7→3/7）但 TTFA 中位 +297 ms/max +870.8 ms（报告另列平均 +319.8 ms），不修 retry 行，非安全默认；组合回归三档均显式 0，未重测 >0（已披露）。
   - `VAD_TEXT_QUESTION_FRAMES=30` 修复 e09（420 ms 问句停顿被提前切轮），但使所有问句端点延迟增加（历史 asr_final +127.7…+227.9 ms；组合 e09 ttfb +239.3 ms/TTFA +158.5 ms、e15 ttfb +199.7 ms）；SAFE 保持 12 仍 e09 `CER=0.5`。
   - `EDGE_MAX_BUFFER_SECONDS=28` 阻止 >28 s 缓存/ASR 400，但不会语义合并超长语音；组合所有 WAV ≤3.58 s（多轮最长 8 s），`edge_max_buffer=0` 未触发（已披露）。
5. **LOW/MEDIUM — `codec_profile` 环境变量“存在即启用”**
   - `codec_profile.patch` 用 `std::env::var_os("APXINF_QWEN3TTS_CODEC_PROFILE").is_some()` 判定，因此设置 `APXINF_QWEN3TTS_CODEC_PROFILE=0` 仍会启用非精确 codec profile（只有未设置才 OFF），且绕过捕获图、时延口径失效。README/MANIFEST/报告已明确披露；作为非默认实验补丁可接受，但必须防止部署脚本注入空值/`0`。

---

## 4. 报告/JSON/补丁具体不一致与缺陷（含文件行号）

> 下列为本次审查实际发现的偏差；已标注 [RESOLVED] 的为交付方后续修复且本次复审已验证；其余建议修正后再做最终验收。

1. **[LOW，未修] 组合报告行 101 SAFE q30/sil=30 归因错误**
   - 位置：`docs/REPORT-2026-1218-NX-combined-regression.md:101`。
   - 现象：写“FULL/SAFE 在 s1 t4 的 `text_question(sil=30)` 与 s2 t5 的 `text_question(sil=30)` 均按 q30 正常收尾”。原始 `docs/assets/combined_regression_manifest.json` `results.multiturn`：FULL `gw_turn_end_triggers` s1=`[..., text_question(sil=30)]`、s2=`[..., text_question(sil=30)]`；**SAFE 为 s1=`[..., text_question(sil=29)]`、s2=`[..., text_question(sil=24)]`**，与 SAFE `VAD_TEXT_QUESTION_FRAMES=12` 一致（报告行 186 已正确写 SAFE 保持 12）。三档 `strict_failures=[]` 仍成立。应改为“FULL 按 q30 收尾；SAFE 保持 q12 亦正常收尾（sil=29/24）；三档 strict_failures=[]”。
2. **[LOW，未修] 组合报告行 171 OFF 协议表 `gw_traceback=0` 文案与 manifest/同行自相矛盾**
   - 位置：`docs/REPORT-2026-1218-NX-combined-regression.md:171`。
   - 现象：OFF 行“extra 日志”列写 `` `gw_traceback=0`（协议片段外） ``，但同 manifest `results.protocol.OFF.extra_log_counts = {"gw_traceback": 8, "gw_error_line": 8}`，且同行“gateway traceback / ERROR 行”为 8/8；原始 `/tmp/nx_combined_work/results_off/results/logs` 确认 8 次 traceback。建议改为“协议片段外额外计数 0；协议片段内 gateway traceback=8/ERROR=8”，消除歧义。
3. **[LOW，未修] 组合报告措辞需限定（推荐/抖动）**
   - 位置：`docs/REPORT-2026-1218-NX-combined-regression.md:13` 与 `:242`。
   - 现象：`:13` 列头 `FULL（推荐全开）` 未限定代价；FULL 实际有 +389.1 ms 打断延迟、丢弃 ≤448 ms 命令/短附和、q30 端点/首音延迟 +160–240 ms、TTS robust underrun/max_gap 回退，§7 虽已披露，但列头“推荐”容易被误读为无条件生产推荐，建议改“FULL（功能最全，有代价）”。`:242` 写“NX 负载/抖动约 ±10–40 ms”，但本次是每场景每档 1 次采样，无重复统计支撑该抖动界；建议改为“单次采样，未测重复抖动/并发负载”。
4. **[RESOLVED in combined / 分体手工叠加风险仍在] 分体补丁组合冲突**
   - 位置：`docs/patches/nx-robustness-tts/gateway_tts_robustness.patch:476-489` vs `docs/patches/nx-robustness-edge/gateway_edge_followup.patch:207-215`；合并解决见 `docs/patches/nx-combined/gateway_all_robustness.patch:1318-1328`、`docs/patches/nx-combined/README.md:29-55`、`MANIFEST.json` `conflict_resolution`。
   - 复核：合并补丁在全新 app_E 副本应用 rc=0、`py_compile` rc=0、产物哈希 `ec5049d0…`/`356c9689…` 与 README/MANIFEST 一致；`MANIFEST.json` 记录 6 个源补丁顺序、1 hunk reject 及解决方式。**交付已解决，但文档必须禁止逐补丁手工叠加。**
5. **[RESOLVED] `degraded_manifest.json` 聚合与正文口径不一致 / 元数据陈旧**
   - 位置：`docs/assets/degraded_manifest.json`（更新后 sha256 `4faad168…`，590880 B/19815 行）；报告行 82/96。
   - 修复复核：新增 `updated_utc=2026-12-18T08:27:36Z`、`generated_utc_note`、`provenance`（`matrix_generated_utc=04:08:12Z`、run window `05:03:26–07:58:49Z`、`nx_final_verification_utc=08:06:35Z`）；`main_run.aggregates.E.turn.total_underrun_ms` 明确 `p50=107.6` 为 runner 上中位（`p50_upper_median=107.6`、`p50_lower_median=69.5`、`median_standard=88.55`）并加 `metric_definitions`；roundtrip 改为 valid-only `roundtrip_valid_n=96/mean=0.00614/max=0.1333/error_count=2`，raw runner `0.0264/1.0` 保留在 `roundtrip_raw_runner` 并注明 2×HTTP400 误差行；报告行 82/96 已同步标注。PASS。
6. **[RESOLVED] edge 报告重复标题**
   - 位置：`docs/REPORT-2026-1218-NX-edge-protocol-soak.md:397`（原 `:397` 与 `:399` 重复）。
   - 修复复核：现仅行 397 一处 `### 8.1 明确的失败门禁`。PASS。
7. **[RESOLVED] TTS single MANIFEST 描述顺序与 patch 字节顺序不一致 / 报告校验和**
   - 位置：`docs/patches/nx-voice-tts-single/MANIFEST.json:45`；报告 §7.1 校验和表（约行 288–289）。
   - 修复复核：行 45 现为 `"codec_profile.patch + w8a8_predictor.patch (actual byte order; 6 non-overlapping files)"`；报告校验和表所列 README `7492e68e…`、MANIFEST `cbfe9c74…`、报告 `4c0460c6…` 与实际文件哈希一致。PASS。
8. **[DISCLOSED / 需注意] edge_A 原始脚本与修正门禁差异**
   - 原始 `edge_A.json` `n_gate_pass=22/28`，报告/manifest 修正为 `21/28`；`docs/REPORT-2026-1218-NX-edge-protocol-soak.md` §8.1 明确说明修正口径与原始差异。不是隐瞒，但下游若直接消费原始 JSON 会得到 22，应只使用修正 manifest。
9. **[DISCLOSED / 集成缺口] 新 probe strict 检查未接入 runner 顶层门禁，legacy OFF 仍盲区**
   - `docs/REPORT-2026-1218-NX-tts-robustness-fix.md:17,28,53,61` 明确：job4b 中 spec-live 路径 `clause_speech_mismatch_ms=None`（元数据盲区），job5 修复后 spec-live 12/12 `0.0`；但 runner 的 `rc=1` 仍由既有 replay gate 决定，且未将新 probe strict checks 接线为顶层门禁，legacy OFF 路径盲区仍在。需要门禁接线与正反测试证明（坏的应 fail，修好的应 pass）。
10. **[DISCLOSED] 失败与残余风险总体披露诚实**
    - multiturn `overall_pass=false` 与 s1 上下文 6/12、s2 E t14 `CER=0.5`；edge e02/e09/replay strict/21.5min soak；degraded 主 run 多项门禁失败、修正 F4 短命令/延迟 trade-off；TTS robust 实时 underrun 变差、W8A8 负 SNR；组合 FULL/SAFE 权衡与失败（含 SAFE white 幻觉、babble 全档 barge、TTS robust underrun 回退）均如实披露；未宣称 SOTA/整体 PASS。此项不是缺陷。
11. **[COSMETIC] degraded 报告 echo WAV 路径简写**
    - 报告正文出现 `E_echo_loopback_m12db_falsebarge_ep1/3/5/7.wav` 这类简写；实际 39 个 WAV 文件均存在且 manifest 哈希全匹配，非缺失资产。

---

## 5. 残余风险优先级清单

### P0 — 生产验收前必须关闭或由产品书面接受

1. **默认 OFF 与推荐生产配置未定稿**：全部修复默认 OFF（`TTS_ROBUST_STREAM`、`BARGE_IN_ECHO_GUARD`、`VAD_BARGE_MIN_FRAMES`、`TTS_RETRY_NO_DUP_PREFIX`、`EDGE_WS_GUARD`、`EDGE_PCM_ALIGN`、`EDGE_NOISE_GUARD`、`EDGE_TTS_PREBUFFER_MS`、`EDGE_MAX_BUFFER_SECONDS`、`VAD_TEXT_QUESTION_FRAMES`、`APXINF_QWEN3TTS_W8A8_PRED`、`APXINF_QWEN3TTS_CODEC_PROFILE`）。组合回归给出 OFF/FULL/SAFE 对照，但 FULL 与 SAFE 各有明确未修项/代价：FULL +389.1 ms 打断延迟、丢弃 ≤448 ms 短命令/短附和、q30 端点延迟、TTS robust underrun 回退；SAFE 短附和/e09 未修、white 噪声切旧回复并引发幻觉、babble 全档 barge；OFF 保留基线缺陷。必须由产品显式选定 opt-in 配置并书面接受代价，或调整门控后重跑。
2. **门禁完整性/接线**：新 probe strict 检查未接入 runner 顶层门禁；legacy OFF 路径盲区；replay strict gate 仍失败（base E 51/97、46/97 strict；soak 14/36；prebuffer 3/7；TTS robustness 修复后仍 fail；组合 edge replay strict OFF 3/4→FULL/SAFE 2/4）。不能用“新指标全 0”或替换口径替代统一门禁通过。
3. **真实声学与音频质量缺失**：所有噪声/回声/降级为软件仿真；无物理麦克风/扬声器/房间混响/非线性回声/AEC；无 MOS/UTMOS/DNSMOS/PESQ；ASR readback 不是听感。若产品面向真实设备/用户听感，必须补做或正式豁免。
4. **W8A8 / codec_profile 非精确风险**：W8A8 负 SNR（−1.879/−2.629 dB）、corr 0.090/0.033、帧数/时长漂移；非精确 codec 无听感验证且 `codec_profile` 为 presence 开关（设 `=0` 仍启用）。仅可保持实验默认 OFF，不得进生产。
5. **组合回归单次采样/子集覆盖/未触发门控**：组合回归仅 1 次运行（每场景每档 1 次采样，无重复抖动/并发负载统计），覆盖 clean 1 + 多轮 9 + barge 7 + edge 4 + protocol 10；`EDGE_MAX_BUFFER_SECONDS=28`、`EDGE_TTS_PREBUFFER_MS>0`、>30 s 长语音未触发；未在最终配置全量重跑 28 边角/22 协议/36 soak/12 轮多轮。生产验收前需重复运行/全量门控重跑。

### P1 — 高优先产品风险

6. **TTS robust 模式实时到达欠载/max_gap 回退**：job4b s1 F `underrun p90 659.1→1295.9 ms/max 1103.6→1892.5 ms`；组合回归 clean `0→130/125.1 ms`，多轮均值 `491.71→864.79/866.81 ms`、最大 `1245.9→1449.1/1450.6 ms`，s1 t1 `498.2→1426.0/1427.6 ms`（gap `1020.2→1606.1/1607.2 ms`），e15 replay gaps `0→2`，edge replay strict `3/4→2/4`。根因是 robust 去掉 legacy 静音 padding、音频更短更紧（s1 t1 6580→1920 ms）；内部 gap/子句元数据达标不等于实时流畅 OK，需要播放器缓冲/预取或 TTS 节奏优化兜底。
7. **模型上下文遵循与长会话窗口**：s1 12 轮仅 6 pass/partial；`_trim_history` 20 messages/1500 chars 在 >20 轮时可能截断早期事实；本轮仅 9/12 轮，未测试 >20 轮与裁剪窗口。
8. **>30 s 输出与读回链路**：e11 两次 35.81 s 输出 HTTP 400；分块读回 raw CER 0.7943 受公式口述/源文本 U+FFFD 影响，非完整正常读回。`EDGE_MAX_BUFFER_SECONDS=28` 只封顶不语义合并；>30 s 单句/多句长输出需产品级 ASR/流式读回方案。
9. **barge-in 阈值权衡未产品化**：`VAD_BARGE_MIN_FRAMES=28` 以丢弃 `≤~448 ms` 真实短命令（如“停”、415 ms“好啊”）换取抑制 backchannel，并增加 ~390 ms 停止延迟；babble −18 dBFS 三档仍打断；white −12 dBFS FULL 仅偶然抑制、SAFE 切旧回复并出现幻觉 follow-up；固定阈值不能替代语义判别/AEC。
10. **`EDGE_NOISE_GUARD`/`EDGE_TTS_PREBUFFER_MS`/`VAD_TEXT_QUESTION_FRAMES`/`EDGE_MAX_BUFFER_SECONDS` 均非默认且样本有限**：分别存在误丢清辅音/噪声、+0.3–0.87 s TTFA、全量问句端点延迟 +128–228 ms、>28 s 语音不语义合并等风险；组合回归未重测 prebuffer>0/28 s 封顶，需要按产品场景逐一评估。
11. **长稳/内存泄漏证据不足**：soak 仅 21.5 min（36 轮），组合回归仅 20m19s 单次；单点 RSS/fd 趋势不能证明数小时无泄漏；multiturn s1 swap 增长 913152 kB 触发 hard failure。长稳目标需数小时级 soak。
12. **协议/边角覆盖未在最终组合配置全量重跑**：历史 protocol 22 项 post G 仅 15/22 pass（7 项非 pass；裸 pre 11/22、4 exceptions）；edge G 仅抽查 8 条，H 各阶段为子集；组合回归 protocol 10 项（OFF 2/10、FULL/SAFE 10/10）、edge 4 例（OFF 2/4、FULL 4/4、SAFE 3/4）。未在最终组合配置全量重跑 28 边角/22 协议/36 soak，不等同组合全量通过。

### P2 — 中低优先/可接受残余

13. TTS 单模型基线 RTF 0.639–0.665、距 harness 理论下界仍有约 24% 空间；codec/talker/predictor 需更深优化，本轮非 SOTA；实验批次部分取消（锁竞争），n=1 筛选缺配对统计。
14. ASR readback 的工具误差（同音/漏字/标点差异）与 `U+FFFD` 源文本会污染 CER；需人工听感/MOS 补充。
15. 文档/清单小修：组合报告行 101/171/13/242 四处正文/措辞修正；其余 degraded manifest、edge 重复标题、MANIFEST 顺序描述已修复；报告简写路径为 cosmetic。
16. 长时/多语言/更多噪声与混响类型、更多并发会话、更多模型（Talker/LLM）鲁棒性仅覆盖单模型/Qwen3-TTS 场景。

---

## 6. 测试覆盖完整性对照用户需求

| 用户要求场景 | 当前覆盖 | 判定（Must-have vs Nice-to-have） |
|---|---|---|
| **多轮同 WS 对话** | 原始 2 场景 × 4 变体、每 cell 14 轮（2 warmup+12 measured）、`connections_used=1`、`same_connection_verified=true`、无 errors；组合回归 s1 4 轮 + s2 5 轮同 WS，三档 `strict_failures=[]`、关键词通过、34 子句元数据 0 失败/0 mismatch | **已覆盖短/中轮次同 WS（Must-have 基本满足）**。但 >20 轮/`_trim_history` 1500 字符裁剪未测；若产品存在长会话，长窗口端到端为 **Must-have**；否则 Nice-to-have |
| **降级噪声/回声/麦克风条件** | 软件构造 white/pink/babble、线性 loopback 回声 −12/−20 dB、静音 gap、增益；echo guard/backchannel 实验；组合回归 7 个 barge/回声/噪声/短附和使用例；无真实混响/非线性回声/双讲 AEC | **软件鲁棒性筛选已覆盖；物理麦克风/扬声器与真实声学 Must-have（若声称真实环境可用）**；更多噪声类型/信噪比扫点为 Nice-to-have |
| **True barge-in** | 6 个 true_interrupt+3 backchannel+echo/babble/white 场景；组合回归 FULL/SAFE/OFF 对比（FULL min28 +389 ms、SAFE 短附和误切、babble 全档仍 barge、white SAFE 幻觉）；client JSON 2.5 ms | **软件模拟 true barge-in 已覆盖；真实双讲/回声/AEC 环境下 Must-have（若面向真实语音交互）**；语义 barge-in（短命令区分）Nice-to-have |
| **边角输入** | 28 条 edge 输入（A/E 全量；G 抽查 8）；e02/e09 通过 opt-in 修复，e11 >30 s、e14 open trailing 等有记录；组合回归 4 例（e01/e02/e09/e15）三档 | **Must-have 主矩阵已覆盖；最终组合配置上 28 条全量重跑为 Must-have（当前仅 4 例）**；更大多语言/边界组合 Nice-to-have |
| **协议/会话** | 历史 22 项协议测试 pre/post G；超大 17 MiB 帧 close 1009；WAV/重连/异常统计；组合回归 10 项 ×3（OFF 2/10 + 8 traceback；FULL/SAFE 10/10、0 traceback、同连接存活） | **基础 Must-have 已覆盖（组合 10 项通过）；残余 7 项历史协议失败需逐项定位或书面豁免（Must-have before claiming protocol health）**；更深故障注入 Nice-to-have |
| **Soak / 长稳** | 历史 36 轮/21.5 min；组合回归单次 20m19s；RSS/fd/threads 趋势；无崩溃/泄漏趋势，但有预热增长且时长有限 | **短稳烟测满足；若验收含长期稳定运行，数小时 soak 为 Must-have** |
| **音频质量** | 离线 ASR readback CER/exact、PCM diff（SNR/corr/max_abs）、gap/underrun/削波/静音比；组合回归 probe 子句 `speech_ms`/audio mismatch 全 0.0、clauses_failed=0；无 MOS/UTMOS/DNSMOS/PESQ | **客观代理指标已覆盖（Must-have 最低限）**；真实听感/标准音频质量门禁为 **Must-have before claiming quality/SOTA**（报告已诚实回避 SOTA）；组合仍暴露 TTS robust underrun 回退 |
| **TTS 单模型优化** | 基线 RTF/阶段拆解、harness 下界、codec 窗口/桶探索、W8A8 predictor；均为隔离/默认 OFF；非精确质量风险明确 | **探索性覆盖（Nice-to-have / 研究性）**；若产品需求为“TTS 单模型性能提升并上线”，则 exact 配对 A/B、听感/MOS 与生产配置为 **Must-have**，当前未达 |
| **默认 OFF 与集成** | 各子补丁默认 OFF；`nx-combined` 合并补丁+README+MANIFEST+组合回归报告/manifest 已交付并审计通过（两处正文小错待修）；组合回归 OFF/FULL/SAFE 三档 20m19s | **组合回归与清单交付已满足（PASS）**；但生产 opt-in 配置选择及全量门禁重跑为 **Must-have before production rollout**（当前未定稿） |
| **>30s 输出 / 长句** | e11 35.81 s ×2 HTTP400 + 分块读回 caveat；`EDGE_MAX_BUFFER_SECONDS=28` 仅封顶未语义合并、组合未触发；未提供产品级分块输出/读回方案 | 若产品单句/回复可 >30 s，**Must-have**；若产品限制 ≤30 s，可 Nice-to-have |
| **默认/推荐参数取舍** | 各旋钮效应/代价分散在分报告与组合回归 §6/§7；FULL 与 SAFE 均有明确代价/未修项 | **Must-have before production rollout**：产品选定配置并接受权衡/补跑全门禁 |

---

## 7. 建议的最终验收措辞（可直接用于总结）

> **独立审查结论（2026-12-18，含组合回归复审）：**
>
> 1. **接受范围**：接受本批 `2026-12-18` NX 隔离实验报告、原始 JSON/manifest、WAV 索引、五份专项报告及组合回归报告/清单，以及 `nx-combined` 合并补丁、`nx-voice-tts-single`/`nx-robustness-*` 补丁作为**可追溯的工程实验/回归证据**和**默认 OFF 的候选补丁归档**。五份专项报告与组合回归的核心计数与原始数据基本一致（组合报告仅两处 LOW 正文不一致见下），补丁哈希/应用/`py_compile`、manifest 哈希、清理证据、语义重叠披露与文档修复均已复核；对失败门禁、`overall_pass=false`、默认 OFF、无 MOS/物理声学、>30 s 输出限制、模型上下文 6/12、TTS robust 到达欠载回退、W8A8 非精确及组合 FULL/SAFE 权衡/未修项（FULL +389 ms 打断延迟与短命令丢弃、SAFE 短附和/e09/white 幻觉、babble 全档仍打断）的披露总体诚实，未发现 SOTA 或“整体 PASS”虚假宣称；既有 2026-12-17 基线报告未被覆盖。
> 2. **不接受范围**：**不接受**为生产就绪、SOTA 或全部门禁通过。所有修复默认 OFF，尚未固定并全量重跑一个生产 opt-in 配置；FULL/SAFE 均有明确未修项/代价（见上），OFF 保留基线缺陷。分体补丁中 `gateway_tts_robustness.patch` 与 `gateway_edge_followup.patch` 手工叠加仍有 1 hunk 文本冲突（必须使用 `nx-combined/gateway_all_robustness.patch` 或有序 merge）；新 probe strict 未接入 runner 顶层门禁，replay strict 仍失败；物理声学/MOS、>30 s 输出、>20 轮长会话、数小时 soak、组合重复采样/全量子集重跑均未验证。此外，组合报告行 101（SAFE 被误写为 q30/sil=30，实际 SAFE 为 q12 sil=29/24；应改为 FULL q30、SAFE q12 正常收尾）与行 171（OFF `gw_traceback=0` 与 manifest/同行 8/8 歧义）、行 13 `推荐全开` 措辞及行 242 单样本抖动表述应修正后再对外流转。
> 3. **生产启用前置条件（按优先级）**：
>    - 修正组合报告上述两处正文不一致与两处措辞，确保报告与 manifest 单一数据源一致；
>    - 将新 probe strict 检查接入 runner 顶层门禁（覆盖 robust 与 legacy OFF 路径）并重跑全套，保留 replay strict 失败事实；
>    - 明确并经产品签字的生产 opt-in 配置集及权衡（特别在 FULL/SAFE 之外解决或接受：`VAD_BARGE_MIN_FRAMES=28` 的短命令丢弃/延迟与 babble 仍 barge、`VAD_TEXT_QUESTION_FRAMES=30` 的问句端点延迟、`EDGE_TTS_PREBUFFER_MS=500` 的 TTFA 代价、`EDGE_NOISE_GUARD` 误丢/white 噪声切旧回复风险、`TTS_ROBUST_STREAM=1` 下到达欠载/max_gap 回退、`EDGE_MAX_BUFFER_SECONDS=28` 仅封顶不语义合并）；
>    - 对 >30 s 输出、>20 轮历史窗口、模型上下文 6/12、replay strict 门禁及 `TTS_ROBUST_STREAM` 到达欠载给出修复或书面风险豁免，并在最终组合配置上全量重跑 28 边角/22 协议/12 轮多轮/长稳；
>    - 若目标为真实设备/听感可用，补齐物理麦克风/扬声器声学与 MOS/UTMOS/DNSMOS/PESQ 门禁及数小时级 soak，并做组合回归重复采样/负载抖动验证；
>    - `codec_profile`/W8A8 保持默认 OFF 且不得在部署脚本中注入空值/`0`；部署必须使用 `nx-combined/gateway_all_robustness.patch`（不要逐补丁手工叠加），或提供自动化有序合并与哈希校验。

---

## 8. 关键复核哈希与路径速查

- TTS single patches：
  - `w8a8_predictor.patch` md5 `a785ce1e9e1a39477aae38964365a37c` sha256 `c2bff776...bda0f5`（268 行/10302 B）
  - `codec_profile.patch` md5 `0d7259657754b304092d6946af1b2023` sha256 `a030fd08...c1855`（236 行/8661 B）
  - `tts_single_all.patch` sha256 `2f927841...7583ad`（504 行/18963 B）
  - 文档修复后：`docs/patches/nx-voice-tts-single/MANIFEST.json` sha256 `cbfe9c745001a17ffdcf484bbb48b71aaebd3f07d51c7536e6d9cc01e50adabe`（104 行/5400 B，行 45 已修正）；`README.md` sha256 `7492e68ead9e07faa7e0dbf1ebd75a0b65b1d850454f5c251cba24fb31f2bcf4`（70 行/4473 B）；`docs/REPORT-2026-1218-NX-tts-single-model.md` sha256 `4c0460c64943fbffd869041a22849fcdada5ebf42b57fbbdc909a28e5f214bf5`（315 行/54933 B；§7.1 校验和表已核）
- TTS robustness patches：
  - `gateway_tts_robustness.patch` sha256 `a34ab9ee7be2fcb97fd76273cb7264f9e461f09de0243f0bb5d847adcf79c8f9`（550 行/24532 B）
  - `nx_system_probe_speech_metrics.patch` sha256 `0f996e7691a6b4ce79f461138a5e707f95b5989dc05c39cc6a2f65405a6b9896`（155 行/6589 B）
- Edge patches/scripts/report：
  - `edge_gen.py` sha256 `5f15981d...c86bb8`
  - `gateway_edge_robustness.patch` sha256 `5ffe7368...a5a6`（178 行/7707 B）
  - `gateway_edge_followup.patch` sha256 `5d01bcbd...35970`（215 行/9100 B）
  - `README.md` sha256 `b46586...`（114 行）
  - `docs/REPORT-2026-1218-NX-edge-protocol-soak.md` sha256 `b78f1ec72c9f50695c648639f45ae5c2acabbf02370abb2f8dfe0de481a8d82e`（595 行/78127 B；重复 8.1 已修）
- Degraded patches/manifest：
  - `0001` sha256 `28ad4d129c3a7bfe9d2784d07294e798aa601af3b6c8e398bc44f4e4a3ac62e2`（396 行/17610 B）
  - `0002` sha256 `03099b0757d215cb41e637dcaa21300544cead00392d023a6a4bf16c4ca827e5`（87 行/4429 B）
  - `0003` sha256 `89e3418608bf407f3d1b8ad5923651e394221c236628635334ccffb28e34586d`（25 行/1447 B）
  - 顺序应用后 `session_orchestrator.py` sha256 `9a3ee5a8af7ef85ec72ea8f6982073b1b671cc2c9880305e646d46db9023929b`
  - `docs/assets/degraded_manifest.json` 更新后 sha256 `4faad1680502a8e30884a1ecd846336c7a7a2fcb60224c171af86d9b36d02daa`（19815 行/590880 B；`updated_utc=2026-12-18T08:27:36Z`，p50/roundtrip 口径已修）
  - `docs/REPORT-2026-1218-NX-degraded-audio-bargein.md` sha256 `ed6051b659bffbad627c8835bf1694a0558a86a7e287ab30a05ccf302f4a3807`（354 行/48019 B；行 82/96 已同步）
- Combined deliverables（复审全部复核）：
  - `docs/patches/nx-combined/gateway_all_robustness.patch` sha256 `74494ed4cb2d210ca426a96dbbf46b30a60a81429178dd407e032d38e8851eb3`（1393 行/62395 B）
  - `docs/patches/nx-combined/nx_system_probe_speech_metrics.patch` sha256 `0f996e7691a6b4ce79f461138a5e707f95b5989dc05c39cc6a2f65405a6b9896`（155 行/6589 B）
  - `docs/patches/nx-combined/README.md` sha256 `94c0d1f5921afa8936c347e796b9f4effaccf3ff2332831dc85bb3c664aa6417`（140 行/14478 B）
  - `docs/patches/nx-combined/MANIFEST.json` sha256 `829ccbac9290b5fb946b76994c7f610be60c07a308b0246f038608b55845ca96`（280 行/10232 B）
  - `docs/REPORT-2026-1218-NX-combined-regression.md` sha256 `689524f51011335e57fc98668bba591196261cc114333992fc4732c642d1ddbe`（242 行/30208 B）
  - `docs/assets/combined_regression_manifest.json` sha256 `fd2db3bb9ec2ef413fed4bf77c47239058d313b5bd51ee6d5443b3cbbeb5f2a5`（9871 行/278121 B）
  - 合并后 app SHA：`gateway/app.py ec5049d06bf24c26ca2df5d0223eb8ab8f9c7354a151ba4f56d5d1464b259e32`、`gateway/session_orchestrator.py 356c96891db7e6dc22dbf0c1b9014233b8f4858cbd96de4632e1da71d5a37a62`；`clause_splitter.py`/`turn_detector.py` 未改。
  - Probe base SHA `930df6c6338bd7296e9680079d2d008e5ab613e572c3bcb491197f24a506b20f` → patched `c9ee243b3e16b4bb42e5b7e0db5e9a57dfedda95449094f506dad7bc5782f075`。
- 本地隔离试应用目录（仅本审查 scratch，不修改交付物）：
  - `/Users/wwxq/.gemini/antigravity/brain/429bd18e-c0a0-4aac-bae9-ba58415fe0c0/scratch/audit_apply*`、`audit_combined`、`probe_apply`

*（本报告由独立审查子代理生成，未修改任何其他代理的交付物；组合回归交付后已完成复审并更新为最终结论。）*
