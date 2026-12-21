# Orin NX 离线核查 · 2026-12-18

**C11 常规没有显示普遍提速。** 长输入识别和整体断流改善，但中位首响变慢，且有算错和漏合成。当前汇总表的核心分位数可复现。最易误报的是样本筛选、事件去重和把缺失状态当零。

## B 与 C11 常规

取 [warm14B](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl) 和 [warm17C](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl) 同一清单各 25 轮。首响从输入最后一帧至重建网页的持续出声，未实测硬件。单位 ms，双值为中位数 / 最近秩 P95。

|口径|B|C11|如何解读|
|---|---:|---:|---|
|可观测 25 轮持续首响|878.58 / 2086.65|930.21 / 1860.66|中位数差 +51.63，P95 差 −225.99，双方 25/25 均超过 350|
|严格 24 轮持续首响|877.00 / 2086.65|937.84 / 1860.66|两组各剔除一条不同样本|
|全量输入精确句、编辑数|23/25，153/650|23/25，4/650|全部净改善来自第 16 轮，152→3 处，另 24 轮均合计 1/487|
|可观测长断流 >300 ms|8 轮，11 次|7 轮，8 次|累计全部断流 15978.74→9309.45，按每秒输出 PCM 折算 51.80→32.97 ms|
|记录到重试、尾裁|10 轮 14 次，尾裁 3 轮|10 轮 30 次，尾裁 1 轮|均有 25 轮分句元数据，尾裁不能当漏读判定|

- **共同有效 23 对。** B 排除 [30 秒输入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L16)，输入结束前 2010.49 ms 触发缓冲上限，打断后仅保留末段识别。C11 排除 [问候](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L2)，网址分句 `//github.com/OpenBMB/` 合成失败。两者均有声。严组选出的 CER 1/487 与 4/645 分母不同。
- [附表](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/common27/common/voice_report.md#L69-L75) 的 +48.66 是共同 23 对的两组持续首响中位数之差。[主表](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/common27/index.md#L26-L34) 对每对先作 C11 减 B 再汇总，持续首响差为 **+5.76 / +595.26**，13 慢、10 快。附表 +7.52 与 9 快用的是首次活动窗。25 轮的 P95 是第二慢样本，不能解释为逐对尾延迟改善。
- [对齐结果](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/common27/common/stage_pairs.csv) 中 23 对识别相同，4 对同回复且均走模型，仅 `w_10s` 还同分句，其触发方式仍不同。最慢退步是 [天空题](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L3) +1281.75 ms，首句尝试 4 次。23 对累计断流差中位数 −17.36，播完差 −339.52 / +14886.11，答案长短不同，不能归因于单模型。
- **严格通过仍会答错。** 两组均正确识别 123 + 456，[B](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L19) 答 579，[C11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L19) 答 679 且分句文本同错。[开灯题 B](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/voice.jsonl#L18) 无执行凭证却称已打开，[C11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/voice.jsonl#L18) 走本地说明无法控制，不能计作模型收益。两组无回读，不据此判断实际读音和可懂度。

## B 困难与 Ah 的统计陷阱

- [困难实档](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-hard/voice.jsonl) 44 条中 11 条 `no turn`，无识别、回复或 PCM 记录，覆盖全部 8 条 noise0 和 3 条 mixed。33 条有声，第 5、11 条提前，其中第 11 条还混合多个 epoch，余 31 条可观测。第 22 条把「挺好玩儿的吧」听成「苹果油的」，缺「苹果油」分句并有尾裁，持续首响 6971.14，故严格 30/44。失败为 14 个唯一请求。严格分组为退化 10/12、留出 20/32，留出 8 名说话人各一句派生四种版本。
- [主表](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/hard27/index.md#L11-L24) 可观测持续首响 713.47 / 2090.92，严格 683.66 / 2076.47。第 7 条低增益无末音校正，故校正后可观测仅 **30**，严格仅 **29**。长断流可观测 17/31 轮共 22 次，严格 16/30 轮共 20 次。尾裁 4 轮中有 1 轮和缺句重叠。严格组仍有 3 轮含替换字符。按[输入评分](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/readback/score.py#L196-L225) 多段转写拼接、无转写计删除，全量精确 21/44，147/547 编辑，严格组 20/30，25/412 编辑。
- [原 A](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/smokeA.log#L17-L28) 四服务已就绪，在第一轮整机探针时主动保护退出。[42.955 秒](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/smokeA/memory.tsv#L435-L436) 可用 2191848 KiB 即 2140.48 MiB，低于 2150 MiB，新增交换 1.5 MiB，67.5 °C。没有可用纯 A 整机延迟，也无 OOM 证据。[Ah](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/Ah.json) 沿用 [A](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/smokeA/sha.json#L2-L9) 的网关、LLM/TTS 二进制，换用 [B](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/sha.json#L2-L4) 的识别库和原生分词，并调整容量、桶和加载配置，详见 [Ah 哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/hybrid16-common/sha.json)。不能借 Ah 推算纯 A。
- [Ah](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cross21/index.md#L12-L34) 25 轮仅 14 轮可观测且严格。10 轮提前、多次识别，另有 2 轮超时，重叠 1 轮。[诊断](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/voice_report.py#L132-L145) 每次提前都追加，[汇总](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/experience16.py#L29-L34) 的 `thinking_before_last_active_input` 16 指事件数，仅 10 轮。14 轮[重试和尾裁已知数均为零](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/cross21/common/stage_groups.csv#L2)，表中 0 只能读作未记录。Ah→B 14 对持续首响差中位数 −259.61，只有 1 对回复相同，分句仍不同。

## 三项独立测量能说明什么

|证据|可复述的结果和界限|
|---|---|
|[ASR](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/asrFinalNative/report.md#L12-L16) · [配对](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/asrFinalNative/report.md#L164)|16 人 32 原句派生 448 条，A/B 同模式全部完成。worker 中位 470.07→184.40，逐对 −281.27。CER 5.28%→5.24%，按说话人重采样差值区间 [−0.22,+0.14] 个百分点，支持加速，准确率改善未证实。ASn 换了输入模式。|
|[LLM](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/llmKUP04/report.md#L3-L33) · [事实](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/llmKUP04/report.md#L63-L80)|固定历史两组各 12 轮，每题一次，上限 16 token。A/B/仅提示缓存客户端首个可见字中位 252.50/61.81/38.82，服务端解码 12.43/30.22/30.21 token/s。三组文本一致，事实均 23/24。全 KV 版重置对照失败。固定历史无法替代实时历史。|
|[直连 TTS](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/direct18ABC/report.md#L3-L21) · [代码](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/direct18.py#L36-L46)|A/B/T23 同文单次各 48，首包统计全部。各 39 可用，9 未完成中 6 无活动。仅可用录音的持续首响中位 594.63/380.38/375.97，加权 RTF 0.97662/0.78418/0.72231。B→T23 逐对首响差中位 +0.32，总耗时 −168.32。[网关合成](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/reports/ab18/audit.md#L10-L16) 允许重试且 A 状态全未知，两个测试均未提供回读。|

[协议](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/PROTOCOL.md#L21-L27) 与 [C11 配置](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/C11.json) 对照可见，独立模型时钟、样本、网关策略和并行条件不同，不应相加或当作 C11 整机。

## 离线复核

从 `devlocal/nx-eval` 执行 `python3 -B -W error quality_review/gate27/check.py`。[脚本](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/gate27/check.py) 校对原始行、归档哈希、转写编辑数、可观测条件、重试元数据和配对分位数，输出应与[结果](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/gate27/verified.json) 一致。沿用现有严格评分、路径标记和重建排播时间，未重新推理、回读或实测播放。三模型部分复查既有报告和代码，未重建单模型采集。
