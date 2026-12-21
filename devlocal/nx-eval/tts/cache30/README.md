# Cache30 离线可行性判断

**现状下不建议在 Edge28 单改网关启用缓存。** 这里没有在线补丁、配置开关或 PCM 文件。逐条证据与容量曲线见 [replay.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/cache30/replay.md)，全量结构化记录见 [replay.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/cache30/replay.json)。

## 复算

在 [nx-eval](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval) 内运行以下命令。依赖现有项目与 NumPy。命令只读 B 归档与本地源码，无需服务。核验失败退出 2，报告只显示错误。

```sh
python3 -B -W error tts/cache30/test_replay.py
python3 -B -W error tts/cache30/replay.py
```

- [evidence.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/cache30/evidence.py) 通过归档摘要校验 B 源码、用例和客户端，按连接、轮次、epoch、ASR、回复、结束与空闲事件核对。只执行哈希固定的本地分句器与文本方法。按原始 delta 复原续句属性和首试朗读文本，要求每句与事件相符。
- [audit.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/continuity27/audit.py#L77-L153) 复核 24 kHz 单声道 s16le 包与分句边界和 5 ms 活动窗。排除失败、截尾、重试、低活动、异常短音与过长静音。还要求原生文本顺序匹配、末次完成、首试和末次文本相同。此筛查无法单独证明所有字都朗读正确。
- [replay.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/cache30/replay.py) 模拟按连接、音色、配置摘要、音频格式及实例代次隔离。原文、首试朗读文本、续句属性须精确相同。条目在轮末才加入，命中按最近使用更新，容量仅计原始 PCM 字节。两种收紧原轮条件的口径用于评估敏感性。B 缺少实例与播放凭据，宽松列假设同名音色与配置在单连接中保持不变，严格列保留缺证据的结果。
- [test_replay.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/tts/cache30/test_replay.py) 在内存中变换连接、身份、属性、取消、投机、包和归档，验证异常处理与 LRU。测试中的假想播放凭据为布尔变量，只用来检查离线准入规则。

## 为什么单改网关不足

1. [send_audio](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Edge28/gateway/session_orchestrator.py#L1046-L1059) 只确认 WebSocket 写入。包头只有 epoch 与采样率。[浏览器](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Edge28/web/index.html#L182-L218) 可能丢弃包，自然结束也只清理音源。[新 epoch 或打断](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Edge28/web/index.html#L247-L260) 可停止已经调度的音频。正常播放完和排队途中终止，在网关可以有完全相同的发包及提交记录。[压测客户端](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/voice.py#L136-L150) 也只估计队列时间。
2. [worker 现有协议](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Edge28/workers/qwen3_tts_server.py#L8-L10) 可选返回 EOS 状态，未向网关提供实例代次。同端口或相同路径可能换过模型或音色。可行方案是实例内存隔离，重启失效，或逐次核验带进程随机代次的身份。
3. [投机采纳](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Edge28/gateway/session_orchestrator.py#L2244-L2253) 和 [正式提交](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Edge28/gateway/session_orchestrator.py#L2434-L2468) 之间仍可能失败。预合成、取消、未提交或只提交用户和音频异常提示，都不能作为正常完整回复入库。若只测采纳后处理的后续句，逐句匹配机会从 14 次降到 6 次。

## 后续实验边界

需由客户端对连接、轮次、分句序号、一次性标识与完整包范围进行逐次确认，只有全部自然播放结束才发送完成事件。网关在真正提交后才提升已确认项。每包发送前后检查 epoch 并让出事件循环，取消、重置、断开或过期立即作废。限制暂存和常驻负载，保留原分包。命中需独立报告回放耗时，区分模型来源，记录推理尝试与重试为零并将模型耗时留空。实测仍需同输入基线及开启组，核对播放首声、第二句、断音、静音、取消与旧包。B 的重复率和耗时不能直接外推至 Edge28。
