# MiniCPM5 跨请求 KV 复用实验

本目录只提供隔离补丁、构建和差分工具。源码基线为 NX 的 `~/apxopt/src/llm`。原有服务、模型目录和二进制保持不变。服务仍是单模型串行处理，只有一个可复用上下文。

## 构建和接入

将 `build.sh`、`kv.patch`、`kv_diff.py` 放到同一目录。构建只复制需要的六个 crate，使用上游锁文件和独立 target。默认编译 SM87，两个 nvcc 工作进程，可用 `APXINF_NVCC_PARALLELISM=1` 降低内存峰值。以下为在 NX 授权构建时的命令。

```bash
WORK=$(mktemp -d "$PWD/kv-build.XXXXXXXX")
bash build.sh "$WORK"
export LLM_BIN="$WORK/target/release/apxinf-llm-server"
export APXINF_MINICPM5_PREFILL_LIVE_BUCKETS=1
export APXINF_LLM_KV_REUSE=1 APXINF_LLM_KV_DEBUG=1
```

把上述环境交给隔离栈启动程序。独立运行时需先确保测试端口空闲且具备足够显存。

```bash
"$LLM_BIN" --model "$HOME/models/MiniCPM5-2B-int8" --precision w8a8 --host 127.0.0.1 --port 18402
```

默认关闭复用。设 `APXINF_LLM_KV_REUSE=0` 并重启可使用同一二进制测冷路径。`APXINF_LLM_KV_PROMPT_ONLY=1` 会丢弃前次生成阶段写入的行，只复用前次提示词的匹配部分。`APXINF_LLM_KV_DEBUG=1` 会在每次响应的 usage 里包含生成 token 和最后一次采样的 ID，仅用于隔离验收。

## 请求和失效

在完整的 `messages` 之外，网关发送以下 JSON 字段。`kv_session_id` 由可信网关为每条会话随机生成，限 128 字节。服务端未提供身份认证，禁止用不可信客户端传入的会话号做租户隔离。`kv_turn` 为单调递增的正整数。开始新会话、打断、清空、重试或客户端无法确认上一轮是否完整结束时，下一次请求显式指定 `kv_reset=true`。客户端只有收到 SSE 的 `[DONE]` 后才应提交历史。TCP 本端写成功无法保证对端已处理。

```json
{"kv_session_id":"a7c24d99-372d-48bb-87c5-509517cd44b7","kv_turn":1,"kv_reset":true,"messages":[{"role":"user","content":"你好"}],"stream":true,"temperature":0}
```

命中条件包括前次请求完整成功、同一会话、轮号恰好加一、思考开关不变，且消息历史在原请求基础上仅新增 assistant 和 user。随后对完整模板重新编码，按 token ID 求最长相等前缀，保留至少一个新 token 计算 logits。历史裁剪、更换会话、缺少键、重复轮次和乱序均走冷路径。没有 `kv_reset` 的错序请求也不会提交新上下文。

服务在模型调用前取走旧条目，并在最终 SSE 两次写入或 JSON 响应成功后提交新条目。只登记已实际成功执行 forward 的生成 token。达到 `max_tokens` 时最后采样的 token 尚未写入 KV。遇到 EOS 或越界控制符时不将控制符计入。中途采样失败或写失败时等待已发射的异步工作完成，放弃此次条目。

MiniCPM5 校验设备缓存的逻辑长度，缩短有效范围，使用 `last_logits` 按相同的非零位置传递 RoPE、缓存写入偏移和尾部因果注意力，避免全词表多行输出。旧尾部不再可见，每层重写后才参与注意力。关闭 live buckets 时，原固定容量 BF16 实现会把写入偏移强制为 0，补丁会拒绝复用。后端不支持、长度不符或增量预填错误时退回完整预填，无法同步或清空时返回错误。

SSE 末尾 usage 和非流式 JSON usage 均报告 `kv_hit`、`kv_cached_tokens`、`kv_reason`、`kv_hits`。累计命中计数是当前服务进程已成功完成的增量预填次数，可能包含之后被取消的输出。它与已提交历史的数量不同。

## 差分验证

独占测试服务，避免其他请求更改唯一的缓存条目。工具按相同的历史和贪心参数先生成强制冷路径 A，再回放复用路径 B，覆盖短长历史、截断于一个 token、流式和非流式、跨会话、重复轮号、跳号、逆序、编辑历史、裁剪、重置、无键和 SSE 客户端中断。`--require-ids` 要求 A/B 均开启 debug。退出状态非零表示验证失败。

```bash
python3 kv_diff.py --port 18402 --require-ids --out "$WORK/ab.json"
```

跨二进制场景可在启动 B 之前录制 A。原始二进制没有原始 token ID，只能校验输出文本及 token 数量，不能证明逐 token 一致。

```bash
python3 kv_diff.py --record "$WORK/a.json"
# 启动 B 后执行
python3 kv_diff.py --compare "$WORK/a.json" --out "$WORK/ab.json"
```

指标只汇总预期命中的续轮，包括服务端 TTFT 中位数、流式首段到达时间中位数、解码吞吐中位数及客户端总生成 token 数除以总耗时。未拆分首次准备计划的开销。严禁用仅命中计数证明加速。非零偏移预填走 eager 路径，短上下文可能变慢。浮点与量化内核形状差异也可能改变生成结果，需先检查差分报告再决定是否启用。

本地已完成冷基线与补丁 Rust 类型检查、4 项 Rust 状态单测、补丁零模糊应用和模拟 SSE/JSON 与 A/B 失败判定测试。Mac 缺少 CUDA 原生工具链，这些检查没有验证 GPU 内核、端到端输出或加速比。

离线复核差分脚本可运行 `python3 -B test_kv_diff.py`。
