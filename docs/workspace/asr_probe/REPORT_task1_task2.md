# ASR(8101) 剩余两大项：调查报告

只读调查 + 无代码改动。所有数字均有原始输出支撑，见文末"原始输出"。

---

## 0. 结论先行

1. **约 470 MiB 的"神秘非张量缓冲"最大一块不是 KV，也不是 attention，而是音频塔 conv2d 的 im2col 缓冲**：
   `conv2d2` 一项就 **197.75 MiB**，`conv2d3` 再加 **51.42 MiB**，合计 **249.17 MiB**，超过一半。
2. **KV cache 只有 112 MiB，而且它在 `from_pretrained` 就已存在**，属于那 216 MiB "基线"的一部分 —— 所以父 agent 的基线里其实混进了 KV。真正的 CUDA 上下文/cuBLAS/cuDNN 只有 **103.98 MiB**（实测）。
3. **37.50 MiB 那个块不是 cuDNN conv workspace，是 libcudart 自己的 context 块** —— 单独加载 libcudart 并初始化 context 就能复现出 37.5 / 7.29 / 5.20 三个块，位置在 `from_pretrained` 之前。
4. **任务 2 的判定：升稳态 +320.48 MiB，峰值一分不降 → 不该做。** 改成固定 30 s 容量后，1 s 音频也会建出 30 s 的整套 shapes，稳态从 **2568.51 → 2888.99**。
5. **同时纠正一个前提："长音频靠 `STALE_GENERATIONS=2` 回收"不成立** —— ASR 从不调用 `retire_stale_bindings()`（`grep` 结果 0）。真正让内存退回去的是**签名不匹配 → 整份 workspace drop 重建**；回到 1 s 时那 +312.48 MiB 确实退回了，净残留仅 **+8 MiB**，所以**不是泄漏**。

---

## 1. 全量对账（把 2568.51 MiB 拆干净）

| 组成 | MiB | 句柄 | 依据 |
|---|---:|---:|---|
| `from_pretrained` 基线 | 215.98 | 232 | 实测 nvmap `2_pretrained` |
| 　— 其中 CUDA context / cuBLAS / cuDNN | 103.98 | 176 | `z1.py`：89.91 @cudart + 10.07 @cublasCreate + 4.00 @cudnnCreate |
| 　— 其中 KV cache | 112.00 | 56 | 28 层 × 2(k,v) × `[KV_CAPACITY=1024, 1024]` bf16 = 2 MiB/块 |
| 首次 prepare 增量（含权重合并重排） | 2352.53 | 303 | 实测 nvmap `3_warm1s` − `2_pretrained` |
| **总计** | **2568.51** | **535** | 实测 nvmap `3_warm1s` |

再把 2352.53 拆成"权重"与"非张量 runtime"（`reconcile2.py`，逐个尺寸精确抵消）：

| 组成 | MiB | 依据 |
|---|---:|---|
| 权重（586 张量，driver 取整） | 1824.42 | 精确字节 1,876,143,360 = 1789.23 MiB；其中 578 块 ≥1 MiB（1823.04）+ 303 块 <1 MiB（1.38） |
| **非张量 runtime** | **528.11** | 下面第 2 节 |
| 小计 | 2352.53 | 对账闭合 ✓ |

> 句柄数不能按张量个数算：586 个张量合并进更少的句柄（`reconcile2.py` 里那批 4096/8192 负项就是打包的痕迹），所以真实句柄增量是 **+303**，而非 +586。

**父 agent 的"~216 MiB 基线"需要修正**：它 = 112.00 MiB KV cache + 103.98 MiB 真·vendor 基线。KV 在 `from_pretrained` 就已分配完（`DecodeState::alloc`，`model/mod.rs:96` → `model_runner/decode.rs:96`），所以它落在"基线"里，不是首次 prepare 的增量。

---

## 2. 任务 1：>10 MiB 非张量块逐项表

`N_CHUNKS=30, CONV_K=3, CONV_CH=480, bf16=2B`（`config.rs:14-25`）。

| # | 项 | MiB | 字节 | 文件:行号 | 计算式 | 必需性 | 可否降 |
|---|---|---:|---:|---|---|---|---|
| 1 | **conv2d2 im2col** | **197.7539** | 207,360,000 | `crates/apxinf-cuda-new/native/adapters/conv2d.cu:247-250` | rows=30·25·32=24000；k=480·3·3=4320；24000·4320·2 | 必需（cuBLASLt 快路径） | ✅ 可降：见 §2.1 |
| 2 | **conv1** | **87.8906** | 92,160,000 | `.../cuda_qwen3_asr/model/encoder.rs:312` | 30·50·64·480·2 | 必需 | ⚠️ 与 #3 重复 |
| 3 | **gelu1** | **87.8906** | 92,160,000 | `model/encoder.rs:313` | rows1=96000；96000·480·2 | **冗余副本** | ✅ 可原地写，省 87.89 |
| 4 | **conv2d3 im2col** | **51.4160** | 53,913,600 (nvmap +2048) | `conv2d.cu:247-250` | rows=30·13·16=6240；6240·4320·2 | 必需 | ✅ 可与 #1 共用 |
| 5 | **CUDA runtime context** | **37.5000** | 39,321,600 | libcudart 内部（非本仓库） | 实测：仅 `cudaFree(NULL)` 初始化 context 即出现 | 必需 | ❌ |
| 6 | **conv2** | **21.9727** | 23,040,000 | `model/encoder.rs:314` | 30·25·32·480·2 | 必需 | ⚠️ 与 #7 重复 |
| 7 | **gelu2** | **21.9727** | 23,040,000 | `model/encoder.rs:315` | rows2=12000；12000·480·2 | **冗余副本** | ✅ 原地，省 21.97 |
| 8 | **StageSession arena** | **16.0000** | 16,777,216 | `.../cuda_qwen3_asr/model/mod.rs:32`（常量），创建于 `mod.rs:205-208` | 字面量 `16*1024*1024` | 必需 | ❌ frontend 峰值 ≈ 13.68 MiB，余量仅 2.3 MiB，**不宜缩** |
| — | **小计 #1–#4、#6–#8**（首次 prepare 新增的 >10 MiB 非张量） | **484.90** | | | | | |
| — | #5 不计入增量（`from_pretrained` 就有，属 103.98 MiB vendor 基线） | — | | | | | |
| 9 | `audio.conv_out.w` | 13.1250 | 13,762,560 | 权重 `[7680,896]` | 7680·896·2 | 权重 | 只能量化 |
| 10 | `text.layers.N.mlp.gate_up.w` ×28 | 12.0000 | 12,582,912 | 权重 `[1024,6144]` | 1024·6144·2 | 权重 | 只能量化 |
| 11 | audio tower fc1/fc2 ×36 | 6.1250 | 6,422,528 | 权重 `[896,3584]`/`[3584,896]` | 896·3584·2 | 权重 | 只能量化 |
| 12 | `text.layers.N.mlp.down.w` ×28 | 6.0000 | 6,291,456 | 权重 | 1024·3072·2 | 权重 | 只能量化 |
| 13 | conv1d/conv2d 权重 ×56 | 4.0000 | 4,194,304 | 权重 | 见 checkpoint | 权重 | 只能量化 |

补充（<10 MiB 但已刻意核对）：
- `conv2d1` im2col = 96000·9·2 = **1,728,000 = 1.6479 MiB**（`conv2d.cu:247-250`），在 nvmap 里正是 `1 × 1728000`。
- `gelu3`/flat `[390,7680]` = **5,990,400 = 5.7129 MiB**（`encoder.rs:317`；nvmap 记 5,992,448，+2048 是 nvmap 记账开销，见 §2.3）。
- `conv2d2.w`/`conv2d3.w` = 480·480·9·2 = **4,147,200**（nvmap 4,149,248）—— **是权重**，不是 runtime。
- provider scratch 池块 **8,388,608**（`workspace.rs:765-796`，1 MiB 粒度）。

### 2.1 关于"470 MiB"这个数字

父 agent 给的 ~470 MiB 是**非张量 runtime 中 >10 MiB 的部分**（实测 **496.33 MiB**）。完整增量是 **528.11 MiB**（`reconcile2.py`，warm − pretrained − weights，逐尺寸精确抵消）：

```
handles: pretrained=232 (215.98 MiB)  warm=535 (2568.51 MiB)
weights: 586 tensors, 1824.42 MiB

--- residual = warm - pretrained - weights ---
   207360000  197.7539 MiB  d=  +1    +197.75 MiB   ← conv2d2 im2col
    92160000   87.8906 MiB  d=  +2    +175.78 MiB   ← conv1 + gelu1
    53915648   51.4180 MiB  d=  +1     +51.42 MiB   ← conv2d3 im2col
    23040000   21.9727 MiB  d=  +2     +43.95 MiB   ← conv2 + gelu2
    16777216   16.0000 MiB  d=  +1     +16.00 MiB   ← STAGE_WORKSPACE_BYTES
     8388608    8.0000 MiB  d=  +1      +8.00 MiB   ← provider scratch 池
     5992448    5.7148 MiB  d=  +2     +11.43 MiB   ← gelu3 [390,7680] ×2
     4194304    4.0000 MiB  d=  +2      +8.00 MiB   ← prepare_cublas + CudaBuffer
     3317760    3.1641 MiB  d=  +1      +3.16 MiB   ← 小项，未逐项归属
     2097152    2.0000 MiB  d=  +7     +14.00 MiB
      106496    0.1016 MiB  d=  -1      -0.10 MiB   ← 负项：586 个小张量
       24576    0.0234 MiB  d=  -1      -0.02 MiB     被打包进更少的大缓冲
       12288    0.0117 MiB  d=  -1      -0.01 MiB
        8192    0.0078 MiB  d= -18      -0.14 MiB
        4096    0.0039 MiB  d=-282      -1.10 MiB

residual: -283 handles  +528.11 MiB
```

>10 MiB 子集 = 197.75+175.78+51.42+43.95+16.00+11.43 = **496.33 MiB**，与父 agent 的 ~470 同量级。

`3317760 = 3.1641 MiB`：3,317,760 不匹配任何 `alloc(ctx, dims)` 的显式尺寸，也不匹配任何权重。**<10 MiB，明确标注为"未逐项归属"**，不影响任何结论。

### 2.2 唯一有实质收益的一项：im2col

`conv2d.cu:242-250`：
```cpp
const int64_t rows = spec.batch * spec.out_h * spec.out_w;
plan->im2col_bytes = rows * gemm_k * conv_element_bytes(spec);
check_cuda(cudaMalloc(&plan->im2col_buffer, plan->im2col_bytes));
```
它按**整个 conv 输出**开一场 im2col，而 ASR 永远只跑 30 s 全窗。三条 conv 的 im2col 合计 **250.82 MiB**，但三者是**串行**执行的，生命周期不重叠。

- 共用一块 `max(rows·k)` 的 im2col scratch：197.75 + 51.42 + 1.65 → **197.75**，省 **53.07 MiB**。
- 让它落在 execution session 的 arena/scratch 里而不是 `cudaMalloc` 私有块：还能连带去掉每次 rebuild 的重分配（见 §3.3）。

⚠️ 但 `conv2d.cu` 属于所有模型共用，按父 agent 的约束**不改**，仅作为建议记录。

### 2.3 关于 nvmap 的 +2048 B

`53,913,600 → 53,915,648`、`5,990,400 → 5,992,448`、`4,147,200 → 4,149,248` 都恰好 +2048。hooks 抓到的原始请求尺寸是干净的那个，nvmap 是加了句柄开销的那个。**不要把这 +2048 当成泄漏或另一次分配。**

---

## 3. 任务 2：prepared execution 的 key 机制 + 固定 30 s 容量的判定

### 3.1 key 是什么

`crates/apxinf-cuda-new/src/ops/gemm/gemm_execution.rs:15-40`：

```rust
struct ExecutionKey {
    spec: abi::Spec,        // ← 内含 spec.m（行数）
    device: usize,
    a: usize, b: usize,     // ← 原始缓冲地址
    bias: usize, residual: usize,
    a_scales: usize, b_scales: usize, ...
    output: usize, stream: usize,
    ...
}
```
`ExecutionKey::new` 在 `gemm_execution.rs:41`。**key = 完整 spec（含 `m`）+ a/b/out 等原始指针**。因此：
- prompt 长度变 → `m` 变 → key 变 → 一套新的 prepared plan；
- 中间缓冲重建（地址变）→ key 也变。

### 3.2 在哪创建、在哪缓存、STALE_GENERATIONS 在哪生效

| 位置 | 内容 |
|---|---|
| `workspace.rs:234` | `struct TypedExecutionCache<K,V>(HashMap<K,(Rc<V>, Cell<u64>)>)` |
| `workspace.rs:262` | `fn lookup` —— 命中就把 `used` 置为当前 generation |
| `workspace.rs:277` | `fn store` |
| `workspace.rs:252` | `ExecutionSessionInner.caches: RefCell<HashMap<TypeId, Box<dyn ExecutionCache>>>` |
| `workspace.rs:25` | `pub(crate) const STALE_GENERATIONS: u64 = 2;` |
| `workspace.rs:243-246` | `retire_unused`：`.retain(\|_, (_, used)\| generation.saturating_sub(used.get()) < STALE_GENERATIONS)` |
| `workspace.rs:254` / `:351` | 开关 `retire_stale_bindings: bool`，**默认 `false`** |
| `workspace.rs:370-375` | `pub fn retire_stale_bindings(mut self) -> Self` —— 唯一的开启入口（opt-in） |
| `workspace.rs:493-497` | 门闩：`if prepare && result.is_ok() && session.inner.retire_stale_bindings { ... retire_unused ... }` |

**关键事实：ASR 模块从未调用 `retire_stale_bindings()`。**
```
$ grep -rn "retire_stale_bindings" crates/apxinf-model/src/cuda_qwen3_asr/ | wc -l
0
```
→ `STALE_GENERATIONS` 对 8101 **根本没生效**。

### 3.3 那 +312 MiB 到底是怎么退回去的

不是 STALE_GENERATIONS，是**签名不匹配 → 整份 workspace 被 drop 重建**：

| 结构 | 签名 | 重建点 |
|---|---|---|
| `EncodeWorkspace` | `sig: (valid_frames, n)`，`encoder.rs:341-343` `matches()` | `encoder.rs:283-291` `*ws = Some(EncodeWorkspace::alloc(..))` |
| `PrefillWorkspace` | `tokens`，`model/decoder.rs:460-469` `w.tokens != tokens` | `decoder.rs:472-499` |
| `StageSession` | `valid_frames`，`model/mod.rs:41-44` | `model/mod.rs:196-215`，`*slot = None` 后新建 `ExecutionSession::with_capacity(16 MiB)` |

**实测（g9，raw 见 §4.3）**：

```
3_warm1s     h=535 2568.51 MiB
5_30s_first  h=663 2888.99 MiB     (+128 handles, +320.48)
6_30s_again  h=663 2888.99 MiB     (+0, +0.00)
7_back1s     h=539 2576.51 MiB     (-124 handles, -312.48)
```
净残留 = **+4 句柄 / +8.00 MiB**（provider scratch 池长到这个尺寸后不缩）。

所以：**是锯齿，不是泄漏**。父 agent 的怀疑"不是泄漏"成立；但"靠 STALE_GENERATIONS=2 回收"这个机制描述**不成立**。

### 3.4 +320.48 MiB 的构成（全部已用字节算术验算）

```
=== grow to 30 s : 3_warm1s -> 5_30s_first  (+128 handles, +320.48 MiB) ===
     5591040   5.3320 MiB  d= +18   +95.98 MiB   = 18 × 390·3584·4  (f32 [390,3584])
     5013504   4.7812 MiB  d=  +1    +4.78 MiB   =      408·3072·4  (f32 [408,3072])
     2797568   2.6680 MiB  d=  +2    +5.34 MiB   =  2 × 390·3584·2  (bf16)
     2506752   2.3906 MiB  d=  +1    +2.39 MiB   =      408·3072·2  (bf16)
     2097152   2.0000 MiB  d=+106  +212.00 MiB   ← 其中 91 个的真实请求是 1,397,760 B
```

那 91 个 1,397,760 B 的块：**1,397,760 = 390·896·4**，即 `[390, 896]` 的 **f32** 中间结果 —— 是 encode 塔 18 层里每层的 bf16 GEMM 走了 **cuBLAS fallback**、而 `common_projection_dtype` 为其返回 F32 投影缓冲（`gemm/providers/custom.cu:78-88`）。

- 实占 91 × 1.3330 = **121.31 MiB**，nvmap 计 91 × 2 = **182.00 MiB**，**纯取整浪费 60.69 MiB**。
- 加上 18 × 5.5910 = **95.98 MiB** 的 f32 `[390,3584]`，**f32 投影中间件合计 217.29 MiB**。这是一条比固定容量更值得做的优化线（走 native bias epilogue 就是 bf16，直接省一半）。

> 这里正好印证父 agent 的判断：**不要动 `PROVIDER_SCRATCH_GRANULARITY`**。这点按来自**驱动的 1–2 MiB 一律取整到 2 MiB** 的规则，不是 provider scratch 的 1 MiB 粒度；把粒度调成 2 MiB 只会让 ≤1 MiB 的块也变 2 MiB，反向变差。

### 3.5 固定容量模板（TTS 那段，已读）

`crates/apxinf-model/src/qwen3_tts/decoder.rs`：

- `:26` `pub(crate) const PREFILL_CAPACITY: usize = 256;` —— 注释写明"Fixed so every prompt length reuses one set of buffers and one set of prepared execution plans. Must not exceed KV_CAPACITY"。
- `:442-450` `capacity`（分配用的固定容量）/ `tokens`（**永远 == capacity**）/ `live`（本次真实行数）。
- `:617-626`：
```rust
if prefill_ws.as_ref().map_or(true, |w| w.capacity < tokens.max(PREFILL_CAPACITY)) {
    let capacity = PREFILL_CAPACITY.max(tokens);
    *prefill_ws = Some(PrefillWorkspace::alloc(ctx, capacity)?);
}
ws.tokens = ws.capacity;
ws.live = tokens;
```
- 注释原文：*"Growing on demand made every prompt length allocate its own buffers and — because the GEMM execution key embeds `m` and the raw buffer addresses — its own set of execution plans too (+1366 MiB per length, measured)."*

ASR 侧对应改造点：`encoder.rs:283-291` + `:296-338`（`sig`），`model/decoder.rs:460-469` + `:472-499`（`tokens`），`model/mod.rs:196-215`（`valid_frames`）。30 s 容量 = `valid_frames=3000`、`n=390`、`T=prompt_len=9+390+9=408`。

### 3.6 判定：**升稳态 320 MiB，峰值一分不降 → 明确不建议做**

父 agent 问的是二选一：**2,568 + 296 = 2,864（永远预留）** 还是 **2,568（复用现有块）**？

**实测答案是两者都不是：会变成 2,888.99（= 当前 30 s 的实际总量），即永远预留 +320.48 MiB，而峰值一分不降。**

推理链（全部有实测支撑）：

1. 30 s 一次调用后的总量是 **2888.99 MiB**（`5_30s_first`，实测）。这不依赖改动 —— 是现状下"30 s 那一套 shapes 全部活着"时的值。
2. 固定容量的定义就是"**任何长度都用 30 s 那一套 shapes**"。所以 1 s 音频也会把 30 s 的整套缓冲 + 整套 prepared plan 全部建出来。
3. 于是 1 s 稳态 = 30 s 稳态 = **2888.99 MiB**。
4. 峰值同样是 2888.99（本来就是），**没有任何下降**。

| | 现状（按长度重建） | 改成固定 30 s 容量 |
|---|---:|---:|
| 1 s 稳态 | **2568.51** | **2888.99**（+320.48） |
| 30 s 峰值 | 2888.99 | 2888.99（±0） |
| 重复 30 s | 2888.99（不变） | 2888.99（不变） |
| 回到 1 s | **2576.51**（退出 312.48） | **2888.99**（永不退出） |
| 峰值收益 | — | **0** |
| 稳态代价 | — | **+312.48 MiB**（相对"回到 1 s"的 2576.51） |

**所以这是纯升稳态、零降峰值。父 agent 的直觉是对的：不该做。**

> 父 agent 原估 "+296 MiB / 102 块"；实测是 **+320.48 MiB / +106 个 2 MiB 块 + 4 个非 2 MiB 块**（§3.4）。差额来自 f32 投影中间件（`5.3320 MiB × 18` 那族）。

### 3.6b 一个必须说清的测量局限

这 +128 个句柄里，**只有 1 个能被 `cudaMalloc`/`cuMemAlloc` 拦截器看到**（`5_30s_first` 阶段 `A` 事件数 = 1，见 §4.5；`nvmap` 却 +128）。剩下的 127 个句柄**绕过了本进程可拦截的分配入口**：

- `nm -D apxinf_py.so` 显示它**不 import** `cudaMallocAsync` / `cuMemCreate` / `cuMemMap`；
- `hookdiff.py` 显示 ≥4 MiB 的块里有 **128.84 MiB** 完全不出现在 hooktrace 里；
- 最可能的来源：**libcublasLt / libcudart 内部自己的 VMM 或 pool**（它们的符号表里有 `cuMemCreate`，只是不经过 apxinf_py.so 的 PLT）。

这只影响"逐项归属"，**不影响上面的稳态判定** —— 因为判定用的是 nvmap 的**总量实测**，不是分配路径的推断。

### 3.7 关于"长音频零增长"这个目标

现状**已经是**零增长的：第 2 次、第 3 次 30 s 调用 nvmap 逐尺寸完全相同（`6_30s_again` vs `5_30s_first`：`+0 handles / +0.00 MiB`）。原因是 `EncodeWorkspace::matches((valid_frames, n))` 在长度相同时直接复用（`encoder.rs:341-343`），`StageSession.valid_frames` 同理（`mod.rs:196`）。

所以如果目标是"**同一长度重复调用不掉内存**" → **已经达成，无需任何改动**。

---

## 4. 原始输出

### 4.1 成对 nvmap（`g9.py`，cm8.so，进程内实测）

```
[nvmap 0_import                ] h=  0  0.00 MiB
[nvmap 1_import_policy         ] h=  0  0.00 MiB
[nvmap 2_pretrained            ] h=232  215.98 MiB
     NVMAP    1 x   39321600 = 37.5000 MiB
     NVMAP    1 x    8388608 = 8.0000 MiB
     NVMAP    1 x    7647232 = 7.2930 MiB
     NVMAP    1 x    5451776 = 5.1992 MiB
     NVMAP   76 x    2097152 = 2.0000 MiB
     NVMAP    4 x    1048576 = 1.0000 MiB
[nvmap 3_warm1s                ] h=535  2568.51 MiB
     NVMAP    2 x  311164928 = 296.7500 MiB
     NVMAP    1 x  207360000 = 197.7539 MiB
     NVMAP    2 x   92160000 = 87.8906 MiB
     NVMAP    1 x   53915648 = 51.4180 MiB
     NVMAP    1 x   39321600 = 37.5000 MiB
     NVMAP    2 x   23040000 = 21.9727 MiB
     NVMAP    1 x   16777216 = 16.0000 MiB
     NVMAP    1 x   13762560 = 13.1250 MiB
     NVMAP   28 x   12582912 = 12.0000 MiB
     NVMAP    2 x    8388608 = 8.0000 MiB
     NVMAP    1 x    7647232 = 7.2930 MiB
     NVMAP   36 x    6422528 = 6.1250 MiB
     NVMAP   28 x    6291456 = 6.0000 MiB
     NVMAP    2 x    5992448 = 5.7148 MiB
     NVMAP    1 x    5451776 = 5.1992 MiB
     NVMAP   58 x    4194304 = 4.0000 MiB
     NVMAP    2 x    4149248 = 3.9570 MiB
     NVMAP    1 x    3317760 = 3.1641 MiB
     NVMAP  213 x    2097152 = 2.0000 MiB
     NVMAP    4 x    1048576 = 1.0000 MiB
[nvmap 4_second1s              ] h=535  2568.51 MiB
[nvmap 5_30s_first             ] h=663  2888.99 MiB
[nvmap 6_30s_again             ] h=663  2888.99 MiB
[nvmap 7_back1s                ] h=539  2576.51 MiB
```

### 4.2 vendor context 分解（`z1.py`，只加载 vendor 库，不加载模型）

```
[0_baseline       ] h=  0  0.00 MiB
[1_cudart_context ] h=171  89.91 MiB   1 x 39321600 (37.5000) 1 x 7647232 (7.2930) 1 x 5451776 (5.1992) 17 x 2097152 4 x 1048576
[2_cublasCreate   ] h=174  99.98 MiB   + 1 x 8388608 (8.0000) + 1 x 2097152
[3_cublasLtCreate ] h=174  99.98 MiB
[4_cudnnCreate    ] h=176 103.98 MiB   + 2 x 2097152
```
→ 37.50 / 7.29 / 5.20 / 8.00 都是 libcudart+cuBLAS 的，**与 cuDNN conv workspace 无关**；`from_pretrained` 的 216 MiB = 112 KV + 104 vendor。

### 4.3 30 s 增长 / 回落（`nvdiff.py g9.out`）

```
=== grow to 30 s : 3_warm1s -> 5_30s_first  (+128 handles, +320.48 MiB) ===
     5591040    5.3320 MiB  before=  0 after= 18  d= +18     +95.98 MiB
     5013504    4.7812 MiB  before=  0 after=  1  d=  +1      +4.78 MiB
     2797568    2.6680 MiB  before=  0 after=  2  d=  +2      +5.34 MiB
     2506752    2.3906 MiB  before=  0 after=  1  d=  +1      +2.39 MiB
     2097152    2.0000 MiB  before=213 after=319  d=+106    +212.00 MiB
                               total   +320.48 MiB

=== repeat 30 s : 5_30s_first -> 6_30s_again  (+0 handles, +0.00 MiB) ===
                               total     +0.00 MiB

=== return to 1 s : 6_30s_again -> 7_back1s  (-124 handles, -312.48 MiB) ===
     5591040    5.3320 MiB  -18    -95.98 MiB
     5013504    4.7812 MiB   -1     -4.78 MiB
     2797568    2.6680 MiB   -2     -5.34 MiB
     2506752    2.3906 MiB   -1     -2.39 MiB
     2097152    2.0000 MiB -102   -204.00 MiB
                               total   -312.48 MiB

=== net residue after round trip : 3_warm1s -> 7_back1s  (+4, +8.00 MiB) ===
     2097152    2.0000 MiB  before=213 after=217  d=  +4      +8.00 MiB
```

### 4.4 权重 vs nvmap 逐尺寸对账（`wclass.py`）

```
tensors: 586  exact bytes: 1876143360  1789.23 MiB
driver-rounded total: 1913040896  1824.42 MiB

   311164928  296.7500 MiB  nvmap=  2  weights=  2  non-weight= +0      +0.00 MiB
   207360000  197.7539 MiB  nvmap=  1  weights=  0  non-weight= +1    +197.75 MiB
    92160000   87.8906 MiB  nvmap=  2  weights=  0  non-weight= +2    +175.78 MiB
    53915648   51.4180 MiB  nvmap=  1  weights=  0  non-weight= +1     +51.42 MiB
    39321600   37.5000 MiB  nvmap=  1  weights=  0  non-weight= +1     +37.50 MiB
    23040000   21.9727 MiB  nvmap=  2  weights=  0  non-weight= +2     +43.95 MiB
    16777216   16.0000 MiB  nvmap=  1  weights=  0  non-weight= +1     +16.00 MiB
    13762560   13.1250 MiB  nvmap=  1  weights=  1  non-weight= +0      +0.00 MiB
    12582912   12.0000 MiB  nvmap= 28  weights= 28  non-weight= +0      +0.00 MiB
    8388608     8.0000 MiB  nvmap=  2  weights=  0  non-weight= +2     +16.00 MiB
    7647232     7.2930 MiB  nvmap=  1  weights=  0  non-weight= +1      +7.29 MiB
    6422528     6.1250 MiB  nvmap= 36  weights= 36  non-weight= +0      +0.00 MiB
    6291456     6.0000 MiB  nvmap= 28  weights= 28  non-weight= +0      +0.00 MiB
    5992448     5.7148 MiB  nvmap=  2  weights=  0  non-weight= +2     +11.43 MiB
    5451776     5.1992 MiB  nvmap=  1  weights=  0  non-weight= +1      +5.20 MiB
    4194304     4.0000 MiB  nvmap= 58  weights= 56  non-weight= +2      +8.00 MiB
    4149248     3.9570 MiB  nvmap=  2  weights=  2  non-weight= +0      +0.00 MiB
    3317760     3.1641 MiB  nvmap=  1  weights=  0  non-weight= +1      +3.16 MiB
    2097152     2.0000 MiB  nvmap=213  weights=130  non-weight=+83    +166.00 MiB

non-weight bytes in >=2MiB blocks: 739.48 MiB
```

### 4.5 分配尺寸历史（`live8.txt`，cm8.c 插桩）

⚠️ **诚实说明**：`cudaMalloc` 是从 `apxinf_py.so` 的 PLT 调用的，所以 `__builtin_return_address(0)` 落在 **PLT stub** 上，全部 496 个事件只解出 **4 个不同 PC**：
```
modules: [('/home/wwxq/.nx16g/asr06cb/apxinf_py.so', 496)]
rels: 4 ['0x7f659c', '0x8b0cd8', '0x9346e4', '0x93c0b0']
```
→ **addr2line 给出的符号名仅供参考，不能当作调用点证据。** 本文表中 197.75 / 51.42 / 87.89 / 21.97 的归属**全部靠字节算术闭合到个位**（`rows·k·2`、`N·h·w·C·2`），这比符号化更硬。

阶段×尺寸分布（供对账）：

```
=== 2_pretrained: 297 allocs, sum 2297.37 MiB ===
     2 x  296.7500  1 x  197.7539  2 x   87.8906  1 x   51.4160
     2 x   21.9727  1 x   16.0000  1 x   13.1250  28 x  12.0000
    36 x    6.1250  28 x   6.0000  2 x    5.7129  58 x   4.0000
     2 x    3.9551 56 x   2.0000  1 x    1.8311  1 x    1.7500
     1 x    1.6479 73 x   1.5312  1 x    1.0000

=== 4_second1s: 129 allocs, sum 736.89 MiB ===
     1 x  197.7539  2 x   87.8906  1 x   51.4160  2 x   21.9727
     1 x   16.0000  2 x    5.7129 18 x    5.3320  1 x    4.7812
     2 x    2.6660  1 x    2.3906  1 x    1.8311  1 x    1.6479
     3 x    1.5938  1 x    1.5234 91 x    1.3330  1 x    1.0000

=== 6_30s_again: 12 allocs, sum 500.80 MiB ===
     1 x  197.7539  2 x   87.8906  1 x   51.4160  2 x   21.9727
     1 x   16.0000  2 x    5.7129  1 x    1.8311  1 x    1.6479  1 x 1.0000
```

字节算术校验（全部命到个位）：
```
1397760  = 390·896·4   (f32 投影)          ×91
5591040  = 390·3584·4  (f32 投影)          ×18
1605632  = 392·4096      2797568 = 390·3584·2 + 2048
1671168  = 408·4096      2506752 = 408·3072·2
1597440  = 390·4096      5013504 = 408·3072·4
1835008  = 448·4096      1728000 = 96000·9·2         (conv2d1 im2col)
1920000  = 480000·4                          (30 s waveform f32 上传，每次 transcribe 一块)
207360000= 24000·4320·2   (conv2d2 im2col)  53913600 = 6240·4320·2  (conv2d3 im2col)
92160000 = 96000·480·2    (conv1/gelu1)     23040000 = 12000·480·2   (conv2/gelu2)
```

### 4.6 绕过 hook 的块（`hookdiff.py`，供对照）

```
   207360000   197.7539      1       3     -2   <-- bypasses hooks
    92160000    87.8906      2       6     -4   <-- bypasses hooks
    53915648    51.4180      1       0     +1   <-- bypasses hooks
    53913600    51.4160      0       3     -3   <-- bypasses hooks
   2097152      2.0000     213     213     +0
un-hooked bytes (>=4 MiB blocks): 128.84 MiB
```
`traced` 计的是**分配事件**，`nvmap` 计的是**存活句柄**；`-2/-4` 表示同一几何被重建多次（每次 `EncodeWorkspace`/`StageSession` 重建都会重新 prepared → `try_build_lt_plan` 重新 `cudaMalloc` im2col），旧块随即释放。**不是泄漏。**

---

## 5. 可做的（若父 agent 要动手）

按"只动 8101"排序：

| 改动 | 位置 | 预计收益 | 风险 |
|---|---|---|---:|
| **`gelu{1,2,3}` 原地写回 `conv{1,2,3}`**（去掉 3 个同尺寸副本） | `model/encoder.rs:312-317`（`alloc`）+ `gelu_exact_into` 调用点 `:398` `:418` `:436` | **−115.57 MiB**（87.89+21.97+5.71） | **低**：`bias_activation` 核逐元素读 `input[i]` 再写 `output[i]`（`kernels/primitives/activation.cuh:428-446`、`kernels/custom/pointwise.cuh:143-156`），同指针安全；Rust 侧 `pointwise/contracts.rs:425-433` 明确允许 `input == output`，只在**部分重叠**时报错。改法 `gelu_exact_into(ctx, &ws.conv1.clone(), &mut ws.conv1)` —— `Tensor: Clone`，`Storage::Gpu` 走共享 handle，clone 不复制数据 |
| `STAGE_WORKSPACE_BYTES` 16 → 8 MiB | `model/mod.rs:32` | −8.00 MiB | **不可取**：frontend 峰值 ≈ 13.68 MiB（frames 4.58 + re/im/power 各 2.30 + mel_spec 1.47 + mel_f16 0.73，`frontend.rs:127-145`），16 MiB 只剩 2.3 MiB 余量 |
| im2col 三合一 | `conv2d.cu:242-250` | −53.07 MiB | **跨模型共用，不建议** |
| 固定 30 s workspace | `encoder.rs` / `decoder.rs` / `mod.rs` | **−0**，反而 +312 MiB 稳态 | **不建议**（见 §3.6） |
| 消除 f32 投影中间件 | `gemm/providers/custom.cu:78-88` | −217.29 MiB（**仅 30 s 峰值**） | **跨模型共用 + 影响数值，不建议** |

**只动 8101 且收益确定可做的只有一项：gelu 原地写回，−115.57 MiB（2568.51 → 2452.94，−4.5%）。**

f32 投影中间件（`1397760 = 390·896·4` ×91 与 `5591040 = 390·3584·4` ×18）在 1 s 稳态下**不存在**，只在 30 s 时出现 —— 属"降峰值"而非"降稳态"，但同时带来 §3.4 那 60.69 MiB 取整浪费。若父 agent 在意 30 s 峰值（2888.99），这是最大的一条。

---

## 6. 现场状态

- `curl http://127.0.0.1:8101/health` → `{"status":"ok","engine":"qwen3_asr"}`
- 真实请求（`pcm_s16le_b64`，16 kHz）：`HTTP 200 {"text":"嗯。","valid_tokens":3,"stopped_reason":"eos","asr_ms":313.35}`
- 服务进程 env 无 `LD_PRELOAD`（`grep -c LD_PRELOAD` = 0）
- **未修改任何 Rust 源码**；唯一被改过的文件是 `bench/nvmap_diag_1214/launch.sh`（pkill 模式 `[w]orkers/asr_worker.py`，避免匹配自身 shell）
- 探针文件保留在 orin1 `/tmp/asr_diag/`（`cm8.{c,so}`, `g9.py`, `z1.py`, `live8.txt`, `g9.out`, `attribute8.py`, `nvdiff.py`, `wclass.py`, `bysize.py`）
