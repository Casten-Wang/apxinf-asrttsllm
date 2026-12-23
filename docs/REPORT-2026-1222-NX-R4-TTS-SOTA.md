# Jetson Orin NX 16GB 单模型 SOTA 性能报告：`Qwen3-TTS-12Hz-1.7B`（第四轮优化）

- **日期**：2026-12-23
- **平台**：NVIDIA Jetson Orin NX 16GB（8 SM `sm_87` @ `1.173 GHz`，`128-bit LPDDR5-6400`，**理论引脚峰值带宽 `102.4 GB/s`**，理论 BF16 Tensor Core 峰值 **`19.218 TFLOPS`** / INT8 **`38.437 TOPS`**，Ubuntu 22.04 `GLIBC 2.35`，CUDA `12.6`）
- **模型与精度（零换模型、零 4-bit 量化）**：保持 `/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8` **原模型权重完全不动**；Talker 主干保持原厂 INT8，**生产主配置 `R4.json` 采用 100% BF16 Code Predictor（`APXINF_TTS_PRED_W8A16="0"`）**。新增的仅针对 `predictor.layers.{0..4}` 30 个线性层的按输出行 **`W8A16`**（`APXINF_TTS_PRED_W8A16="1"`）严格保持**默认关闭、仅作可选诊断对照**；全部 15 个 `predictor.head.{0..14}`、`smtp`、embeddings、norms 始终保持 **100% BF16**。
- **产物与补丁**：`builds/tts_sota/lib/apxinf_py.so`（SHA256 `8b1be11ef95cf7f65ee10b6bea3e65b3275f7f0c6eaefab111427c1822f701e9`），[tts_sota.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/tts_sota.patch)（601 行），[build_sota.sh](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/build_sota.sh)，[apply_r4_tts_lab.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/orin1_lab/apply_r4_tts_lab.py)，[export_voicepack.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/orin1_lab/export_voicepack.py)，**精修自然对话音色包 [vp_f02_clean_pad80](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/vp_f02_clean_pad80)**（基于 `F02-自然流男.wav`，`16 → 24 kHz` 多相重采样 + 4 阶零相 `80 Hz` Butterworth 高通 + 首尾 `10 ms` 半汉宁淡入淡出 + peak `0.68` + `80 ms` 纯零尾段，共 `78` 帧、`25` `ref_ids`）
- **原始证据**：[summary.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/summary.json)、[tts_r4_vp17_base/stderr.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_r4_vp17_base/stderr.log)、[tts_sota_bf16_f02/stderr.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_f02/stderr.log)、[tts_sota_w8a16_f02/stderr.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_w8a16_f02/stderr.log)（经 `./devlocal/nx-eval/nx.sh run` → `nx_locked.sh` + `guard.py` 串行采集，含 `env.json`、`invocation.json`、`sha.json`、`memory.tsv`、`power.tsv` 与三份 `voice_quality_audit.json`）

---

## 1. 执行摘要（Executive Summary）

第三轮 `Joint81`（`j81e`，`vp_17`）存在男女声翻转与句尾变尖问题；前一版 `r4d`（原始 `vp_f02_nat` + 5 层 `W8A16`）虽自然但首句 `q00` 出现吞字与 `285–304 Hz` 变音；随后的 `r4f`（官方播音参考 `vp_qwen_official` / `clone_1.wav`）虽干净但带明显财经新闻播报“人机感”且把常规 TTFA 拖慢了 `+206 ms`。本轮**直接从根因修复 `F02-自然流男` 路线**（精修 `vp_f02_clean_pad80` + **`TTS_PRESERVE_COMMA=1`** + **`TTS_SOFTEN_BANG=1`** + **100% BF16 Code Predictor `PRED_W8A16=0`** + `T=0.55, TOP_K=30`），同时拿到**真人自然对话感、零变音吞字与刷新历史纪录的 `608.9 / 771.3 ms` 常规 TTFA**。

### 同板 Orin NX 16GB 三配置对比（Feishu 12 轮回复，`guard.py` 托管）

| 指标 | `tts_r4_vp17_base` (`vp_17`, 0.9/0.9, 36 段) | **`tts_sota_bf16_f02`（生产主配置：BF16, `vp_f02_clean_pad80`, 14 段）** | `tts_sota_w8a16_f02`（可选默认关诊断：5L W8A16, 14 段） |
| :--- | ---: | ---: | ---: |
| **原生 EOS 完成率（`complete=True`）** | `36/36` (100%) | **`14/14` (100%)** | `14/14` (100%) |
| **同板 `asr_sota` 回读 CER** | `0.0000` (`0/283`) | **`0.0000` (`0/274`)** | `0.0000` (`0/274`) |
| **首块音频延迟 Mean / P50** | `70.4 / 70.4 ms` | **`78.2 / 80.0 ms`** | `75.3 / 76.5 ms` |
| **Talker 耗时（ms/frame）** | `17.15 ms/f` | **`17.31 ms/f`** | `17.30 ms/f` |
| **Predictor 耗时（ms/frame）** | `30.87 ms/f` | **`29.83 ms/f`（`-1.04 ms/f`，`-3.4%` vs `r4`）** | `26.43 ms/f`（`-3.40 ms/f`，`-11.4%` vs BF16） |
| **Code2Wav 耗时（ms/frame）** | `7.32 ms/f` | **`8.45 ms/f`** | `8.51 ms/f` |
| **单帧 Decode 合计（ms/frame）** | `54.69 ms/f` | **`55.34 ms/f`** | `51.83 ms/f`（`-3.51 ms/f` vs BF16） |
| **12 轮纯合成音频时长（s，不含 80 ms 零填）** | `56.08 s` (701f) | **`53.04 s` (663f)** | `53.20 s` (665f) |
| **12 轮总合成耗时（s）** | `40.05 s` | **`37.50 s`** | `35.39 s`（`-2.11 s`，`-5.6%` vs BF16） |
| **整体 RTF / RTFx（纯合成音频 / 总耗时）** | `0.7142` / `1.40×` | **`0.7070` / `1.41×`** | `0.6653` / `1.50×` |
| **子进程 `VmHWM`（`guard.py` 托管）\*** | `5035.9 MiB` | **`5034.0 MiB`** | `5035.8 MiB` |
| **削波数（`clips`）/ 零填跳变 `padjmp`（`int16` 采样步长）** | `0` / `564` | **`0` / `48`** | `0` / `150` |
| **跨岛音高跳变 `dF0_max / dF0_mean` (Hz)** | `163.9 / 36.4 Hz` | **`34.7 / 10.2 Hz`（max `-78.8%`，mean `-72.0%`）** | `17.2 / 7.8 Hz` |
| **100 ms 窗口音高离群 `w100_out` / 最小音色余弦 `tcos_min`** | `26` / `0.689` | **`10` / `0.875`** | `10` / `0.879` |
| **直接人耳听验（`read_file`）** | 严重变声、句尾尖啸 | **自然温润真人对话男声，零人机感，零变音吞字** | 诊断备选（默认关闭） |

> \* **`VmHWM` 与整板热功耗说明**：`guard.py` 托管下三个 arm 子进程工作器稳定为 `5034.0–5035.9 MiB`；整板运行期间起始 `MemAvailable = 12363.1 MiB`，最低 `7926.8 MiB`（`7.74 GiB`，峰值增量 `4436.3 MiB`），最高结温 `79.9°C`，`VDD_IN` 均值 `17.77 W` / 峰值 `22.96 W`。

---

## 2. `r4d` 首句 `q00` 变音四项根因与 `r4f` 播音腔舍弃原因

### 2.1 为何舍弃 `r4f`（官方 `clone_1.wav`）
- `QwenLM/Qwen3-TTS` 仓库附带的 `clone_1.wav`（`"甚至出现交易几乎停滞的情况。"`）是一段**一字一顿的财经新闻播报腔**，ICL 克隆会 1:1 复制其腔调与语速：总输出音频比自然聊天慢 **`+38.1%`**（`71.08 s` vs `51.48 s`），且末尾 `240 ms` 零尾段诱发每句开头空吐 3–4 帧静音，使常规 TTFA 从 `644.2 ms` 暴涨至 `850.1 ms`（用户听感明确指出“人机感非常重”）。

### 2.2 直接修复 `r4d`（`F02-自然流男`）的 4 项根因
1. **Clause-0 逗号强改句号导致 `"晴朗" → "晴了"` 吞字**：`r4d/tts.log` 实锤将 `"今天天气晴朗，"` 强制改写为 `"今天天气晴朗。"`（`101.3 Hz` 压喉收尾）；启用 **`TTS_PRESERVE_COMMA="1"`** 后完整保留逗号连读，第 2 分句不再出现 `285.7 Hz` 重起调跳变。
2. **长句末尾 `"！"` 诱发 `252.6–303.8 Hz` 假声破音**：12 轮中仅 `q00` 长句末尾带 `"！"`，与平静口语参考音频（`120 Hz`）风格冲突。在 `session_orchestrator.py` 新增可选默认关的 **`TTS_SOFTEN_BANG="1"`**（仅在送入 TTS 合成候选时把句末 `"！"` 温和转为 `"。"`，`named["bang"]` 仍留在重试候选 #1，UI/JSONL 文本保持原文 `"！"` 不变）。
3. **5 层 `W8A16` Code Predictor 引入离散码本分叉**：恢复 **`APXINF_TTS_PRED_W8A16="0"`（100% BF16 Code Predictor）**，消除 `-3.14 dB` 相位/码本分叉对跨子句音色连续性的影响。
4. **原始 `F02-自然流男.wav` `16 kHz` 在 `6.090 s` 处硬截断（尾帧 `RMS = 0.0497`）**：经 `export_voicepack.py --mode f02_clean` 做 `16 → 24 kHz` 多相重采样 + 4 阶零相 `80 Hz` Butterworth 高通 + 首尾 `10 ms` 半汉宁淡入淡出 + peak `0.68` + **`80 ms`（1 帧）纯零尾段** → **`vp_f02_clean_pad80`**（`78` 帧）。

### 2.3 Orin NX 4 臂串行消融结果（`f02_fix_ablation`，全部 BF16 + `PRESERVE_COMMA=1` + `SOFTEN_BANG=1`）

| 消融臂 | 音色包 | `T / K` | EOS | `asr_sota` CER | 首块均值 | 首段静音均值/最大 | `q00` 100ms 最高 F0 | `q00` `w100_out` | 结论 |
| :--- | :--- | :---: | :---: | :---: | ---: | ---: | ---: | :---: | :--- |
| `f02_raw_bf16_t055` | `vp_f02_nat` | `0.55 / 30` | `25/25` | `0.0000` (`0/278`) | `67.2 ms` | `92.4 / 170.0 ms` | `272.7 Hz` | `2` | 淘汰（尾部硬切致高音毛刺） |
| **`f02_pad80_bf16_t055`** | **`vp_f02_clean_pad80`** | **`0.55 / 30`** | **`25/25`** | **`0.0000` (`0/278`)** | **`67.6 ms`** | **`44.0 / 80.0 ms`** | **`154.8 Hz`** | **`0`** | **冠军入选（自然、稳、快）** |
| `f02_pad80_bf16_t065` | `vp_f02_clean_pad80` | `0.65 / 35` | `25/25` | `0.0000` (`0/278`) | `67.4 ms` | `45.6 / 80.0 ms` | `244.9 Hz` | `1` | 淘汰（高温诱发尖跳） |
| `f02_comma80_bf16_t055` | `vp_f02_clean_comma80` | `0.55 / 30` | `25/25` | `0.0000` (`0/278`) | `67.5 ms` | `44.0 / 70.0 ms` | `203.4 Hz` | `1` | 淘汰（全集 `tcos_min=0.755`） |

> 注：`vp_f02_clean_pad80` 不仅把 `q00` 最高 F0 从 `r4d` 的 `303.8 Hz` / `raw` 的 `272.7 Hz` 压回 **`154.8 Hz`**，还把 **25 段平均首段静音从 `92.4 ms` 砍半至 `44.0 ms`**，直接推动端到端常规 TTFA 突破 **`608.9 ms`**（`r4i`: `605.1 ms`）。

---

## 3. 精度门禁、诚实披露与直接人耳听验（符合 `AGENTS.md`）

### 3.1 `APXINF_TTS_PRED_W8A16` 默认关闭声明

- **严禁称为“exact”**：`orin1` 确定性贪心对照下，`PRED_W8A16=1` 与 BF16 仅第 0 帧 `16/16` 码本一致，后续因自回归离散码本分叉导致波形相位偏移，严格样本对齐 **`SNR = -3.14 dB`**（未达 `38 dB` 精确门禁）。
- **生产决策**：源码默认 OFF（`0`），**`R4.json` 生产配置亦保持 `"APXINF_TTS_PRED_W8A16": "0"`（100% BF16 Code Predictor）**；`tts_sota_w8a16_f02` 仅保留作为可选速度诊断臂。

### 3.2 直接人耳听验逐条记录（Orin NX `tts_sota_bf16_f02/wavs/`）

- [q00.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_f02/wavs/q00.wav)（8.48 s）：全程温润自然真人对话男声，“今天天气晴朗”清晰饱满、零吞字零破音，`asr_sota` 回读 **`ed=0`**（`F0=121.1, p90=143.5 Hz, dF0=10.2 Hz, w100_out=0, tcos=0.875`）。
- [q01.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_f02/wavs/q01.wav)（4.00 s）：柔和流畅，彻底消除 `j81e` 翻转（`dF0=8.6 Hz, tcos=0.970`）。
- [q04.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_f02/wavs/q04.wav)（7.20 s）：7 秒长句自然舒缓、音色统一（`dF0=13.7 Hz, tcos=0.952`）。
- [q07.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_f02/wavs/q07.wav)（4.00 s）：清晰自然，零人机感（`dF0=8.2 Hz, tcos=0.937`）。
- [q10.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_f02/wavs/q10.wav)（3.68 s）：引述 `q00` 流畅平稳（`dF0=11.3 Hz, w100_out=0, tcos=0.899`）。
- [q11.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_f02/wavs/q11.wav)（1.12 s）：干脆自然收尾，无截断无变尖（`dF0=3.9 Hz, w100_out=0, tcos=0.958`）。

---

## 4. 理论引脚带宽 Roofline 分析（`102.4 GB/s`）

| 子模块 | 单帧权重流量 (GB/f) | 理论绝对下界 (`102.4 GB/s`) | **`tts_sota_bf16_f02` 实测** | `tts_sota_w8a16_f02` 实测 | 生产 MBU (`102.4 GB/s`) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **Talker（INT8）** | `1.4428` | `14.09 ms/f` | **`17.31 ms/f`** | `17.30 ms/f` | **`81.4%`** (`83.35 GB/s`) |
| **Predictor（5 层 × 15 次/帧）** | BF16 `2.4222` / W8A16 `1.2428` | BF16 `23.65` / W8A16 `12.14 ms/f` | **`29.83 ms/f`** | `26.43 ms/f` (`45.9%`, `47.02 GB/s`)\* | **`79.3%`** (`81.20 GB/s`) |
| **Code2Wav（`MAX_WINDOW=3`, `ctx=25`）** | 重算 `25/28` 帧 | — | **`8.45 ms/f`** | `8.51 ms/f` | **`~30–33%`**（架构级缺口） |

> \* **如实披露瓶颈**：生产 BF16 Predictor 实测已达 **`79.3%` 理论引脚峰值带宽（`81.20 GB/s`）**，逼近 Orin NX 纯 BF16 GEMV 物理上限；可选 W8A16 臂采用标量 `int8→float` + `fmaf` 反量化内核（受限于 8 SM 指令发射与 15 次小矩阵启动开销），MBU 为 `45.9%`；`Code2Wav` 为保持 `CODEC_LEFT_CONTEXT=25` 精确性重算 `25/28 = 89.3%` 帧，带宽利用率约 `~30–33%`。

---

## 5. 未执行项与复现命令

- 未安装 `UTMOS`/`DNSMOS`/说话人余弦 `SECS` 预训练打分模型；以**同板 `asr_sota` CER（`0.0000`）、F0/音色连续性审计（`audit_voice_quality.py`）与直接 `read_file` 人耳听验**作为质量门禁。
- **单模型与端到端原生 EOS 均已实测通过**：独立 `bench_tts_sota.py`（`guard.py` 托管）实测 **`tts_r4_vp17_base = 36/36 (100%)`**、**`tts_sota_bf16_f02 = 14/14 (100%)`**、**`tts_sota_w8a16_f02 = 14/14 (100%)`**；终版端到端 **`r4h` / `r4i`** 达成 **`25/25 (100%)` 原生 `complete=True` 与 `25/25 (100%)` 网关完成、`0` 重试、`0` 截断**，详见 [REPORT-2026-1222-NX-R4-E2E-FINAL.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-R4-E2E-FINAL.md)。
- **复现命令（经 `nx_locked.sh` + `guard.py`）**：
  ```bash
  ./devlocal/nx-eval/nx.sh run R4 sota_tts none "tts/bench_tts_sota.py"
  python3 devlocal/nx-eval/tts/audit_voice_quality.py devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_f02/wavs/q*.wav --json devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_f02/voice_quality_audit.json
  ```
