# B 与 C11 的同题回答、路由与前文

[逐题原文与逐行链接](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c27/cases.md)覆盖 fit 3 对加 C11 独有 1 条、正式 common 25 对与恢复 8 场。人工判断按 6 份归档原文 SHA-256 固定，原文变化时脚本拒绝沿用意见。[可复算明细](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c27/evidence.json)含输入 SHA、历史、路由、逐分句和排队时钟。

## 实测可支持的判断

- [正式 common](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c27/cases.md#L98-L127) B 和 C11 各 24/25 技术成功、23/25 归一化识别准确。B 长录音误切只剩剪辑尾句。C11 自介网址后半截合成 5 次均无声，身份主体有音频。共同成功 23 对，首响中位 838.52 / 894.13 ms，逐对 C11 减 B 中位 +7.52 ms，9 对更早。模拟持续声逐对 +5.76 ms，模拟播完 −339.52 ms，16 对更早。两臂中位首响之差 +55.61 ms 与逐对差统计量不同。模拟播放不代表物理听感。
- [算术](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c27/cases.md#L416-L431)同样识别 123 + 456，B 回答 579，C11 回答 679。错误进入第二合成分句，报告 1705 ms 语音。无人工听写，无法保证每字读音。两边均误解资产和收入比，C11 虽修复水果名称，仍泛称保暖。详细早餐的材料和步骤更齐，C11 两次模拟播完都超过 51 秒。日常 CPU/GPU 问题也答成长段，简短提示未稳定约束长度。
- [开灯](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c27/cases.md#L400-L415)的 B 回答“已经打开”缺执行凭据，缺字段保留 null。[B 网关](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm14B-common/gw.log#L142-L145)采纳推测，提前 439.6 ms。[C11 网关](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/warm17C-common/gw.log#L167-L170)走本地拒绝，模型生成及工具执行均标为 false，TTFT 不适用。识别结束 504.81 ms，首 PCM 859.90 ms，首响 889.90 ms，仍比 B 的 825.91 ms 晚 63.99 ms。
- [fit](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c27/cases.md#L7-L97)三对首响中位 813.79 / 874.48 ms，逐对差 +64.60 ms。同臂 fit 到 common 的 B 3/3、C11 4/4 条输出均完全重现。普通题[各自新建连接](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/voice.py#L136-L152)，没有前轮历史。common 的 B 25 个模型最终事件均未报 KV，C11 为 24 次模型重置，其中 23 次采纳推测，另有 1 次本地开灯拒绝。双成功且同 ASR 的 22 对模型回答，C11 提示均多 49 token，TTFT 逐对差 +0.30 ms。两套系统的[提示与路由](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L209-L235)、二进制及语音链路均有差异，无法单独归因。

## 相同天气追问，不同前文

[恢复第 4 场](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/c27/cases.md#L562-L571)的 B 从独立题拒报变为切题和追问时连续两次无凭据报晴，C11 两次拒报。追问 TTFT 为 95.34 / 44.66 ms，首响却是 608.65 / 737.29 ms。全部 8 次追问使用同一段天气录音，两侧都技术成功，前一条回答全不同。按[恢复协议](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/recovery.py#L157-L192)首响中位 714.31 / 729.08 ms。C11 前轮本地确认的 3 次都重置，TTFT / 首响中位 60.40 / 736.77 ms。前轮模型回答的 5 次都命中，共复用 611 / 881 个提示 token，中位 35.15 / 728.12 ms。打断、前文和输出长度一起变化，仅作描述，无法估计 KV 单独收益。

## 离线复现

在项目的 nx-eval 目录执行。复用现有 c20、冻结评审与测量脚本，无推理或联网。

```sh
p=llm/kv_review/c27
python3 -B -m unittest discover -s "$p" -p 'test_*.py' -v
python3 -B "$p/paired.py" | cmp - "$p/cases.md"
python3 -B "$p/paired.py" --json | cmp - "$p/evidence.json"
```
