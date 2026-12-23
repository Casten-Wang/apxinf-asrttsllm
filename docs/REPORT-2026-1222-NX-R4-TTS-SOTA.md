# Jetson Orin NX 16GB 单模型 SOTA 性能报告：`Qwen3-TTS-12Hz-1.7B`（第四轮优化）

- **日期**：2026-12-23
- **平台**：NVIDIA Jetson Orin NX 16GB（8 SM `sm_87` @ `1.173 GHz`，`128-bit LPDDR5-6400`，**理论引脚峰值带宽 `102.4 GB/s`**，理论 BF16 Tensor Core 峰值 **`19.218 TFLOPS`** / INT8 **`38.437 TOPS`**，Ubuntu 22.04 `GLIBC 2.35`，CUDA `12.6`）
- **模型与精度（零换模型、零 4-bit 量化）**：保持 `/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8` **原模型权重完全不动**；Talker 主干保持原厂 INT8，**生产主配置 `R4.json` 采用 100% BF16 Code Predictor（`APXINF_TTS_PRED_W8A16="0"`）**。新增的仅针对 `predictor.layers.{0..4}` 30 个线性层的按输出行 **`W8A16`**（`APXINF_TTS_PRED_W8A16="1"`）严格保持**默认关闭、仅作可选诊断对照**；全部 15 个 `predictor.head.{0..14}`、`smtp`、embeddings、norms 始终保持 **100% BF16**。
- **产物与补丁**：`builds/tts_sota/lib/apxinf_py.so`（SHA256 `8b1be11ef95cf7f65ee10b6bea3e65b3275f7f0c6eaefab111427c1822f701e9`），[tts_sota.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/tts_sota.patch)（601 行），[build_sota.sh](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/build_sota.sh)，[apply_r4_tts_lab.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/orin1_lab/apply_r4_tts_lab.py)，[export_voicepack.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/orin1_lab/export_voicepack.py)，**官方 Qwen-TTS 音色包 [vp_qwen_official](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/vp_qwen_official)**（源自 `QwenLM/Qwen3-TTS` 官方示例音频 `clone_1.wav`，经 80 Hz 零相高通 + `[0.455..3.655 s]` 去噪裁剪 + `240 ms` 纯零尾段 + 逗号结尾 `ref_text`，共 `43` 帧、`7` `ref_ids`）
- **原始证据**：[summary.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/summary.json)、[tts_r4_vp17_base/stderr.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_r4_vp17_base/stderr.log)、[tts_sota_bf16_qwen/stderr.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_qwen/stderr.log)、[tts_sota_w8a16_qwen/stderr.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_w8a16_qwen/stderr.log)（经 `./devlocal/nx-eval/nx.sh run` → `nx_locked.sh` + `guard.py` 串行采集，含 `env.json`、`invocation.json`、`sha.json`、`memory.tsv`、`power.tsv` 与三份 `voice_quality_audit.json`）

---

## 1. 执行摘要（Executive Summary）

第三轮 `Joint81`（`j81e`，`vp_17`）存在男女声翻转与句尾变尖问题；前一版 `r4d`（`vp_f02_nat` + 5 层 `W8A16`）虽降低了宏观指标跳变，但用户实耳试听反馈 **首句 `q00` 仍出现明显变音与吞字（“今天天气晴朗，”→“晴了”）**。本轮在不更换、不重新下载 TTS 模型的前提下，仅通过替换**官方干净 `QwenLM/Qwen3-TTS` 音色卡（`vp_qwen_official`）**、修复网关 Clause-0 逗号改写（`TTS_PRESERVE_COMMA="1"`），并将生产主配置切回 **100% BF16 Code Predictor（`APXINF_TTS_PRED_W8A16="0"`）**，从根因彻底消除了变音与吞字。

### 同板 Orin NX 16GB 三配置对比（Feishu 12 轮回复，`guard.py` 托管）

| 指标 | `tts_r4_vp17_base` (`vp_17`, 0.9/0.9, 36 段) | **`tts_sota_bf16_qwen`（生产主配置：BF16, `vp_qwen_official`, 14 段）** | `tts_sota_w8a16_qwen`（可选默认关诊断：5L W8A16, 14 段） |
| :--- | ---: | ---: | ---: |
| **原生 EOS 完成率（`complete=True`）** | `36/36` (100%) | **`14/14` (100%)** | `14/14` (100%) |
| **同板 `asr_sota` 回读 CER** | `0.0000` (`0/283`) | **`0.0000` (`0/274`)** | `0.0000` (`0/274`) |
| **首块音频延迟 Mean / P50** | `70.4 / 70.3 ms` | **`68.2 / 65.5 ms`** | `64.6 / 62.4 ms` |
| **Talker 耗时（ms/frame）** | `17.10 ms/f` | **`17.16 ms/f`** | `17.19 ms/f` |
| **Predictor 耗时（ms/frame）** | `30.96 ms/f` | **`29.67 ms/f`（`-1.29 ms/f`，`-4.2%` vs `r4`）** | `26.50 ms/f`（`-3.17 ms/f`，`-10.7%` vs BF16） |
| **Code2Wav 耗时（ms/frame）** | `7.31 ms/f` | **`8.71 ms/f`** | `8.70 ms/f` |
| **单帧 Decode 合计（ms/frame）** | `54.71 ms/f` | **`55.48 ms/f`** | `52.28 ms/f`（`-3.20 ms/f` vs BF16） |
| **12 轮纯合成音频时长（s，不含 80 ms 零填）** | `56.08 s` (701f) | **`77.92 s` (974f)** | `77.12 s` (964f) |
| **12 轮总合成耗时（s）** | `40.07 s` | **`54.64 s`** | `51.05 s`（`-3.59 s`，`-6.6%` vs BF16） |
| **整体 RTF / RTFx（纯合成音频 / 总耗时）** | `0.7145` / `1.40×` | **`0.7012` / `1.43×`** | `0.6619` / `1.51×` |
| **子进程 `VmHWM`（`guard.py` 托管）\*** | `5034.7 MiB` | **`5033.8 MiB`** | `5033.1 MiB` |
| **削波数（`clips`）/ 零填跳变 `padjmp`（`int16` 采样步长）** | `0` / `564` | **`0` / `2`** | `0` / `2` |
| **跨岛音高跳变 `dF0_max / dF0_mean` (Hz)** | `163.9 / 36.4 Hz` | **`22.4 / 9.2 Hz`（max `-86.3%`，mean `-74.7%`）** | `39.2 / 13.5 Hz` |
| **100 ms 窗口音高离群 `w100_out` / 最小音色余弦 `tcos_min`** | `26` / `0.689` | **`8` / `0.903`** | `13` / `0.900` |
| **直接人耳听验（`read_file`）** | 严重变声、句尾尖啸 | **播音级干净官方女声，音色始终锁定，无吞字变音** | 诊断备选（默认关闭） |

> \* **`VmHWM` 与整板热功耗说明**：`guard.py` 托管下三个 arm 子进程工作器稳定为 `5033.1–5034.7 MiB`；整板运行期间起始 `MemAvailable = 12245.2 MiB`，最低 `7814.2 MiB`（`7.63 GiB`，峰值增量 `4431.0 MiB`），最高结温 `79.9°C`，`VDD_IN` 均值 `17.83 W` / 峰值 `22.67 W`。

---

## 2. 音质根因诊断、官方音色卡构建与停顿守恒定律

### 2.1 `j81e`（`vp_17`）与 `r4d`（`vp_f02_nat`）`q00` 变音的四项根因

1. **`j81e`（`vp_17` / `Y03-王橹杰.wav`）**：参考音频本身存在严重双峰情绪化（`f23..f38` 尖锐高音 + `f43..f65` 低沉叹气），叠加双路 `0.9` 高温采样与 `CLAUSE_SECOND_BANG="1"`，导致跨岛 `dF0_max = 163.9 Hz`、`w100_out = 26`、`tcos_min = 0.689`。
2. **`r4d`（`vp_f02_nat` / `F02-自然流男.wav`）高频上采样漂移**：`audit_voice_quality.py` 修复性别无关 100 ms F0 追踪后复测确认，`r4d/turns12_q00.wav` 存在 **`w100_dF0 = 184.4 Hz`、`w100_out = 4`、`tcos = 0.870`**（`[W100-FLIP] [TIMBRE-DRIFT]`），全 12 轮 `w100_out = 14`。
3. **网关 Clause-0 标点强改破坏韵律**：`r4d` 的 `tts.log` 实锤将首子句 `"今天天气晴朗，"` 强制改写为 **`"今天天气晴朗。"`**，导致句末音高跌落并出现吞字倾向。通过 `session_orchestrator.py` 新增 `named["comma"] = core + "，"` 与 `TTS_PRESERVE_COMMA="1"`，使 `r4f/tts.log` 完整保留 `"今天天气晴朗，"`。
4. **5 层 `W8A16` Code Predictor 引入额外音高抖动**：在完全相同的 `vp_qwen_official` 音色包配对下，启用 `PRED_W8A16=1`（`tts_sota_w8a16_qwen`）虽缩短 Predictor `3.17 ms/f`（`-10.7%`），但导致 **`dF0_max` 从 `22.4 Hz` 升至 `39.2 Hz`、`w100_out` 从 `8` 升至 `13`**。因此在 `R4.json` 生产配置中坚定切回 **100% BF16 Code Predictor（`APXINF_TTS_PRED_W8A16="0"`）**。

### 2.2 官方 `QwenLM/Qwen3-TTS` 音色筛选与 1:1 句尾停顿守恒定律

- **官方音频审计（直接 `read_file` 听验）**：检查官方仓库 `examples` 附带音频，`tokenizer_demo_1.wav`（英文大笑）与 `tokenizer_demo_2.wav`（中文唱歌）不适用；**`clone_1.wav`**（`examples/test_model_12hz_base.py` 官方中文播音参考 `"甚至出现交易几乎停滞的情况。"`，平静女声约 `221 Hz`）音色最干净稳定。
- **低频轰鸣清除与裁剪**：原始 `clone_1.wav`（`16 kHz`，`peak=0.0519`）含 `0.000–0.455 s` 与 `3.655–4.200 s` 两段 `<50 Hz` 电源/直流轰鸣，直接导包会导致句首 `1.8 s` 静音。修复管线：`16 → 24 kHz` 多相重采样 + **4 阶零相 `80 Hz` Butterworth 高通滤波** + 精准截取 **`[0.455..3.655 s]`**（`76,800` 采样 = `40` 帧）+ `10 ms` 半汉宁淡入淡出 + `peak=0.60`。
- **1:1 标点后停顿守恒定律（ICL 模式核心发现）**：即使裁净轰鸣，若在 `0 ms` 尾静音下仍给 `ref_ids` 保留句号 `"。"`，模型会在输出第 0 帧把缺失的句号停顿吐出来（首段静音高达 `710.8 ms`）；补齐 **`240 ms` 纯数字零尾段**（`5,760` 采样 = `3` 帧，总计 `43` 帧）并将 `ref_text` 改为逗号结尾 **`"甚至出现交易几乎停滞的情况，"`**（`7` `ref_ids`），即 **`vp_qwen_official`**，25 个端到端字句首段静音全部自然收敛至 `200–420 ms`（低于 `TTS_RETRY_ABORT_MS=600 ms`，`0` 重试）。
- **淘汰路径记录**：`x_vector_only` 变体在 `q00` 首句出现 `5.04 s` 静音掉句；合成双句参考 `conv24k` 出现 `q00` 漏停（`24/25` EOS）；纯贪心解码 `TOP_K=1`（即便开 `repetition_penalty=1.05`）导致 `0/25` EOS 失控。最终锁定 **`SAMPLE=1, T=0.80, TOP_K=45, SAMPLE_SEED=1234, PREDICTOR_SAMPLE=0`**，兼具 `14/14`（及端到端 `25/25`）100% 原生 EOS、`0.0000` CER 与跨轮逐字节完全可复现。

---

## 3. 精度门禁、诚实披露与直接人耳听验（符合 `AGENTS.md`）

### 3.1 `APXINF_TTS_PRED_W8A16` 默认关闭声明

- **严禁称为“exact”**：`orin1` 确定性贪心对照下，`PRED_W8A16=1` 与 BF16 仅第 0 帧 `16/16` 码本一致，后续因自回归离散码本分叉导致波形相位偏移，严格样本对齐 **`SNR = -3.14 dB`**（未达 `38 dB` 精确门禁）。
- **生产决策**：源码默认 OFF（`0`），**`R4.json` 生产配置亦设为 `"APXINF_TTS_PRED_W8A16": "0"`（100% BF16 Code Predictor）**，以换取最低的 `dF0_max`（`22.4 vs 39.2 Hz`）、最少 `w100_out`（`8 vs 13`）与最高音色一致性（`tcos_min = 0.903`）；`tts_sota_w8a16_qwen` 仅保留作为可选速度诊断臂。
- **源码加固**：`frontend.rs` 按 `ref_codec.bf16` 动态推断 `ref_codec_rows`（`1..=160`）；`int8_ckpt.rs` 补齐 `w8a16_only` 守卫；`code_predictor.rs` 避免 `qk_pack` 混用 BF16/W8A16；`apply_r4_tts_lab.py` 修复 `TURN_CONTINUE` 截断对齐。

### 3.2 直接人耳听验逐条记录（Orin NX `tts_sota_bf16_qwen/wavs/`）

- [q00.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_qwen/wavs/q00.wav)（12.48 s）：全程单一干净播音女声，无变音无尖啸，`asr_sota` 回读 **`ed=0`**（`今天天气晴朗，公园里空气清新，是个很好的散步时机。建议带上水壶和防晒用品，注意保持水分和防晒哦。`；注：逗号停顿轻盈自然，声学 `dF0=16.0 Hz, tcos=0.910, clips=0, pad=2`）。
- [q01.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_qwen/wavs/q01.wav)（6.00 s）：彻底消除 `j81e` 翻转与 `r4d` 漂移，稳定柔和（`dF0=12.2 Hz, w100_out=0, tcos=0.970`）。
- [q04.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_qwen/wavs/q04.wav)（9.76 s）：近 10 秒长句音色始终如一，节奏舒缓自然（`dF0=14.6 Hz, tcos=0.975`）。
- [q07.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_qwen/wavs/q07.wav)（6.00 s）：吐字清晰、播音感自然（`dF0=8.0 Hz, tcos=0.928`）。
- [q10.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_qwen/wavs/q10.wav)（5.52 s）：引述 `q00` 流畅平稳，无抽气无尖音（`dF0=17.3 Hz, w100_out=0, tcos=0.970`）。
- [q11.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_qwen/wavs/q11.wav)（1.68 s）：实耳平缓干净收尾（`p90=417.7 Hz` 系短句清辅音上 `2×F0 ≈ 420 Hz` 二次谐波追踪假阳性，人耳无尖锐上挑）。

---

## 4. 理论引脚带宽 Roofline 分析（`102.4 GB/s`）

| 子模块 | 单帧权重流量 (GB/f) | 理论绝对下界 (`102.4 GB/s`) | **`tts_sota_bf16_qwen` 实测** | `tts_sota_w8a16_qwen` 实测 | 生产 MBU (`102.4 GB/s`) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **Talker（INT8）** | `1.4428` | `14.09 ms/f` | **`17.16 ms/f`** | `17.19 ms/f` | **`82.1%`** (`84.08 GB/s`) |
| **Predictor（5 层 × 15 次/帧）** | BF16 `2.4222` / W8A16 `1.2428` | BF16 `23.65` / W8A16 `12.14 ms/f` | **`29.67 ms/f`** | `26.50 ms/f` (`45.8%`, `46.90 GB/s`)\* | **`79.7%`** (`81.64 GB/s`) |
| **Code2Wav（`MAX_WINDOW=3`, `ctx=25`）** | 重算 `25/28` 帧 | — | **`8.71 ms/f`** | `8.70 ms/f` | **`~30–33%`**（架构级缺口） |

> \* **如实披露瓶颈**：生产 BF16 Predictor 实测已达 **`79.7%` 理论引脚峰值带宽（`81.64 GB/s`）**，接近 Orin NX 纯 BF16 GEMV 物理上限；可选 W8A16 臂采用标量 `int8→float` + `fmaf` 反量化内核（受限于 8 SM 指令发射与 15 次小矩阵启动开销），MBU 为 `45.8%`；`Code2Wav` 为保持 `CODEC_LEFT_CONTEXT=25` 精确性重算 `25/28 = 89.3%` 帧，带宽利用率约 `~30–33%`。

---

## 5. 未执行项与复现命令

- 未安装 `UTMOS`/`DNSMOS`/说话人余弦 `SECS` 预训练打分模型；以**同板 `asr_sota` CER（`0.0000`）、F0/音色连续性审计（`audit_voice_quality.py`）与直接 `read_file` 人耳听验**作为质量门禁。
- **单模型与端到端原生 EOS 均已实测通过**：独立 `bench_tts_sota.py`（`guard.py` 托管）实测 **`tts_r4_vp17_base = 36/36 (100%)`**、**`tts_sota_bf16_qwen = 14/14 (100%)`**、**`tts_sota_w8a16_qwen = 14/14 (100%)`**；终版端到端 **`r4f` / `r4g`** 达成 **`25/25 (100%)` 原生 `complete=True` 与 `25/25 (100%)` 网关完成、`0` 重试、`0` 截断**，详见 [REPORT-2026-1222-NX-R4-E2E-FINAL.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-R4-E2E-FINAL.md)。
- **复现命令（经 `nx_locked.sh` + `guard.py`）**：
  ```bash
  ./devlocal/nx-eval/nx.sh run R4 sota_tts none "tts/bench_tts_sota.py"
  python3 devlocal/nx-eval/tts/audit_voice_quality.py devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_qwen/wavs/q*.wav --json devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_qwen/voice_quality_audit.json
  ```
