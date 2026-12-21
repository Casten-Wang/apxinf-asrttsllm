# Ah 或 A28 与 B、C11 的多轮同题对照

在评测根目录使用 Python 3.9 或更新版本。只需标准库。工具读取本机已有归档，不连接设备或启动推理。默认将 Markdown 写到标准输出，只有 `--write` 会重建本目录的 [comparison.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/pair15/comparison.md)。

```sh
python3 -B llm/kv_review/pair15/compare.py --write
python3 -B llm/kv_review/pair15/compare.py --json
python3 -B llm/kv_review/pair15/compare.py --baseline Ah --source B=matchB
python3 -B llm/kv_review/pair15/check_history.py
python3 -B llm/kv_review/pair15/compare.py --complete
python3 -B -m unittest discover -s llm/kv_review/pair15 -p 'test_*.py' -v
```

## 选择和去重

- 默认按多轮归档的实测版本选择混合对照。只有 Ah 就显示 Ah，只有 A28 就显示 A28，两者都到档则分别展示，不跨版本补齐。两者都缺时仍可查 B 和 C11 已有数据。可用 `--baseline Ah`、`--baseline A28` 或 `--baseline both` 明确指定对照版本。单轮适配检查不进入多轮表。详见[历史与语义附录](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/pair15/appendix.md)。
- 每版从本机 `runs/` 选一组。可以是两个独立批次 `matchB-turns-01`、`matchB-turns-02`，也可以是一份完整批次 `warm14C-turns`。允许只回收一个分片。按 `invocation.arm` 识别 Ah、A28、B、C11，另核验应用路径、配置、客户端、语料、网关源码和服务二进制摘要。分片的环境与应用签名必须相同。未合并其他开发归档或人工拼接结果。
- 自动选择优先级依次为完整单批、同前缀的两片、单片。同一级有多个前缀时要求显式传 `--source`。例如，可同时传 `--source B=matchB --source C11=warm14C`。仅为已在本地的版本指定前缀。优先级依据批次结构，与实测分数无关。没选的归档会列在表前。
- 按目录里的会话 s1、s2 各 14 个输入核验顺序、题号、音频摘要、期待词、逐轮事件和 EOS。每版每题只有一个表格位置。缺整个版本或一个分片时保留空缺。单批次缺行、重复题号、重复最终回复、同一版本两片配置不一致等情况报错，避免静默改变分母。缺最终回复保留输入行并标出。`--complete` 在无混合对照、所选版本缺批、缺最终事件或网关未对齐时返回 1，默认允许缺批。格式或校验错误返回 2。
- 每个独立服务的累计命中从零计算。合并批次先审计完整进程，再按会话分开。s2 另开连接，文字历史和推测累计重新开始，服务命中计数仍接续 s1。对 [逐轮准入包装器](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/paced14/voice.py)核验源摘要与每条准入记录的顺序、标签、温度和内存。等待发生在轮次时钟之外。此工具不代替完整安全验收。

## 读表

[对照工具](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/pair15/compare.py)为每个归档单独加载[语音审计器](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/voice_turns.py)。适配仅在内存中完成。旧版 [Ac 网关](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Ac/gateway/session_orchestrator.py#L590-L600)没有 `seq`，先核验事件镜像，再根据每连接的输入顺序推导。缺少音频失败或尾截标记时无法断言分句完整。

- **最终命中**只取模型最终事件的 `kv_hit`。开启 KV 的模型续轮作分母。服务累计值相邻差减去当前最终命中得到额外命中数。累计差可能包含取消、改写或其他未产生最终用量的请求，不能用于推算额外复用量或精确时延。无回执、明确关闭、开启后未命中、本地回复分开列出。
- **时延**依次为模型服务 TTFT、网关轮末至首包 TTFA、客户端最后一包输入至估计可听帧。最后一项由 WAV 和播放时钟复核。推测采纳时三个计时起点不同。汇总保留发生尾截或分句失败的实测起点。配对使用同会话、同题号、双方模型回复、识别完全相同的续轮，逐轮计算右减左，再取中位数。JSON 还给出所有共同模型续轮和右侧最终命中子集，含各时延的题号与分母。单次测量不能识别 KV 的净因果效果。
- **文字事实**按 [语料目录](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/catalog.json)的期待组和排除词复核。`sources` 逐组列出可重建窗口中的用户和助手题号、当前识别是否提供、答案是否包含。`assistant_only` 标出旧用户未保留、当前问题也没提供、但助手历史仍可见的目标词。词面不能判定语义纠正、否定、时间顺序等。
- **历史**按实际网关的窗口上限和 1500 字裁剪重放。`孤立助手` 表示裁剪后窗口第一条非系统消息为助手。若消息未提交、被音频通知替换或连接异常，无法重放的后续历史标未知。完整回复可被旧网关写入文字历史，即使某一分句合成失败。原始 HTTP 输入和未返回请求的 token 明细没有归档。

## 本地校验范围

初次验证时，正式多轮归档中只有 [B 的 s1](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchB-turns-01/voice.jsonl)。14 轮模型回复均对齐，旧服务未报告 KV。第 1、2、7 轮有尾截，第 4 轮有分句失败。第 10 轮用“之前住在北京，但现在住在上海”纠正了旧事实，未出现规则要求的“不”，词面给出假阴性。第 13、14 轮的“香菜”仅保留在助手历史中。

[离线测试](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/pair15/test_compare.py)另取已有 `fitAc` 核对旧字段，`fitZP04`、`devMK`、`devP` 核对真实累计增量、最终命中、关闭状态和同题差值。这些记录仅参与测试，不进入正式多轮结果。两个分片和合并批次的顺序用原有语料验证。真实整批、Ah、A28 和 C11 的全程复核需等相应归档到本机后重跑。测试会自动覆盖本机新增的对应批次。
