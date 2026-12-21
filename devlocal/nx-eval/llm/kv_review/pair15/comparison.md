# B、C11 真实语音同轮对照

尚无 Ah 或 A28 多轮归档，暂不计算混合对照。

每个版本每轮只占一个位置。缺批记作空缺，缺少回执记作未报告。所有时延单位为毫秒，汇总显示中位数和括号内样本量。

| 归档 | 版本 | 网关 | 方式 | KV策略 | 输入数 | 连接数 | 对齐 | 最后累计 | 模型调用下界 | 异常项 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| [matchB-turns-01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl) | B | B | 普通 | 未报告 | 14 | 1 | 是 | — | 14 | 4 |

没有跳过其他候选批次。

后文三列时延均依次为最终模型请求 TTFT、网关轮末至首包 TTFA、客户端最后一包输入至估计可听帧。累计增量按服务进程连续差分，差额为增量减该最终事件的命中数。音频项依据分句标志和录音检查，Ac 网关无分句失败字段。

## s1 · 个人事实与更正

缺批版本为 C11。

| 版本 | 输入 | 模型/本地/缺回复 | 最终命中/开启KV续轮 | 复用/命中输入 | 全会话增量/差额 | 文字词面 | 旧用户词面 | 追加/孤立 | 音频通过 | 续轮模型时延 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B | 14 | 14 / 0 / 0 | — | — | — / — | 11/12 | 7/8 | 9 / 4 | 10/14 | 124.70 (13) / 459.27 (13) / 865.00 (13) |

同轮差值按右版减左版计算，负数表示右版更快。限定续轮、双方都是模型最终回复、两边识别文本完全相同。若配置、温度、历史或推测不同，差值无法单独归因于 KV。

尚无共同模型续轮，暂不计算版本差值。

逐轮的“事实”依次为回复词面通过、旧用户词面齐全且本轮没给出任何目标词、当前识别含任一目标词。历史列记录当前输入的可重建情况。

| 题号 | 版本 | 网关 | 来源 | 最终KV | 复用/输入 | 累计/增量/差额 | TTFT/TTFA/可听 | 事实 | 历史 | 音频 | 识别 | 回复 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| [s1_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L1) | B | [11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L11) | model | 未报告 | — / 83 | — / — / — | 58.61 / 43.66 / 885.68 | — / — / — | 首轮 | 尾截 | 你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。 | 好的，小明。记得你住在北京，喜欢芒果哦！ |
| [s1_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L2) | B | [16](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L16) | model | 未报告 | — / 122 | — / — / — | 69.17 / 32.82 / 865.00 | — / — / — | 追加 | 尾截 | 还有，我不能吃香菜，请记住我的忌口。 | 明白了，小明。记得不要吃香菜哦。 |
| [s1_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L3) | B | [21](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L21) | model | 未报告 | — / 151 | — / — / — | 85.67 / 516.75 / 845.52 | 是 / 是 / 否 | 追加 | 通过 | 我叫什么名字？ | 你叫小明。 |
| [s1_t04](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L4) | B | [25](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L25) | model | 未报告 | — / 175 | — / — / — | 96.42 / 329.73 / 660.29 | 是 / 是 / 否 | 追加 | 失败 | 我住在哪个城市？ | 你住在北京。 |
| [s1_t05](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L5) | B | [31](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L31) | model | 未报告 | — / 198 | — / — / — | 104.78 / 1483.78 / 1830.02 | 是 / 是 / 否 | 追加 | 通过 | 那我最喜欢吃什么水果？ | 你最喜欢芒果。 |
| [s1_t06](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L6) | B | [35](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L35) | model | 未报告 | — / 221 | — / — / — | 61.02 / 459.27 / 802.23 | 是 / 是 / 否 | 追加 | 通过 | 我不能吃什么。 | 你不能吃香菜。 |
| [s1_t07](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L7) | B | [39](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L39) | model | 未报告 | — / 252 | — / — / — | 86.96 / 1.50 / 835.73 | 是 / 否 / 是 | 追加 | 尾截 | 不对，我已经搬到上海了。以后请说我住在上海。 | 好的，小明。现在你住在上海。 |
| [s1_t08](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L8) | B | [44](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L44) | model | 未报告 | — / 279 | — / — / — | 156.39 / 658.42 / 1004.25 | 是 / 是 / 否 | 追加 | 通过 | 那我现在住在哪里？ | 你现在住在上海。 |
| [s1_t09](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L9) | B | [50](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L50) | model | 未报告 | — / 311 | — / — / — | 131.93 / 2631.52 / 3178.85 | 是 / 是 / 否 | 追加 | 通过 | 请总结一下我的情况：名字、城市和籍口分别是什么？ | 你的名字是小明，住在上海，不能吃香菜。 |
| [s1_t10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L10) | B | [54](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L54) | model | 未报告 | — / 346 | — / — / — | 148.39 / 356.99 / 804.79 | 否 / 是 / 否 | 追加 | 通过 | 我原来住在北京，现在还在北京吗？ | 你之前住在北京，但现在住在上海。 |
| [s1_t11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L11) | B | [58](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L58) | model | 未报告 | — / 353 | — / — / — | 147.80 / 329.44 / 789.79 | 是 / 否 / 是 | 孤立助手 | 通过 | 对了，把我的名字改成小刚吧。 | 好的，小刚。 |
| [s1_t12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L12) | B | [62](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L62) | model | 未报告 | — / 336 | — / — / — | 159.10 / 695.31 / 1025.45 | 是 / 是 / 否 | 孤立助手 | 通过 | 那我现在叫什么？ | 你现在叫小刚。 |
| [s1_t13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L13) | B | [66](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L66) | model | 未报告 | — / 340 | — / — / — | 124.70 / 365.74 / 1203.42 | 是 / 否 / 否 | 孤立助手 · 仅助手含香菜 | 通过 | 请用一句话总结现在的情况，包括我的名字、城市和忌口。 | 你现在叫小刚，住在上海，不能吃香菜。 |
| [s1_t14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L14) | B | [70](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L70) | model | 未报告 | — / 353 | — / — / — | 125.94 / 659.19 / 1206.75 | 是 / 否 / 否 | 孤立助手 · 仅助手含香菜 | 通过 | 最后确认一下，我叫什么，住在哪里，不能吃什么。 | 你现在叫小刚，住在上海，不能吃香菜。 |

## s2 · 学习计划与更正

缺批版本为 B、C11。

## 解释边界

- 每个版本可使用两个分片或同一进程的两段会话。后者在 s2 重新建立连接并清空历史，累计命中继续沿用服务计数。各段的额外命中只定位到回执间隔，不能归属某个推测任务。
- 未报告 KV 用量的旧服务无法仅靠时延判断是否复用。计入模型调用下界的只有模型最终用量和累计额外命中。
- 词面核对按语料中的分组和排除词执行，不识别否定、归属或新旧冲突。旧用户词面只查可见窗口，较近助手也可能复述过。历史可重建不代表已核对服务实际输入 ID。
- 单轮音频通过不保证整会话无中断。尾截或失败的测量仍保留，Ac 网关的轮序依据连接与输入顺序推导。打开题号可查原始事件。
