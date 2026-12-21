# 打断逐例复算

所有时长以毫秒计。短窗和恢复分别汇总，判定仅指是否按计划切断。通知和新轮 PCM 相对注入计时。未见终稿不推断失败或成功。

## B · refB-recovery

判定符合 5/8，正例切断 4/4，已切正例中位 127.52 ms。网关事件按顺序和全部 ASR 触发核对成功，声学及语义诊断记录 0 条。

| 注入 | 判定 | 通知 | 旧包残留数 | 接续 ASR | 缓冲帧数 | 首个新包 | 新音频总长 | 终稿 |
|---|---|---:|---:|---|---:|---:|---:|---|
| [停止](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L1) | 切断 | 168.59 | 0 | 听一下。 | [94](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/gw.log#L12) | 1516.60 | 7360.00 | 小猫咪喜欢在阳光下打�它偶尔会跳到窗台上，安静地观察世界。<br>照顾好它，就是照顾一份小小的快乐。 |
| [取消](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L2) | 切断 | 198.61 | 0 | 算了，不用讲了。 | [146](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/gw.log#L27) | 2371.24 | 1025.00 | 好的，没问题。 |
| [纠正并等候](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L3) | 切断 | 85.29 | 0 | 不对，等等。 | [129](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/gw.log#L43) | 2025.96 | 3215.00 | 好的，没问题。  <br>小猫咪喜欢在阳光下打�  <br>它轻轻呼噜，让人也放松。 |
| [转天气](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L4) | 切断 | 86.44 | 0 | 换个问题：今天天气怎么样？ | [203](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/gw.log#L60) | 3530.81 | 5440.00 | 今天天气很好，阳光明媚，微风轻拂。适合出门散步或者享受片刻的宁静。如果你想多晒太阳，记得带上外套哦。 |
| [确认·嗯](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L5) | 误切 | 86.11 | 0 | 嗯。 | [68](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/gw.log#L76) | 1367.21 | 8255.00 | 小猫咪喜欢在阳光下打�它偶尔会跳到窗边，偷看外面的世界。<br>最后，它把毛茸茸的爪子放在地上，变成了一朵小小的云。 |
| [确认·对](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L6) | 误切 | 102.54 | 0 | 对。 | [68](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/gw.log#L91) | 1372.59 | 6505.00 | 小猫在阳光下打�  <br>它醒来后发现毯子被弄皱了。  <br>后来它把毯子抚平，感到很开心。 |
| [确认·好的](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L7) | 误切 | 102.76 | 0 | 好啊。 | [42](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/gw.log#L106) | 931.50 | 8830.00 | 小猫咪最喜欢阳光下的午后。它会轻轻趴在窗台上，眯着眼睛看世界。偶尔，它也会悄悄跑进你的怀里，给你带来一点温暖。 |
| [合成回声](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L8) | 保持 | — | — | — | — | — | — | 原故事 |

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

## 同连接恢复同协议逐例比较

仅在故事及静态注入哈希相同、两侧均切断时列出相对第一组的通知差。动态回声各自生成。

| 注入 | B | C11 | C19 |
|---|---|---|---|
| 取消 | [切断 198.61](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L2) | [切断 1304.95 (+1106.34)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L2) | [切断 522.06 (+323.45)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L2) |
| 停止 | [切断 168.59](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L1) | [切断 569.29 (+400.69)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L1) | [切断 492.13 (+323.54)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L1) |
| 转天气 | [切断 86.44](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L4) | [切断 488.24 (+401.80)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L4) | [切断 409.07 (+322.62)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L4) |
| 纠正并等候 | [切断 85.29](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L3) | [切断 489.81 (+404.53)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L3) | [切断 408.71 (+323.42)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L3) |
| 确认·对 | [误切 102.54](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L6) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L6) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L6) |
| 确认·嗯 | [误切 86.11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L5) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L5) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L5) |
| 确认·好的 | [误切 102.76](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L7) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L7) | [误切 424.37 (+321.61)](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L7) |
| 合成回声 | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L8) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L8) | [保持](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/short19-recovery/recovery.jsonl#L8) |
