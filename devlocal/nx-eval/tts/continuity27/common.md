# 常规语音集逐句连续性复核

归档和时序核验通过。语音质量问题见下表。

- `warm14B-common` · 网关日志 matched · 缺行 0 · 归档错误 无
- `warm17C-common` · 网关日志 matched · 缺行 0 · 归档错误 无
- 回读来源按整段 PCM 和原文核验。rbB25、rbCap06、rbFlow09、rbP、rbZ23、rbD

按用例 ID 和输入 SHA-256 配对 25/25，其中识别原文相同 24，回复全文相同 4，整段 PCM 相同 1。同输入、同序号、同原文分句共 19 个，PCM 相同 13 个。分句长度及内容不同，不能据总耗时归因于单项改动。

|范围|轮/独立输入/独立输出|句数|重试句/额外尝试|截尾/失败|无包/零活动/非零不足100|可用回读|有断流轮/次数|单次超500|纯静音/排播静音超500轮|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|B 全部|25/24/21|196|13/14|3/0|0/0/2|24|22/49|10|0/8|
|C11 全部|25/24/21|154|16/30|1/1|1/1/0|7|17/24|6|0/6|
|B 双方无打断|24/23/20|192|13/14|3/0|0/0/2|24|21/48|10|0/8|
|C11 双方无打断|24/23/20|153|16/30|1/1|1/1/0|6|17/24|6|0/6|

|范围|PCM 秒|断流总 ms|每分钟 PCM 的断流 ms|首句→第二句|后续句间|句内|进入重试句|截尾后|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|B 全部|308.48|15978.74|3107.90|5681.17|6650.52|3647.05|9501.09|1981.22|
|C11 全部|282.38|9309.45|1978.07|6682.92|2265.78|360.75|6040.41|674.00|
|B 双方无打断|303.58|15810.67|3124.79|5681.17|6650.52|3478.98|9501.09|1981.22|
|C11 双方无打断|281.91|9309.45|1981.37|6682.92|2265.78|360.75|6040.41|674.00|

首句到第二句、后续句间与句内三栏互斥。最后两栏是重叠条件，关联时长不能当作可消除的时延。双方无打断按相同输入成对排除早发或被打断的轮次。

## 逐句异常与重试

序号从 1 开始。前两列链接原始事件和波形，网关栏链接第一条相关日志。音频、活动、最大缺包间隔均为 ms。

|轮次|句序|文字|标记|音频/活动|尝试|最大断流|网关|同 PCM 回读删除字符|
|---|---:|---|---|---:|---:|---:|---|---|
|[C11 w01_greet](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L2)|[3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/w01_greet_w01_greet.wav)|由面壁智能（ModelBest）和 OpenBMB 开源社区开发。|重试|4370/3490|2|576.55|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L21)|无准入回读|
|[C11 w01_greet](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L2)|[5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/w01_greet_w01_greet.wav)|//github.com/OpenBMB/|失败、重试、无活动|0/0|5|—|[no_speech_onset](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L22)|无准入回读|
|[C11 w02_sky](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L3)|[1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/w02_sky_w02_sky.wav)|天空是蓝色的|重试|1030/875|4|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L34)|无准入回读|
|[C11 w05_cpu_gpu](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L6)|[9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/w05_cpu_gpu_w05_cpu_gpu.wav)|GPU（图形处理器）最初是为了加速图形渲染而设计的，|重试|3600/3275|2|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L62)|无准入回读|
|[C11 w05_cpu_gpu](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L6)|[11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/w05_cpu_gpu_w05_cpu_gpu.wav)|比如深度学习、人工智能和科学模拟。|重试|2975/2580|4|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L63)|无准入回读|
|[C11 w05_cpu_gpu](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L6)|[12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/w05_cpu_gpu_w05_cpu_gpu.wav)|它擅长同时处理大量数据，|重试|1935/1585|2|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L66)|无准入回读|
|[C11 w06_long_input](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L7)|[21](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/w06_long_input_w06_long_input.wav)|4. 蔬菜沙拉配蛋白质|重试|1525/1320|2|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L75)|无准入回读|
|[C11 w06_long_input](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L7)|[24](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/w06_long_input_w06_long_input.wav)|- 步骤：洗净切好蔬菜，|重试|1985/1530|3|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L76)|无准入回读|
|[C11 q_f09](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L10)|[2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/q_f09_q_f09.wav)|让人动容。那种无声的温暖，|重试|1950/1625|4|1974.71|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L102)|无准入回读|
|[C11 q_y03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L11)|[4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/q_y03_q_y03.wav)|把注意力拉回到书上。|重试|1405/1255|2|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L113)|无准入回读|
|[C11 q_y03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L11)|[7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/q_y03_q_y03.wav)|慢慢来就好。|重试|840/700|2|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L114)|无准入回读|
|[C11 n04_q_pause350](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L20)|[2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/n04_q_pause350_n04_q_pause350.wav)|不错的主意！如果天气晴朗，|截尾、重试、每汉字活动过短|960/710|2|647.68|[silence_stall](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L187)|无准入回读|
|[C11 n04_q_pause350](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L20)|[3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/n04_q_pause350_n04_q_pause350.wav)|公园散步确实很惬意。|断流|1630/1465|1|674.00|—|无准入回读|
|[C11 n07_open_trailing](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L23)|[3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/n07_open_trailing_n07_open_trailing.wav)|你想做什么活动呢？|重试|1175/1065|3|858.81|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L213)|无准入回读|
|[C11 p01_qf09_pause660](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L24)|[2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/p01_qf09_pause660_p01_qf09_pause660.wav)|让人动容。那种无声的温暖，|重试|1950/1625|4|1982.66|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L223)|无准入回读|
|[C11 p04_long_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L25)|[21](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/p04_long_pause600_p04_long_pause600.wav)|4. 蔬菜沙拉配蛋白质|重试|1525/1320|2|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L234)|无准入回读|
|[C11 p04_long_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L25)|[24](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/p04_long_pause600_p04_long_pause600.wav)|- 步骤：洗净切好蔬菜，|重试|1985/1530|3|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L235)|无准入回读|
|[B w01_greet](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L2)|[3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/w01_greet_w01_greet.wav)|由面壁智能（ModelBest）和 OpenBMB 开源社区开发。|重试|4370/3490|2|1065.65|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L19)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L2)|
|[B w01_greet](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L2)|[4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/w01_greet_w01_greet.wav)|有什么问题我可以帮你解答吗？|重试|2175/1715|2|418.60|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L20)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L2)|
|[B w02_sky](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L3)|[14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/w02_sky_w02_sky.wav)|当你站在水面上看天空时，|重试|2130/1815|2|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L28)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L2)|
|[B w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L4)|[3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/w03_fruits_w03_fruits.wav)|苹果可以当零食，|重试|1360/1100|2|784.35|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L36)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L3)|
|[B w04_story](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L5)|[4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/w04_story_w04_story.wav)|安静地享受时光。|重试|1360/1210|2|744.51|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L44)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L4)|
|[B w05_cpu_gpu](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L6)|[12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/w05_cpu_gpu_w05_cpu_gpu.wav)|科学模拟等。它擅长并行处理大量数据，|截尾、每汉字活动过短、回读缺段|875/790|1|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L52)|[它擅长并行处理大量数据](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L6)|
|[B w06_long_input](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L7)|[4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/w06_long_input_w06_long_input.wav)|并保持规律。以下是一些简单又健康的早餐建议：|重试|3365/2985|2|763.37|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L60)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L7)|
|[B w06_long_input](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L7)|[5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/w06_long_input_w06_long_input.wav)|首先，|截尾、活动不足100、回读缺段|10/10|1|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L61)|[首先](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L7)|
|[B w06_long_input](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L7)|[6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/w06_long_input_w06_long_input.wav)|准备一些基础食材，|断流|1440/1260|1|987.72|—|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L7)|
|[B q_f09](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L10)|[1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/q_f09_q_f09.wav)|那一刻，|重试|720/545|2|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L82)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L10)|
|[B q_f09](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L10)|[2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/q_f09_q_f09.wav)|温度透过碗壁传进心里。|重试|1815/1660|2|1334.33|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L84)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L10)|
|[B q_y03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L11)|[2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/q_y03_q_y03.wav)|你的感受，|重试|720/515|3|2161.95|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L92)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L11)|
|[B n01_short_statement](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L17)|[8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/n01_short_statement_n01_short_statement.wav)|历史背景或生活指南，|重试|2055/1500|2|118.62|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L138)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L17)|
|[B p01_qf09_pause660](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L24)|[1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/p01_qf09_pause660_p01_qf09_pause660.wav)|那一刻，|重试|720/545|2|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L187)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L10)|
|[B p01_qf09_pause660](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L24)|[2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/p01_qf09_pause660_p01_qf09_pause660.wav)|温度透过碗壁传进心里。|重试|1815/1660|2|1335.51|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L189)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L10)|
|[B p04_long_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L25)|[4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/p04_long_pause600_p04_long_pause600.wav)|并保持规律。以下是一些简单又健康的早餐建议：|重试|3365/2985|2|774.20|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L197)|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L7)|
|[B p04_long_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L25)|[5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/p04_long_pause600_p04_long_pause600.wav)|首先，|截尾、活动不足100、回读缺段|10/10|1|0.00|[日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L198)|[首先](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L7)|
|[B p04_long_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L25)|[6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/p04_long_pause600_p04_long_pause600.wav)|准备一些基础食材，|断流|1440/1260|1|993.50|—|[未见删除](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L7)|

## 逐轮对照

同一行内 B 在前、C11 在后。缺口仅计有声音频范围内的排播断流，时长单位 ms。

|输入|同识别/同回复|双方无早发打断|句数|同序同文句数|断流 B / C11|最大排播静音 B / C11|
|---|---|---|---:|---:|---:|---:|
|w00_weather|是/是|是|3/2|1|244.81 / 298.26|307.28 / 378.26|
|w01_greet|是/否|是|4/5|3|2093.74 / 765.68|1145.65 / 656.55|
|w02_sky|是/否|是|22/9|0|95.52 / 78.16|320.00 / 230.00|
|w03_fruits|是/否|是|7/3|0|906.14 / 0.00|814.35 / 200.00|
|w04_story|是/否|是|6/5|0|891.19 / 278.27|844.51 / 328.27|
|w05_cpu_gpu|是/否|是|19/17|2|0.00 / 68.44|190.00 / 370.00|
|w06_long_input|是/否|是|24/29|0|1868.41 / 50.08|987.72 / 340.00|
|q_e08|是/否|是|4/5|0|244.15 / 0.00|333.13 / 310.00|
|q_f02|是/否|是|6/5|1|142.35 / 0.00|143.68 / 100.00|
|q_f09|是/否|是|12/3|0|1533.45 / 2051.15|1414.33 / 2014.71|
|q_y03|是/否|是|9/7|1|2455.74 / 105.05|2271.95 / 245.05|
|w_10s|是/是|是|1/1|1|0.00 / 0.00|0.00 / 0.00|
|w_1s|是/是|是|3/2|1|242.62 / 299.58|306.17 / 379.58|
|w_1s_boundary|是/是|是|3/2|1|241.66 / 302.33|306.27 / 382.33|
|w_2s|是/否|是|5/2|1|129.31 / 459.15|310.00 / 569.15|
|w_30s|否/否|否|4/1|0|168.07 / 0.00|448.07 / 0.00|
|n01_short_statement|是/否|是|9/4|3|279.74 / 53.08|340.00 / 220.00|
|n02_short_command|是/否|是|2/1|0|255.11 / 0.00|425.11 / 180.00|
|n03_math_question|是/否|是|2/2|0|288.43 / 0.00|458.43 / 60.00|
|n04_q_pause350|是/否|是|7/6|2|334.79 / 1419.94|276.47 / 884.00|
|n05_s_pause600|是/否|是|3/4|0|38.61 / 109.88|180.00 / 180.00|
|n06_open_pause1000|是/否|是|3/4|1|112.07 / 0.00|397.56 / 180.00|
|n07_open_trailing|是/否|是|2/3|1|0.00 / 858.81|80.00 / 968.81|
|p01_qf09_pause660|是/否|是|12/3|0|1532.77 / 2059.43|1415.51 / 2022.66|
|p04_long_pause600|是/否|是|24/29|0|1880.06 / 52.16|993.50 / 340.00|

## 口径

- 网关每个 `tts_clause` 的序号、采样率、包边界、时刻、字节数及活动时长须与 24 kHz 单声道 PCM 对齐。按 5 ms 整窗 RMS 超过 −40 dBFS 复算活动。无包属于零活动。少于 100 ms 或至少四个汉字且每字活动不足 70 ms 仅供筛查。失败末句没有 PCM 时保留失败事件，并仅用已发包重建排播，不把终答等待计作中途断音。
- 以完整 10 ms 窗检查同阈值活动。包到达晚于预计队列尾时，按客户端重启加 20 ms。首末活动间的缺包空档为断流，排播静音还包括 PCM 自带静音。估算不含真实扬声器或回声路径。
- 回读只接收整段 PCM 哈希、长度、原回复均匹配且完整分片正常结束的非排除记录。逐句标注来自整段 ASR 和分句文字的编辑距离对齐，未做声学强制对齐。缺少回读保留未知。单靠回读删除、语速、重试次数或截尾标志都不能定位真实漏读字符。
- 每个重试句只计一次，额外尝试为尝试总数减一。网关日志按连接次序、句序和尝试号交叉核验。终答原文与合并分句文本的规范化一致性另见逐条 JSON。
