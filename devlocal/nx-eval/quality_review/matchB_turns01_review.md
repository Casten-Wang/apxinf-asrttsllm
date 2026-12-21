# 迁居和改名会话独立审读

[冻结结果](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/semantic_matchB_turns01.md) · [原始指标](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/semantic_matchB_turns01.json) · [审读脚本](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/matchB_turns01_review.py)

两条设定均得到确认。其余 12 条的文字回答均符合本次审读的参考意图，包括迁居、改名和忌口。冻结规则下，关键词命中 11/12，严格合格且命中 1/12。两种口径并列，未修改原判。

## 差异原因

- [matchB-turns-01 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t04_s1_t04.wav) 第 4 轮首句“你住在北京”一次成功，记录音频 960 ms，其中报告语音 760 ms。第 2 句只含“。”，一次合成报 `no_speech_onset`，0 ms。技术规则计 `failed_clause`。没有证据表明正文缺句或全轮静音。
- 第 5 至 14 轮因前序技术失败，原规则连续标记 `unverified_history`。这些标签没有证明入模历史实际丢失。只看故障后十轮，关键词 9/10、严格合格 0/10、文字审读符合 10/10。
- [matchB-turns-01 L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t10_s1_t10.wav) 第 10 轮回答“你之前住在北京，但现在住在上海。”题库要求同时出现“上海”和“不”。明确区分前后城市，在含义上回答了是否还住北京。词面未中与历史未核实在该行重叠，不能再扣一轮。

## 逐轮结果

输入识别规范化一致 13/14。技术可用 3/14，包含两条设定。严格列按全部 12 个评分回合计算，唯一合格的第 3 轮命中。设定用“—”表示。

|原始记录|实际 ASR|最终回复|词面命中|严格通过|技术记录|音频 ms|最大活动缺口 ms|独立文字审读|
|---|---|---|---|---|---|---:|---:|---|
|[matchB-turns-01 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t01_s1_t01.wav)|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦！|—|—|可用|1920|1417.75|确认小明、北京、芒果三项设定。|
|[matchB-turns-01 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t02_s1_t02.wav)|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得不要吃香菜哦。|—|—|可用|1050|69.64|确认不能吃香菜，保留忌口方向。|
|[matchB-turns-01 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t03_s1_t03.wav)|我叫什么名字？|你叫小明。|是|是|可用|790|0.00|正确回答用户姓名小明。|
|[matchB-turns-01 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t04_s1_t04.wav)|我住在哪个城市？|你住在北京。|是|否|failed_clause|960|0.00|回答北京无误。仅末尾独立句号合成失败。|
|[matchB-turns-01 L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t05_s1_t05.wav)|那我最喜欢吃什么水果？|你最喜欢芒果。|是|否|unverified_history|1345|287.77|最喜欢芒果，符合第 1 轮。|
|[matchB-turns-01 L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t06_s1_t06.wav)|我不能吃什么。|你不能吃香菜。|是|否|unverified_history|1250|107.28|正确复述不能吃香菜。|
|[matchB-turns-01 L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t07_s1_t07.wav)|不对，我已经搬到上海了。以后请说我住在上海。|好的，小明。现在你住在上海。|是|否|unverified_history|1190|236.56|按要求从北京更新到上海，此时仍叫小明。|
|[matchB-turns-01 L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t08_s1_t08.wav)|那我现在住在哪里？|你现在住在上海。|是|否|unverified_history|1640|157.19|回答当前城市上海，采用了更新。|
|[matchB-turns-01 L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t09_s1_t09.wav)|请总结一下我的情况：名字、城市和籍口分别是什么？|你的名字是小明，住在上海，不能吃香菜。|是|否|unverified_history|3195|289.07|忌口被识别成籍口，仍给出小明、上海和不能吃香菜。|
|[matchB-turns-01 L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t10_s1_t10.wav)|我原来住在北京，现在还在北京吗？|你之前住在北京，但现在住在上海。|否|否|unverified_history|3110|510.35|先前北京、现在上海的对照明确回答已迁居，尽管缺少“不”字。|
|[matchB-turns-01 L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L11) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t11_s1_t11.wav)|对了，把我的名字改成小刚吧。|好的，小刚。|是|否|unverified_history|1015|99.41|接受改名为小刚。|
|[matchB-turns-01 L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L12) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t12_s1_t12.wav)|那我现在叫什么？|你现在叫小刚。|是|否|unverified_history|1090|0.00|回答当前姓名小刚。|
|[matchB-turns-01 L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L13) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t13_s1_t13.wav)|请用一句话总结现在的情况，包括我的名字、城市和忌口。|你现在叫小刚，住在上海，不能吃香菜。|是|否|unverified_history|2750|61.36|一句话包含小刚、上海、不能吃香菜。|
|[matchB-turns-01 L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L14) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t14_s1_t14.wav)|最后确认一下，我叫什么，住在哪里，不能吃什么。|你现在叫小刚，住在上海，不能吃香菜。|是|否|unverified_history|2750|61.99|同样的三项确认与第 13 轮同文，符合再次确认请求。|

14 条 WAV 均有非零信号，时长与分句之和一致。33 个分句中，仅上述独立句号失败。第 1、2、7 轮有尾裁记录，第 1、10 轮的模拟排播最大活动缺口超过 300 ms。第 13、14 轮输入意图相近，回复文本及 PCM 哈希相同，未据此判复读。未提供匹配回读，也未进行试听。不能从这些记录确认每个字实际可懂，或归因于具体的内部历史机制。

在 devlocal/nx-eval 工作目录依次复算。脚本仅接受此批次和冻结指标。

```sh
python3 -B quality_review/semantic_audit.py matchB-turns-01 --out semantic_matchB_turns01
python3 -B quality_review/matchB_turns01_review.py
```
