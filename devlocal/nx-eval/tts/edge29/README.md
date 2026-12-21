# R28 与 E28 的八轮试测对照

在 [nx-eval](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval) 下运行[测试](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/edge29/test_compare.py)和[分析脚本](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/edge29/compare.py)。脚本只读本地归档，不启动模型或连接设备。

```sh
python3 -B -W error tts/edge29/test_compare.py
python3 -B -W error tts/edge29/compare.py
```

固定输入为 [pilot.sh](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/edge28/pilot.sh) 指定的 `fitR28`、`fitE28` 两组各 8 条。可选回读 `rbEdge28` 到档后按原命令重跑。每次只刷新本目录的 [pilot.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/edge29/pilot.md) 与 [pilot.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/edge29/pilot.json)。

|退出码|含义|
|---|---|
|0|两臂语音归档及公共身份核验通过。读完情况、异常和配对覆盖见报告。|
|2|两臂归档、指纹、网关日志或配对核验不全。保留已核样本，暂不判断速度。|
|3|加 `--require-readback` 后有任一条缺少可用回读。|

## 阅读顺序

1. 先核验算术与链接。网页增量须能还原终答。算术要求本地加法路由、网页与分句均为“等于五百七十九。”。回读区分整句、只有数值和内容不符，保留小数点或符号，避免把 `5.79` 当作 `579`。链接在网页保留 URL，语音改成提示。未生成 URL 单列为未验证。目标句失败、截尾、无活动或极短时不能确认读完。
2. 再看严格配对。按同 ID 和输入 SHA-256 比较，额外要求 ASR、网页回复完全相同，增量一致且无早发或打断。分别看改变分句、未改变分句及双方都没有明确异常的子集。终答时刻和预计播完时刻分别列示，重点防止把截尾或朗读变短误当作提速。
3. 结合第二句首包、等待、余量和断流判断。单句没有第二句，统计时按双方都有到包记录的对数计算。第二句到包更早时仍可能被首句余量吸收，后续句间断流和重试也可能增加。整轮断流另按每分钟 PCM 折算。排播为网页队列估算，不含扬声器和传声器延时。
4. 回读必须匹配本批次、轮次标签、原始行号、文本、PCM 哈希及长度、分片边界、重采样后的 16 kHz 输入摘要与正常结束标志。CER 只比较双方均有匹配回读的配对，以实际朗读文本作参考。ASR 证据不能替代人工听检。两臂同启本地算术和链接替换，两者的改进幅度无法由两臂互相比出。

测试仅用已有 `warm17C-common` 同 8 条、`refB-common` / `rbB25` 的真实双分片录音和内存构造的边界条件。正式结果完全来自指定的两次试测，未到档时报告保留未知。
