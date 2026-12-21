# 交接文档 — NX 16GB 显存压缩

生成时间：2026-12-14 14:25 CST
交接人：AI（会话 `28168a3b`）
状态：**开发已停止**，等接收方接手

---

## 0. 30 秒速览

| 项 | 值 |
|---|---|
| 起点显存 | **28.2 GiB**（三模型 nvmap 加总） |
| 现在显存 | **16,056 MiB ≈ 15.7 GiB**（nvmap 14,002 + 宿主 Pss_Anon 2,054） |
| 已压缩 | **−12.5 GiB** |
| NX 可用 | 13,926 MiB |
| **仍差** | **≈ 2.1 GiB**（宿主口径 Pss_Anon 在 2.0–2.4 GiB 间抖动，故缺口区间 2.1–2.5 GiB）⇒ **目前装不进 NX** |
| 质量门 | 全过（TTS CER 0.000 / LLM 12/12 逐字节相同 / 端到端 10/10） |
| NX 硬件 | **自 12:00 断电离线至今**，需人工上电 |

---

## 0.5 接收地址（一句话）

```
ssh orin1
cd /home/wwxq/nx16g_handover            # 79 MB 展开目录
# 或直接取单文件打包：/home/wwxq/nx16g_handover.tar.gz   (22 MB)
# 注：每次重打包 md5 都会变，校验收到的实际文件即可
```

| 内容 | 路径 |
|---|---|
| 全部改动的 patch（11 文件，+521/−164） | `apxinf-unified-uncommitted.patch` |
| `git status` 快照 | `git-status.txt` |
| 所有源文件改前备份 + 测量脚本 + CUDA 探针 | `backups/` |
| Mac 侧 scratch（62 个脚本/探针） | `mac_scratch/` |
| 本交接文档 | `HANDOVER.md`、`nx-ledger.md` |
| 现役启动脚本 | `start_qwen3_stack.sh` |

（原始 `/tmp` 版本仍在，但 `/tmp` 会被清，**以 `nx16g_handover/` 为准**。）

---

## 1. 代码在哪（全部在 orin1，**未 commit、未 push**）

`ssh orin1` = 10.30.14.37

### 仓库 1：主仓

```
/home/wwxq/Projects/users/wangchaofan/apxinf-unified
分支：wangchaofan/nx-16g-fit
HEAD：ce45782
```

**11 个文件已修改，diff 共 +521 / −164：**

| 文件 | 改了什么 | 必要性 |
|---|---|---|
| `crates/apxinf-cuda-new/native/adapters/gemm/providers/cublas.cu` | **核心修复**：`prepare_cublas` 由「每次准备建一个 handle」改为 `thread_local` 共享 handle；`math_mode` 移到 launch 时按需设置 | **必须**，LLM −3 GiB 的来源 |
| `crates/apxinf-model/src/qwen3_tts/decoder.rs` | TTS 固定容量 prefill（`PREFILL_CAPACITY=256`，`capacity`/`live` 双计数，`view_rows`/`view_elems` 收窄） | **必须**，TTS −3.1 GiB 的来源 |
| `crates/apxinf-model/src/qwen3_tts/model.rs` | 固定地址 `prefill_inputs` | **必须**，配合上一条 |
| `crates/apxinf-model/src/cuda_minicpm5/prefill.rs` | LLM 固定容量 prefill（`DEFAULT_PREFILL_CAPACITY=512`，env `APXINF_MINICPM5_PREFILL_CAPACITY`） | **必须**，防句长增长 |
| `crates/apxinf-cuda-new/native/adapters/attention/providers/wide_bf16.cu` | ~~共享 handle（同 cublas 模式）~~ —— **已核实：14:23 `git status` 无此文件，改动未落盘**。该路径未被任何模型走到，无需补 | 无影响 |
| `crates/apxinf-model/src/cuda_qwen3_tts/model_runner/mod.rs` | 尾窗 emit 分片（防 streaming 长尾窗进 256 帧桶） | 防御性，对 1.7B **零收益** |
| `crates/apxinf-py/Cargo.toml` | `nx-asr-06b` / `nx-tts-06b` feature 透传 | 构建 0.6B 几何需要 |
| `crates/apxinf-cuda-new/native/adapters/gemm/providers/vendor.h` | 池增长策略改动 | ⚠️ **实测 0 收益，应还原但未还原**（见 §5） |
| `crates/apxinf-cuda-new/src/buffer.rs` | `[rsalloc]` 调试 backtrace | ⚠️ **调试代码，收尾须删** |
| `crates/apxinf-cuda-new/native/adapters/gemm/providers/cublaslt.cu` | `[ws-lt]` 调试 fprintf | ⚠️ **调试代码，收尾须删** |
| `crates/apxinf-cuda-new/src/ops/gemm/contracts.rs` + `src/workspace.rs` | `APXINF_GEMM_WORKSPACE_LIMIT_MIB` 旋钮 + scratch 池 | ⚠️ 默认 256 时惰性；**设 0 或 8 会崩**，建议还原 |

### 仓库 2：语音栈（**不是 git 仓库**，直接改文件）

```
/home/wwxq/Projects/users/wangchaofan/apxinf-voice
scripts/start_qwen3_stack.sh   ← 唯一改动文件
```

改动内容：
- 加三个环境变量 `MALLOC_MMAP_THRESHOLD_=131072`、`MALLOC_TRIM_THRESHOLD_=131072`、`MALLOC_ARENA_MAX=2`（**宿主内存 −4.1 GiB，零代码改动**）
- `APXINF_TTS_SO_DIR` → `$HOME/.nx16g/so_cb17`
- `APXINF_QWEN3TTS_VOICEPACK` → `$HOME/.nx16g/vp_17`
- `APXINF_ASR_SO_DIR` → `$HOME/.nx16g/asr06cb`
- `APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS` 保持 `99`（实测改 2/1 无收益，已改回）

---

## 2. 构建产物（已编译好，可直接用）

| 目录 | feature | 用途 | 状态 |
|---|---|---|---|
| `~/.nx16g/so_cb17/apxinf_py.so` | `cuda,extension-module` | **TTS 1.7B 生产**（12:31:31 编译） | 在用 |
| `~/.nx16g/asr06cb/apxinf_py.so` | `cuda,extension-module,nx-asr-06b` | **ASR 0.6B 生产** | 在用 |
| `~/.nx16g/so_cb1/apxinf_py.so` | `cuda,extension-module,nx-tts-06b` | TTS 0.6B（质量否决） | 备用 |
| `~/.nx16g/so_cb1b/apxinf_py.so` | 同上 + 尾窗分片（13:01） | TTS 0.6B 修复版 | 备用 |

⚠️ **`so_cb17`（12:31:31）不含 13:00:48 的 `mod.rs` 尾窗分片补丁。** 要含补丁须重编。

重建命令：
```bash
export PATH=$HOME/.cargo/bin:$PATH
cd /home/wwxq/Projects/users/wangchaofan/apxinf-unified
cargo build --release -p apxinf-py --features cuda,extension-module        # 1.7B
cargo build --release -p apxinf-py --features cuda,extension-module,nx-tts-06b   # 0.6B TTS
cargo build --release -p apxinf-py --features cuda,extension-module,nx-asr-06b   # 0.6B ASR
```
LLM 服务单独编：`apxinf-voice/llm-server`（`--release`）。

---

## 3. 备份（回滚用，都在 orin1 `/tmp`）

| 备份 | 对应文件 |
|---|---|
| `/tmp/cublas.cu.bak2` | `cublas.cu` 改前 |
| `/tmp/vendor.h.bak2` | `vendor.h` 改前 |
| `/tmp/buffer.rs.bak` | `buffer.rs` 改前 |
| `/tmp/decoder.rs.bak4` | `decoder.rs` 改前 |
| `/tmp/model.rs.bak3` | `model.rs` 改前 |
| `/tmp/mod.rs.bak5` | `model_runner/mod.rs` 改前 |
| `/tmp/contracts.rs.bak` | `contracts.rs` 改前 |
| `/tmp/apx_bak/prefill.rs.orig` | `cuda_minicpm5/prefill.rs` 改前 |
| `/tmp/apx_bak/config.rs.orig2` | `cuda_minicpm5/config.rs` 改前（1B 白名单） |
| `/tmp/apx_bak/bin_orig`、`bin_fixed` | LLM 二进制 A/B 对照 |
| `/tmp/start_qwen3_stack.sh.bak5` | 启动脚本改前 |
| `/tmp/gemmbak/` | GEMM 相关 6 文件 |

✅ **已全部拷贝到 `orin1:/home/wwxq/nx16g_handover/backups/`（77 MB，含 `apx_bak/`、`gemmbak/`、全部脚本与探针）。** 这是权威副本，`/tmp` 可被清。

---

## 4. 测量脚本与工具

**在 orin1 `/tmp/`**（可直接用）：

| 脚本 | 用途 |
|---|---|
| `/tmp/stack_mem.sh [label]` | 四服务 RSS / nvmap / 8MiB 块数 |
| `/tmp/footprint.sh` | **诚实口径**：nvmap + Pss_Anon + Pss_File（NX 预算用这个） |
| `/tmp/nvbuckets.sh <pid>` | 单进程 nvmap 直方图 |
| `/tmp/tts_side.sh <SO> <MODEL> <VP> <PORT> <TAG> [env...]` | 起隔离 TTS 实例，**不碰 8104** |
| `/tmp/clean_tts.sh` | 杀掉所有非 8104 的 TTS 实例 |
| `/tmp/rt_port.py <port> [text...]` | 往返 CER 测试（TTS → ASR） |
| `/tmp/tensor_floor.py` | safetensors 字节级对账 |
| `/tmp/asr_run.sh`、`/tmp/asr_run2.sh` | ASR 测量 |
| `/tmp/sync_to_nx.sh` | 推 9 个源文件到 NX（带 md5 校验） |

**本机（Mac）** `/Users/wwxq/Documents/ApxInf_December/scratch/`：
- `rt_port.py`、`tts_side.sh`、`clean_tts.sh`、`footprint.sh`、`nvbuckets.sh`、`llm_ab.py`
- CUDA 探针：`handle_probe2.cu`、`granule_probe{,2,3,4}.cu`
- `alloc_sim.py`、`tensor_floor.py`

---

## 5. ⚠️ 必须知道的坑（否则会重复我的错误）

### 5.1 口径陷阱：**RSS 已包含 nvmap，不能相加**

```
ASR: VmRSS 3,456 MiB = smaps 901 MiB + nvmap 2,571 MiB
```
正确口径：**`nvmap + Pss_Anon`**。这是本项目所有"账对不上"的根源。

### 5.2 测量铁律：**加载没完成前采的全是假数**

本轮我因此误报 3 次。任何显存数字必须同时给出：
- 进程 `etime`
- 日志里的 `ready in` / `listening` 行

否则不算数。

### 5.3 `vendor.h` 改动**未还原**

`git status` 显示 `M`，diff 有 7 增 3 删。**实测 0 收益**（干净 A/B，PCM 字节完全相同）。**接手请还原**：
```bash
cp /tmp/vendor.h.bak2 crates/apxinf-cuda-new/native/adapters/gemm/providers/vendor.h
```

### 5.4 调试代码还在

- `buffer.rs`：`[rsalloc]` backtrace（`APXINF_TRACE_ALLOC` 开关，阈值已降到 1 MiB）
- `cublaslt.cu`：`[ws-lt]` fprintf（`APXINF_GEMM_WS_TRACE` 开关）
- `contracts.rs`：`APXINF_GEMM_WORKSPACE_LIMIT_MIB` 旋钮，**设 0 或 8 会崩**

### 5.5 orin1 磁盘 91% 满，NVMe 在超时

32 次 `nvme0 I/O timeout`，进程会卡 `D` 状态。SMART 健康正常，但**磁盘只剩 87G / 937G**。本轮因此 3 次测试卡死。**建议先清盘再测。**

### 5.6 板上有其他人的进程

`voice-ime-asr`（pid 421379）是同事的基准测试，**不要动**。

---

## 6. 已否决的手段（别再试，都有实测依据）

| 手段 | 账面 | 否决依据 |
|---|---|---|
| **LLM 换 MiniCPM5-1B** | −2,895 MiB | 对「把空调调到26度」答**「好的，我将为您设置空调温度为26度。请稍等片刻。」**（谎称已执行）；闰年答 28 天 |
| **TTS 换 0.6B** | −1,813 MiB | 5 句里 2 句命令句只吐「嗯。」跑满失控保护。陈述句 CER 0.000，命令句失效 |
| **`STREAM_FRAMES=8`+`FIXED_WINDOW`** | −326 MiB | 首包 103 → **329 ms（短）/ 731 ms（长）** |
| 三模型合并单进程 | **+786 MiB** | 三 arena 令 8 MiB 桶碎片化 |
| LLM W8/int8 | 带宽非容量 | `safetensors` 无 `I8` 分支 |
| KV cache f32→bf16 | 168 MiB | 只占缺口 8%，要动 attention 数值 |
| `PREFILL_CACHE_LENGTHS` 99→2 / →1 | **0** | 稳态都是 5,964.4 |
| 小张量 2 MiB 地板 | **0** | 探针：`32×512KiB` 只 +16 MiB，驱动会打包 |
| `LD_PRELOAD` cudaMalloc 拦截 | — | `.so` 绑的是 versioned 符号，unshim 不上 |

---

## 7. 剩余缺口 2,130 MiB — 我没找到可信路径

唯一还有量级的地方：

| 候选 | 上限 | 状态 |
|---|---:|---|
| TTS codec 图（48帧 571 MiB 是最大一张） | ~300–570 | 想省必然牺牲首包延迟（已实测） |
| ASR 2 MiB 桶 214 个 | ~200 | KV + plan 碎片，无低风险解法 |
| LLM 权重 5,150 MiB（占 LLM 的 94%） | 只能量化 | 需新写 int8 prefill 路径，工程量大 |

**判断**：靠软件再压 2.1 GiB，在保持 1.7B 质量 + 当前延迟的前提下，我没有证据说做得到。

---

## 8. 接手后建议的第一步

1. ~~抢救备份~~ ✅ **已完成** → `/home/wwxq/nx16g_handover/`
2. **还原噪音**：`vendor.h`、删 `buffer.rs`/`cublaslt.cu` 调试代码
3. **重编生产 SO**（含全部有效补丁），跑一遍质量门：
   - `rt_port.py 8104` → 应得 CER 0.000
   - `turn_bench.py --wav bench/input_zh_weather.wav --rounds 10` → 应得 10/10、p50 ≈ 318 ms
4. **清 orin1 磁盘**（91% 满）
5. **NX 上电后**：先跑 `/tmp/sync_to_nx.sh`，在 NX 上编（**务必 `cargo build -j 4` + `nice -n 19`**，上次我满核 8 路 nvcc 打满后机器就断线了）
6. NX 上**没有免密 sudo** ⇒ `/sys/kernel/debug/nvmap` 读不到，只能用 `free -m` 的 `MemAvailable` + `tegrastats`，**所有数字须标 `[NX 替代口径]`**

---

## 9. 相关文档

- 完整账本：`/Users/wwxq/.gemini/antigravity/brain/28168a3b-a48d-47c7-b57c-613558b8c48d/nx-ledger.md`
- 争用分析报告（841 行，需按本轮结论更新 §8.6/§9）：`orin1:~/Projects/users/wangchaofan/apxinf-unified/devlocal/nx-16g-fit/report.md`
- TTS 残余块归因：`/Users/wwxq/.gemini/antigravity/brain/0a5e6840-5781-4533-a0d3-a7502c60237e/scratch/tts_residual_findings.md`
