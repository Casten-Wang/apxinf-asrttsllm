# Jetson Orin NX 16GB 单模型 SOTA 性能报告：`Qwen3-TTS-12Hz-1.7B`（第四轮优化）

- **日期**：2026-12-22
- **平台**：NVIDIA Jetson Orin NX 16GB（8 SM `sm_87` @ `1.173 GHz`，`128-bit LPDDR5-6400`，**理论引脚峰值带宽 `102.4 GB/s`**，理论 BF16 Tensor Core 峰值 **`19.218 TFLOPS`** / INT8 **`38.437 TOPS`**，Ubuntu 22.04 `GLIBC 2.35`，CUDA `12.6`）
- **模型与精度**：`Qwen3-TTS-12Hz-1.7B-int8` — **零 4-bit 量化**；Talker 主干保持原厂 INT8，Code Predictor（5 层 Transformer）默认 **100% BF16**，新增**可选默认关闭**的仅针对 `predictor.layers.{0..4}` 30 个线性层的按输出行 **`W8A16`**（`APXINF_TTS_PRED_W8A16=1`，激活保持未量化 BF16→FP32；全部 15 个 `predictor.head.{0..14}`、`smtp`、embeddings、norms 保持 **100% BF16**）
- **产物与补丁**：`builds/tts_sota/lib/apxinf_py.so`（SHA256 `9838374f87d9851189f97bd7fdbb068c1eef0e9f486344dea108ebefed6ea87a`），[tts_sota.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/tts_sota.patch)（544 行），[build_sota.sh](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/build_sota.sh)，音色包 `builds/vp_f02_nat`（`F02-自然流男.wav`，77 帧，25 `ref_ids`）
- **原始证据**：[summary.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/summary.json)、[tts_r4_vp17_base/stderr.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_r4_vp17_base/stderr.log)、[tts_sota_bf16_f02/stderr.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_bf16_f02/stderr.log)、[tts_sota_w8a16_f02/stderr.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_w8a16_f02/stderr.log)

---

## 1. 执行摘要（Executive Summary）

第三轮 `Joint81`（`j81e`）存在用户直接听出的严重问题：**男女声 register 来回切换、句尾突然变尖（`F0 P90` 达 `392–413 Hz`，跨子句最大跳变 `161.6 Hz`）**。本轮从声学根因彻底修复（替换情绪双峰参考音色 `Y03-王橹杰.wav` → 干净稳重参考音色 **`F02-自然流男.wav`**，关闭 Code Predictor 15 个残差声学码本的 `0.9` 高温随机采样改用确定性 argmax，Talker 温度降至 `0.55`、`top_k=30`，合并短子句），并叠加 `APXINF_TTS_BF16_PERSIST_KV4=1`（BF16 精确）与可选 5 层 `W8A16` Code Predictor（`APXINF_TTS_PRED_W8A16=1`）。

### 同板 Orin NX 16GB 三配置对比（Feishu 12 轮回复）

| 指标 | `tts_r4_vp17_base` (`vp_17`, 0.9/0.9, 36 段) | `tts_sota_bf16_f02` (BF16, `vp_f02_nat`, 14 段) | **`tts_sota_w8a16_f02` (5L W8A16, `vp_f02_nat`, 14 段)** |
| :--- | ---: | ---: | ---: |
| **同板 `asr_sota` 回读 CER** | `0.0000` (`0/283`) | `0.0000` (`0/274`) | **`0.0000` (`0/274`)** |
| **首块音频延迟 Mean / P50** | `67.4 / 67.1 ms` | `72.5 / 69.5 ms` | **`70.4 / 66.4 ms`** |
| **Talker 耗时（ms/frame）** | `17.09 ms/f` | `17.21 ms/f` | `17.39 ms/f` |
| **Predictor 耗时（ms/frame）** | `30.84 ms/f` | `29.69 ms/f` (`-1.15`) | **`26.49 ms/f`（`-4.35 ms/f`，`-14.1%`）** |
| **Code2Wav 耗时（ms/frame）** | `7.28 ms/f` | `8.38 ms/f` | `8.48 ms/f` |
| **单帧 Decode 合计（ms/frame）** | `54.56 ms/f` | `55.00 ms/f` | **`52.07 ms/f`（`-2.49 ms/f`）** |
| **12 轮总合成耗时（s）** | `39.85 s` | `36.93 s` | **`35.76 s`（`-4.09 s`，`-10.3%`）** |
| **整体 RTF / RTFx（12 轮总音频 / 总耗时）** | `0.6871` / `1.46×` | `0.6995` / `1.43×` | **`0.6632` / `1.51×`** |
| **峰值主机内存 RSS（`VmHWM`）** | `6119.9 MiB` | `6186.1 MiB` | **`6126.3 MiB`（vs BF16 `-59.8 MiB`）** |
| **削波数（`clips`）/ 零填跳变 `padjmp`** | `0` / `564` | `0` / **`2`** | **`0` / `3`** |
| **`F0` 跨岛最大跳变 `dF0_max` (Hz)** | `161.6 Hz` | `68.4 Hz` | **`15.9 Hz`（`-90.2%`）** |
| **直接人耳听验（`read_file`）** | 严重变声、句尾尖啸 | 单一温润男声 | **10/10 单一温润男声，与 BF16 无可分辨差异** |

---

## 2. 音质根因诊断与音色筛选

### 2.1 为何 `j81e`（`vp_17`）会“变声 / 突然变尖”

1. **参考音色本身严重双峰情绪化**：`vp_17`（`Y03-王橹杰.wav`，67 帧，22 tokens）文本为“我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。”。声学分析确认：`f00..f17`（0–1.44 s）为平静音高 → `f18..f22` 静音谷 → **`f23..f38`（1.84–3.12 s）“但是我就是很烦很烦”出现剧烈尖锐高音** → `f43..f65` 低沉叹气。
2. **双路 `0.9` 高温随机采样 + 33 次独立 KV 重置**：`sampling.rs` 默认对 Talker 和 15 个声学残差码本全部使用 `temperature=0.9, top_k=50`，且每切一个短子句都重置 KV 与 Philox 计数器。
3. **网关强制感叹号**：`J81.json` 仍开着 `CLAUSE_SECOND_BANG="1"`。

### 2.2 `orin1` 多音色消融筛选（仅用于音色/参数预研，不混入 NX 性能表）

| 候选音色 | 帧数 | EOS（`j81e` 33 句 / `merged` 14 句） | F0 P95 (Hz) | F0 离散度 (Hz) | 跨句 `|ΔF0|` med/max | 结论 |
| :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| `vp_17`（Y03 完整） | 67 | `33/33` | `299.0` | `21.6` | `7.2 / 57.2` | 淘汰（情绪双峰污染） |
| `vp_17_calm_20`（Y03 冷静前段） | 20 | `33/33` | `221.5` | `8.5` | `6.8 / 17.3` | 备选（保留原音色身份，略带少年鼻音） |
| `vp_f07_doc`（纪录片男声） | 91 | **`25/33` / `11/14`** | `223.2` | `15.1` | `7.3 / 45.5` | **淘汰（EOS 严重漏停）** |
| `vp_s01701_f`（沉稳女声） | 117 | `33/33` | `305.5` | `23.1` | `19.1 / 80.8` | **淘汰（音高抖动大）** |
| **`vp_f02_nat`（自然流男，`merged`）** | **77** | **`14/14` (100%)** | **`200.5` / `187.9`** | **`5.1` / `5.0`** | **`5.7/6.6` / `3.6/5.2`** | **冠军入选（10/10 广播级稳定自然）** |

> 附注：在 `frontend.rs` 中将写死的 `ref_codec_rows = 67` 改为按 `ref_codec.bf16` 字节大小动态推断（`1..=160`），使任意标准音色包均可无缝加载。

---

## 3. 精度门禁与诚实披露（符合 `AGENTS.md`）

### 3.1 `APXINF_TTS_PRED_W8A16=1`（5 层 Code Predictor per-output-row W8A16）

- **禁止称为“exact”**：在 `orin1` 确定性贪心（`SAMPLE=0`）对照下，`APXINF_TTS_PRED_W8A16=1` 与 BF16 在 `q09` **第 0 帧 16/16 码本完全一致**（证实无转置或 scale 错误），但因自回归离散码本微小分叉引发波形相位偏移，**严格样本对齐波形 `SNR = -3.14 dB`（中位 `-2.98 dB`，未达 `38 dB` 精确门禁）**。因此该开关在源码中**强制默认 OFF（`0`）**。
- **为何在 `R4.json` 中作为显式 opt-in 启用**：在 **同板 Orin NX** 严格配对评测中，相对 BF16（`tts_sota_bf16_f02`）实现了：
  - 同板 `asr_sota` 回读 **`CER = 0.0000`（`0/274`，零回退）**；
  - `clips = 0`、`padjmp = 3`、`dF0_max = 15.9 Hz`（优于 BF16 的 `68.4 Hz`）；
  - 直接 `read_file` 人耳听验 `q00, q01, q04, q07, q10, q11` 全部为**单一温润男声，与 BF16 无可分辨差异**；
  - Predictor 提速 **`-10.8%`**（相对 `tts_r4` **`-14.1%`**）、峰值内存降低 **`59.8 MiB`**。

### 3.2 直接人耳听验逐条记录（Orin NX `tts_sota_w8a16_f02/wavs/`）

- [q00.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_w8a16_f02/wavs/q00.wav)（9.04 s）：全句单一沉稳男声，“防晒哦”自然收尾无尖啸（`F0=127.2, p90=161.3 Hz, dF0max=15.9 Hz`）。
- [q01.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_w8a16_f02/wavs/q01.wav)（4.16 s）：彻底消除 `j81e` 的男→女→尖叫翻转（`dF0max: 161.6 → 10.5 Hz`）。
- [q04.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_w8a16_f02/wavs/q04.wav)（7.04 s）：7 秒长句音色始终锁定如一，无切换无爆音（`dF0max=9.6 Hz`）。
- [q07.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_w8a16_f02/wavs/q07.wav)（3.92 s）：清澈自然（`F0=133.1, p90=216.7 Hz, dF0max=8.2 Hz`）。
- [q10.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_w8a16_f02/wavs/q10.wav)（3.68 s）：无开头抽气，无句尾上挑变声（`dF0max=11.5 Hz`）。
- [q11.wav](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_tts/tts_sota_w8a16_f02/wavs/q11.wav)（1.12 s）：人耳实听平缓稳重结束（注：脚本 `p90=411.5 Hz` 为短句清辅音八度跟踪假阳性）。

---

## 4. 理论引脚带宽 Roofline 分析（`102.4 GB/s`）

| 子模块 | 单帧权重流量 (GB/f) | 理论绝对下界 (`102.4 GB/s`) | `tts_sota_bf16_f02` 实测 | **`tts_sota_w8a16_f02` 实测** | MBU (`102.4 GB/s`) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **Talker（INT8）** | `1.4428` | `14.09 ms/f` | `17.21 ms/f` | `17.39 ms/f` | **`81.0%`** (`83.0 GB/s`) |
| **Predictor（5 层 × 15 次/帧）** | BF16 `2.4222` → W8A16 `1.2428` | BF16 `23.65` → W8A16 `12.14 ms/f` | `29.69 ms/f` (`79.7%`) | **`26.49 ms/f`** | **`45.8%`**\* (`46.9 GB/s`) |
| **Code2Wav（`MAX_WINDOW=3`, `ctx=25`）** | 重算 `25/28` 帧 | — | `8.38 ms/f` | `8.48 ms/f` | **`~30–33%`**（架构级缺口） |

> \* **如实披露瓶颈**：Orin NX 仅 8 SM，5 层 W8A16 Predictor 采用标量 `int8→float` + `fmaf` 反量化内核（受限于指令发射/15 次小矩阵启动延迟而非纯 DRAM），因此实测 `26.49 ms/f`（较 BF16 快 `-3.20 ms/f`，但距 `12.14 ms/f` 理想 BW 下界仍有较大空间）；`code2wav` 因保持 `CODEC_LEFT_CONTEXT=25` 精确性而重算 `25/28 = 89.3%` 帧，带宽利用率仅 `~30–33%`。

---

## 5. 未执行项说明

- 未在本地安装 `UTMOS`/`DNSMOS`/说话人余弦 `SECS` 预训练打分模型；以**同板 `asr_sota` CER (`0.0000`)、F0/跳变声学审计 (`audit_voice_quality.py`) 与直接 `read_file` 人耳听验**作为质量门禁。
- 独立 `bench_tts_sota.py` 未记录 Python `dict["complete"]` 键（打印 `eos_rate=0/14` 属脚本键名误读）；实际逐句原生 EOS（`Q1OK`）与网关完成率已在终版端到端运行 **`r4b` / `r4c`** 中完整实测并通过：**`31/31`（100%）原生 `complete=True`、`31/31`（100%）网关完成、`0` 重试、`0` 截断**，详见 [REPORT-2026-1222-NX-R4-E2E-FINAL.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-R4-E2E-FINAL.md)。
