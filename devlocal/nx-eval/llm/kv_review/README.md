# 只复用 prompt 的成本与正确性

后续已有 prompt-only 实测。请先看[固定请求对照](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/prompt_evidence.md)和[真实语音多轮与长上下文复核](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/turn_evidence.md)。下面保留最初只有 U0、KU 时的分析。

现有二进制已支持 `APXINF_LLM_KV_PROMPT_ONLY=1`。优先验证 KUP，在新进程从空缓存开始，每轮始终开启 prompt-only。当时本地归档只有 U0、KU 的实测，尚无 KUP 的完整结果。保持生产 KV 关闭，不能把 KU 中只保留了上一轮 prompt 长度的命中都当作独立的 prompt-only 实验。

## 现有证据

U0 与 KU 的服务二进制 SHA256 均为 `3faa6808b9086fcd86841fcf222145ff6344f4f4478e59d90f845a8567753e51`，模型目录相同，均开 live buckets 和 ID 调试。固定历史的 24 对请求按完整请求摘要校验。独立差分使用同一请求强制冷重置，另有一次故意中断，没有输出比较，随后的请求计入冷对照。以下每格为文本、生成 ID 序列、最后一次采样 ID、完整 prompt 长度全相同的次数 / 可比次数。

| 缓存来源 | 固定历史 U0 对 KU | KU 独立重置差分 |
|---|---:|---:|
| 冷对照 | 2/2 | 16/16 |
| 前缀从未包含 decode 行 | 3/3 | 1/1 |
| 本轮直接保留了上一轮的 decode 行 | 5/10 | 2/6 |
| 仅保留旧 prompt 内的行，但继承更早的 decode 行 | 7/9 | 1/2 |

例如 `outing-4` 复用了 120 行，上一轮 prompt 只有 113 行。`outing-5` 复用 146 行，等于上一轮完整 prompt 长度，仍包含之前保留的 7 行。此时 U0 正确回答与小林同行，KU 漏掉了小林。两段固定历史共 7 轮 ID 改变，3 轮事实规则退步，均发生在直接或间接保留生成行之后。只有 4 个完全没有这种暴露的命中，样本不足以证明 prompt-only 足够。

### 可复用长度估算

在已知相同 token 前缀上把保留长度封顶为上一轮 prompt 长度。固定历史不随回答变化，下面只计算这个限制对已观测前缀长度的影响。没有估算新配置下的实际时间。

| 续轮集合 | 原 KU 复用 token | 封顶后 token | KU 尾长 | 封顶后尾长 |
|---|---:|---:|---:|---:|
| 固定历史 22 轮 | 4332 | 4293 | 22–33 | 25–33 |
| 强制冷对照的 9 次命中 | 1347 | 1272 | 18–42 | 19–42 |

固定历史可保留 99.10% 的已复用 token，独立差分可保留 94.43%。两个集合都没有跨过最小的 64 行预填桶。实际端到端延迟受注意力上下文长度、分桶实现和首字输出影响，需要单独测。KU 的固定历史续轮相对 U0 首字配对中位数节省 24.25 ms，这个数字只属于 KU。

## 补丁审查和实施边界

- `kv.patch` 的 `Request::plan` 在精确模板 token 前缀上限制 `cached <= old.prompt_len`。`live` 必须继续传旧 prompt 长度加成功 forward 数，才能同设备逻辑长度匹配。不要把 `live` 一起截短。`kv_require_prompt_only.patch` 只防止误开完整复用，不改变已开启 prompt-only 的计算。
- `resume_text` 先检查 live 长度、容量和非空后缀，再回退到 `keep`，按同一位置重算后缀。关闭 live buckets 时这条路径会拒绝复用。按源码没有发现可证明的固定偏移错误。缓存仅记录成功 forward 的生成行。长度上限未 forward 的最后采样不会发布。
- 本地 `scratch/tts_single/nx_src` 是近似快照，缺少受测 live bucket 分支。该快照的 INT8 激活逐行量化，不能从输入行数变化直接断定量化尺度共享。FA2 的 SM87、128 维、因果 BF16 预填采用 128×64 分块，尾部因果边界按 K 长度减 Q 长度平移。非 128 对齐的切点可能改变查询分块，但没有证明会改变有效行，也没有逐层数值记录。仅按长度向下取整无法保证相同输出，不建议直接部署此类补丁。

## 复核与下一步

在 `devlocal/nx-eval` 下离线运行。默认只读 U0 和 KU。得到 KUP 后再运行最后一行，`--rows` 可展示逐轮来源、保留长度和首次可能接触生成行的零基索引。

```sh
python3 -B llm/kv_review/test_review.py
python3 -B llm/kv_review/audit.py --rows runs/llmKU
python3 -B llm/kv_review/audit.py runs/llmKU runs/llmKUP
```

若 KUP 还没有实测，最省成本的板端验证直接复用现有构建和 KUP 配置。以下为供设备操作者使用的命令，标签须未使用。

```sh
./bench.sh KUP llmKUPcheck llm 'llm/common.py' 'llm/kv_diff.py --require-ids --out runs/llmKUPcheck/kv.json'
python3 -B llm/kv_review/audit.py runs/llmKUPcheck
```

同时核验 24 个固定历史输出及 25 个独立差分输出、22 和 9 次命中、16 个预期未命中的状态，并检查 `kv_diff.py` 的计数器与取消用例。不能用大量回退换取表面一致。即使全通过，结论也限于这两套样本。

### 如 KUP 仍出现分歧

`isolate.py` 可用同一 KU 或 KUP 二进制隔离有问题的固定历史轮次。上一轮冷重置后只采样一个 token，没有任何生成行可转入下一轮。目标请求使用固定历史，完全忽略这次采样文本。每个目标比较三次请求得到的两条输出，即完整冷预填、只预填上一轮后命中的结果。可加 `--chain` 让此前所有轮次都只采一个 token，分离整条链的影响。验证所有非首轮确实命中且保留长度等于旧 prompt 长度。默认选 KU 偏差的 7 轮，21 次请求。新发现的分歧可以按题名另选。

```sh
python3 -B llm/kv_review/isolate.py --chain outing-4 outing-5 birthday-8
./nx.sh put llm/kv_review
./bench.sh KU llmCut01 llm 'llm/kv_review/isolate.py --send --chain outing-4 outing-5 birthday-8'
```

第一行仅离线列出 26 次请求的计划。最后一行显式运行，原文与所有 ID 保存在 `runs/llmCut01/isolated.json`。这项实验刻意改动历史轮次的生成上限，不比较其运行速度。若直接命中一致、长链不一致，检查跨多次后缀预填的累计偏差，并尝试在分歧前限制连续命中深度、定期完整重算，仍须逐例对比。若直接命中也不同，用相同切点执行 `llm/diagnosis` 的 full/refill/split 比较，检查前缀写坏、重新预填产生的前缀不同或单纯改变后缀计算就出现差异。该工具默认四个 KU 目标，其他目标需另选同样的切点。在无法定位前继续关闭复用。若只在普通 KUP 失败而单 token 链一致，优先查旧 decode 覆盖、异步写和回退后有效范围。区别数值漂移与实现错误还需要逐层 K/V 字节、异常数值、错位和首个分歧处的惩罚后 logits 分差。

本次只运行了本地数据复核与四项 CPU 测试，模拟响应只验证协议和错误检测。没有启动服务或连接设备。
