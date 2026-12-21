# C11 语音上下文与回答覆盖复核

**能证实真实前缀复用，尚不能据此判定真实记忆、全题质量或端到端加速。** 本次快照含 13 个 fit 批次、两组其他候选实测及两组打断协议。C11 有三份归档，模型与网关 SHA-256 分别以 `3faa6808`、`baeb5a0d` 开头。共 21 个模型最终事件均采用投机结果。普通生成路径只完成源码核对。详见 [逐题原文与指标](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c20/results.md) 和 [结构化证据](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c20/evidence.json)。

## 真实命中怎么传递

- [每次请求的会话、序号与重置](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L1062-L1078) 包括投机尝试。服务端检查同会话、连续序号、消息原样追加及 token 前缀。[prompt-only](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv.patch#L135-L183) 至多取上次提示词，当前提示词至少重算末 token。[恢复预填充成功才累计](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv.patch#L332-L356)，[回传四个字段](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv.patch#L422-L453)。累计 `kv_hits` 跨连接。计数增量减去可见命中只记差额，取消、弃用等不能靠差额逐笔归因。
- [投机流](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L1758-L1827) 经[采纳前](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L2105-L2106)或[采纳后](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L2283-L2292)写入 `metrics.llm_usage`。[普通流](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L4034-L4110) 同样写入。两路均要求 `[DONE]`，启用 KV 时网关只检查字典。脚本另验 `kv_hit`、`kv_hits`、`kv_cached_tokens`、`kv_reason` 联动、上界和时序。证据来自最终事件、网关时序、源码及启动清单。归档没有逐请求 SSE 抓包或完整 token ID。
- [恢复批](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L1-L8) 8 连接、20 个网关阶段，4 段故事按预期取消，剩下 16 个最终回复含 3 次本地确认、13 次模型回答。模型命中 5/13，均在天气追问中，故追问命中 5/8。复用 `119 + 4×123 = 611` token，占命中时当前提示词 881 token 的 69.4%，计数差额为 0。三次本地确认后追问均 `reset`。8 次追问全部完成，但固定天气问题无需回忆历史。取消故事没有最终用量，不计作未命中。
- 对照 [fitZP04](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L4-L9) 最终 4 次、累计 5 次，复用 893 token。[devMK](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L8-L13) 为 full，4 次复用 930 token，允许包含上轮生成部分。[fitFlow09](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L5-L9) 有一次分句失败、历史告警及下一轮重置，随后 3 次命中。四道历史题词面均通过，冻结严格分为 0/4。命中不能替代音频和上下文验收。

## 简短提示与本地回答的偏差

- [提示词](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L209-L235) 鼓励日常一两句，保留详细说明、指定句数和最新更正要求。两路请求上限均为 256 token。[历史](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L620-L635) 仍受 16 轮与 1500 字符共同限制。[恢复批后四场](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L5-L8) 的三句猫故事均给足三句。同样启用简短提示的 [devMK 天空题](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L2-L4) 实际给了四句话。以上没有覆盖 C11 的详细早餐、CPU/GPU 对照、算术与多轮纠错。
- [C11 单轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitC11v13/voice.jsonl#L1-L4) 四条都有最终文本和语音，技术合格 4/4，ASR 与参考一致 3/4。天气答无法获取实时信息，三种水果齐全，但“能帮助身体保持温暖”缺依据。长输入答“小”符合明确的一字选择，未展开其余拼接陈述。四条文本与 [fitCap06](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/voice.jsonl#L1-L4) 和 [fitF10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitF10/voice.jsonl#L1-L4) 相同。三次独立模型请求都 `reset`。开灯由本地拒绝，[实录](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitC11v13/n02_short_command_n02_short_command.wav) 有 2015 ms 音频、1665 ms 标记语音。首响 891.21 ms，网关 TTFA 352.42 ms。全四题首响中位 882.845 ms，三条模型中位 874.48 ms。对照 [fitZP04 模型拒绝](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L3) 首响 688.23 ms，[B 模型](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L18) 却虚称已开灯。不同版本、样本数及历史条件并非受控消融。
- [匹配器](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L31-L78) 对最终 ASR 整句匹配，常规仅灯、闹钟、短信，打断时才考虑停止或等待。[采纳前再校验](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L2046-L2080)，[本地事件](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L3788-L3800) 标明未生成、未执行，[走 TTS 并撤销 KV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L4113-L4180)。本地免走最终模型请求，保留 ASR 和 TTS。`llm_final` 是共用消息类型，[网关阶段](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L2886-L2925) 也不能计作 HTTP 次数。全机统计需保留本地样本，模型 TTFT 和命中分母需剔除本地，不能填零。参考文本离线重放仅 common 1/25 触发开灯、turns 0/28。ASR 丢失疑问、否定或复合后半句仍可能误路由，尚无这类真实录音的通过率。
- [另一个短打断批](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L1-L10) 判定 9/10 正确。人声噪声误切，模型开始回应“这句话听起来很温暖”，收到了 1575 ms 新 PCM。切换天气有完整拒答增量及 1035 ms 新 PCM。两次都没有最终事件，[客户端只短暂继续接收](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/voice.py#L83-L101)，无法证明完整播完或服务端漏答。5 个模型最终事件均重置，3 个本地确认均完成。两个协议均把 `p_stop` 识为“听一下。”并走 `wait` 回复“好的。”，不能据打断成功宣称意图区分正确。[冻结校验](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/interrupt_review.py#L274-L292) 按后缀找到两份同名客户端而报 `verified=false`。保留该标志，另用[清单](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/sha.json)完整路径核对根客户端、节流包装器及依赖，均匹配。

## 离线复验

在 `devlocal/nx-eval` 下执行。仅依赖本地归档和已有审查代码，无推理。首组三条对应 [脚本](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c20/audit.py)、[测试](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c20/test_c20.py) 与固定快照。

```sh
p=llm/kv_review/c20
python3 -B -m unittest discover -s "$p" -p 'test_*.py' -v
python3 -B "$p/audit.py" --json | cmp - "$p/evidence.json"
python3 -B "$p/audit.py" | cmp - "$p/results.md"
```

未来批次按真实目录名独立执行，缺批会明确报错。`warm17C` 要求 C11、节流客户端、完整计划和逐条启动记录，可单独核对 `-01` 等分片。仅有日志不能替代归档。输入缺行只列覆盖，不算整批。保留技术评分、词面和严格历史分、逐行 ASR、回复、路由变化、音频和失败标志。证据中 `voice_ms` 与打断协议的 `onset_ms` 计时起点不同，不合并。原始录音未做人耳验收。

```sh
python3 -B "$p/audit.py" warm17C-common
python3 -B "$p/audit.py" --json warm17C-turns
```
