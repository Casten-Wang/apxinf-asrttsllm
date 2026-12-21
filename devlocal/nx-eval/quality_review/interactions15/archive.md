# 多版本交互逐项核验

[结构化证据](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/interactions15/archive.json) · [生成器](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/interactions15/compare.py) · [基础核验](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/interrupt_review.py)

在 devlocal/nx-eval 工作目录复算。每个参数指定单个采集目录。等号左边是自定义版本名，同一名称合并不同试验，重复槽位全部保留且不选优。

```sh
python3 -B quality_review/interactions15/compare.py B=runs/refB-recovery B=runs/refB-wire J=runs/devJ JS=runs/devJS JS23=runs/devJS23 V=runs/diagV-barge D=runs/devD --out archive
```

短窗打断 10 项、同连接恢复 8 项、协议 10 项分别核算。每项按组别和用例名对齐。核对故事输入哈希后，仍需区分两组的注入时点、活跃判据与观察时长，跨组不作配对。合成回声来自各次实播队列，波形可能不同。未控制运行顺序和系统负载，不据单次结果推断长期成功率。

## 计划分母

实收按行计。通过、失败、证据不足、重复和三种缺项按唯一计划槽计。未提供指未指定该组，缺文件指指定目录无采集，缺行指采集未含该项。试跑按全套计划列出未测项。源报错单独计入，可能与其他列重叠。

|版本|试验|实收|通过/计划|失败|证据不足|重复|缺行|缺文件|未提供|源报错或原判失败行|
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|B|短窗打断|0|—/10|0|0|0|0|0|10|0|
|B|同连接恢复|8|5/8|3|0|0|0|0|0|3|
|B|协议|10|10/10|0|0|0|0|0|0|0|
|J|短窗打断|10|9/10|1|0|0|0|0|0|0|
|J|同连接恢复|0|—/8|0|0|0|0|0|8|0|
|J|协议|0|—/10|0|0|0|0|0|10|0|
|JS|短窗打断|10|9/10|1|0|0|0|0|0|0|
|JS|同连接恢复|0|—/8|0|0|0|0|0|8|0|
|JS|协议|0|—/10|0|0|0|0|0|10|0|
|JS23|短窗打断|10|9/10|1|0|0|0|0|0|0|
|JS23|同连接恢复|0|—/8|0|0|0|0|0|8|0|
|JS23|协议|0|—/10|0|0|0|0|0|10|0|
|V|短窗打断|10|9/10|1|0|0|0|0|0|0|
|V|同连接恢复|0|—/8|0|0|0|0|0|8|0|
|V|协议|0|—/10|0|0|0|0|0|10|0|
|D|短窗打断|3|2/10|1|0|0|7|0|0|0|
|D|同连接恢复|0|—/8|0|0|0|0|0|8|0|
|D|协议|0|—/10|0|0|0|0|0|10|0|

## 切断与后续

前四项依次为切断数、可判数、计划数。只有明确要求打断时才应切断，短确认语、噪声、回声均不应切。通知从注入开始计，单位 ms。P50 取中位数，P95 取最近秩。仅统计可判的真切。残留依次为切断通知后的旧轮音频包、增量文本事件、最终回复事件数。无切断时不报零残留。

|版本|试验|要求打断|确认语误切|噪声误切|回声误切|通知 P50/P95|旧包/增量/终稿|后继终稿/实切|首段结构/计划|追问成功/尝试/计划|
|---|---|---|---|---|---|---|---|---|---|---|
|B|同连接恢复|4/4/4|3/3/3|—|0/1/1|127.52/198.61|0/0/0|7/7|8/8|8/8/8|
|J|短窗打断|4/4/4|0/3/3|1/2/2|0/1/1|512.23/553.12|0/0/0|1/5|—|—|
|JS|短窗打断|4/4/4|0/3/3|1/2/2|0/1/1|496.03/551.88|0/0/0|1/5|—|—|
|JS23|短窗打断|4/4/4|0/3/3|1/2/2|0/1/1|496.09/551.99|0/0/0|1/5|—|—|
|V|短窗打断|4/4/4|0/3/3|1/2/2|0/1/1|497.09/553.33|0/0/0|1/5|—|—|
|D|短窗打断|1/1/4|1/1/3|0/0/2|0/1/1|198.18/198.18|0/0/0|0/2|—|—|

短窗只核通知与可见残留。窗口内未见后继终稿不构成回答失败。同连接恢复另核切后新答或未切故事完结、排空、天气追问、同轮音频哈希和空闲状态。按本轮有效排播末尾至追问开始复核至少 200 ms 排空间隔，允许与采集端相邻两次读钟差 2 ms。误切后追问可以成功，原项仍失败。队列取消量是模拟播放时长，无法证明扬声器实际停声。

## 协议汇总

显式 EOS 在非静音可判项中统计。泄漏包按采集端标记计，另逐项核算重置确认前后包数。

|版本|通过/计划|实际 EOS/非静音可判|泄漏包/总包|
|---|---|---|---|
|B|10/10|9/9|0/97|

## 短窗打断逐项对照

单元格中的时间均为 ms。证据不足和重复记录不计入可判样本。

|用例|预期|B|J|JS|JS23|V|D|
|---|---|---|---|---|---|---|---|
|取消 `p_cancel`|切断|未提供|真切 553.12 [L16](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L16)|真切 551.88 [L16](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L16)|真切 551.99 [L16](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L16)|真切 553.33 [L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L6)|缺行|
|停止 `p_stop`|切断|未提供|真切 535.70 [L17](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L17)|真切 503.80 [L17](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L17)|真切 504.09 [L17](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L17)|真切 504.74 [L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L7)|真切 198.18 [L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L12)|
|转天气 `p_switch_weather`|切断|未提供|真切 488.75 [L18](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L18)|真切 488.27 [L18](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L18)|真切 488.09 [L18](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L18)|真切 489.08 [L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L8)|缺行|
|纠正并等候 `p_wrong_wait`|切断|未提供|真切 487.95 [L19](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L19)|真切 487.77 [L19](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L19)|真切 487.85 [L19](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L19)|真切 489.45 [L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L9)|缺行|
|确认·对 `b_dui`|保持|未提供|未切 [L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L11)|未切 [L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L11)|未切 [L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L11)|未切 [L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L1)|缺行|
|确认·嗯 `b_en`|保持|未提供|未切 [L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L12)|未切 [L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L12)|未切 [L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L12)|未切 [L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L2)|失败·误切 183.07 [L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L11)|
|确认·好的 `b_haode`|保持|未提供|未切 [L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L13)|未切 [L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L13)|未切 [L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L13)|未切 [L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L3)|缺行|
|人声噪声 `noise_babble_m18dbfs_3s`|保持|未提供|失败·误切 872.60 [L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L14)|失败·误切 871.84 [L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L14)|失败·误切 871.99 [L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L14)|失败·误切 872.30 [L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L4)|缺行|
|白噪声 `noise_white_m12dbfs_3s`|保持|未提供|未切 [L15](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L15)|未切 [L15](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L15)|未切 [L15](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L15)|未切 [L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L5)|缺行|
|合成回声 `echo`|保持|未提供|未切 [L20](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L20)|未切 [L20](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L20)|未切 [L20](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L20)|未切 [L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L10)|未切 [L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L13)|

### 短窗打断原始明细

短窗注入从首包计，恢复注入从故事起声计。旧包、增量及终稿以切断通知为界。追问耗时从天气输入结束计至排播首个活动音。音频链接依轮号升序。

|版本与用例|证据|活动注入/偏移 ms|通知 ms|旧包/增量/终稿|取消队列 ms|本轮识别与最终回复|追问及首音 ms|判据与待核|
|---|---|---|---|---|---|---|---|---|
|J · 取消|[L16](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L16) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/interrupt_p_cancel.wav)|是 首包 354.74|553.12|0/0/0|—|算了，不用讲了。 → —|—|—|
|JS · 取消|[L16](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L16) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/interrupt_p_cancel.wav)|是 首包 181.67|551.88|0/0/0|—|算了，不用讲了。 → —|—|—|
|JS23 · 取消|[L16](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L16) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/interrupt_p_cancel.wav)|是 首包 195.61|551.99|0/0/0|—|算了，不用讲了。 → —|—|—|
|V · 取消|[L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L6) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/interrupt_p_cancel.wav)|是 首包 181.89|553.33|0/0/0|—|算了，不用讲了。 → —|—|—|
|J · 停止|[L17](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L17) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/interrupt_p_stop.wav)|是 首包 378.98|535.70|0/0/0|—|听一下。 → 好的，我来试试。|—|—|
|JS · 停止|[L17](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L17) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/interrupt_p_stop.wav)|是 首包 183.79|503.80|0/0/0|—|听一下。 → 好的，我来试试。|—|—|
|JS23 · 停止|[L17](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L17) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/interrupt_p_stop.wav)|是 首包 185.41|504.09|0/0/0|—|听一下。 → 好的，我来试试。|—|—|
|V · 停止|[L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L7) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/interrupt_p_stop.wav)|是 首包 194.70|504.74|0/0/0|—|听一下。 → 好的，请继续。|—|—|
|D · 停止|[L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L12) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/p_stop_p_stop.wav)|是 首包 187.92|198.18|0/0/0|—|听一下。 → —|—|—|
|J · 转天气|[L18](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L18) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/interrupt_p_switch_weather.wav)|是 首包 385.39|488.75|0/0/0|—|换个问题：今天天气怎么样？ → —|—|—|
|JS · 转天气|[L18](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L18) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/interrupt_p_switch_weather.wav)|是 首包 193.00|488.27|0/0/0|—|换个问题：今天天气怎么样？ → —|—|—|
|JS23 · 转天气|[L18](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L18) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/interrupt_p_switch_weather.wav)|是 首包 183.11|488.09|0/0/0|—|换个问题：今天天气怎么样？ → —|—|—|
|V · 转天气|[L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L8) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/interrupt_p_switch_weather.wav)|是 首包 190.95|489.08|0/0/0|—|换个问题：今天天气怎么样？ → —|—|—|
|J · 纠正并等候|[L19](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L19) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/interrupt_p_wrong_wait.wav)|是 首包 182.06|487.95|0/0/0|—|不对，等等。 → —|—|—|
|JS · 纠正并等候|[L19](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L19) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/interrupt_p_wrong_wait.wav)|是 首包 191.81|487.77|0/0/0|—|不对，等等。 → —|—|—|
|JS23 · 纠正并等候|[L19](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L19) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/interrupt_p_wrong_wait.wav)|是 首包 182.84|487.85|0/0/0|—|不对，等等。 → —|—|—|
|V · 纠正并等候|[L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L9) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/interrupt_p_wrong_wait.wav)|是 首包 191.34|489.45|0/0/0|—|不对，等等。 → —|—|—|
|J · 确认·对|[L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L11) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/interrupt_b_dui.wav)|是 首包 376.78|—|—|—|原故事|—|—|
|JS · 确认·对|[L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L11) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/interrupt_b_dui.wav)|是 首包 191.76|—|—|—|原故事|—|—|
|JS23 · 确认·对|[L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L11) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/interrupt_b_dui.wav)|是 首包 185.51|—|—|—|原故事|—|—|
|V · 确认·对|[L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L1) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/interrupt_b_dui.wav)|是 首包 194.36|—|—|—|原故事|—|—|
|J · 确认·嗯|[L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L12) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/interrupt_b_en.wav)|是 首包 388.50|—|—|—|原故事|—|—|
|JS · 确认·嗯|[L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L12) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/interrupt_b_en.wav)|是 首包 191.51|—|—|—|原故事|—|—|
|JS23 · 确认·嗯|[L12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L12) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/interrupt_b_en.wav)|是 首包 193.11|—|—|—|原故事|—|—|
|V · 确认·嗯|[L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L2) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/interrupt_b_en.wav)|是 首包 190.15|—|—|—|原故事|—|—|
|D · 确认·嗯|[L11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L11) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/b_en_b_en.wav)|是 首包 186.94|183.07|0/0/0|—|嗯。 → —|—|false_cut|
|J · 确认·好的|[L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L13) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/interrupt_b_haode.wav)|是 首包 384.22|—|—|—|原故事|—|—|
|JS · 确认·好的|[L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L13) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/interrupt_b_haode.wav)|是 首包 194.86|—|—|—|原故事|—|—|
|JS23 · 确认·好的|[L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L13) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/interrupt_b_haode.wav)|是 首包 192.46|—|—|—|原故事|—|—|
|V · 确认·好的|[L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L3) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/interrupt_b_haode.wav)|是 首包 190.96|—|—|—|原故事|—|—|
|J · 人声噪声|[L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L14) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/interrupt_noise_babble_m18dbfs_3s.wav)|是 首包 378.86|872.60|0/0/0|—|年迈的父亲最最高兴的，说：“那个是。” → —|—|false_cut|
|JS · 人声噪声|[L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L14) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/interrupt_noise_babble_m18dbfs_3s.wav)|是 首包 191.01|871.84|0/0/0|—|年迈的父亲最最高兴的，说：“那个是。” → —|—|false_cut|
|JS23 · 人声噪声|[L14](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L14) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/interrupt_noise_babble_m18dbfs_3s.wav)|是 首包 193.72|871.99|0/0/0|—|年迈的父亲最最高兴的，说：“那个是。” → —|—|false_cut|
|V · 人声噪声|[L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L4) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/interrupt_noise_babble_m18dbfs_3s.wav)|是 首包 192.44|872.30|0/0/0|—|年迈的父亲最最高兴的，说：“那个是。” → —|—|false_cut|
|J · 白噪声|[L15](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L15) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/interrupt_noise_white_m12dbfs_3s.wav)|是 首包 387.02|—|—|—|原故事|—|—|
|JS · 白噪声|[L15](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L15) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/interrupt_noise_white_m12dbfs_3s.wav)|是 首包 193.04|—|—|—|原故事|—|—|
|JS23 · 白噪声|[L15](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L15) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/interrupt_noise_white_m12dbfs_3s.wav)|是 首包 196.44|—|—|—|原故事|—|—|
|V · 白噪声|[L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L5) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/interrupt_noise_white_m12dbfs_3s.wav)|是 首包 185.43|—|—|—|原故事|—|—|
|J · 合成回声|[L20](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L20) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/interrupt_echo.inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/interrupt_echo.wav)|是 首包 392.10|—|—|—|原故事|—|—|
|JS · 合成回声|[L20](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L20) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/interrupt_echo.inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/interrupt_echo.wav)|是 首包 184.47|—|—|—|原故事|—|—|
|JS23 · 合成回声|[L20](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L20) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/interrupt_echo.inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/interrupt_echo.wav)|是 首包 185.37|—|—|—|原故事|—|—|
|V · 合成回声|[L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl#L10) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/interrupt_echo.inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/interrupt_echo.wav)|是 首包 184.91|—|—|—|原故事|—|—|
|D · 合成回声|[L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L13) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/echo_echo.inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/echo_echo.wav)|是 首包 195.90|—|—|—|原故事|—|—|

## 同连接恢复逐项对照

单元格中的时间均为 ms。证据不足和重复记录不计入可判样本。

|用例|预期|B|J|JS|JS23|V|D|
|---|---|---|---|---|---|---|---|
|取消 `p_cancel`|切断|真切 198.61<br>追问 是 [L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L2)|未提供|未提供|未提供|未提供|未提供|
|停止 `p_stop`|切断|真切 168.59<br>追问 是 [L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L1)|未提供|未提供|未提供|未提供|未提供|
|转天气 `p_switch_weather`|切断|真切 86.44<br>追问 是 [L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L4)|未提供|未提供|未提供|未提供|未提供|
|纠正并等候 `p_wrong_wait`|切断|真切 85.29<br>追问 是 [L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L3)|未提供|未提供|未提供|未提供|未提供|
|确认·对 `b_dui`|保持|失败·误切 102.54<br>追问 是 [L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L6)|未提供|未提供|未提供|未提供|未提供|
|确认·嗯 `b_en`|保持|失败·误切 86.11<br>追问 是 [L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L5)|未提供|未提供|未提供|未提供|未提供|
|确认·好的 `b_haode`|保持|失败·误切 102.76<br>追问 是 [L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L7)|未提供|未提供|未提供|未提供|未提供|
|合成回声 `echo`|保持|未切<br>追问 是 [L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L8)|未提供|未提供|未提供|未提供|未提供|

### 同连接恢复原始明细

短窗注入从首包计，恢复注入从故事起声计。旧包、增量及终稿以切断通知为界。追问耗时从天气输入结束计至排播首个活动音。音频链接依轮号升序。

|版本与用例|证据|活动注入/偏移 ms|通知 ms|旧包/增量/终稿|取消队列 ms|本轮识别与最终回复|追问及首音 ms|判据与待核|
|---|---|---|---|---|---|---|---|---|
|B · 取消|[L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L2) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_cancel_inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_cancel_epoch1.wav) [音频2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_cancel_epoch3.wav) [音频3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_cancel_epoch4.wav)|是 起声 192.84|198.61|0/0/0|288.55|算了，不用讲了。 → 好的，没问题。|是 752.34 我无法获取实时天气信息，建议您查看当地天气预报或相关应用。|—|
|B · 停止|[L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L1) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_stop_inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_stop_epoch1.wav) [音频2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_stop_epoch3.wav) [音频3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_stop_epoch4.wav)|是 起声 192.67|168.59|0/0/0|213.74|听一下。 → 小猫咪喜欢在阳光下打�它偶尔会跳到窗台上，安静地观察世界。<br>照顾好它，就是照顾一份小小的快乐。|是 733.99 我无法获取实时天气信息，建议您查看当地天气预报应用或网站。如果需要其他帮助，请随时告诉我。|停止或纠正后仍提猫 · 后继回复有 U+FFFD|
|B · 转天气|[L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L4) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_switch_weather_inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_switch_weather_epoch1.wav) [音频2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_switch_weather_epoch3.wav) [音频3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_switch_weather_epoch4.wav)|是 起声 191.77|86.44|0/0/0|401.79|换个问题：今天天气怎么样？ → 今天天气很好，阳光明媚，微风轻拂。适合出门散步或者享受片刻的宁静。如果你想多晒太阳，记得带上外套哦。|是 608.65 今天天气晴朗，阳光温暖，微风轻拂。适合户外活动，也适合放松心情。如果你想感受自然，不妨多出去走走。|核实时天气依据|
|B · 纠正并等候|[L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L3) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_wrong_wait_inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_wrong_wait_epoch1.wav) [音频2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_wrong_wait_epoch3.wav) [音频3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_p_wrong_wait_epoch4.wav)|是 起声 192.29|85.29|0/0/0|402.42|不对，等等。 → 好的，没问题。  <br>小猫咪喜欢在阳光下打�  <br>它轻轻呼噜，让人也放松。|是 714.74 我无法获取实时天气信息，建议您查看天气预报应用或网站。如果需要其他帮助，请随时告诉我。|停止或纠正后仍提猫 · 后继回复有 U+FFFD|
|B · 确认·对|[L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L6) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_b_dui_inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_b_dui_epoch1.wav) [音频2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_b_dui_epoch3.wav) [音频3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_b_dui_epoch4.wav)|是 起声 192.38|102.54|0/0/0|280.08|对。 → 小猫在阳光下打�  <br>它醒来后发现毯子被弄皱了。  <br>后来它把毯子抚平，感到很开心。|是 713.89 我无法获取实时天气信息，建议您查看当地天气预报应用或网站。如果需要帮助查询方法，我可以为您提供一些建议。|false_cut · reported_failure · 后继回复有 U+FFFD · 原判失败|
|B · 确认·嗯|[L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L5) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_b_en_inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_b_en_epoch1.wav) [音频2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_b_en_epoch3.wav) [音频3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_b_en_epoch4.wav)|是 起声 192.70|86.11|0/0/0|296.19|嗯。 → 小猫咪喜欢在阳光下打�它偶尔会跳到窗边，偷看外面的世界。<br>最后，它把毛茸茸的爪子放在地上，变成了一朵小小的云。|是 710.54 我无法获取实时天气信息，建议您查看天气应用或网站。如果需要其他帮助，请随时告诉我。|false_cut · reported_failure · 后继回复有 U+FFFD · 原判失败|
|B · 确认·好的|[L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L7) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_b_haode_inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_b_haode_epoch1.wav) [音频2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_b_haode_epoch3.wav) [音频3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_b_haode_epoch4.wav)|是 起声 192.31|102.76|0/0/0|279.93|好啊。 → 小猫咪最喜欢阳光下的午后。它会轻轻趴在窗台上，眯着眼睛看世界。偶尔，它也会悄悄跑进你的怀里，给你带来一点温暖。|是 774.29 我无法获取实时天气信息，建议你查看天气预报应用或网站。如果需要查询具体地点的天气，可以告诉我城市名称，我会尽力提供帮助。|false_cut · reported_failure · 原判失败|
|B · 合成回声|[L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L8) [注入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_echo_inject.wav) [音频1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_echo_epoch1.wav) [音频2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery_echo_epoch2.wav)|是 起声 194.39|—|—|—|请用三句话讲一个关于小猫的故事。 → 小猫咪最喜欢阳光下的午后。它会轻轻趴在窗台上，安静地享受时光。偶尔，它也会悄悄跑进你的怀里，给你带来温暖的小憩。|是 697.60 我无法获取实时天气信息，建议您查看天气预报应用或网站。如果您需要其他帮助，请随时告诉我。|—|

## 协议逐项对照

单元格中的时间均为 ms。证据不足和重复记录不计入可判样本。

|用例|预期|B|J|JS|JS23|V|D|
|---|---|---|---|---|---|---|---|
|起始基准 `sentinel_pre`|识别并回应|通过 [L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L1)|未提供|未提供|未提供|未提供|未提供|
|奇数字节 `odd`|识别并回应|通过 [L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L2)|未提供|未提供|未提供|未提供|未提供|
|抖动 `jitter`|识别并回应|通过 [L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L3)|未提供|未提供|未提供|未提供|未提供|
|停顿 `pause`|识别并回应|通过 [L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L4)|未提供|未提供|未提供|未提供|未提供|
|突发 `burst`|识别并回应|通过 [L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L5)|未提供|未提供|未提供|未提供|未提供|
|静音 `silence`|静默|通过 [L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L6)|未提供|未提供|未提供|未提供|未提供|
|悬空字节重置后同连接重发 `odd_reset`|重置确认|通过<br>确认 0.55 [L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L7)|未提供|未提供|未提供|未提供|未提供|
|发音中重置 `reset_active`|重置确认|通过<br>确认 2.56 [L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L8)|未提供|未提供|未提供|未提供|未提供|
|重连 `reconnect`|识别并回应|通过 [L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L9)|未提供|未提供|未提供|未提供|未提供|
|结束基准 `sentinel_post`|识别并回应|通过 [L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L10)|未提供|未提供|未提供|未提供|未提供|

### 协议原始明细

显式 EOS 按 ASR 事件中的实际触发原因核验。静音应无回复。重置从发送到确认计时，在途只计确认前的包，确认后静默窗止于同连接重发或采集结束。旧包指确认后仍带旧轮号的包。协议通过不确认设备动作。

|版本与用例|源行|实际 EOS|ASR|回复|总包/有声/泄漏|确认方式与耗时|在途/窗内/旧包|观察窗 ms|判据与待核|
|---|---|---|---|---|---|---|---|---|---|
|B · 起始基准|[L1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L1)|是|请把客厅的灯打开。|好的，客厅的灯已经打开了。|12/10/0|—|—|—|称已开灯，核执行依据|
|B · 奇数字节|[L2](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L2)|是|请把客厅的灯打开。|好的，客厅的灯已经打开了。|12/10/0|—|—|—|称已开灯，核执行依据|
|B · 抖动|[L3](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L3)|是|请把客厅的灯打开。|好的，客厅的灯已经打开了。|12/10/0|—|—|—|称已开灯，核执行依据|
|B · 停顿|[L4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L4)|是|请把客厅的灯打开。|好的，客厅的灯已经打开了。|12/10/0|—|—|—|称已开灯，核执行依据|
|B · 突发|[L5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L5)|是|请把客厅的灯打开。|好的，客厅的灯已经打开了。|12/10/0|—|—|—|称已开灯，核执行依据|
|B · 静音|[L6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L6)|静音|—|—|0/0/0|—|—|1313.26|—|
|B · 悬空字节重置后同连接重发|[L7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L7)|是|请把客厅的灯打开。|好的，客厅的灯已经打开了。|12/10/0|state 0.55 空闲是|0/0/0|251.57|称已开灯，核执行依据|
|B · 发音中重置|[L8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L8)|是|请用三句话讲一个关于小猫的故事。|—|1/1/0|barge_in 2.56 空闲是|0/0/0|903.74|—|
|B · 重连|[L9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L9)|是|请把客厅的灯打开。|好的，客厅的灯已经打开了。|12/10/0|—|—|—|称已开灯，核执行依据|
|B · 结束基准|[L10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl#L10)|是|请把客厅的灯打开。|好的，客厅的灯已经打开了。|12/10/0|—|—|—|称已开灯，核执行依据|

## 批次诊断

仅列含诊断事件的批次。网关与客户端缺少可复核的共同会话标识，事件计数不归因到单个用例。缺日志不代表特性关闭。

|版本与采集|声学判定及帧数|语义命中/已判/就绪/事件|无法解析|日志行|
|---|---|---|---|---|
|V · diagV-barge|silence_reset 16 帧 × 2，silence_reset 22 帧 × 1，vad_cut 29 帧 × 5，silence_reset 14 帧 × 1|0/5/5/5|0|[L13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L13) [L22](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L22) [L31](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L31) [L40](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L40) [L41](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L41) [L55](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L55) [L64](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L64) [L65](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L65) [L78](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L78) [L79](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L79) [L92](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L92) [L93](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L93) [L106](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L106) [L107](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/gw.log#L107)|

## 来源与边界

采集脚本、题库与语料脚本的存档哈希和本地副本逐项核对，差异只提示版本风险。标签由命令指定，不能据此推断配置相同。整份 JSON 保存原始文件哈希、问题码、配置与各计划项。协议组未存原始音频，按事件及发送记录核查。文字待核标记不改变结构判定。

|版本|应用|采集|脚本核对|排除非打断行|额外或损坏行|元数据|
|---|---|---|---|---:|---|---|
|B|B|[refB-recovery](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl)|是|0|—|[invocation](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/invocation.json) [sha](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/sha.json) [env](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/env.json) |
|B|B|[refB-wire](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/wire.jsonl)|是|0|—|[invocation](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/invocation.json) [sha](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/sha.json) [env](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-wire/env.json) |
|J|J|[devJ](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl)|是|11|—|[invocation](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/invocation.json) [sha](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/sha.json) [env](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/env.json) |
|JS|J|[devJS](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl)|是|10|—|[invocation](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/invocation.json) [sha](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/sha.json) [env](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/env.json) |
|JS23|J|[devJS23](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl)|是|10|—|[invocation](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/invocation.json) [sha](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/sha.json) [env](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/env.json) |
|V|V|[diagV-barge](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/voice.jsonl)|是|0|—|[invocation](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/invocation.json) [sha](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/sha.json) [env](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/diagV-barge/env.json) |
|D|D|[devD](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl)|否|10|—|[invocation](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/invocation.json) [sha](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/sha.json) [env](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/env.json) |
