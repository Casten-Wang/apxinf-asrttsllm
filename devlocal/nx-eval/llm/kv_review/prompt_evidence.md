# KV 复用实测复核 · spoken04、llmPrompt02 与 fitZP04

按[归档补丁](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv.patch#L166)，KUP（prompt-only）只复用上一轮输入范围内的 KV，KU（full）允许继续复用生成阶段写入的 KV。以下结论只覆盖归档中的请求。

| 记录 | 等价对 / 全部配对 | 等价命中 / 真实命中 | 缓存 token 合计 | 文本变化对 | 事实通过数，对照→复用 |
|---|---:|---:|---:|---:|---:|
| 口语 KUP | 24/24 | 20/20 | 3904 | 0 | 11→11 / 16 |
| 口语 KU | 14/24 | 10/20 | 4082 | 10 | 11→9 / 16 |
| 固定 KUP | 24/24 | 22/22 | 4293 | 0 | 23→23 / 24 |
| 固定 KU | 17/24 | 15/22 | 4332 | 7 | 23→20 / 24 |
| 差分 KUP | 25/25 | 9/9 | 1272 | 0 | 无事实评分 |
| 差分 KU | 20/25 | 4/9 | 1347 | 5 | 无事实评分 |

KUP 在三组中复用 9469 个 token，51/51 次命中的输出与对照等价。KU 在三组中复用 9761 个 token，29/51 次命中的输出与对照等价。口语问题和差分轮次有重复，不能将命中数视作独立问题数。

等价要求回复原文、完整生成 token ID 序列、最后一次采样值、输入 token 数均相同，并核对生成长度。表内真实命中要求 `kv_hit=true`、`kv_reason=hit`、缓存长度大于零且小于当前输入长度，并核对逐次累计值。冷对照、首轮和负控不进入命中分母。

## 同一口语历史，输出一致仍可能答错

由[口语探针](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/spoken_diff.py)重建 [M](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl) 和 [P](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl) 两套历史，首字母指历史、次字母指系统提示词。两套历史使用相同音频和识别文本，每一轮带入已存回复，避免本轮生成差异影响下一轮。每组 6 轮，各执行一遍逐轮重置、一遍首轮重置后复用。两种策略冷对照互比 24/24 一致，复用互比 14/24 一致。

| 组别 | KUP 等价 | KU 等价 | KUP 事实 / 4 | KU 事实 / 4 | KU 变化轮次，链接到复用原文 |
|---|---:|---:|---:|---:|---|
| MM | 6/6 | 6/6 | 4→4 | 4→4 | 无 |
| MP | 6/6 | 4/6 | 3→3 | 3→3 | [2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L14)、[4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L16) |
| PP | 6/6 | 3/6 | 1→1 | 1→1 | [4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L34)、[5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L35)、[6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L36) |
| PM | 6/6 | 1/6 | 3→3 | 3→1 | [2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L38)、[3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L39)、[4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L40)、[5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L41)、[6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L42) |

口语第 3–6 轮依次检查“小明、北京、芒果、香菜”是否出现，16 个检查点来自四次重放同一组问题。关键词不检查主语、否定或自相矛盾。

- KUP 的 PP 第 3 轮，[cold](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KUP/spoken.jsonl#L27)『你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？』、[reuse](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KUP/spoken.jsonl#L33)『你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？』。两次都未答出姓名。
- KU 的 PM 第 3 轮，[cold](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L45)『你叫小明。』、[reuse](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L39)『你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？』。姓名关键词丢失。
- KU 的 PM 第 4 轮，[cold](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L46)『我住在北京。』、[reuse](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl#L40)『你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。我没有个人记忆，无法知道你的具体住址，但如果你需要帮助解决其他问题，我很乐意协助你。』。冷对照命中北京，但‘我’的指代有歧义。

## 固定历史与独立差分

固定历史按[原始问题与规则](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/common.py)重算请求哈希和事实正则。U0 关闭复用，KU 变化轮次为 outing-4、outing-5、outing-7、outing-8、outing-12、birthday-8、birthday-9，KUP 无变化。下表保留至少一侧未通过的回复。

| 题目 | 关闭复用 | KUP | KU |
|---|---|---|---|
| outing-2 | [llmU0](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmU0/common.json#L41) 具体时间需要确认，建议您查看通知或联系小林。 | [llmPrompt02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/common.json#L41) 具体时间需要确认，建议您查看通知或联系小林。 | [llmKU](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmKU/common.json#L41) 具体时间需要确认，建议您查看通知或联系小林。 |
| outing-5 | [llmU0](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmU0/common.json#L167) 你和小林一起去苏州。 | [llmPrompt02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/common.json#L167) 你和小林一起去苏州。 | [llmKU](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmKU/common.json#L169) 和您一起去的。 |
| outing-12 | [llmU0](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmU0/common.json#L439) 上午八点半在北站集合。 | [llmPrompt02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/common.json#L439) 上午八点半在北站集合。 | [llmKU](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmKU/common.json#L440) 上午九点在北站集合。 |
| birthday-8 | [llmU0](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmU0/common.json#L749) 算上妹妹一共七位。 | [llmPrompt02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/common.json#L749) 算上妹妹一共七位。 | [llmKU](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmKU/common.json#L750) 算上妹妹一共两位。 |

独立差分以归档中的冷回复重建[原始请求](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_diff.py)。去掉随机会话前缀后，两臂的请求、冷对照结果一致。每臂有 9 次真实命中、16 次未命中对照，另有 1 次主动取消无输出配对。取消后重新发起的请求返回 `cold`。KU 变化轮次为 chat-0-3、chat-0-4、chat-1-2、chat-1-3、chat-2-2，KUP 无变化。

按缓存长度追溯，若本轮复用长度超过上一轮输入长度，可直接覆盖上轮生成行。后续命中即使未超界，也可能保留此前覆盖过的行。各组 KU 输出变化中，直接覆盖 / 可能继承的对数为 口语 9/1、固定 5/2、差分 4/1。KUP 逐次核对均未越过上一轮输入。长度能定位风险范围，单凭这些观测无法确定底层数值机制。

[流式记录](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/stream_check.json) 33 条拼接文本均与归档参考一致，记录有 26 次命中、14 个拆分前缀。唯一的替换字符来自刻意截断的 `cut-1`。其中 24 条与固定历史的文本和 ID 重复，不累计为独立样本。本地流式探针与归档哈希不同，本次仅核查原始字段和分块文本，未重新运行分词器。

## fitZP04 网关最终回复

最终回复可见命中 4/9，其中 s1 续轮 4/5，复用 893 个 token。s1 提问与 MM 最后用户消息相同，回复文本和输入长度均与 KUP 的 MM 重放 6/6 一致，目标词 4/4。网关未导出 token ID，也没有这里同条件的全链路 KU 对照，只能核对可见文本和用量。

| 轮次 | 输入 token | 缓存 token | 最终状态 | 累计命中 | 最终回复 |
|---|---:|---:|---|---:|---|
| [s1_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L4) | 132 | 0 | reset | 0 | 好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？ |
| [s1_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L5) | 176 | 0 | reset | 1 | 明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？ |
| [s1_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L6) | 212 | 176 | hit | 2 | 你好，我是AI助手。你的名字是小明。 |
| [s1_t04](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L7) | 241 | 212 | hit | 3 | 你住在北京。 |
| [s1_t05](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L8) | 264 | 241 | hit | 4 | 你最喜欢芒果。 |
| [s1_t06](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L9) | 287 | 264 | hit | 5 | 你不能吃香菜。 |

第 2 轮最终用量是 `reset`、缓存 0，服务累计命中从 0 增至 1。[事件记录](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L5)中 spec_adopt=1、spec_discard=0，[网关日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/gw.log#L37)缺少逐次缓存归因，不能将累计数的额外一次命中计给这条最终回复。

## long09 边界复核

[long09](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/long.jsonl) 共 42/42 对等价。真实命中 34/34 对等价，共复用 16070 个 token。其余为 reset 4 次、history 4 次。
最大输入 1085 个 token，命中后新算 25–270 个，其中 6 次超过 64。历史采用预设回复，检查输出漂移和缓存边界，未把历史中的预设答案计为模型召回。

## 复现与归档

[可执行复核脚本](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/prompt_evidence.py)仅在本地读取归档。所有纳入批次的 LLM 服务二进制 SHA-256 均为 `3faa6808b9086fcd86841fcf222145ff6344f4f4478e59d90f845a8567753e51`，模型目录均指向 `MiniCPM5-2B-int8`，启用实时预填充分桶。目录一致无法证明权重逐字节相同。

在评测根目录运行，默认输出 Markdown，`--write` 重建本报告，`--require-long` 在 long09 缺失或不完整时拒绝写入。

```sh
./llm/kv_review/prompt_evidence.py --write
./llm/kv_review/prompt_evidence.py --require-long --write
```

| 归档记录 | 运行环境 | 原始记录 SHA-256 |
|---|---|---|
| [llmU0/common.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmU0/common.json) | [环境](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmU0/env.json) · [哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmU0/sha.json) | `a22d9661a56fc61174276b4fb4fd59d0f661458286976c1cb99f6630e076847b` |
| [spoken04KUP/spoken.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KUP/spoken.jsonl) | [环境](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KUP/env.json) · [哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KUP/sha.json) | `b4ba099d273fda3e1c7cd6b718e1d4503dd561424317e3be90299ef21b7351dd` |
| [llmPrompt02/common.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/common.json) | [环境](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/env.json) · [哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/sha.json) | `dc63e543691a84b3307da30774331112afdcf0202ba85513aacbbee4eeaa09aa` |
| [llmPrompt02/kv.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/kv.json) | [环境](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/env.json) · [哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/sha.json) | `07fabfa40010d1a239d71ba722c7707e8a4ae967b725edc84d5f8c425bc25efa` |
| [spoken04KU/spoken.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/spoken.jsonl) | [环境](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/env.json) · [哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/spoken04KU/sha.json) | `8837a3203f33787d7a68447c95cf8b5b14bd0438b9b0ee3f0b839dd4b6361973` |
| [llmKU/common.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmKU/common.json) | [环境](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmKU/env.json) · [哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmKU/sha.json) | `3a27c01cf61270668d6c14a3752ee0feaf97c136a2de4a357ba46dabc16c6658` |
| [llmKU/kv.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmKU/kv.json) | [环境](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmKU/env.json) · [哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmKU/sha.json) | `2f5c863ed5db1d216e3f69aa449f8d13714e6fad92257d07f4f5dd6000deef1d` |
| [llmPrompt02/stream_check.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/stream_check.json) | [环境](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/env.json) · [哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/sha.json) | `3f648cd652eee6c0f7e257807c356b0c08c47e44847e943e51ff5cfa88f6ad19` |
| [fitZP04/voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl) | [环境](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/env.json) · [哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/sha.json) | `154ec819514a868ab606bd57e0d990939da218dd5145beb4c64a1a9496b972ca` |
| [long09/thermal.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/thermal.jsonl) | [环境](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/env.json) · [哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/sha.json) | `97ef4f1e8af770c0a864ef8b22b2f3a07f5fda66d616a3fdc810612df6decbfa` |
| [long09/long.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/long.jsonl) | [环境](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/env.json) · [哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/sha.json) | `9275521570bf98887f9d4f1da0960dc062cae7eb2b4064a151df057b2dc923ed` |
