# B 连续对话的同连接重复分句

两条连接各 14 轮，28/28 轮采用投机结果。77 句里 61 句通过逐句检查，11 句截尾，1 句失败，4 句重试过。
跨轮同连接原文重复 17 次。假定同一进程音色与设置不变，按逐句合格的首次正式交付结果回放，最多命中 14 次，其中首句 8 次、后续 6 次。14 次复核为 PCM 与分包均相同且两端合格。
重复目标合计 84 包，654,240 字节，13.630 秒 PCM。网关记录的这些句子耗时合计 12543.75 ms，全部分句 81658.97 ms。按有文本的 worker 返回记录复核，重复目标合计 11718.9 ms。多段可重叠，投机首句可能已提前准备，不能据此给出端到端提速。

客户端播完回执 0 轮，带 worker 代次的记录 0 轮，严格可证复用 0 次。B 的客户端只记录接收数据，真实听完情况未知。
按网页空队列启动延迟 20 ms 回放，24/28 轮的队列末尾晚于 `llm_final`。14 次假想命中里有 7 次的来源句在原轮 `llm_final` 时仍预计有 PCM 待播。此处按重复机会计数，队列重建不证明实际播出或实际被切断。

## 仅改变原句入库条件的上限

|原句入库条件|全部命中|首句|仅缓存后续分句|原句与目标均干净且包和 PCM 相同|
|---|---:|---:|---:|---:|
|单句通过|14|8|6|14|
|另要求原轮无失败和截尾|11|5|6|11|
|另要求原轮全部分句通过|4|2|2|4|

所有列均只用之前轮次的入库项。只模拟目标走正式采纳路径，不用目标轮未来的异常决定查询。仅在普通非投机分支接入，本批覆盖为零。

## 有界回放

|条数|总 KiB|单项 KiB|逐句|原轮无失败和截尾|原轮全部通过|逐句峰值字节|逐句淘汰|
|---:|---:|---:|---:|---:|---:|---:|---:|
|0|0|0|0|0|0|0|0|
|1|128|128|2|2|1|107040|56|
|4|256|128|5|5|4|257520|47|
|8|512|128|11|10|4|507600|33|
|16|512|128|12|10|4|523680|24|
|16|1024|128|13|11|4|938880|15|
|32|1024|128|13|11|4|1044720|8|
|32|2048|128|14|11|4|1443360|0|
|32|2048|64|11|8|4|734400|0|
|32|2048|256|14|11|4|1588800|0|

只计每条连接已入库 PCM 负载，未含索引、分包对象、暂存或任务开销。切换连接立即清空。

## 同连接原文重复的逐条核对

|初次轮/句|再现轮/句|原始分句|续句属性|再现 PCM 字节|包数|同 PCM / 同分包|逐句检查|
|---|---|---|---|---:|---:|---|---|
|[s1_t01/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L1)|[s1_t07/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L7)|好的，|否|22320|4|是 / 是|通过|
|[s1_t01/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L1)|[s1_t11/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L11)|好的，|否|22320|4|是 / 是|通过|
|[s1_t12/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L12)|[s1_t13/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L13)|你现在叫小|是|33120|4|是 / 是|通过|
|[s1_t09/4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L9)|[s1_t13/3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L13)|不能吃香菜。|否|41520|5|是 / 是|通过|
|[s1_t12/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L12)|[s1_t14/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L14)|你现在叫小|是|33120|4|是 / 是|通过|
|[s1_t13/2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L13)|[s1_t14/2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L14)|刚，住在上海，|否|57360|8|是 / 是|通过|
|[s1_t09/4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L9)|[s1_t14/3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L14)|不能吃香菜。|否|41520|5|是 / 是|通过|
|[s2_t01/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L15)|[s2_t02/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L16)|第一步：|否|23040|4|是 / 是|通过|
|[s2_t01/6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L15)|[s2_t02/4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L16)|复习所学内容以巩固记忆。|否|99840|11|是 / 是|通过|
|[s2_t01/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L15)|[s2_t06/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L20)|第一步：|否|23040|4|是 / 是|通过|
|[s2_t02/2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L16)|[s2_t06/2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L20)|收集资料。\n第二步：|否|48720|5|是 / 是|排除，截尾|
|[s2_t01/6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L15)|[s2_t06/4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L20)|复习所学内容以巩固记忆。|否|99840|11|是 / 是|通过|
|[s2_t01/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L15)|[s2_t11/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L25)|第一步：|否|23040|4|是 / 是|通过|
|[s2_t02/2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L16)|[s2_t11/2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L25)|收集资料。\n第二步：|否|48720|5|是 / 是|排除，截尾|
|[s2_t06/3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L20)|[s2_t11/3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L25)|练习口语。\n第三步：|否|35520|4|是 / 是|排除，截尾|
|[s2_t01/6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L15)|[s2_t11/4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L25)|复习所学内容以巩固记忆。|否|99840|11|是 / 是|通过|
|[s2_t03/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L17)|[s2_t14/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L28)|第二步是“|是|34320|5|是 / 是|通过|

## 核验边界

网关 82 次尝试。原生 [tts.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/tts.log) 有 66 条带文本返回，其中 66 条 `complete=True`。复原的未截尾末次候选文本整个序列与这些返回相同。另有 17 次断管，原生结果总数多 1 条。没有逐请求 ID，断管归属和投机原因无法唯一核实。

[replay.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/cache30/replay.json) 保留完整哈希、实际包长、源位置、候选文本、原生返回行和各策略的配对。方法与安全限制见 [README.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/cache30/README.md)。
