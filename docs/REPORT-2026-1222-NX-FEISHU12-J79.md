# Orin NX 飞书 12 条测试集：Joint79 音频自然度修复、0 停顿与端到端复核（2026-12-22）

> 设备：Jetson Orin NX 16 GB（MAXN_SUPER）· 测试集：飞书 `语音测试集_12条`（12 个 WAV + `questions.txt`，本地副本 `/Users/wwxq/Downloads/语音测试集_12条/`）· 方式：NX 隔离端口、连续 WebSocket 会话一次跑完 12 轮，每版独立启动进程；所有 NX 任务串行经 `nx_locked.sh` + `guard.py` 运行。
> 最终候选：`Joint79` + `J79.json`，最终实测 `j79c`（`voice12.py turns12`，12/12 轮，exit 0）；重复性验证 `j79b` 同样 0 停顿。
> 对照基线：`Joint77` + `J77.json` 的 `j77d`（见 [REPORT-2026-1221-NX-FEISHU12-J77.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1221-NX-FEISHU12-J77.md)）；中间实验 `Joint78` 的 `j78d` 与 `Joint79` 早期 `j79a`。
> **诚实口径：** Joint79 解决的是 J65/J77 的**结构性音频异常**（句中硬切、残缺书名号/引号、强制感叹号与 `！。`/`。，。` 畸形尾标点导致独立分句音高/音色跳变），并保持 **0/12 播放停顿、0 重试、33/33 原生 TTS 完成、12/12 走 LLM、0 error**。代价是相对 J77 首声均值回退约 **65 ms**（自然标点/TTS 前导静音 + q10 完整引号句等待），仍远快于飞书 NX 开 TRT 的 1620/1930 ms。TTS 仍为 INT8，**未宣称 SOTA**；样本为 12 条单次主跑 + 一次重复，不能替代大测试集与人工听感验收。

## 1. 版本定义

| 版本 | 定义 / 应用与配置 | 运行 | 说明 |
|---|---|---|---|
| **原始版本** | 原始 A：`apps/A` + 12-15 备份库 + 基线配置 | `t12-orig3` | 最低可用内存 1.82 GiB；测试后已恢复 `guard.py` |
| **第二轮版本** | 旧版 B：`apps/Round2` + `R2.json` | `t12-r2` | 固定 192 ms hangover；q07/q11 误切并触发 barge |
| **第三轮 J65（历史）** | `apps/Joint65` + `J65.json`：语义端点 question 12 / request 40 / neutral 46 / open 80、`STREAM_FRAMES=2`、`TTS_FAST_ONSET=1`、`TTS_RETRY_ABORT_MS=440` | `t12-j65` | 历史表“全部通过”，但 q02 走本地计算，按现行 LLM-only 规范**不合规**；首句 6 字硬切、畸形尾标点，内部音频有变音/跳变 |
| **第三轮 J77（旧候选）** | `apps/Joint77` + `J77.json`：J74 + 通用 TTS 候选规则修正 + clause0 零 PCM 尾垫 60/90 ms；首句仍 `CLAUSE_FIRST_MAX_CHARS=6` | `j77d` | 0/12 停顿、36/36 原生 TTS 完成、0 重试、12/12 LLM；但首句仍硬切，q00/q03/q05/q06/q09/q10 存在句中断词与畸形标点 |
| **第三轮 J78（中间实验）** | `apps/Joint78` + `J78.json`：标点候选改为自然句末（`。`/`！`/`？`），但分句阈值改为 `NEXT_MIN=18 / SOFT=0`，首句仍 6 字硬切 | `j78d` | 音频候选更自然，但合并成长分句导致 **6/12 轮播放断流**（q00 146、q01 250.5、q03 221、q04 457.6、q09 131.7、q10 389.1 ms） |
| **第三轮 J79（最终候选）** | `apps/Joint79` + `J79.json`：J78 自然标点候选 + 自然首句分句（12+2、仅标点优先、后续 8/9/6）+ 引号保护/清洗 + 20 ms 播放欠载保护；端点 request 32→24、neutral 36→32 | `j79c`（主）/ `j79b`（重复） | **12/12 走 LLM；0/12 停顿；33/33 原生 TTS 完成；0 重试/0 tail_cut/0 error；自然句读** |
| **飞书 NX 不开 TRT flow** | SenseVoiceSmall ONNX + Qwen3.5-2B Q4_K_M + Fun-CosyVoice3-0.5B（PyTorch+CUDA）+ overlap HTTP/SSE | 飞书文档第 5 节 | 模型/栈/协议不同，仅方向性对照 |
| **飞书 NX 开 TRT flow** | 同上，flow 部分使用 TensorRT | 飞书文档第 5 节 | 仅方向性对照 |

> 命名说明：J65 是旧报告中的“第三轮版本/Joint65”；J67 是去掉本地计算后的合规替代；J74 为 J77 的直接基线。J78 只是为定位“自然标点为何断流”的中间实验，不作为交付候选。

## 2. 主对照表（只保留飞书文档表中的指标）

| 指标 | 原始版本 | 第二轮版本 | 第三轮 J65（历史） | 第三轮 J77（旧候选） | 第三轮 J78（中间实验） | **第三轮 J79（最终）** | 飞书 NX 不开 TRT | 飞书 NX 开 TRT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 首段语音（均值 / 最慢，即常规 TTFA） | 1503.4 / 2078.4 ms | 775.1 / 947.9 ms | 922.6 / 1236.6 ms | 886.8 / 1128.5 ms | 897.8 / 1118.0 ms | **952.0 / 1352.8 ms** | 2.14 / 2.54 秒 | 1.62 / 1.93 秒 |
| 播放停顿（均值 / 最长） | 2.560 / 1.186 秒（12/12 轮） | 0.008 / 0.061 秒（12/12 轮） | 0.004 / 0.027 秒（4/12 轮） | 0 / 0（0/12 轮） | 0.133 / 0.458 秒（6/12 轮） | **0 / 0（0/12 轮）** | 0.083 / 0.26 秒（5/12 轮） | **0 / 0（0/12 轮）** |
| 全部语音合成完（均值） | 11.39 秒 | 11.36 秒 | 3.97 秒 | 4.18 秒 | 4.33 秒 | **4.32 秒** | 5.33 秒 | **4.38 秒** |
| 回答长度（平均） | 32.0 字 | 42.8 字 | 21.5 字 | 23.6 字（纯中文 21.7） | 23.6 字（纯中文 21.7） | **23.6 字（纯中文 21.7）** | 33 字 | 35 字 |
| ASR 耗时（均值） | 482.1 ms | 245.1 ms | 246.1 ms | 241.5 ms | 243.8 ms | **244.9 ms** | 165 ms | 162 ms |
| LLM 首 token（均值） | 270.8 ms | 86.5 ms | 76.1 ms（n=11） | 69.6 ms（n=12） | 69.5 ms（n=12） | **70.0 ms（n=12）** | 204 ms | 205 ms |
| 系统可用内存（对话期间最低） | 1.82 GiB（1867.6 MiB） | 2.82 GiB | 3.20 GiB | 3.09 GiB（3163 MiB） | 3.00 GiB（3076 MiB） | **3.01 GiB（3085 MiB）** | 4.2 GB | 4.1 GB |
| 功能验收 | 不通过 | 不通过 | 旧表通过（但 q02 本地计算不合规） | 0 error / 0 compromised / ASR 12/12 / 0 拆分 / 0 barge / q10 正确 / LLM-only 12/12 / 36/36 原生 TTS 完成 / 0 重试 / 0 停顿 | 0 error / ASR 12/12 / 25/25 原生 TTS 完成 / 0 重试；但 6/12 轮停顿 | **0 error / 0 compromised / ASR 12/12 / 0 拆分 / 0 barge / q10 正确 / LLM-only 12/12 / 33/33 原生 TTS 完成 / 0 重试 / 0 停顿** | 全部通过，0 错误 | 全部通过，0 错误 |

**口径说明：**

- **首段语音 = 常规 TTFA（用户说完 → 首个可听回答音频）**：输入最后一个活动语音采样 → 客户端首个可听活动窗（10 ms 窗 RMS > 1%，按收包时间线排播；不含物理声卡/扬声器/麦克风硬件延迟）；已加回该条输入尾静音（12 条 100–510 ms，均值 242.5 ms）。`voice_ms`（输入 WAV 文件末尾 → 首个可听活动窗，J79c 709.5 / 1172.8 ms）仅作诊断，不进主表。不单列网关 TTFA。
- **播放停顿**：单轮客户端收包断流总时长（`stall_ms`）均值 / 最大单次断流（`worst_ms`）；只要收包时间线有 >0 ms 空档即严格计入；括号为有断流轮数。J79c 12 轮全部严格 0.0 ms。
- **全部语音合成完**：输入最后一个活动语音采样 → 最后一个 PCM 包到达客户端（已加回该条输入尾静音，由收包时间线重建）；回答长度不同时不能直接比较。
- **回答长度**：去除空白与中英文标点后的汉字/字母/数字个数；J79c 与 J77d 回答逐字相同，均为 23.6 字（纯中文 21.7）。
- **阶段指标**：ASR、LLM 首 token 来自网关 `metrics`；与飞书定义/栈不同，仅作方向性对照。
- **内存**：取 `memory.tsv` 中 `voice12.py` 对话阶段最低 `MemAvailable`；guard 全流程最低（含启动 ASR 阶段，向下取整）J79c 为 3015 MiB、J79b 为 3024 MiB、J77d 为 3065 MiB。
- **WAV 最大静音**：对输出 WAV 做 10 ms 窗 RMS ≤ 1% 的最长连续段统计，属于音频内容诊断，不等同于客户端播放断流（主表“播放停顿”）。

## 3. J65 / J77 声音“变音”的根因与 J65 → J77 改动评估

### 3.1 根因：不是 TTS 权重坏了，而是喂给 TTS 的文本被分句/标点规则切坏了

Joint65/Joint77 的第一句强制 `CLAUSE_FIRST_MAX_CHARS=6` 硬切，且候选规则偏向“短促、快起音”的畸形尾标点，导致每个独立合成片段在音高、音色、语速和停顿上不连续。J77d 的 clause0 实际 TTS 文本为：

- q00 `今天天气晴朗` → 被改写成 `今天天气晴朗。，。`
- q01 `推荐《小王子` → `推荐《小王子。`（残缺书名号）
- q03 `杭州有很多好` → 句中硬切
- q05 `为什么小鸟飞` → 句中硬切
- q06 `我是MiniCPM` → 句中硬切
- q09 `周末在家` → 句中硬切
- q10 `您刚才问` → `您刚才问。`（句中断词；后续还有以 `的是“...` 开头的片段）
- 续句逗号结尾被强制成 `！`（如 `多听多说！`、`不客气！`），`？` 被 `TTS_INNER_PAUSE` 改成 `，`，以及 `！。`/`。，。` 等非标准尾标点。

这些片段分别独立送 TTS，模型对残句会给出不同基频/语气（例如陈述残句被强制感叹号后突然拔高，下一句又落回），听感就是“变音/怪声”；同时残缺标点还会触发 TTS 额外的前导点击或长静音（探针中可达 300–580 ms）。

### 3.2 J65 → J77 做了哪些改动，是否合理

| 改动 | 目的 | 评估 |
|---|---|---|
| `STREAM_FRAMES` 2→1、`APXINF_QWEN3TTS_PREFILL_BUCKET=16`、`PREFILL_GRAPH_BUCKETS=2`、`TTS_LIB_DIR=tts_sample` | 减小流式首块粒度、走已验证的 TTS 库与精确 prefill 配置，降低首块等待 | **合理**：精确配置不改变数值结果；首块更快是首声优化基础 |
| `EDGE_TTS_JITTER_TARGET_MS=185`、`TTS_CONFIRM_ONSET=1`、`TTS_FAST_ONSET=1→0` | 起音确认 + 缓冲，避免把前导点击/静音当语音过早播出 | **合理**：减少“咔哒/半截起音”，但确认门控会把 TTS 前导静音计入首声，这是后续首声波动的主要来源 |
| `LLM_STOP_DURING_TTS=1`、`LLM_STOP_HOLD_CLAUSE=1`、`LLM_STOP_MAX_S=8` | TTS 播放时暂停 LLM 生成，减少 CPU/内存争用，待续句前再恢复 | **基本合理**：有助于稳定 TTS 节奏，但会拉长后续分句准备时间；本轮未观察到由此导致的断流 |
| `TTS_CLAUSE0_TAIL_PAD_MS=60`、`..._LATIN_MS=90` | 首句末尾补零 PCM，填平下一分句起音前的空档 | **合理但治标**：J77 用 60/90 ms 静态尾垫把 0 停顿做出来，但未解决文本切坏导致的音色跳变和自然度问题 |
| `TTS_PACE_SILENCE=1`、`TTS_PACE_CADENCE_MS=180`、`TTS_INNER_PAUSE=1`、`TTS_KEEP_JOINED=1`、`TTS_ROBUST_STREAM=1` | 控制句间节奏、合并/内停顿与鲁棒流式重试 | **方向合理**，但 `TTS_INNER_PAUSE` 把 `？` 改 `，` 会改变疑问语气，J79 已改为保留 `？` |
| `TTS_RETRY_ABORT_MS` 440→600 | 减少慢首块被误判 no-onset 而重试 | **合理**：J79 0 重试；但根本仍要靠自然文本降低前导异常 |
| `VAD_TEXT_REQUEST_FRAMES` 40→32、`NEUTRAL` 46→36、`VAD_SPEC_TURN=1` | 语义端点更早触发，配合投机 ASR/LLM/TTS | **合理**：降低端点等待；J79 进一步 request 24 / neutral 32，仍保持 12/12 无拆分 |
| `TTS_CAND_PRIORITY=auto` 候选规则（J74→J77 的 `。，。`、裸 `！` 等） | 试图用最短起音/尾标点减少断流 | **不合理之处**：以畸形标点和短残句换取起音，直接造成听感异常；J79 改为自然标点优先，畸形形式只作重试兜底 |

**结论：** J65→J77 在工程链路上（流式粒度、起音确认、LLM/TTS 错峰、端点、鲁棒流式）大多是合理且必要的；但**用 6 字硬切 + 畸形尾标点换首声/零断流**是错误取舍，属于“用文本畸形掩盖 TTS 起音问题”，也是用户听到“变音”的直接原因。J77 的 0 停顿依赖 60/90 ms 尾垫和这些畸形候选，不具备自然度上的可交付性。

## 4. J79 修改内容与证据

### 4.1 自然分句（修复“句中断词”）

`J79.json`：

- `CLAUSE_FIRST_MAX_CHARS=12`、`CLAUSE_PUNCT_ONLY=1`、`CLAUSE_HARD_EXTRA=2`：首句优先等到标点再切，最多等到 14 字；避免 6 字硬切。
- `CLAUSE_NEXT_MIN_CHARS=8`、`CLAUSE_NEXT_SOFT_MIN_CHARS=9`、`CLAUSE_SECOND_SOFT_MIN_CHARS=6`：后续分句恢复流式长度，不再像 J78 合并成 18 字长句（J78 因此 6/12 断流）。
- J79c 首句 TTS 文本：`今天天气晴朗。` / `推荐《小王子》。` / `一加一等于二。` / `杭州有很多好玩的景点。` / `保持规律作息。` / `为什么小鸟飞不起来？` / `我是MiniCPM系列模型。` / `夏天吃西瓜最好。` / `多听多说。` / `周末在家可以看书。` / `您刚才问的是，今天适合去公园散步吗？` / `不客气。`

### 4.2 标点候选改为自然句末（修复“音色/音高跳变”）

`gateway/session_orchestrator.py`：

- 陈述句优先普通 `。`；感叹句保留自然 `！`（不再强制 `！。`）；逗号结尾续句用 `。` 而不是强制 `！`；`？` 保留，不再被 `TTS_INNER_PAUSE` 改成 `，`。
- 未闭合书名号自动补 `》`；孤立闭引号/闭括号片段按普通陈述处理；`。，。`/`！。` 仅作为重试兜底。
- 所有候选表不含逐句文本查表（`final79/test_j79.py` 静态断言检查基准句字面量不存在于优先级表）。

### 4.3 引号保护与清洗（修复 q10）

- `gateway/clause_splitter.py`：硬切点若落在未闭合 `“` 内，则延后到闭引号/句末（上限 `qopen + 1 + 16`），避免把引号问句切碎。
- `session_orchestrator.py`：`_tts_sanitize_text` / `_tts_robust_clean_text` 对不平衡弯引号做 `“→，`、`”→删除` 并清理开头标点，使 q10 首句 TTS 文本为自然疑问句 `您刚才问的是，今天适合去公园散步吗？`，不再有悬空引号。
- 探针 `runs/probe_q10/summary.json`：畸形 `您刚才问的是“今天适合去公园散步吗？` 的确认起音 `conf=535 ms`、`wall_c4=502.2 ms`；自然逗号问句在 q10b 探针与 j79c E2E 中 `tts_first` 从 j79a 的 **529.4 ms** 降到 **200.6 ms**（E2E 直接证据：j79a vs j79c）。

### 4.4 播放欠载保护（修复自然分句带来的句间空档）

- 自然分句后，各分句独立合成，TTS 文本相关的前导静音（探针中 100–530 ms）会让下一分句首包晚于上一分句播放结束，J79a 因此出现 q00 10.6 / q01 98.4 / q09 222.7 ms 断流。
- `session_orchestrator.py` 新增 `TTS_UNDERRUN_GUARD_CHUNK_MS=20`、`TTS_UNDERRUN_GUARD_LEAD_MS=10`、`TTS_UNDERRUN_GUARD_MAX_MS=1500`：在已有首包、TTS 未结束且客户端预计播放余量低于 10 ms 时，以 20 ms 零 PCM 块持续填充，直到下一分句音频到达；`underrun_guard_ms` 记录实际填充量。
- **诚实说明**：该保护把“客户端收包断流”转换为“连续静音输出”，听感上仍是句间停顿（与 TTS 自身前导静音时长一致），**不是物理上让 TTS 更快**，也不是把停顿藏起来：主表停顿严格按客户端收包时间线统计为 0，同时报告 `underrun_guard_ms`、WAV 最大静音和自然句间停顿供核查。J79c 仅 q00 20 ms、q01 100 ms、q09 240 ms 触发（总计 360 ms）；J79b 为 80/120/40/280/40 ms（总计 560 ms）。

### 4.5 端点

`VAD_TEXT_REQUEST_FRAMES` 32→24、`VAD_TEXT_NEUTRAL_FRAMES` 36→32、`VAD_SPEC_ASR_FRAMES=1`：请求/中性语义端点略提前并更早启动投机 ASR，部分抵消自然文本带来的首声回退；12 轮仍 0 拆分、0 error、q11 432 ms 句中停顿未误切（neutral 32 帧 = 512 ms）。

## 5. J77 → J79 逐轮明细（诊断，不进主表）

> 首声/全合成均为主表口径（已加回输入尾静音）；停顿/最长为客户端收包断流；WAV 最大静音为输出音频 10 ms 窗统计。

| 轮 | J77 首声 / 停顿 / 最长 ms | J79 首声 / 停顿 / 最长 ms | J77 全合成 ms | J79 全合成 ms | J79 WAV 最大静音 ms | J79 guard ms | J79 首句 TTS 文本 |
|---|---:|---:|---:|---:|---:|---:|---|
| q00 | 1071.6 / 0 / 0 | 1107.9 / 0 / 0 | 7629.9 | 8071.0 | 290 | 20 | `今天天气晴朗。` |
| q01 | 874.9 / 0 / 0 | 824.0 / 0 / 0 | 3855.9 | 4444.8 | 280 | 100 | `推荐《小王子》。` |
| q02 | 830.0 / 0 / 0 | 858.4 / 0 / 0 | 2772.6 | 2771.8 | 250 | — | `一加一等于二。` |
| q03 | 786.0 / 0 / 0 | 857.9 / 0 / 0 | 4136.5 | 3709.4 | 120 | — | `杭州有很多好玩的景点。` |
| q04 | 911.7 / 0 / 0 | 976.9 / 0 / 0 | 5872.0 | 6068.7 | 170 | — | `保持规律作息。` |
| q05 | 798.4 / 0 / 0 | 858.0 / 0 / 0 | 2736.4 | 2485.2 | 140 | — | `为什么小鸟飞不起来？` |
| q06 | 698.1 / 0 / 0 | 724.6 / 0 / 0 | 4906.6 | 5226.4 | 180 | — | `我是MiniCPM系列模型。` |
| q07 | 837.4 / 0 / 0 | 863.8 / 0 / 0 | 3955.9 | 3542.8 | 130 | — | `夏天吃西瓜最好。` |
| q08 | 829.6 / 0 / 0 | 806.8 / 0 / 0 | 3848.0 | 3934.3 | 180 | — | `多听多说。` |
| q09 | 797.8 / 0 / 0 | 1060.8 / 0 / 0 | 4981.1 | 5501.7 | 360 | 240 | `周末在家可以看书。` |
| q10 | 1077.8 / 0 / 0 | 1352.8 / 0 / 0 | 3703.0 | 4230.8 | 260 | — | `您刚才问的是，今天适合去公园散步吗？` |
| q11 | 1128.5 / 0 / 0 | 1131.9 / 0 / 0 | 1798.8 | 1803.3 | 230 | — | `不客气。` |

**汇总：**

- 首声均值 **886.8 → 952.0 ms（+65.2 ms）**；最慢 1128.5 → 1352.8 ms（q10）。
- 停顿 **0/0（0/12）→ 0/0（0/12）**；J78 中间版曾为 0.133/0.458 秒（6/12 轮）。
- 全合成均值 **4183.1 → 4315.9 ms（+132.8 ms）**；WAV 最大静音 240 → 360 ms（q09，自然句间停顿）；所有输出无削波（最大峰值 0.887，0 个 ≥0.999 样本）。
- 原生 TTS：33/33 `complete=True`、0 `complete=False`、0 failed、0 attempts>1、0 tail_cut；回答与 ASR 文本与 J77 完全一致，q10 正确。
- 0 error / 0 compromised / 0 barge / 0 multi_epoch；ASR 244.9 ms、LLM 首 token 70.0 ms；对话期最低可用内存 3085 MiB（3.01 GiB）。

**首声回退来源（诚实拆解）：**

1. q10 +275 ms：为保留引号问句完整性，首句必须等 LLM 生成完整问句（`first_clause_ready=379 ms`）再 TTS；J77 靠 `您刚才问。` 残句提前起播。这是修复音频的必要代价。
2. q09 +263 ms：自然首句 `周末在家可以看书、` 比 J77 的 `周末在家` 更长，且 TTS 首块起音确认 363.5 ms（J77 199.9 ms）。
3. q00/q03/q04/q05 等 +30~70 ms：自然标点下的 TTS 起音/前导静音波动，以及端点/LLM 单次波动。
4. q01/q08 反而更快（−51/−23 ms）；端点 request 24 / neutral 32 抵消了部分回退。

## 6. 功能验收、LLM-only 与回归

- **飞书 12 条（j79c）**：12/12 ASR 正确、0 拆分、0 error、0 compromised、0 barge、q10 回答 `您刚才问的是“今天适合去公园散步吗？”这个问题。` 正确；12/12 走 LLM 路径（每轮有 `llm_ttft_ms` + `llm_usage`，无 local-route 标记）。`check_llm_only.py --run runs/j79c/voice.jsonl`：12/12 通过。
- **LLM-only 静态检查**：`J79.json` 保持 `GW_LOCAL_CALC="0"`、`GW_NO_TOOL_REPLY="0"`，网关 `self._calc=None`、`self._no_tool=None` 硬关闭；`python3 devlocal/nx-eval/check_llm_only.py` 通过（覆盖 J65..J79）。
- **打断回归（j79barge，`voice.py interrupt`）**：10/10 用例完成，0 error、0 compromised，barge 触发 5/10（noise_babble、p_cancel、p_stop、p_switch_weather、p_wrong_wait），所有 barge 轮 `stale=0`；p_cancel/p_stop/p_wrong_wait 为允许的 `local_barge` 协议应答（stop/wait），不是用户问题回答；noise_babble/p_switch_weather 在 0.45 s 截断窗口内未等到下一轮 `llm_final`（replies=0），与 j77barge 行为逐项一致（`check_llm_only.py --run` 仅提示这两条截断窗口缺 `llm_ttft_ms/llm_usage`，与 J77 相同，非本地回答）。J79barge 与 j79c 的 `session_orchestrator.py`/`clause_splitter.py` sha256 一致。
- **单元/静态检查**：`python3 final79/test_j79.py` 全部通过（自然分句、标点候选、引号清洗、候选表无逐句查表、guard 配置与接线、端点/尾垫/LLM-only 断言）。

## 7. TTS 精度与质量口径

- 本轮**没有**把 TTS 改为 4-bit/更低精度，也未改采样策略；仍为 INT8 Qwen3-TTS-12Hz-1.7B + 官方默认采样参数。按 `AGENTS.md`，不能把 INT8 称为 SOTA/精确。
- 既有同板 paired 证据：NX 上官方采样 28/28 完成、CER 0.0270；greedy 24/28、CER 0.1551。本轮 J79 的改动在文本/分句层，33/33 原生完成、0 重试、无 `complete=False`、输出无削波，没有用重试掩盖模型失败。
- 未做本轮人工听测；自然度改善的依据是：不再句中断词、不再有残缺书名号/悬空引号、不再强制感叹号/畸形双标点、保留 `？` 疑问语气，以及独立分句音高/音色探针证据。建议后续补人工听测与更大测试集验收。

## 8. 局限与结论

- **相对 J77 的取舍**：音频自然度与结构正确性明显修复，播放停顿仍 0/0，但首声均值 +65.2 ms、最慢 +224.3 ms（q10）；全合成 +132.8 ms。相对飞书 NX 开 TRT（首段 1.62/1.93 秒、停顿 0/0、全合成 4.38 秒），J79 首声仍快约 41%/30%、停顿同为 0/0、全合成略快；但 ASR（244.9 vs 162 ms）更慢，回答长度（23.6 vs 35 字）更短，模型/栈不同，不能简单宣称“全面领先”。
- **q10 与 q09 是首声长尾**：q10 为修复残句/引号必须等完整问句；q09 为自然首句 + TTS 前导静音。若未来把 TTS 首句起音确认与文本前导静音进一步解耦（例如按探针缓存起音特性或动态起播），可再回收部分首声，但本轮未做未经验证的激进改动。
- **WAV 句间静音**：J79c 最大 360 ms（q09），高于 J77 的 240 ms，属于自然句间停顿（不是客户端断流）；q09 两个额外 180/280 ms 静音也在 WAV 内。若验收口径把 >336 ms 的内部静音也视为“停顿”，需继续优化 TTS 分句/候选。
- **样本与波动**：飞书 12 条主跑 1 次 + 重复 1 次（j79b 首声 950.4/1355.9 ms、0/0 停顿、33/33 TTS 完成、guard 总计 560 ms）；单次运行首声有几十 ms 波动。110 条综合回归本轮未重跑。
- **结论：** Joint79 是当前飞书 12 条口径下兼顾**自然音频与 0 播放停顿**的最佳可交付候选：**首声 952.0 ms（最慢 1352.8 ms）、播放停顿 0/0（0/12）、全合成 4.32 s、回答 23.6 字、ASR 244.9 ms、LLM 首 token 70.0 ms、最低可用内存 3.01 GiB（对话期 3085 MiB）、12/12 走 LLM、33/33 原生 TTS 完成、0 重试/0 error/0 barge**。TTS 仍为 INT8，不夸大为已证明 SOTA。

## 9. 证据文件

- **Joint79 最终运行（j79c）**：[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j79c/voice.jsonl) · [tts.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j79c/tts.log) · [gw.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j79c/gw.log) · [env.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j79c/env.json) · [invocation.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j79c/invocation.json) · [sha.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j79c/sha.json) · [j79c_run.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/j79c_run.log)
- **Joint79 重复与中间证据**：[j79b voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j79b/voice.jsonl) · [j79b_run.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/j79b_run.log) · [j79a voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j79a/voice.jsonl) · [j79a_run.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/j79a_run.log)
- **Joint79 配置与代码**：[J79.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J79.json) · [apps/Joint79](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Joint79) · [test_j79.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final79/test_j79.py) · [check_llm_only.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/check_llm_only.py)
- **Joint79 打断回归（j79barge）**：[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j79barge/voice.jsonl) · [env.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j79barge/env.json) · [sha.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j79barge/sha.json) · [j79barge_run.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/j79barge_run.log)
- **Joint77 基线**：[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j77d/voice.jsonl) · [tts.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j77d/tts.log) · [j77d.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/j77d.log) · [J77.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J77.json)
- **Joint78 中间实验**：[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j78d/voice.jsonl) · [j78d.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/j78d.log)
- **TTS 探针证据**：[probe_q10/summary.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/probe_q10/summary.json) · [probe-natural1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/probe-natural1/probe_out/summary.json) · [probe-natural2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/probe-natural2/probe_out/summary.json) · [probe-natural3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/probe-natural3/probe_out/summary.json)
- **历史报告**：[REPORT-2026-1221-NX-FEISHU12-J77.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1221-NX-FEISHU12-J77.md) · [REPORT-2026-1221-NX-FEISHU12-ABC.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1221-NX-FEISHU12-ABC.md) · [TTS 同板报告](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1218-NX-tts-single-model.md) · [AGENTS.md](file:///Users/wwxq/Documents/ApxInf_December/AGENTS.md) · [devlocal/nx-eval/AGENTS.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/AGENTS.md)
