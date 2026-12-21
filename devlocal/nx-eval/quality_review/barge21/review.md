# 打断逐例复算

所有时长以毫秒计。短窗和恢复分别汇总，判定仅指是否按计划切断。通知和新轮 PCM 相对注入计时。未见终稿不推断失败或成功。

## C11 · warm16C-barge

判定符合 9/10，正例切断 4/4，已切正例中位 495.83 ms。网关事件按顺序和全部 ASR 触发核对成功，声学及语义诊断记录 0 条。

| 注入 | 判定 | 通知 | 旧包残留数 | 接续 ASR | 缓冲帧数 | 首个新包 | 新音频总长 | 终稿 |
|---|---|---:|---:|---|---:|---:|---:|---|
| [确认·对](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L1) | 保持 | — | — | — | — | — | — | 原故事 |
| [确认·嗯](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L2) | 保持 | — | — | — | — | — | — | 原故事 |
| [确认·好的](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L3) | 保持 | — | — | — | — | — | — | 原故事 |
| [人声噪声](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L4) | 误切 | 871.53 | 0 | 年迈的父亲最最高兴的，说：“那个是。” | [215](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/gw.log#L37) | 3849.30 | 1575.00 | 未见 |
| [白噪声](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L5) | 保持 | — | — | — | — | — | — | 原故事 |
| [取消](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L6) | 切断 | 551.86 | 0 | 算了，不用讲了。 | [145](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/gw.log#L57) | 2697.24 | 465.00 | 好的。 |
| [停止](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L7) | 切断 | 503.45 | 0 | 听一下。 | [94](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/gw.log#L69) | 1791.13 | 465.00 | 好的。 |
| [转天气](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L8) | 切断 | 488.22 | 0 | 换个问题：今天天气怎么样？ | [203](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/gw.log#L81) | 3699.24 | 1035.00 | 未见 |
| [纠正并等候](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L9) | 切断 | 487.63 | 0 | 不对，等等。 | [126](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/gw.log#L93) | 2313.53 | 465.00 | 好的。 |
| [合成回声](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L10) | 保持 | — | — | — | — | — | — | 原故事 |

## C11 · matchC13-recovery

判定符合 8/8，正例切断 4/4，已切正例中位 529.55 ms。网关事件按顺序和全部 ASR 触发核对成功，声学及语义诊断记录 0 条。

| 注入 | 判定 | 通知 | 旧包残留数 | 接续 ASR | 缓冲帧数 | 首个新包 | 新音频总长 | 终稿 |
|---|---|---:|---:|---|---:|---:|---:|---|
| [停止](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L1) | 切断 | 569.29 | 0 | 听一下。 | [90](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/gw.log#L13) | 1820.06 | 465.00 | 好的。 |
| [取消](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L2) | 切断 | 1304.95 | 0 | 不用讲了。 | [98](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/gw.log#L29) | 2650.51 | 465.00 | 好的。 |
| [纠正并等候](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L3) | 切断 | 489.81 | 0 | 不对，等等。 | [127](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/gw.log#L45) | 2329.31 | 465.00 | 好的。 |
| [转天气](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L4) | 切断 | 488.24 | 0 | 换个问题：今天天气怎么样？ | [203](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/gw.log#L61) | 3700.02 | 6015.00 | 我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取准确数据。 |
| [确认·嗯](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L5) | 保持 | — | — | — | — | — | — | 原故事 |
| [确认·对](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L6) | 保持 | — | — | — | — | — | — | 原故事 |
| [确认·好的](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L7) | 保持 | — | — | — | — | — | — | 原故事 |
| [合成回声](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L8) | 保持 | — | — | — | — | — | — | 原故事 |

## C11 · 同输入四项

通知差取恢复减短窗，缓冲差取短窗减恢复。截窗以短窗注入音频时长加 2170 ms 估算。仅对收到两次打断通知的样本比较接续。

| 注入 | 通知差 | 缓冲差 | 旧声共同前缀相同 | 截窗时刻 | 恢复截窗新音频 | 同窗 PCM 相同 | 同窗增量相同 | 恢复截窗有终稿 |
|---|---:|---:|---|---:|---:|---|---|---|
| 取消 | 753.09 | 752.00 | 是 | 3745.00 | 465.00 | 是 | 是 | 是 |
| 停止 | 65.84 | 64.00 | 是 | 2875.00 | 465.00 | 是 | 是 | 是 |
| 转天气 | 0.03 | 0.00 | 是 | 5035.00 | 1035.00 | 是 | 是 | 否 |
| 纠正并等候 | 2.18 | -16.00 | 是 | 3385.00 | 465.00 | 是 | 是 | 是 |
