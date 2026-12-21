# 第二句软标点门槛试测

严格配对 8 轮，E28 平均更晚播完。相对 R28，播完耗时增加80.17 ms，首声增加6.69 ms，第二句首包减少171.05 ms，首句到第二句断流减少111.59 ms，整轮断流减少60.26 ms。实际读完程度须另看回读。

同输入 8/8，识别相同 8，网页终答相同 8，严格配对 8。两次运行的公共参数和程序指纹匹配情况　是。
回读归档 loaded 

- fitR28 已核 8/8 轮，回读 8 轮，网关 matched，归档错误 无。
- fitE28 已核 8/8 轮，回读 8 轮，网关 matched，归档错误 无。

## 算术与链接

|样本|网页完整|本地算术|目标朗读文本|目标有声且未报失败截尾|同 PCM 回读|判断|
|---|---|---|---|---|---|---|
|[R28 n03_math_question](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/voice.jsonl#L4)|是|是|是|是|[全句吻合](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbEdge28/readback.jsonl#L4)|回读支持完整|
|[R28 w01_greet](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/voice.jsonl#L5)|是|—|是|是|[提示吻合](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbEdge28/readback.jsonl#L5)|回读支持完整|
|[E28 n03_math_question](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/voice.jsonl#L4)|是|是|是|是|[全句吻合](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbEdge28/readback.jsonl#L12)|回读支持完整|
|[E28 w01_greet](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/voice.jsonl#L5)|是|—|是|是|[提示吻合](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbEdge28/readback.jsonl#L13)|回读支持完整|

- [R28 n03_math_question 音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/n03_math_question_n03_math_question.wav)
  - 网页终答　等于五百七十九。
  - TTS 分句　等于五百七十九。
  - 回读　等于五百七十九。

- [R28 w01_greet 音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/w01_greet_w01_greet.wav)
  - 网页终答　你好！我是 MiniCPM 系列模型，由面壁智能（ModelBest）和 OpenBMB 开源社区开发。更多信息请访问 https://github.com/OpenBMB/
  - TTS 分句　你好！ / 我是 MiniCPM 系列模型， / 由面壁智能（ModelBest）和 OpenBMB 开源社区开发。 / 更多信息请访问，链接请看屏幕。
  - 回读　你好，我是Mini CPM系列模型，由面壁智能 Model Best 和 Open BMB 开源社区开发。更多信息，请访问链接，请看屏幕。

- [E28 n03_math_question 音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/n03_math_question_n03_math_question.wav)
  - 网页终答　等于五百七十九。
  - TTS 分句　等于五百七十九。
  - 回读　等于五百七十九。

- [E28 w01_greet 音频](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/w01_greet_w01_greet.wav)
  - 网页终答　你好！我是 MiniCPM 系列模型，由面壁智能（ModelBest）和 OpenBMB 开源社区开发。更多信息请访问 https://github.com/OpenBMB/
  - TTS 分句　你好！ / 我是 MiniCPM 系列模型， / 由面壁智能（ModelBest）和 OpenBMB 开源社区开发。 / 更多信息请访问，链接请看屏幕。
  - 回读　你好，我是Mini CPM系列模型，由面壁智能 Model Best 和 Open BMB 开源社区开发。更多信息，请访问链接，请看屏幕。

## 逐轮比较

双值均按 R28 / E28 排列，单位为 ms。时刻相对输入末包。单句或第二句无包时以横线表示。

|输入|同识别/同终答/严格|分句有变|首声|第二句首包|上一句结束到首包|次句断流|整轮断流|播完|
|---|---|---|---:|---:|---:|---:|---:|---:|
|w00_weather|是/是/是|是|912.83 / 938.32|2037.76 / 1861.94|721.18 / 521.98|304.93 / 103.62|304.93 / 193.46|7377.76 / 7711.78|
|w03_fruits|是/是/是|否|715.99 / 747.75|1917.85 / 1948.83|449.06 / 448.13|0.00 / 0.00|0.00 / 0.00|7140.99 / 7172.75|
|n02_short_command|是/是/是|否|901.26 / 912.95|— / —|— / —|— / —|0.00 / 0.00|2886.26 / 2897.95|
|n03_math_question|是/是/是|否|619.79 / 632.63|— / —|— / —|— / —|0.00 / 0.00|1739.79 / 1752.63|
|w01_greet|是/是/是|否|553.91 / 599.39|1114.29 / 1163.35|337.90 / 338.85|100.38 / 103.96|764.21 / 774.92|10968.12 / 11024.31|
|w06_long_input|是/是/是|是|914.03 / 869.04|1899.65 / 1607.27|449.29 / 201.09|55.62 / 0.00|55.62 / 0.00|51294.65 / 51199.04|
|w_2s|是/是/是|是|898.14 / 888.36|2180.43 / 1809.31|879.20 / 520.55|462.29 / 100.95|462.29 / 191.42|7345.43 / 7704.78|
|p04_long_pause600|是/是/是|是|865.97 / 846.99|1850.83 / 1583.83|449.26 / 202.27|54.86 / 0.00|54.86 / 0.00|51245.83 / 51176.99|

## 分句与重试

|样本|分句数|第二句|次句尝试|首句余量|重试句/额外尝试|失败/截尾/活动不足100|回读|
|---|---:|---|---:|---:|---:|---:|---|
|[R28 w00_weather](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/voice.jsonl#L1)|2|实时天气信息，建议您查看当地天气预报或使用天气应用获取最新数据。|1|436.25|0/0|0/0/0|matched|
|[E28 w00_weather](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/voice.jsonl#L1)|3|实时天气信息，|1|438.36|0/0|0/0/0|matched|
|[R28 w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/voice.jsonl#L2)|3|子、苹果和梨。这些水果富含维生素和水分，|1|527.20|0/0|0/0/0|matched|
|[E28 w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/voice.jsonl#L2)|3|子、苹果和梨。这些水果富含维生素和水分，|1|527.05|0/0|0/0/0|matched|
|[R28 n02_short_command](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/voice.jsonl#L3)|1|—|—|—|0/0|0/0/0|matched|
|[E28 n02_short_command](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/voice.jsonl#L3)|1|—|—|—|0/0|0/0/0|matched|
|[R28 n03_math_question](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/voice.jsonl#L4)|1|—|—|—|0/0|0/0/0|matched|
|[E28 n03_math_question](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/voice.jsonl#L4)|1|—|—|—|0/0|0/0/0|matched|
|[R28 w01_greet](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/voice.jsonl#L5)|4|我是 MiniCPM 系列模型，|1|257.52|[1/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/gw.log#L45)|0/0/0|matched|
|[E28 w01_greet](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/voice.jsonl#L5)|4|我是 MiniCPM 系列模型，|1|254.89|[1/1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/gw.log#L45)|0/0/0|matched|
|[R28 w06_long_input](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/voice.jsonl#L6)|29|早餐其实很简单，关键是选择新鲜食材和简单烹饪方法。|1|413.67|[2/3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/gw.log#L54)|0/0/0|matched|
|[E28 w06_long_input](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/voice.jsonl#L6)|30|早餐其实很简单，|1|412.86|[2/3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/gw.log#L54)|0/0/0|matched|
|[R28 w_2s](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/voice.jsonl#L7)|2|实时天气信息，建议您查看当地天气预报或使用天气应用获取准确数据。|1|436.91|0/0|0/0/0|matched|
|[E28 w_2s](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/voice.jsonl#L7)|3|实时天气信息，|1|439.60|0/0|0/0/0|matched|
|[R28 p04_long_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/voice.jsonl#L8)|29|早餐其实很简单，关键是选择新鲜食材和简单烹饪方法。|1|414.40|[2/3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR28/gw.log#L73)|0/0/0|matched|
|[E28 p04_long_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/voice.jsonl#L8)|30|早餐其实很简单，|1|415.43|[2/3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitE28/gw.log#L73)|0/0/0|matched|

## 同输入

分句 71 / 75，额外尝试 7 / 7，其中第二句额外尝试 0 / 0。失败 0 / 0，截尾 0 / 0，活动不足 100 ms 0 / 0。
每分钟 PCM 断流 745.84 / 522.61 ms。双方有回读 8 轮，按朗读文本计 CER 1.21% / 1.21%。

|指标 ms|对数|R28 均值|E28 均值|配对均差|配对差中位|降低/升高|
|---|---:|---:|---:|---:|---:|---:|
|首包|8|763.99|770.68|6.69|12.27|3/5|
|排播首声|8|797.74|804.43|6.69|12.27|3/5|
|第二句首包|6|1833.47|1662.42|-171.05|-221.41|4/2|
|上一句完成到次句首包|6|547.65|372.14|-175.50|-223.10|5/1|
|上一句余量|6|414.32|414.70|0.37|0.44|3/3|
|首句→次句断流|6|163.01|51.42|-111.59|-55.24|4/1|
|后续句间断流|8|72.13|95.43|23.30|0.00|0/3|
|句内断流|8|10.85|10.98|0.13|0.00|0/1|
|整轮断流|8|205.24|144.98|-60.26|-27.43|4/1|
|终答|8|15682.90|15798.81|115.92|24.13|2/6|
|PCM 长度|8|16510.62|16644.38|133.75|2.50|0/4|
|排播播完|8|17499.85|17580.03|80.17|22.30|2/6|

## 严格配对

分句 71 / 75，额外尝试 7 / 7，其中第二句额外尝试 0 / 0。失败 0 / 0，截尾 0 / 0，活动不足 100 ms 0 / 0。
每分钟 PCM 断流 745.84 / 522.61 ms。双方有回读 8 轮，按朗读文本计 CER 1.21% / 1.21%。

|指标 ms|对数|R28 均值|E28 均值|配对均差|配对差中位|降低/升高|
|---|---:|---:|---:|---:|---:|---:|
|首包|8|763.99|770.68|6.69|12.27|3/5|
|排播首声|8|797.74|804.43|6.69|12.27|3/5|
|第二句首包|6|1833.47|1662.42|-171.05|-221.41|4/2|
|上一句完成到次句首包|6|547.65|372.14|-175.50|-223.10|5/1|
|上一句余量|6|414.32|414.70|0.37|0.44|3/3|
|首句→次句断流|6|163.01|51.42|-111.59|-55.24|4/1|
|后续句间断流|8|72.13|95.43|23.30|0.00|0/3|
|句内断流|8|10.85|10.98|0.13|0.00|0/1|
|整轮断流|8|205.24|144.98|-60.26|-27.43|4/1|
|终答|8|15682.90|15798.81|115.92|24.13|2/6|
|PCM 长度|8|16510.62|16644.38|133.75|2.50|0/4|
|排播播完|8|17499.85|17580.03|80.17|22.30|2/6|

## 严格且分句有变

分句 62 / 66，额外尝试 6 / 6，其中第二句额外尝试 0 / 0。失败 0 / 0，截尾 0 / 0，活动不足 100 ms 0 / 0。
每分钟 PCM 断流 466.55 / 202.67 ms。双方有回读 4 轮，按朗读文本计 CER 1.44% / 1.44%。

|指标 ms|对数|R28 均值|E28 均值|配对均差|配对差中位|降低/升高|
|---|---:|---:|---:|---:|---:|---:|
|首包|4|857.74|845.68|-12.06|-14.38|3/1|
|排播首声|4|897.74|885.68|-12.06|-14.38|3/1|
|第二句首包|4|1992.17|1715.59|-276.58|-279.69|4/0|
|上一句完成到次句首包|4|624.73|361.47|-263.26|-247.60|4/0|
|上一句余量|4|425.31|426.56|1.26|1.57|1/3|
|首句→次句断流|4|219.43|51.14|-168.28|-128.47|4/0|
|后续句间断流|4|0.00|45.08|45.08|44.92|0/2|
|句内断流|4|0.00|0.00|0.00|0.00|0/0|
|整轮断流|4|219.43|96.22|-123.21|-83.55|4/0|
|终答|4|26815.39|27017.90|202.51|161.55|2/2|
|PCM 长度|4|28218.75|28486.25|267.50|212.50|0/4|
|排播播完|4|29315.92|29448.15|132.23|132.59|2/2|

## 严格且分句未变

分句 9 / 9，额外尝试 1 / 1，其中第二句额外尝试 0 / 0。失败 0 / 0，截尾 0 / 0，活动不足 100 ms 0 / 0。
每分钟 PCM 断流 2386.91 / 2420.36 ms。双方有回读 4 轮，按朗读文本计 CER 0.00% / 0.00%。

|指标 ms|对数|R28 均值|E28 均值|配对均差|配对差中位|降低/升高|
|---|---:|---:|---:|---:|---:|---:|
|首包|4|670.24|695.68|25.44|22.30|0/4|
|排播首声|4|697.74|723.18|25.44|22.30|0/4|
|第二句首包|2|1516.07|1556.09|40.02|40.02|0/2|
|上一句完成到次句首包|2|393.48|393.49|0.01|0.01|1/1|
|上一句余量|2|392.36|390.97|-1.39|-1.39|2/0|
|首句→次句断流|2|50.19|51.98|1.79|1.79|0/1|
|后续句间断流|4|144.26|145.79|1.53|0.00|0/1|
|句内断流|4|21.70|21.95|0.26|0.00|0/1|
|整轮断流|4|191.05|193.73|2.68|0.00|0/1|
|终答|4|4550.40|4579.72|29.32|24.13|0/4|
|PCM 长度|4|4802.50|4802.50|0.00|0.00|0/0|
|排播播完|4|5683.79|5711.91|28.12|22.30|0/4|

## 严格且双方无已知音频异常

分句 71 / 75，额外尝试 7 / 7，其中第二句额外尝试 0 / 0。失败 0 / 0，截尾 0 / 0，活动不足 100 ms 0 / 0。
每分钟 PCM 断流 745.84 / 522.61 ms。双方有回读 8 轮，按朗读文本计 CER 1.21% / 1.21%。

|指标 ms|对数|R28 均值|E28 均值|配对均差|配对差中位|降低/升高|
|---|---:|---:|---:|---:|---:|---:|
|首包|8|763.99|770.68|6.69|12.27|3/5|
|排播首声|8|797.74|804.43|6.69|12.27|3/5|
|第二句首包|6|1833.47|1662.42|-171.05|-221.41|4/2|
|上一句完成到次句首包|6|547.65|372.14|-175.50|-223.10|5/1|
|上一句余量|6|414.32|414.70|0.37|0.44|3/3|
|首句→次句断流|6|163.01|51.42|-111.59|-55.24|4/1|
|后续句间断流|8|72.13|95.43|23.30|0.00|0/3|
|句内断流|8|10.85|10.98|0.13|0.00|0/1|
|整轮断流|8|205.24|144.98|-60.26|-27.43|4/1|
|终答|8|15682.90|15798.81|115.92|24.13|2/6|
|PCM 长度|8|16510.62|16644.38|133.75|2.50|0/4|
|排播播完|8|17499.85|17580.03|80.17|22.30|2/6|

## 口径和限制

- 两臂均启用本地算术与链接提示。E28 的第二句软标点门槛从 9 字降至 6 字。固定顺序各跑一次，只有八轮，差异含温度、顺序、文本分词和合成波动，无法单独归因。
- 严格配对要求同输入 ID、输入 SHA-256、完全相同 ASR 和终答，双方网页增量与终答一致，无早发或打断。分句有变按整轮分句列表判断。活动不足 100 ms 含空包。短时长只供筛查。
- 差值为 E28 减 R28。计时以客户端输入末包为零点。排播按 20 ms 启动和断流重启估算，首声为首个 RMS 超过 −40 dBFS 的 10 ms 窗。播完包含尾静音。第二句等待从第一句完成事件起算。断流只计首末活动间队列缺口。余量越高可覆盖越多等待。
- 发音分开核验网页原文、TTS 文本、目标句出声和整段 ASR。算术完整要求“等于五百七十九”或“等于579”，只读出数字单列。链接保留网页 URL，朗读须出现“链接请看屏幕”。回读使用同轮、同波形、同文本且分片和重采样输入摘要可复算的记录。缺回读保留未知，回读吻合也不能替代听检。CER 对照 TTS 朗读文本，网页 URL 不计作朗读缺字。
