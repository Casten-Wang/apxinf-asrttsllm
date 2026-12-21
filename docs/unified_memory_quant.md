# 统一仓库 · 内存与量化交付（Orin AGX 实测）

> 日期：2026-12-10 晚 → 2026-12-11 早
> 硬件：Jetson AGX Orin 61.4 GB / 12 核 / sm_87
> 目标机：**Orin NX 16 GB**（见 §6 投影）

---

## 1. 统一仓库

| 项 | 值 |
|---|---|
| 路径 | `~/Projects/users/wangchaofan/apxinf-unified` |
| 基线 | `apxinf-tts-sync`（11/25 分支，120 commits） |
| 并入 | pr275 `cuda_minicpm5`(LLM) · pr219 `cuda_qwen3_asr`(ASR) · pr275 `vision_preprocess.rs`/`video.rs` |
| 未并入（与语音链路无关，已确认） | pr275 `gemm_relu2` / `conv` / `vocoder` / fractional mrope / `native/framework/autotune.h` |

### 编译验收

| crate | 结果 |
|---|---|
| `apxinf-cuda-new`（native 全量重编） | 0 error，5m53s |
| `apxinf-model --features cuda` | 0 error，37.8s，22 warning（既有） |
| `apxinf-py --features cuda` → `libapxinf_py.so` | 0 error，46-48s，38.7 MB |
| `llm-server`（native 独立 target） | 0 error，7m18s 首次；改 prefill 后增量 45s |

### 合并期引入的一个真实回归（已修）

`crates/apxinf-model/src/cuda_minicpm5/prefill.rs` 有 3 处把**整块 workspace buffer**
（`cap=128` 行，`524288 B`）传给 `fused_residual_rms_norm`，而 `rows` 参数是请求的 `seq`
（warmup 时 23 行，`94208 B`）。`CudaBuffer::as_tensor` 要求字节数严格相等，于是启动即：

```
Error: Cuda("CUDA tensor view needs 94208 bytes, buffer has 524288")
```

修法：改用上方已经切好的 `seq` 长度视图 `&attn_proj` / `&mlp_out`（3 处：`:452`、`:510`、`:525`）。
修后 `ready in 14.69s`。

## 2. 部署位置（重要更正）

ASR **实际加载的不是** `QWEN3_ASR_SO_DIR` 里的 `libapxinf_py.so`，而是 venv 里的：

```
apxinf-voice/.venv/lib/python3.12/site-packages/apxinf_py/apxinf_py.cpython-312-aarch64-linux-gnu.so
```

`QWEN3_ASR_SO_DIR` 指向的 `pr219-sota/target/release/libapxinf_py.so` 模块名不匹配，从未被 import。
之前的 ASR A/B 全部无效，已改部署路径。

## 3. 发现的真实 Bug（与本次改动无关，但是链路阻断级）

**ASR 永远返回空字符串。**

根因：`models/Qwen3-ASR-1.7B-apxinf/` 只有 `config.json` + `weights.safetensors`，**没有 tokenizer 文件**。
`Qwen3AsrPolicy.from_pretrained` 默认用 `model_dir` 当 `tokenizer_dir`，`AutoTokenizer` 加载出
一个 `vocab_size=1` 的空词表，`decode()` 恒为 `''`。原生侧 token 一直是对的
（`[100644, 104307, 104472, 11319, 151645]`）。

修法：`start_qwen3_stack.sh` 加

```sh
QWEN3_ASR_TOKENIZER_DIR="/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-hf"
```

修后：`"今天天气怎么样？"`，ASR 热态 188 ms。

> [!WARNING]
> 该 bug 意味着**此前所有 ASR 相关结论（含 asr_ms 数值）都是在一个"空输出"引擎上测的**。
> 历史 TTFA 361.7 ms 的测法本身没有错（VAD 边界 + LLM/TTS 计时不受影响），但 ASR 文本为空。

## 4. 内存改动

### 4.1 LLM `cuda_minicpm5`

| 改动 | 位置 | 实测 |
|---|---|---|
| `DEFAULT_KV_CAPACITY` 65792 → 4096，env `APXINF_MINICPM5_KV_CAPACITY` | `config.rs:13,52` | KV 5.27 GB → 336 MiB |
| `MiniCpm5.kv_capacity` 加载时快照一次，5 处消费点共用 | `model.rs:38,43,47` | 保证一致 |
| `pack_fused_weights` 后释放 `wq/wk/wv/w_gate/w_up` | `model.rs:247` | −2.38 GB |
| `sequence_capacity()` / forward / prefill / last_hidden_rows 前置容量检查 | `model.rs:132,170,105` | 防越界 |
| `pack_fused_weights` 失败改为 fail-fast（R1 #1） | `model.rs:247` | 不再出现"能加载、prefill 必炸" |
| `config.rs` 单测去掉 env 依赖（R1 #2） | `config.rs:233` | 单测稳定 |

### 4.2 TTS `qwen3_tts` / `cuda_qwen3_tts`

| 改动 | 位置 | 说明 |
|---|---|---|
| `MAX_CODEC_GRAPHS` 4 → **3** | `code2wav.rs:381` | 实测省 3.3 GB |
| `bucket_frames` 加硬上界 `MAX_CODEC_WINDOW=256` | `code2wav.rs:351` | 杜绝 192 桶 2.3 GB 无界预留 |
| `decode_captured` 超界走未捕获路径 | `code2wav.rs:471` | 正确性兜底 |
| `max_emit_window()` 默认 96 → **16** | `model_runner/mod.rs:75` | 窗口恒 41 帧 → 只落 48 桶 |
| 起始 `emit_window` 也 clamp | `model_runner/mod.rs:201` | 大 `STREAM_FRAMES` 不再越级 |
| env：`APXINF_QWEN3TTS_CODEC_BUCKETS` / `_CODEC_GRAPHS` / `_MAX_WINDOW` | 同上 | 可按机型调 |

#### 窗口预算：为什么不是 2，也不是 4

一次 utterance 会碰 `{4, 16, 48}` 三个桶：首块和尾块落到 4/16，稳态窗口
`emit_window(16) + CODEC_LEFT_CONTEXT(25) = 41` 帧落 48 桶。

| `MAX_CODEC_GRAPHS` | 稳态桶集 | 后果 |
|---|---|---|
| 4（原） | `{16,48,96,192}` | arena ≈ **4.28 GiB**，`>18 s` 流式合成即命中 |
| **2（R3 第一版）** | `{4,16,48}` 装不下 | **每轮淘汰重捕获，TTFA 474 → 1208 ms** |
| **3（最终）** | `{4,16,48}` | 无淘汰，arena ≈ 0.98 GB（92+243+646 MB） |

> [!IMPORTANT]
> 把窗口从 96 改到 64 只是"不触发 192 桶"，稳态窗口仍是 89 帧 → 96 桶 → 需要第 4 张图。
> 必须把 `max_emit_window` 降到 16 才能把稳态压进 48 桶，与 `CODEC_GRAPHS=3` 配套。

### 4.3 ASR / qwen38

`qwen38`（27B 视觉模型）`MIN_KV_CAPACITY` 8192→2048 —— **预防性，不在语音链路**。
ASR 实际是 `cuda_qwen3_asr`，`KV_CAPACITY=1024` → 112 MiB，本来就不是瓶颈（此前"ASR KV 4 GB"是错的）。

## 5. 内存实测（VmRSS）

三模型同跑。**统一口径：跑完 6 轮 bench 之后的读数**（静置值另列）。

| 进程 | 改前 | 改后 | 省 |
|---|---|---|---|
| LLM `apxinf-llm-server` | 15.48 GB | **10.78 GB** | **−4.70 GB（−30 %）** |
| TTS `python` (8104) | 17.70 GB | **15.36 GB** | **−2.34 GB（−13 %）** |
| ASR `python` (8101) | 12.40 GB | 12.56 GB | 持平 |
| 合计 | 45.58 GB | **38.70 GB** | **−6.88 GB** |

静置值（服务 ready、未跑请求）：LLM 8.67 GB / TTS 10.85 GB / ASR 12.56 GB。
差额是 cuBLAS/cuDNN 工作区 + codec 图在首轮请求时捕获。

> [!IMPORTANT]
> **TTS 只省了 2.34 GB，不是最初估的 6.85 GB。** 原因：稳态仍需 `{4,16,48}` 三张
> codec 图（arena 各 92/243/646 MB），总计 ≈ 0.98 GB；改前 `{16,48,96,192}` 四张合计
> ≈ 4.28 GB。所以真实节省是 3.3 GB 的图，被「3 图 vs 4 图」抵消掉一部分。
> 想再省只能把窗口压到 8（只留 `{4,16}` ≈ 335 MB），代价是 chunk 更碎。

**ASR 的 12.56 GB 里，模型自己只占 0.4 GB。** R2 实测归因（`/proc/<pid>` + `nvmap/iovmm/clients`）：

| 项 | 大小 | 来源 |
|---|---|---|
| 权重 device 副本 | 4.70 GB | `weights.safetensors` = 4 698 564 352 B，精确吻合 |
| **cuBLAS 每-execution workspace 4 MiB × 546** | **2.18 GB** | `native/adapters/gemm/providers/cublas.cu:121` 硬编码 `4*1024*1024`，per `ExecutionKey`（含指针）唯一 |
| **cuBLASLt 每-execution workspace ~8 MiB × 593** | **4.74 GB** | `cublaslt.cu:343,370,422`，每个 GEMM 节点 × 每种形状一份 |
| EncodeWorkspace（`conv1`+`gelu1` 各 92 MB） | 262 MB | `encoder.rs:307-336`，`n=390` 时 |
| KV cache（28 层 × 2 × 1024 × 8 × 128 × 2 B） | 112 MiB | `cuda_qwen3_asr/config.rs:52` `KV_CAPACITY=1024` |
| Python/torch/CUDA host 侧 | ≈ 0.5 GB | smaps |

> [!TIP]
> ASR 唯一值得改的大头是那 **6.2 GB 的 per-execution GEMM workspace**：
> `cublasSetWorkspace` 本来就支持「一个 context 一个 buffer」，统一树里也已有
> `Scratch::bind` 这套机制（`native/framework/scratch.h:62-78`）。
> 这是本次没有做、但对 Orin NX 最有价值的一项。

## 6. 性能

### 6.1 端到端（`bench/turn_bench.py`，6 轮，同环境）

| 阶段 | TTFA p50 | TTS first | LLM ttft | ASR |
|---|---|---|---|---|
| 合并前 `apxinf_py.opt.so` | **469.4 ms** | 206.9 ms | 70.3 ms | 206-209 ms |
| unified + R3 第一版（`GRAPHS=2`） | 1207.8 ms | 971 ms | 37.6 ms | 201-211 ms |
| **unified + R3c（`GRAPHS=3` + 窗口 16）** | **390.9 ms** | **117.5 ms** | **38.6 ms** | 221-233 ms |

**相对合并前基线：TTFA −17 %（469 → 391 ms），TTS first −43 %（207 → 118 ms）。**

逐轮明细（R3c，稳态 2-5 轮）：TTFA 378.1 / 379.7 / 393.3 / 388.5 ms，
第 6 轮 510 ms（ASR 从 226 → 358 ms，一次调度抖动）。

第 1 轮是冷启（TTFA 2409.7 ms）—— codec 图首次捕获 + 首轮 cuBLAS 预热，与改前一致。

> [!NOTE]
> **`GRAPHS=2` 的 738 ms 退化全部来自 codec 图反复重捕获**，不是模型变慢：
> LLM ttft 实际从 70 → 38.6 ms（KV 变小反而更快），TTS first 从 207 → 971 ms 才是唯一病灶。
> 修复是把窗口从 64 降到 16、图数从 2 提到 3，让 `{4,16,48}` 全部常驻。

### 6.2 统计口径说明

上表 `ttfa_ms` 是 gateway 内部计时（`asr_done → 首个音频块`）。
`client_ttfa_ms` 在第 2-5 轮读到 0.91-0.94 ms，说明客户端在 `end_of_speech` 之前
就已经收到音频——这是流式 VAD 正常行为，不是异常。

> [!WARNING]
> 单次 6 轮 bench 的 p50 波动约 ±20 ms（第 5 轮 388.5 → 第 6 轮 510）。
> 若要拿「Orin NX 上是否达标」的结论，建议跑 20 轮取 p95，本轮没做。

## 7. Orin NX 16 GB 投影

按 §5 实测值算：

| 项 | AGX 实测 | 降配后 | 怎么降 |
|---|---|---|---|
| LLM | 10.78 GB | ~10.5 GB | RSS 里 4.69 GB 是权重、2.38 GB 是已释放的 pack 副本痕迹；KV 已降到 336 MiB，已是地板 |
| TTS | 15.36 GB | ~14.3 GB | `APXINF_QWEN3TTS_MAX_WINDOW=8` + `_CODEC_BUCKETS=4,16` → 只留 `{4,16}` ≈ 335 MB，再省 ~650 MB |
| ASR | 12.56 GB | **~6.5 GB** | 把 per-execution GEMM workspace 改成 per-context 共享，省 ~6.2 GB |
| 合计 | 38.70 GB | **~31.3 GB** | 仍超 |

> [!CAUTION]
> **即使把三项都降到地板，仍是 31 GB，16 GB 装不下。**
> 上 AGX 实测时三进程合计 38.7 GB（这台机器 61 GB 已经很紧）。
> NX 只有 16 GB，**必须做架构级改动**，不是调参能解决的。

### 三条硬路径（按收益排序）

| # | 方案 | 预估收益 | 难度 |
|---|---|---|---|
| **1** | **三模型合到同一进程** | **6-8 GB** | 高。现在 3 个进程各加载一份 cuDNN/cuBLAS 上下文（TTS 侧光 cudnn/cublas 就 9.5 GB），同进程可共享 context + allocator。这是唯一能一次省出 6 GB 以上的方案 |
| **2** | **ASR per-execution GEMM workspace 共享** | **≈ 6.2 GB** | 中。`cublasSetWorkspace` 本来支持 per-context，统一树已有 `Scratch::bind`；需保证同 handle 串行 |
| **3** | **TTS 窗口压到 8** | ~0.65 GB | 低。纯 env，代价是 chunk 变碎 |

若 1+2 都做：38.7 − 6 − 6.2 ≈ **26.5 GB**，仍差 10 GB。**
所以 16 GB 上真实可行的形态应该是「单进程 + 按需加载/卸载模型」或「只跑 LLM+TTS，ASR 上云/换小模型」——
这个结论建议在动手前先确认产品需求。

## 8. Review 结论

| 路 | 范围 | 状态 |
|---|---|---|
| R1 | LLM 内存（cuda_minicpm5） | ✅ 2 处必修 + 1 建议，**已全部修** |
| R3 | TTS 内存 + 量化（qwen3_tts） | ✅ 3 处必修，**已全部修**，另追加 R3c 重平衡 |
| R4 | cuda-new 合并 diff | ✅ 已回报，**0 处编译/链接级问题**，3 处登记 |
| R2 | ASR 内存 / KV / 偶发崩溃 | ✅ 已回报，**ASR 模型层与 pr219 零差异**，定位到 6.2 GB 可省 |
| R5 | 本轮 6 处改动 + 合并接缝（代码审查） | ✅ 4 条线索全部证伪；**另修 2 处真实缺陷**（R5b） |
| R6 | 未提交改动 + 新增文件全量审查（4 子智能体并行） | ✅ 2 处已修：① `lib.rs` 三个 CUDA 模块缺 `#[cfg(feature="cuda")]` → 默认 feature 构建 32 error（HEAD 为 0，合并引入的回归）；② `bf16_fa2_prefill_kv` 按 `kv_offset` 起跳 gather，而 `causal_prefill_into` 假定 rows `[0, kv_len)` → 分段 prefill 静默错位 |
| R6b | 新增 `serving/audio_*.py` 审查 | ✅ 2 处已修：① `audio_provider.transcribe()` 对 `stream=False` 取 `output.text`（mlx_audio 返回 segment 列表）→ 每次 ASR 都会 `provider_error`；② `audio_worker` 的 `provider.settle()` 在 `emit(Terminal)` 之后、try/except 之外，抛异常则 `ResourcesReleased` 永不发送、worker 以 SystemExit(2) 退出 |
| R7 | native CUDA/C++ 增量（conv1d cudnn 引擎枚举 + gemv rows2 + rope semantic 8 head-major cache + attention splitkv / head-major prefill / Scratch 重构 + code2wav ops，约 2500 行）+ 4 子智能体并行审查 | ✅ 1 处已修：`crates/apxinf-cuda-new/src/ops/code2wav.rs` 的 `rows_channels` 接受 rank-3 输入，但后续 11 处 `tensor_storage(..., &[rows, channels])` 要求精确 2-D shape → rank-3 输入必然报错；已新增 `rows_storage()` 从张量自身 `dims` 取 extent 替换。conv1d / gemv / rope / attention 均判 NOT-A-BUG；RoPE 审查员另标 1 处低风险内部不一致（scalar fallback 用 uint32 而 vec8 用 int64 做 cache 索引，需 cache > 2^32 元素才溢出，不可达） |
| R8 | GEMM workspace 共享（per-execution → per-thread，`vendor.h` 新增 `SharedWorkspacePool` + `cublas.cu` + `cublaslt.cu`） | ✅ 已完成并实测：把「每次 GEMM 各 `cudaMalloc` 一份 workspace」改成「每线程引用计数共享一份」。三条关键约束都是实测/审查逼出来的：① **引用计数归零也不能 `cudaFree`** —— R8 初版归零即释放，一轮 bench 后池被销毁，下轮重新分配（TTS 8 MiB 块 341→634）；② **扩容只能新开一块、旧块永不 free** —— `qwen3_tts/decode_graph.rs` 的 `capture` 会真跑一遍 prepare，指针被烘进 CUDA 图节点，解引用旧地址会写进已释放内存（静默错音，不是崩溃，与工作手册 §15 的 GraphWorkspace 陷阱同源）；③ **池必须是 `thread_local` 而非进程级 `static`** —— 服务是「一进程一 context」，但单测是「一线程一 context」，进程级 static 会让多个 context 并发写同一块（`cuda_gpt_sovits` 2 个用例偶发失败）。`APXINF_GEMM_SHARED_WORKSPACE=0` 可整体关闭。实测 nvmap **33.02 → 23.03 GiB（−9.99 GiB / −30.3%）**：TTS 12.37→7.09 GiB（RSS 15.28→9.34 GB）、ASR 10.88→8.98 GiB（RSS 12.53→10.03 GB）、LLM 9.77→6.96 GiB（RSS→8.7 GB，需单独重编 `llm-server` 才生效）。TTFA 无退化：20 轮 p50 **386.9 ms**、稳态 378–408 ms（基线 377–396）；复测 6 轮 p50 393.5 ms、min 383.7。ASR 217–235 ms、LLM ttft 38.4–39.4 ms、TTS first 117–121 ms，0 error |

### R1 关键结论
- KV 容量 5 处消费点全部来自 `model.rs:38` 的一次读取 → **一致**。
- `pack` 失败时 decode 能正确回退 per-projection GEMV（`unfused()` 有值），但 prefill 无回退路径 → 已改 fail-fast。
- 4096 容量下 KV 实测 ≈ 336 MiB（42 层 × 2 × 4096 × 128 × 4 B × 2）。

### R3 关键结论（OOM 级）
- 原默认 `MAX_CODEC_GRAPHS=4` + 无界 `bucket_frames` ⇒ `{16,48,96,192}` 四张图全驻留，arena ≈ **4.28 GiB**。**>18 s 的流式合成就命中**。
- `max_emit_window` 原默认 96 **等于没改**（增长上限本来 `.min(96)`）。
- **W8 量化是净增内存**：`register_w8()` 保留 BF16 副本（int8 ≈ BF16 的 1.5 倍）。且 registry 是 `'static` 永不清理，同进程 reload 会泄漏 + 地址复用误命中。

### R4 关键结论（cuda-new 合并）
- **199 个 `extern "C"` 声明 ↔ native 定义 100 % 配对**，5 个重点符号全是真实实现（非空桩）。
- `build.rs` 无"登记了但文件不存在"的条目；`._*` 全程排除。
- 3 处登记，均**不构成当前 bug**：

| # | 危险度 | 项 | 现状 |
|---|---|---|---|
| 1 | 中 | pr219 的 `single_token_attention_hd128` 快路径未并入 | ASR 走通用 attention 参考路径；`hd128_decode.rs` 精度门禁测试也未并入 |
| 2 | 低-中 | `RotateRowwiseI8`（pr219）整块缺失 | 唯一消费者 `cuda_minimax_h3_image` 未并入，无悬空引用 |
| 3 | 低 | pr275 `rope/launch.rs` 的 capture-retain 分支丢失 | 因 `ROTATION_MULTIMODAL_F32_IDS` 已整块删除，分支本来不可达；LLM decode 全走 `decode_rope`，**不会读到野指针** |

### R5 关键结论（本轮代码审查）

只审本轮实际改动的 6 处 + 合并引入的接口接缝，按 HIGH SIGNAL 标准（编译错、确定错误结果、明确规则违反）。

| 线索 | 位置 | 结论 | 证据 |
|---|---|---|---|
| `bucket_frames` 的 `min(MAX_CODEC_WINDOW)` 丢帧 | `code2wav.rs:365` | **证伪** | 穷举 `frames=1..256` × 默认/自定义桶 `{4}`/`{8}`/`{4,8}`/`{100}`，`padded < frames` 案例恒为 0；`frames>256` 已在 `:473` 走未捕获路径 |
| `decode_captured` 可被调用 `frames>256` | `code2wav.rs:473` | **证伪** | 唯一入口 `decode_window`（流式，窗口恒 ≤41 帧）与 `chunked_decode`（`CHUNK_SIZE=300`，已在 `:473` 分流）都受限 |
| `MAX_CODEC_GRAPHS=3` 与 `emit_window` 增长冲突 | `model_runner/mod.rs:265` | **证伪** | 实测序列 2→4→8→16，桶 `{4,16,16,48,48…}` 恒为 `{4,16,48}`；实机日志仅 3 次 capture，4 轮 bench 后仍为 3（零淘汰） |
| qwen38 `min_kv_capacity()` 未快照 | `qwen38/llm.rs:143,366` | **非缺陷** | `Qwen38.kv_capacity` 在 `:132` 由 `new_with_recipe_options` 入参 `capacity` 快照一次；两处 env 只在各自构造入口求值 |
| 容量契约 off-by-one | `llm_trait.rs:340` | **非缺陷** | 检查 `prompt+max_new<=limit`；decode 末位 `position = prompt+max_new-2`，峰值占用 `prompt+max_new-1`，检查在保守一端 |
| `prefill.rs` `as_tensor` 字节不匹配（上轮同类回归） | `prefill.rs:347,353,409,626,638` | **非缺陷** | 5 处形状均按 `seq`/`rows` 现算；`x`/`attn_proj`/`mlp_out` 已切 seq 视图（`patch_prefill_rows.py` 3 处修复完整） |

验证结果：

| 项 | 结果 |
|---|---|
| `cargo build -p apxinf-model --features cuda` | ✅ 38.13 s，0 error（22 既有 warning） |
| `cargo test --lib cuda_minicpm5` | ✅ 4 passed / 1 ignored（需 checkpoint） |
| `cargo test --lib qwen38` | ✅ 9 passed / 1 ignored |
| `cargo test --release -p apxinf-model --features cuda --lib` | ✅ **265 passed / 0 failed / 27 ignored**（26.4 s） |
| `cargo build -p apxinf-py --features cuda` | ✅ 增量 0.39 s |
| `cargo clippy` | ⛔ 工具链未装 `cargo-clippy`，无法运行 |
| 端到端 bench（R6 修复后，3 轮） | ✅ 稳态 TTFA **376–396 ms**，TTS first 119–120 ms，ASR 221–232 ms，LLM ttft 38.4 ms，无 error（首轮 2002 ms 为冷启 ASR 965 ms + codec 首捕） |
| 部署 `.so` md5 三处一致 | ✅ `e3060261cef3c7ead27630794b68f5a8`（R8F 重编后，探针已清除） |
| 内存（修复后） | LLM 10.07 / ASR 11.94 / TTS 14.60 / GW 0.13 GB，合计 **36.74 GB** |


### R5b 本轮实际修复的 2 处缺陷

#### 1. `APXINF_QWEN3TTS_MAX_WINDOW` 在 >96 区间静默失效（已修）

`model_runner/mod.rs:270` 的窗口增长是 `(emit_window * 2).min(96).min(cap)`。`.min(96)` 先于 `.min(cap)` 生效，
所以设 `APXINF_QWEN3TTS_MAX_WINDOW=128` 时窗口仍停在 96。

- **为何是真 bug**：该变量文档写的是 upper bound，结果 >96 区间无效；且停在 96 会让 codec 窗口 = 96+25 = 121 帧
  → 192 桶（~2.3 GB），**恰好是这个变量要避免的**。
- **修法**：`.min(96)` → `.min(cap)`（`cap` 默认 16，本身已是严格上界）。
- **验证**：默认配置仍只捕 `{4,16,48}` 三张图；`MAX_WINDOW=128` 跑一句 13.76 s 音频后新增 **96 帧图**
  （workspace 1.14 GB），说明变量真正生效。

#### 2. `deploy3.sh` 用 `cp -f` 就地覆盖 site-packages 的 `.so`，会当场杀死 ASR（已修）

`cp -f` 是 truncate + 重写同一 inode。ASR worker 已把那个 `.so` mmap 进地址空间，页面被改后触发 SIGBUS，
进程**无声退出**。这是早前「ASR 偶发消失」的真实复现路径 —— 这次不是 kill 轮询 shell，而是部署脚本本身。

- **修法**：`cp` 到同目录 `.new` 再 `mv -f`（rename 原子，新路径指向新 inode，运行中进程继续用旧 inode）。
- **验证**：部署前 ASR PID 24691；部署后同一 PID 继续存活、8101 仍在听。

### R6 本轮实际修复的 5 处缺陷

| # | 文件:行 | 缺陷 | 影响 | 修法 |
|:-:|---|---|---|---|
| 1 | `crates/apxinf-model/src/lib.rs:41-46` | `cuda_minicpm5` / `cuda_qwen3_asr` / `cuda_qwen3_tts` 三个模块声明缺 `#[cfg(feature = "cuda")]`，但模块内全部 `use apxinf_cuda_new::…`（optional 依赖） | 默认 feature 下 `cargo build -p apxinf-model` **32 error**；HEAD `7656b17` 为 0 error → 合并引入的回归 | 三处声明加门禁；默认 / `--features cuda` / workspace 根三种配置均 0 error |
| 2 | `crates/apxinf-cuda-new/src/runtime/attention.rs:318-359` | `bf16_fa2_prefill_kv` 用 `kv_offset` 起跳 gather，产出 rows `[kv_offset, kv_offset+kv_len)`；下游 `causal_prefill_into` 按 `query_start = kv_len - seq_len` 假定 rows `[0, kv_len)` | 分段 prefill（`kv_offset = cache_len > 0`）K/V 整体错位 `kv_offset` 行，且读越 `max_seq_len` 尾部 → 静默错误输出 | 删除该 helper 的 `kv_offset` 参数，固定从 row 0 gather；`causal_prefill_into` 的前置合同写进 doc comment |
| 3 | `python/apxinf/apxinf/serving/audio_provider.py:124` | `stream=False` 时 mlx_audio STT 返回 segment **列表**，却取 `output.text` | 每次 ASR 抛 `AttributeError` → 统一折叠成 `provider_error` | 兼容 `str` / `list` / 带 `.text` 三种返回，列表用 `"".join` |
| 4 | `python/apxinf/apxinf/serving/audio_worker.py:203` | `provider.settle()` 位于 `emit(Terminal)` 之后、`try/except` 之外 | `settle()` 抛异常则 `ResourcesReleased` 永不发送，`run()` 以 `SystemExit(2)` 退出，lease 与输出文件悬空 | 包一层 `try/except` 并打日志，保证 release 一定发出 |
| 5 | `crates/apxinf-cuda-new/src/runtime/attention.rs:487-497` | `sdpa_prefill_into` 的两条分支都假定 query 占据 cache 尾部（FA2 head-major 路径根本没有 offset 参数），但无任何校验 | 窗口化 / 半填 cache 的 query 静默关注错误行 | 前置断言 `kv_offset + seq_len == kv_len`，不满足直接报错，把静默错位改成显式失败 |

> `audio_*.py` 4 个文件目前**尚未接入任何调用方**（全仓 grep 只命中自身），因此第 3、4 条不影响当前 8101/8104 链路；属新增代码的接缝修补。

### R6 判定为 NOT-A-BUG 的高风险点

| 项 | 结论 |
|---|---|
| `provider_scratch` 向上取整到 1 MiB 后返回 `len() = capacity` | native 侧只做 `lse_bytes < required_lse` 的下界检查（`attention/execution.cpp:646`），多余容量无害 |
| `gemv_stream_pair` 仅按元素总数校验 `2K` / `2N` 布局 | 全仓唯一调用方 `qwen3_tts/decoder.rs:40` 固定传 `[2,K]` / `[2,N]`；native `gemv.cu` 另对 `K%32`/`N%64` 返回负状态 |
| `sdpa_prefill_into` 未做 dtype 校验（BF16-only gather） | 唯一调用方 `cuda_minicpm5/prefill.rs:409` 已用 `dtype == DType::BF16 && head_dim == 128` 门禁 |
| `audio_worker` 的 `seen_commands` / `seen_keys` 无界增长 | 模块未接入调用方；接入时须改为有界或按 epoch 清空（已登记） |

<!-- R6-SECTION-END -->

### ASR KV（R2 核实）
- **`KV_CAPACITY=1024`，28 层 txt tower，8 KV heads，head_dim 128，BF16** → **112 MiB**。
- 音频塔（24 层 encoder）**不分配 KV**：走打包序列 + 窗口非因果 attention，Q/K/V 是当层临时 buffer 的 view。
- `KV_CAPACITY` 是 `const`，**无 env 开关**（`cuda_qwen3_asr` 只有 4 个 env，全是打点/调试）。建议**不加**：只值 112 MiB，加了会破坏编译期形状签名（`PrefillWorkspace` / `StageSession` / captured graph 全依赖它）。
- `cuda_qwen3_asr` 与 pr219 `diff -rq` **零差异** —— 本次合并未触碰 ASR 模型层。

### ASR 偶发崩溃（R2 定位）
`layer 16 kv attention (kv_len 33): no Attention fallback satisfies the Spec and Policy`

| 项 | 结论 |
|---|---|
| 抛出点 | `native/adapters/attention/execution.cpp:259-260`，`APXINF_STATUS_UNSUPPORTED` |
| 为何叫 CUDA 错 | Rust 侧 `ffi/abi/status.rs:21` 把任何非 0 native status 包成 `Error::Cuda` —— **诊断缺陷** |
| `kv_len=33` 参与筛选吗 | **不参与**。`dynamic_decode=1` 时送进 native 的是 `key_tokens = key_capacity = 1024`，`kv_len` 只出现在错误字符串里。`kv_len=33` 只是「`prompt_len=32` 的首个 decode step」 |
| 哪个候选本该接住 | `custom-kv-cache-attention`（`candidates.cpp:411-414`），它只要求 `sem=KV_CACHE & BF16 & SEPARATE & Flexible`，ASR 全满足；workspace 需求 64 KiB ≪ 256 MiB 上限 |
| 真实机制（假设） | 只能是「`supports_device` 整体返回 false」或「每个候选在 `prepare()` 里抛 `Failure` 并被 `execution.cpp:236-242` 吞掉」。最像 A：一次 `cudaGetDeviceProperties` 抖动；或 B：`custom` 的 64 KiB `cudaMalloc` 瞬时失败（当时常驻已 10.89 GB） |
| 为何 3/3 不复现 | 一次性驱动查询/分配失败，与 A/B 都自洽 |
| 未验证 | 需要给 `prepare_first_supported` 的被吞异常加 stderr 日志；pr219 的 `.so` 没有 `APXINF_ATTENTION_REPORT`，现网抓不到 |

### TTS 量化 A/B（历史 `/tmp/ab_w8.log`）

| 文本 | BF16 时长 | INT8 时长 | 差 |
|---|---|---|---|
| 好的。 | 0.480 s | 0.480 s | 0 % |
| 今天天气不错，适合出门散步。 | 2.560 s | 2.400 s | **−6.3 %** ⚠️ |
| 建议您查看当地气象预报… | 4.960 s | 5.120 s | **+3.2 %** ⚠️ |

机理：int8 只影响 `gemm_into` 的 `M=1` decode 路径（prefill 与 codec 不受影响），
talker 每帧 greedy argmax 在 near-tie 上翻转 → 自回归放大 → EOS 落在不同帧。
2.56 s→2.40 s 正好是 32 帧→30 帧，**提前 2 帧终止**，不是 codec 内部错乱。

**结论：int8 改变韵律/时长，不能当 parity。建议只作可选性能档，默认关。**

## 9. 服务状态（最后一轮）

| 端口 | 服务 | .so / 二进制 |
|---|---|---|
| 8100 | gateway | — |
| 8101 | ASR | venv `site-packages`（unified + R6 + R7 + R8F，md5 `e3060261…`） |
| 8102 | LLM | `llm-server/target/release/apxinf-llm-server`（unified） |
| 8104 | TTS | `/tmp/q3t/apxinf_py.so`（unified + R3c + R6 + R7 + R8F，md5 `e3060261…`） |
| 8103 | gpt_sovits | 不启用 |

> [!NOTE]
> `/tmp/q3t` 在 orin 重启后会被清空。`deploy3.sh` 已改成 `mkdir -p /tmp/q3t` 后拷贝。
> 新增单服务重启脚本：`restart_llm.sh` / `restart_asr.sh` / `restart_tts.sh` / `restart_gw.sh`
> （都在 `/tmp/`，重启后需重新 scp；本地副本在 artifact 的 `scratch/` 下）。

## 10. 遗留风险

1. **ASR 进程“无声消失”已排除**：此前观察到 3 次，事后定位为**本次会话自己的操作失误**——
   `task-4350` 的远端命令是 `restart_asr.sh; restart_tts.sh`，kill 掉那个 shell 时
   把刚启动的 ASR 一并带走了。
   实测否定：当前 ASR 已稳定运行 5 min+，连续 3 次 `/transcribe` 均返回
   `"今天天气怎么样？"`（热态 201 ms），RSS 三次完全一致 `12 864 708 608 B`（零增长）。
   同时排除了另一个假设：**nvmap IOVMM 未耗尽**（`free_size` = 24.1 GB 可分配、已用 33.06 GiB）。
2. **orin 主机 19:18 重启**过一次（`up 0 min`，`/tmp` 被清空）。原因不明：`dmesg -l err,warn,crit`
   自启动后只有 camera/ethernet 的既有噪声，无 OOM kill 记录。**建议检查电源/散热**。
3. **`ops/rope/launch.rs` 缺 pr275 的 capture-retain 分支** —— R4 已论证当前 5 条捕获链路都不触发，**不是 bug**，但若日后恢复 fractional mRoPE 必须一起补。
4. **W8 registry 跨模型泄漏**（R3 #6）：`'static` map 以 device 指针为 key，reload 会复用旧 int8 权重。
5. **`hd128` 单 token 快路径缺失**（R4 #1）—— 若 ASR 是延迟瓶颈需从 pr219 补。
6. **`MAX_NEW_TOKENS=512` 是死常量**（R2 #4）—— 运行时实际是 `min(caller, 1023-prompt_len)`，Python 默认 224。文档与实现不一致。
7. 首轮冷启 TTFA 2.4 s（codec 首次捕获 + cuBLAS 预热），不是稳态。
8. bench 只跑了 6 轮，p50 波动 ±20 ms。**Orin NX 验收建议 20 轮取 p95。**
9. **KV 4096 的容量边界（R5 新增）**：`gateway/session_orchestrator.py:501` history 上限 21 条 + `max_tokens=256` ⇒ prompt ≈ 2820、合计 ≈ 3076 < 4096 ✅。若 `max_tokens=1024` ⇒ ≈ 3844 ✅；`max_tokens=2048` ⇒ ≈ 4868 ❌。超限由 `llm_trait.rs:340` 返回明确错误、`llm-server` 转 500/SSE error，**不会污染 KV**。需长回答时设 `APXINF_MINICPM5_KV_CAPACITY=8192`（KV 0.33→0.67 GB）。
10. ~~**`APXINF_QWEN3TTS_MAX_WINDOW` 在 >96 区间无效**~~ —— **R5b 已修**：`model_runner/mod.rs:270` 改为 `(emit_window*2).min(cap)`，重编后 `apxinf-py` md5 `9e5c5095a0b5a153b59d6807ede953c4`（R5b 时点值；当前见 §9）。已验证默认只捕 `{4,16,48}`、`MAX_WINDOW=128` 能新增 96 帧图。
    **注意**：把 `MAX_WINDOW` 提到 >32 会让稳态窗口 57 帧 → 96 桶，驻留图集变 `{4,16,48,96}`，而 `MAX_CODEC_GRAPHS=3` 会开始淘汰 → TTFA 抖动。要调大窗口必须同时调 `APXINF_QWEN3TTS_CODEC_GRAPHS`。

11. **`deploy3.sh` 曾用 `cp -f` 覆盖 site-packages 的 `.so`，会杀死正在运行的 ASR**（R5b 已修）。
    `cp -f` = truncate + 重写同一 inode，已 mmap 该 `.so` 的进程触发 SIGBUS 后无声退出。
    现改为 `cp` 到 `.new` + `mv -f` 原子替换。**改 `.so` 后仍需重启对应 worker** 才会加载新代码，
    只是不再会导致进程崩溃。

12. **`serving/audio_*.py` 尚未接入调用方**（全仓 grep 只命中自身）。R6 修的是新增代码的接缝缺陷；
    接入时还需处理 `audio_worker` 的 `seen_commands` / `seen_keys` **无界增长**（每来一个 Submit 加一条，
    从不清理），否则会长程泄漏内存并永久锁死任意 request_id/attempt 复用。

## 11. 复现命令

```sh
# 全链 bench
cd ~/Projects/users/wangchaofan/apxinf-voice
.venv/bin/python bench/turn_bench.py --wav bench/input_zh_weather.wav --rounds 6

# 部署 unified 到三个真实加载点
bash /tmp/deploy3.sh

# 单服务重启（不碰其它）
bash /tmp/restart_tts.sh
bash /tmp/restart_asr.sh
bash /tmp/restart_llm.sh

# 重编
cd ~/Projects/users/wangchaofan/apxinf-unified
cargo build --release -p apxinf-py --features cuda     # → libapxinf_py.so
cd ~/Projects/users/wangchaofan/apxinf-voice/llm-server
cargo build --release                                   # → apxinf-llm-server
```
