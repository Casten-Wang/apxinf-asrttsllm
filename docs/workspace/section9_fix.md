
---

## 9. 三个"两个坏消息"的根因与修复（2026-12-11 晚）

> 口径声明：本章所有绝对数字标 **[AGX-measured]**；没有 Orin NX 硬件，凡推算标注 **[NX unverified]**。
> 面向用户的延迟一律报 `perceived`（从用户说完话到听到第一帧），`ttfa_ms` 是派生值，不对外。

### 9.1 三个症状 → 一个根因

先前报告的三个缺陷：

1. TTS 内存不是常量，空载 18 GB → 测 45 分钟后 28.5 GB，旧进程到过 35.7 GB；
2. EOS 护栏只是创可贴，"抱歉"族间歇性吐不出 EOS；
3. 串行请求第 2 个分句 `first_ms` 393.9/399.1 ms，而稳态是 93–99 ms。

三者是**同一个机制**：`crates/apxinf-cuda-new/src/workspace.rs` 的
`ExecutionSessionInner.caches` 是一个**无界**的 `HashMap<TypeId, Box<dyn Any>>`，
键里含**激活行数**：

- GEMM：`LayoutChoiceKey.spec` 含 `m`（prompt token 数）
- Attention：`ExecutionKey` 含 `spec` 和**原始缓冲地址**

TTS prefill 每层跑一次 `M = prompt_tokens` 的 GEMM，于是**每个不同的 prompt 长度
都往缓存里塞一整套互不复用的计划，且永不淘汰**。

### 9.2 证据 A：决策性 A/B（first-PCM 与内存）

| 配置 | first-PCM p50 [AGX-measured] | 内存行为 |
|---|---|---|
| 默认 `SESSION=1` | **95.1 ms** | 每个新句长 **+1366 MiB**，无界 |
| `SESSION=0`（关 session） | **458.0 ms** | 平（12 个新句长 ±4 MiB） |
| `REPREPARE=1`（每请求重 prepare） | 267.2 ms（p90 852，max 1081） | 仍增长 |

结论：**不能关 session**（4.8× 首包），**不能每请求重 prepare**（2.8× 且抖动），
所以修法必须是**限界缓存**，不是移除缓存。

### 9.3 证据 B：形状探针（`bench/tts_shape_probe.py`）

`SESSION=1`，修复前：

```
A 同文本 ×12            → 首次后平
B 12 个不同长度          → 每次 +1366（len 6、len 10 …）
C 重复 B[0]、B[5]        → +0.0（命中，未被淘汰）
D 6 个全新长度           → len 11 又 +1366
```

同一探针 `SESSION=0`：B/D 各步 `+5.9/−4.0/+4.0/0/+2.0/0` MiB，平。

漏探针（`tts_leak_probe.py --n 40`）修复前：**39 步里只有 3 步涨**（正是那 3 个新长度），
其余 36 步 `+0.0 MiB`，合计 +7295 MiB。即 **严格按新形状计费，不是每请求泄漏**。

### 9.4 证据 C：nvmap 直方图与 OOM

探针期间 `nvmap` 从 7260 → 14554 MiB，同时 **8 MiB 句柄数 341 → 1138（+797 ≈ 6.4 GiB）**。
Jetson 上 nvmap 是映射进进程的，所以我最初归因的"host anon-rss"其实就是 nvmap。

`sudo -n dmesg -T`：

```
[Fri Dec 11 17:50:46 2026] Out of memory: Killed process 213612 (python)
  total-vm:54534060kB, anon-rss:28933144kB     ← 28.9 GB
[Fri Dec 11 15:57:27 2026] Out of memory: Killed process 168214 (python) anon-rss:18798208kB
```

"泄漏"是**无界的按长度计划缓存**，不是每请求泄漏，而且它会杀死进程。

### 9.5 证据 D：漏 EOS 是同一 bug（陈旧计划 → 错误行）

`crates/apxinf-model/src/qwen3_tts/model.rs` 本来就写了这个失效模式：

> 每次请求新 malloc 一份 inputs_embeds 会换地址…session.run 命中旧计划就会读到不再是 prompt 的行，**talker 再也发不出 EOS**。

EOS 探针（`tts_eos_probe.py --n 6`），30 次请求覆盖 `抱歉，`/`抱歉`/`好的，`/`我无法获取`/`今天天气不错。`：

| 配置 | 结果 |
|---|---|
| `SESSION=1`（修复前） | `抱歉，` 每次都失败（`complete=False`，失控） |
| `SESSION=0` | `WARNING no EOS in this run: 0`，`requests=30 complete=False=0` |

→ 根因是**计划复用**，不是权重、不是输入长度。

### 9.6 修复实现（未提交，板子上已编译）

1. `crates/apxinf-cuda-new/src/workspace.rs`
   - `ExecutionSessionInner` 新增 `prefill_cache_tokens: RefCell<VecDeque<usize>>`
   - `pub fn clear_caches(&self) -> usize`：丢弃全部缓存计划，返回类型数，同时清空长度环
   - `pub fn note_prefill_tokens(&self, tokens, keep) -> bool`：对 prompt 长度做 LRU；
     需要先 `clear_caches()` 时返回 `true`；近期重复返回 `false`（保住 95 ms 快路径）；`keep == 0` 关闭
2. `crates/apxinf-model/src/qwen3_tts/model.rs`
   - 新增 `fn prefill_cache_lengths() -> usize`（env `APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS`，**默认 2**，0 关闭）
   - `prefill()` 内在 prepare/reuse 判定**之前**：
     ```rust
     if session.note_prefill_tokens(tokens, prefill_cache_lengths()) {
         let dropped = session.clear_caches();
         eprintln!("[qwen3-tts] prefill cache trimmed (tokens={tokens}, types={dropped})");
     }
     ```

**关键约束（踩过坑，写进报告）**：淘汰必须发生在**请求之间**，绝不能在 session 的
`store()` 里做。一次 graph capture 会遍历它刚刚插入的计划；中途裁剪会让 capture 中止：

```
RuntimeError: predictor layer 0 attention (2 q, 2 kv):
Attention execution cache miss during capture; prepare the same bindings first
```

### 9.7 修复后的验证（全部为实测输出）

| 项 | 修复前 | 修复后 `keep=3` |
|---|---|---|
| 首次启动 | — | `[q3tts] ready in 16.05s`，无 capture 报错 |
| first-PCM p50（50 次）| 95.1 ms | **95.8 ms** [AGX-measured] |
| EOS | `抱歉，` 每次失败 | `WARNING no EOS in this run: 0`，`complete=False=0`（30/30）|
| 40 步漏探针 | 单调涨到 OOM | nvmap **+0 MiB**；RSS 在 11404↔15500 MiB 间**来回**（`steps>300MiB=20` 但 `flat<4MiB=13`，且正负交替）|
| 端到端 `perceived` | 762 ms（基线）| **761.3–764.5 ms** |
| 端到端 `ttfa` | 255 ms | **253.2–255.1 ms** |
| TTS `tts_first` | 119–135 ms | **120.4–120.5 ms** |

`keep=3` 下的 nvmap 直接读数（新句长逐个推入）：

```
13192.4 MiB  → 9096.4 (−4096) → 10462.4 (+1366) → 11826.4 (+1364)
```

即在 **9096 / 10462 / 11826 / 13192 MiB** 四个档位之间循环，**不再单调增长**。
基线（无缓存）9096 MiB；每档差 1366 MiB ≈ **179 个 8 MiB 句柄 + 10 个 2 MiB 句柄**
（28 层 × 6 个 GEMM ≈ 168，加 attention 的零头）。

### 9.8 为什么最终取 `keep=3` 而不是默认 2

`keep=2` 实测（同一探针，4 轮）：

```
run  perceived_ms  srv_tts_first_ms  srv_ttfa_ms
1      1640.6        1372.54           1507.92   ← 冷启动
2       852.0         208.59            342.91
3       764.5         120.35            255.10
4       761.3         120.54            253.22
```

**注意**：`keep=2` 的稳态 `perceived=761 ms` 看起来正常，但在**真实一轮对话**里
（一句应答被切成 3 个不同长度分句），`keep=2` 会让**每个请求都 miss、每次都要重新 prepare**，
`tts_first` 从 95 ms 退到 **350–370 ms**，端到端 `ttfa` → **491 ms**（基线 255）。

`keep=3` 恰好覆盖"一轮 3 个分句"这个真实模式：

```
perceived 761.3–764.5 ms   ttfa 253.2–255.1 ms   tts_first 120.4–120.5 ms
```

**代价**：缓存上限从"2 个句长"放宽到"3 个句长"，设备内存上限约
**基线 9096 MiB + 3 × 1366 MiB ≈ 13194 MiB** [AGX-measured]（无修复时无上限，实测已到 28.9 GB 并被 OOM）。

### 9.9 尚未根治的部分（不粉饰）

1. **每个"首次出现的句长"仍有一次性 250–400 ms 的 prepare 代价。**
   `first_max` 在探针里仍是：`抱歉，` 391.5 ms、`我无法获取` 221.8 ms、`今天北京晴转多云` 207.2 ms——
   这些是各文本的**第一次**请求；同一长度第二次起即回到 93–98 ms。
   `keep=3` 保证了一轮内 3 个分句不互相淘汰，但**用户说出第 4 个不同长度句式时仍会付一次**。
   根治需要让所有句长共用同一套计划（把 prefill 补齐到固定桶大小，或让计划按 `m` 分桶复用），
   这属于模型层/算子层改造，**本轮未做**。
2. **默认值**：`prefill_cache_lengths()` 在 Rust 里默认 2；`scripts/start_qwen3_stack.sh`
   显式传 `APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS=3`。直接绕过脚本起服务会得到 2，
   也就是 491 ms 那条路 —— **必须走脚本，或自己设环境变量**。
3. **护栏保留**：`workers/qwen3_tts_server.py` 的按字数失控护栏**不删**，作为纵深防御；
   根因已修不等于护栏该撤。
4. **0.6B TTS 的 codec arena**（3.05 GiB vs 1.7B 的 571 MiB）与本章无关，仍在偏差清单里。

### 9.10 落地位置（本轮）

| 文件 | 改动 |
|---|---|
| `crates/apxinf-cuda-new/src/workspace.rs` | 新增 `prefill_cache_tokens` / `clear_caches()` / `note_prefill_tokens()` |
| `crates/apxinf-model/src/qwen3_tts/model.rs` | 新增 `prefill_cache_lengths()`；`prefill()` 请求边界裁剪 |
| `apxinf-voice/scripts/start_qwen3_stack.sh` | 默认 `APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS=3`；`APXINF_TTS_SO_DIR` 默认改 `$HOME/.nx16g/so17_fix` |
| `apxinf-voice/bench/tts_{shape,leak,eos,firstchunk}_probe.py` | 新探针；`tts_shape_probe.py`/`tts_eos_probe.py` 的 nvmap 单位由 KiB 改 MiB（原先差 1000 倍）|

**未提交、未推送。** `apxinf-unified` 是同事的在制品工作树（约 100 个未提交文件），
改动只落在板上工作区；`apxinf-voice` 同样只在板上改。
