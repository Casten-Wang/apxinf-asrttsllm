# Phrase17 中文首段切分实验

**建议保留 C11。** 现有增量不足以稳定识别词界。新规则避免了五次“橙／子”，五次都来自同一完整回复，首段缩为四字且整轮多一段。另有两次把“在阳光下”拆在“下”之前。12 次存在其他短语退步风险。总段数从 300 升到 305，有后文的硬切首段仍为 46。没有证据表明首响或听感变好。

[逐条表](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/phrase17/pairs.md) 保留 106 条原行链接、前后边界、等待差、段数和文字判读。[机器记录](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/phrase17/pairs.json) 含原增量、每段输出时机与续读标记、文件散列、剔除原因和按完整回复去重的统计。

## 复现与构建

在 `devlocal/nx-eval` 下用 Python 3.9 和系统 `patch` 执行。无需模型、网络、外部分词库或设备。

```sh
python3 -B quality_review/phrase17/build.py
python3 -B -W error quality_review/phrase17/test_phrase17.py -v
python3 -B quality_review/phrase17/replay.py
```

[build.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/phrase17/build.py) 在本目录临时复制 Interrupt，校验原始分句器、补丁一致性、零偏移应用、单文件改动及 Python 编译。加 `--keep` 可保留本目录 `Phrase17` 副本，已有目标会退出。`--generate` 从脚本重建 [phrase17.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/phrase17/phrase17.patch)。补丁相对 Interrupt 根目录，默认关闭。仅在独立候选网关设置 `CLAUSE_PHRASE17=1` 启用，移除开关并重启还原原行为。未修改部署或冻结候选。

| 对象 | SHA-256 |
|---|---|
| 基线分句器 | `b765ca699d96bb37bcae36bbdd1ba6f596ad283e60a9adc1f6c9b17196800d7e` |
| 已锁定补丁 | `1d6bbb47f543b6acd28a0ed914e56989e64c0a25df6361b2ea76beeecb30aa77` |
| 候选分句器 | `55ca2029ff1db9f75d0748ec75b7a7b4bd75f258383fb6eccdd942047f342db8` |

## 策略范围

仅干预 C11 最短 3、硬上限 6 的第一个无标点硬切点，保留原增量偏移、后续分句规则和 ASCII 数字、日期、运算符保护。识别有限的中文数词和单位、引号与命名引导词，优先采用已有多字增量的尾部。第六字为不确定单字时最多多看一个非空增量。短中文数词及引号可补看至八字。该限制约束新规则的回看与候选点，原有大块一次输入、标点及数值保护可越过八字。没有挂钟超时保证。超长数词、未引导的专名、歧义方位词和增量本身跨词时仍可能拆错。

[单测](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/phrase17/test_phrase17.py) 九项通过，覆盖开关、首段与后续标点、专名、双字词、数词、符号、600 组随机分包、原有 896 组数字流及重试、回放分母与原档一致性。专名和数词主要由构造用例覆盖，存档不能提供独立普遍性证明。

## 证据边界

[回放程序](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/phrase17/replay.py) 使用既有七批开发增量另加 fitB03 和 fitC11v13。先固定补丁散列，再查看本次逐条切分变化。切分函数只看已到达的文本及增量偏移，不读题目、标签、历史、终稿或[复核标注](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/phrase17/review.json)。复核标注是助手按文本做的判断，覆盖全部 13 个变动的完整回复与首段组合，未做人工听审。没有使用新留出数据。不同历史批次和同文重复都有相关性。

106 条中排除 23 条打断、2 条终稿含替换字符、1 条本地直接入队答复。可配对 80 条，去重后 36 条。仅 3 条源自实际 C11，原分句重放与其 TTS 分句文本 3/3 相符。其他批次只重用已存增量。9 条多等 1 个增量，旧轨迹增量间隔中位 27.84 ms，最大 1057.78 ms。旧调度会在启动 TTS 后暂停语言模型，不能把这个差当作新方案的实际增时。没有重新推理、采集或模拟听感。