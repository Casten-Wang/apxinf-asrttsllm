# Jetson Orin NX 16GB 单模型 SOTA 性能报告：`MiniCPM5-2B-int8`（第四轮优化）

- **日期**：2026-12-22
- **平台**：NVIDIA Jetson Orin NX 16GB（8 SM `sm_87` @ `1.173 GHz`，`128-bit LPDDR5-6400`，**理论引脚峰值带宽 `102.4 GB/s`**，理论 BF16 Tensor Core 峰值 **`19.218 TFLOPS`** / INT8 **`38.437 TOPS`**，Ubuntu 22.04 `GLIBC 2.35`，CUDA `12.6`）
- **模型与精度**：`MiniCPM5-2B-int8` — **零 4-bit 量化**；42 层 Transformer 维持原厂 **W8A8**（`1890.0 MiB` INT8），非绑定 `lm_head` `[130560, 2048]` 新增**可选默认关闭**的按词表行 **W8A16**（`APXINF_MINICPM5_LM_HEAD_INT8=w8a16`，`255.0 MiB` INT8 + `0.50 MiB` FP32 行缩放因子，激活保持未量化 BF16→FP32）
- **产物与补丁**：`builds/llm_sota/apxinf-llm-server`（SHA256 `b909ee0e55dba67953b58ccac869e397ff204987b61755e72109fdedf755d891`），[llm_sota.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/llm_sota.patch)（576 行），[build_sota.sh](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/build_sota.sh)
- **原始证据**：[summary.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_llm/summary.json)、[lm_head_w8a16_precision.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_llm/lm_head_w8a16_precision.json)、[voice_kv_addendum.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/sota_llm/voice_kv_addendum.json)（经 `nx_locked.sh` + `guard.py` 隔离环境变量串行采集，含 `env.json`、`invocation.json`、`sha.json`、`memory.tsv`、`power.tsv`）

---

## 1. 执行摘要（Executive Summary）

`MiniCPM5-2B-int8` 的 42 层主干此前已启用 `W8A8` 融合 GEMV + CUDA Graph + `kv_reuse`，但非绑定 BF16 `lm_head` `[130560, 2048]` 独占 **`510.0 MiB`** 显存与 **`21.2%`** 的单 token 解码流量。本轮新增原生 `[N, K]` 行主序（零转置）per-vocab-row **`W8A16` streaming GEMV** 内核（从 TTS 仓库 `gemv.cu` 复用并适配 256-block grid-stride），在 **零 4-bit 量化** 前提下显著压缩延迟与内存：

| 配置 | `lm_head` 精度 | `KV-hit` | `parity_exact_tok` | `VmHWM` (MiB) | 启动耗时 (s) | 冷启动 TTFT `q00` (ms) | `ISL=584` Cold / Hit (ms) | 解码 TPOT (ms/tok) | **吞吐 (`tok/s`)** | MBU (`102.4 GB/s`) |
| :--- | :--- | :---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `baseline_bf16` | BF16 (`510 MiB`) | `11/11` | `12/12` | `5911.2` | `13.24` | `39.81` | `207.15 / 57.42` | `27.456` | `36.42` | **`89.6%`** (`91.79 GB/s`) |
| `sota_bf16_fused_in` | BF16 + `FUSED_IN_QUANT=1` | `11/11` | `12/12` | `5911.1` | `10.82` | `39.37` | `207.15 / 57.42` | `27.694` | `36.11` | `88.9%` (`91.00 GB/s`) |
| **`sota_w8a16`（入选 Round4）** | **W8A16 (`255.5 MiB`)** | **`11/11`** | `2/12`\* | **`5656.1`** (`-255.1`) | **`11.13`** (`-2.11`) | **`37.76`** (`-2.05`) | **`204.92 / 55.09`** | **`25.901`** (`-1.555`) | **`38.61`** (**`+6.0%`**) | **`85.0%`** (`86.99 GB/s`) |
| `sota_w8a16_fused_in` | W8A16 + `FUSED_IN_QUANT=1` | `11/11` | `2/12`\* | `5656.1` | `11.13` | `37.79` | `204.33 / 53.40` | `26.172` | `38.21` | `84.1%` (`86.09 GB/s`) |
| `sota_w8a8`（消融，未启用） | W8A8 (`__dp4a`) | `11/11` | `1/12` | `5656.1` | `11.13` | `37.51` | `203.82 / 51.35` | `24.909` | `40.15` (`+10.2%`) | `88.3%` (`90.46 GB/s`) |

> **关键消融结论**：
> - `APXINF_MINICPM5_FUSED_IN_QUANT=1` 在纯 BF16（`12/12` 精确一致）与 W8A16 下均轻微拖慢解码（`+0.24–0.27 ms/tok`），保持 **OFF**。
> - `sota_w8a8` 虽快至 `40.15 tok/s`，但激活量化对 `130,560` 维词表带来额外误差（通用 12 轮串行仅 `1/12` 精确一致），**不启用**；最终选用 **激活零量化的 `sota_w8a16`**。
> - \* `parity_exact_tok` 与 `KV-hit` 为 `/code-review` 修正 `bench_llm_sota.py` 传入会话参数及隔离 `guard.py` 注入变量后的严格同口径实测；纯 BF16 基线与 `sota_bf16_fused_in` 均为 **`12/12` 位精确一致**，`sota_w8a16` 通用提示级联差异说明见 §2.2。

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
| Turn 0 冷启动 TTFT | `44.80 ms` | **`44.18 ms`** (`-0.62 ms`) |
| Turns 1–11 `KV-hit` TTFT 均值 | `43.57 ms` | **`39.13 ms`** (`-4.44 ms`) |
| **活体多轮精确一致率（含历史级联）** | 基线 | `6/12` |
| **固定历史单轮精确一致率（非级联）** | 基线 | **`11/12`**（唯一微差为近义词润色） |
| 活体多轮平均回复字数 | `27.08 字` | **`26.42 字`**（更简洁） |
| 出现 Markdown 标记 | `False` | **`False`** |
| `q10` 历史回溯（“今天适合去公园散步吗”） | `True` | **`True`** |

> **诚实披露**：在未加“禁止 Markdown”约束的通用聊天提示测试（`bench_llm_sota.py`）中，`sota_w8a16` Turn 0 完全一致，Turn 1 末两字近义词变化（“分析相关书籍的价值”→“分析相关内容”）导致后续多轮自回归历史级联差异（`2/12` 完全一致）；在真实语音系统提示下（`voice_kv_addendum.json`），固定历史单轮达 **`11/12`** 精确一致，全部 12 轮无 Markdown、事实准确、长度更克制。

---

## 3. ISL 上下文扫描与理论引脚带宽 Roofline（`102.4 GB/s`）

### 3.1 Context Length 扫描（Cold vs KV-hit，启用 `kv_session_id`）

| Prompt Tokens | `kv_cached` | `baseline_bf16` Cold / Hit TTFT (ms) | **`sota_w8a16` Cold / Hit TTFT (ms)** | `baseline_bf16` TPOT (ms) | **`sota_w8a16` TPOT (ms)** |
| ---: | ---: | ---: | ---: | ---: | ---: |
| `94` | `94` | `45.58 / 40.24` | **`44.07 / 41.02`** | `27.570` | **`26.047`** |
| `162` | `162` | `61.39 / 36.91` | **`59.79 / 35.42`** | `27.630` | **`25.960`** |
| `302` | `302` | `106.31 / 37.80` | **`104.68 / 36.32`** | `27.692` | **`26.096`** |
| `584` | `584` | `207.15 / 57.42` | **`204.92 / 55.09`** | `27.831` | **`26.151`** |

### 3.2 Roofline 分析（分母严格采用理论引脚峰值 `102.4 GB/s`）

- `baseline_bf16` 单 token 流量 **`2.5201 GB/tok`** → 理论绝对下界 **`24.61 ms/tok`** → 实测 `27.456 ms/tok` = **`91.79 GB/s`（`89.6%`）**。
- `sota_w8a16` 单 token 流量降至 **`2.2532 GB/tok`** → 理论绝对下界降至 **`22.00 ms/tok`** → 实测 `25.901 ms/tok` = **`86.99 GB/s`（`85.0%`）**。
- **剩余 `~1.0–1.5 ms` 瓶颈（如实披露）**：`i8_w8a16_gemv_nk_kernel` 对每 `int4`（16B）权重执行 16 次标量 `int8→float` + `fmaf` 反量化，轻度受限于 SM 指令发射而非纯 DRAM；而 `sota_w8a8` 的 `__dp4a`（`24.909 ms/tok`、`88.3%`）证实了这一点。本轮以精度为先，选择零激活量化的 `sota_w8a16`。

---

## 4. 未执行项与复现命令

- **未执行项声明**：未在外部基准集（如 WikiText-2 PPL / C-Eval / MMLU）重跑离线精度，精度依据为 `lm_head` 权重/模拟 logit SQNR 与 Feishu 12 轮语音对话门禁。
- **端到端联动结果**：见 [REPORT-2026-1222-NX-R4-E2E-FINAL.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1222-NX-R4-E2E-FINAL.md)（`r4d`/`r4e`: **`kv_hit=11/11`**, LLM TTFT 均值 **`48.6 / 47.4 ms`**, hit 均值 **`47.05 / 45.78 ms`**, `q07` 消除 `reset` 降至 **`37.48 / 39.6 ms`**, `q06` 身份与 `q10` 回溯准确，0 Markdown）。
- **复现命令（经 `nx_locked.sh` + `guard.py`）**：
  ```bash
  ./devlocal/nx-eval/nx.sh run R4 sota_llm none "llm/bench_llm_sota.py"
  ./devlocal/nx-eval/nx.sh run R4 sota_llm none "llm/bench_llm_voice_kv.py"
  ```
