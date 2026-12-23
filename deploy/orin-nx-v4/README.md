# Jetson Orin NX 16GB `v4.0` 开箱即用部署与使用指南

本目录提供 **`ApxInf Voice v4.0`（第四轮优化 / `Round4`）** 的完全便携部署与复现套件，不依赖任何 `/home/wwxq/...` 私有路径，也不修改历史基准文件 `devlocal/nx-eval/R4.json` 或 `devlocal/nx-eval/apps/Round4/`。

## 1. 架构说明：100% 原生 `ApxInf` 推理栈

三个核心模型 **全部运行在自研纯 Rust + 自定义 CUDA 的 `ApxInf` 推理引擎上**，运行时零 PyTorch / TensorRT / vLLM / llama.cpp 依赖：

| 模块 | 模型 | 推理引擎与后端 | Release 二进制 | 关键优化 |
| :--- | :--- | :--- | :--- | :--- |
| **ASR** | `Qwen3-ASR-0.6B-apxinf` | **ApxInf** (`cuda_qwen3_asr`) | `runtime/asr_sota/lib/apxinf_py.so` | 100% BF16、tied embedding、单调 `PrefillWorkspace`、`HostMappedBuffer` 零同步 argmax |
| **LLM** | `MiniCPM5-2B-int8` | **ApxInf** (`cuda_minicpm5`) | `runtime/llm_sota/apxinf-llm-server` | 独立 Rust HTTP/SSE 服务、W8A8 主干 + W8A16 NK streaming GEMV `lm_head`、prompt-only KV 复用 |
| **TTS** | `Qwen3-TTS-12Hz-1.7B-int8` | **ApxInf** (`cuda_qwen3_tts`) | `runtime/tts_sota/lib/apxinf_py.so` | W8A16 Talker + 100% BF16 Code Predictor `PERSIST_KV4` + 24 kHz Codec CUDA Graph 流式输出 + `vp_f02_clean_pad80` |
| **端点检测** | `smart-turn-v3.2-cpu.onnx` (`8.3 MB`) | `ten-vad` + `onnxruntime` CPU | 仅负责 VAD/话轮边界/打断检测 | 不参与任何 ASR/LLM/TTS 计算 |

> **100% LLM-only 规则**：`launch_v4.py` 启动前会强制校验 `GW_LOCAL_CALC="0"` 与 `GW_NO_TOOL_REPLY="0"`，所有用户问题（包括算术题）均经过 `MiniCPM5-2B-int8` 真实推理。

---

## 2. 硬件与系统要求

- **设备**：NVIDIA Jetson Orin NX 16GB（`aarch64`, `sm_87`）
- **系统**：JetPack 6 / Ubuntu 22.04（`GLIBC 2.35`, CUDA 12.6, cuDNN 9）
- **功耗与频率**（推荐）：
  ```bash
  sudo nvpmodel -m 0 && sudo jetson_clocks
  sudo apt-get update && sudo apt-get install -y libsndfile1 curl
  ```
- **最低启动可用内存**：`launch_v4.py` 默认要求启动前 `MemAvailable >= 10500 MiB`（正常运行最低水位 `~3.5 GiB`）。

---

## 3. 准备模型权重（只需 3 个目录）

`v4.0` Release 运行包已内置分词器（`Qwen3-ASR-1.7B-hf`）、`smart-turn-v3.2-cpu.onnx`、精修音色包 `vp_f02_clean_pad80` 以及飞书 12 轮测试音频，因此你只需要在 `$MODEL_ROOT`（默认 `~/models`）下放置 **3 个主模型权重目录**：

```text
$MODEL_ROOT/
├── Qwen3-ASR-0.6B-apxinf/       # ~1.8 GB
├── MiniCPM5-2B-int8/            # ~2.9 GB
└── Qwen3-TTS-12Hz-1.7B-int8/    # ~3.0 GB
```

---

## 4. 三步快速启动

### 第 1 步：克隆 `v4.0` 并安装最小 Python 依赖

```bash
git clone --branch v4.0 https://github.com/Casten-Wang/apxinf-asrttsllm.git
cd apxinf-asrttsllm

python3 -m venv .venv
source .venv/bin/activate
pip install -r deploy/orin-nx-v4/requirements.txt
```

### 第 2 步：下载预编译 `sm_87` 运行包（含校验）

```bash
./deploy/orin-nx-v4/download_release_bins.sh
```

脚本会从 GitHub Release `v4.0` 下载并解压 `apxinf-v4.0-orin-nx-jp6-sm87-bins.tar.gz` 到 `deploy/orin-nx-v4/runtime/`，并自动执行 `sha256sum -c SHA256SUMS` 校验。

- 离线安装：`./deploy/orin-nx-v4/download_release_bins.sh --from-tarball /path/to/apxinf-v4.0-orin-nx-jp6-sm87-bins.tar.gz`
- 顺带下载 Rust+CUDA 源码包：`./deploy/orin-nx-v4/download_release_bins.sh --with-sources`

### 第 3 步：一键启动全栈服务

```bash
# 可先复制配置模板：cp deploy/orin-nx-v4/env.example deploy/orin-nx-v4/.env
MODEL_ROOT=/path/to/models ./deploy/orin-nx-v4/start_v4.sh
```

启动顺序：`llm (:18402)` → `tts (:18404, 等待日志出现 listening on)` → `asr (:18401)` → `gw (:18400)`。

- 后台守护启动：`MODEL_ROOT=/path/to/models ./deploy/orin-nx-v4/start_v4.sh --daemon`
- 安全停止全部服务：`./deploy/orin-nx-v4/stop_v4.sh`
- 仅做文件/端口/内存预检：`MODEL_ROOT=/path/to/models ./deploy/orin-nx-v4/start_v4.sh --check-only`

---

## 5. 浏览器实时语音对话与 WebSocket 接口

- **Orin NX 本机浏览器**：打开 `http://127.0.0.1:18400/`
- **从笔记本远程打开（推荐，保留浏览器麦克风权限）**：
  浏览器仅在 `localhost` 或 `https://` 下允许 `getUserMedia` 访问麦克风，建议通过 SSH 端口转发：
  ```bash
  ssh -L 18400:127.0.0.1:18400 <user>@<nx-ip>
  # 然后在本机浏览器打开 http://localhost:18400/
  ```
- **WebSocket 协议**：`ws://<nx-ip>:18400/ws/voice`
  - 客户端上行：16 kHz 单声道 `int16` 小端 PCM 字节流（建议每帧 256 samples / 16 ms），或 JSON 控制消息（如 `{"type":"end_of_speech"}`）
  - 服务端下行：JSON 事件（`ready` / `asr_final` / `llm_final` / `barge_in`）+ 二进制音频包 `[u32 epoch][u32 sample_rate=24000][int16 pcm...]`

---

## 6. 一键冒烟验证与飞书 12 轮基准复现

```bash
# 快速冒烟（q00 公园散步 + q02 一加一等于几，自动校验 LLM-only）
MODEL_ROOT=/path/to/models ./deploy/orin-nx-v4/eval_v4.sh --smoke

# 完整飞书 12 轮基准复现（对标 r4h：~609/771 ms TTFA、0/0 停顿）
MODEL_ROOT=/path/to/models ./deploy/orin-nx-v4/eval_v4.sh

# 若服务已在后台运行，加 --attach 直接复用
./deploy/orin-nx-v4/eval_v4.sh --attach
```

脚本会自动执行 `python3 devlocal/nx-eval/check_llm_only.py --run <run_dir>/voice.jsonl`，并在 `deploy/orin-nx-v4/runs/<timestamp>/` 下保存 `voice.jsonl`、`turns12_qXX.wav` 和 `summary.json`。

---

## 7. 从源码在 Orin NX 上重新编译（可选）

如需自行修改或编译 3 个 `ApxInf` Rust + CUDA 引擎（需已安装 Rust toolchain + CUDA 12.6）：

```bash
./deploy/orin-nx-v4/build_from_source.sh
```

脚本会自动下载（或通过 `--src-tarball` 读取）`apxinf-v4.0-sota-rust-sources.tar.gz`，以内存安全并发参数（`CARGO_BUILD_JOBS=2 APXINF_NVCC_PARALLELISM=2`）编译并安装：
1. `src/asr_sota` → `runtime/asr_sota/lib/apxinf_py.so`
2. `src/llm_sota` → `runtime/llm_sota/apxinf-llm-server`
3. `src/tts_sota` → `runtime/tts_sota/lib/apxinf_py.so`

相关性能报告请见 [`docs/REPORT-2026-1222-NX-R4-E2E-FINAL.md`](../../docs/REPORT-2026-1222-NX-R4-E2E-FINAL.md)。
