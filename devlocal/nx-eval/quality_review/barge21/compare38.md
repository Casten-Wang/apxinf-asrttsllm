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

## C19 · short19-barge

判定符合 9/10，正例切断 4/4，已切正例中位 416.98 ms。网关事件按顺序和全部 ASR 触发核对成功，声学及语义诊断记录 0 条。

| 注入 | 判定 | 通知 | 旧包残留数 | 接续 ASR | 缓冲帧数 | 首个新包 | 新音频总长 | 终稿 |
|---|---|---:|---:|---|---:|---:|---:|---|
| [确认·对](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L1) | 保持 | — | — | — | — | — | — | 原故事 |
| [确认·嗯](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L2) | 保持 | — | — | — | — | — | — | 原故事 |
| [确认·好的](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L3) | 保持 | — | — | — | — | — | — | 原故事 |
| [人声噪声](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L4) | 误切 | 792.45 | 0 | 年迈的父亲最最高兴的，说：“那个是。” | [215](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/gw.log#L37) | 3873.20 | 1575.00 | 未见 |
| [白噪声](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L5) | 保持 | — | — | — | — | — | — | 原故事 |
| [取消](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L6) | 切断 | 472.28 | 0 | 算了，不用讲了。 | [145](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/gw.log#L57) | 2692.95 | 465.00 | 好的。 |
| [停止](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L7) | 切断 | 425.52 | 0 | 听一下。 | [94](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/gw.log#L69) | 1796.73 | 465.00 | 好的。 |
| [转天气](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L8) | 切断 | 408.43 | 0 | 换个问题：今天天气怎么样？ | [203](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/gw.log#L81) | 3697.08 | 1035.00 | 未见 |
| [纠正并等候](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L9) | 切断 | 408.01 | 0 | 不对，等等。 | [126](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/gw.log#L93) | 2305.61 | 465.00 | 好的。 |
| [合成回声](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L10) | 保持 | — | — | — | — | — | — | 原故事 |

## C19 · short19-recovery

判定符合 7/8，正例切断 4/4，已切正例中位 450.60 ms。网关事件按顺序和全部 ASR 触发核对成功，声学及语义诊断记录 0 条。

| 注入 | 判定 | 通知 | 旧包残留数 | 接续 ASR | 缓冲帧数 | 首个新包 | 新音频总长 | 终稿 |
|---|---|---:|---:|---|---:|---:|---:|---|
| [停止](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L1) | 切断 | 492.13 | 0 | 听一下。 | [90](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/gw.log#L13) | 1822.57 | 465.00 | 好的。 |
| [取消](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L2) | 切断 | 522.06 | 0 | 算了，不用讲了。 | [142](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/gw.log#L29) | 2687.50 | 465.00 | 好的。 |
| [纠正并等候](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L3) | 切断 | 408.71 | 0 | 不对，等等。 | [127](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/gw.log#L45) | 2327.35 | 465.00 | 好的。 |
| [转天气](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L4) | 切断 | 409.07 | 0 | 换个问题：今天天气怎么样？ | [203](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/gw.log#L61) | 3716.43 | 6015.00 | 我无法获取实时天气信息，建议您查看当地天气预报或使用天气应用获取准确数据。 |
| [确认·嗯](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L5) | 保持 | — | — | — | — | — | — | 原故事 |
| [确认·对](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L6) | 保持 | — | — | — | — | — | — | 原故事 |
| [确认·好的](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L7) | 误切 | 424.37 | 0 | 好啊。 | [47](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/gw.log#L101) | 1108.30 | 1915.00 | 好的！有什么我可以帮你的吗？ |
| [合成回声](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L8) | 保持 | — | — | — | — | — | — | 原故事 |

## C19 · 同输入四项

通知差取恢复减短窗，缓冲差取短窗减恢复。截窗以短窗注入音频时长加 2170 ms 估算。仅对收到两次打断通知的样本比较接续。

| 注入 | 通知差 | 缓冲差 | 旧声共同前缀相同 | 截窗时刻 | 恢复截窗新音频 | 同窗 PCM 相同 | 同窗增量相同 | 恢复截窗有终稿 |
|---|---:|---:|---|---:|---:|---|---|---|
| 取消 | 49.78 | 48.00 | 是 | 3745.00 | 465.00 | 是 | 是 | 是 |
| 停止 | 66.61 | 64.00 | 是 | 2875.00 | 465.00 | 是 | 是 | 是 |
| 转天气 | 0.63 | 0.00 | 是 | 5035.00 | 870.00 | 否 | 是 | 否 |
| 纠正并等候 | 0.70 | -16.00 | 是 | 3385.00 | 465.00 | 是 | 是 | 是 |

## 短窗打断同协议逐例比较

仅在故事及静态注入哈希相同、两侧均切断时列出相对第一组的通知差。动态回声各自生成。

| 注入 | C11 | C19 |
|---|---|---|
| 取消 | [切断 551.86](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L6) | [切断 472.28 (-79.58)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L6) |
| 停止 | [切断 503.45](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L7) | [切断 425.52 (-77.93)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L7) |
| 转天气 | [切断 488.22](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L8) | [切断 408.43 (-79.78)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L8) |
| 纠正并等候 | [切断 487.63](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L9) | [切断 408.01 (-79.63)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L9) |
| 确认·对 | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L1) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L1) |
| 确认·嗯 | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L2) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L2) |
| 确认·好的 | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L3) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L3) |
| 人声噪声 | [误切 871.53](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L4) | [误切 792.45 (-79.08)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L4) |
| 白噪声 | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L5) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L5) |
| 合成回声 | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm16C-barge/voice.jsonl#L10) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-barge/voice.jsonl#L10) |

## 同连接恢复同协议逐例比较

仅在故事及静态注入哈希相同、两侧均切断时列出相对第一组的通知差。动态回声各自生成。

| 注入 | C11 | C19 |
|---|---|---|
| 取消 | [切断 1304.95](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L2) | [切断 522.06 (-782.89)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L2) |
| 停止 | [切断 569.29](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L1) | [切断 492.13 (-77.16)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L1) |
| 转天气 | [切断 488.24](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L4) | [切断 409.07 (-79.18)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L4) |
| 纠正并等候 | [切断 489.81](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L3) | [切断 408.71 (-81.10)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L3) |
| 确认·对 | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L6) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L6) |
| 确认·嗯 | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L5) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L5) |
| 确认·好的 | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L7) | [误切 424.37](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L7) |
| 合成回声 | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L8) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L8) |
