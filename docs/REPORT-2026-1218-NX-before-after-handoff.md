# 优化前后对照与接手说明（NX 语音管线，2026-12-18）

> 目的：给接手 AI 一份不含含糊表述的现状快照。先看结论：**“优化前”是 12-15 17:05 的 `nx_pre_deploy_baseline`；12-15 17:18 另有一版上一轮部署优化；本次 12-17~18 的优化结果（app_E + 鲁棒性合并补丁）只存在于 NX 隔离快照和本地补丁归档中，没有覆盖生产目录 `/home/wwxq/apxopt/nx_stack/app`。**
>
> 口径：NX 无物理麦克风/扬声器，噪声/回声/插话等均为确定性帧注入或 WAV 仿真；以下数字均来自既有报告与 manifest，旧报告正文和历史运行未修改。

## 1. 三个时间点不要混为一谈

| 阶段 | 时间/标签 | 客户端首音 p50 | 服务端 TTFA p50 | 整轮结束 p50 | 说明 |
|---|---|---:|---:|---:|---|
| **优化前基线** | 12-15 17:05 `nx_pre_deploy_baseline` | **1021.1 ms** | **887.5 ms** | **12830.5 ms（12.83 s）** | 6 轮 warm，同一 1.04 s「今天天气怎么样？」wav；ASR/LLM 文本 6/6 一致、3 clauses、error=0（上一轮报告数据） |
| 12-15 上一轮部署优化 | 12-15 17:18 `nx_post_deploy_opt` | 604.0 ms | 471.9 ms | 9661.5 ms | 上一轮 12-15 会话的模型/部署优化结果（非本次 12-17~18 工作）；上一轮报告记录 GitHub `Casten-Wang/apxinf-voice` main @ `4e141e8` |
| **本次当前验证候选** | 12-17~18 隔离 NX `app_E` + 合并鲁棒补丁；**未部署生产** | 单问天气 `ab3` warm n=3 p50 **351.9 ms**；当前全量 25 wav p50 **674.6 ms**（均值 757.2） | 单问天气网关 `ab3` p50 **218.5 ms**；当前 clean_w00 单样本 OFF **646.2 ms**（FULL 673.2 / SAFE 687.4） | 无同口径同回复的 `t_final_rel` 重测；`ab3` 天气音频 9760 ms / 播放结束 10115.3 ms | **不是旧脚本同口径复测**：统计口径、回复文本、测试集均不同；当前状态不能宣称 production-ready / SOTA / 整体门禁 PASS |

**关键提醒**：1021.1 → 604.0 ms 是上一轮 12-15 的成果；本次 12-17~18 的增量主要是**编排鲁棒性、分句/端点/打断/协议修复与全面缺陷暴露**，不是再把单问天气从 604 ms 压到 351.9 ms 的同口径严格对照。`351.9 ms`（ab3）与 `ab6/suite2` 的 `client_ttfa` 口径也不同（后者含 `TTS_TRIM_LEAD=1` 等），不要直接相减报百分比。

**为什么单问天气 351.9 / 全量 p50 674.6（以及 combined clean_w00 646.2）不能直接相减（2026-12-18 补充）**：
- `client_ttfa_ms` 定义是“WAV 播完（t_last_speech）→ 首个 PCM”，包含端点等待 + 端点后首块生成。suite2 E 全 25 条里只有 8 条走 `text_question(sil=12..26)`（TTFA p50 590.6 / min 392.2 / 短问 weather 417.8 ms，`ttfb_text` p50 281.0 ms）；17 条走 `explicit_eos`（TTFA p50 758.5 ms，`ttfb_text` p50 523.7 ms ≈ 探针固定 500 ms 尾静音 + ~24 ms final；因投机轮已提前算完，网关 `ttfa_ms` p50 仅 233.1 ms，n01 甚至 1.3 ms）。全 25 p50 674.6 落在 explicit_eos 组，是测试 mix + 端点策略，不是模型变慢；问题字数本身无直接关系，但音频时长会拉长 ASR（`w_30s` ASR 1893.9 ms → TTFA 2257.9 ms）。
- 同一句 weather 在不同批次也不同：`ab3` 351.9（`vad_hangover` sil=12，旧配置无 text endpoint）→ suite2 `w00` 417.8（`text_question(sil=14)`，warm `tts_first=144.0`）→ combined `clean_w00` 646.2（`sil=18`，`ttfb_text=231.6`，网关 `ttfa=414.2`，其中 `tts_first=304.8`，OFF/FULL/SAFE 同为 ~305 ms，属首轮 TTS 首块冷启动/调度抖动或内部重试量级，而非输入变长）。
- 无显式 EOS 复验 `suite2_ep`：neutral/request 设计阈值 48 帧 (768 ms)、open 80 帧 (1280 ms)，E p50 788.0 ms；所以多场景里陈述/请求“看起来更慢”主要是为保证不误切而等的端点时间。验收/对比应固定 trigger/端点协议并按类别报，不要拿 351.9 vs 674.6 算回归。

## 2. 优化前（12-15 17:05 基线）

### 2.1 版本/代码路径（NX）

- **用户指定备份快照**：`/home/wwxq/.nx16g/backup_sota_20261215/`
  - 这是**回滚快照**，不是完整 git 仓库；包含关键 gateway/worker、三类模型二进制、启动脚本、日志和部分 Rust 源码；`MANIFEST.md5` 记录 MD5。
  - `gateway/session_orchestrator.py`：31,352 B，SHA256 `39ebe726d4bb2638361cc5e6dc3bdaf2ba556413e54dd6b0acea1eb1992e7769`
  - `workers/qwen3_tts_server.py`：5,518 B，SHA256 `5bb930218396682dff7ae07c87aa5181f919891727d6c7c80cd1413f02e10b9d`
  - `llm-server/apxinf-llm-server`：39,308,416 B，SHA256 `cb1c745b3ddd596a4a641391999e2b6ea9e20b7eb9e5f4d30c6792d9ae21c016`
  - `asr06cb/apxinf_py.so`：37,938,024 B，SHA256 `7b0430740266ea9ddde12be46c67f8711475328876b938056bf6192694f3e996`
  - `tts_nodev_shift/apxinf_py.so`：38,084,592 B，SHA256 `1c26197a29ae67953ef973c12334ae331ee2783286baa3a09a35b07f3826e952`
  - `scripts/start_qwen3_stack.sh`、`restart_{asr,llm,tts}.sh`、`logs/*`、`src/` 关键源码摘录、`MANIFEST.md5`
- **原始完整 app 源目录（当前仍是生产代码镜像）**：`/home/wwxq/Projects/users/wangchaofan/apxinf-voice`；只读生产镜像：`/home/wwxq/apxopt/nx_stack/app`
  - 二者 `gateway/{app.py,session_orchestrator.py,clause_splitter.py,turn_detector.py}`、`workers/{asr_worker.py,qwen3_tts_server.py,tts_worker.py}` 文件哈希一致（`session_orchestrator.py` SHA256 `c2fd6037…`，`qwen3_tts_server.py` `e3055a17…`，`asr_worker.py` `da9d3fb3…`）；**当前生产 app 仍是 12-15 部署版，没有本次 app_E/鲁棒补丁**。
- 12-15 基线原始 E2E 明细（`e2e_baseline_nx.{txt,json}`）来自上一轮会话本机 `/tmp/nx_results/`；当前 NX 上未找到该原始文件，只有上述备份目录和日志。接手若需审计 1021.1/887.5/12.83 的逐轮原始 JSON，需向上一轮会话/产物索取。

### 2.2 基线模型与配置

- ASR：Qwen3-ASR-0.6B（`ASR_ENGINE=qwen3_asr`，`APXINF_ASR_MODEL_DIR=/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf`；tokenizer `/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-hf`），旧库 `asr06cb/apxinf_py.so`
- LLM：MiniCPM5-2B-int8（`--precision w8a8`，模型 `/home/wwxq/models/MiniCPM5-2B-int8`），旧二进制 `backup_sota_20261215/llm-server/apxinf-llm-server`
- TTS：Qwen3-TTS-12Hz-1.7B-int8（模型 `/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8`，voicepack `/home/wwxq/.nx16g/vp_17`），旧库 `tts_nodev_shift/apxinf_py.so`，旧 `STREAM_FRAMES=1`
- 网关：旧 `session_orchestrator.py`，默认固定 VAD hangover（12 帧），无投机轮、无文本感知端点分级、无细分句暂停 LLM、无鲁棒性门控；`LLM_STOP_DURING_TTS=1` 仅在项目旧版存在/配置，整句级优化尚未引入。

## 3. 优化后（本次当前验证候选，不是生产部署版）

### 3.1 模型与库路径（NX，当前候选测试使用）

- 模型源码快照（无 `.git`，不要误以为可 `git log`）：
  - `/home/wwxq/apxopt/src/asr`（含 `REPORT_ASR_SOTA.md` 与优化脚本/源码）
  - `/home/wwxq/apxopt/src/llm`（含 `REPORT_LLM_SOTA.md`、`llm-server/`、`apxinf-unified/`）
  - `/home/wwxq/apxopt/src/tts`（含 `REPORT_TTS_SOTA.md`、`apxinf-unified/`）
- 本次全部隔离栈测试实际加载的模型库（`suite2`/组合回归 provenance）：
  - LLM：`/home/wwxq/apxopt/libs/llm/apxinf-llm-server-r2f`（43,383,392 B，SHA256 `47990266f839a93c878ec15eaa04a7e04d039b28b97d76c42f6795c56aabdcfe`）
  - ASR：`/home/wwxq/apxopt/libs/asr/apxinf_py.so`（41,040,216 B，SHA256 `a7260984359db047fd4e4c4e855cf5b7b0de308c3c6226c1e2f3bc52a2930bbf`）
  - TTS：`/home/wwxq/apxopt/libs/tts/apxinf_py.so`（40,510,600 B，SHA256 `37ce5fbfa14f1958f869356037c3c316c275f2bf2371f1140174109ab553fa9f`）
- 模型与环境：LLM `/home/wwxq/models/MiniCPM5-2B-int8`；TTS `/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8` + `/home/wwxq/.nx16g/vp_17`；ASR 同上；smart-turn `/home/wwxq/Projects/users/wangchaofan/apxinf-voice/models/smart-turn-v3.2-cpu.onnx`。
- TTS 单模型实验（**未合入生产、默认 OFF、非 SOTA**）：`/home/wwxq/apxopt/results/nx_tts_single/`（`lib_base/`、`lib_exp_prof/apxinf_py.so` SHA256 `a7be1b7b…`、runs/tools）；本地补丁 `docs/patches/nx-voice-tts-single/`。精确优化只带来 −0.8~−1.3% 总时长、+64.6 MB；W8A8 predictor 虽长文 −21.7% 但 PCM 严重失真（负 SNR/corr 0.03–0.09），**不可部署**。

### 3.2 Gateway 代码版本与重建路径

- **干净 app_E 快照（推荐接手基线）**：
  - NX：`/home/wwxq/apxopt/results/nx_system/final_v2/runs/20261218T075849Z_degraded_fix4/work/apps/E/`
  - 不含本次 12-18 鲁棒合并补丁；包含 base E 的 7 个基础改动：`gateway_session_orchestrator`、`gateway_spec_turn`、`gateway_llm_hold`、`gateway_clause_split`、`gateway_text_endpoint`、`gateway_tts_punct`、`asr_worker_raw_pcm`。
  - 关键文件哈希：`gateway/app.py` `08d221f3…`；`gateway/session_orchestrator.py` `b82768659cd9cf389c0053eff10a666a588b779eeb5a0aa59ada672fcf475cc6`；`gateway/clause_splitter.py` `5b460fce…`；`gateway/turn_detector.py` `7a2e145f…`；`workers/asr_worker.py` `1316ab80…`；`workers/qwen3_tts_server.py` `e3055a17…`。
  - 该目录是多次 suite2/多轮/降质/组合回归前的统一 base_E 快照，可与本地补丁哈希核对；不是 git repo。
  - 若要从生产重建：生产 `nx_stack/app` + `docs/patches/nx-voice-ab6/{gateway_session_orchestrator,asr_worker_raw_pcm,gateway_spec_turn,gateway_llm_hold,gateway_clause_split}.patch` + `docs/patches/nx-voice-endpoint/{gateway_text_endpoint,gateway_tts_punct}.patch`；直接使用持久化 app_E 快照更不易出错。
- **本次合并鲁棒性补丁（默认全部 OFF）**：
  - 本地归档：`docs/patches/nx-combined/gateway_all_robustness.patch`（SHA256 `74494ed4cb2d210ca426a96dbbf46b30a60a81429178dd407e032d38e8851eb3`，1393 行）+ `nx_system_probe_speech_metrics.patch`（SHA256 `0f996e76…`）+ `README.md` + `MANIFEST.json`。
  - 一键应用到 app_E 根目录：
    ```bash
    patch -p1 --forward < docs/patches/nx-combined/gateway_all_robustness.patch
    python3 -m py_compile gateway/app.py gateway/session_orchestrator.py
    ```
  - 应用后（合并版）：`gateway/app.py` SHA256 `ec5049d06bf24c26ca2df5d0223eb8ab8f9c7354a151ba4f56d5d1464b259e32`；`gateway/session_orchestrator.py` SHA256 `356c96891db7e6dc22dbf0c1b9014233b8f4858cbd96de4632e1da71d5a37a62`。**不要再用分体补丁目录按旧顺序叠加**：`gateway_tts_robustness.patch` 与 `gateway_edge_followup.patch` 有 1 处调用点冲突，合并补丁已解决。
  - 合并补丁内含：回声/回放守卫、最短打断帧数、短重试去重前缀、TTS robust 流式、协议/PCM 对齐/缓冲上限、纯噪守卫、文本端点问题帧数、首音预缓冲开关（默认 0）；所有新开关默认 OFF，完整 env 表见 `docs/patches/nx-combined/README.md`。
- **当前验证过的 profile（镜像回归用，不是自动部署配置）**：
  - `OFF`：base E 默认环境（`VAD_SPEC_TURN=1,VAD_TEXT_ENDPOINT=1,LLM_STOP_DURING_TTS=1,LLM_STOP_HOLD_CLAUSE=1,CLAUSE_NEXT_MIN_CHARS=8,CLAUSE_NEXT_SOFT_MIN_CHARS=4,CLAUSE_CONT_PUNCT=1,TTS_TEXT_SAFE=1,TTS_TRIM_LEAD=1,TTS_RETRY_SILENT=1,TTS_PUNCT_DEDUP=1,GW_LLM_TEMPERATURE=0` 等）
  - `FULL`：OFF + `TTS_ROBUST_STREAM=1,TTS_ROBUST_GAP_CAP_MS=180,TTS_ROBUST_STALL_MS=1200,TTS_RETRY_NO_DUP_PREFIX=1,BARGE_IN_ECHO_GUARD=1,BARGE_IN_ECHO_PLAYOUT=1,VAD_BARGE_MIN_FRAMES=28,EDGE_WS_GUARD=1,EDGE_PCM_ALIGN=1,EDGE_MAX_BUFFER_SECONDS=28,EDGE_NOISE_GUARD=1,VAD_TEXT_QUESTION_FRAMES=30,EDGE_TTS_PREBUFFER_MS=0`
  - `SAFE`：同 FULL，但 `VAD_BARGE_MIN_FRAMES=0,VAD_TEXT_QUESTION_FRAMES=12,EDGE_TTS_PREBUFFER_MS=0`

### 3.3 已完成验证与关键结果（详见各报告）

- **编排 A/B（`ab6`，7 场景 × N=14 warm）**：client TTFA 均值 672.5→**606.7 ms**（−9.8%），网关 ttfa 483.1→**416.3 ms**（−13.8%）；累计欠载均值 2007.2→**211.6 ms**（−89.5%）；单次最大欠载 791.1→**158.3 ms**（−80%）；max_gap 1598.4→**915.0 ms**（−42.8%）；投机轮采纳 4/4 waste 0；严格 replay 门禁仍失败（B 最差 −491.5 ms）。
- **全面 25 条（`suite2`，A/B/E）**：E 逐字正确 **25/25**、CER 0、误切 **0/25**（A 16/25、误切 9/25）；E 全 25 条 TTFA 均值 **757.2** / p50 **674.6** / p90 **928.5 ms**；clean-16 p50 **643.9 ms**；天气 `w00_weather` **417.8 ms**；无 EOS 12 条（`suite2_ep`）E **12/12**，TTFA p50 **788.0 ms**。TTS 标点重复 bug 修复（`TTS_PUNCT_DEDUP=1`）后定向 `ttsfix`：重试 9→2，欠载均值 2736.7→490.2 ms（−82%），max_gap 3303.0→1007.2 ms；仍失败 replay strict、内存 swap 门禁（+1280 kB>1024）。
- **多轮 + 音频质量**：同 WS 连接、同 `ws_obj_id` 持久化 8 格×14 轮；s1 上下文人工正确 6/12、s2 11/12（主要是 MiniCPM5-2B-int8 指令/事实遵循弱，不是上下文丢失；prompt_tokens 最大 616，远低于 4096 KV；历史实际按 system+20 条/1500 字符裁剪）。E 出现 s2 t14 整句静音 1360 ms、读回 CER=0.5；修 TTS robust 后 CER **0.5→0.0**、retries 4→0；s1 内部 gap >300/>500 3/2→0/0（max 630→150 ms），但实时欠载反而变差（p90 659→1296 ms，max 1104→1893 ms），tradeoff 已披露。无 MOS/UTMOS/DNSMOS/PESQ，无真机声学。
- **边界/协议/长稳**：边界 28 WAV A 21/28→E 26/28（e02 噪、e09 两问 400 ms 停顿仍失败）；协议畸形/奇数字节/非对象 JSON：E 预补丁 11/22 guard、4 连接异常、11 Traceback → G 补丁 **22/22 guard、0 异常/Traceback**；21.5 分钟 soak 34/36 功能通过（仅 e09×2），TTS retry 26、tail-cut 2，replay strict 14/36，未发现崩溃/泄漏但时长不足排除小时级泄漏。
- **降质/回声/插话**：E 99 降质条 ASR 精确 79/99（79.8%）、CER 0.0905、误切 3；真实打断停播 37.2–69.3 ms，但短附和「嗯/对啊」全部误打断、-12 dB 回声 loopback 误打断 3 次、babble/white 噪声误打断。修复后：echo barge 3→0 且旧回复保留；短附和 1→0（FULL 用 `VAD_BARGE_MIN_FRAMES=28`）；真实打断延迟升至 **430–461 ms（+~389 ms）** 且丢弃 <~448 ms 短命令；babble 三档仍会打断；white -12 dB FULL 不再误切（SAFE 仍误切并产生幻觉 follow-up）。
- **合并回归（2026-12-18 08:22–08:43 UTC，20m19s，errors=[]）**：
  - clean_w00 ASR 全精确；TTFA OFF/FULL/SAFE = **646.2 / 673.2 / 687.4 ms**；max_underrun 0.0 / 130.0 / 125.1 ms。
  - 真实打断停止延迟 40.3 / **429.4** / 41.9 ms；短附和 barge OFF/FULL/SAFE = 1/0/1；echo barge 3/**0/0**（FULL/SAFE 旧回复保留）。
  - edge 4 例通过 2/4、4/4、3/4；e02 仅 FULL/SAFE no-turn 通过；e09 仅 FULL 通过（CER 0.0；TTFA +158.5 ms、ttfb_text +239.3 ms）；协议 2/10（8 traceback）→ **10/10（0 traceback）**。
  - 多轮 9 轮同 WS strict_failures 全 0、关键词全过、子句元数据 failed/low/mismatch 全 0；但 TTS robust 使多轮实时 max_underrun 均值 491.71→**864.79/866.81 ms**、max_gap 991.96→**1215.47/1216.82 ms**（回退）。
  - 合并回归运行临时目录已按清理要求删除；完整逐项数据在本地 `docs/assets/combined_regression_manifest.json` 和报告里。

## 4. 路径清单（接手直接看这里）

### 4.1 本地工作区 `/Users/wwxq/Documents/ApxInf_December`

- 报告：
  - `docs/REPORT-2026-1217-NX-voice-pipeline-optimization.md`（编排优化 + ab3/ab6）
  - `docs/REPORT-2026-1217-NX-voice-comprehensive-suite2.md`（25 条全面测试 + 标点修复）
  - `docs/REPORT-2026-1218-NX-tts-single-model.md`（TTS 单模型基线与限制）
  - `docs/REPORT-2026-1218-NX-multiturn-audio-quality.md`
  - `docs/REPORT-2026-1218-NX-tts-robustness-fix.md`
  - `docs/REPORT-2026-1218-NX-edge-protocol-soak.md`
  - `docs/REPORT-2026-1218-NX-degraded-audio-bargein.md`
  - `docs/REPORT-2026-1218-NX-combined-regression.md`（当前合并回归总报告）
  - `docs/REPORT-2026-1218-NX-independent-review.md`（独立审查与最终 verdict）
- 补丁归档：
  - `docs/patches/nx-voice-ab6/`（基础编排/分句/LLM hold/raw PCM）
  - `docs/patches/nx-voice-endpoint/`（文本端点、TTS 标点去重）
  - `docs/patches/nx-robustness-degraded/`、`nx-robustness-tts/`、`nx-robustness-edge/`（分体来源，默认 OFF）
  - `docs/patches/nx-combined/`（**推荐接手入口**，含合并 gateway 补丁、probe 补丁、README、MANIFEST、哈希）
  - `docs/patches/nx-voice-tts-single/`（TTS 单模型实验补丁，默认 OFF）
- 数据/证据：
  - `docs/assets/combined_regression_manifest.json`（合并回归逐案例/清理/哈希）
  - `docs/assets/degraded_manifest.json`、`edge_protocol_manifest.json`、`multiturn_manifest.json`、`multiturn_metrics.json`、`nx_tts_robustness_fix_metrics*.json`、`suite2_manifest.json`
  - `docs/assets/audio/`（导出 WAV/音频分析）、`docs/assets/nx_timeline_*.png/html`
  - `scratch/tts_single/runs_local/`（TTS 单模型本地镜像）

### 4.2 NX 路径

- **优化前备份**：`/home/wwxq/.nx16g/backup_sota_20261215/`（hash/内容见 §2.1；只读保留，不要覆盖）
- **当前生产 app（未改）**：`/home/wwxq/apxopt/nx_stack/app`；原项目源 `/home/wwxq/Projects/users/wangchaofan/apxinf-voice`；生产端口 8100–8104 未触碰
- **模型源码/库**：`/home/wwxq/apxopt/src/{asr,llm,tts}`；`/home/wwxq/apxopt/libs/{llm/apxinf-llm-server-r2f,asr/apxinf_py.so,tts/apxinf_py.so}`；单模型实验 `/home/wwxq/apxopt/results/nx_tts_single/`
- **干净 app_E 快照**：`/home/wwxq/apxopt/results/nx_system/final_v2/runs/20261218T075849Z_degraded_fix4/work/apps/E/`
- **测试结果/运行快照**：`/home/wwxq/apxopt/results/nx_system/final_v2/runs/`（`20261217T064500Z_ab3`、`..._ab6`、`..._suite2`、`..._suite2_ep`、`..._ttsfix`、`..._mt_s1/s2`、`..._degraded`、`..._edge_*` 等）；历史汇总在 `/home/wwxq/apxopt/results/nx_system/final_v2/history/`
  - 注意：组合回归的临时运行目录 `/home/wwxq/apxopt/results/nx_system/final_v2/combined_20261218` 已按清理要求删除，证据以本地 `docs/assets/combined_regression_manifest.json` 为准。
- **测试驱动/捆绑**：`/home/wwxq/apxopt/nx_harness/`；各 run 的 `work/bundle/` 下保存当次 `run_p1_ab.py`、补丁、WAV 清单与脚本。
- **规范**：所有 GPU 作业必须走 `ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh '<cmd>'"`；隔离端口 18400–18409；不得改生产 `/home/wwxq/apxopt/nx_stack/app`、生产库/模型/进程；不得 `git push`；补丁 env 默认 OFF；结束后验证 `.active_run.json` 清理与端口释放。

## 5. 接手建议顺序与未解决风险

1. 先读 `docs/REPORT-2026-1218-NX-independent-review.md` 和 `docs/REPORT-2026-1218-NX-combined-regression.md`，确认**不是生产就绪/SOTA/整体 PASS**。
2. 在**隔离副本**（优先复制 NX 的 `degraded_fix4/work/apps/E` 或生产 app 副本）应用 `docs/patches/nx-combined/gateway_all_robustness.patch`，核对 §3.2 的两个 SHA256；不要直接改生产目录。
3. 需要选固定 profile（OFF/SAFE/FULL 的权衡见合并回归报告 §0/§1）；当前没有默认启用的生产 opt-in 配置。
4. 仍未解决/未测：
   - replay strict 门禁在全套与合并回归中仍失败（最差余量负值）；
   - TTS robust 去掉假静音后暴露 ~900 ms no-onset 等待，实时 underrun/max_gap 回退；
   - FULL 打断延迟 +~389 ms、丢弃 ≤448 ms 短命令；SAFE 短附和仍误切、e09 未修；babble 仍打断；
   - 多轮 LLM 指令/事实遵循弱（s1 6/12），历史 1500 字符/21 条上限是长会话风险；LLM 无跨请求前缀 KV 复用，KV 容量 4096（当前 prompt ≤616）；
   - 20 分钟以上/多小时 soak、真机麦克风/扬声器声学、MOS/PESQ 均未验证；>30 s 输出 HTTP 400、`EDGE_MAX_BUFFER_SECONDS=28` 与 ASR 30 s 边界语义问题未解决；
   - legacy OFF 路径缺子句语音元数据、新 probe strict 字段未接入顶层 runner 硬门禁；`codec_profile` 是 presence-based 开关（`=0` 仍开）有陷阱；
   - TTS 单模型精确优化收益极小，W8A8 predictor 非精确不可用；TTS 距离 ~0.50 理想 RTF 仍有 ~24% 差距但当前未找到无损路径。
