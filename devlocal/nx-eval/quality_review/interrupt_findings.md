# 五组打断及协议记录的解释

五份存档共 48 条目标记录。基线有 8 条完整恢复链和 10 条传输用例。三组短窗探针各 10 条。另有 20 条普通或上下文输入未计入打断分母。五组的采集脚本、语料加载器、语料清单和各自网关代码均与存档 SHA 一致。详见[逐项对照](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/interrupt_archive.md)和[事件汇总](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/interrupt_archive.json)。

## 哪些失败发生在切断之后

- `refB-recovery` 的 4 条正例都切断，通知中位数 127.52 ms。3 条附和全部误切，通知在 86.11–102.76 ms，模拟播放队列分别丢弃约 280–296 ms。动态回声 1 条未切，未测试噪声。基线没有显式增加打断所需帧数，[网关默认门限](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/B/gateway/session_orchestrator.py#L238-L250)为 4 个起声帧，[活动回复期间](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/B/gateway/session_orchestrator.py#L2108-L2128)可触发取消。这与短附和也能过门限一致，缺少逐帧记录来还原各次触发时刻。
- 7 次切断后都看到了新 epoch 的识别、PCM 和最终回复，未见旧 epoch 后到的 PCM、文本增量或最终回复。`p_stop` 后继识别成“听一下。”并继续讲猫。`p_wrong_wait` 识别成“不对，等等。”仍继续讲猫。两项及 `b_en`、`b_dui` 的新轮文本已在增量、合成分句和最终回复三个阶段出现替换字符 U+FFFD。旧包计数无法解释这些文本。现有日志未提供原始 token 字节或完整模型上下文，无法区分生成、流式解码和历史状态等因素，音频中的实际读法也未核验。
- [恢复断言](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/recovery.py#L211-L237)对注入后继只要求有识别，对后续天气追问另核验参考文本。结构通过 5/8，三个失败均为附和误切。所有 8 条都在模拟排空后约 201–216 ms 发起同连接追问并恢复，追问结束至模拟排播首个活动音中位数 714.31 ms。`p_switch_weather` 的回答及追问回答都直接断言当天天气，存档没有实时数据依据。追问通过不能证明内容可靠。

## 29 帧策略覆盖的范围

- `diagV-barge`、`devJS`、`devJS23` 各有 4/4 正例切断、0/3 附和误切、1/2 噪声误切和 0/1 动态回声误切。三套均在多人说话噪声下约 872 ms 误切，产生“年迈的父亲最最高兴的……”新轮识别和新轮 PCM。未误切的另一个噪声是白噪声。正例通知中位数依次为 497.09、496.03、496.09 ms。每套切断 5 次，只在 `p_stop` 观察到后继最终回复，该例三套均识别成“听一下。”。[短窗采集](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/voice.py#L72-L98)有固定收尾时长，另 4 条后继是否最终完成未知。此处无同连接追问数据。
- `diagV-barge` 的网关日志有 5 对按会话标识对应的诊断信号。语义探针返回时有 1–2 个归一化字符，5 次均未命中意图，5 次声学决策均为第 29 帧 `vad_cut`。另有 4 次 `silence_reset`，帧数依次为 16、16、22、14。[触发代码](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/V/gateway/session_orchestrator.py#L2501-L2529)只在匹配时提前放行，持续语音达到门限仍可切断。本次没有语义提前命中的证据。29 × 16 ms 是连续有效帧名义时长，起声位置、帧调度与取消处理均影响客户端通知。两类日志没有跨端共享的样本标识，按各自总数核验。
- JS 与 JS23 的网关 SHA 相同，最低帧数都是 29，意图探针均启用。两份环境记录除路径外的差异为 TTS 共享桶从 48 改到 28，桶列表同步变化。9 条同协议静态配对判定完全一致，4 条共同真切的通知差值中位数为 +0.10 ms。每个注入只测一次，不能据此认定等效、提速或归因于桶配置。两套没有 V 的诊断信号，不能假定走了完全相同的分支。

## 传输边界

`refB-wire` 原断言通过 10/10。9 条有声输入的识别都归一化匹配，且真实触发显式 EOS。奇数字节分包、抖动、停顿、成组突发与前后哨兵均使用同一短句，发送和接收 PCM 记录哈希各自一致。停顿用例语音分包最大实测间隔 256.70 ms。8 条完成的控灯请求都回复“好的，客厅的灯已经打开了。”，协议未提供执行凭证。这是同一句在不同传输条件下的重复观测。

[重置与连接逻辑](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/wire.py#L164-L210)区分两种场景。单个悬空字节重置后 0.55 ms 收到空闲确认，约 252 ms 后在同一连接恢复。活动重置在收到第一个有声包后发起，2.56 ms 收到取消确认，确认后到客户端结束约 904 ms。两次都没有在途包或确认后静默窗内 PCM，后续 `reconnect` 用新连接。静音 EOS 后观察约 1313 ms，未收到音频。窗口尾部含客户端清理开销，主动重置与静音设计等待分别为 900 ms、1300 ms。协议总计 97 个接收包中未标记泄漏，只有 1 次活动重置。未覆盖长期运行、真实网络损失、多用户并发、物理回声或扬声器停止时间。

## 复算后续版本

在 nx-eval 目录运行以下命令。第一条重建五组报告，第二条验证边界。追加同格式的存档目录名时列全要比较的组，使用不同的 `--out interrupt_名称`（名称使用英数字、下划线或短横线）。工具只向自身目录写入同名 Markdown 和 JSON。采集脚本版本、清单和本地代码不一致时仅描述原始观察，拒绝严格配对。相同输入哈希不保证故事输出和排播相位一致。语音静态注入依赖采集端哈希，动态回声和完整恢复注入另核验存档 WAV 的原始 PCM。缺失行只列示，不算通过。结构审计复用原始断言并核对事件，对后继语义另行人工复核。

```sh
python3 -B quality_review/interrupt_review.py
python3 -B -m unittest quality_review.test_interrupt_review
```
