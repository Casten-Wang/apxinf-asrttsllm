# Qwen3-ASR conv-stack gelu 原地写回 —— 修复报告

时间：2026-12-14 16:20–16:50（orin1）
仓库：`/home/wwxq/Projects/users/wangchaofan/apxinf-unified`（分支 `wangchaofan/tts-workspace-merge`，未切分支、未 push、未 reset）

## 1. 改动

唯一改动文件：`crates/apxinf-model/src/cuda_qwen3_asr/model/encoder.rs`（+32 / −16）

| 位置 | 改动前 | 改动后 |
|---|---|---|
| `:217-233` struct `EncodeWorkspace` | `gelu1/2/3` 注释为“gelu 后的独立缓冲” | 注释改为“`convN` 的零拷贝 rank-2 别名视图，gelu 原地写回” |
| `:319-332` `EncodeWorkspace::alloc` | `conv1: alloc([30,50,64,480])`、`gelu1: alloc([96000,480])`、`conv2: alloc(...)`、`gelu2: alloc([24000,480])`、`conv3: alloc(...)`、`gelu3: alloc([6240,480])` —— 6 次分配 | `let conv1 = alloc(...)`; `let gelu1 = conv1.reshape([96000,480])` … 三对均为“先分配 conv，再把 gelu 做成同一 GPU handle 的 reshape 视图”，只剩 3 次分配 |
| `:394-397` conv stack 注释 | “each gelu its persistent flattened buffer” | “each gelu transforms that same buffer in place through its flattened rank-2 alias view” |
| `:414 / :432 / :450` 调用点 | `gelu_exact_into(ctx, &ws.convN, &mut ws.geluN)` | **文本不变**，但现在 `ws.geluN` 与 `ws.convN` 是同一块显存 → 变成原地写回 |

### 为什么用 `reshape` 别名而不是字面上的 `&mut ws.conv1`

`gelu_exact_into` 的文档契约（`encoder.rs:91-96`）要求 `out` **已经是 rank-2 扁平缓冲**，它只把 `input` 展平成 `[rows, cols]`。直接写
`gelu_exact_into(ctx, &ws.conv1.clone(), &mut ws.conv1)` 会把 rank-4 的 `ws.conv1` 当 `out` 传进去，违反该契约。
因此改为：分配 `conv1` 后立即 `gelu1 = conv1.reshape([rows1, CONV_CH])`（`apxinf-core/src/tensor.rs:339-372`：GPU tensor 的 reshape 只 clone handle，零拷贝、不新增 nvmap），
`ws.gelu1` 与 `ws.conv1` 指向同一块显存。效果与要求完全一致（同一块显存读→写），且不需要 `clone()` 的借用绕行，调用点一个字都没动。

### 别名安全性（已核对，未改动任何 kernel）

- kernel 逐元素读 `input[i]` 再写 `output[i]`：`activation.cuh:428-446`、`pointwise.cuh:143-156`
- `pointwise/contracts.rs:425-433`：`source == output` 的完全重合被明确允许，只有**部分重叠**才报错（`storage_ranges_overlap` 前先判 `source != output`）
- 三处 conv 缓冲在被 gelu 覆盖后都不再被读：`conv1` 只出现在 `:319/:407/:414`，`conv2` `:321/:425/:432`，`conv3` `:323/:443/:450`；`stages.conv3_out` 走 `deep_clone`，不受影响

## 2. 构建与部署

| 项 | 值 |
|---|---|
| 构建命令 | `flock /tmp/apxinf_build.lock -c 'CARGO_BUILD_JOBS=3 nice -n 19 cargo build --release -p apxinf-py --features cuda,extension-module,nx-asr-06b'` |

> [!IMPORTANT] 构建 APX-ASR 必须带 `--features cuda,extension-module,nx-asr-06b`
> 漏掉 `nx-asr-06b` 会按 1.7B 几何（`ENC_DMODEL=1024`）编译，而 0.6B 检查点权重是 896 列，启动预热时炸在
> `gemm a=[390,7680] b=[7680,896]: GEMM tensor device/dtype/shape mismatch`，uvicorn 直接 `Application startup failed`。
> `crates/apxinf-model/src/cuda_qwen3_asr/config.rs:36-57` 用该 feature 切换 `geom` 模块。
| 耗时 | 1m19s（增量），无 error；`cuda_qwen3_asr` 相关只剩既有 warning（`frontend.rs:91` unused `k_heads`）。未出现 `gelu` 字段未使用告警 |
| 新 .so | `~/.nx16g/asr_gelu1/apxinf_py.so`，38,778,168 B |
| 新 .so md5 | `9c4b265464d8bbc1fd3e719a87246067` |
| 现役 .so（asr06cb） | `7dd570faf5f90c36b1cf552a02663f64`，38,772,288 B；已备份到 `~/.nx16g/asr06cb_backup_1214/apxinf_py.so`（md5 相同） |
| 新 pid | 612963，`QWEN3_ASR_SO_DIR=/home/wwxq/.nx16g/asr_gelu1` |

> 踩坑记录：第一次构建漏了 `nx-asr-06b`，启动时 `gemm a=[390,7680] b=[7680,896]` shape mismatch（0.6B 权重 896 vs 默认 1.7B 的 `ENC_DMODEL=1024`）。已立即回滚到 `asr06cb`（pid 606044）恢复服务，再按正确特性重建。与本次代码改动无关。

## 3. 验收

### 3.1 nvmap（同条件，重启后仅跑内置 1 s 预热）

| | 修复前 (asr06cb) | 修复后 (asr_gelu1) | 差 |
|---|---|---|---|
| total | **2,568.51 MiB** | **2,452.93 MiB** | **−115.58 MiB** |
| handles | 535 | 532 | −3 |

目标 2,452.94 ± 5 MiB → **实测 2,452.93，命中**。

>10 MiB 直方图：

| MiB | 修复前 count | 修复后 count | 说明 |
|---|---|---|---|
| 296.7500 | 2 | 2 | — |
| 197.7539 | 1 | 1 | — |
| 87.8906 | **2** | **1** | conv1 + gelu1 → 只剩 conv1 |
| 51.4180 | 1 | 1 | — |
| 37.5000 | 1 | 1 | — |
| 21.9727 | **2** | **1** | conv2 + gelu2 → 只剩 conv2 |
| 16.0000 | 1 | 1 | — |
| 13.1250 | 1 | 1 | — |
| 12.0000 | 28 | 28 | — |
| <10 (合计 MiB) | 496 个 / 1,103.48 | 495 个 / 1,097.77 | gelu3(5.7148) 消失 |

同条件下再跑 5 条 wav 后复测：修复前 2,590.51 MiB / 546 handles → 修复后 2,474.93 MiB / 543 handles，**同样 −115.58 MiB / −3 handles**。

### 3.2 转写一致性（同一批 5 条 16 kHz wav，逐字比较）

语料固定冻结在 `/tmp/asr_gelu_eval/wav16k/`：1 条原生 16 kHz 真实录音 + 4 条 48 kHz 用 `resample_poly(...,1,3)` 降到 16 kHz 后落盘（引擎硬性要求 16 kHz）。

| wav | 时长 | 逐字相同 | 修复前 text == 修复后 text |
|---|---|---|---|
| 01_zh_weather | 1.04s | ✅ | 今天天气怎么样？ |
| 02_eager_F02T1 | 13.68s | ✅ | 二零一七年，有个二十七岁的年轻人写了一本书，里面三句话被全网骂：“他说三十岁之前不要买房，不要结婚，不要买车。”说实话，我第一次看到，也想骂他。 |
| 03_eager_F09T2 | 3.84s | ✅ | 今天天气不错，我们出去走走吧，顺便买点水果回家。 |
| 04_eager_F07T2 | 5.40s | ✅ | 今天天气不错，我们出去走走吧，顺便买点水果回家。 |
| 05_eager_Y03T2 | 4.08s | ✅ | 今天天气不错，我们出去走走吧，顺便买点水果回家。 |

`ALL_IDENTICAL = True (5 items)`；`valid_tokens` / `stopped_reason` 也一致。延迟略降（3462→3397 ms 等，属噪声范围）。

### 3.3 health

- `GET 127.0.0.1:8101/health` → **200** `{"status":"ok","engine":"qwen3_asr"}`
- `POST /transcribe`（真实 wav）→ **200** `{"text":"今天天气怎么样？","valid_tokens":5,"stopped_reason":"eos","asr_ms":386.54,...}`

## 3.4 固化进现役目录（防“整栈重启退回旧版”）

`start_qwen3_stack.sh:51` 的 `QWEN3_ASR_SO_DIR` 默认仍是 `~/.nx16g/asr06cb`，若只把新 .so 放在 `asr_gelu1`，任何人跑整栈重启都会静悄悄退回 2,568.51。已按方案 A 固化：

| 步骤 | 结果 |
|---|---|
| 备份完整性复核 | `~/.nx16g/asr06cb_backup_1214/apxinf_py.so` = `7dd570faf5f90c36b1cf552a02663f64` ✅（与覆盖前现役版一致） |
| 覆盖前确认无人映射旧 .so | `grep -l nx16g/asr06cb/apxinf_py.so /proc/*/maps` → 无 |
| 覆盖方式 | `cp` 到 `apxinf_py.so.tmp` 再 `mv -f`（换 inode，不留半截文件） |
| 覆盖后 `~/.nx16g/asr06cb/apxinf_py.so` | `9c4b265464d8bbc1fd3e719a87246067` ✅（= 修复版） |
| 脚本解析出的值 | `QWEN3_ASR_SO_DIR="${APXINF_ASR_SO_DIR:-/home/wwxq/.nx16g/asr06cb}"` → `/home/wwxq/.nx16g/asr06cb` → md5 `9c4b2654…` |

结论：**脚本一个字没改，脚本指向的 .so 就是修复版**。以后任何人的整栈重启都自动带上 −115.58 MiB。
（`bench/nvmap_diag_1214/launch.sh:9` 也硬编码 `asr06cb`，同样自动吃到修复。）
未重启 8101 验证——当前 pid 612963 跑的就是同一 md5 的同一份构建。

## 4. 未触碰确认

| 端口 | pid | 状态 |
|---|---|---|
| 8100 | 216272 | 未动 |
| 8101 | 612963 | 本次重启（原 502917 → … → 612963） |
| 8102 | 584854 | 未动（bf16 生产） |
| 8104 | 553201 | 未动 |

- 全程未用 `pkill -f`；每次只对精确 PID `ps -o pid,lstart,cmd -p` 确认后 `kill`
- 未 `git checkout/reset --hard/clean -fd`、未删 `target`、未切分支、未 push
- `cuda_minicpm5/*`、`llm-server/*` 一个字节未改（`git diff --stat` 里它们的改动是我进场前就存在的）
- 编译始终 `CARGO_BUILD_JOBS=3` + `nice -n 19` + `flock /tmp/apxinf_build.lock`
