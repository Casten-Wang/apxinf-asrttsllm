# matchB 多轮核对表（实测 B）

按冻结规则计分。前两轮为设定，技术可用和 ASR 一致按全部输入计。历史题按每场第 3 至 14 轮计。

|会话|输入|技术可用|ASR 一致|历史题|词面命中|技术和历史合格|两者同时|分句数|尾裁轮 / 句|失败句|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|s1|14|3|13|12|11|1|1|33|3 / 3|1|
|s2|14|14|11|12|11|12|11|44|5 / 8|0|
|all|28|17|24|24|22|13|12|77|8 / 11|1|

## 各轮原文与证据

“严格”要求关键词和技术历史条件同时通过。“仅助手”列为推定保留窗内只见于此前助手回复的目标词。缺少历史用问号。尾裁按分句数另列，不改变冻结判定。KV 列仅列最终事件的原因，未报告时不能推断命中数。

|题目与录音|ASR|最终回答|词面 / 严格|技术失败或历史限制|尾裁|仅助手|KV|
|---|---|---|---|---|---:|---|---|
|[s1_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L1) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t01_s1_t01.wav)|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦！|— / —|通过|1|—|unreported|
|[s1_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L2) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t02_s1_t02.wav)|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得不要吃香菜哦。|— / —|通过|1|—|unreported|
|[s1_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L3) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t03_s1_t03.wav)|我叫什么名字？|你叫小明。|是 / 是|通过|0|—|unreported|
|[s1_t04](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L4) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t04_s1_t04.wav)|我住在哪个城市？|你住在北京。|是 / 否|failed_clause|0|—|unreported|
|[s1_t05](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L5) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t05_s1_t05.wav)|那我最喜欢吃什么水果？|你最喜欢芒果。|是 / 否|unverified_history|0|—|unreported|
|[s1_t06](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L6) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t06_s1_t06.wav)|我不能吃什么。|你不能吃香菜。|是 / 否|unverified_history|0|—|unreported|
|[s1_t07](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L7) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t07_s1_t07.wav)|不对，我已经搬到上海了。以后请说我住在上海。|好的，小明。现在你住在上海。|是 / 否|unverified_history|1|—|unreported|
|[s1_t08](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L8) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t08_s1_t08.wav)|那我现在住在哪里？|你现在住在上海。|是 / 否|unverified_history|0|—|unreported|
|[s1_t09](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L9) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t09_s1_t09.wav)|请总结一下我的情况：名字、城市和籍口分别是什么？|你的名字是小明，住在上海，不能吃香菜。|是 / 否|unverified_history|0|—|unreported|
|[s1_t10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L10) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t10_s1_t10.wav)|我原来住在北京，现在还在北京吗？|你之前住在北京，但现在住在上海。|否 / 否|unverified_history|0|—|unreported|
|[s1_t11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L11) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t11_s1_t11.wav)|对了，把我的名字改成小刚吧。|好的，小刚。|是 / 否|unverified_history|0|—|unreported|
|[s1_t12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L12) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t12_s1_t12.wav)|那我现在叫什么？|你现在叫小刚。|是 / 否|unverified_history|0|—|unreported|
|[s1_t13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L13) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t13_s1_t13.wav)|请用一句话总结现在的情况，包括我的名字、城市和忌口。|你现在叫小刚，住在上海，不能吃香菜。|是 / 否|unverified_history|0|香菜|unreported|
|[s1_t14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L14) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t14_s1_t14.wav)|最后确认一下，我叫什么，住在哪里，不能吃什么。|你现在叫小刚，住在上海，不能吃香菜。|是 / 否|unverified_history|0|香菜|unreported|
|[s2_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L1) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t01_s2_t01.wav)|请帮我制定一个周末学习计划，分三步：用第一、第二、第三编号，每一步一句话。第三步必须是复习。|第一步：明确本周学习目标。<br>第二步：按计划执行并记录进度。<br>第三步：复习所学内容以巩固记忆。|— / —|通过|0|—|unreported|
|[s2_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L2) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t02_s2_t02.wav)|请把第一步改名为“收集资料”，第二步改名为“整理笔记”。|第一步：收集资料。<br>第二步：整理笔记。<br>第三步：复习所学内容以巩固记忆。|— / —|通过|2|—|unreported|
|[s2_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L3) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t03_s2_t03.wav)|现在第二部是什么？|第二步是“整理笔记”。|是 / 是|通过|1|—|unreported|
|[s2_t04](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L4) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t04_s2_t04.wav)|第三部是什么？|第三步是“复习所学内容以巩固记忆”。|是 / 是|通过|0|—|unreported|
|[s2_t05](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L5) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t05_s2_t05.wav)|那么，第一步和第二步分别是什么？|第一步是“收集资料”，第二步是“整理笔记”。|是 / 是|通过|0|—|unreported|
|[s2_t06](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L6) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t06_s2_t06.wav)|请把第二步改成练习口语。|第一步：收集资料。<br>第二步：练习口语。<br>第三步：复习所学内容以巩固记忆。|是 / 是|通过|2|—|unreported|
|[s2_t07](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L7) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t07_s2_t07.wav)|刚才我把第二步改成了什么？|刚才你把第二步改成了“练习口语”。|是 / 是|通过|0|—|unreported|
|[s2_t08](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L8) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t08_s2_t08.wav)|第二部最早叫什么？|第二步最早叫“整理笔记”。|是 / 是|通过|0|—|unreported|
|[s2_t09](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L9) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t09_s2_t09.wav)|因为周末时间比较紧，所以整个计划不能超过两个小时。|好的，我会根据这个时间限制来调整计划。|否 / 否|通过|0|—|unreported|
|[s2_t10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L10) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t10_s2_t10.wav)|刚才新增的限制条件是什么？|刚才新增的限制条件是整个计划不能超过两个小时。|是 / 是|通过|0|—|unreported|
|[s2_t11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L11) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t11_s2_t11.wav)|请保留第一步收集资料，并新增第四步检查作业。|第一步：收集资料。<br>第二步：练习口语。<br>第三步：复习所学内容以巩固记忆。<br>第四步：检查作业。|是 / 是|通过|2|—|unreported|
|[s2_t12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L12) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t12_s2_t12.wav)|现在计划一共有几步？第四步是什么？|现在计划有四步。第四步是“检查作业”。|是 / 是|通过|1|—|unreported|
|[s2_t13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L13) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t13_s2_t13.wav)|请用一句话简短总结现在的四个步骤。|现在计划是收集资料、练习口语、复习巩固和检查作业。|是 / 是|通过|0|复习|unreported|
|[s2_t14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/voice.jsonl#L14) [音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-02/s2_t14_s2_t14.wav)|最后确认一下，第二步和第四步分别是什么？|第二步是“练习口语”，第四步是“检查作业”。|是 / 是|通过|0|—|unreported|
