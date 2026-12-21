# NX Qwen3-TTS 单模型优化补丁（默认 OFF）

日期：2026-12-18
对应基线：`/home/wwxq/apxopt/libs/tts/apxinf_py.so`（生产库，未改动）
md5 `488dd74af3d8d9bc00420d267f2f4de0`，源码快照 `bbcf1c4`（`scratch/tts_single/nx_src`）。

## 文件

- `w8a8_predictor.patch`：**实验性非精确** code predictor W8A8 推理路径
  （`APXINF_QWEN3TTS_W8A8_PRED`，默认 OFF）。修改 5 个 Rust 文件：
  `code_predictor.rs`、`decoder.rs`、`int8_ckpt.rs`、`model.rs`、`weights.rs`。
- `codec_profile.patch`：仅诊断用 codec 分段计时插桩
  （`APXINF_QWEN3TTS_CODEC_PROFILE`，默认 OFF）。修改 `code2wav.rs`。
  **不要用它汇报延迟**：该分支绕过 captured graph 并在每个 stage 边界同步，
  且会污染 stage 归属（详见正式报告“失败/无效实验”）。
- `tts_single_all.patch`：上述两个补丁的合并（6 个文件，文件互不重叠）。
- 所有精确优化（`PREFILL_BUCKET=16`、`PREFILL_GRAPH_BUCKETS=2`、
  `I8_GRID=32`、`BF16_GRID=8`）在基线二进制 `488dd74a...` 中已存在，
  **只靠环境变量即可启用，不需要重编**；本目录补丁仅新增 W8A8 predictor
  与诊断用 codec profiling。

## 环境变量契约（全部默认 OFF）

| 变量 | 默认 | 作用 | 精确性 |
|---|---|---|---|
| `APXINF_QWEN3TTS_W8A8_PRED=1` | 未设置 | 代码预测器 6 个层 linear + 15 个 codebook head 按 talker checkpoint 配方量化（per-output-column symmetric W8A8，round-half-even），单行 GEMV/QKV/SwiGLU 走 native INT8 kernel | **非精确**（PCM 变化，见报告；仅实验） |
| `APXINF_QWEN3TTS_W8A8_PRED` + `APXINF_QWEN3TTS_W8=1` | - | 互斥；检测到 W8 时打印 warning 并禁用 W8A8 predictor | - |
| `APXINF_QWEN3TTS_CODEC_PROFILE`（存在即开） | 未设置 | 仅诊断：绕过 captured graph，stage 边界同步，打印 `[codec-prof]` 行 | PCM 精确，但计时不可用于性能口径；**注意按变量存在判断，不要设 `=0`，必须 unset** |

推荐回滚：`unset APXINF_QWEN3TTS_W8A8_PRED APXINF_QWEN3TTS_CODEC_PROFILE`。

相关已有/运行时变量（无需本补丁即可用；完整说明见正式报告）：

- 精确：`APXINF_QWEN3TTS_PREFILL_BUCKET=16`、
  `APXINF_TTS_PREFILL_GRAPH_BUCKETS=2`、`APXINF_TTS_I8_GRID=32`、
  `APXINF_TTS_BF16_GRID=8`。
- 非精确（仅实验，逐项 A/B 评估后决定是否 opt-in）：
  `APXINF_QWEN3TTS_MAX_WINDOW=23` +
  `APXINF_QWEN3TTS_CODEC_BUCKETS=4,16,31,48` +
  `APXINF_QWEN3TTS_CODEC_GRAPHS=4`。
- 永不开启：`APXINF_CONV1D_CUDNN_FASTEST_ALLOW_APPROX`；
  `APXINF_CONV1D_CUDNN_FASTEST=1` 已实测更慢且非精确，拒绝。

## 构建与验证（隔离）

```bash
# 在隔离源码副本（不要改生产库）：
cd /home/wwxq/apxopt/src/tts_single/apxinf-unified
patch -p1 < /path/to/tts_single_all.patch
# 使用 scratch/tts_single/build_exp.sh，或等价：
export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"
export CUDA_HOME=/usr/local/cuda CUDA_PATH=/usr/local/cuda
export APXINF_CUDA_ARCH=sm_87 APXINF_CUDA_ARCH_CUTLASS=sm_87
unset APXINF_CUDNN_ROOT APXINF_CUDNN_INCLUDE_DIR
cargo build --release --offline -p apxinf-py --features "cuda,extension-module"
# 产物只复制到隔离 lib 目录（如 results/nx_tts_single/lib_exp_prof/apxinf_py.so），
# 禁止覆盖 /home/wwxq/apxopt/libs/tts/apxinf_py.so。
```

- 实测隔离构建二进制 md5：`421d710f42161b6192c70e8a493e5412`
  （生产基线仍为 `488dd74af3d8d9bc00420d267f2f4de0`）。
- 补丁默认关闭：`base_exp`（不设任何新 env）4 条文本 PCM SHA 与基线完全一致。
- W8A8 正确性/质量与性能证据、以及 codec profiling 计时失效的根因，见
  `docs/REPORT-2026-1218-NX-tts-single-model.md`；机器可读摘要见同目录 `MANIFEST.json`。
- 清理状态：隔离构建源 `/home/wwxq/apxopt/src/tts_single/apxinf-unified`（719 MB）
  已删除，结果/工具/隔离库保留在 `/home/wwxq/apxopt/results/nx_tts_single`（130 MB）。
  重建时请从源码快照 `bbcf1c4` 重新拷贝隔离副本并应用本目录补丁，切勿覆盖生产库。
- 已有精确优化（无需应用本补丁，默认 OFF/opt-in）：`APXINF_QWEN3TTS_PREFILL_BUCKET=16`、
  `APXINF_TTS_I8_GRID=32`、`APXINF_TTS_BF16_GRID=8`；可选 `APXINF_TTS_PREFILL_GRAPH_BUCKETS=2`
  （切换重捕获节省，显存代价约 +63–64 MiB）。非精确 codec 窗口/桶组合仅研究，不建议默认开启。
