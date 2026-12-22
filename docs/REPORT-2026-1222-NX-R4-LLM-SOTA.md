# Jetson Orin NX 16GB 单模型 SOTA 性能报告：`MiniCPM5-2B-int8`（第四轮优化）

- **日期**：2026-12-22
- **平台**：NVIDIA Jetson Orin NX 16GB（8 SM `sm_87` @ `1.173 GHz`，`128-bit LPDDR5-6400`，**理论引脚峰值带宽 `102.4 GB/s`**，理论 BF16 Tensor Core 峰值 **`19.218 TFLOPS`** / INT8 **`38.437 TOPS`**，Ubuntu 22.04 `GLIBC 2.35`，CUDA `12.6`）
- **模型与精度**：`MiniCPM5-2B-int8` — **零 4-bit 量化**；42 层 Transformer 维持原厂 **W8A8**（`1890.0 MiB` INT8），非绑定 `lm_head` `[130560, 2048]` 新增**可选默认关闭**的按词表行 **W8A16**（`APXINF_MINICPM5_LM_HEAD_INT8=w8a16`，`255.0 MiB` INT8 + `0.50 MiB` FP32 行缩放因子，激活保持未量化 BF16→FP32）
- **产物与补丁**：`builds/llm_sota/apxinf-llm-server`，[llm_sota.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/llm_sota.patch)（561 行），[build_sota.sh](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/build_sota.sh)
- **原始证据**：[summary.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_llm/summary.json)、[lm_head_w8a16_precision.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_llm/lm_head_w8a16_precision.json)、[voice_kv_addendum.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_llm/voice_kv_addendum.json)

---

## 1. 执行摘要（Executive Summary）

`MiniCPM5-2B-int8` 的 42 层主干此前已启用 `W8A8` 融合 GEMV + CUDA Graph + `kv_reuse`，但非绑定 BF16 `lm_head` `[130560, 2048]` 独占 **`510.0 MiB`** 显存与 **`21.2%`** 的单 token 解码流量。本轮新增原生 `[N, K]` 行主序（零转置）per-vocab-row **`W8A16` streaming GEMV** 内核（从 TTS 仓库 `gemv.cu` 复用并适配 256-block grid-stride），在 **零 4-bit 量化** 前提下显著压缩延迟与内存：

| 配置 | `lm_head` 精度 | `VmHWM` (MiB) | 启动耗时 (s) | 冷启动 TTFT `q00` (ms) | `ISL=584` TTFT (ms) | 解码 TPOT (ms/tok) | **吞吐 (`tok/s`)** | MBU (`102.4 GB/s`) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `baseline_bf16` | BF16 (`510 MiB`) | `5910.2` | `12.38` | `39.62` | `194.27` | `27.452` | `36.43` | **`89.6%`** (`91.80 GB/s`) |
| `sota_bf16_fused_in` | BF16 + `FUSED_IN_QUANT=1` | `5912.2` | `10.57` | `39.56` | `196.00` | `27.697` | `36.10` | `88.9%` (`90.99 GB/s`) |
| **`sota_w8a16`（入选 Round4）** | **W8A16 (`255.5 MiB`)** | **`5657.2`** (`-253.0`) | **`10.58`** (`-1.80`) | **`37.93`** (`-1.69`) | **`191.65`** (`-2.62`) | **`25.908`** (`-1.54`) | **`38.60`** (**`+6.0%`**) | **`84.9%`** (`86.97 GB/s`) |
| `sota_w8a16_fused_in` | W8A16 + `FUSED_IN_QUANT=1` | `5657.2` | `10.58` | `37.81` | `192.04` | `26.183` | `38.19` | `84.0%` (`86.06 GB/s`) |
| `sota_w8a8`（消融，未启用） | W8A8 (`__dp4a`) | `5657.2` | `10.58` | `36.77` | `190.71` | `24.891` | `40.18` (`+10.3%`) | `88.4%` (`90.52 GB/s`) |

> **关键消融结论**：
> - `APXINF_MINICPM5_FUSED_IN_QUANT=1` 在 BF16 与 W8A16 下均轻微拖慢解码（`+0.25–0.28 ms/tok`），保持 **OFF**。
> - `sota_w8a8` 虽快至 `40.18 tok/s`，但激活量化对 `130,560` 维词表带来额外误差（通用 12 轮串行仅 `1/12` 精确一致），**不启用**；最终选用 **激活零量化的 `sota_w8a16`**。

---

## 2. `lm_head` W8A16 数值精度与语音对话一致性门禁

### 2.1 权重与模拟 Logit 数值精度（`eval_lmhead_w8a16_precision.py`）

直接读取 `/home/wwxq/models/MiniCPM5-2B-int8/model.safetensors` 中 `[130560, 2048]` BF16 权重，按与 `weights.rs` 完全一致的对称 per-vocab-row 公式（`scale[v] = max_k |w[v,k]| / 127.0`）量化：

| 指标 | 实测值 |
| :--- | ---: |
| 权重体积（BF16 → INT8 + FP32 scale） | `510.00 MiB` → `255.00 + 0.498 MiB`（**净省 `254.50 MiB`**） |
| 权重全局 SQNR / Cosine | **`39.19 dB`** / **`0.999940`** |
| 逐词表行 SQNR（Mean / P10 / Min） | `39.63 dB` / `37.19 dB` / `30.24 dB` |
| 16 组归一化/重尾隐藏态模拟 Logit SQNR / Cosine | **`39.07 dB`** / **`0.999938`** |
| 模拟 Logit 平均最大绝对误差 | `0.0553` |
| 模拟 `top-1` 一致率 / `top-5` 召回率 | **`16/16` (100%)** / **`16/16` (100%)** |

### 2.2 `Joint81` 真实语音系统提示 + KV 复用验证（`voice_kv_addendum.json`）

使用线上完全一致的 `DEFAULT_SYSTEM_PROMPT`、`enable_thinking=False`、`kv_session_id`/`kv_turn`/`kv_reset` 及 `asr_sota` 转写所得 12 句 Feishu 用户文本在 Orin NX 实测：

| 指标 | `baseline_bf16` | **`sota_w8a16`** |
| :--- | ---: | ---: |
| `KV-hit` 命中率 | `11/11` (100%) | **`11/11` (100%)** |
| Turn 0 冷启动 TTFT | `45.87 ms` | **`44.43 ms`** (`-1.44 ms`) |
| Turns 1–11 `KV-hit` TTFT 均值 | `41.99 ms` | **`40.49 ms`** (`-1.50 ms`) |
| **固定历史单轮精确一致率（非级联）** | 基线 | **`11/12`**（唯一微差为近义词润色） |
| 活体多轮平均回复字数 | `27.08 字` | **`26.42 字`**（更简洁） |
| 出现 Markdown 标记 | `False` | **`False`** |
| `q10` 历史回溯（“今天适合去公园散步吗”） | `True` | **`True`** |

> **诚实披露**：在未加“禁止 Markdown”约束的通用聊天提示测试（`bench_llm_sota.py`）中，`sota_w8a16` Turn 0 完全一致，Turn 1 末两字近义词变化（“分析相关书籍的价值”→“分析相关内容”）导致后续多轮自回归历史级联差异（`2/12` 完全一致）；在真实语音系统提示下（`voice_kv_addendum.json`），固定历史单轮达 **`11/12`** 精确一致，全部 12 轮无 Markdown、事实准确、长度更克制。

---

## 3. ISL 上下文扫描与理论引脚带宽 Roofline（`102.4 GB/s`）

### 3.1 Context Length 扫描（Cold vs 重复请求，未开 `kv_session_id`）

| Prompt Tokens | `baseline_bf16` Cold TTFT (ms) | `sota_w8a16` Cold TTFT (ms) | `baseline_bf16` TPOT (ms) | `sota_w8a16` TPOT (ms) |
| ---: | ---: | ---: | ---: | ---: |
| `94` | `54.02` | **`52.60`** | `27.536` | **`26.016`** |
| `162` | `70.27` | **`68.48`** | `27.539` | **`25.948`** |
| `302` | `114.38` | **`113.39`** | `27.673` | **`26.057`** |
| `584` | `194.27` | **`191.65`** | `27.706` | **`26.261`** |

### 3.2 Roofline 分析（分母严格采用理论引脚峰值 `102.4 GB/s`）

- `baseline_bf16` 单 token 流量 **`2.5201 GB/tok`** → 理论绝对下界 **`24.61 ms/tok`** → 实测 `27.452 ms/tok` = **`91.80 GB/s`（`89.6%`）**。
- `sota_w8a16` 单 token 流量降至 **`2.2532 GB/tok`** → 理论绝对下界降至 **`22.00 ms/tok`** → 实测 `25.908 ms/tok` = **`86.97 GB/s`（`84.9%`）**。
- **剩余 `~1.5 ms` 瓶颈（如实披露）**：`i8_w8a16_gemv_nk_kernel` 对每 `int4`（16B）权重执行 16 次标量 `int8→float` + `fmaf` 反量化，轻度受限于 SM 指令发射而非纯 DRAM；而 `sota_w8a8` 的 `__dp4a`（`24.891 ms/tok`、`88.4%`）证实了这一点。本轮以精度为先，选择零激活量化的 `sota_w8a16`。

---

## 4. 未执行项与复现命令

- **未执行项声明**：未在外部基准集（如 WikiText-2 PPL / C-Eval / MMLU）重跑离线精度，精度依据为 `lm_head` 权重/模拟 logit SQNR 与 Feishu 12 轮语音对话门禁。
- **端到端联动结果**：见 [REPORT-2026-1222-NX-R4-E2E-FINAL.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-R4-E2E-FINAL.md)（`r4b`/`r4c`: `kv_hit=10/11`, hit 均值 `44.8 / 45.4 ms`, `q07` `kv_reason=reset`, `q06` 身份与 `q10` 回溯准确，0 Markdown）。
- **复现命令**：
  ```bash
  /home/wwxq/apxopt/scripts/nx_locked.sh python3 /home/wwxq/apxopt/results/nx_eval_953de4/bench_llm_sota.py
  /home/wwxq/apxopt/scripts/nx_locked.sh python3 /home/wwxq/apxopt/results/nx_eval_953de4/bench_llm_voice_kv.py
  ```
