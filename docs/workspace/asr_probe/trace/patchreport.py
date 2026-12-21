import io

P = "/Users/wwxq/Documents/ApxInf_December/asr_probe/REPORT_task1_task2.md"
lines = io.open(P, encoding="utf-8").read().split("\n")

# locate the section
start = None
for i, l in enumerate(lines):
    if l.startswith("| 改动 | 位置 |"):
        start = i
        break
assert start is not None, "table header not found"

end = start
while end < len(lines) and not lines[end].startswith("| 固定 30 s workspace"):
    end += 1
assert end < len(lines), "last row not found"

new = """| 改动 | 位置 | 预计收益 | 风险 |
|---|---|---|---:|
| **`gelu{1,2,3}` 原地写回 `conv{1,2,3}`**（去掉 3 个同尺寸副本） | `model/encoder.rs:312-317`（`alloc`）+ `gelu_exact_into` 调用点 `:398` `:418` `:436` | **−115.57 MiB**（87.89+21.97+5.71） | **低**：`bias_activation` 核逐元素读 `input[i]` 再写 `output[i]`（`kernels/primitives/activation.cuh:428-446`、`kernels/custom/pointwise.cuh:143-156`），同指针安全；Rust 侧 `pointwise/contracts.rs:425-433` 明确允许 `input == output`，只在**部分重叠**时报错。改法 `gelu_exact_into(ctx, &ws.conv1.clone(), &mut ws.conv1)` —— `Tensor: Clone`，`Storage::Gpu` 走共享 handle，clone 不复制数据 |
| `STAGE_WORKSPACE_BYTES` 16 → 8 MiB | `model/mod.rs:32` | −8.00 MiB | **不可取**：frontend 峰值 ≈ 13.68 MiB（frames 4.58 + re/im/power 各 2.30 + mel_spec 1.47 + mel_f16 0.73，`frontend.rs:127-145`），16 MiB 只剩 2.3 MiB 余量 |
| im2col 三合一 | `conv2d.cu:242-250` | −53.07 MiB | **跨模型共用，不建议** |
| 固定 30 s workspace | `encoder.rs` / `decoder.rs` / `mod.rs` | **−0**，反而 +312 MiB 稳态 | **不建议**（见 §3.6） |
| 消除 f32 投影中间件 | `gemm/providers/custom.cu:78-88` | −217.29 MiB（**仅 30 s 峰值**） | **跨模型共用 + 影响数值，不建议** |

**只动 8101 且收益确定可做的只有一项：gelu 原地写回，−115.57 MiB（2568.51 → 2452.94，−4.5%）。**

f32 投影中间件（`1397760 = 390·896·4` ×91 与 `5591040 = 390·3584·4` ×18）在 1 s 稳态下**不存在**，只在 30 s 时出现 —— 属"降峰值"而非"降稳态"，但同时带来 §3.4 那 60.69 MiB 取整浪费。若父 agent 在意 30 s 峰值（2888.99），这是最大的一条。""".split("\n")

lines[start:end + 1] = new
io.open(P, "w", encoding="utf-8").write("\n".join(lines))
print("rewrote lines %d..%d" % (start + 1, end + 1))
