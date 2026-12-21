# 图集：Qwen3-TTS 首包链路

按“严格 UML 用 PlantUML、版式类用 draw.io”分工。

| 文件 | 类型 | 用途 |
| :--- | :--- | :--- |
| `tts-first-audio.puml` | UML 时序图 ×2 | 首包路径（优化前 / 优化后），含 prepare 瓶颈与 graph 复用分支 |
| `tts-flow.drawio` | 非 UML 块图 | 三层泳道（服务层 / 模型进程 / 播放）+ 右侧拆账注释，可在 draw.io 里拖 |
| `tts-flow.svg` | 渲染结果 | 同一版式的静态预览，浏览器直接打开 |
| `pipeline_flow.svg` | 非 UML 流程图（定稿） | **全链路当前状态**：说话期 / TTFA 361.7 ms 三段甘特 / TTS 首包内部拆账 |
| `pipeline_flow.puml` | UML 活动图 | 同一条链路的控制流（含 spec ASR 的取消分支、SIGSTOP 区间） |
| `pipeline_sequence.puml` | UML 时序图 | 四服务 + 客户端的报文级时序，标出每段耗时 |
| `pipeline_flow.svg.png` | 渲染结果 | 2× 导出的 PNG，直接贴报告 |
| `timeline.svg` | 泳道时间轴（数据驱动） | **一轮对话的真实事件时间轴**：ASR / LLM / TTS / 播放 四条道，块的重叠、SIGSTOP 暂停、起播欠载一眼可见 |
| `timeline.png` | 渲染结果 | 2× 导出（3120 px），直接贴报告 |
| `timeline_before.svg` / `.png` | 泳道时间轴（优化前） | base `.so` + 关 spec/SIGSTOP + hangover 18 + 首包窗口 4 帧的实测；TTFA 1869、句间推算空 1.38 s |
| `timeline.json` | 原始打点 | 逐事件（每条 delta、两段 TTS 完成时刻、首帧 PCM） |
| `timeline_chunks.json` | 原始打点 | 同上 + **每个音频包的到达时刻**，用来算欠载 |
| `timeline_before.json` | 原始打点 | 优化前那一轮 |
| `run_baseline_turn.sh` | 复现脚本 | 切 base `.so` → 跑一轮 → 自动恢复优化后配置并校验 |
| `gen_timeline.py` | 生成脚本 | 读 `timeline.json` 出图；换一轮数据重跑即可，几何全部由实测值算出 |

## 泳道时间轴（`timeline.*`）

```sh
ssh orin 'cd ~/Projects/users/wangchaofan/apxinf-voice && .venv/bin/python bench/turn_bench.py \
  --wav bench/input_zh_weather.wav --rounds 3 --timeline /tmp/tl.json'
scp orin:/tmp/tl.json docs/diagrams/timeline_chunks.json
cd docs/diagrams
python3 gen_timeline.py --timeline timeline_chunks.json --out timeline.svg \
  --title "一轮语音对话的时间线（优化后，真实打点）"
python3 gen_timeline.py --timeline timeline_before.json --out timeline_before.svg \
  --no-spec --no-stop --title "一轮语音对话的时间线（优化前，同机同输入实测）"
# 2× PNG（别用 qlmanage，它出方图有留白）
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new \
  --force-device-scale-factor=2 --window-size=1560,850 \
  --screenshot=timeline.png "file://$PWD/timeline.svg"
```

坐标口径：横轴 0 = 开始上传；`turn_end = first_pcm - ttfa` 反推服务端收句时刻
（`t_end` 是客户端发完 500 ms 尾静音的时刻，比服务端 hangover 触发晚约 360 ms，不能当原点）。

## 重新生成

```sh
python3 devlocal/cuda-qwen3-tts-s3/scripts/gen_diagrams.py
```

`tts-flow.svg` 与 `tts-flow.drawio` 由同一份 `BOXES` 列表生成，改数据即可，两图不会走形。
`tts-first-audio.puml` 手写，改时序需要人工改。

## 渲染 PlantUML

本机没有 JRE，无法就地渲染。二选一：

```sh
# 1) 装好 JDK 后
brew install plantuml
plantuml -tsvg docs/diagrams/tts-first-audio.puml

# 2) 不装东西：VSCode 装 PlantUML 扩展后 Alt+D 预览
```

## 数字来源

`timeline.*`（2026-12-10）：TTFA 360.3 ms；ASR 170 ms 全藏进 hangover；
LLM 首 token +70 ms、第一个逗号 +212 ms、SIGSTOP 暂停 117 ms、2.38 s 生成完；
TTS 句1 整句 1.48 s（首包 118 ms）、句2 2.41 s。

**播放侧按逐包到达实测**（`timeline_chunks.json`，10 个包，160/320/640/800/160/320/640/1280/2560/80 ms）：
句2 首块 3.01 s 到、句1 播完 3.51 s → **句间无空档**；但首包即起播时前 0.9 s 有
167 + 283 ms 两处欠载（预缓冲 ≥ 283 ms 即消除）。
> 早前版本把「句2 整句合成完」当成「句2 音频开始到达」，误算出一个 1.83 s 空档，已撤回。

`timeline_before.*`：TTFA 1869 ms（ASR 171 + TTFT 70 + 等逗号 178 + 首包 1449 + 回传 37），
TTS 句1 RTF 1.72 / 句2 1.11，句间按首包时延推算空 ~1.38 s。

`pipeline_flow.*`（2026-12-10 定稿）：TTFA 1977.0 → **361.7 ms**，拆为 LLM 70.2 /
等首逗号 173 / TTS 首包 117.8；说话期的 192 ms hangover 与 165 ms ASR 重叠，
收句后只等 0.5 ms。数据见 `docs/orin1_optimized.md` §A/§D。

`tts-flow.*`（早期）：TTFA 1978 → 786 ms，首包 1742 ms 拆账
（codec prepare 1000 / 前级 400 / AR 8 帧 288 / prefill 27）。
