# 常规集 TTS 连续性复核

**C11 有一处末句完全无音频，一处已发声后截尾。** 两处都触发历史记录的 `user_with_audio_notice`。总体排播断流减少，第一句接第二句的断流总量反而增加。建议优先检验链接提示和跨句标点处理，保留已发包后禁止整句重播的约束。

[逐轮与逐句结果](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/continuity27/common.md)列出全部异常和重试。[完整数据](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/continuity27/common.json)含各句 24 kHz 起止采样点、音频 SHA-256、首末包、活动、重试、网关证据、排播估算与回读。下文句序从 1 起算，原日志 `clause` 从 0 起算。

## 两处明确的 C11 故障

1. **w01_greet 第 5 句没有对应音频。** [终答和分句事件](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L2)中第 4 句以 `https:` 结尾，已有 2,620 ms 音频。第 5 句是 `//github.com/OpenBMB/`，起止样本同为 225240，0 包，0 ms，耗时 2,188.59 ms。[网关](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L22-L26)记录 4 次重试和末次 `no_speech_onset`，最后一次已去除路径标点。终答比模型估算的播完时刻晚 430.96 ms，这段尾部等待独立统计。无法据此判定前句具体读了哪些英文字母。

   [分句器](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/clause_splitter.py#L82-L153)把冒号当软标点，数字保护不能把协议和路径视为整体。按真实 delta 重放可复现断开。独立的 [url.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/url28/url.patch) 只适用于 Noise26 基线，在 `TTS_URL_NOTICE=1` 时把该处朗读改为“更多信息请访问，链接请看屏幕。”，界面仍接收原始文本。已通过[离线分句测试](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/url28/test_url.py)，尚未验证提示的实际发音。无屏设备不宜启用。启用后的原文与朗读差异需要单独核验替换规则。

2. **n04_q_pause350 第 2 句发生截尾，删去哪些词仍未知。** [B](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L20) 与 [C11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L20) 同序同文“不错的主意！如果天气晴朗，”。B 只尝试 1 次，音频/活动 1,990/1,670 ms，[整段匹配回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L20)中该句 11 字均匹配。C11 只有 960/710 ms，采样区间 `[15120,38160)`，前后静音 30/180 ms。[网关](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L187-L188)显示首试未起声，次试发声后因 `silence_stall` 截尾。进入本句及下句分别估算断流 647.68、674.00 ms。C11 缺同 PCM 回读，不能把 B 的对齐结果移用到 C11。

   [候选生成](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L3166-L3199)在 `TTS_INNER_PAUSE=1` 和 `TTS_KEEP_JOINED=1` 时将句内叹号改为逗号，并保留合并结构轮换句末标点。B 的[实际请求](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/tts.log#L640)保留叹号。候选变化与异常同时出现，多项配置及实现不同，无法证明单一原因。建议固定同一 worker、音色、文本和采样条件，对照保留强标点、现有合并、强标点处分句三种方式，衡量逐字回读、首声和跨句空档。保留[出包后停止重试](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L3471-L3508)，避免重复已读前缀。`failed=false` 仍可伴随 `tail_cut=true`。

## 断音与重试

|25 轮合计|B|C11|
|---|---:|---:|
|分句数|196|154|
|重试句数 / 额外尝试|13 / 14|16 / 30|
|截尾 / 完全失败|3 / 0|1 / 1|
|断流轮 / 次 / 单次超过 500 ms|22 / 49 / 10|17 / 24 / 6|
|每分钟 PCM 估计断流 ms|3,107.90|1,978.07|
|断流总 ms|15,978.74|9,309.45|
|首句到第二句 / 后续句间 / 句内 ms|5,681.17 / 6,650.52 / 3,647.05|6,682.92 / 2,265.78 / 360.75|

两组首末活动间均未见超过 500 ms 的纯 PCM 连续静音。按客户端 20 ms 队列重启模型，超过 500 ms 的排播静音分别有 8 和 6 轮。C11 进入重试句的断流共 6,040.41 ms，截尾后进入下一句共 674.00 ms。这些统计条件可以重叠，不能直接折算成优化收益。无扬声器录音或人工听辨证据。

- [q_f09](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L102-L104) 和 [p01_qf09_pause660](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L223-L225) 的第二句“让人动容。那种无声的温暖，”均 4 次尝试、3 次重试，最终产生 1,950 ms PCM。单处断流分别为 1,974.71、1,982.66 ms，整轮为 2,051.15、2,059.43 ms。两轮整段输出哈希相同，属于同一模式的重复观察。q_f09 前句余量 649.21 ms，下一句首包等待 2,603.92 ms，另加重启 20 ms。估算提交请求前的等待已被队列覆盖。可单独测试更适合此类跨句文本的候选顺序，先补同 PCM 回读。
- 其余两处单次超过 500 ms 的断流发生在 w01 第 3 句 576.55 ms 和 [n07 第 3 句](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L213-L214) 858.81 ms，均伴随重试。未证实漏字。
- [worker 日志](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/tts.log#L392-L409)可按相邻文本交叉核对。推测执行和撤销使 worker 请求数多于最终分句尝试数，缺少贯穿请求的唯一编号。`BrokenPipe` 可能来自网关放弃未起声连接，无法判定为初因。建议加入轮次、句序、尝试号和双方停止原因，再区分模型无声、取消与传输异常。

## B 的过短样本

- [w05 第 12 句](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L52)“科学模拟等。它擅长并行处理大量数据，”只有 875/790 ms 音频/活动并截尾。[同 PCM 回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L6)缺“它擅长并行处理大量数据”11 字。
- [w06](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L61) 和 [p04](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L198) 第 5 句“首先，”均有 10 ms PCM、10 ms 活动后截尾。[回读一](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L7)和[回读二](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbB25/readback.jsonl#L25)均缺“首先”。这两条属于极短有效片段。C11 的[起声确认](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L3383-L3395)要求最近 10 个 5 ms 窗至少 4 个活动，单独 10 ms 活动不足以放行。两组分句和回复不同，尚不能判定全部同类问题已修复。

## 证据口径与复算

25 对输入有 24 个不同输入哈希，每组 21 个不同整段输出。仅 24 对 ASR 同文、4 对回复同文、1 对 PCM 完全相同。同输入同序同文的分句 19 对，其中 13 对 PCM 相同。B 的 w_30s 发生打断，排除该对后每分钟 PCM 断流 3,124.79 → 1,981.37 ms。两批观察差异仍包含文本、切分、参数和运行条件变化。

固定参考回读批次 `rbB25`、`rbCap06`、`rbFlow09`、`rbP`、`rbZ23`、`rbD`，只使用整段音频哈希和长度、原回复、规范化分句均相符且分片完整正常结束的记录。B 24 轮、C11 7 轮符合，存在复用波形。ASR 编辑距离对齐只能提示漏段。所有原始分句文字与各自终答规范化后吻合，音频仍存在上述问题。

在 [nx-eval](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval) 下以 Python 3 和 NumPy 运行[测试](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/continuity27/test_audit.py)与[审计](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/continuity27/audit.py)。只读本地归档，不运行模型。

```sh
python3 -B -W error tts/continuity27/test_audit.py
python3 -B -W error tts/continuity27/audit.py
python3 -B -W error tts/url28/test_url.py
```

补充本地回读时可在审计命令后追加 `--rb 批次名 --out updated`。同一 PCM 的有效回读互相矛盾时标为未知。退出码 0 代表配对、归档及时序齐全，退出码 2 代表证据不全。回读缺失单独列出，不影响时序核验。
