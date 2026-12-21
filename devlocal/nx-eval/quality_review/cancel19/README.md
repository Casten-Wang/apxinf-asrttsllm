# C11 打断、停声和回复复核

[基线 B](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/refB-recovery/recovery.jsonl#L1-L8) 和 [C11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L1-L8) 各有 8 次故事播报中的注入，每种只试一次。C11 的 `matchC13` 是采集标签。两组各有 4/4 正例收到打断通知，均无整条漏切。B 把 3/3 附和都切掉，C11 为 0/3。各自合成的回声均未误切。结构通过从 5/8 到 8/8，改善来自附和。C11 代价是四个正例切断通知中位 529.55 ms，B 为 127.52 ms，按相同输入逐条相减的中位数为 +403.16 ms。最近秩 p95 为 1304.95 和 198.61 ms，各只代表一条最慢记录。

## 旧音频还播了多久

下表单位为 ms。前两列通知都从 `inject_ms` 算。末列表示通知到达时模拟播放器丢弃的未播 PCM 时长。其余音频列仅列 C11，均以注入时刻为零点。活跃合计只统计达到能量阈值的完整窗，双活跃代表用户和旧故事同窗有声。

| 注入 | B 通知 | C11 通知 | 差值 | 旧声活跃合计 | 双活跃合计 | 最后活跃窗末 | 旧包排播止点 | 丢弃量 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [停止](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L1) | 168.59 | 569.29 | +400.69 | 550 | 540 | 560 | 569.29 | 326.38 |
| [取消](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L2) | 198.61 | 1304.95 | +1106.34 | 890 | 560 | 950 | 971.18 | 0 |
| [不对，等等](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L3) | 85.29 | 489.81 | +404.53 | 470 | 420 | 480 | 489.81 | 404.53 |
| [换问天气](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery.jsonl#L4) | 86.44 | 488.24 | +401.80 | 470 | 420 | 480 | 488.24 | 167.86 |

- `p_cancel` 在注入后 560.3 ms 收到最后一包旧音，旧队列提前 333.77 ms 排空。因此 1304.95 ms 是通知延迟，不能解读成持续覆盖用户 1.3 秒。另三条在通知时仍有排播。B 的四条旧声活跃合计依次为 160、190、80、80 ms，双活跃为 150、100、70、30 ms。B 和 C11 分别收到 7 和 4 次打断，通知后旧轮 PCM、文本增量与最终回复计数均为零。此结论只覆盖采集时间窗。
- [原采集逻辑](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/recovery.py#L76-L150)等模拟起声至少 180 ms、最近 10 ms 有声且仍在说话才标记注入，此后[按 16 ms 块发送](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/recovery.py#L272-L289)，首个完整块的发送目标在发送阶段起点后 16 ms。通知时差包括分包、传输、VAD、取消清理及事件返回。两个版本的故事输入、追问和七条静态干预 PCM 哈希一致，生成故事首句、队列余量、注入相位可能不同。动态回声取各自实际排播，不作同波形配对。短窗打断采集的起点、能量窗口和结束条件不同，不能合并统计。
- [复算](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/cancel19/audit.py#L32-L86)按旧轮 WAV 里所有包的字节偏移取样，用到达时间与上包末端重建排播，断流重启加 20 ms，通知时裁去未来部分，完全未播的节点不延长止点。参照原采集插值至 16 kHz。模拟用户输入从 `stages.injection.start_ms` 开始，未加逐包调度抖动。两路按注入起点对齐，10 ms 完整窗 RMS > 1% 满幅算活跃，末尾不足 10 ms 舍去。单独看用户能量段时以注入文件开端为零，连续活跃窗编号差大于 5 才分段。这只估计数字音频重叠，不代表真人听感、麦克风回录或物理停声。

## 首段为何可能漏掉

[取消输入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/recovery_p_cancel_inject.wav)有两个能量段，20–500 和 820–1560 ms。B 识别为“算了，不用讲了。”，C11 只保留“不用讲了。”。从第二段起点到通知为 484.37 ms，接近 29 × 16 = 464 ms 的名义连续语音门限。`p_wrong_wait` 也有两段，10–440 和 760–1190 ms，却在第二段开始前约 271 ms 已经通知，文字也完整。仅看波形段长不能判断究竟走了哪条分支。

[环境](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/matchC13-recovery/env.json#L77-L99)配置 29 帧，B 默认 4 帧。25 帧相差 400 ms，和三条约 401–405 ms 的增量吻合。[C11 提前识别](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L2454-L2475)只在第 11 个连续有效帧尝试一次异步部分识别，前缀表不含“算了”“不用讲了”或“听一下”。[决策](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L2564-L2607)在后续有声帧读取探针，未命中可走持续语音门限。[未确认即遇静音](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L2710-L2724)会清除探针并只留 4 帧。由此推测首段可能没能连续达标，停顿后从第二段重计。也可能有回声过滤、VAD 或识别偏差。该批次无逐帧决策记录，不能确证首段被清理、探针命中与否或具体耗时。

[以往短窗记录](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/interrupt_findings.md)里，diagV 的 5 次探针均未命中，5 次按 29 帧切断，另有 4 次静音重置。diagV、devJS、devJS23 都误切了一种多人说话噪声，白噪声未误切。此处没有 C11 的噪声样本。B 的附和实际在约 86–103 ms 误切，不能据此次结果直接把 C11 全局门限降回 4 帧。

## 接续回答是否可用

表内时长均为 ms。起点改为注入最后一块发送完成。ASR 到包为客户端收到 `asr_final` 到收到第一包新轮 PCM。起声沿用采集器首个达到阈值的排播时间。没有切断的对照项只有原故事，不能算成接续首响。

| 正例 | B 输入末到起声 | C11 输入末到 ASR | ASR 到包 | 包到起声 | C11 输入末到起声 | C11 通知到起声 |
|---|---:|---:|---:|---:|---:|---:|
| 停止 | 859.79 | 775.58 | 338.20 | 50 | 1163.78 | 1300.8 |
| 取消 | 844.74 | 758.79 | 314.84 | 50 | 1123.63 | 1395.6 |
| 不对，等等 | 859.53 | 775.71 | 336.80 | 50 | 1162.51 | 1889.5 |
| 换问天气 | 694.51 | 351.00 | 483.08 | 50 | 884.08 | 3261.8 |

- **人工文本复核。** 两边 `p_stop` 都识别为“听一下。”。C11 [同音兼容](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L64-L75)进入 `wait`，`p_cancel` 为 `stop`，`p_wrong_wait` 为 `wait`，三次均本地回复“好的。”且未续讲，均记录 `llm_generated=false`。目录没有注入句的完整参考转写，不能把动作正确算成识别完全正确。C11 切题后说明无法获取实时天气，8 次天气追问也都说明此限制。4 个未切断对照均完成三句小猫故事。
- B 的停止和等待后继继续讲猫，等待先说“好的，没问题。”。这是新轮内容错误。两条及 `b_en`、`b_dui` 的新轮文本和合成子句含 U+FFFD。B 取消只确认，切题与该次天气追问都无依据断言实时天气。B 的等待和切题各有一个 `tts_clause.tail_cut`，结构仍通过。C11 这 8 条的响应和追问没有这些标记。两组追问都在同连接排空后恢复 8/8，输入末到起声的中位数为 714.31 和 729.08 ms。[原断言](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/recovery.py#L168-L237)对接续仅要求非空识别，对追问另检查识别参考。事件完整、文本正确及声音可懂应分开记录，未进行听辨。
- 三个 C11 确认均触发 46 帧中性句端点，名义约 736 ms。网关上报 TTS 首块耗时 150.62–173.99 ms，[额外预缓冲](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L3856-L3879)实耗 160.31–160.70 ms。三个“好的。”的原始完整 PCM 哈希相同，均为 305 和 160 ms 两包。B 三条采用推测结果，ASR 最终事件到首包仅 1.47–2.70 ms，其中两条内容错误。这个差距混合了路径与内容差异，不能直接当作模型退化。通知到起声还包含用户剩余发言时间，尤其是切题长句。

## 建议按验证优先级推进

1. 给会话、注入和轮次加共享标识，记录首个 VAD 帧、探针请求和返回、清空原因及连续帧数、决策、取消请求、旧任务结束、WebSocket 发送和客户端接收。分端用单调时钟算差值，避免直接相减未同步时钟。客户侧另测真实回录停声。[当前实现](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Interrupt/gateway/session_orchestrator.py#L994-L1020)先等旧任务和推测清理再通知，只有证实这里耗时显著才试提前发送。前提是先使旧轮失效并串行化发送，再测在途旧包、二次打断、重置与断连。
2. 优先对双段取消做开关实验。尝试保留 350–450 ms 的未确认片段用于上下文，在短暂停顿或第 18–22 帧追加至多一次识别。只允许高置信完整停止短语提早确认，避免仅听到“不用”就切，禁止把两个附和的有效帧直接相加。过期、回声、换轮、重置要清空。保留持续语音兜底。测试孤立短停、双段、否定与混合请求、同音、长附和、真人复述、多人噪声及实房回声。同步统计意图完整性、误切、漏切、旧声覆盖、额外识别开销和终端延迟。
3. 独立试验本地确认慢的问题。比较仅对 `local_barge` 缩短预缓冲或复用[已验证完整的固定语音候选](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/local16/README.md)。另外独立试验明确结束指令的端点，覆盖后接解释、停顿后换题和撤回。验证首尾完整、无断流、声线、二次切断、启动开销和取消回退。上述候选没有在本批运行，不能预支提速或扣减通知延迟。

## 离线复现

在 [nx-eval](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval) 下执行，依赖 NumPy。审计器绑定这两份归档及网关源码哈希，复用 [interactions15](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/interactions15/compare.py) 的结构和媒体校验，独立复算旧音频、事件时差及接续内容标记。若更换输入，须另审内容和来源。手审结论仅适用于这两批。

```sh
python3 -B quality_review/cancel19/audit.py
python3 -B -W error quality_review/cancel19/test_audit.py -v
```

[明细](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/cancel19/audit.json)含输入哈希、能量段、排播、逐轮 ASR、合成子句、最终文本和追问。`island_start_to_notice_ms` 为负表示在该段开始前已收到通知。[8 项测试](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/cancel19/test_audit.py)覆盖整包取消、排空、能量阈值、分母、接续文本、确认音频、损坏哈希、缺事件和旧包。连续两次复算的明细 SHA-256 均为 `2ef52d7c807c156d4d86ee00b6f0a714f878625f54093efd0ef7b649b3c2ce16`。
