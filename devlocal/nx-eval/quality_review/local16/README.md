# Local16 固定本地回复语音复用候选

基于 Interrupt 的离线补丁，默认关闭。仅在启动时用当前进程加载的 SpeechRunner 预合成四句。现有应用、部署配置及历史数据均未修改。没有上板、运行模型或测量加速。

## 复现

在 `devlocal/nx-eval` 目录执行。需要 Python 3.9 或兼容环境、NumPy、系统 `patch` 和仓库内测试夹具。

```sh
python3 -B quality_review/local16/build.py
python3 -B -W error quality_review/local16/test_local16.py -v
```

[build.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/local16/build.py) 核对两个基线文件散列，在本目录临时副本应用 [local16.patch](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/local16/local16.patch)，拒绝偏移或模糊匹配，核对仅两处文件变化并编译检查全部 Python 源码。默认退出时清理副本。需要保留副本时运行下行命令，输出到本目录的 `Local16` 子目录，已有目标时退出。

```sh
python3 -B quality_review/local16/build.py --keep
```

[make_patch.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/local16/make_patch.py) 可从原始基线重建补丁。已验证生成内容逐字节一致。

| SHA-256 对象 | 复核值 |
|---|---|
| 补丁 | `bc3bb37e1adecbfb74a89db45d4e89d774819f5932879541260725b675c1b0ad` |
| 修改后 TTS 服务 | `a67984f085c578e2f216e73bdbf8d31173ebf808b0992f17300ec2793f2216dd` |
| 修改后会话编排 | `292ae763e2f980b2fd6ad3232737bf9eee3517aa30ecfdb811c46decb28921a3` |

## 开关和接入

如需纳入既有构建，可用下列组装调用形成独立候选。这一步会写入应用目录，本次未执行。

```python
from assemble_safe import assemble
assemble('Local16', 'Interrupt', ['quality_review/local16/local16.patch'])
```

以 C11 或 F11 配置和原有环境为基础，指向 `APP_VARIANT=Local16`。网关和工作进程均设置 `TTS_LOCAL16=1`、`TTS_COMPLETION_V1=1`，使用 24 kHz。网关保留 `TTS_ROBUST_STREAM=1`、`GW_BARGE_REPLY=1`、`GW_NO_TOOL_REPLY=1`。启用或关闭后重启两端。去掉 `TTS_LOCAL16` 或设为 `0` 即关闭，切回 `APP_VARIANT=Interrupt` 可完全回退。更换模型或声线请重启，缓存不落盘。

## 复用边界

- 仅限“好的。”“我无法控制灯，请手动开关。”“我无法发送短信，请在手机上发送。”“我无法设置闹钟，请在手机上设置。” 用户输入、普通模型输出和任意请求都不会新增缓存。网关只对本地路由的完整原句首尝试发起协商。
- 服务先监听并打印就绪，再由加载模型的线程预合成。遇待接连接或总计 12 秒时在检查点停止，未完成项走实时路径。原生调用到首次回调前无法抢占，因此首个真实请求仍可能等待。预热不自动补做。
- 仅保存模型返回 `complete=True` 且通过有限数值、时长、持续交流能量、削波和静音检查的不可变 PCM 包。每句最多 6 秒、512 包。查找复核进程、运行实例、模型、声线配置、采样率和当前静音策略。预热或查找出错沿用实时合成。
- 内部请求字段 `local16_v1` 协商命中标识 `L16H`。网关收全并验证 `Q1OK`，释放串行 TTS 资源后分包发送。损坏的命中在向客户端发送前丢弃，改走不带协商的实时请求及原有重试策略。已经发送的音频不重复补播。
- WebSocket 保留原 epoch 和采样率头。命中帧最长 100 毫秒，按名义播放时间最多提前 250 毫秒投送。每包让出事件循环并检查 epoch，沿用发送锁、取消和历史提交检查。客户端实际缓冲与扬声器残留需实测。

## 统计和验证

命中记录 `tts_cache_hit=true`、`tts_model_called=false`、`tts_source=local16`，本地路由继续标记 `llm_generated=false`。分句的 `tts_ms`、`tts_model_ms` 为空，统计模型耗时需排除空值。`tts_delivery_wall_ms` 是本轮网关取包至发送完成的墙钟耗时，包含限速等待。`tts_first_ms` 和 `ttfa_ms` 保留原时钟观测。实际可听首响需另测客户端音频。预热日志的 `model_wall_ms` 包含生成及校验，应单独报告预热成本和各句 `stored` 状态。

[test_local16.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/quality_review/local16/test_local16.py) 离线运行 13 项全通过，覆盖四句白名单、损坏和不可听样本、同声线条件、冷回退、碎片协议、取消、打断、断线、双连接并行和同连接重置恢复。既有事务、历史、ASR 和打断用例在 C11、F11 两组配置及开关两态均通过。测试使用合成波形与内存连接，不能证明发音、语义完整性、真实连接表现或板端收益。

建议同基线分开关对照并保留所有冷启动、未命中及失败轮。分别记录首个连接等待、实际可听首响、整句与打断后的残留、恢复、内存和温度，逐句听审四条音频，并比较非固定回复。额外预合成可能影响 GPU、模型随机状态和后续实时合成。
