# 阶段归因复核补记

[stages.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/stages.py) 已修复 [初次复核](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/findings.md) 中的时长缺失问题。删除一条时长后的 `fitZP04` 副本保留 7 条阶段首响，按 PCM 时长加权的断流率只取 6 条同时有正时长和断流观测的样本。`stall_rate_n`、`stall_rate_pcm_ms`、`stall_rate_underrun_ms` 可复算分母和分子。若全部缺失则比率留空。`retry_known_n`、`tail_cut_known_n` 分别标出可核验完整重试和尾裁记录的轮数。

## 如何读配对表

- `stage_scopes` 给出各批次及重叠子组的输入并集、配对资格、时钟可测数、排除原因和严格子集数。`stage_exclusions` 保留逐项理由。准备轮和插话不进阶段对比。两侧都未形成批次对比时请先查覆盖表。
- `stage_pairs` 和 `stage_deltas` 均为候选减基线。`strict` 要求同一输入、相同记录历史、当前 ASR 与最终回复逐字相同。`strict_model` 还要求两侧均有模型回复证据。`strict_model_same_clauses` 进一步要求记录的 TTS 分句序列逐句一致。未核验系统提示、实际发音或语义质量。
- `subset_n` 是子集大小，`n` 是两端均有值的指标分母。`different_reply` 和 `any_local` 可重叠。客户端三段按轮相加等于网页持续首响，均值可相加，中位数通常不可相加。服务端指标可能重叠。

## 开发记录

`fitB03` 对 `fitZP04` 有 3/7 条可比，2 条回答不同。唯一严格同文样本 `w00_weather` 的持续首响差为 +43.10 ms，三段差为 +12.59、+30.51、0.00 ms。两侧 TTS 分别为 3 句和 2 句，完整同分句为 0 条。多轮可配 0/4 条，无法据此判断多轮或固定分句性能。

在 `devlocal/nx-eval` 目录执行以下命令即可回归和生成报告。输出目录须为新目录或已由语音报告工具生成的目录。

```sh
python3 -B -m unittest quality_review.test_population quality_review.test_stages -v
python3 -B stages.py --out quality_review/fit_stages B=runs/fitB03 ZP=runs/fitZP04
```
