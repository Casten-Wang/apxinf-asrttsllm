# Jetson Orin NX 16GB 单模型 SOTA 性能报告：`Qwen3-ASR-0.6B`（第四轮优化）

- **日期**：2026-12-22
- **平台**：NVIDIA Jetson Orin NX 16GB（8 SM `sm_87` @ `1.173 GHz`，`128-bit LPDDR5-6400`，**理论引脚峰值带宽 `102.4 GB/s`**，理论 BF16 Tensor Core 峰值 **`19.218 TFLOPS`** / INT8 **`38.437 TOPS`**，Ubuntu 22.04 `GLIBC 2.35`，CUDA `12.6`）
- **模型与精度**：`Qwen3-ASR-0.6B-apxinf` — **全程 100% BF16 位精确（零 4-bit，零 INT8 近似）**
- **产物与补丁**：`builds/asr_sota/lib/apxinf_py.so`（SHA256 `e58cd5a9bbb597a58eb06d9e91b1cfd23374ab920a98033a64e86c5fd5d76bf6`），[asr_sota.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/asr/asr_sota.patch)（533 行），[build_sota.sh](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/asr/build_sota.sh)
- **原始证据**：[summary.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_asr/summary.json)、[asr_r4.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_asr/asr_r4.json)、[asr_sota.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_asr/asr_sota.json)（经 `nx_locked.sh` + `guard.py` 串行采集，含 `env.json`、`invocation.json`、`sha.json`、`memory.tsv`、`power.tsv`）

---

## 1. 执行摘要（Executive Summary）

本次单模型 SOTA 优化在保持 **`12/12` 精确 token ID 与文本位精确一致（相对 `asr_r4` 的 `CER = 0.0000`）** 的前提下，在 `asr_r4`（已启用 `APXINF_ASR_TIED_EMBED=1`、`APXINF_ASR_PACKED_GEMV=lm_single`、`APXINF_QWEN3ASR_FRONTEND_OPT=1`、CUDA Graph Decode）基础上消除最后 3 处主机/分配器与同步瓶颈，并在端到端联调中修正了 `/warmup_stage` 会话复用策略，使交错预热延迟骤降 **57.2%**：

| 核心指标（Feishu 12 句测试集，16 kHz 单声道） | `asr_r4`（Round 3 最佳） | **`asr_sota`（Round 4 终版）** | 变化 |
| :--- | ---: | ---: | ---: |
| **Token 精确一致率** | 基线 | **`12/12` (100%)** | 零损失 |
| **文本精确一致率 / 相对 CER** | 基线 | **`12/12` (`CER = 0.0000`)** | 零损失 |
| **端到端模式延迟 Mean（含每轮前 `/warmup_stage`）** | `153.39 ms` | **`148.31 ms`** | **`-5.08 ms` (-3.3%)** |
| **端到端模式延迟 P50 / P90 / Min** | `149.03 / 188.40 / 123.89 ms` | **`141.85 / 182.77 / 106.13 ms`** | P50 **`-7.18 ms`** |
| **交错 `/warmup_stage` 延迟 Mean / P50** | `65.61 / 63.84 ms` | **`28.11 / 25.06 ms`** | **`-37.50 ms` (-57.2%)** |
| **Stage 阶段均值（前端 + 编码器 + Prefill）** | `63.27 ms` | **`63.42 ms`** | `+0.15 ms` (+0.2%) |
| **Decode 阶段均值** | `87.56 ms` | **`84.51 ms`** | **`-3.05 ms` (-3.5%)** |
| **稳态暖机中位延迟 Mean（3 次重复，12/12 全胜）** | `114.22 ms` | **`110.91 ms`** | **`-3.31 ms` (-2.9%)** |
| **稳态暖机 P50 / Min** | `109.63 / 82.84 ms` | **`106.64 / 79.49 ms`** | **`-2.99 / -3.35 ms`** |
| **30 s 长音频 RTF / RTFx（3 次中位）** | `0.0404` / `24.74×` | **`0.0403` / `24.80×`** | 持平（带宽受限） |
| **模型加载耗时** | `12.69 s` | **`9.87 s`** | **`-2.82 s`** |
| **峰值主机内存 RSS（`VmHWM`）** | `3130.6 MiB` | **`3078.0 MiB`** | **`-52.6 MiB`** |
| **Decode 实测带宽 / Roofline 利用率（相对 `102.4 GB/s` 理论峰值）** | `86.63 GB/s` (`84.6%`) | **`89.49 GB/s` (`87.4%`)** | **`+2.86 GB/s`** |

---

## 2. 优化架构与逐项变更（100% BF16 位精确）

通过直接审计 `nx` 在役源码（`builds/asr_r4/apxinf-unified`），确认 `FRONTEND_OPT=1` 已实现全 GPU 端 Log-Mel 与 F16→BF16 零回读转换，`EncodeWorkspace::matches` 已具备单调扩容能力。因此 `asr_sota` 精确实施 3 项零精度损失优化，并保留 1 项关键线上复盘修正：

1. **零克隆、截断式 H2D 波形上传**（`model/mod.rs`）：
   - 模型加载时将 `[480000]` F32 `wave_dev` 一次性清零，并将脏尾水位 `wave_dirty` 初始化为 `0`。
   - 每次推理仅拷贝 `clear_end = max(samples, prev_dirty)` 采样点，通过 `CudaBuffer::copy_from_host_on` 直接从 `wave_host` 切片发起异步 DMA，消除每轮 `1.92 MB` 的 `Tensor::from_f32` 堆分配/CPU 拷贝与无用尾部传输（2.5 s 语音上传量缩减约 **12×**）。
2. **单调固定指针 `PrefillWorkspace`**（`model/decoder.rs`）：
   - 将原 `w.tokens != tokens` 触发 18 个 GPU 张量全部重建的逻辑改为单调容量策略（`MIN_PREFILL_WS_CAP = 256` 行，仅在 `tokens > w.tokens` 时按 2× 扩容）。
   - 新增 `layers_staged_len` 与零拷贝 `view_rows` / `view_i32` 视图切片（通过多行安全正则覆盖全部跨行 `.reshape`），确保变长输入之间 **18 个张量基地址 100% 恒定**，保护 cuBLASLt GEMM 与 Attention 计划缓存不因长度变化失效。
3. **零同步 Prefill Argmax 回读**（`model/decoder.rs`）：
   - 新增 `prefill_fast` 与 `logits_argmax_into_fast`，复用 `DecodeState.ws.readback_host`（`HostMappedBuffer`）调用 `id_to_host_step`，消除 Prefill 末尾的 `cudaDeviceSynchronize()` + 可分页 `copy_to_host`。
4. **线上复盘修正：`/warmup_stage` 复用 `ExecutionSession`（而非绕过）**：
   - 初版 `asr_sota`（`r4a` 联调）曾尝试为 `valid <= 16` 绕过 `ExecutionSession` 直接调用 `run_stage` 以“避免驱逐真实会话”。实测暴露出严重副作用：未缓存的 `cudaMalloc`/执行计划重建使 `/warmup_stage` 耗时暴涨，在用户说话期间多个并发预热请求堆积于 Uvicorn 单事件循环，将 `q00/q05/q08/q10` 的端点静音等待从 `sil=16–18` 帧拖慢至 `sil=42–57` 帧。
   - **终版修复**：移除该绕过分支，使 `/warmup_stage` 始终复用 `existing.session`（配合网关侧单飞 `_warmup_inflight` 互斥锁）。重测证实交错 `/warmup_stage` 延迟由 `65.61 ms`（`asr_r4`）骤降至 **`28.11 ms`（P50 `25.06 ms`，`-57.2%`）**，且实时端到端语音请求零排队阻塞。
5. **审查加固（`/code-review` 修复）**：
   - `model/mod.rs`：将 `wave_dirty.set(...)` 移至 `copy_from_host_on` DMA 成功后，避免异常中断造成脏尾水位失真；
   - `model/decoder.rs`：补齐 `tokens == 0 || tokens > KV_CAPACITY` 边界守卫；
   - `asr/build_sota.sh`：严格隔离 `asr_tied` 基线产物（`asr_tied/lib/apxinf_py.so` SHA256 `e7fa78ac...` 完好无损）。

---

## 3. 逐条测试集明细（Feishu 12 条输入，E2E 模式与稳态对比）

| 文件 | 音频时长 (s) | Token 数 | `asr_r4` E2E (ms) | `asr_sota` E2E (ms) | `asr_sota` Stage (ms) | `asr_r4` 稳态中位 (ms) | `asr_sota` 稳态中位 (ms) | 稳态差值 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `tts_q00.wav` | 3.32 | 9 | 188.40 | **137.37** | 30.76 | 137.31 | **134.13** | `-3.18 ms` |
| `tts_q01.wav` | 2.60 | 10 | 198.26 | **202.56** | 77.02 | 149.49 | **146.14** | `-3.35 ms` |
| `tts_q02.wav` | 1.32 | 7 | 154.40 | **159.68** | 78.95 | 108.08 | **104.59** | `-3.49 ms` |
| `tts_q03.wav` | 2.32 | 6 | 142.12 | **142.01** | 75.11 | 97.13 | **93.07** | `-4.06 ms` |
| `tts_q04.wav` | 1.32 | 8 | 150.37 | **117.76** | 24.72 | 122.12 | **118.61** | `-3.51 ms` |
| `tts_q05.wav` | 1.88 | 9 | 175.65 | **182.77** | 76.45 | 135.76 | **132.12** | `-3.64 ms` |
| `tts_q06.wav` | 2.76 | 6 | 137.98 | **141.69** | 75.00 | 97.02 | **93.52** | `-3.50 ms` |
| `tts_q07.wav` | 3.12 | 6 | 129.95 | **141.15** | 74.54 | 97.57 | **94.39** | `-3.18 ms` |
| `tts_q08.wav` | 2.52 | 7 | 147.70 | **153.07** | 73.20 | 109.57 | **106.16** | `-3.41 ms` |
| `tts_q09.wav` | 2.32 | 7 | 132.95 | **106.13** | 26.30 | 109.69 | **107.13** | `-2.56 ms` |
| `tts_q10.wav` | 3.04 | 8 | 158.97 | **167.26** | 74.08 | 124.02 | **121.56** | `-2.46 ms` |
| `tts_q11.wav` | 2.04 | 5 | 123.89 | **128.32** | 74.95 | 82.84 | **79.49** | `-3.35 ms` |
| **均值 / 汇总** | **2.38** | **7.3** | **153.39** | **148.31** | **63.42** | **114.22** | **110.91** | **`-3.31 ms` (12/12 胜)** |

---

## 4. 时长扫描（RTF / RTFx 扩展性）与理论 Roofline 分析

### 4.1 时长扫描（1 s – 30 s，3 次中位）

| 音频时长 | Token 数 | `asr_r4` (ms) | `asr_sota` (ms) | 加速量 | `asr_sota` RTF | **`asr_sota` RTFx** |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `1.0 s` | 3 | 54.86 | **51.13** | `-3.73 ms` | `0.0511` | **`19.56×`** |
| `2.0 s` | 6 | 94.92 | **92.15** | `-2.77 ms` | `0.0461` | **`21.70×`** |
| `3.0 s` | 9 | 136.46 | **133.07** | `-3.39 ms` | `0.0444` | **`22.54×`** |
| `5.0 s` | 15 | 227.10 | **224.29** | `-2.81 ms` | `0.0449` | **`22.29×`** |
| `10.0 s` | 32 | 475.93 | **474.14** | `-1.79 ms` | `0.0474` | **`21.09×`** |
| `30.0 s` | 80 | 1212.51 | **1209.51** | `-3.00 ms` | `0.0403` | **`24.80×`** |

### 4.2 理论引脚带宽 Roofline 分析（`102.4 GB/s` 不可达物理上限）

- `102.4 GB/s` 为 Orin NX 的理论引脚峰值带宽（`128-bit × 6400 MT/s`，与 Thor `273 GB/s` 同口径，实际硬件无法 100% 触及）。
- `Qwen3-ASR-0.6B` BF16 文本解码器单 token 活跃读取约 **`1.192 GB/tok`**，理论绝对下界为 **`11.64 ms/tok`**。
- 实测 `asr_sota` Decode TPOT 均值为 **`13.32 ms/tok`**（单轮最低 **`13.24 ms/tok` = `90.03 GB/s`，`87.9%`** 理论引脚峰值；均值 **`89.49 GB/s` = `87.4%`**），已逼近边缘 GPU 纯 BF16 GEMV 的物理极限。
- **剩余差距（如实披露）**：未量化的 30 s 固定窗前端零填与 Stage `Conv2d` / `lm_head` BF16 权重读取仍是短音频（1–2 s）中 `RTF` 高于长音频（`0.051` vs `0.040`）的主因；按项目“零 4-bit、ASR 保持 100% BF16 位精确”约束，不再引入有损量化。

---

## 5. 精度与可复现性说明

- **未执行项声明**：本报告的 `CER = 0.0000` 为 `asr_sota` 相对同权重 `asr_r4` 在 Feishu 12 条输入上的位精确对照；未在外部公开集（如 AISHELL-1 / WenetSpeech）重跑离线 WER/CER。
- **端到端联动结果**：见 [REPORT-2026-1222-NX-R4-E2E-FINAL.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-R4-E2E-FINAL.md)（`r4d`: E2E ASR `189.8 ms`, `r4e`: `192.5 ms`，端点 `sil` 恢复 `12–32` 帧，常规 TTFA `644.2 / 820.6 ms`）。
- **复现命令（经 `nx_locked.sh` + `guard.py`）**：
  ```bash
  ./devlocal/nx-eval/nx.sh run R4 sota_asr none "asr/bench_asr_sota.py"
  ```
