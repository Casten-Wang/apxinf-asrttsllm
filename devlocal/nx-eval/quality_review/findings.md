# 多轮、终点与恢复统计复核

## 原始开发与参考记录

| 样本 | 实收 | 性能或探针有效 | 通过 | 应当如何解读 |
| --- | ---: | ---: | ---: | --- |
| fitB03 | 3 | 3 | 3 | 只有常规输入 |
| fitZP04 | 9 | 9 | 9 | 3 常规、2 准备、4 多轮计分 |
| refB-common | 25 | 24 | 24 | `w_30s` 提前触发缓冲上限且意外打断。有效样本中 8 条的最大活动区断流超过 300 ms，3 条带尾裁 |
| refB-controls | 8 | 8 | 8 | 8 次请求均有发送时间，唯一终稿均由 `explicit_eos` 触发 |
| refB-recovery | 8 | 8 | 5 | `b_en`、`b_dui`、`b_haode` 误切，追问仍成功 8/8 |
| refB-wire | 10 | 10 | 10 | 传输断言通过 |

[stages.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/stages.py#L27-L62) 的 `all` 排除准备轮和插话，两个 fit 组分别为 3 和 7。可配对 3 条，其中同答 1 条，多轮可配对 0 条。建议列出同输入并集、有效配对数、同答数和每指标分母。以上数据不支持多轮提速结论。

## 副本反例与已修复项

- [assess.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/assess.py#L124-L178) 在历史中计入提交结果。仅改变准备轮 `s1_t02` 的尾裁及未提交或保留语音提示标志时，修复前后续 4 轮仍配对，修复后均以 `history_mismatch` 排除。相同记录状态仍可配对。冲突或无法识别的状态令后续历史不可验证。未记录提交结果的旧数据沿用原历史假设。
- [voice_report.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/voice_report.py#L91-L124) 保留请求意向及实际触发。将一条控制改成自动终点后，按请求可测 8/8，严格接受且可测 7/8。旧格式可缺发送时间和接受字段，但须有唯一明确的终稿触发。
- [恢复分母](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/voice_report.py#L238-L298) 核对实际注入摘要及录制清单。改错一条后，全量尝试仍有 8 条，有效追问和成功首响均为 7 条。动态回声只核对记录的摘要和清单，严格配对不含回声。此处未重新读取注入音频计算摘要。

## 尚需区分的结论

技术通过可伴随尾裁或错误回答。副本中“我的名字不是小明”命中“小明”，而“我叫小张”虽未命中仍进入阶段延迟。语义和听感应单列复核。另将一条 `audio_ms` 删除时，阶段汇总在时长求和时报 `TypeError`。建议缺时长时保留首响，按时长归一化的断流率另列可用分母。本次未改阶段脚本。

## 复现

在 `devlocal/nx-eval` 目录运行以下命令，离线 44 项通过。反例只改临时副本或内存数据。

```sh
python3 -B -m unittest test_assess test_history_pair test_matched test_recovery quality_review.test_population quality_review.test_endpoint_recovery -v
```
