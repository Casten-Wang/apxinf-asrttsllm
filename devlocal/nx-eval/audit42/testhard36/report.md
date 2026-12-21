# hard36 · 从输入末音到持续出声

[rows.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/audit42/testhard36/rows.json) · [summary.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/audit42/testhard36/summary.json) · [checksums.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/audit42/testhard36/checksums.json)

单位为毫秒。每个场景和版本分别计数，同一批次可能出现在多个快照中，不能累加。

## 实际输入末音

全部计分轮均进入达标分母，含缺测、技术失败及历史未验证。分位数只计可测轮，P50 取中位数，P95 取升序第 ⌈0.95n⌉ 项。纯时延只检查时间，联合达标还要求播放合格。斜线两侧的达标数分别对应 ≤350 和 ≤1000 ms。

|场景|版本|计分|可测|不可测|P50 / P95|纯时延 350 / 1000|播放合格|联合 350 / 1000|
|---|---|---:|---:|---:|---:|---:|---:|---:|
|hard|B|44|30|14|1036.65 / 2146.47|0 / 12|14|0 / 7|
|hard|C11|44|30|14|1075.72 / 1733.01|0 / 13|22|0 / 9|
|hard|N26v|44|39|5|918.01 / 1769.31|1 / 21|29|0 / 15|
|controls|B|8|8|0|729.86 / 2056.31|0 / 7|5|0 / 5|
|controls|C11|8|8|0|786.48 / 1518.35|0 / 6|5|0 / 4|

## 覆盖、历史与回读

计划包含建历史轮。计分轮中，历史缺失或未验证按原记录的 compromised 和 unverified_history 去重。音频异常提示属于明确提交的占位内容，另列其后同一会话中引用该轮的次数。回读只统计快照内有转写的轮数，不能据此判断语义正确。

|场景|版本|计划|建历史|可观测|技术及历史有效|历史缺失或未验证|提示占位|后续引用|有回读|输入无活动窗|
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|hard|B|44|0|31|30|0|0|0|0|1|
|hard|C11|44|0|31|30|0|2|0|0|1|
|hard|N26v|44|0|40|39|0|2|0|0|1|
|controls|B|8|0|8|8|0|0|0|0|0|
|controls|C11|8|0|8|8|0|1|0|0|0|

## 对齐干净原音的补充参考

仅替换能由干净对照重建退化波形的输入，其他轮沿用实际输入末音，计分分母不变。逐样本最大误差须 ≤1.01 个 PCM 量化单位。混合退化按清单插回静音，回声用直达声末音并保留文件长度。对照仅修正时间起点，不能恢复缺失的回答或历史。

|场景|版本|计分|可测|不可测|P50 / P95|纯时延 350 / 1000|播放合格|联合 350 / 1000|
|---|---|---:|---:|---:|---:|---:|---:|---:|
|hard|B|44|31|13|1035.59 / 2146.47|0 / 12|14|0 / 7|
|hard|C11|44|31|13|1025.45 / 1743.01|0 / 14|23|0 / 10|
|hard|N26v|44|40|4|1017.81 / 1770.18|0 / 19|30|0 / 15|

- hard / B 已核对 28/44 条，含 echo × 1、gain × 1、clip × 1、gap × 1、lp800 × 8、noise0 × 8、mixed × 8。
- hard / C11 已核对 28/44 条，含 echo × 1、gain × 1、clip × 1、gap × 1、lp800 × 8、noise0 × 8、mixed × 8。
- hard / N26v 已核对 28/44 条，含 echo × 1、gain × 1、clip × 1、gap × 1、lp800 × 8、noise0 × 8、mixed × 8。

下列样本的可测达标情况或播放判定因参考末音而改变。

|场景|版本|输入|实际|对齐|联合 ≤1000 变化|
|---|---|---|---:|---:|---:|
|hard|B|[echo_delay80ms_09db_w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-hard/voice.jsonl#L6)|927.76|1007.76|0 → 0|
|hard|B|[gain_m30db_w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-hard/voice.jsonl#L7)|—|941.23|0 → 0|
|hard|C11|[gain_m30db_w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-hard/voice.jsonl#L7)|—|831.25|0 → 1|
|hard|N26v|[gain_m30db_w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/noise26-hard/voice.jsonl#L7)|—|824.51|0 → 1|
|hard|N26v|[SSB01390365_noise0](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/noise26-hard/voice.jsonl#L27)|758.71|1028.71|0 → 0|
|hard|N26v|[SSB05390268_noise0](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/noise26-hard/voice.jsonl#L31)|624.86|1034.86|1 → 0|
|hard|N26v|[SSB01970030_noise0](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/noise26-hard/voice.jsonl#L35)|560.76|1130.76|0 → 0|
|hard|N26v|[SSB04340422_noise0](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/noise26-hard/voice.jsonl#L39)|305.20|815.20|0 → 0|

## 发送结束对照与阈值敏感性

发送结束至持续出声的时延未加输入尾段。右列只调整输入活动阈值，保持输出阈值为 1%。

|场景|版本|发送结束可测|P50 / P95|纯时延 ≤350|联合 ≤1000（输入 0.5% / 1% / 1.5%）|
|---|---|---:|---:|---:|---:|
|hard|B|31|713.47 / 2090.92|0|10 / 7 / 7|
|hard|C11|31|752.10 / 1554.14|0|11 / 9 / 9|
|hard|N26v|40|721.90 / 1477.04|2|18 / 15 / 15|
|controls|B|8|701.20 / 2006.31|0|5 / 5 / 5|
|controls|C11|8|752.76 / 1468.35|0|4 / 4 / 4|

完整窗检查改变了 0 个计分轮的持续出声时刻。

## 如何解读

- 输入按 16 kHz 注入 PCM 的完整 10 ms 窗计算，末个 RMS 超过满幅 1% 的窗结束后至文件末尾的时长加回首响。无活动窗记缺测。噪声和弱音可能使该估计偏移。
- 输出按 24 kHz 原始 PCM 格点模拟网页队列，开播与断流重启各缓冲 20 ms。50 ms 内需有三个活动窗，第一窗起点至第三窗终点之间不允许断流。没有完整组合记缺测。
- 播放合格要求可观测、技术及历史有效、计时可测、无分句失败或截尾、无故障和替换字符，且首末活动窗起点之间单次断流不超过 300 ms。沿用快照的技术和历史标记。
- 这些值来自本地回放估计，未测量麦克风端真实讲话终点、扬声器延迟或答案语义。1000 ms 是探索性观察点。
