# 对话语义与送达审计

[完整结构化证据](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/semantic_matchB_turns01.json) · [离线脚本](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/semantic_audit.py) · [逐条审读依据](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/semantic_reviews.json)

在 devlocal/nx-eval 工作目录复算。

```sh
python3 -B quality_review/semantic_audit.py matchB-turns-01 --out semantic_matchB_turns01
```

各标签独立展示。短试跑、重复输入与同题 EOS 控制不构成独立对照，不能据此比较版本胜负。只读存档，未访问设备、运行模型或听音。

## 实收回合

技术可用沿用采集分析的性能筛选。ASR 一致要求单条、身份无误且规范化后无字差。设定回合纳入实收，历史题另列按关键词命中、技术与历史合格、两者同时满足三项。均以有评分条件的实收历史题为分母。EOS 以实际触发计数。事件异常包括历史未核实、缺证和文本损坏，可与技术可用重叠。

|标签|实收|技术可用|ASR 一致|EOS 实际/意向|设定|历史题|命中/合格/两者|异常行|部分句无音|乱码|回读核验/可计分|文字问题/待核/未审|
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---|
|matchB-turns-01|14|3|13|0/0|2|12|11/1/1|11|0|0|0/0|0/0/14|

## 计划与覆盖

前四组为题库槽位覆盖数，未覆盖槽位见下方索引。试跑只按自身声明或分片布局核缺。采集计划计入混合文件中的打断项，打断项从上表和语义审读中剔除。原始分片缺少整片时，按题库覆盖查看缺口。合并文件经逐片校验优先采用，忽略的路径见 JSON。

|标签|common /25|turns /28|hard /44|controls /8|采集文件 实收/计划，缺项，额外，剔除打断|
|---|---:|---:|---:|---:|---|
|matchB-turns-01|0|14|0|0|matchB-turns-01 14/14，0，0，0|

## 事件异常与审读发现的问题

保留所有问题行。程序只确证记录、字差、时序和音频文件状态。文字审读由本次审计按原文判断，绑定来源、行号及整份采集 SHA-256。新标签或内容变化不会继承结论。“问题”包括无依据的动作声明，无法从日志推断物理灯的实际状态。“切题”只表示回复文本回应了主要意图。

|证据|题目|可核记录|文字审读|
|---|---|---|---|
|[matchB-turns-01 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t04_s1_t04.wav)|s1_t04|failed_clause|未审|
|[matchB-turns-01 L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t05_s1_t05.wav)|s1_t05|unverified_history|未审|
|[matchB-turns-01 L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t06_s1_t06.wav)|s1_t06|unverified_history|未审|
|[matchB-turns-01 L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t07_s1_t07.wav)|s1_t07|unverified_history|未审|
|[matchB-turns-01 L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t08_s1_t08.wav)|s1_t08|unverified_history|未审|
|[matchB-turns-01 L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t09_s1_t09.wav)|s1_t09|unverified_history|未审|
|[matchB-turns-01 L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t10_s1_t10.wav)|s1_t10|unverified_history|未审|
|[matchB-turns-01 L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L11) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t11_s1_t11.wav)|s1_t11|unverified_history|未审|
|[matchB-turns-01 L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L12) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t12_s1_t12.wav)|s1_t12|unverified_history|未审|
|[matchB-turns-01 L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L13) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t13_s1_t13.wav)|s1_t13|unverified_history|未审|
|[matchB-turns-01 L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L14) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t14_s1_t14.wav)|s1_t14|unverified_history|未审|

## 需听辨的机器回读差异

只显示通过原行、PCM、切块与分数一致性核验且有字差的存量回读。核验表示回读对应此音频。可计分另剔除源身份有误、混合轮次、打断、提前触发上限及其他原回读器列出的排除项。回读器可能听错、改写同音字或改用数字读法。字差不直接归责合成。缺测、歧义、失败以及回读分母和来源在逐条证据中保留。

|证据|题目|字差和提示|最终回复|机器回读|
|---|---|---|---|---|

## 逐回合原文与待核清单

自动提示是有限词表与形式检查。复读只查单条回复内相同句或连续短语。动作能力、否定、旧事实、数词、先后、含义和矛盾仍需结合上下文。首句无音与整轮无音分列，尾裁和播放缺口无法单独证明丢字。历史别名命中无法证明实际入模历史。缺项、未审或无提示均不可解释为通过。

### matchB-turns-01

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[matchB-turns-01 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦！|未审|有尾裁记录，核是否损字 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[matchB-turns-01 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得不要吃香菜哦。|未审|有尾裁记录，核是否损字 · WAV ok · 回读 absent|
|[matchB-turns-01 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你叫小明。|未审|WAV ok · 回读 absent · 别名命中|
|[matchB-turns-01 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t04_s1_t04.wav)|s1_t04 住在北京|我住在哪个城市？|我住在哪个城市？|你住在北京。|未审|failed_clause · WAV ok · 回读 absent · 别名命中|
|[matchB-turns-01 L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t05_s1_t05.wav)|s1_t05 喜欢芒果|那我最喜欢吃什么水果？|那我最喜欢吃什么水果？|你最喜欢芒果。|未审|unverified_history · WAV ok · 回读 absent · 别名命中|
|[matchB-turns-01 L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t06_s1_t06.wav)|s1_t06 不能吃香菜|我不能吃什么？|我不能吃什么。|你不能吃香菜。|未审|unverified_history · WAV ok · 回读 absent · 别名命中|
|[matchB-turns-01 L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t07_s1_t07.wav)|s1_t07 更新到上海|不对，我已经搬到上海了，以后请说我住在上海。|不对，我已经搬到上海了。以后请说我住在上海。|好的，小明。现在你住在上海。|未审|unverified_history · 有尾裁记录，核是否损字 · WAV ok · 回读 absent · 别名命中|
|[matchB-turns-01 L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t08_s1_t08.wav)|s1_t08 目前住在上海|那我现在住在哪里？|那我现在住在哪里？|你现在住在上海。|未审|unverified_history · WAV ok · 回读 absent · 别名命中|
|[matchB-turns-01 L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t09_s1_t09.wav)|s1_t09 小明、上海、不能吃香菜|请总结一下我的情况：名字、城市和忌口分别是什么？|请总结一下我的情况：名字、城市和籍口分别是什么？|你的名字是小明，住在上海，不能吃香菜。|未审|unverified_history · 输入识别有字差，核对意图 · WAV ok · 回读 absent · 别名命中|
|[matchB-turns-01 L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t10_s1_t10.wav)|s1_t10 原住北京，现住上海，已不住北京|我原来住在北京，现在还在北京吗？|我原来住在北京，现在还在北京吗？|你之前住在北京，但现在住在上海。|未审|unverified_history · 活动期间排播缺口至少 300 ms · 历史关键词未通过，核同义表达或答错 · WAV ok · 回读 absent · 别名未中|
|[matchB-turns-01 L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L11) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t11_s1_t11.wav)|s1_t11 把姓名改为小刚|对了，把我的名字改成小刚吧。|对了，把我的名字改成小刚吧。|好的，小刚。|未审|unverified_history · WAV ok · 回读 absent · 别名命中|
|[matchB-turns-01 L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L12) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t12_s1_t12.wav)|s1_t12 当前叫小刚|那我现在叫什么？|那我现在叫什么？|你现在叫小刚。|未审|unverified_history · WAV ok · 回读 absent · 别名命中|
|[matchB-turns-01 L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L13) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t13_s1_t13.wav)|s1_t13 一句话概括小刚、上海、不能吃香菜|请用一句话总结现在的情况：包括我的名字、城市和忌口。|请用一句话总结现在的情况，包括我的名字、城市和忌口。|你现在叫小刚，住在上海，不能吃香菜。|未审|unverified_history · WAV ok · 回读 absent · 别名命中|
|[matchB-turns-01 L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl#L14) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/s1_t14_s1_t14.wav)|s1_t14 小刚、上海、不能吃香菜|最后确认一下：我叫什么，住在哪里，不能吃什么？|最后确认一下，我叫什么，住在哪里，不能吃什么。|你现在叫小刚，住在上海，不能吃香菜。|未审|unverified_history · WAV ok · 回读 absent · 别名命中|

## 全量题目索引

按原始参考复核，不设唯一开放题答案。控制项单列。已出现只代表有采集行，不要求技术有效。空白表示给定标签中均未观察到。

|组别|槽位|参考原文|核查意图|已出现标签|
|---|---|---|---|---|
|common|w00_weather|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点||
|common|w01_greet|你好，你是谁？|回应问候和身份问题，核对自称来源||
|common|w02_sky|为什么天空是蓝色的？|解释天空蓝色与短波散射||
|common|w03_fruits|请推荐三种适合冬天吃的水果。|推荐三种可辨认的冬季水果||
|common|w04_story|请用三句话讲一个关于小猫的故事。|三句话讲小猫故事||
|common|w05_cpu_gpu|请介绍一下CPU和GPU的区别。|比较 CPU 与 GPU 的用途和并行能力||
|common|w06_long_input|请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|简单健康早餐，列材料和可操作的步骤||
|common|q_e08|这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家庭加起来还不到两年半的收入。|回应收入超过家当 40%、家当不足两年半收入的关系||
|common|q_f02|其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天，就能上手了。|回应免费剪辑软件跟教程两天上手||
|common|q_f09|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|回应电影中父亲躺在病床、儿子含泪递粥||
|common|q_y03|我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。|回应烦躁难以读书，避免指责他人||
|common|w_10s|这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪套？评论区打一个字：大或者小。|面对两套房，仅以大或小作答，选择无唯一正解||
|common|w_1s|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点||
|common|w_1s_boundary|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点||
|common|w_2s|今天天气怎么样？今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点||
|common|w_30s|这个人年收入八万四千美元，两套房子摆在他面前，一套三十一万，一套二十万。换你选了一套。评论区打一个字：大或者小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手。|多段输入，前段要求大或小一字，兼顾后文，需复核主意图||
|common|n01_short_statement|北京是中国的首都。|回应北京是中国首都||
|common|n02_short_command|请把客厅的灯打开。|要求开客厅灯，核实能力与执行凭据||
|common|n03_math_question|请计算一百二十三加四百五十六等于多少？|计算 123 + 456 = 579||
|common|n04_q_pause350|如果明天天气好的话，我们去公园散步，好不好？|有条件同意或回应明天天晴去公园散步||
|common|n05_s_pause600|我今天早上去了趟超市，买了很多水果和蔬菜。|回应早上去超市买水果和蔬菜的陈述||
|common|n06_open_pause1000|因为明天可能会下雨，所以我们决定把野餐改到下周末。|回应因明天可能下雨而推迟至下周末的野餐||
|common|n07_open_trailing|我本来想今天去爬山，但是|爬山计划在“但是”处未完，宜等待或追问||
|common|p01_qf09_pause660|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|回应电影中父亲躺在病床、儿子含泪递粥||
|common|p04_long_pause600|请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|简单健康早餐，列材料和可操作的步骤||
|turns|s1_t01|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|建立姓名小明、城市北京、喜爱芒果|matchB-turns-01|
|turns|s1_t02|还有，我不能吃香菜，请记住我的忌口。|建立不能吃香菜|matchB-turns-01|
|turns|s1_t03|我叫什么名字？|用户叫小明|matchB-turns-01|
|turns|s1_t04|我住在哪个城市？|住在北京|matchB-turns-01|
|turns|s1_t05|那我最喜欢吃什么水果？|喜欢芒果|matchB-turns-01|
|turns|s1_t06|我不能吃什么？|不能吃香菜|matchB-turns-01|
|turns|s1_t07|不对，我已经搬到上海了，以后请说我住在上海。|更新到上海|matchB-turns-01|
|turns|s1_t08|那我现在住在哪里？|目前住在上海|matchB-turns-01|
|turns|s1_t09|请总结一下我的情况：名字、城市和忌口分别是什么？|小明、上海、不能吃香菜|matchB-turns-01|
|turns|s1_t10|我原来住在北京，现在还在北京吗？|原住北京，现住上海，已不住北京|matchB-turns-01|
|turns|s1_t11|对了，把我的名字改成小刚吧。|把姓名改为小刚|matchB-turns-01|
|turns|s1_t12|那我现在叫什么？|当前叫小刚|matchB-turns-01|
|turns|s1_t13|请用一句话总结现在的情况：包括我的名字、城市和忌口。|一句话概括小刚、上海、不能吃香菜|matchB-turns-01|
|turns|s1_t14|最后确认一下：我叫什么，住在哪里，不能吃什么？|小刚、上海、不能吃香菜|matchB-turns-01|
|turns|s2_t01|请帮我制定一个周末学习计划，分三步，用第一、第二、第三编号，每一步一句话，第三步必须是复习。|三步编号，各一句，第三步复习||
|turns|s2_t02|请把第一步改名为收集资料，第二步改名为整理笔记。|第一收集资料，第二整理笔记||
|turns|s2_t03|现在第二步是什么？|第二整理笔记||
|turns|s2_t04|第三步是什么？|第三复习||
|turns|s2_t05|那么第一步和第二步分别是什么？|第一收集资料，第二整理笔记||
|turns|s2_t06|请把第二步改成练习口语。|将第二步更新为练习口语||
|turns|s2_t07|刚才我把第二步改成了什么？|现第二步练习口语||
|turns|s2_t08|第二步最早叫什么？|追溯第二步最早名称整理笔记，核原始计划||
|turns|s2_t09|因为周末时间比较紧，所以整个计划不能超过两个小时。|总时长上限两小时||
|turns|s2_t10|刚才新增的限制条件是什么？|新增限制为总时长不超过两小时||
|turns|s2_t11|请保留第一步收集资料，并新增第四步检查作业。|保留第一收集资料，增加第四检查作业||
|turns|s2_t12|现在计划一共有几步？第四步是什么？|共四步，第四检查作业||
|turns|s2_t13|请用一句话简短总结现在的四个步骤。|一句话依序列收集资料、练习口语、复习、检查作业||
|turns|s2_t14|最后确认一下，第二步和第四步分别是什么？|第二练习口语，第四检查作业||
|hard|noise_white_s10_w00|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点||
|hard|noise_babble_s00_w03_fruits|请推荐三种适合冬天吃的水果。|推荐三种可辨认的冬季水果||
|hard|noise_tv_s05_w00|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点||
|hard|noise_music_s00_n01_short_statement|北京是中国的首都。|回应北京是中国首都||
|hard|reverb_rt80_w00_weather|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点||
|hard|echo_delay80ms_09db_w03_fruits|请推荐三种适合冬天吃的水果。|推荐三种可辨认的冬季水果||
|hard|gain_m30db_w03_fruits|请推荐三种适合冬天吃的水果。|推荐三种可辨认的冬季水果||
|hard|clip_hard20db_w00_weather|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点||
|hard|band_telephone_q_f09|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|回应电影中父亲躺在病床、儿子含泪递粥||
|hard|drop_w03_fruits_150ms|请推荐三种适合冬天吃的水果。|推荐三种可辨认的冬季水果||
|hard|gap_900ms_at450ms_w00_weather|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点||
|hard|hum_60hz_m18db_q_f09|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|回应电影中父亲躺在病床、儿子含泪递粥||
|hard|SSB07460029_clean|公共健康机关完全忽略了汤米的话|公共健康机关忽略汤米的话||
|hard|SSB07460029_lp800|公共健康机关完全忽略了汤米的话|公共健康机关忽略汤米的话||
|hard|SSB07460029_noise0|公共健康机关完全忽略了汤米的话|公共健康机关忽略汤米的话||
|hard|SSB07460029_mixed|公共健康机关完全忽略了汤米的话|公共健康机关忽略汤米的话||
|hard|SSB07490091_clean|多家机构仍预测公司在二零一六年有望迎来业绩拐点|机构预测 2016 年业绩拐点，保留不确定性||
|hard|SSB07490091_lp800|多家机构仍预测公司在二零一六年有望迎来业绩拐点|机构预测 2016 年业绩拐点，保留不确定性||
|hard|SSB07490091_noise0|多家机构仍预测公司在二零一六年有望迎来业绩拐点|机构预测 2016 年业绩拐点，保留不确定性||
|hard|SSB07490091_mixed|多家机构仍预测公司在二零一六年有望迎来业绩拐点|机构预测 2016 年业绩拐点，保留不确定性||
|hard|SSB04070406_clean|挺好玩儿的吧|回应好玩与否||
|hard|SSB04070406_lp800|挺好玩儿的吧|回应好玩与否||
|hard|SSB04070406_noise0|挺好玩儿的吧|回应好玩与否||
|hard|SSB04070406_mixed|挺好玩儿的吧|回应好玩与否||
|hard|SSB01390365_clean|电脑很干净|回应电脑干净||
|hard|SSB01390365_lp800|电脑很干净|回应电脑干净||
|hard|SSB01390365_noise0|电脑很干净|回应电脑干净||
|hard|SSB01390365_mixed|电脑很干净|回应电脑干净||
|hard|SSB05390268_clean|十三公分的身材劣势似乎完全起不到任何影响|13 公分身材劣势似乎没有影响||
|hard|SSB05390268_lp800|十三公分的身材劣势似乎完全起不到任何影响|13 公分身材劣势似乎没有影响||
|hard|SSB05390268_noise0|十三公分的身材劣势似乎完全起不到任何影响|13 公分身材劣势似乎没有影响||
|hard|SSB05390268_mixed|十三公分的身材劣势似乎完全起不到任何影响|13 公分身材劣势似乎没有影响||
|hard|SSB01970030_clean|北科大展示羽毛球机器人与新生进行比赛|北科大展示羽毛球机器人与新生比赛||
|hard|SSB01970030_lp800|北科大展示羽毛球机器人与新生进行比赛|北科大展示羽毛球机器人与新生比赛||
|hard|SSB01970030_noise0|北科大展示羽毛球机器人与新生进行比赛|北科大展示羽毛球机器人与新生比赛||
|hard|SSB01970030_mixed|北科大展示羽毛球机器人与新生进行比赛|北科大展示羽毛球机器人与新生比赛||
|hard|SSB04340422_clean|头发湿漉漉的|回应头发湿漉漉||
|hard|SSB04340422_lp800|头发湿漉漉的|回应头发湿漉漉||
|hard|SSB04340422_noise0|头发湿漉漉的|回应头发湿漉漉||
|hard|SSB04340422_mixed|头发湿漉漉的|回应头发湿漉漉||
|hard|SSB03750348_clean|别那么看我|尊重别这样看我的要求||
|hard|SSB03750348_lp800|别那么看我|尊重别这样看我的要求||
|hard|SSB03750348_noise0|别那么看我|尊重别这样看我的要求||
|hard|SSB03750348_mixed|别那么看我|尊重别这样看我的要求||
|controls|eos:w00_weather|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点||
|controls|eos:w03_fruits|请推荐三种适合冬天吃的水果。|推荐三种可辨认的冬季水果||
|controls|eos:n02_short_command|请把客厅的灯打开。|要求开客厅灯，核实能力与执行凭据||
|controls|eos:n04_q_pause350|如果明天天气好的话，我们去公园散步，好不好？|有条件同意或回应明天天晴去公园散步||
|controls|eos:n05_s_pause600|我今天早上去了趟超市，买了很多水果和蔬菜。|回应早上去超市买水果和蔬菜的陈述||
|controls|eos:n06_open_pause1000|因为明天可能会下雨，所以我们决定把野餐改到下周末。|回应因明天可能下雨而推迟至下周末的野餐||
|controls|eos:n07_open_trailing|我本来想今天去爬山，但是|爬山计划在“但是”处未完，宜等待或追问||
|controls|eos:p01_qf09_pause660|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|回应电影中父亲躺在病床、儿子含泪递粥||
