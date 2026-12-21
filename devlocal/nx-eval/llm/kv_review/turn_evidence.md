# 真实语音多轮 KV 与 long09 独立复核

fitZP04 的 5 个语音续轮中，最终回复命中 4 次，共复用 893 个 token。另有一次命中只出现在服务累计计数里。将它算入最终回复会把 4/5 错报为 5/5。long09 用冻结历史测量冷、热差异，不能据此预测端到端语音提速。

## long09 配对结果

[独立复核程序](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/long09_review.py)从 [long.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/long.jsonl) 重建两段各 21 轮的输入，逐一核对冷、热请求及[启动计划摘要](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/long09.log#L14)。会话 0 先冷后热，会话 1 顺序相反。共 84 条记录，42/42 对原文、生成 ID、末次采样、输入及输出长度一致。在复用侧，34/34 个命中一致，全部保留整个上轮输入，共 16,070/18,098 个输入 token。服务累计值按命中从零逐条递增。

每段第 1、18 轮 reset，第 [17](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/long.jsonl#L38) 轮滑窗、第 [20](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/long.jsonl#L41) 轮改写旧消息触发 history，均复用 0。第 12 轮的新更正仍在末尾追加，可以命中。最大输入 1085 个 token，命中新算 25–270 个，6 条超过 64。第 0 段第 18 轮[冷](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/long.jsonl#L18)和[复用侧](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/long.jsonl#L39)均达到 32 token 上限，末采样 38773 不在[结束 ID 列表](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/llm.log#L5)。它们属于 reset 对照，输出一致仍可能没有说完。

| 命中子集 | 对数 | 首字更快数 | 冷TTFT | 热TTFT | 配对TTFT节省 | 服务TTFT节省 | 配对总耗时节省 |
|---|---|---|---|---|---|---|---|
| 全部 | 34 | 34 | 167.28 | 41.66 | 113.66 | 113.8 | 113.45 |
| 先冷 | 17 | 17 | 167.11 | 41.68 | 112.36 | 112.68 | 112.56 |
| 先热 | 17 | 17 | 167.78 | 41.63 | 125.56 | 126.78 | 124.64 |

时间单位均为毫秒，冷、热列各自取中位数，节省列先逐对相减再取中位数。[逐请求准入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/thermal.jsonl)中有 27 次先冷却，合计等待 13.547 秒，最高准入温度 77.0 °C。[运行监控](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/long09/memory.tsv)峰值 81.75 °C，最低可用内存 8661 MiB。归档未记录输入 token ID、动态会话 UUID 或原始 HTTP 请求。这里按计划和服务回执核验。固定的历史助手每轮主动复述答案，不能用来证明真实记忆。

## 语音归档逐批核对

每个服务启动独立计数。阶段为网关打印的 llm_start 与 local_reply 次数，来源按最终事件的 usage 和本地标记归类。下界为带模型用量的最终事件数加累计命中差额。未产生回执的额外未命中调用无法计数。

| 归档 | 策略 | 输入 | 阶段模型/本地 | 最终模型/本地/未知 | KV已报告 | 最终命中 | 最后累计 | 差额 | 模型调用下界 |
|---|---|---|---|---|---|---|---|---|---|
| [fitZP04](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl) | prompt-only | 9 | 9/0 | 9/0/0 | 9 | 4 | 5 | 1 | 10 |
| [devMK](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl) | full | 14 | 14/0 | 14/0/0 | 14 | 4 | 5 | 1 | 15 |
| [devP](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl) | disabled | 15 | 15/0 | 15/0/0 | 15 | 0 | 0 | 0 | 15 |
| [fitCap06](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/voice.jsonl) | prompt-only | 4 | 3/1 | 3/1/0 | 3 | 0 | 0 | 0 | 3 |
| [fitB03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/voice.jsonl) | unreported | 3 | 3/0 | 3/0/0 | 0 | — | — | — | 3 |
| [matchB-turns-01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl) | unreported | 14 | 14/0 | 14/0/0 | 0 | — | — | — | 14 |

[本地拒绝设备操作](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/gw.log#L27)在[最终事件](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/voice.jsonl#L3)标注 `local_no_tool`、`llm_generated=false`、`tool_executed=false`，网关打印 `llm_ttft=local`。不计入模型 TTFT 或 KV 分母。fitB03 有模型用量但无 KV 字段。devP 明确 disabled。两种情况均不进入开启 KV 的续轮分母。

### 多轮会话

只纳入 s1、s2。续轮按每个连接序号大于 1 的最终事件计数。续轮分母包括异常事件，缺失最终事件和新连接首轮不进入分母。干净续轮需从会话开头到该轮均有可核验的语音与回复。推测和旧事实两项统计整个会话。时延依次是服务 TTFT、网关判定轮次结束到首音频 TTFA、客户端最后一包输入到首个可听帧的等待时间，单位毫秒。

| 归档 | 干净续轮/续轮 | 命中/开启KV续轮 | 复用/命中输入 | 超过旧输入 | 推测采纳/显式弃用 | 额外推测任务 | 旧用户事实词面通过 | 续轮时延p50 | 命中时延p50 |
|---|---|---|---|---|---|---|---|---|---|
| fitZP04 | 5/5 | 4/5 | 893/1004 | 0 | 6/0 | 2 | 4/4 | 37.58 / 495.32 / 896.97 | 37.25 / 559.99 / 914.44 |
| devMK | 5/5 | 4/5 | 930/1004 | 37 | 6/0 | 2 | 4/4 | 51.25 / 517.01 / 907.03 | 49.48 / 581.09 / 943.66 |
| devP | 5/5 | — | — | — | 6/0 | 2 | 1/4 | 96.81 / 501.72 / 896.99 | — / — / — |
| matchB-turns-01 | 0/13 | — | — | — | 14/0 | 5 | 7/8 | 124.7 / 459.27 / 865.0 | — / — / — |

fitZP04 与 devMK 的 s1 六轮识别、显示回复和输入长度逐项相同。devMK 多保留的 37 个位置越过上轮输入边界，符合使用生成缓存的 full 策略。两次运行的其他配置和温度没有随机配平。devP 连系统词和输入长度也不同。不能把组间时延或回答差异归因给 KV。devMK 的独立问题[第 3 行](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L3)和[第 6 行](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L6)存在 TTS 尾部截断，已标记，未污染新连接的 s1。

### 逐次来源与历史

[fitZP04 第 2 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L5)最终是 reset，缓存 0，服务累计从 0 增至 1。[网关日志阶段](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Z/gateway/session_orchestrator.py#L2807)在判断采纳前就输出 llm_start，不能当作独立请求。[推测任务](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Z/gateway/session_orchestrator.py#L1677)与[采纳](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Z/gateway/session_orchestrator.py#L2048)各自累计，[比率](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Z/gateway/session_orchestrator.py#L513)按四位小数取整。前两轮均采纳且采用率均 0.5，累计尝试依次为 2、4。六轮合计可反推 8 次尝试、6 次采纳、2 次未采纳。显式 `spec_discard=0` 只描述当前选中的任务。任务可能在真正发请求前被取消。

[恢复成功](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv.patch#L346)已增加计数，[中止](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv.patch#L399)可以早于发送用量。[请求键与取消](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Z/gateway/session_orchestrator.py#L1004)按请求分配并可失效。[服务日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/llm.log)只记加载、预热和监听，缺少逐请求 ID。差额能证实额外成功恢复，但无法确定对应哪个推测任务、是否完整生成、复用了多少或节省多少。推测任务估算和额外命中可能重叠，不能相加。

#### fitZP04

| 语音记录 | 网关 | 来源 | KV | 输入 | 复用 | 累计 | 差额 | TTFT | TTFA | 可听 | 本轮音频 | 文字历史 | 词面 | 回复 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| [s1_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L4) | [36](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/gw.log#L36) | model | reset | 132 | 0 | 0 | 0 | 71.66 | 228.43 | 1040.2 | 通过 | 首轮 | — | 好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？ |
| [s1_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L5) | [40](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/gw.log#L40) | model | reset | 176 | 0 | 1 | 1 | 88.18 | 95.97 | 896.97 | 通过 | 追加 | — | 明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？ |
| [s1_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L6) | [45](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/gw.log#L45) | model | hit | 212 | 176 | 2 | 0 | 37.58 | 666.89 | 981.53 | 通过 | 追加 | 有 | 你好，我是AI助手。你的名字是小明。 |
| [s1_t04](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L7) | [49](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/gw.log#L49) | model | hit | 241 | 212 | 3 | 0 | 36.92 | 272.05 | 604.77 | 通过 | 追加 | 有 | 你住在北京。 |
| [s1_t05](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L8) | [53](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/gw.log#L53) | model | hit | 264 | 241 | 4 | 0 | 62.35 | 495.32 | 876.36 | 通过 | 追加 | 有 | 你最喜欢芒果。 |
| [s1_t06](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L9) | [57](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/gw.log#L57) | model | hit | 287 | 264 | 5 | 0 | 35.31 | 624.66 | 952.52 | 通过 | 追加 | 有 | 你不能吃香菜。 |

原始记录 SHA-256 为 `154ec819514a868ab606bd57e0d990939da218dd5145beb4c64a1a9496b972ca`。归档异常列表为 `[]`。

#### matchB-turns-01

B 的 s1 单连接 14 个模型最终事件全部与网关阶段对齐，缺少 KV 回执。由采纳率推得 19 次推测任务、14 次采纳。第 1、2、7 轮尾截，第 4 轮合成失败，均为分句下标 1。其余 10 轮单轮音频检查通过。首轮已经尾截，连续干净续轮为 0。[旧版提交](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/B/gateway/session_orchestrator.py#L2005)仍把完整助手文本加入历史。第 11 至 14 轮裁剪后均由孤立助手消息开头。

词面通过 11/12。[第 10 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L10)答‘你之前住在北京，但现在住在上海。’语义已纠正旧城市，规则还要求出现‘不’，因此误判。第 13、14 轮正确说出小刚、上海、忌口香菜，旧用户的香菜原句在 B 的窗口外，仍可从较近助手的复述中读取。词面达标不能证明原用户消息仍在上下文中。

| 语音记录 | 网关 | 来源 | KV | 输入 | 复用 | 累计 | 差额 | TTFT | TTFA | 可听 | 本轮音频 | 文字历史 | 词面 | 回复 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| [s1_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L1) | [11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L11) | model | unreported | 83 | — | — | — | 58.61 | 43.66 | 885.68 | 尾截 | 首轮 | — | 好的，小明。记得你住在北京，喜欢芒果哦！ |
| [s1_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L2) | [16](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L16) | model | unreported | 122 | — | — | — | 69.17 | 32.82 | 865.0 | 尾截 | 追加 | — | 明白了，小明。记得不要吃香菜哦。 |
| [s1_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L3) | [21](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L21) | model | unreported | 151 | — | — | — | 85.67 | 516.75 | 845.52 | 通过 | 追加 | 有 | 你叫小明。 |
| [s1_t04](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L4) | [25](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L25) | model | unreported | 175 | — | — | — | 96.42 | 329.73 | 660.29 | 失败 | 追加 | 有 | 你住在北京。 |
| [s1_t05](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L5) | [31](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L31) | model | unreported | 198 | — | — | — | 104.78 | 1483.78 | 1830.02 | 通过 | 追加 | 有 | 你最喜欢芒果。 |
| [s1_t06](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L6) | [35](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L35) | model | unreported | 221 | — | — | — | 61.02 | 459.27 | 802.23 | 通过 | 追加 | 有 | 你不能吃香菜。 |
| [s1_t07](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L7) | [39](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L39) | model | unreported | 252 | — | — | — | 86.96 | 1.5 | 835.73 | 尾截 | 追加 | 有 | 好的，小明。现在你住在上海。 |
| [s1_t08](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L8) | [44](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L44) | model | unreported | 279 | — | — | — | 156.39 | 658.42 | 1004.25 | 通过 | 追加 | 有 | 你现在住在上海。 |
| [s1_t09](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L9) | [50](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L50) | model | unreported | 311 | — | — | — | 131.93 | 2631.52 | 3178.85 | 通过 | 追加 | 有 | 你的名字是小明，住在上海，不能吃香菜。 |
| [s1_t10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L10) | [54](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L54) | model | unreported | 346 | — | — | — | 148.39 | 356.99 | 804.79 | 通过 | 追加 | 缺 | 你之前住在北京，但现在住在上海。 |
| [s1_t11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L11) | [58](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L58) | model | unreported | 353 | — | — | — | 147.8 | 329.44 | 789.79 | 通过 | 孤立助手开头 | 有 | 好的，小刚。 |
| [s1_t12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L12) | [62](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L62) | model | unreported | 336 | — | — | — | 159.1 | 695.31 | 1025.45 | 通过 | 孤立助手开头 | 有 | 你现在叫小刚。 |
| [s1_t13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L13) | [66](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L66) | model | unreported | 340 | — | — | — | 124.7 | 365.74 | 1203.42 | 通过 | 孤立助手开头 | 有 | 你现在叫小刚，住在上海，不能吃香菜。 |
| [s1_t14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L14) | [70](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/gw.log#L70) | model | unreported | 353 | — | — | — | 125.94 | 659.19 | 1206.75 | 通过 | 孤立助手开头 | 有 | 你现在叫小刚，住在上海，不能吃香菜。 |

原始记录 SHA-256 为 `d8365d228e93aeebfbbdeb9f625604245612a8253a0bc238cf01cb44ddd2befb`。归档异常列表为 `[[1, 'audio_or_history', None, {'failed': [], 'tail_cut': [1]}], [2, 'audio_or_history', None, {'failed': [], 'tail_cut': [1]}], [4, 'audio_or_history', None, {'failed': [1], 'tail_cut': []}], [7, 'audio_or_history', None, {'failed': [], 'tail_cut': [1]}]]`。

## 复核范围与复现

- [语音审计程序](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/voice_turns.py)用调用清单、语料目录和源码哈希检查输入次序、来源与分组。按[客户端](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/voice.py#L105)的事件提取每条 llm_final，顶层 metrics 只作末条镜像校验。多响应、缺失响应、错误、跨 epoch、未提交、语音通知替代和音频截断均保留异常。阶段数不一致时停止逐条日志配对。
- 依据[历史裁剪](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Z/gateway/session_orchestrator.py#L565)以及[旧版历史裁剪](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/B/gateway/session_orchestrator.py#L533)重建已知的非系统历史，检查缓存长度和消息追加。单轮音频异常会终止干净续轮统计。文字历史依据实际版本的提交逻辑单独检查。遇到未提交或通知替代，后续停止推断该连接的文字历史。历史只代表可见事件与已知源码相容，无法读取实际在内存中提交的消息或验证输入逐 token 相同。词面项取自[语料目录](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/catalog.json)。旧用户事实限定所有目标词组都在可见旧用户输入中出现且当前问题未直接提供任一目标词。助手也可能复述过，否定、归属和旧事实冲突仍须人工判断。
- 按[播放队列](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/voice.py#L15)从录制 WAV 重新计算首个 10 毫秒活跃帧和排队时刻。它是客户端可听起点估计，不能证明听者实际听见。JSON 同时报告 p50、最近秩 p95 和样本数。
- 默认按归档独立展示。匹配分片 01 校验 s1、02 校验 s2，按语料顺序各 14 个输入。传入一批标签即可限制范围，自动发现只覆盖已回收目录。每个新服务累计从零起算。多个批次不能共用命中计数器。未能唯一反推的尝试数留空，额外尝试合计只覆盖可反推区间。

在评测根目录运行以下离线检查。`--strict` 还会因为实际会话或音频异常返回非零。末行按本次选择范围重建报告。`--matches` 自动加入已回收匹配分片。没有匹配归档时，带该选项的命令将明确报错。

```bash
python3 -B llm/kv_review/long09_review.py
python3 -B llm/kv_review/voice_turns.py fitZP04 --strict
python3 -B llm/kv_review/voice_turns.py --summary
python3 -B llm/kv_review/voice_turns.py --matches --summary
python3 -B -m unittest discover -s llm/kv_review -p 'test_*.py'
python3 -B llm/kv_review/turn_evidence.py --write --matches
```
