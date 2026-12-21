# MiniCPM5 的 KV 差分诊断

现有 KU 同二进制差分中，16 个不命中的对照全部一致。9 个命中中有 5 个生成 ID 不同，其中 3 个从第一个 ID 开始变化。三段会话的第一次分歧都出现在第一次保留 decode 行时。只有 `chat-0-2` 是不含直接或继承 decode 行的命中对照。`chat-1-3` 只复用上一轮 prompt 长度，仍继承了更早的 decode 行。不能据此断言仅复用 prompt 已经失败或已经修好。

已见实现以实际 forward 成功数发布生成行，遇到长度上限时不发布最后一个未 forward 的样本。续算时 `keep` 同时决定位置起点和 KV 写入起点，注意力要求 `keep + tail_len == kv_len`。本地参考 CUDA 实现按 head 的总容量计算步幅，FA2 尾部因果遮罩使用 `kv_len - query_len`。这些路径没有发现可直接证实的错位。预填、逐 token decode 和后缀预填的归一化、注意力或执行形状可能不同，多层量化可以放大差异。缺少逐层实测时，不能把 ID 漂移直接归因于精度。参考 CUDA 快照与被测源码并非完全同版。

## 本机离线核对

从 `devlocal/nx-eval` 运行。默认只读已有的 KU 差分，测试脚本在本目录的临时子目录编译 Rust 片段，用 CPU 替身注入错误并清理临时文件。不会连接服务。

```sh
python3 -B llm/diagnosis/probe.py runs/llmKU/kv.json
python3 -B llm/diagnosis/test_probe.py runs/llmKU/kv.json
```

|已有案例|旧 prompt|保留长度|直接 decode 行|后缀长度|首次不同 ID 序号|
|---|---:|---:|---:|---:|---:|
|chat-0-2|43|43|0|19|一致|
|chat-0-3|62|74|12|18|4|
|chat-1-2|99|122|23|19|1|
|chat-2-2|176|199|23|19|1|

## 独立诊断构建

`kv_probe.patch` 是定位工具。它增加了 GPU 同步、逐层回读和重新计算，不能拿该服务的时间数据做性能比较。仅对隔离的诊断副本使用，保留现有测试程序和正式配置。以包含 `llm-server` 和 `apxinf-unified` 的源码副本为根目录，在 `kv.patch`、`stream_utf8.patch` 和可选的 `kv_batch_abort.patch` 之后执行 `patch -p1 -F 0 -f < /path/to/kv_probe.patch`。保持 KU 的模型、精度和 live bucket 配置。使用同一个诊断二进制，设置 `APXINF_LLM_KV_REUSE=1`、`APXINF_LLM_KV_DEBUG=1`、`APXINF_LLM_KV_PROBE=1`、`APXINF_LLM_KV_PROMPT_ONLY=0`。不要叠加强制仅 prompt 的保护补丁。只对本机开放诊断端口。

服务就绪后，以下命令显式向 `127.0.0.1:18402` 发送 48 个请求。每组重新冷启相同上一轮，再运行一条目标请求，严格检查上一轮和完整预填结果与已有 KU 冷基准一致。输出路径必须不存在。退出码 1 可表示已保存的差分存在分歧，若发生请求异常请以报错为准。

```sh
python3 -B llm/diagnosis/probe.py runs/llmKU/kv.json --port 18402 --send llm/diagnosis/probe-result.json
```

每一路都使用相同的当前 prompt。`full` 完整预填并读取切点前各层指纹。`refill` 完整预填后回退到相同切点，重算后缀。`split` 清空后单独预填至切点，再算后缀。`decode` 清空后预填至前一轮 prompt 边界，再逐个送入同一批历史生成 ID，每步同步，最后算后缀。`live` 复用真实前一轮缓存。`prompt` 只保留上一轮的 prompt。重新构建的行不计真实命中，诊断请求不发布下一轮状态。`chat-0-3` 的前一轮重新冷算，原 KU 链中的该轮用过一次纯 prompt 命中，重建结果与原链可能有差异。

## 如何判断

1. `overwritten_prefix` 非空表示前缀的原始 BF16 字节在后缀计算前后改变，应先排查写入覆盖。`full` 无重算，不参加该检查。
2. `full/refill` 的前缀指纹应相同。若相同但输出变了，说明只改变后缀计算就可能复现，进一步检查后缀注意力、行形状及最终归一化。`full/split` 还包含前缀 bucket 形状的变化。
3. `live/decode` 以相同来源和位置产生前缀。两者若不同，应优先复查真实 forward 位置、图执行同步、缓存生命周期和非确定性。若一致且 `split/decode` 出现分歧，则差异与历史行由 prefill 还是 decode 生成有关。这仍无法区分内核精度与内核实现错误。
4. `first_layer_diff_1based` 为 1 起始的首次不同层，`null` 表示每层指纹相同。仅在切点相同的两路比较。逐层哈希是同二进制内的快速线索，存在碰撞可能。它不能量化误差。跨 arm 的 `exact` 要求可见文本、生成 ID、末采样和 prompt 长度都相同。
5. 若仍要证明微小数值差异，应在首个不同层用相同 token 和位置核对 K/V 数值，检查误差量级、是否有 NaN、是否对应错位行，并检查首个分歧样本在相同采样惩罚下的前两名分差。未取得这些证据前，不建议将 KU 的输出差异归类为可接受的舍入误差。

已经离线验证补丁上下文、两项 Rust CPU 测试与六路客户端仿真。未编译目标 CUDA 工程，未运行目标设备，也没有用模拟数据代替设备结论。
