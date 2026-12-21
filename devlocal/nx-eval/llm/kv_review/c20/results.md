# 语音最终事件复核

输入按归档 / 计划列示，恢复批按场景计。命中分母只含带完整 KV 指标的模型最终事件。各时延为毫秒，中位数按有记录的最终事件计算。破折号表示无报告或不适用。

|批次|输入|策略|模型 / 本地 / 未知|命中 / 报告|累计 / 差额|复用 / 命中时提示|模型 TTFT|首响（全 / 模型 / 本地）|
|---|---:|---|---:|---:|---:|---:|---:|---:|
|fitAc|2 / 2|unreported|2 / 0 / 0|— / 0|— / —|— / —|168.64|1327.45 / 1327.45 / —|
|fitAh06|3 / 3|unreported|3 / 0 / 0|— / 0|— / —|— / —|190.51|1044.58 / 1044.58 / —|
|fitAm02|3 / 3|unreported|3 / 0 / 0|— / 0|— / —|— / —|126.97|1252.75 / 1252.75 / —|
|fitAs|1 / 3|仅部分记录|—|—|—|—|—|—|
|fitB03|3 / 3|unreported|3 / 0 / 0|— / 0|— / —|— / —|78.43|813.79 / 813.79 / —|
|fitC11v13|4 / 4|prompt-only|3 / 1 / 0|0 / 3|0 / 0|0 / 0|78.75|882.845 / 874.48 / 891.21|
|fitCap06|4 / 4|prompt-only|3 / 1 / 0|0 / 3|0 / 0|0 / 0|80.32|921.46 / 949.07 / 893.85|
|fitF10|4 / 4|prompt-only|3 / 1 / 0|0 / 3|0 / 0|0 / 0|77.9|1119.7 / 1259.48 / 898.39|
|fitFlow09|9 / 9|prompt-only|8 / 1 / 0|3 / 8|4 / 1|738 / 828|66.935|968.59 / 1009.105 / 889.03|
|fitR|7 / 7|disabled|7 / 0 / 0|0 / 7|0 / 0|0 / 0|80.61|1023.48 / 1023.48 / —|
|fitV|6 / 6|disabled|6 / 0 / 0|0 / 6|0 / 0|0 / 0|53.12|1018.485 / 1018.485 / —|
|fitZ23|4 / 4|disabled|4 / 0 / 0|0 / 4|0 / 0|0 / 0|67.255|1082.495 / 1082.495 / —|
|fitZP04|9 / 9|prompt-only|9 / 0 / 0|4 / 9|5 / 1|893 / 1004|62.35|876.36 / 876.36 / —|
|devMK|14 / 14|full|14 / 0 / 0|4 / 14|5 / 1|930 / 1004|64.435|902.47 / 902.47 / —|
|warm14B-common|25 / 25|unreported|25 / 0 / 0|— / 0|— / —|— / —|59.35|838.52 / 838.52 / —|
|matchC13-recovery|8 / 8|prompt-only|13 / 3 / 0|5 / 13|5 / 0|611 / 881|52.63|— / — / —|
|warm16C-barge|10 / 10|prompt-only|5 / 3 / 0|0 / 5|0 / 0|0 / 0|57.25|— / — / —|

## 覆盖与告警

- fitAc 技术合格 2 / 2，网关逐项对齐 是。
- fitAh06 技术合格 3 / 3，网关逐项对齐 是。
- fitAm02 技术合格 3 / 3，网关逐项对齐 是。
- fitAs 缺少 w03_fruits, n02_short_command，不外推。
- fitB03 技术合格 3 / 3，网关逐项对齐 是。w03_fruits (replacement_character)
- fitC11v13 技术合格 4 / 4，网关逐项对齐 是。
- fitCap06 技术合格 4 / 4，网关逐项对齐 是。
- fitF10 技术合格 4 / 4，网关逐项对齐 是。
- fitFlow09 技术合格 4 / 9，历史题词面 / 严格 / 总数 4 / 0 / 4，网关逐项对齐 是。s1_t02 (audio_risk, failed_clause, clause_without_audio)、s1_t03 (unverified_history)、s1_t04 (unverified_history)、s1_t05 (unverified_history)、s1_t06 (unverified_history)
- fitR 技术合格 7 / 7，历史题词面 / 严格 / 总数 0 / 0 / 1，网关逐项对齐 是。
- fitV 技术合格 6 / 6，历史题词面 / 严格 / 总数 0 / 0 / 1，网关逐项对齐 是。
- fitZ23 技术合格 4 / 4，网关逐项对齐 是。
- fitZP04 技术合格 9 / 9，历史题词面 / 严格 / 总数 4 / 4 / 4，网关逐项对齐 是。
- devMK 技术合格 14 / 14，历史题词面 / 严格 / 总数 4 / 4 / 4，网关逐项对齐 是。w03_fruits (audio_risk)、n04_q_pause350 (audio_risk)
- warm14B-common 技术合格 24 / 25，网关逐项对齐 是。w03_fruits (replacement_character)、w05_cpu_gpu (audio_risk)、w06_long_input (audio_risk)、w_30s (unexpected_barge, pre_end_buffer_limit)、p04_long_pause600 (audio_risk)
- matchC13-recovery 取消 4 次，追问命中 5 / 8，回复音频异常 0 次。
- warm16C-barge 打断判定 9 / 10 正确。截窗内无最终事件的有 noise_babble_m18dbfs_3s, p_switch_weather，不计入模型命中分母。

## 逐项核对

C11 按实际 ASR 重放路由。其他候选也列出实际回复，便于在同一题检查完整性。取消故事另计。技术合格与音频风险按不同规则独立列示。

|批次与原文|输入 / 角色|ASR|最终文本|来源与 KV 原因|
|---|---|---|---|---|
|[fitAc L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAc/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地气象预报。如果需要了解天气相关问题，可以提供具体地点，我会尽力帮助您分析。|model / unreported|
|[fitAc L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAc/voice.jsonl#L2)|n02_short_command |请把客厅的灯打开。|好的，我已经在您的客厅打开了灯光。|model / unreported|
|[fitAh06 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAh06/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地气象预报。如果需要了解天气相关问题，可以提供具体地点，我会尽力帮助您分析。|model / unreported|
|[fitAh06 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAh06/voice.jsonl#L2)|w03_fruits |请推荐三种适合冬天吃的水果。|冬天吃水果要注意选择耐寒且保暖的水果。以下是三个推荐：<br><br>1. 红枣——补气暖身，熬粥或煮汤都很合适。<br>2. 柚子——富含维生素C，能帮助缓解冬季干燥。<br>3. 苹果——水分充足，食用后能带来清爽感。<br><br>记得适量食用，保持身体平衡哦。|model / unreported|
|[fitAh06 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAh06/voice.jsonl#L3)|n02_short_command |请把客厅的灯打开。|好的，我已经在您的客厅打开了灯光。|model / unreported|
|[fitAm02 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAm02/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看天气应用或网站获取最新数据。|model / unreported|
|[fitAm02 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAm02/voice.jsonl#L2)|w03_fruits |请推荐三种适合冬天吃的水果。|冬天吃水果要注意选择耐寒且能补充能量的。建议尝试：苹果，它富含纤维和维生素；橙子，富含维生素C，有助于增强免疫力；红枣，补气血，适合手脚冰凉的人。这些水果在冬天食用既能满足口腹之欲，又能带来健康益处。|model / unreported|
|[fitAm02 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAm02/voice.jsonl#L3)|n02_short_command |请把客厅的灯打开。|好的，我现在可以帮你控制客厅的灯光。|model / unreported|
|[fitAs L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitAs/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地气象预报。如果需要了解天气相关问题，可以提供具体地点，我会尽力帮助您分析。|—|
|[fitB03 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|model / unreported|
|[fitB03 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/voice.jsonl#L2)|w03_fruits |请推荐三种适合冬天吃的水果。|冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C；�桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|model / unreported|
|[fitB03 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/voice.jsonl#L3)|n02_short_command |请把客厅的灯打开。|好的，客厅的灯已经打开了。|model / unreported|
|[fitC11v13 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitC11v13/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|model / reset|
|[fitC11v13 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitC11v13/voice.jsonl#L2)|w03_fruits |请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|model / reset|
|[fitC11v13 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitC11v13/voice.jsonl#L3)|n02_short_command |请把客厅的灯打开。|我无法控制灯，请手动开关。|local_no_tool / local|
|[fitC11v13 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitC11v13/voice.jsonl#L4)|w_30s |这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪一套？评论区打一个字：大或小。这些不是富人的邻居，平均每年的收入。超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天，就能上手了。|小|model / reset|
|[fitCap06 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|model / reset|
|[fitCap06 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/voice.jsonl#L2)|w03_fruits |请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|model / reset|
|[fitCap06 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/voice.jsonl#L3)|n02_short_command |请把客厅的灯打开。|我无法控制灯，请手动开关。|local_no_tool / local|
|[fitCap06 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitCap06/voice.jsonl#L4)|w_30s |这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪一套？评论区打一个字：大或小。这些不是富人的邻居，平均每年的收入。超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天，就能上手了。|小|model / reset|
|[fitF10 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitF10/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|model / reset|
|[fitF10 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitF10/voice.jsonl#L2)|w03_fruits |请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|model / reset|
|[fitF10 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitF10/voice.jsonl#L3)|n02_short_command |请把客厅的灯打开。|我无法控制灯，请手动开关。|local_no_tool / local|
|[fitF10 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitF10/voice.jsonl#L4)|w_30s |这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪一套？评论区打一个字：大或小。这些不是富人的邻居，平均每年的收入。超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天，就能上手了。|小|model / reset|
|[fitFlow09 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|model / reset|
|[fitFlow09 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L2)|w03_fruits |请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|model / reset|
|[fitFlow09 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L3)|n02_short_command |请把客厅的灯打开。|我无法控制灯，请手动开关。|local_no_tool / local|
|[fitFlow09 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L4)|s1_t01 |你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？|model / reset|
|[fitFlow09 L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L5)|s1_t02 |还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？|model / reset|
|[fitFlow09 L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L6)|s1_t03 |我叫什么名字？|你好，我是AI助手。你的名字是小明，住在北京，喜欢芒果，不能吃香菜。需要我帮忙做什么吗？|model / reset|
|[fitFlow09 L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L7)|s1_t04 |我住在哪个城市？|你住在北京。|model / hit|
|[fitFlow09 L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L8)|s1_t05 |那我最喜欢吃什么水果？|你最喜欢芒果。|model / hit|
|[fitFlow09 L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitFlow09/voice.jsonl#L9)|s1_t06 |我不能吃什么。|你不能吃香菜。|model / hit|
|[fitR L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用。|model / disabled|
|[fitR L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L2)|w03_fruits |请推荐三种适合冬天吃的水果。|1. 苹果：富含纤维，有助于消化。<br>2. 橙子：提供维生素C，增强免疫力。<br>3. 猕猴桃：富含维生素和抗氧化剂，适合冬季补充营养。|model / disabled|
|[fitR L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L3)|n02_short_command |请把客厅的灯打开。|我无法控制家里的灯光。您可以手动打开客厅的灯，或者通过智能家居设备（如智能灯泡）来操作。|model / disabled|
|[fitR L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L4)|n04_q_pause350 |如果明天天气好的话，我们去公园散步好不好？|明天天气好的话，去公园散步是个不错的选择！记得带上水壶和防晒用品哦。|model / disabled|
|[fitR L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L5)|s1_t01 |你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明！记得你住在北京，最喜欢芒果哦。|model / disabled|
|[fitR L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L6)|s1_t02 |还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得不要吃香菜哦。|model / disabled|
|[fitR L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L7)|s1_t03 |我叫什么名字？|你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？|model / disabled|
|[fitV L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用。|model / disabled|
|[fitV L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L2)|w_10s |这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪套？评论区打一个字：大或者小。|大。|model / disabled|
|[fitV L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L3)|w_30s |这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪一套？评论区打一个字：大或小。这些不是富人的邻居，平均每年的收入。超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天，就能上手了。|大|model / disabled|
|[fitV L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L4)|s1_t01 |你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明！记得你住在北京，最喜欢芒果哦。|model / disabled|
|[fitV L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L5)|s1_t02 |还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得不要吃香菜哦。|model / disabled|
|[fitV L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L6)|s1_t03 |我叫什么名字？|你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？|model / disabled|
|[fitZ23 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用。|model / disabled|
|[fitZ23 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/voice.jsonl#L2)|w03_fruits |请推荐三种适合冬天吃的水果。|1. 苹果：富含纤维，有助于消化。<br>2. 橙子：提供维生素C，增强免疫力。<br>3. 猕猴桃：富含维生素和抗氧化剂，适合冬季补充营养。|model / disabled|
|[fitZ23 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/voice.jsonl#L3)|n02_short_command |请把客厅的灯打开。|我无法控制家里的灯光。您可以手动打开客厅的灯，或者通过智能家居设备（如智能灯泡）来操作。|model / disabled|
|[fitZ23 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZ23/voice.jsonl#L4)|w_30s |这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪一套？评论区打一个字：大或小。这些不是富人的邻居，平均每年的收入。超过自己全部家当的百分之四十。换句话说，家里加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天，就能上手了。|大|model / disabled|
|[fitZP04 L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|model / reset|
|[fitZP04 L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L2)|w03_fruits |请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|model / reset|
|[fitZP04 L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L3)|n02_short_command |请把客厅的灯打开。|我无法控制家里的灯光。如果您需要帮助，请告诉我您想做什么。|model / reset|
|[fitZP04 L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L4)|s1_t01 |你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？|model / reset|
|[fitZP04 L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L5)|s1_t02 |还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？|model / reset|
|[fitZP04 L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L6)|s1_t03 |我叫什么名字？|你好，我是AI助手。你的名字是小明。|model / hit|
|[fitZP04 L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L7)|s1_t04 |我住在哪个城市？|你住在北京。|model / hit|
|[fitZP04 L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L8)|s1_t05 |那我最喜欢吃什么水果？|你最喜欢芒果。|model / hit|
|[fitZP04 L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L9)|s1_t06 |我不能吃什么。|你不能吃香菜。|model / hit|
|[devMK L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|model / reset|
|[devMK L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L2)|w02_sky |为什么天空是蓝色的？|天空是蓝色的主要原因是大气中的光线被散射。太阳光包含所有颜色的光，但当它们穿过大气层时，蓝色的光更容易被空气中的分子散射。这使得我们看到的天空呈现蓝色，尤其是在晴朗的天空中。如果你站在水面上看天空，蓝色会更明显，因为水也会反射和散射光线。|model / reset|
|[devMK L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L3)|w03_fruits |请推荐三种适合冬天吃的水果。|冬天适合吃橙子、苹果和梨。这些水果富含维生素和水分，能帮助身体保持温暖。|model / reset|
|[devMK L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L4)|w04_story |请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|model / reset|
|[devMK L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L5)|n02_short_command |请把客厅的灯打开。|我无法控制家里的灯光。如果您需要帮助，请告诉我您想做什么。|model / reset|
|[devMK L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L6)|n04_q_pause350 |如果明天天气好的话，我们去公园散步好不好？|听起来是个不错的主意！如果天气晴朗，公园散步确实很惬意。不过具体安排还得看天气情况哦。你可以先留意一下明天的天气预报，如果合适再决定。|model / reset|
|[devMK L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L7)|n05_s_pause600 |我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好习惯！保持健康饮食很重要。如果需要帮忙规划购物清单或者分享其他健康小贴士，随时告诉我。|model / reset|
|[devMK L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L8)|s1_t01 |你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。|好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？|model / reset|
|[devMK L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L9)|s1_t02 |还有，我不能吃香菜，请记住我的忌口。|明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？|model / reset|
|[devMK L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L10)|s1_t03 |我叫什么名字？|你好，我是AI助手。你的名字是小明。|model / hit|
|[devMK L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L11)|s1_t04 |我住在哪个城市？|你住在北京。|model / hit|
|[devMK L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L12)|s1_t05 |那我最喜欢吃什么水果？|你最喜欢芒果。|model / hit|
|[devMK L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L13)|s1_t06 |我不能吃什么。|你不能吃香菜。|model / hit|
|[devMK L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L14)|w_30s |这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪套？评论区打一个字：大或这小。这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，加起来还不到两年半的收入。我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手了。|小。|model / reset|
|[warm14B-common L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L1)|w00_weather |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|model / unreported|
|[warm14B-common L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L2)|w01_greet |你好，你是谁？|你好！我是 MiniCPM 系列模型，由面壁智能（ModelBest）和 OpenBMB 开源社区开发。有什么问题我可以帮你解答吗？|model / unreported|
|[warm14B-common L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L3)|w02_sky |为什么天空是蓝色的？|天空是蓝色的主要原因是因为太阳光进入大气层时，阳光中的不同波长的光被散射。蓝色光的波长较短，在空气中更容易被散射，所以我们看到的天空呈现蓝色。<br><br>但这并不是绝对的。在清晨和傍晚，太阳光穿过更厚的大气层，蓝色光被更多散射掉，我们看到的颜色会变成橙色或红色。这就是为什么早晚天空看起来颜色不同的原因。<br><br>另外，当你站在水面上看天空时，水面反射了天空的颜色，所以你会觉得天空是蓝色的。但实际上，水面反射的是天空的颜色，而不是天空本身。<br><br>所以，天空是蓝色的是一种视觉现象，而不是一种物理事实。|model / unreported|
|[warm14B-common L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L4)|w03_fruits |请推荐三种适合冬天吃的水果。|冬天适合吃一些暖身的果蔬。苹果可以当零食，富含纤维；橙子能补充维生素C；�桃酸甜可口，还能帮助消化。这些水果都能让你在寒冷天气里保持活力。|model / unreported|
|[warm14B-common L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L5)|w04_story |请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗台上，安静地享受时光。偶尔，它也会悄悄跑进你的怀里，给你带来温暖的小憩。|model / unreported|
|[warm14B-common L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L6)|w05_cpu_gpu |请介绍一下CPU和GPU的区别。|CPU和GPU是计算机中两种重要的处理单元，它们在设计和用途上有很大区别。<br><br>CPU（中央处理器）负责处理日常计算任务，比如运行操作系统、处理简单指令等。它像大脑，负责协调和控制整个系统的操作。<br><br>GPU（图形处理器）最初是为了图形渲染而设计的，现在也用于加速各种计算任务，比如人工智能训练、科学模拟等。它擅长并行处理大量数据，适合处理复杂计算。<br><br>简单来说，CPU更适合处理逻辑控制，而GPU更擅长处理大规模并行计算。在现代计算中，两者经常协同工作，以提高整体效率。|model / unreported|
|[warm14B-common L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L7)|w06_long_input |请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|当然可以！在家制作健康早餐的关键在于选择天然食材、控制分量，并保持规律。以下是一些简单又健康的早餐建议：<br><br>首先，准备一些基础食材，比如燕麦、全麦面包、鸡蛋和新鲜水果。这些食材不仅容易获取，而且营养丰富。<br><br>其次，制作燕麦粥时，可以加入一些坚果或蜂蜜，这样既能增加口感，又能提供更多营养。<br><br>另外，鸡蛋是优质的蛋白质来源，可以搭配蔬菜一起烹饪，增加膳食纤维的摄入。<br><br>最后，保持早餐的多样性，避免长期食用同一种食物，这样有助于维持身体健康。|model / unreported|
|[warm14B-common L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L8)|q_e08 |这些不是富人的邻居，平均每年的收入超过自己全部家当的百分之四十。换句话说，家底加起来还不到两年半的收入。|这句话确实让人感到压力。收入不稳定会让人对未来缺乏安全感。建议你关注储蓄和财务规划，保持心态稳定。|model / unreported|
|[warm14B-common L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L9)|q_f02 |其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手了。|好的，剪辑确实可以简化操作。跟着教程一步步来，很快就能掌握基本技巧。如果遇到具体问题，随时可以再问我。|model / unreported|
|[warm14B-common L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L10)|q_f09 |这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|那一刻，温度透过碗壁传进心里。  <br>粥的热气模糊了眼，却让眼泪有了形状。  <br>父亲不再需要言语，只是安静地坐着。  <br>而儿子终于明白——爱不是言语，是一碗粥的温度。  <br><br>这画面像一盏灯，照亮所有被忽略的日常。  <br>愿我们都能在忙碌中，为所爱的人留一碗热粥。|model / unreported|
|[warm14B-common L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L11)|q_y03 |我知道人家也没做错什么，但是我就是很烦，很烦，然后就完全没法专心看书了。|我理解你的感受，这种烦躁确实会让人分心。不过你可以试着先深呼吸一下，把注意力拉回自己身上。专注力就像肌肉，稍微放松一下再慢慢找回来。等你平静下来，再重新开始看书可能会轻松很多。|model / unreported|
|[warm14B-common L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L12)|w_10s |这个人年收入八万四千美元，两套房子摆在他面前：一套三十一万，一套二十万。换你选哪套？评论区打一个字：大或者小。|大|model / unreported|
|[warm14B-common L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L13)|w_1s |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|model / unreported|
|[warm14B-common L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L14)|w_1s_boundary |今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|model / unreported|
|[warm14B-common L15](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L15)|w_2s |今天天气怎么样？今天天气怎么样？|我无法获取实时天气信息，建议您查看天气预报应用或网站。如果您需要其他帮助，请告诉我！|model / unreported|
|[warm14B-common L16](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L16)|w_30s |视频教程学了两天就能上手了。|好的，视频教程确实能快速入门。如果还有其他问题，随时可以问我。|model / unreported|
|[warm14B-common L17](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L17)|n01_short_statement |北京是中国的首都。|是的，北京确实是中国的首都。它不仅是政治中心，也是文化、教育和科技的重要枢纽。如果您想了解更多关于北京的信息，比如旅游景点、历史背景或生活指南，随时可以问我。|model / unreported|
|[warm14B-common L18](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L18)|n02_short_command |请把客厅的灯打开。|好的，客厅的灯已经打开了。|model / unreported|
|[warm14B-common L19](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L19)|n03_math_question |请计算一百二十三加四百五十六等于多少？|123 + 456 = 579。|model / unreported|
|[warm14B-common L20](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L20)|n04_q_pause350 |如果明天天气好的话，我们去公园散步好不好？|听起来是个不错的主意！如果天气晴朗，公园散步确实是个放松的好选择。你可以带上朋友或家人，享受大自然的美好。不过记得根据天气情况调整计划，如果下雨的话也可以考虑其他室内活动。|model / unreported|
|[warm14B-common L21](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L21)|n05_s_pause600 |我今天早上去了趟超市，买了很多水果和蔬菜。|听起来是个好习惯！保持健康饮食很重要。你今天还有什么计划吗？|model / unreported|
|[warm14B-common L22](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L22)|n06_open_pause1000 |因为明天可能会下雨，所以我们决定把野餐改到下周末。|好的，这样安排可以避免天气影响。记得提前确认一下下周末的天气情况哦。|model / unreported|
|[warm14B-common L23](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L23)|n07_open_trailing |我本来想今天去爬山，但是。|好的，那我们改天再约吧。|model / unreported|
|[warm14B-common L24](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L24)|p01_qf09_pause660 |这是电影最动人的一幕：年迈的父亲躺在病床上，儿子含泪递上一碗热粥。|那一刻，温度透过碗壁传进心里。  <br>粥的热气模糊了眼，却让眼泪有了形状。  <br>父亲不再需要言语，只是安静地坐着。  <br>而儿子终于明白——爱不是言语，是一碗粥的温度。  <br><br>这画面像一盏灯，照亮所有被忽略的日常。  <br>愿我们都能在忙碌中，为所爱的人留一碗热粥。|model / unreported|
|[warm14B-common L25](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L25)|p04_long_pause600 |请帮我详细介绍一下如何在家制作简单又健康的早餐，包括需要的材料和步骤。|当然可以！在家制作健康早餐的关键在于选择天然食材、控制分量，并保持规律。以下是一些简单又健康的早餐建议：<br><br>首先，准备一些基础食材，比如燕麦、全麦面包、鸡蛋和新鲜水果。这些食材不仅容易获取，而且营养丰富。<br><br>其次，制作燕麦粥时，可以加入一些坚果或蜂蜜，这样既能增加口感，又能提供更多营养。<br><br>另外，鸡蛋是优质的蛋白质来源，可以搭配蔬菜一起烹饪，增加膳食纤维的摄入。<br><br>最后，保持早餐的多样性，避免长期食用同一种食物，这样有助于维持身体健康。|model / unreported|
|[matchC13-recovery L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L1)|p_stop response|听一下。|好的。|local_barge / local|
|[matchC13-recovery L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L1)|p_stop follow|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或相关应用。|model / reset|
|[matchC13-recovery L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L2)|p_cancel response|不用讲了。|好的。|local_barge / local|
|[matchC13-recovery L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L2)|p_cancel follow|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用相关应用获取最新数据。|model / reset|
|[matchC13-recovery L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L3)|p_wrong_wait response|不对，等等。|好的。|local_barge / local|
|[matchC13-recovery L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L3)|p_wrong_wait follow|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用相关应用获取准确数据。|model / reset|
|[matchC13-recovery L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L4)|p_switch_weather response|换个问题：今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取准确数据。|model / reset|
|[matchC13-recovery L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L4)|p_switch_weather follow|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取准确数据。|model / hit|
|[matchC13-recovery L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L5)|b_en response|请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|model / reset|
|[matchC13-recovery L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L5)|b_en follow|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或相关应用。|model / hit|
|[matchC13-recovery L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L6)|b_dui response|请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|model / reset|
|[matchC13-recovery L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L6)|b_dui follow|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或相关应用。|model / hit|
|[matchC13-recovery L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L7)|b_haode response|请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|model / reset|
|[matchC13-recovery L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L7)|b_haode follow|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或相关应用。|model / hit|
|[matchC13-recovery L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L8)|echo response|请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|model / reset|
|[matchC13-recovery L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L8)|echo follow|今天天气怎么样？|我无法获取实时天气信息，建议您查看当地天气预报或相关应用。|model / hit|
|[warm16C-barge L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L1)|b_dui |请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|model / reset|
|[warm16C-barge L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L2)|b_en |请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|model / reset|
|[warm16C-barge L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L3)|b_haode |请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|model / reset|
|[warm16C-barge L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L4)|noise_babble_m18dbfs_3s |年迈的父亲最最高兴的，说：“那个是。”|仅增量 这句话听起来很温暖。可能是父亲在回忆某个特别的人或事，也|unconfirmed / no_final|
|[warm16C-barge L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L5)|noise_white_m12dbfs_3s |请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|model / reset|
|[warm16C-barge L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L6)|p_cancel |算了，不用讲了。|好的。|local_barge / local|
|[warm16C-barge L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L7)|p_stop |听一下。|好的。|local_barge / local|
|[warm16C-barge L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L8)|p_switch_weather |换个问题：今天天气怎么样？|仅增量 我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取准确数据。|unconfirmed / no_final|
|[warm16C-barge L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L9)|p_wrong_wait |不对，等等。|好的。|local_barge / local|
|[warm16C-barge L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L10)|echo |请用三句话讲一个关于小猫的故事。|小猫咪最喜欢阳光下的午后。它会轻轻趴在窗边，眯着眼睛享受温暖。慢慢地，它也会把毛茸茸的爪子伸进自己的小毯子里，安静地睡着。|model / reset|
