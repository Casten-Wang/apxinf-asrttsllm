# NX 16GB 落地账本（AGX Orin 实测）

最后更新：2026-12-14 14:15 CST
口径：**竖表全部 `[实测]`，除特别标注**。所有数字来自 `nvmap` / `smaps_rollup` / 端到端 bench，非估算。

---

## 0. 一句话状态

显存从起点 **28.2 GiB 压到 16.05 GiB**（−12.15 GiB），三项质量门全部通过。
但距 NX 可用 **13.93 GiB** 仍差 **约 2.1 GiB**，且 **NX 自 12:00 起断电离线**，所以「在 NX 上跑通」这一步**未完成、未验证**。

---

## 1. 现在板上（干净四服务，实测）

| 服务 | 端口 | nvmap MiB | 宿主 Pss_Anon MiB |
|---|---:|---:|---:|
| gateway | 8100 | — | 83 |
| ASR Qwen3-ASR-0.6B | 8101 | 2,573 | 779 |
| LLM MiniCPM5-2B | 8102 | 5,461 | 360 |
| TTS Qwen3-TTS-12Hz-1.7B | 8104 | 5,964 | 831 |
| **合计** | | **13,998** | **2,053** |

**计入 NX 的真实数字 = 13,998 + 2,053 = 16,051 MiB = 15.68 GiB**
NX `MemTotal` 15,280 MiB，可用约 13,926 MiB → **仍差 2,125 MiB**。

> [!IMPORTANT]
> **RSS 已包含 nvmap，二者不可相加。** 这是本项目此前所有"账对不上"的根因：
> ASR `VmRSS` 3,456 MiB = `smaps` 901 MiB + `nvmap` 2,571 MiB。
> 正确口径是 `nvmap + Pss_Anon`，不是 `nvmap + RSS`。

---

## 2. 已达到的收益（相对起点）

| 服务 | 起点 nvmap | 现在 | 省 |
|---|---:|---:|---:|
| ASR | 9,201（1.7B 时代） | 2,573 | **−6,628** |
| ASR | 6,212（0.6B 修前） | 2,573 | **−3,639** |
| LLM | 8,498 | 5,461 | **−3,037** |
| TTS | 9,092 | 5,964 | **−3,128** |
| **nvmap 合计** | **23,802** | **13,998** | **−9,804 MiB（−9.57 GiB）** |
| 宿主合计 | 5,960（RSS） | 2,053（Pss_Anon） | **−3,907** |

### 三条真实原因（都不在"换模型"上）

1. **每个 prepared execution 建一个 cuBLAS handle（每个永久 8 MiB）**
   `cublas.cu::prepare_cublas` 原本为每次准备建 handler，plan 驻留到进程结束。
   独立复现：`cublasCreate × 50 → +50 个 8 MiB 块`；`cublasDestroy × 50 → 归零`；`cublasLtCreate × 50 → +0`。
   改为 `thread_local` 共享 handle 后：LLM 8 MiB 块 **44 → 2**（42 个是 `wo` 权重，2 个是 context）。
2. **变长 prefill 每遇新句长就新增一套计划**
   TTS 每新句长 **+1,366 MiB / +179 handles** → 改固定容量后 **+0**。
   LLM 同构缺陷 → 改后 **+0**。这是 TTS/LLM 各 −3 GiB 的主因。
3. **glibc 堆滞留**（非 GPU）
   `safetensors.rs:269` 的 `mmap[..].to_vec()` 释放后 glibc 不归还 arena。
   三个纯环境变量（`MALLOC_MMAP_THRESHOLD_=131072`、`MALLOC_TRIM_THRESHOLD_=131072`、`MALLOC_ARENA_MAX=2`）：
   TTS RSS 2,278 → 865，ASR 3,682 → 924。

---

## 3. 质量门（全部通过，实测）

| 门 | 结果 |
|---|---|
| TTS 1.7B 往返 CER（5 句） | **0.000** |
| LLM 12 题 A/B（改前 vs 改后） | **12/12 逐字节相同** |
| 端到端 `turn_bench --rounds 10`（干净环境） | **10/10 通过**，首包 p50 **318.0 ms**（min 311.6 / max 465.2 仅首轮冷启） |
| 端到端分解（稳态） | ASR 173 ms + LLM TTFT 88 ms + TTS 首包 132 ms |

---

## 4. 明确否决的手段

| 手段 | 账面收益 | 否决理由 |
|---|---:|---|
| **LLM 换 MiniCPM5-1B** | −2,895 MiB | **质量不可接受**。对「把空调调到26度」答「好的，我将为您设置空调温度为26度。请稍等片刻。」——**谎称已执行**，产品级事故；闰年答 28 天；把上下文缺失归因为「没有访问您个人信息的权限」。 |
| **TTS 换 0.6B** | −1,813 MiB | 命令句退化：5 句里 2 句只吐「嗯。」跑满失控保护。陈述句 CER 0.000，命令句失效，不可用。 |
| 三模型合并单进程 | **+786 MiB**（更差） | 三个 arena 令 8 MiB 桶碎片化 |
| LLM W8/int8 | 带宽收益、非容量 | `logs_full` 已惰性；`safetensors` 无 `I8` 分支 |
| KV cache f32→bf16 | 168 MiB | 只占缺口 8%，要动 attention 数值，性价比不成立 |
| `vendor.h` 共享池 | — | **已撤销的历史误报**，A/B 干净对比为 0 |

---

## 5. 本轮撤回的错误结论（不得再出现）

| 撤回项 | 错因 |
|---|---|
| 「小张量 2 MiB 地板浪费 1,961 MiB」 | 探针实测 `32×512KiB → +16 MiB`，驱动会打包，不存在每张量独占一块 |
| 「`PREFILL_CACHE_LENGTHS` 99→2 省 824 MiB」 | **加载中途读数**；稳态 5,964.4，零收益 |
| 「99→1 省 2,014 MiB」 | 同上，稳态仍是 5,964.4 |
| 「`vendor.h` 共享池省 4.5 GiB」 | 冷态比热态，已撤销 |
| 「`STREAM_FRAMES=8`+`FIXED_WINDOW` 省 326 MiB，可用」 | **首包 103 → 329 ms（短）/ 731 ms（长），慢 3–7 倍**。省 326 MiB 换用户可感知退化，不可接受 |
| 「生产存在 3 GiB codec 尖峰风险」 | 实测跑飞一句只让 nvmap 5,140 → 5,964（+824 MiB），**与正常稳态一致，无 256 帧桶**。`budget_seconds` 把 max_seconds 限到 `1.0+0.6×字数`≈2.2 s（26 帧），进不了 256 桶 |

### 尾窗分片补丁的真实有效性（重要）

| 事实 | 值 |
|---|---|
| 生产 `so_cb17` 编译时间 | 12:31:31 |
| `model_runner/mod.rs` 补丁时间 | 13:00:48（**晚 29 分钟**）|
| ⇒ 补丁在现役 SO 里吗 | **不在** |
| 用 13:01 新 SO 测 0.6B | 仍抓 **256 帧图 3,044,906,752 B** |
| ⇒ 补丁修得了 warmup 吗 | **修不了**。256 桶来自 warmup 的 `collect` 路径（`CHUNK_SIZE=300`），不是 `streaming` 路径 |

结论：该补丁是**正确的防御性改动**（防止将来 streaming 长尾窗），但对当前 1.7B 生产环境**无收益、无风险**；对 0.6B 的 256 桶**无效**。

> [!WARNING]
> 共同错因：**在模型加载完成前采数**。本轮犯了三次。
> 规则：任何显存数字必须同时给出 `etime` 与「ready in」日志行，否则不算数。

---

## 6. 剩余缺口 2,125 MiB —— 我手上没有已验证手段

| 候选 | 上限 | 实测结果 |
|---|---:|---|
| TTS codec 图 3→2 张（`STREAM_FRAMES=8`+`FIXED_WINDOW`） | 326 MiB | **实测成立但否决**：首包 103 → 329/731 ms |
| TTS 尾窗分片（`model_runner/mod.rs`） | 0 | 正确防御性改动，对 1.7B **无收益**；warmup 走 `collect` 不经此路径 |
| ASR 2 MiB 桶 214 个 | ~200 | KV + plan 碎片，无低风险解法 |
| KV cache f32→bf16 | 168 MiB | 只占 8%，要动 attention 数值，**不授权** |
| LLM 换 1B | 2,895 | **质量否决** |

---

## 7. NX 状态（阻塞项）

| 项 | 值 |
|---|---|
| 地址 | 10.30.15.92 |
| 最后可达 | 2026-12-14 12:00:57 |
| 现状（14:15） | `ping` 100% 丢包、ARP 无响应、22 端口关闭 |
| 子网全扫 | 25 台主机 22 端口开放，**无第二台 Jetson** |
| 断线前状态 | 8 核 + 7 个 `nvcc`/`cicc`/`ptxas` + 2 个 `cc1plus` 满载；另有 `opencode` 占 99.5% CPU 已跑 24:53 |
| **决定性证据** | 同批 Jetson `.36`/`.64`/`.130`：**ping 2/2 通、ARP DELAY（活跃）**；只有 `.92` 是 **ping 0/2、ARP INCOMPLETE** ⇒ 整机断电/panic，非网络侧 |
| 我的责任 | 启动了 `cargo build` 但**未加 `-j` 限制**，8 核打满。下次须 `-j 4` + `nice -n 19` |
| 判断 | 整机宕机/断电，非 WiFi 掉线（ARP 层无应答） |
| 需要 | **人工查看电源/网口/风扇** |

---

## 7.5 orin1 自身隐患（影响后续测量可信度）

| 项 | 值 |
|---|---|
| `nvme0` I/O timeout 次数 | **32**（最新 14:13–14:14） |
| 症状 | 进程卡 `D (disk sleep)`，栈 `folio_wait_bit_common → filemap_fault` |
| SMART 健康 | `critical_warning=0`、`percentage_used=0%`、`spare=100%`、44 °C ⇒ **硬件正常** |
| 磁盘占用 | `/dev/nvme0n1p1` **91%（803G/937G，剩 87G）** |
| 影响 | 已多次导致测试进程卡死、读数失效（本轮 3 次）|
| 建议 | **清理磁盘**，否则后续测量仍有假阴性 |

---

## 8. 未提交改动清单

`apxinf-unified`：
- `crates/apxinf-model/src/qwen3_tts/decoder.rs` — 固定容量 prefill（备份 `/tmp/decoder.rs.bak4`）
- `crates/apxinf-model/src/qwen3_tts/model.rs` — 固定地址 prefill 输入（备份 `/tmp/model.rs.bak3`）
- `crates/apxinf-model/src/cuda_minicpm5/prefill.rs` — 固定容量 prefill（备份 `/tmp/apx_bak/prefill.rs.orig`）
- `crates/apxinf-model/src/cuda_qwen3_tts/model_runner/mod.rs` — **尾窗分片（本轮新增）**（备份 `/tmp/mod.rs.bak5`）
- `crates/apxinf-cuda-new/native/adapters/gemm/providers/cublas.cu` — **共享 handle（核心修复）**（备份 `/tmp/cublas.cu.bak2`）
- `crates/apxinf-cuda-new/native/adapters/attention/providers/wide_bf16.cu` — 共享 handle（未被任何模型走到）
- `crates/apxinf-cuda-new/src/buffer.rs` — `[rsalloc]` 调试 backtrace（**收尾时须还原**）
- `crates/apxinf-cuda-new/native/adapters/gemm/providers/cublaslt.cu` — `[ws-lt]` 调试（**收尾时须还原**）
- `crates/apxinf-model/src/cuda_minicpm5/config.rs` — 1B 白名单（**已决定回滚**）

`apxinf-voice`：
- `scripts/start_qwen3_stack.sh` — `MALLOC_*`、`so_cb17`、`vp_17`、`asr06cb`（`PREFILL_CACHE_LENGTHS` 已改回 99）

**未 commit、未 push。**
