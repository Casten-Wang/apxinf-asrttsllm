import io

P = "/Users/wwxq/Documents/ApxInf_December/asr_probe/REPORT_task1_task2.md"
s = io.open(P, encoding="utf-8").read()

old_36_start = "### 3.6 判定：**升稳态，不降峰值 → 不建议做**"
old_37_start = "## 4. 原始输出"
i = s.index(old_36_start)
j = s.index(old_37_start)

new = """### 3.6 判定：**升稳态 320 MiB，峰值一分不降 → 明确不建议做**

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

"""

s = s[:i] + new + s[j:]

# fix the executive summary item 4
old4 = "4. **任务 2 的判定：升稳态，不降峰值。而且\"泄漏\"这个担忧不成立** —— 回到 1 s 时那 +312.48 MiB 会自动退回，净残留仅 **+8 MiB**。改成固定 30 s 容量会把这个\"临时锯齿\"变成\"永久 +312 MiB\"。**建议不做。**"
new4 = "4. **任务 2 的判定：升稳态 +320.48 MiB，峰值一分不降 → 不该做。** 改成固定 30 s 容量后，1 s 音频也会建出 30 s 的整套 shapes，稳态从 **2568.51 → 2888.99**。\n5. **同时纠正一个前提：\"长音频靠 `STALE_GENERATIONS=2` 回收\"不成立** —— ASR 从不调用 `retire_stale_bindings()`（`grep` 结果 0）。真正让内存退回去的是**签名不匹配 → 整份 workspace drop 重建**；回到 1 s 时那 +312.48 MiB 确实退回了，净残留仅 **+8 MiB**，所以**不是泄漏**。"
assert old4 in s
s = s.replace(old4, new4)

io.open(P, "w", encoding="utf-8").write(s)
print("ok")
