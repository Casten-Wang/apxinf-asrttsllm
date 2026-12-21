# 两份连续语音多轮跑次的离线对照

在项目根目录执行。两侧可以是任意已归档、经原验证流程核验的完整跑次目录，名称和 ARM 无需符合特定前缀。输入固定为本地目录中的 s1、s2 各 14 轮。同一侧要求一次调用、两个独立会话，不能拼接两份分片。

```sh
cd /Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval && python3 -B llm/kv_review/c29/compare_turns.py runs/warm18B-turns runs/warm17C-turns
```

[compare_turns.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c29/compare_turns.py) 默认向标准输出写 Markdown。加 `--json` 可获得逐轮结构、原问题、关键词缺项、历史摘要、网关行号和各会话统计。只读本地数据，使用项目已有 Python 环境和 NumPy。单侧诊断和[单元测试](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c29/test_compare_turns.py)也可独立执行。

```sh
python3 -B llm/kv_review/c29/compare_turns.py --single runs/warm18B-turns --json
python3 -B -m unittest discover -s llm/kv_review/c29 -p 'test_*.py' -v
```

## 证据和读表方式

- 先核对[冻结依赖摘要](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/b18/rules.json)、命令、配置与应用源文件、服务日志身份、输入哈希和顺序、温控包装记录、网关连接、同轮事件镜像及 WAV 首响时序。缺目录、缺轮、重复、重连、多终答、来源冲突、局部 KV 字段残缺或累计计数回退会报错退出。它不能代替板端归档验收、签名校验或人工听音。Ac 旧网关没有 seq 时按连接内次序核对 epoch，JSON 标明来源。
- `model`、`local_no_tool`、`local_barge`、`local_calculation`、`unknown` 分开。仅将最终 `llm_usage.ttft_ms` 纳入模型 TTFT。网关镜像和投机采用、弃用字段在 JSON 中保留。无来源且无用量记未知。本地回答须在增量、终答和指标同时标明来源、动作、未调用工具及未生成模型回答。本地请求没有模型 TTFT 或 KV 命中率。
- 每侧 28 个输入，两会话共 26 个后续轮。KV 分母只包含这些后续轮中有完整遥测的行。`hit` 取最终请求的明确报告，`verified_hit` 对正例另查同会话前一模型轮、可追加的历史和 token 上界。只复用提示时上界为上一轮输入，否则为上一轮输入加生成。未命中的完整记录可核为否。命中但前序无法复核时，报告值保留，可核值为未知。`cached` 是可见终答的复用 token 总数，`verified_cached` 为可核子集。没有观测时用 `？` 或 `null`，有效样本数仍写 0。不能由时延、配置或计数倒推缺失值。
- `kv_hits` 跨会话累计。`gap_hits` 为自前一个可见计数以来的增量扣除本次终答命中，首次以新服务的 0 为基准。差额可能包含弃用的推测请求、漏报和其它未见调用，不能归给本轮。差额统计包括首轮，若中途缺遥测，差额属于截至当前的观测区间。服务日志只支持身份核验，逐轮遥测来自终答。本工具不能逐个核对模型缓存 token 的内容。
- `prior_invalid` 标示冻结规则的原始失败源。`retained_risks` 另按网关轮数、1500 字预算及助手开头裁剪策略，列出仍可能在上下文中的历史风险来源。`uncommitted` 不写入，`user_with_audio_notice` 保留用户及网关告警，普通提交按文本推演。冲突状态使余下窗口未知。裁尾、识别差异、文本提示均可能无害。源轮留在窗口不证明其完整回答进入模型，尤其是告警替换、孤立助手和音频失败时。
- 关键词和冻结上下文评分沿用旧规则。新标记只提示核查人名与城市更正、忌口否定、步骤顺序与最早版本、时间上限、相邻重复片段、同会话相同答案等。可能漏报或误报，请逐轮读 ASR、原题、答案和上下文。确认请求可能需要重复原答案。
- 两侧都为有效模型终答、ASR、先前记录摘要、推演窗口轮次及开头角色一致时，才计算同轮 TTFT 差。输出为第二侧减第一侧的逐轮差值中位数。默认的后续轮配对统计排除会话首轮。摘要是评测记录摘要，不含系统提示或实际 token 序列。系统提示、模型、温度、投机和历史均可能影响结果，无法单独归因 KV。

## 已用的本地实档

[完整 B](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl) 共 28 个模型终答，TTFT 中位 123.34 ms。KV 遥测全缺，命中率和复用量未知。关键词 22/24，冻结上下文 12/24。[第 4 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L4)失败句影响随后十轮历史资格。[第 10 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L10)正确区分了以前北京、现在上海，漏掉字面“不”。[第 14 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L14)与上轮答复相同，符合再次确认的请求。[第二会话第 9 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm18B-turns/voice.jsonl#L23)只确认时间约束，下一轮复述了两小时上限。

[devMK 第 9–10 行](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L9-L10)先出现一次未归属累计命中，随后终答命中 194 token，TTFT 47.70 ms。[无工具](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L18)和[打断](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L6)来源取真实归档。算术镜像和配对分支用内存变体测试，没有生成假跑次。[混合 Ah](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/hybrid16-turns/gw.log)虽有 28 行，却有 14 次连接及 56 次模型启动，按非连续反例测试。编写时暂缺完整 C 多轮档，尚无 B/C 整组对比结论。
