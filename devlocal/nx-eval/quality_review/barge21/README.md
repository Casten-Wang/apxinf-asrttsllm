# C11 两种打断采集的差异

[逐条对照](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/barge21/review.md)给出 10 个短窗、8 个恢复样本及共同四个正例。[事件与哈希](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/barge21/review.json)保留事件时间、收包、增量、合成分句和日志出处。判定只看应切或应保持，不给未见终稿的回答打内容分。每种一次，不推断误切率的总体分布。

## 取消慢了 753 ms 的证据

[短窗取消](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L6)在注入后 551.86 ms 收到通知，识别为“算了，不用讲了。”。[恢复取消](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L2)为 1304.95 ms，只识别到“不用讲了。”。两次本地均确认“好的。”，收到的确认 PCM 逐字节一致。两批代码清单相同，环境仅差运行目录及 PID 路径，共同正例的故事和干预哈希相同，已收到旧声的共同前缀逐字节一致。

- 最强旁证来自[短窗网关](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/gw.log#L53-L60)与[恢复网关](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/gw.log#L25-L32)。同为 `text_neutral(sil=46)`，[最终缓冲](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L2820-L2833)含尾静音，记录 2.32 秒和 1.57 秒。按 16 ms 整帧还原为 145 和 98 帧，相差 752 ms，与通知差仅差 1.09 ms。ASR 最终事件却在注入后 2354.62 和 2335.67 ms 到达，恢复早了 18.95 ms。停止例同向相差 65.84 ms 和 64 ms。**恢复批很可能在更晚的语音段才确认打断，单纯通知清理耗时难以同时解释少收的语音和少掉的词。** 网关无样本 ID，依赖逐连接顺序和所有 ASR 触发标签一致来关联，无法独立认证对应关系。
- [先前能量复算](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/cancel19/README.md)显示取消前后两段在 20–500 和 820–1560 ms，恢复从第二段到通知约 484 ms。[网关](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L2564-L2607)常规门限 29 帧，名义 464 ms，[静音重置](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L2710-L2724)清探针后只留 4 帧。能量段不等于 VAD 连续命中帧。
- [短窗](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/voice.py#L64-L87)先送 3200 样本静音，在首包后至少 180 ms 检查最近 32 ms。[恢复](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/recovery.py#L330-L350)先送 3072 样本，模拟排播有 20 ms 重启，起声后至少 180 ms 检查最近 10 ms。取消例首包到注入分别为 195.67 和 238.82 ms。两者 `cut_ms` 都从实际注入标记起算，不能把起点相差 43 ms 直接加进通知差。故事 32710 样本，此后均补整帧静音。[网关跨包保留不足一帧的样本](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L2521-L2550)，注入时残留分别 70、198 个样本，分帧相位相差 8 ms。这可能改变首段连续判定，不能由相位差直接推出 753 ms。另有排播位置、回声过滤和调度差异。短窗 `late_ms` 只测原故事发送。

## 探针和短窗缺终稿

[第 11 帧部分 ASR](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L2454-L2475)是提前触发提示，只有后续有效帧取到匹配结果才降低门限，前缀表不含“算了”和“不用讲了”。两批都开启 `VAD_BARGE_INTENT`，都没有逐帧声学和语义记录。部分识别不作为后继正式文本发给客户端。现有记录无法判定探针当时返回什么、是否命中或是否影响调度。此前 diagV 的 5 次探针均未命中只作旁证。

[采集器](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/voice.py#L82-L104)在语音打断后只继续发送 1600 ms 静音，再等 450 和 120 ms 即停止读包。以注入时长加 2170 ms 为名义截止点，按收包时间离线截取两批。实际退出受调度影响，未记录精确关闭时刻。

- [换天气](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L8)在约 5035 ms 截止时已收到完整成句的增量，但只观察到 1035 ms 音频，未见终稿。[恢复同例](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L4)同窗收到相同文本且 PCM 逐字节一致，最终有 6015 ms 音频，终稿于 8671.43 ms 到达。四个正例在各自同窗内的增量拼接及收到的 PCM 均相同。观察窗口足以解释天气记录不完整，仍然无法证明该次短窗关闭后会继续完成。
- [多人说话噪声](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L4)在 871.53 ms 误切，识别为“年迈的父亲最最高兴的，说：‘那个是。’”，首个新包在 3849.30 ms，累计收到 1575 ms 新轮 PCM。已生成“这句话听起来很温暖……”等增量，未见终稿。这里没有恢复长窗对照。白噪声保持，附和 0/3 误切，合成回声 0/1，正例 4/4 切断，通知中位 495.83 ms。短窗 5 次切断均无旧轮迟到 PCM、增量或终稿。持续人声可越过门限，是否由具体探针提前触发未知。

后续建议固定故事、排播及同一注入波形，交叉改变前导相位和探针开关，单独记录 VAD 连续帧数、回声重置、探针返回时刻、匹配与取消时间。对误切噪声也继续收包至终稿及排空或显式超时，保留超时项。先看同协议同输入配对，再审跨采集差异。

## 复算方法

在 [nx-eval](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval) 执行。默认只读本次两批。第三条使用已有其他版本验证。最后一条为新批归档完成后的参数示例，目录名用实际值替换。支持单独一类协议。同一标签下跨协议要求网关和去除两项运行路径后的环境一致，未匹配可使用不同标签分别检视。每批需齐备、无重复，缺证时报错。动态回声不配对。输出仅写本目录。

```sh
python3 -B quality_review/barge21/review.py
python3 -B -W error quality_review/barge21/test_review.py -v
python3 -B quality_review/barge21/review.py C11=warm16C-barge C11=matchC13-recovery B=refB-recovery V=diagV-barge --out previous
python3 -B quality_review/barge21/review.py B=runs/refB-barge B=runs/refB-recovery C19=runs/C19-barge C19=runs/C19-recovery --out future
```

[离线复算脚本](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/barge21/review.py)复用 [interactions15](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/interactions15/compare.py) 的身份、采集脚本和媒体核验。[7 项回归测试](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/barge21/test_review.py)通过，报告与明细两次重建哈希一致。
