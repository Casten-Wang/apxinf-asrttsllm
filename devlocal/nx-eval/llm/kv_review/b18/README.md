# B 两段多轮语音的事实、历史与送达审查

**两段各 14 轮，24 道历史题中有 22 道关键词命中，12 道同时满足冻结的技术与历史条件。** 差距主要来自第一段第 4 轮独立句号合成失败。第二段有一道关键词通过的题，答词所在分句仅有 105 毫秒音频，建议优先复听。

[逐轮原话、录音、评分](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/b18/turns.md) · [结构化证据](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/b18/evidence.json) · [复核脚本](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/b18/review.py) · [规则摘要](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/b18/rules.json)

|会话|ASR 规范化一致|技术可用含设定|历史题词面命中|技术及历史合格|两者同时|尾裁轮数 / 分句数|
|---|---:|---:|---:|---:|---:|---:|
|迁居和改名|13/14|3/14|11/12|1/12|1/12|3 / 3|
|周末学习计划|11/14|14/14|11/12|12/12|11/12|5 / 8|
|合计|24/28|17/28|22/24|13/24|12/24|8 / 11|

各场第 1、2 轮建上下文。采用[既有题意](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/semantic_audit.py#L43-L52)、[技术门槛和词面判定](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/readback/score.py#L201-L235)、[历史资格判定](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/assess.py#L142-L176)及[冻结汇总](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/semantic_audit.py#L247-L262)。下文逐段审读不改判分。结论只绑定这两份采集，完整 SHA-256 见结构化证据的 `sources` 和每条录音的 `frozen.wav_sha256`。

## 第二段的四步计划

|原始记录|事实、更正与歧义|
|---|---|
|[第 1–2 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L1-L2)|首轮按三步编号，各一句，第三步复习。第二步原文为“按计划执行并记录进度”。第 2 轮用户给前两步命名“收集资料、整理笔记”，回复照办，保留复习。|
|[第 3–5 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L3-L5)|分别答整理笔记、复习、收集资料和整理笔记。第 3、4 轮把“步”识成“部”，文字回复仍指正确步骤。第 3 轮存在关键答词的送达风险。|
|[第 6–8 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L6-L8)|第 6 轮第二步改为练习口语，第 7 轮答对新值。第 8 轮又识成“部”，答“最早叫整理笔记”符合题库和用户首次指定的名称。若按首轮助手最初给出的内容追溯，则漏了“按计划执行并记录进度”。这道题有两种时间起点，不能据此认定完整追溯成功。|
|[第 9–10 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L9-L10)|第 9 轮只说“我会根据这个时间限制来调整计划”，未重述数字和上限方向，词面判负。第 10 轮准确回答“整个计划不能超过两个小时”。该数值只出现在第 9 轮用户原话，助手此前没有复述，构成较强的跨轮记忆证据。此后没有分配各步时长，无法核验实际总时长。|
|[第 11–12 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L11-L12)|保留收集资料，追加第四步检查作业，中间两步正确。第 12 轮答“四步、检查作业”，问题本身含“第四步”，不能将“四”单独视为从历史取回。|
|[第 13–14 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L13-L14)|第 13 轮一句话依次概括收集资料、练习口语、复习巩固和检查作业。第 14 轮第二、四步对应无误。第 13 轮“复习”仍见于第 4、6、11 轮助手回复，最初用户指令已超出推定窗口。|

**执行声明。** 逐条读完两段 28 个最终回答，未发现声称完成外部操作的回答，事件和指标均未给出 `tool_executed` 标记。第 1 轮“按计划执行”是步骤说明，第 9 轮“我会……”是未来意向。末轮“检查作业”只列计划项。第一段的记名和改名均可由本次对话完成。两场没有开灯等设备操作题，不能据此评价工具调用、持久记忆或外部动作的真实性。

## 第一段的个人事实

- [第 1–6 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L1-L6)建立并正确回忆小明、北京、芒果和不能吃香菜，忌口方向正确。
- [第 7–10 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L7-L10)迁居上海后回答已更新。第 9 轮“忌口”识成“籍口”仍答对。第 10 轮“你之前住在北京，但现在住在上海。”明确区分新旧，题库还要求字面“不”，因此漏判。该轮已受历史门槛影响，合计只扣一次。
- [第 11–14 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L11-L14)改名小刚后未回退，末两轮小刚、上海、不能吃香菜均正确。第 13 轮香菜可追溯到助手第 6、9 轮，第 14 轮还可见助手第 13 轮。两轮均已看不到用户第 2 轮原话。

## 语音失败怎样影响历史

1. [第一段第 4 轮](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L4)的正文“你住在北京”产生 960 毫秒音频，随后独立句号报 `no_speech_onset`，音频为零。冻结规则记一次 `failed_clause`，第 5–14 轮连续出现 `unverified_history`。这十轮没有新增 `failed_clause`，第二段独立连接从头计算。后续文字正确与技术历史不合格可以同时成立。
2. [第二段第 3 轮网关](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/gw.log#L19-L23)标出答词分句尾裁。[录音](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t03_s2_t03.wav)共 820 毫秒，前 715 毫秒对应“第二步是”，剩下一个包对应“整理笔记”。24 kHz 单声道的末段样本区间为 `[17160,19680)`，只有 2520 个样本。按 5 毫秒不重叠窗口、RMS 超过满幅 1% 复核，21 窗仅 4 窗活动，与记录的 20 毫秒语音一致。**答词有严重漏读风险**，该轮在冻结规则中仍合格。此处是 PCM 诊断，没有听辨出具体缺了哪些字。
3. 77 个分句中，11 个尾裁分布于第一段 1、2、7 轮和第二段 2、3、6、11、12 轮。尾裁只作复听提示。第二段 2、6、11 轮都涉及跨步骤分句，12 轮影响含“四步、检查作业”的分句。各轮分句时长之和与 WAV 一致，仍无法据此保证可懂度。若额外排除发生尾裁或合成失败的当前轮，剩 19/28。若再要求从会话开头连续无此类异常，仅剩第二段首轮。两项均为诊断，不加入冻结评分。

## 历史窗口与 KV 边界

两场均有 14 个模型最终事件，和网关逐一对齐，全部采用投机生成。从记录的累计采用率反推两场另有 5、2 个额外尝试，无法从此数得知实际模型调用总数。**两片均未报告 KV 指标**，最终命中、累计增量、缓存 token 均未知。投机采用和历史可追加都不能代替命中证据。

按 B 的[投机裁剪](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/B/gateway/session_orchestrator.py#L533-L546)、[采用流程](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/B/gateway/session_orchestrator.py#L1837-L1841)和[完整回复写入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/B/gateway/session_orchestrator.py#L2005-L2014)重建会话。每场第 2–10 轮可顺序追加。第 11–14 轮触发 20 条非系统消息上限，窗首依次为第 1–4 轮孤立助手回复。该推定依据网关源码和对齐的最终文本，缺少逐请求原始模型输入，无法直接证明模型使用了哪条消息。两场合计 15 道题的全部目标词可在此前保留的用户话语找到，当前问题没有提供目标词，其中 14 道词面命中。助手也可能复述过这些词，且“不”等常见字本身无法证明事实来源。

## 复验与后续复用

从[评测根目录](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval)运行。只使用标准库，脚本只读归档并输出到标准输出。

```sh
p=llm/kv_review/b18
python3 -B "$p/review.py" matchB --arm B | cmp - "$p/turns.md"
python3 -B "$p/review.py" matchB --arm B --json | cmp - "$p/evidence.json"
python3 -B -m unittest discover -s "$p" -p 'test_*.py' -v
```

后续完整归档可分别执行下列命令。`--arm` 用于校验实测版本，省略时按启动记录识别。可追加 `--json` 查看来源角色、累计增量、音频边界和原始规则提示。只有匹配前缀的一份 28 轮完整批次或两份 14 轮分片可进入统计，缺片、混用、身份不符或规则摘要变化均报错。旧网关缺少的尾裁或失败字段用问号表示。以下只演示调用方式，新批次需另外逐句审读，不继承本报告的语义判词。

```sh
python3 -B llm/kv_review/b18/review.py warm18B --arm B
python3 -B llm/kv_review/b18/review.py warm17C --arm C11
python3 -B llm/kv_review/b18/review.py hybrid16 --arm Ah
```
