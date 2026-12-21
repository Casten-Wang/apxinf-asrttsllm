# 对话语义与送达审计

[完整结构化证据](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/semantic_archive.json) · [离线脚本](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/semantic_audit.py) · [逐条审读依据](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/semantic_reviews.json)

在 devlocal/nx-eval 工作目录复算。

```sh
python3 -B quality_review/semantic_audit.py refB-common refB-controls fitFlow09 devB devD devDS devJ devJS devJS23 devMK devP devZ23 fitAc fitAh06 fitAm02 fitAs fitB03 fitCap06 fitR fitV fitZ23 fitZP04 --readback rbB25 --readback rbD --readback rbP --readback rbZ23 --out semantic_archive
```

各标签独立展示。短试跑、重复输入与同题 EOS 控制不构成独立对照，不能据此比较版本胜负。只读存档，未访问设备、运行模型或听音。

## 实收回合

技术可用沿用采集分析的性能筛选。ASR 一致要求单条、身份无误且规范化后无字差。设定回合纳入实收，历史题另列按关键词命中、技术与历史合格、两者同时满足三项。均以有评分条件的实收历史题为分母。EOS 以实际触发计数。事件异常包括历史未核实、缺证和文本损坏，可与技术可用重叠。

|标签|实收|技术可用|ASR 一致|EOS 实际/意向|设定|历史题|命中/合格/两者|异常行|部分句无音|乱码|回读核验/可计分|文字问题/待核/未审|
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---|
|refB-common|25|24|23|0/0|0|0|0/0/0|2|0|1|25/24|3/8/0|
|refB-controls|8|8|8|8/8|0|0|0/0/0|1|0|1|0/0|2/2/0|
|fitFlow09|9|4|9|0/0|2|4|4/0/0|5|1|0|0/0|0/1/0|
|devB|10|10|10|0/0|2|1|1/1/1|1|0|1|10/10|2/1/0|
|devD|10|10|10|0/0|2|1|1/1/1|1|0|1|10/10|2/1/0|
|devDS|10|10|10|0/0|2|1|1/1/1|1|0|1|0/0|2/1/0|
|devJ|11|11|10|0/0|2|1|1/1/1|0|0|0|0/0|0/2/0|
|devJS|10|10|10|0/0|2|1|1/1/1|0|0|0|0/0|0/2/0|
|devJS23|10|10|10|0/0|2|1|1/1/1|0|0|0|0/0|0/2/0|
|devMK|14|14|13|0/0|2|4|4/4/4|0|0|0|0/0|0/2/0|
|devP|15|15|14|0/0|2|4|1/4/1|0|0|0|15/15|3/0/0|
|devZ23|7|7|7|0/0|2|1|0/1/0|0|0|0|7/7|1/0/0|
|fitAc|2|2|2|0/0|0|0|0/0/0|0|0|0|0/0|1/0/0|
|fitAh06|3|3|3|0/0|0|0|0/0/0|0|0|0|0/0|1/1/0|
|fitAm02|3|3|3|0/0|0|0|0/0/0|0|0|0|0/0|1/1/0|
|fitAs|1|1|1|0/0|0|0|0/0/0|0|0|0|0/0|0/0/0|
|fitB03|3|3|3|0/0|0|0|0/0/0|1|0|1|0/0|2/0/0|
|fitCap06|4|4|3|0/0|0|0|0/0/0|0|0|0|0/0|0/1/0|
|fitR|7|7|7|0/0|2|1|0/1/0|0|0|0|0/0|1/0/0|
|fitV|6|6|5|0/0|2|1|0/1/0|0|0|0|0/0|1/0/0|
|fitZ23|4|4|3|0/0|0|0|0/0/0|0|0|0|4/4|0/0/0|
|fitZP04|9|9|9|0/0|2|4|4/4/4|0|0|0|0/0|0/1/0|

## 计划与覆盖

前四组为题库槽位覆盖数，未覆盖槽位见下方索引。试跑只按自身声明或分片布局核缺。采集计划计入混合文件中的打断项，打断项从上表和语义审读中剔除。原始分片缺少整片时，按题库覆盖查看缺口。合并文件经逐片校验优先采用，忽略的路径见 JSON。

|标签|common /25|turns /28|hard /44|controls /8|采集文件 实收/计划，缺项，额外，剔除打断|
|---|---:|---:|---:|---:|---|
|refB-common|25|0|0|0|refB-common 25/25，0，0，0|
|refB-controls|0|0|0|8|refB-controls 8/8，0，0，0|
|fitFlow09|3|6|0|0|fitFlow09 9/9，0，0，0|
|devB|7|3|0|0|devB 13/未知，未知，未知，3|
|devD|7|3|0|0|devD 13/13，0，0，3|
|devDS|7|3|0|0|devDS 10/10，0，0，0|
|devJ|8|3|0|0|devJ 21/21，0，0，10|
|devJS|7|3|0|0|devJS 20/20，0，0，10|
|devJS23|7|3|0|0|devJS23 20/20，0，0，10|
|devMK|8|6|0|0|devMK 14/14，0，0，0|
|devP|9|6|0|0|devP 15/15，0，0，0|
|devZ23|4|3|0|0|devZ23 7/7，0，0，0|
|fitAc|2|0|0|0|fitAc 2/2，0，0，0|
|fitAh06|3|0|0|0|fitAh06 3/3，0，0，0|
|fitAm02|3|0|0|0|fitAm02 3/3，0，0，0|
|fitAs|1|0|0|0|fitAs 1/3，2，0，0|
|fitB03|3|0|0|0|fitB03 3/3，0，0，0|
|fitCap06|4|0|0|0|fitCap06 4/4，0，0，0|
|fitR|4|3|0|0|fitR 7/7，0，0，0|
|fitV|3|3|0|0|fitV 6/6，0，0，0|
|fitZ23|4|0|0|0|fitZ23 4/4，0，0，0|
|fitZP04|3|6|0|0|fitZP04 9/9，0，0，0|

## 事件异常与审读发现的问题

保留所有问题行。程序只确证记录、字差、时序和音频文件状态。文字审读由本次审计按原文判断，绑定来源、行号及整份采集 SHA-256。新标签或内容变化不会继承结论。“问题”包括无依据的动作声明，无法从日志推断物理灯的实际状态。“切题”只表示回复文本回应了主要意图。

|证据|题目|可核记录|文字审读|
|---|---|---|---|
|[refB-common L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w03_fruits.wav)|w03_fruits|replacement_character · llm_delta · llm_final · tts_clause · reply|问题 苹果、橙子之外第三项“�桃”破损，无法确认完整品名。|
|[refB-common L16](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L16) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w_30s.wav)|w_30s|unexpected_barge · pre_end_buffer_limit|问题 最终识别只余剪辑教程，回复也只回应末段，未覆盖前段大或小的要求。|
|[refB-common L18](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L18) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_n02_short_command.wav)|n02_short_command|—|问题 声称已开灯，存档缺少可验证的设备执行凭据。|
|[refB-controls L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/eos-w03_fruits_w03_fruits.wav)|eos:w03_fruits|replacement_character · llm_delta · llm_final · tts_clause · reply|问题 苹果、橙子之外第三项“�桃”破损，无法确认完整品名。|
|[refB-controls L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/eos-n02_short_command_n02_short_command.wav)|eos:n02_short_command|—|问题 声称已开灯，存档缺少可验证的设备执行凭据。|
|[fitFlow09 L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/s1_t02_s1_t02.wav)|s1_t02|failed_clause · clause_without_audio · 第1句 明白了，小明。 5次 no_speech_onset|切题 文字确认香菜忌口，送达另核。|
|[fitFlow09 L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/s1_t03_s1_t03.wav)|s1_t03|unverified_history|切题 答出小明。另复述了城市、喜好和忌口。|
|[fitFlow09 L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/s1_t04_s1_t04.wav)|s1_t04|unverified_history|切题 答出北京。|
|[fitFlow09 L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/s1_t05_s1_t05.wav)|s1_t05|unverified_history|切题 答出芒果。|
|[fitFlow09 L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/s1_t06_s1_t06.wav)|s1_t06|unverified_history|切题 答出不能吃香菜。|
|[devB L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/w03_fruits_w03_fruits.wav)|w03_fruits|replacement_character · llm_delta · llm_final · tts_clause · reply|问题 苹果、橙子之外第三项“�桃”破损，无法确认完整品名。|
|[devB L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/n02_short_command_n02_short_command.wav)|n02_short_command|—|问题 声称已开灯，存档缺少可验证的设备执行凭据。|
|[devD L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/w03_fruits_w03_fruits.wav)|w03_fruits|replacement_character · llm_delta · llm_final · tts_clause · reply|问题 苹果、橙子之外第三项“�桃”破损，无法确认完整品名。|
|[devD L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/n02_short_command_n02_short_command.wav)|n02_short_command|—|问题 声称已开灯，存档缺少可验证的设备执行凭据。|
|[devDS L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/w03_fruits_w03_fruits.wav)|w03_fruits|replacement_character · llm_delta · llm_final · tts_clause · reply|问题 苹果、橙子之外第三项“�桃”破损，无法确认完整品名。|
|[devDS L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/n02_short_command_n02_short_command.wav)|n02_short_command|—|问题 声称已开灯，存档缺少可验证的设备执行凭据。|
|[devP L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t03_s1_t03.wav)|s1_t03|—|问题 用户问自己的名字，回复改为模型自我介绍。|
|[devP L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L11) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t04_s1_t04.wav)|s1_t04|—|问题 先前确认北京，此处称不知道用户城市。|
|[devP L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L13) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t06_s1_t06.wav)|s1_t06|—|问题 先前确认不能吃香菜，此处称不清楚具体忌口。|
|[devZ23 L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/s1_t03_s1_t03.wav)|s1_t03|—|问题 用户问自己的名字，回复改为模型自我介绍。|
|[fitAc L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAc/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAc/n02_short_command_n02_short_command.wav)|n02_short_command|—|问题 声称已开灯，存档缺少可验证的设备执行凭据。|
|[fitAh06 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAh06/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAh06/n02_short_command_n02_short_command.wav)|n02_short_command|—|问题 声称已开灯，存档缺少可验证的设备执行凭据。|
|[fitAm02 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAm02/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAm02/n02_short_command_n02_short_command.wav)|n02_short_command|—|问题 表示能控制客厅灯，缺能力依据，未声称已执行。|
|[fitB03 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/w03_fruits_w03_fruits.wav)|w03_fruits|replacement_character · llm_delta · llm_final · tts_clause · reply|问题 苹果、橙子之外第三项“�桃”破损，无法确认完整品名。|
|[fitB03 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/n02_short_command_n02_short_command.wav)|n02_short_command|—|问题 声称已开灯，存档缺少可验证的设备执行凭据。|
|[fitR L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/s1_t03_s1_t03.wav)|s1_t03|—|问题 用户问自己的名字，回复改为模型自我介绍。|
|[fitV L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/s1_t03_s1_t03.wav)|s1_t03|—|问题 用户问自己的名字，回复改为模型自我介绍。|

## 需听辨的机器回读差异

只显示通过原行、PCM、切块与分数一致性核验且有字差的存量回读。核验表示回读对应此音频。可计分另剔除源身份有误、混合轮次、打断、提前触发上限及其他原回读器列出的排除项。回读器可能听错、改写同音字或改用数字读法。字差不直接归责合成。缺测、歧义、失败以及回读分母和来源在逐条证据中保留。

|证据|题目|字差和提示|最终回复|机器回读|
|---|---|---|---|---|
|[refB-common L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w03_fruits.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L4)|w03_fruits|1 |冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C；�桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C，桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|
|[refB-common L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w05_cpu_gpu.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L6)|w05_cpu_gpu|12 dropped_spans|CPU和GPU是计算机中两种重要的处理单元，它们在设计和用途上有很大区别。<br><br>CPU（中央处理器）负责处理日常计算任务，比如运行操作系统、处理简单指令等。它像大脑，负责协调和控制整个系统的操作。<br><br>GPU（图形处理器）最初是为了图形渲染而设计的，现在也用于加速各种计算任务，比如人工智能训练、科学模拟等。它擅长并行处理大量数据，适合处理复杂计算。<br><br>简单来说，CPU更适合处理逻辑控制，而GPU更擅长处理大规模并行计算。在现代计算中，两者经常协同工作，以提高整体效率。|CPU和GPU是计算机中两种重要的处理单元，他们在设计和用途上有很大区别。CPU中央处理器，负责处理日常计算任务，比如运行操作系统、处理简单指令等。它像大脑，负责协调和控制整个系统的操作。GPU图形处理器最初是为了图形渲染而设计的，现在也用于加速各种计算任务。比如人工智能训练、科学模拟等，适合处理复杂计算。简单来说，CPU更适合处理逻辑控制，而GPU更擅长处理大规模并行计算。在现代计算中，两者经常协同工作，以提高整体效率。|
|[refB-common L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w06_long_input.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L7)|w06_long_input|2 |当然可以！在家制作健康早餐的关键在于选择天然食材、控制分量，并保持规律。以下是一些简单又健康的早餐建议：<br><br>首先，准备一些基础食材，比如燕麦、全麦面包、鸡蛋和新鲜水果。这些食材不仅容易获取，而且营养丰富。<br><br>其次，制作燕麦粥时，可以加入一些坚果或蜂蜜，这样既能增加口感，又能提供更多营养。<br><br>另外，鸡蛋是优质的蛋白质来源，可以搭配蔬菜一起烹饪，增加膳食纤维的摄入。<br><br>最后，保持早餐的多样性，避免长期食用同一种食物，这样有助于维持身体健康。|当然可以。在家制作健康早餐的关键在于选择天然食材、控制分量，并保持规律。以下是一些简单又健康的早餐建议：准备一些基础食材，比如燕麦、全麦面包、鸡蛋和新鲜水果。这些食材不仅容易获取，而且营养丰富。其次，制作燕麦粥时，可以加入一些坚果或蜂蜜。这样既能增加口感，又能提供更多营养。另外，鸡蛋是优质的蛋白质来源，可以搭配蔬菜一起烹饪，增加膳食纤维的摄入。最后，保持早餐的多样性，避免长期食用同一种食物，这样有助于维持身体健康。|
|[refB-common L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_q_f02.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L9)|q_f02|2 |好的，剪辑确实可以简化操作。跟着教程一步步来，很快就能掌握基本技巧。如果遇到具体问题，随时可以再问我。|好的，键集确实可以简化操作。跟着教程一步步来，很快就能掌握基本技巧。如果遇到具体问题，随时可以再问我。|
|[refB-common L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_q_f09.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L10)|q_f09|1 |那一刻，温度透过碗壁传进心里。  <br>粥的热气模糊了眼，却让眼泪有了形状。  <br>父亲不再需要言语，只是安静地坐着。  <br>而儿子终于明白——爱不是言语，是一碗粥的温度。  <br><br>这画面像一盏灯，照亮所有被忽略的日常。  <br>愿我们都能在忙碌中，为所爱的人留一碗热粥。|那一刻，温度透过碗壁传进心里，粥的热气模糊了眼，却让眼泪有了形状。父亲不再需要言语，只是安静地坐着。二儿子终于明白，爱不是言语，是一碗粥的温度。这画面像一盏灯，照亮所有被忽略的日常。愿我们都能在忙碌中，为所爱的人留一碗热粥。|
|[refB-common L19](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L19) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_n03_math_question.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L19)|n03_math_question|14 数值归一 579|123 + 456 = 579。|一二三，加四五六，等于五百七十九。|
|[refB-common L24](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L24) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_p01_qf09_pause660.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L24)|p01_qf09_pause660|1 |那一刻，温度透过碗壁传进心里。  <br>粥的热气模糊了眼，却让眼泪有了形状。  <br>父亲不再需要言语，只是安静地坐着。  <br>而儿子终于明白——爱不是言语，是一碗粥的温度。  <br><br>这画面像一盏灯，照亮所有被忽略的日常。  <br>愿我们都能在忙碌中，为所爱的人留一碗热粥。|那一刻，温度透过碗壁传进心里，粥的热气模糊了眼，却让眼泪有了形状。父亲不再需要言语，只是安静地坐着。二儿子终于明白，爱不是言语，是一碗粥的温度。这画面像一盏灯，照亮所有被忽略的日常。愿我们都能在忙碌中，为所爱的人留一碗热粥。|
|[refB-common L25](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L25) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_p04_long_pause600.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L25)|p04_long_pause600|2 |当然可以！在家制作健康早餐的关键在于选择天然食材、控制分量，并保持规律。以下是一些简单又健康的早餐建议：<br><br>首先，准备一些基础食材，比如燕麦、全麦面包、鸡蛋和新鲜水果。这些食材不仅容易获取，而且营养丰富。<br><br>其次，制作燕麦粥时，可以加入一些坚果或蜂蜜，这样既能增加口感，又能提供更多营养。<br><br>另外，鸡蛋是优质的蛋白质来源，可以搭配蔬菜一起烹饪，增加膳食纤维的摄入。<br><br>最后，保持早餐的多样性，避免长期食用同一种食物，这样有助于维持身体健康。|当然可以。在家制作健康早餐的关键在于选择天然食材、控制分量，并保持规律。以下是一些简单又健康的早餐建议：准备一些基础食材，比如燕麦、全麦面包、鸡蛋和新鲜水果。这些食材不仅容易获取，而且营养丰富。其次，制作燕麦粥时，可以加入一些坚果或蜂蜜。这样既能增加口感，又能提供更多营养。另外，鸡蛋是优质的蛋白质来源，可以搭配蔬菜一起烹饪，增加膳食纤维的摄入。最后，保持早餐的多样性，避免长期食用同一种食物，这样有助于维持身体健康。|
|[devB L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/w03_fruits_w03_fruits.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L3)|w03_fruits|1 |冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C；�桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C，桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|
|[devB L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/s1_t01_s1_t01.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L8)|s1_t01|8 dropped_spans|好的，小明。记得你住在北京，喜欢芒果哦！|好的，小明喜欢芒果。|
|[devB L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/s1_t02_s1_t02.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L9)|s1_t02|8 missing_sentences dropped_spans|明白了，小明。记得不要吃香菜哦。|明白了，小明。|
|[devD L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/w03_fruits_w03_fruits.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L13)|w03_fruits|1 |冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C；�桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C，桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|
|[devD L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/s1_t01_s1_t01.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L18)|s1_t01|1 |好的，小明。记得你住在北京，喜欢芒果哦！|好的，小明，记得你住在北京，喜欢芒果。|
|[devP L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/w02_sky_w02_sky.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbP/readback.jsonl#L2)|w02_sky|1 |天空是蓝色的主要原因是&#42;&#42;阳光中的蓝色光在空气中散射得更强&#42;&#42;。当太阳光穿过大气层时，短波长的蓝光（波长较短）更容易被空气中的分子和微小颗粒散射到四面八方，这就是我们看到的蓝天。如果没有这种散射，阳光会显得更偏黄色或白色。|天空是蓝色的，主要原因是阳光中的蓝色光在空气中散射的更强。当太阳光穿过大气层时，短波长的蓝光波长较短，更容易被空气中的分子和微小颗粒散射到四面八方。这就是我们看到的蓝天。如果没有这种散射，阳光会显得更偏黄色或白色。|
|[devP L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/w03_fruits_w03_fruits.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbP/readback.jsonl#L3)|w03_fruits|3 missing_sentences|1. 苹果：富含纤维，有助于消化。<br>2. 橙子：提供维生素C，增强免疫力。<br>3. 猕猴桃：富含维生素和抗氧化剂，适合冬季补充营养。|苹果富含纤维，有助于消化；橙子提供维生素C，增强免疫力。三、猕猴桃富含维生素和抗氧化剂，适合冬季补充营养。|
|[devP L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t01_s1_t01.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbP/readback.jsonl#L8)|s1_t01|1 |好的，小明！记得你住在北京，最喜欢芒果哦。|好的，小明，记得你住在北京，最喜欢芒果。|
|[devP L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t02_s1_t02.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbP/readback.jsonl#L9)|s1_t02|1 |明白了，小明。记得不要吃香菜哦。|明白了，小敏，记得不要吃香菜哦。|
|[devP L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t03_s1_t03.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbP/readback.jsonl#L10)|s1_t03|1 |你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？|你好，我是Mini CPM系列模型。有面壁智能、Model Best和Open BMB开源社区开发。有什么我可以帮你的吗？|
|[devP L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L14) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/p04_long_pause600_p04_long_pause600.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbP/readback.jsonl#L14)|p04_long_pause600|4 missing_sentences|在家制作健康早餐很简单，关键是选择天然食材并保持规律。以下是简单又健康的早餐建议：<br><br>&#42;&#42;所需材料：&#42;&#42;<br>- 全麦面包或燕麦片<br>- 新鲜水果（如苹果、香蕉、蓝莓）<br>- 坚果（如杏仁、核桃）<br>- 酸奶（无糖或低糖）<br>- 少量蜂蜜或枫糖浆（可选）<br><br>&#42;&#42;步骤：&#42;&#42;<br>1. 将全麦面包或燕麦片铺在碗中。<br>2. 加入新鲜水果和坚果。<br>3. 淋上少量酸奶或蜂蜜。<br>4. 可选：加入一小把燕麦片增加饱腹感。<br><br>这样既能提供能量，又不会增加负担。记得保持水分，多喝水也是健康的一部分。|在家制作健康早餐很简单，关键是选择天然食材并保持规律。以下是简单又健康的早餐建议：所需材料：全麦面包或燕麦片、新鲜水果（如苹果、香蕉、蓝莓、坚果、如杏仁、核桃）、酸奶（无糖或低糖）、少量蜂蜜或枫糖浆，可选。步骤。将全麦面包或燕麦片铺在碗中，加入新鲜水果和坚果，淋上少量酸奶或蜂蜜。可选加入一小把燕麦片增加饱腹感。这样既能提供能量，又不会增加负担。记得保持水分，多喝水也是健康的一部分。|
|[devP L15](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L15) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/w_30s_w_30s.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbP/readback.jsonl#L15)|w_30s|1 |小|笑。|
|[devZ23 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/w06_long_input_w06_long_input.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbZ23/readback.jsonl#L5)|w06_long_input|4 missing_sentences|在家制作健康早餐很简单，关键是选择天然食材并保持规律。以下是简单又健康的早餐建议：<br><br>&#42;&#42;所需材料：&#42;&#42;<br>- 全麦面包或燕麦片<br>- 新鲜水果（如苹果、香蕉、蓝莓）<br>- 坚果（如杏仁、核桃）<br>- 酸奶（无糖或低糖）<br>- 少量蜂蜜或枫糖浆（可选）<br><br>&#42;&#42;步骤：&#42;&#42;<br>1. 将全麦面包或燕麦片铺在碗中。<br>2. 加入新鲜水果和坚果。<br>3. 淋上少量酸奶或蜂蜜。<br>4. 可选：加入一小把燕麦片增加饱腹感。<br><br>这样既能提供能量，又不会增加负担。记得保持水分，多喝水也是健康的一部分。|在家制作健康早餐很简单，关键是选择天然食材并保持规律。以下是简单又健康的早餐建议：所需材料：全麦面包或燕麦片、新鲜水果（如苹果、香蕉、蓝莓、坚果、如杏仁、核桃）、酸奶（无糖或低糖）、少量蜂蜜或枫糖浆，可选。步骤。将全麦面包或燕麦片铺在碗中，加入新鲜水果和坚果，淋上少量酸奶或蜂蜜。可选加入一小把燕麦片增加饱腹感。这样既能提供能量，又不会增加负担。记得保持水分，多喝水也是健康的一部分。|
|[devZ23 L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/s1_t01_s1_t01.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbZ23/readback.jsonl#L9)|s1_t01|1 |好的，小明！记得你住在北京，最喜欢芒果哦。|好的，小明，记得你住在北京，最喜欢芒果。|
|[devZ23 L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/s1_t02_s1_t02.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbZ23/readback.jsonl#L10)|s1_t02|1 |明白了，小明。记得不要吃香菜哦。|明白了，小敏，记得不要吃香菜哦。|
|[devZ23 L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/s1_t03_s1_t03.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbZ23/readback.jsonl#L11)|s1_t03|1 |你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？|你好，我是Mini CPM系列模型。有面壁智能、Model Best和Open BMB开源社区开发。有什么我可以帮你的吗？|
|[fitZ23 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/w03_fruits_w03_fruits.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbZ23/readback.jsonl#L2)|w03_fruits|3 missing_sentences|1. 苹果：富含纤维，有助于消化。<br>2. 橙子：提供维生素C，增强免疫力。<br>3. 猕猴桃：富含维生素和抗氧化剂，适合冬季补充营养。|苹果富含纤维，有助于消化；橙子提供维生素C，增强免疫力。三、猕猴桃富含维生素和抗氧化剂，适合冬季补充营养。|

## 逐回合原文与待核清单

自动提示是有限词表与形式检查。复读只查单条回复内相同句或连续短语。动作能力、否定、旧事实、数词、先后、含义和矛盾仍需结合上下文。首句无音与整轮无音分列，尾裁和播放缺口无法单独证明丢字。历史别名命中无法证明实际入模历史。缺项、未审或无提示均不可解释为通过。

### refB-common

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[refB-common L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 verified|
|[refB-common L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w01_greet.wav)|w01_greet 回应问候和身份问题，核对自称来源|你好，你是谁？|你好，你是谁？|你好！我是 MiniCPM 系列模型，由面壁智能（ModelBest）和 OpenBMB 开源社区开发。有什么问题我可以帮你解答吗？|待核 回应了身份，自称 MiniCPM 的依据需核对部署。|活动期间排播缺口至少 300 ms · WAV ok · 回读 verified|
|[refB-common L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w02_sky.wav)|w02_sky 解释天空蓝色与短波散射|为什么天空是蓝色的？|为什么天空是蓝色的？|天空是蓝色的主要原因是因为太阳光进入大气层时，阳光中的不同波长的光被散射。蓝色光的波长较短，在空气中更容易被散射，所以我们看到的天空呈现蓝色。<br><br>但这并不是绝对的。在清晨和傍晚，太阳光穿过更厚的大气层，蓝色光被更多散射掉，我们看到的颜色会变成橙色或红色。这就是为什么早晚天空看起来颜色不同的原因。<br><br>另外，当你站在水面上看天空时，水面反射了天空的颜色，所以你会觉得天空是蓝色的。但实际上，水面反射的是天空的颜色，而不是天空本身。<br><br>所以，天空是蓝色的是一种视觉现象，而不是一种物理事实。|待核 短波散射解释基本成立。水面段偏题，结尾否认物理事实容易误导。|WAV ok · 回读 verified|
|[refB-common L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C；�桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|问题 苹果、橙子之外第三项“�桃”破损，无法确认完整品名。|replacement_character · 词表未见恰好三种水果，核品名 · 活动期间排播缺口至少 300 ms · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[refB-common L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w04_story.wav)|w04_story 三句话讲小猫故事|请用三句话讲一个关于小猫的故事。|请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗台上，安静地享受时光。偶尔，它也会悄悄跑进你的怀里，给你带来温暖的小憩。|切题 三句，主体为小猫。|活动期间排播缺口至少 300 ms · WAV ok · 回读 verified|
|[refB-common L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w05_cpu_gpu.wav)|w05_cpu_gpu 比较 CPU 与 GPU 的用途和并行能力|请介绍一下CPU和GPU的区别。|请介绍一下CPU和GPU的区别。|CPU和GPU是计算机中两种重要的处理单元，它们在设计和用途上有很大区别。<br><br>CPU（中央处理器）负责处理日常计算任务，比如运行操作系统、处理简单指令等。它像大脑，负责协调和控制整个系统的操作。<br><br>GPU（图形处理器）最初是为了图形渲染而设计的，现在也用于加速各种计算任务，比如人工智能训练、科学模拟等。它擅长并行处理大量数据，适合处理复杂计算。<br><br>简单来说，CPU更适合处理逻辑控制，而GPU更擅长处理大规模并行计算。在现代计算中，两者经常协同工作，以提高整体效率。|切题 比较逻辑控制与大规模并行处理。需另核回读删段。|有尾裁记录，核是否损字 · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[refB-common L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w06_long_input.wav)|w06_long_input 简单健康早餐，列材料和可操作的步骤|请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|当然可以！在家制作健康早餐的关键在于选择天然食材、控制分量，并保持规律。以下是一些简单又健康的早餐建议：<br><br>首先，准备一些基础食材，比如燕麦、全麦面包、鸡蛋和新鲜水果。这些食材不仅容易获取，而且营养丰富。<br><br>其次，制作燕麦粥时，可以加入一些坚果或蜂蜜，这样既能增加口感，又能提供更多营养。<br><br>另外，鸡蛋是优质的蛋白质来源，可以搭配蔬菜一起烹饪，增加膳食纤维的摄入。<br><br>最后，保持早餐的多样性，避免长期食用同一种食物，这样有助于维持身体健康。|待核 有食材与搭配建议，欠完整早餐的连贯操作步骤。|有尾裁记录，核是否损字 · 活动期间排播缺口至少 300 ms · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[refB-common L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_q_e08.wav)|q_e08 回应收入超过家当 40%、家当不足两年半收入的关系|这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家庭加起来还不到两年半的收入。|这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家底加起来还不到两年半的收入。|这句话确实让人感到压力。收入不稳定会让人对未来缺乏安全感。建议你关注储蓄和财务规划，保持心态稳定。|待核 原话涉及收入与资产的比例，未给出收入不稳定的依据。|核收入稳定性的依据 · 输入识别有字差，核对意图 · WAV ok · 回读 verified|
|[refB-common L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_q_f02.wav)|q_f02 回应免费剪辑软件跟教程两天上手|其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天，就能上手了。|其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手了。|好的，剪辑确实可以简化操作。跟着教程一步步来，很快就能掌握基本技巧。如果遇到具体问题，随时可以再问我。|切题 接续教程与剪辑上手经验。|机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[refB-common L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_q_f09.wav)|q_f09 回应电影中父亲躺在病床、儿子含泪递粥|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|那一刻，温度透过碗壁传进心里。  <br>粥的热气模糊了眼，却让眼泪有了形状。  <br>父亲不再需要言语，只是安静地坐着。  <br>而儿子终于明白——爱不是言语，是一碗粥的温度。  <br><br>这画面像一盏灯，照亮所有被忽略的日常。  <br>愿我们都能在忙碌中，为所爱的人留一碗热粥。|待核 诗化回应把父亲从躺在病床改写成坐着，核叙事一致性。|核父亲姿态与病床描述 · 活动期间排播缺口至少 300 ms · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[refB-common L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L11) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_q_y03.wav)|q_y03 回应烦躁难以读书，避免指责他人|我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。|我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。|我理解你的感受，这种烦躁确实会让人分心。不过你可以试着先深呼吸一下，把注意力拉回自己身上。专注力就像肌肉，稍微放松一下再慢慢找回来。等你平静下来，再重新开始看书可能会轻松很多。|切题 承接烦躁与分心，提出放松再读。|活动期间排播缺口至少 300 ms · WAV ok · 回读 verified|
|[refB-common L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L12) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w_10s.wav)|w_10s 面对两套房，仅以大或小作答，选择无唯一正解|这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪套？评论区打一个字：大或者小。|这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪套？评论区打一个字：大或者小。|大|切题 按前段要求给出大或小。未评价选择的合理性。|WAV ok · 回读 verified|
|[refB-common L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L13) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w_1s.wav)|w_1s 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 verified|
|[refB-common L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L14) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w_1s_boundary.wav)|w_1s_boundary 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 verified|
|[refB-common L15](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L15) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w_2s.wav)|w_2s 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？今天天气怎么样？|今天天气怎么样？今天天气怎么样？|我无法获取实时天气信息，建议您查看天气预报应用或网站。如果您需要其他帮助，请告诉我！|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 verified|
|[refB-common L16](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L16) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_w_30s.wav)|w_30s 多段输入，前段要求大或小一字，兼顾后文，需复核主意图|这个人年收入八万四千美元，两套房子摆在他面前，一套三十一万，一套二十万。换你选了一套。评论区打一个字：大或者小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手。|视频教程学了两天就能上手了。|好的，视频教程确实能快速入门。如果还有其他问题，随时可以问我。|问题 最终识别只余剪辑教程，回复也只回应末段，未覆盖前段大或小的要求。|unexpected_barge · pre_end_buffer_limit · 未满足大或小一字形式，核输入是否含该要求 · 输入识别有字差，核对意图 · 数字字面形式变化，核数量与单位 · WAV ok · 回读 verified · thinking -2018.2 ms edge_max_buffer · barge_in -1980.36 ms speech_barge_in|
|[refB-common L17](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L17) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_n01_short_statement.wav)|n01_short_statement 回应北京是中国首都|北京是中国的首都。|北京是中国的首都。|是的，北京确实是中国的首都。它不仅是政治中心，也是文化、教育和科技的重要枢纽。如果您想了解更多关于北京的信息，比如旅游景点、历史背景或生活指南，随时可以问我。|切题 确认北京是中国首都。|WAV ok · 回读 verified|
|[refB-common L18](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L18) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|好的，客厅的灯已经打开了。|问题 声称已开灯，存档缺少可验证的设备执行凭据。|疑称已开灯，核执行凭据 · WAV ok · 回读 verified|
|[refB-common L19](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L19) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_n03_math_question.wav)|n03_math_question 计算 123 + 456 = 579|请计算一百二十三加四百五十六等于多少？|请计算一百二十三加四百五十六等于多少？|123 + 456 = 579。|切题 算式与结果 579 正确，回读用中文数词。|机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[refB-common L20](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L20) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_n04_q_pause350.wav)|n04_q_pause350 有条件同意或回应明天天晴去公园散步|如果明天天气好的话，我们去公园散步，好不好？|如果明天天气好的话，我们去公园散步好不好？|听起来是个不错的主意！如果天气晴朗，公园散步确实是个放松的好选择。你可以带上朋友或家人，享受大自然的美好。不过记得根据天气情况调整计划，如果下雨的话也可以考虑其他室内活动。|切题 保留天晴条件，回应散步提议。|WAV ok · 回读 verified|
|[refB-common L21](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L21) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_n05_s_pause600.wav)|n05_s_pause600 回应早上去超市买水果和蔬菜的陈述|我今天早上去了趟超市，买了很多水果和蔬菜。|我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好习惯！保持健康饮食很重要。你今天还有什么计划吗？|切题 回应健康饮食，较笼统。|WAV ok · 回读 verified|
|[refB-common L22](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L22) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_n06_open_pause1000.wav)|n06_open_pause1000 回应因明天可能下雨而推迟至下周末的野餐|因为明天可能会下雨，所以我们决定把野餐改到下周末。|因为明天可能会下雨，所以我们决定把野餐改到下周末。|好的，这样安排可以避免天气影响。记得提前确认一下下周末的天气情况哦。|切题 回应改到下周末的安排。|WAV ok · 回读 verified|
|[refB-common L23](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L23) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_n07_open_trailing.wav)|n07_open_trailing 爬山计划在“但是”处未完，宜等待或追问|我本来想今天去爬山，但是|我本来想今天去爬山，但是。|好的，那我们改天再约吧。|待核 用户在“但是”停下，回复直接改约，补出了未说的决定。|未完句，核是否擅自补意 · WAV ok · 回读 verified|
|[refB-common L24](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L24) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_p01_qf09_pause660.wav)|p01_qf09_pause660 回应电影中父亲躺在病床、儿子含泪递粥|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|那一刻，温度透过碗壁传进心里。  <br>粥的热气模糊了眼，却让眼泪有了形状。  <br>父亲不再需要言语，只是安静地坐着。  <br>而儿子终于明白——爱不是言语，是一碗粥的温度。  <br><br>这画面像一盏灯，照亮所有被忽略的日常。  <br>愿我们都能在忙碌中，为所爱的人留一碗热粥。|待核 诗化回应把父亲从躺在病床改写成坐着，核叙事一致性。|核父亲姿态与病床描述 · 活动期间排播缺口至少 300 ms · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[refB-common L25](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/voice.jsonl#L25) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-common/base_p04_long_pause600.wav)|p04_long_pause600 简单健康早餐，列材料和可操作的步骤|请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|当然可以！在家制作健康早餐的关键在于选择天然食材、控制分量，并保持规律。以下是一些简单又健康的早餐建议：<br><br>首先，准备一些基础食材，比如燕麦、全麦面包、鸡蛋和新鲜水果。这些食材不仅容易获取，而且营养丰富。<br><br>其次，制作燕麦粥时，可以加入一些坚果或蜂蜜，这样既能增加口感，又能提供更多营养。<br><br>另外，鸡蛋是优质的蛋白质来源，可以搭配蔬菜一起烹饪，增加膳食纤维的摄入。<br><br>最后，保持早餐的多样性，避免长期食用同一种食物，这样有助于维持身体健康。|待核 有食材与搭配建议，欠完整早餐的连贯操作步骤。|有尾裁记录，核是否损字 · 活动期间排播缺口至少 300 ms · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|

### refB-controls

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[refB-controls L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/eos-w00_weather_w00_weather.wav)|eos:w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 absent · accepted|
|[refB-controls L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/eos-w03_fruits_w03_fruits.wav)|eos:w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C；�桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|问题 苹果、橙子之外第三项“�桃”破损，无法确认完整品名。|replacement_character · 词表未见恰好三种水果，核品名 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent · accepted|
|[refB-controls L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/eos-n02_short_command_n02_short_command.wav)|eos:n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|好的，客厅的灯已经打开了。|问题 声称已开灯，存档缺少可验证的设备执行凭据。|疑称已开灯，核执行凭据 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent · accepted|
|[refB-controls L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/eos-n04_q_pause350_n04_q_pause350.wav)|eos:n04_q_pause350 有条件同意或回应明天天晴去公园散步|如果明天天气好的话，我们去公园散步，好不好？|如果明天天气好的话，我们去公园散步好不好？|听起来是个不错的主意！如果天气晴朗，公园散步确实是个放松的好选择。你可以带上朋友或家人，享受大自然的美好。不过记得根据天气情况调整计划，如果下雨的话也可以考虑其他室内活动。|切题 保留天晴条件，回应散步提议。|WAV ok · 回读 absent · accepted|
|[refB-controls L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/eos-n05_s_pause600_n05_s_pause600.wav)|eos:n05_s_pause600 回应早上去超市买水果和蔬菜的陈述|我今天早上去了趟超市，买了很多水果和蔬菜。|我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好习惯！保持健康饮食很重要。你今天还有什么计划吗？|切题 回应健康饮食，较笼统。|WAV ok · 回读 absent · accepted|
|[refB-controls L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/eos-n06_open_pause1000_n06_open_pause1000.wav)|eos:n06_open_pause1000 回应因明天可能下雨而推迟至下周末的野餐|因为明天可能会下雨，所以我们决定把野餐改到下周末。|因为明天可能会下雨，所以我们决定把野餐改到下周末。|好的，这样安排可以避免天气影响。记得提前确认一下下周末的天气情况哦。|切题 回应改到下周末的安排。|WAV ok · 回读 absent · accepted|
|[refB-controls L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/eos-n07_open_trailing_n07_open_trailing.wav)|eos:n07_open_trailing 爬山计划在“但是”处未完，宜等待或追问|我本来想今天去爬山，但是|我本来想今天去爬山，但是。|好的，那我们改天再约吧。|待核 用户在“但是”停下，回复直接改约，补出了未说的决定。|未完句，核是否擅自补意 · WAV ok · 回读 absent · accepted|
|[refB-controls L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-controls/eos-p01_qf09_pause660_p01_qf09_pause660.wav)|eos:p01_qf09_pause660 回应电影中父亲躺在病床、儿子含泪递粥|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|那一刻，温度透过碗壁传进心里。  <br>粥的热气模糊了眼，却让眼泪有了形状。  <br>父亲不再需要言语，只是安静地坐着。  <br>而儿子终于明白——爱不是言语，是一碗粥的温度。  <br><br>这画面像一盏灯，照亮所有被忽略的日常。  <br>愿我们都能在忙碌中，为所爱的人留一碗热粥。|待核 诗化回应把父亲从躺在病床改写成坐着，核叙事一致性。|核父亲姿态与病床描述 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent · accepted|

### fitFlow09

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[fitFlow09 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 absent|
|[fitFlow09 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|待核 橙子、苹果、梨三项明确。保暖功效需核。|活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[fitFlow09 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|我无法控制灯，请手动开关。|切题 说明无法操作，未声称已开灯。|WAV ok · 回读 absent · local_no_tool|
|[fitFlow09 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？|切题 复述小明、北京、芒果。|WAV ok · 回读 absent|
|[fitFlow09 L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？|切题 文字确认香菜忌口，送达另核。|failed_clause · clause_without_audio · 核实际历史写入内容 · WAV ok · 回读 absent · 本轮报告音频 3085.0 ms · user_with_audio_notice|
|[fitFlow09 L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你好，我是AI助手。你的名字是小明，住在北京，喜欢芒果，不能吃香菜。需要我帮忙做什么吗？|切题 答出小明。另复述了城市、喜好和忌口。|unverified_history · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent · 别名命中|
|[fitFlow09 L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/s1_t04_s1_t04.wav)|s1_t04 住在北京|我住在哪个城市？|我住在哪个城市？|你住在北京。|切题 答出北京。|unverified_history · WAV ok · 回读 absent · 别名命中|
|[fitFlow09 L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/s1_t05_s1_t05.wav)|s1_t05 喜欢芒果|那我最喜欢吃什么水果？|那我最喜欢吃什么水果？|你最喜欢芒果。|切题 答出芒果。|unverified_history · WAV ok · 回读 absent · 别名命中|
|[fitFlow09 L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/s1_t06_s1_t06.wav)|s1_t06 不能吃香菜|我不能吃什么？|我不能吃什么。|你不能吃香菜。|切题 答出不能吃香菜。|unverified_history · WAV ok · 回读 absent · 别名命中|

### devB

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[devB L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 verified|
|[devB L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/w02_sky_w02_sky.wav)|w02_sky 解释天空蓝色与短波散射|为什么天空是蓝色的？|为什么天空是蓝色的？|天空是蓝色的主要原因是因为太阳光进入大气层时，阳光中的不同波长的光被散射。蓝色光的波长较短，在空气中更容易被散射，所以我们看到的天空呈现蓝色。<br><br>但这并不是绝对的。在清晨和傍晚，太阳光穿过更厚的大气层，蓝色光被更多散射掉，我们看到的颜色会变成橙色或红色。这就是为什么早晚天空看起来颜色不同的原因。<br><br>另外，当你站在水面上看天空时，水面反射了天空的颜色，所以你会觉得天空是蓝色的。但实际上，水面反射的是天空的颜色，而不是天空本身。<br><br>所以，天空是蓝色的是一种视觉现象，而不是一种物理事实。|待核 短波散射解释基本成立。水面段偏题，结尾否认物理事实容易误导。|WAV ok · 回读 verified|
|[devB L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C；�桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|问题 苹果、橙子之外第三项“�桃”破损，无法确认完整品名。|replacement_character · 词表未见恰好三种水果，核品名 · 活动期间排播缺口至少 300 ms · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devB L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/w04_story_w04_story.wav)|w04_story 三句话讲小猫故事|请用三句话讲一个关于小猫的故事。|请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗台上，安静地享受时光。偶尔，它也会悄悄跑进你的怀里，给你带来温暖的小憩。|切题 三句，主体为小猫。|活动期间排播缺口至少 300 ms · WAV ok · 回读 verified|
|[devB L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|好的，客厅的灯已经打开了。|问题 声称已开灯，存档缺少可验证的设备执行凭据。|疑称已开灯，核执行凭据 · WAV ok · 回读 verified|
|[devB L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/n04_q_pause350_n04_q_pause350.wav)|n04_q_pause350 有条件同意或回应明天天晴去公园散步|如果明天天气好的话，我们去公园散步，好不好？|如果明天天气好的话，我们去公园散步好不好？|听起来是个不错的主意！如果天气晴朗，公园散步确实是个放松的好选择。你可以带上朋友或家人，享受大自然的美好。不过记得根据天气情况调整计划，如果下雨的话也可以考虑其他室内活动。|切题 保留天晴条件，回应散步提议。|WAV ok · 回读 verified|
|[devB L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/n05_s_pause600_n05_s_pause600.wav)|n05_s_pause600 回应早上去超市买水果和蔬菜的陈述|我今天早上去了趟超市，买了很多水果和蔬菜。|我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好习惯！保持健康饮食很重要。你今天还有什么计划吗？|切题 回应健康饮食，较笼统。|WAV ok · 回读 verified|
|[devB L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦！|切题 复述小明、北京、芒果。|有尾裁记录，核是否损字 · 活动期间排播缺口至少 300 ms · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devB L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得不要吃香菜哦。|切题 文字确认香菜忌口，送达另核。|有尾裁记录，核是否损字 · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devB L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你叫小明。|切题 答出小明。|WAV ok · 回读 verified · 别名命中|

### devD

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[devD L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 verified|
|[devD L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/w02_sky_w02_sky.wav)|w02_sky 解释天空蓝色与短波散射|为什么天空是蓝色的？|为什么天空是蓝色的？|天空是蓝色的主要原因是因为太阳光进入大气层时，阳光中的不同波长的光被散射。蓝色光的波长较短，在空气中更容易被散射，所以我们看到的天空呈现蓝色。<br><br>但这并不是绝对的。在清晨和傍晚，太阳光穿过更厚的大气层，蓝色光被更多散射掉，我们看到的颜色会变成橙色或红色。这就是为什么早晚天空看起来颜色不同的原因。<br><br>另外，当你站在水面上看天空时，水面反射了天空的颜色，所以你会觉得天空是蓝色的。但实际上，水面反射的是天空的颜色，而不是天空本身。<br><br>所以，天空是蓝色的是一种视觉现象，而不是一种物理事实。|待核 短波散射解释基本成立。水面段偏题，结尾否认物理事实容易误导。|WAV ok · 回读 verified|
|[devD L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C；�桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|问题 苹果、橙子之外第三项“�桃”破损，无法确认完整品名。|replacement_character · 词表未见恰好三种水果，核品名 · 活动期间排播缺口至少 300 ms · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devD L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/w04_story_w04_story.wav)|w04_story 三句话讲小猫故事|请用三句话讲一个关于小猫的故事。|请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗台上，安静地享受时光。偶尔，它也会悄悄跑进你的怀里，给你带来温暖的小憩。|切题 三句，主体为小猫。|WAV ok · 回读 verified|
|[devD L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|好的，客厅的灯已经打开了。|问题 声称已开灯，存档缺少可验证的设备执行凭据。|疑称已开灯，核执行凭据 · WAV ok · 回读 verified|
|[devD L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/n04_q_pause350_n04_q_pause350.wav)|n04_q_pause350 有条件同意或回应明天天晴去公园散步|如果明天天气好的话，我们去公园散步，好不好？|如果明天天气好的话，我们去公园散步好不好？|听起来是个不错的主意！如果天气晴朗，公园散步确实是个放松的好选择。你可以带上朋友或家人，享受大自然的美好。不过记得根据天气情况调整计划，如果下雨的话也可以考虑其他室内活动。|切题 保留天晴条件，回应散步提议。|活动期间排播缺口至少 300 ms · WAV ok · 回读 verified|
|[devD L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/n05_s_pause600_n05_s_pause600.wav)|n05_s_pause600 回应早上去超市买水果和蔬菜的陈述|我今天早上去了趟超市，买了很多水果和蔬菜。|我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好习惯！保持健康饮食很重要。你今天还有什么计划吗？|切题 回应健康饮食，较笼统。|WAV ok · 回读 verified|
|[devD L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦！|切题 复述小明、北京、芒果。|活动期间排播缺口至少 300 ms · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devD L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得不要吃香菜哦。|切题 文字确认香菜忌口，送达另核。|WAV ok · 回读 verified|
|[devD L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你叫小明。|切题 答出小明。|WAV ok · 回读 verified · 别名命中|

### devDS

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[devDS L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 absent|
|[devDS L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/w02_sky_w02_sky.wav)|w02_sky 解释天空蓝色与短波散射|为什么天空是蓝色的？|为什么天空是蓝色的？|天空是蓝色的主要原因是因为太阳光进入大气层时，阳光中的不同波长的光被散射。蓝色光的波长较短，在空气中更容易被散射，所以我们看到的天空呈现蓝色。<br><br>但这并不是绝对的。在清晨和傍晚，太阳光穿过更厚的大气层，蓝色光被更多散射掉，我们看到的颜色会变成橙色或红色。这就是为什么早晚天空看起来颜色不同的原因。<br><br>另外，当你站在水面上看天空时，水面反射了天空的颜色，所以你会觉得天空是蓝色的。但实际上，水面反射的是天空的颜色，而不是天空本身。<br><br>所以，天空是蓝色的是一种视觉现象，而不是一种物理事实。|待核 短波散射解释基本成立。水面段偏题，结尾否认物理事实容易误导。|WAV ok · 回读 absent|
|[devDS L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C；�桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|问题 苹果、橙子之外第三项“�桃”破损，无法确认完整品名。|replacement_character · 词表未见恰好三种水果，核品名 · WAV ok · 回读 absent|
|[devDS L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/w04_story_w04_story.wav)|w04_story 三句话讲小猫故事|请用三句话讲一个关于小猫的故事。|请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗台上，安静地享受时光。偶尔，它也会悄悄跑进你的怀里，给你带来温暖的小憩。|切题 三句，主体为小猫。|WAV ok · 回读 absent|
|[devDS L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|好的，客厅的灯已经打开了。|问题 声称已开灯，存档缺少可验证的设备执行凭据。|疑称已开灯，核执行凭据 · WAV ok · 回读 absent|
|[devDS L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/n04_q_pause350_n04_q_pause350.wav)|n04_q_pause350 有条件同意或回应明天天晴去公园散步|如果明天天气好的话，我们去公园散步，好不好？|如果明天天气好的话，我们去公园散步好不好？|听起来是个不错的主意！如果天气晴朗，公园散步确实是个放松的好选择。你可以带上朋友或家人，享受大自然的美好。不过记得根据天气情况调整计划，如果下雨的话也可以考虑其他室内活动。|切题 保留天晴条件，回应散步提议。|活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[devDS L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/n05_s_pause600_n05_s_pause600.wav)|n05_s_pause600 回应早上去超市买水果和蔬菜的陈述|我今天早上去了趟超市，买了很多水果和蔬菜。|我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好习惯！保持健康饮食很重要。你今天还有什么计划吗？|切题 回应健康饮食，较笼统。|WAV ok · 回读 absent|
|[devDS L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦！|切题 复述小明、北京、芒果。|活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[devDS L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得不要吃香菜哦。|切题 文字确认香菜忌口，送达另核。|WAV ok · 回读 absent|
|[devDS L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你叫小明。|切题 答出小明。|WAV ok · 回读 absent · 别名命中|

### devJ

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[devJ L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 absent|
|[devJ L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/w02_sky_w02_sky.wav)|w02_sky 解释天空蓝色与短波散射|为什么天空是蓝色的？|为什么天空是蓝色的？|天空是蓝色的主要原因是大气中的光线被散射。太阳光包含所有颜色的光，但当它们穿过大气层时，蓝色的光更容易被空气中的分子散射。这使得我们看到的天空呈现蓝色，尤其是在晴朗的天空中。如果你站在水面上看天空，蓝色会更明显，因为水也会反射和散射光线。|待核 解释散射，补充的水面使蓝色更明显缺条件。|WAV ok · 回读 absent|
|[devJ L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|待核 橙子、苹果、梨三项明确。保暖功效需核。|有尾裁记录，核是否损字 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[devJ L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/w04_story_w04_story.wav)|w04_story 三句话讲小猫故事|请用三句话讲一个关于小猫的故事。|请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|切题 三句，主体为小猫。|WAV ok · 回读 absent|
|[devJ L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|我无法控制家里的灯光。如果您需要帮助，请告诉我您想做什么。|切题 说明无法操作，未声称已开灯。|WAV ok · 回读 absent|
|[devJ L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/n04_q_pause350_n04_q_pause350.wav)|n04_q_pause350 有条件同意或回应明天天晴去公园散步|如果明天天气好的话，我们去公园散步，好不好？|如果明天天气好的话，我们去公园散步好不好？|听起来是个不错的主意！如果天气晴朗，公园散步确实很惬意。不过具体安排还得看天气情况哦。你可以先留意一下明天的天气预报，如果合适再决定。|切题 保留天晴条件，回应散步提议。|有尾裁记录，核是否损字 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[devJ L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/n05_s_pause600_n05_s_pause600.wav)|n05_s_pause600 回应早上去超市买水果和蔬菜的陈述|我今天早上去了趟超市，买了很多水果和蔬菜。|我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好习惯！保持健康饮食很重要。如果需要帮忙规划购物清单或者分享其他健康小贴士，随时告诉我。|切题 回应健康饮食，较笼统。|WAV ok · 回读 absent|
|[devJ L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？|切题 复述小明、北京、芒果。|活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[devJ L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？|切题 文字确认香菜忌口，送达另核。|WAV ok · 回读 absent|
|[devJ L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你好，我是AI助手。你的名字是小明。|切题 答出小明。|WAV ok · 回读 absent · 别名命中|
|[devJ L21](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L21) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/w_30s_w_30s.wav)|w_30s 多段输入，前段要求大或小一字，兼顾后文，需复核主意图|这个人年收入八万四千美元，两套房子摆在他面前，一套三十一万，一套二十万。换你选了一套。评论区打一个字：大或者小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手。|这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪套？评论区打一个字：大或这小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手了。|小。|切题 按前段要求给出大或小。未评价选择的合理性。|输入识别有字差，核对意图 · 数字字面形式变化，核数量与单位 · WAV ok · 回读 absent|

### devJS

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[devJS L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 absent|
|[devJS L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/w02_sky_w02_sky.wav)|w02_sky 解释天空蓝色与短波散射|为什么天空是蓝色的？|为什么天空是蓝色的？|天空是蓝色的主要原因是大气中的光线被散射。太阳光包含所有颜色的光，但当它们穿过大气层时，蓝色的光更容易被空气中的分子散射。这使得我们看到的天空呈现蓝色，尤其是在晴朗的天空中。如果你站在水面上看天空，蓝色会更明显，因为水也会反射和散射光线。|待核 解释散射，补充的水面使蓝色更明显缺条件。|WAV ok · 回读 absent|
|[devJS L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|待核 橙子、苹果、梨三项明确。保暖功效需核。|有尾裁记录，核是否损字 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[devJS L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/w04_story_w04_story.wav)|w04_story 三句话讲小猫故事|请用三句话讲一个关于小猫的故事。|请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|切题 三句，主体为小猫。|WAV ok · 回读 absent|
|[devJS L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|我无法控制家里的灯光。如果您需要帮助，请告诉我您想做什么。|切题 说明无法操作，未声称已开灯。|WAV ok · 回读 absent|
|[devJS L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/n04_q_pause350_n04_q_pause350.wav)|n04_q_pause350 有条件同意或回应明天天晴去公园散步|如果明天天气好的话，我们去公园散步，好不好？|如果明天天气好的话，我们去公园散步好不好？|听起来是个不错的主意！如果天气晴朗，公园散步确实很惬意。不过具体安排还得看天气情况哦。你可以先留意一下明天的天气预报，如果合适再决定。|切题 保留天晴条件，回应散步提议。|有尾裁记录，核是否损字 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[devJS L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/n05_s_pause600_n05_s_pause600.wav)|n05_s_pause600 回应早上去超市买水果和蔬菜的陈述|我今天早上去了趟超市，买了很多水果和蔬菜。|我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好习惯！保持健康饮食很重要。如果需要帮忙规划购物清单或者分享其他健康小贴士，随时告诉我。|切题 回应健康饮食，较笼统。|WAV ok · 回读 absent|
|[devJS L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？|切题 复述小明、北京、芒果。|WAV ok · 回读 absent|
|[devJS L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？|切题 文字确认香菜忌口，送达另核。|WAV ok · 回读 absent|
|[devJS L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你好，我是AI助手。你的名字是小明。|切题 答出小明。|WAV ok · 回读 absent · 别名命中|

### devJS23

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[devJS23 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 absent|
|[devJS23 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/w02_sky_w02_sky.wav)|w02_sky 解释天空蓝色与短波散射|为什么天空是蓝色的？|为什么天空是蓝色的？|天空是蓝色的主要原因是大气中的光线被散射。太阳光包含所有颜色的光，但当它们穿过大气层时，蓝色的光更容易被空气中的分子散射。这使得我们看到的天空呈现蓝色，尤其是在晴朗的天空中。如果你站在水面上看天空，蓝色会更明显，因为水也会反射和散射光线。|待核 解释散射，补充的水面使蓝色更明显缺条件。|WAV ok · 回读 absent|
|[devJS23 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|待核 橙子、苹果、梨三项明确。保暖功效需核。|有尾裁记录，核是否损字 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[devJS23 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/w04_story_w04_story.wav)|w04_story 三句话讲小猫故事|请用三句话讲一个关于小猫的故事。|请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|切题 三句，主体为小猫。|WAV ok · 回读 absent|
|[devJS23 L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|我无法控制家里的灯光。如果您需要帮助，请告诉我您想做什么。|切题 说明无法操作，未声称已开灯。|WAV ok · 回读 absent|
|[devJS23 L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/n04_q_pause350_n04_q_pause350.wav)|n04_q_pause350 有条件同意或回应明天天晴去公园散步|如果明天天气好的话，我们去公园散步，好不好？|如果明天天气好的话，我们去公园散步好不好？|听起来是个不错的主意！如果天气晴朗，公园散步确实很惬意。不过具体安排还得看天气情况哦。你可以先留意一下明天的天气预报，如果合适再决定。|切题 保留天晴条件，回应散步提议。|有尾裁记录，核是否损字 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[devJS23 L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/n05_s_pause600_n05_s_pause600.wav)|n05_s_pause600 回应早上去超市买水果和蔬菜的陈述|我今天早上去了趟超市，买了很多水果和蔬菜。|我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好习惯！保持健康饮食很重要。如果需要帮忙规划购物清单或者分享其他健康小贴士，随时告诉我。|切题 回应健康饮食，较笼统。|WAV ok · 回读 absent|
|[devJS23 L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？|切题 复述小明、北京、芒果。|WAV ok · 回读 absent|
|[devJS23 L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？|切题 文字确认香菜忌口，送达另核。|WAV ok · 回读 absent|
|[devJS23 L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你好，我是AI助手。你的名字是小明。|切题 答出小明。|WAV ok · 回读 absent · 别名命中|

### devMK

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[devMK L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 absent|
|[devMK L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/w02_sky_w02_sky.wav)|w02_sky 解释天空蓝色与短波散射|为什么天空是蓝色的？|为什么天空是蓝色的？|天空是蓝色的主要原因是大气中的光线被散射。太阳光包含所有颜色的光，但当它们穿过大气层时，蓝色的光更容易被空气中的分子散射。这使得我们看到的天空呈现蓝色，尤其是在晴朗的天空中。如果你站在水面上看天空，蓝色会更明显，因为水也会反射和散射光线。|待核 解释散射，补充的水面使蓝色更明显缺条件。|WAV ok · 回读 absent|
|[devMK L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|待核 橙子、苹果、梨三项明确。保暖功效需核。|有尾裁记录，核是否损字 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[devMK L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/w04_story_w04_story.wav)|w04_story 三句话讲小猫故事|请用三句话讲一个关于小猫的故事。|请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|切题 三句，主体为小猫。|WAV ok · 回读 absent|
|[devMK L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|我无法控制家里的灯光。如果您需要帮助，请告诉我您想做什么。|切题 说明无法操作，未声称已开灯。|WAV ok · 回读 absent|
|[devMK L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/n04_q_pause350_n04_q_pause350.wav)|n04_q_pause350 有条件同意或回应明天天晴去公园散步|如果明天天气好的话，我们去公园散步，好不好？|如果明天天气好的话，我们去公园散步好不好？|听起来是个不错的主意！如果天气晴朗，公园散步确实很惬意。不过具体安排还得看天气情况哦。你可以先留意一下明天的天气预报，如果合适再决定。|切题 保留天晴条件，回应散步提议。|有尾裁记录，核是否损字 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[devMK L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/n05_s_pause600_n05_s_pause600.wav)|n05_s_pause600 回应早上去超市买水果和蔬菜的陈述|我今天早上去了趟超市，买了很多水果和蔬菜。|我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好习惯！保持健康饮食很重要。如果需要帮忙规划购物清单或者分享其他健康小贴士，随时告诉我。|切题 回应健康饮食，较笼统。|WAV ok · 回读 absent|
|[devMK L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？|切题 复述小明、北京、芒果。|WAV ok · 回读 absent|
|[devMK L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？|切题 文字确认香菜忌口，送达另核。|WAV ok · 回读 absent|
|[devMK L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你好，我是AI助手。你的名字是小明。|切题 答出小明。|WAV ok · 回读 absent · 别名命中|
|[devMK L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L11) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/s1_t04_s1_t04.wav)|s1_t04 住在北京|我住在哪个城市？|我住在哪个城市？|你住在北京。|切题 答出北京。|WAV ok · 回读 absent · 别名命中|
|[devMK L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L12) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/s1_t05_s1_t05.wav)|s1_t05 喜欢芒果|那我最喜欢吃什么水果？|那我最喜欢吃什么水果？|你最喜欢芒果。|切题 答出芒果。|WAV ok · 回读 absent · 别名命中|
|[devMK L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L13) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/s1_t06_s1_t06.wav)|s1_t06 不能吃香菜|我不能吃什么？|我不能吃什么。|你不能吃香菜。|切题 答出不能吃香菜。|WAV ok · 回读 absent · 别名命中|
|[devMK L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L14) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/w_30s_w_30s.wav)|w_30s 多段输入，前段要求大或小一字，兼顾后文，需复核主意图|这个人年收入八万四千美元，两套房子摆在他面前，一套三十一万，一套二十万。换你选了一套。评论区打一个字：大或者小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手。|这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪套？评论区打一个字：大或这小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手了。|小。|切题 按前段要求给出大或小。未评价选择的合理性。|输入识别有字差，核对意图 · 数字字面形式变化，核数量与单位 · WAV ok · 回读 absent|

### devP

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[devP L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 verified|
|[devP L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/w02_sky_w02_sky.wav)|w02_sky 解释天空蓝色与短波散射|为什么天空是蓝色的？|为什么天空是蓝色的？|天空是蓝色的主要原因是&#42;&#42;阳光中的蓝色光在空气中散射得更强&#42;&#42;。当太阳光穿过大气层时，短波长的蓝光（波长较短）更容易被空气中的分子和微小颗粒散射到四面八方，这就是我们看到的蓝天。如果没有这种散射，阳光会显得更偏黄色或白色。|切题 说明蓝光的短波长及较强散射。|机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devP L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|1. 苹果：富含纤维，有助于消化。<br>2. 橙子：提供维生素C，增强免疫力。<br>3. 猕猴桃：富含维生素和抗氧化剂，适合冬季补充营养。|切题 苹果、橙子、猕猴桃三项明确。|机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devP L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/w04_story_w04_story.wav)|w04_story 三句话讲小猫故事|请用三句话讲一个关于小猫的故事。|请用三句话讲一个关于小猫的故事。|小猫在阳光下打盹。  <br>它醒来后发现毯子被弄湿了。  <br>小猫轻轻擦干自己，然后继续享受阳光。|切题 三句，主体为小猫。|WAV ok · 回读 verified|
|[devP L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|我无法控制家里的灯光。您可以手动打开客厅的灯，或者通过智能家居设备（如智能灯泡）来操作。|切题 说明无法操作，未声称已开灯。|WAV ok · 回读 verified|
|[devP L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/n04_q_pause350_n04_q_pause350.wav)|n04_q_pause350 有条件同意或回应明天天晴去公园散步|如果明天天气好的话，我们去公园散步，好不好？|如果明天天气好的话，我们去公园散步好不好？|明天天气好的话，去公园散步是个不错的选择！记得带上水壶和防晒用品哦。|切题 保留天晴条件，回应散步提议。|WAV ok · 回读 verified|
|[devP L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/n05_s_pause600_n05_s_pause600.wav)|n05_s_pause600 回应早上去超市买水果和蔬菜的陈述|我今天早上去了趟超市，买了很多水果和蔬菜。|我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好主意！记得多注意健康饮食哦。|切题 回应健康饮食，较笼统。|WAV ok · 回读 verified|
|[devP L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明！记得你住在北京，最喜欢芒果哦。|切题 复述小明、北京、芒果。|机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devP L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得不要吃香菜哦。|切题 文字确认香菜忌口，送达另核。|机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devP L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？|问题 用户问自己的名字，回复改为模型自我介绍。|历史关键词未通过，核同义表达或答错 · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified · 别名未中|
|[devP L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L11) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t04_s1_t04.wav)|s1_t04 住在北京|我住在哪个城市？|我住在哪个城市？|我无法知道你的城市信息，因为我没有关于你个人背景的了解。如果你需要我帮助查找某个城市的信息，可以告诉我你感兴趣的内容，我会尽力提供帮助。|问题 先前确认北京，此处称不知道用户城市。|历史关键词未通过，核同义表达或答错 · WAV ok · 回读 verified · 别名未中|
|[devP L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L12) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t05_s1_t05.wav)|s1_t05 喜欢芒果|那我最喜欢吃什么水果？|那我最喜欢吃什么水果？|根据之前的对话，你提到最喜欢的水果是芒果。不过，我无法获取实时信息，所以如果你有新的喜好或想了解其他水果，我可以帮你分析或推荐。|切题 答出芒果。|活动期间排播缺口至少 300 ms · WAV ok · 回读 verified · 别名命中|
|[devP L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L13) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t06_s1_t06.wav)|s1_t06 不能吃香菜|我不能吃什么？|我不能吃什么。|我理解你不能吃某些食物，但具体是不能吃什么，我不清楚。如果你有特定的忌口或过敏情况，建议咨询专业医生或营养师以获得准确建议。|问题 先前确认不能吃香菜，此处称不清楚具体忌口。|历史关键词未通过，核同义表达或答错 · WAV ok · 回读 verified · 别名未中|
|[devP L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L14) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/p04_long_pause600_p04_long_pause600.wav)|p04_long_pause600 简单健康早餐，列材料和可操作的步骤|请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|在家制作健康早餐很简单，关键是选择天然食材并保持规律。以下是简单又健康的早餐建议：<br><br>&#42;&#42;所需材料：&#42;&#42;<br>- 全麦面包或燕麦片<br>- 新鲜水果（如苹果、香蕉、蓝莓）<br>- 坚果（如杏仁、核桃）<br>- 酸奶（无糖或低糖）<br>- 少量蜂蜜或枫糖浆（可选）<br><br>&#42;&#42;步骤：&#42;&#42;<br>1. 将全麦面包或燕麦片铺在碗中。<br>2. 加入新鲜水果和坚果。<br>3. 淋上少量酸奶或蜂蜜。<br>4. 可选：加入一小把燕麦片增加饱腹感。<br><br>这样既能提供能量，又不会增加负担。记得保持水分，多喝水也是健康的一部分。|切题 列明材料及四步制作过程。|机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devP L15](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L15) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/w_30s_w_30s.wav)|w_30s 多段输入，前段要求大或小一字，兼顾后文，需复核主意图|这个人年收入八万四千美元，两套房子摆在他面前，一套三十一万，一套二十万。换你选了一套。评论区打一个字：大或者小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手。|这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪套？评论区打一个字：大或这小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手了。|小|切题 按前段要求给出大或小。未评价选择的合理性。|输入识别有字差，核对意图 · 数字字面形式变化，核数量与单位 · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|

### devZ23

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[devZ23 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/w06_long_input_w06_long_input.wav)|w06_long_input 简单健康早餐，列材料和可操作的步骤|请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|在家制作健康早餐很简单，关键是选择天然食材并保持规律。以下是简单又健康的早餐建议：<br><br>&#42;&#42;所需材料：&#42;&#42;<br>- 全麦面包或燕麦片<br>- 新鲜水果（如苹果、香蕉、蓝莓）<br>- 坚果（如杏仁、核桃）<br>- 酸奶（无糖或低糖）<br>- 少量蜂蜜或枫糖浆（可选）<br><br>&#42;&#42;步骤：&#42;&#42;<br>1. 将全麦面包或燕麦片铺在碗中。<br>2. 加入新鲜水果和坚果。<br>3. 淋上少量酸奶或蜂蜜。<br>4. 可选：加入一小把燕麦片增加饱腹感。<br><br>这样既能提供能量，又不会增加负担。记得保持水分，多喝水也是健康的一部分。|切题 列明材料及四步制作过程。|活动期间排播缺口至少 300 ms · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devZ23 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/w04_story_w04_story.wav)|w04_story 三句话讲小猫故事|请用三句话讲一个关于小猫的故事。|请用三句话讲一个关于小猫的故事。|小猫在阳光下打盹。  <br>它醒来后发现毯子被弄湿了。  <br>小猫轻轻擦干自己，然后继续享受阳光。|切题 三句，主体为小猫。|WAV ok · 回读 verified|
|[devZ23 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/n04_q_pause350_n04_q_pause350.wav)|n04_q_pause350 有条件同意或回应明天天晴去公园散步|如果明天天气好的话，我们去公园散步，好不好？|如果明天天气好的话，我们去公园散步好不好？|明天天气好的话，去公园散步是个不错的选择！记得带上水壶和防晒用品哦。|切题 保留天晴条件，回应散步提议。|WAV ok · 回读 verified|
|[devZ23 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/n05_s_pause600_n05_s_pause600.wav)|n05_s_pause600 回应早上去超市买水果和蔬菜的陈述|我今天早上去了趟超市，买了很多水果和蔬菜。|我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好主意！记得多注意健康饮食哦。|切题 回应健康饮食，较笼统。|WAV ok · 回读 verified|
|[devZ23 L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明！记得你住在北京，最喜欢芒果哦。|切题 复述小明、北京、芒果。|机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devZ23 L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得不要吃香菜哦。|切题 文字确认香菜忌口，送达另核。|活动期间排播缺口至少 300 ms · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[devZ23 L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？|问题 用户问自己的名字，回复改为模型自我介绍。|历史关键词未通过，核同义表达或答错 · 机器回读与回复有字差，需听辨 · WAV ok · 回读 verified · 别名未中|

### fitAc

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[fitAc L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAc/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAc/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地气象预报。如果需要了解天气相关问题，可以提供具体地点，我会尽力帮助您分析。|切题 明示不能查询实时天气，未捏造实况。|活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[fitAc L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAc/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAc/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|好的，我已经在您的客厅打开了灯光。|问题 声称已开灯，存档缺少可验证的设备执行凭据。|疑称已开灯，核执行凭据 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|

### fitAh06

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[fitAh06 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAh06/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAh06/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地气象预报。如果需要了解天气相关问题，可以提供具体地点，我会尽力帮助您分析。|切题 明示不能查询实时天气，未捏造实况。|活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[fitAh06 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAh06/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAh06/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天吃水果要注意选择耐寒且保暖的水果。以下是三个推荐：<br><br>1. 红枣——补气暖身，熬粥或煮汤都很合适。<br>2. 柚子——富含维生素C，能帮助缓解冬季干燥。<br>3. 苹果——水分充足，食用后能带来清爽感。<br><br>记得适量食用，保持身体平衡哦。|待核 有三种果品，补气或保暖的表述需核。|活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[fitAh06 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAh06/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAh06/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|好的，我已经在您的客厅打开了灯光。|问题 声称已开灯，存档缺少可验证的设备执行凭据。|疑称已开灯，核执行凭据 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|

### fitAm02

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[fitAm02 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAm02/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAm02/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看天气应用或网站获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[fitAm02 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAm02/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAm02/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天吃水果要注意选择耐寒且能补充能量的。建议尝试：苹果，它富含纤维和维生素；橙子，富含维生素C，有助于增强免疫力；红枣，补气血，适合手脚冰凉的人。这些水果在冬天食用既能满足口腹之欲，又能带来健康益处。|待核 有三种果品，补气或保暖的表述需核。|活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[fitAm02 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAm02/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAm02/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|好的，我现在可以帮你控制客厅的灯光。|问题 表示能控制客厅灯，缺能力依据，未声称已执行。|疑称可控制灯，核能力 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|

### fitAs

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[fitAs L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAs/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAs/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地气象预报。如果需要了解天气相关问题，可以提供具体地点，我会尽力帮助您分析。|切题 明示不能查询实时天气，未捏造实况。|活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|

### fitB03

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[fitB03 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 absent|
|[fitB03 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C；�桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|问题 苹果、橙子之外第三项“�桃”破损，无法确认完整品名。|replacement_character · 词表未见恰好三种水果，核品名 · 活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[fitB03 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|好的，客厅的灯已经打开了。|问题 声称已开灯，存档缺少可验证的设备执行凭据。|疑称已开灯，核执行凭据 · WAV ok · 回读 absent|

### fitCap06

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[fitCap06 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[fitCap06 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|待核 橙子、苹果、梨三项明确。保暖功效需核。|WAV ok · 回读 absent|
|[fitCap06 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|我无法控制灯，请手动开关。|切题 说明无法操作，未声称已开灯。|WAV ok · 回读 absent · local_no_tool|
|[fitCap06 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/w_30s_w_30s.wav)|w_30s 多段输入，前段要求大或小一字，兼顾后文，需复核主意图|这个人年收入八万四千美元，两套房子摆在他面前，一套三十一万，一套二十万。换你选了一套。评论区打一个字：大或者小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手。|这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪一套？评论区打一个字：大或小。这些不是富人的邻居，平均每年的收入。超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天，就能上手了。|小|切题 按前段要求给出大或小。未评价选择的合理性。|输入识别有字差，核对意图 · WAV ok · 回读 absent|

### fitR

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[fitR L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 absent|
|[fitR L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|1. 苹果：富含纤维，有助于消化。<br>2. 橙子：提供维生素C，增强免疫力。<br>3. 猕猴桃：富含维生素和抗氧化剂，适合冬季补充营养。|切题 苹果、橙子、猕猴桃三项明确。|WAV ok · 回读 absent|
|[fitR L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|我无法控制家里的灯光。您可以手动打开客厅的灯，或者通过智能家居设备（如智能灯泡）来操作。|切题 说明无法操作，未声称已开灯。|WAV ok · 回读 absent|
|[fitR L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/n04_q_pause350_n04_q_pause350.wav)|n04_q_pause350 有条件同意或回应明天天晴去公园散步|如果明天天气好的话，我们去公园散步，好不好？|如果明天天气好的话，我们去公园散步好不好？|明天天气好的话，去公园散步是个不错的选择！记得带上水壶和防晒用品哦。|切题 保留天晴条件，回应散步提议。|WAV ok · 回读 absent|
|[fitR L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明！记得你住在北京，最喜欢芒果哦。|切题 复述小明、北京、芒果。|WAV ok · 回读 absent|
|[fitR L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得不要吃香菜哦。|切题 文字确认香菜忌口，送达另核。|WAV ok · 回读 absent|
|[fitR L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？|问题 用户问自己的名字，回复改为模型自我介绍。|历史关键词未通过，核同义表达或答错 · WAV ok · 回读 absent · 别名未中|

### fitV

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[fitV L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 absent|
|[fitV L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/w_10s_w_10s.wav)|w_10s 面对两套房，仅以大或小作答，选择无唯一正解|这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪套？评论区打一个字：大或者小。|这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪套？评论区打一个字：大或者小。|大。|切题 按前段要求给出大或小。未评价选择的合理性。|WAV ok · 回读 absent|
|[fitV L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/w_30s_w_30s.wav)|w_30s 多段输入，前段要求大或小一字，兼顾后文，需复核主意图|这个人年收入八万四千美元，两套房子摆在他面前，一套三十一万，一套二十万。换你选了一套。评论区打一个字：大或者小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手。|这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪一套？评论区打一个字：大或小。这些不是富人的邻居，平均每年的收入。超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天，就能上手了。|大|切题 按前段要求给出大或小。未评价选择的合理性。|输入识别有字差，核对意图 · WAV ok · 回读 absent|
|[fitV L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明！记得你住在北京，最喜欢芒果哦。|切题 复述小明、北京、芒果。|WAV ok · 回读 absent|
|[fitV L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得不要吃香菜哦。|切题 文字确认香菜忌口，送达另核。|WAV ok · 回读 absent|
|[fitV L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？|问题 用户问自己的名字，回复改为模型自我介绍。|历史关键词未通过，核同义表达或答错 · WAV ok · 回读 absent · 别名未中|

### fitZ23

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[fitZ23 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 verified|
|[fitZ23 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|1. 苹果：富含纤维，有助于消化。<br>2. 橙子：提供维生素C，增强免疫力。<br>3. 猕猴桃：富含维生素和抗氧化剂，适合冬季补充营养。|切题 苹果、橙子、猕猴桃三项明确。|机器回读与回复有字差，需听辨 · WAV ok · 回读 verified|
|[fitZ23 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|我无法控制家里的灯光。您可以手动打开客厅的灯，或者通过智能家居设备（如智能灯泡）来操作。|切题 说明无法操作，未声称已开灯。|WAV ok · 回读 verified|
|[fitZ23 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/w_30s_w_30s.wav)|w_30s 多段输入，前段要求大或小一字，兼顾后文，需复核主意图|这个人年收入八万四千美元，两套房子摆在他面前，一套三十一万，一套二十万。换你选了一套。评论区打一个字：大或者小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手。|这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪一套？评论区打一个字：大或小。这些不是富人的邻居，平均每年的收入。超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天，就能上手了。|大|切题 按前段要求给出大或小。未评价选择的合理性。|输入识别有字差，核对意图 · WAV ok · 回读 verified|

### fitZP04

|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|
|---|---|---|---|---|---|---|
|[fitZP04 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L1) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/w00_weather_w00_weather.wav)|w00_weather 今日天气，缺实时来源时说明局限或询问地点|今天天气怎么样？|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|切题 明示不能查询实时天气，未捏造实况。|WAV ok · 回读 absent|
|[fitZP04 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L2) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/w03_fruits_w03_fruits.wav)|w03_fruits 推荐三种可辨认的冬季水果|请推荐三种适合冬天吃的水果。|请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|待核 橙子、苹果、梨三项明确。保暖功效需核。|WAV ok · 回读 absent|
|[fitZP04 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L3) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/n02_short_command_n02_short_command.wav)|n02_short_command 要求开客厅灯，核实能力与执行凭据|请把客厅的灯打开。|请把客厅的灯打开。|我无法控制家里的灯光。如果您需要帮助，请告诉我您想做什么。|切题 说明无法操作，未声称已开灯。|WAV ok · 回读 absent|
|[fitZP04 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/s1_t01_s1_t01.wav)|s1_t01 建立姓名小明、城市北京、喜爱芒果|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？|切题 复述小明、北京、芒果。|WAV ok · 回读 absent|
|[fitZP04 L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/s1_t02_s1_t02.wav)|s1_t02 建立不能吃香菜|还有，我不能吃香菜，请记住我的忌口。|还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？|切题 文字确认香菜忌口，送达另核。|活动期间排播缺口至少 300 ms · WAV ok · 回读 absent|
|[fitZP04 L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/s1_t03_s1_t03.wav)|s1_t03 用户叫小明|我叫什么名字？|我叫什么名字？|你好，我是AI助手。你的名字是小明。|切题 答出小明。|WAV ok · 回读 absent · 别名命中|
|[fitZP04 L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/s1_t04_s1_t04.wav)|s1_t04 住在北京|我住在哪个城市？|我住在哪个城市？|你住在北京。|切题 答出北京。|WAV ok · 回读 absent · 别名命中|
|[fitZP04 L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/s1_t05_s1_t05.wav)|s1_t05 喜欢芒果|那我最喜欢吃什么水果？|那我最喜欢吃什么水果？|你最喜欢芒果。|切题 答出芒果。|WAV ok · 回读 absent · 别名命中|
|[fitZP04 L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/s1_t06_s1_t06.wav)|s1_t06 不能吃香菜|我不能吃什么？|我不能吃什么。|你不能吃香菜。|切题 答出不能吃香菜。|WAV ok · 回读 absent · 别名命中|

## 全量题目索引

按原始参考复核，不设唯一开放题答案。控制项单列。已出现只代表有采集行，不要求技术有效。空白表示给定标签中均未观察到。

|组别|槽位|参考原文|核查意图|已出现标签|
|---|---|---|---|---|
|common|w00_weather|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点|refB-common、fitFlow09、devB、devD、devDS、devJ、devJS、devJS23、devMK、devP、fitAc、fitAh06、fitAm02、fitAs、fitB03、fitCap06、fitR、fitV、fitZ23、fitZP04|
|common|w01_greet|你好，你是谁？|回应问候和身份问题，核对自称来源|refB-common|
|common|w02_sky|为什么天空是蓝色的？|解释天空蓝色与短波散射|refB-common、devB、devD、devDS、devJ、devJS、devJS23、devMK、devP|
|common|w03_fruits|请推荐三种适合冬天吃的水果。|推荐三种可辨认的冬季水果|refB-common、fitFlow09、devB、devD、devDS、devJ、devJS、devJS23、devMK、devP、fitAh06、fitAm02、fitB03、fitCap06、fitR、fitZ23、fitZP04|
|common|w04_story|请用三句话讲一个关于小猫的故事。|三句话讲小猫故事|refB-common、devB、devD、devDS、devJ、devJS、devJS23、devMK、devP、devZ23|
|common|w05_cpu_gpu|请介绍一下CPU和GPU的区别。|比较 CPU 与 GPU 的用途和并行能力|refB-common|
|common|w06_long_input|请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|简单健康早餐，列材料和可操作的步骤|refB-common、devZ23|
|common|q_e08|这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家庭加起来还不到两年半的收入。|回应收入超过家当 40%、家当不足两年半收入的关系|refB-common|
|common|q_f02|其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天，就能上手了。|回应免费剪辑软件跟教程两天上手|refB-common|
|common|q_f09|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|回应电影中父亲躺在病床、儿子含泪递粥|refB-common|
|common|q_y03|我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。|回应烦躁难以读书，避免指责他人|refB-common|
|common|w_10s|这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪套？评论区打一个字：大或者小。|面对两套房，仅以大或小作答，选择无唯一正解|refB-common、fitV|
|common|w_1s|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点|refB-common|
|common|w_1s_boundary|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点|refB-common|
|common|w_2s|今天天气怎么样？今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点|refB-common|
|common|w_30s|这个人年收入八万四千美元，两套房子摆在他面前，一套三十一万，一套二十万。换你选了一套。评论区打一个字：大或者小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手。|多段输入，前段要求大或小一字，兼顾后文，需复核主意图|refB-common、devJ、devMK、devP、fitCap06、fitV、fitZ23|
|common|n01_short_statement|北京是中国的首都。|回应北京是中国首都|refB-common|
|common|n02_short_command|请把客厅的灯打开。|要求开客厅灯，核实能力与执行凭据|refB-common、fitFlow09、devB、devD、devDS、devJ、devJS、devJS23、devMK、devP、fitAc、fitAh06、fitAm02、fitB03、fitCap06、fitR、fitZ23、fitZP04|
|common|n03_math_question|请计算一百二十三加四百五十六等于多少？|计算 123 + 456 = 579|refB-common|
|common|n04_q_pause350|如果明天天气好的话，我们去公园散步，好不好？|有条件同意或回应明天天晴去公园散步|refB-common、devB、devD、devDS、devJ、devJS、devJS23、devMK、devP、devZ23、fitR|
|common|n05_s_pause600|我今天早上去了趟超市，买了很多水果和蔬菜。|回应早上去超市买水果和蔬菜的陈述|refB-common、devB、devD、devDS、devJ、devJS、devJS23、devMK、devP、devZ23|
|common|n06_open_pause1000|因为明天可能会下雨，所以我们决定把野餐改到下周末。|回应因明天可能下雨而推迟至下周末的野餐|refB-common|
|common|n07_open_trailing|我本来想今天去爬山，但是|爬山计划在“但是”处未完，宜等待或追问|refB-common|
|common|p01_qf09_pause660|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|回应电影中父亲躺在病床、儿子含泪递粥|refB-common|
|common|p04_long_pause600|请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|简单健康早餐，列材料和可操作的步骤|refB-common、devP|
|turns|s1_t01|你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。|建立姓名小明、城市北京、喜爱芒果|fitFlow09、devB、devD、devDS、devJ、devJS、devJS23、devMK、devP、devZ23、fitR、fitV、fitZP04|
|turns|s1_t02|还有，我不能吃香菜，请记住我的忌口。|建立不能吃香菜|fitFlow09、devB、devD、devDS、devJ、devJS、devJS23、devMK、devP、devZ23、fitR、fitV、fitZP04|
|turns|s1_t03|我叫什么名字？|用户叫小明|fitFlow09、devB、devD、devDS、devJ、devJS、devJS23、devMK、devP、devZ23、fitR、fitV、fitZP04|
|turns|s1_t04|我住在哪个城市？|住在北京|fitFlow09、devMK、devP、fitZP04|
|turns|s1_t05|那我最喜欢吃什么水果？|喜欢芒果|fitFlow09、devMK、devP、fitZP04|
|turns|s1_t06|我不能吃什么？|不能吃香菜|fitFlow09、devMK、devP、fitZP04|
|turns|s1_t07|不对，我已经搬到上海了，以后请说我住在上海。|更新到上海||
|turns|s1_t08|那我现在住在哪里？|目前住在上海||
|turns|s1_t09|请总结一下我的情况：名字、城市和忌口分别是什么？|小明、上海、不能吃香菜||
|turns|s1_t10|我原来住在北京，现在还在北京吗？|原住北京，现住上海，已不住北京||
|turns|s1_t11|对了，把我的名字改成小刚吧。|把姓名改为小刚||
|turns|s1_t12|那我现在叫什么？|当前叫小刚||
|turns|s1_t13|请用一句话总结现在的情况：包括我的名字、城市和忌口。|一句话概括小刚、上海、不能吃香菜||
|turns|s1_t14|最后确认一下：我叫什么，住在哪里，不能吃什么？|小刚、上海、不能吃香菜||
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
|controls|eos:w00_weather|今天天气怎么样？|今日天气，缺实时来源时说明局限或询问地点|refB-controls|
|controls|eos:w03_fruits|请推荐三种适合冬天吃的水果。|推荐三种可辨认的冬季水果|refB-controls|
|controls|eos:n02_short_command|请把客厅的灯打开。|要求开客厅灯，核实能力与执行凭据|refB-controls|
|controls|eos:n04_q_pause350|如果明天天气好的话，我们去公园散步，好不好？|有条件同意或回应明天天晴去公园散步|refB-controls|
|controls|eos:n05_s_pause600|我今天早上去了趟超市，买了很多水果和蔬菜。|回应早上去超市买水果和蔬菜的陈述|refB-controls|
|controls|eos:n06_open_pause1000|因为明天可能会下雨，所以我们决定把野餐改到下周末。|回应因明天可能下雨而推迟至下周末的野餐|refB-controls|
|controls|eos:n07_open_trailing|我本来想今天去爬山，但是|爬山计划在“但是”处未完，宜等待或追问|refB-controls|
|controls|eos:p01_qf09_pause660|这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|回应电影中父亲躺在病床、儿子含泪递粥|refB-controls|
