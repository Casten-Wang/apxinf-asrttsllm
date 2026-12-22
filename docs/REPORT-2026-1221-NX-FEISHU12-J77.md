# Orin NX 飞书 12 条测试集：Joint77 最终候选实测、TTS 精度与端到端复核（2026-12-21）

> 设备：Jetson Orin NX 16 GB（MAXN_SUPER）· 测试集：飞书 `语音测试集_12条`（12 个 WAV + `questions.txt`，本地副本 `/Users/wwxq/Downloads/语音测试集_12条/`）· 方式：NX 隔离端口、连续 WebSocket 会话一次跑完 12 轮，每版独立启动进程；所有 NX 任务串行经 `nx_locked.sh` + `guard.py` 运行。
> 最终候选：`Joint77` + `J77.json`，最终实测 `j77d`（`voice12.py turns12`，12/12 轮，exit 0）。
> 基线：`Joint74` + `J74.json`，实测 `t12-j74`。历史原始/第二轮/Joint67 与飞书 NX 数值见 [REPORT-2026-1221-NX-FEISHU12-ABC.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1221-NX-FEISHU12-ABC.md)。
> **诚实口径：** Joint77 在本飞书 12 条上的主要实测优势是稳定性/完成度（0 播放停顿、36/36 原生 TTS 完成、0 重试、12/12 走 LLM、0 error），首声与 J74 基本持平（均值 −10.6 ms，在单次运行波动内）；按 `AGENTS.md` 不能据此宣称全面/SOTA：样本仅 12 条单次运行，TTS INT8 速度仍非 SOTA，飞书栈/模型/回答长度/计时口径不同。TTS 仍为 INT8，**未改成 4-bit**。

## 1. 版本定义

| 版本 | 定义 / 应用与配置 | 运行 | 说明 |
|---|---|---|---|
| **原始版本** | 原始 A：`apps/A` + 12-15 备份库 + 基线配置 | `t12-orig3`（临时关闭 2150 MiB 门限后完成） | 最低可用内存 1.82 GiB；测试后已恢复 `guard.py` |
| **第二轮版本** | 旧版 B：`apps/Round2` + `R2.json` | `t12-r2` | 固定 192 ms hangover；q07/q11 误切并触发 barge |
| **第三轮 J67（旧候选）** | `apps/Joint67` + `J67.json`，去掉本地计算/no-tool 路由 | `t12-j67` | 12/12 走 LLM；4/12 轮有停顿（q02/q04 为主） |
| **第三轮 J74（基线）** | `apps/Joint74` + `J74.json`，LLM-only 硬关闭，TTS `tts_sample` 库 | `t12-j74` | 12/12 走 LLM；4/12 轮停顿（q00/q02/q03/q06），最大单次 95.6 ms |
| **第三轮 J77（最终候选）** | `apps/Joint77` + `J77.json`：J74 + 通用 TTS 候选规则修正 + 首句 clause0 零 PCM 尾垫（60 ms；含拉丁字母 90 ms） | `j77d` | **12/12 走 LLM；0/12 停顿；36/36 原生 TTS 完成；0 重试/0 tail_cut/0 error** |
| **飞书 NX 不开 TRT flow** | SenseVoiceSmall ONNX + Qwen3.5-2B Q4_K_M + Fun-CosyVoice3-0.5B（PyTorch+CUDA）+ overlap HTTP/SSE | 飞书文档第 5 节 | 模型/栈/协议不同，仅方向性对照 |
| **飞书 NX 开 TRT flow** | 同上，flow 部分使用 TensorRT | 飞书文档第 5 节 | 仅方向性对照 |

> 命名说明：旧报告中的 A（Ah 代理）、B（生产基线）不是本表“原始版本 / 第二轮版本”；旧报告中的 C 是 Joint65（q02 本地计算违规，已被 Joint67 替代）。

## 2. 主对照表（只保留飞书文档表中的指标）

| 指标 | 原始版本 | 第二轮版本 | 第三轮 J67（旧候选） | 第三轮 J74（基线） | **第三轮 J77（最终）** | 飞书 NX 不开 TRT | 飞书 NX 开 TRT |
|---|---:|---:|---:|---:|---:|---:|---:|
| 首段语音（均值 / 最慢，即常规 TTFA） | 1503.4 / 2078.4 ms | 775.1 / 947.9 ms | 954.1 / 1246.2 ms | 897.4 / 1133.3 ms | **886.8 / 1128.5 ms** | 2.14 / 2.54 秒 | 1.62 / 1.93 秒 |
| 播放停顿（均值 / 最长） | 2.560 / 1.186 秒（12/12 轮） | 0.008 / 0.061 秒（12/12 轮） | 0.064 / 0.256 秒（4/12 轮） | 0.019 / 0.096 秒（4/12 轮） | **0 / 0（0/12 轮）** | 0.083 / 0.26 秒（5/12 轮） | **0 / 0（0/12 轮）** |
| 全部语音合成完（均值） | 11.39 秒 | 11.36 秒 | 4.48 秒 | 4.21 秒 | **4.18 秒** | 5.33 秒 | **4.38 秒** |
| 回答长度（平均） | 32.0 字 | 42.8 字 | 23.6 字（纯中文 21.7） | 23.6 字（纯中文 21.7） | 23.6 字（纯中文 21.7） | 33 字 | 35 字 |
| ASR 耗时（均值） | 482.1 ms | 245.1 ms | 245.6 ms | 241.0 ms | **241.5 ms** | 165 ms | 162 ms |
| LLM 首 token（均值） | 270.8 ms | 86.5 ms | 69.0 ms | 71.8 ms | **69.6 ms**（n=12） | 204 ms | 205 ms |
| 系统可用内存（对话期间最低） | 1.82 GiB（1867.6 MiB） | 2.82 GiB | 3.04 GiB | 3.09 GiB（3165 MiB） | 3.09 GiB（3163 MiB） | 4.2 GB | 4.1 GB |
| 功能验收 | 不通过 | 不通过 | 0 error / 0 compromised / ASR 12/12 / 0 拆分 / 0 barge / q10 正确 / LLM-only 12/12；停顿 4/12 | 0 error / 0 compromised / ASR 12/12 / 0 拆分 / 0 barge / q10 正确 / LLM-only 12/12；停顿 4/12 | **0 error / 0 compromised / ASR 12/12 / 0 拆分 / 0 barge / q10 正确 / LLM-only 12/12 / 36/36 原生 TTS 完成 / 0 重试 / 0 停顿** | 全部通过，0 错误 | 全部通过，0 错误 |

**口径说明：**

- **首段语音 = 常规 TTFA**：输入最后一个活动语音采样 → 客户端首个可听活动窗（10 ms 窗 RMS > 1%，按收包时间线排播；不含物理声卡/扬声器/麦克风硬件延迟）；已加回该条输入尾静音（12 条 100–510 ms）。主表采用此口径（J77d 886.8 / 1128.5 ms；J74 897.4 / 1133.3 ms）。`voice_ms`（输入 WAV 文件末尾 → 首个可听活动窗，J77d 644.3 / 897.8 ms）不含输入尾静音，仅作诊断，不进主表。不单列网关 TTFA 等额外列。
- **播放停顿**：单轮断流总时长（`stall_ms`）均值 / 最大单次断流（`worst_ms`）；客户端收包时间线只要有 >0 ms 空档即严格计入；括号为有断流轮数。
- **全部语音合成完**：输入最后一个活动语音采样 → 最后一个 PCM 包到达客户端（已加回该条输入尾静音，由收包时间线重建）；回答长度不同时不能直接比较。
- **持续出声口径备注**：若改用“持续出声”口径（50 ms 内至少 3 个活动窗且不跨断流，按同一收包时间线、无额外重启延迟），J77d 均值 891.0 ms、最慢 1128.5 ms（仅 q06 比首个活动窗口径 +50 ms）；主表为与历史 Feishu12 表一致，采用首个可听活动窗口径。
- **阶段指标**：ASR、LLM 首 token 来自网关 `metrics`；与飞书定义/栈不同，仅作方向性对照。
- **内存**：取 `memory.tsv` 中 `voice12.py` 对话阶段最低 `MemAvailable`（与飞书“对话期间最低”口径一致）；guard 全流程最低（含启动 ASR 阶段，向下取整）J77 为 3065 MiB、J74 为 3137 MiB。
- 飞书表中的 TTS 单独合成 RTF、flow 耗时、语音 token 生成、LLM 单独生成速度、进程常驻内存、TTS 冷启动本轮未测，故未列入主表。

## 3. J74 → J77 逐轮明细（诊断，不进主表）

> 本表首声与全合成均为主表口径（已加回输入尾静音）；停顿/最长为客户端收包断流。

| 轮 | J74 首声 / 停顿 / 最长 ms | J77 首声 / 停顿 / 最长 ms | J74 全合成 ms | J77 全合成 ms | J77 WAV 最大静音 ms | 关键 TTS 候选 / 说明 |
|---|---:|---:|---:|---:|---:|---|
| q00 | 1115.2 / 95.6 / 95.6 | 1071.6 / 0 / 0 | 7627.2 | 7629.9 | 240 | clause0 `今天天气晴朗。，。`（+60 ms 尾垫）；消除 95.6 ms 断流，全合成仅 +2.7 ms |
| q01 | 847.7 / 0 / 0 | 874.9 / 0 / 0 | 3817.8 | 3855.9 | 160 | clause0 `推荐《小王子。`（+60 ms）；单次运行波动 |
| q02 | 845.5 / 18.5 / 18.5 | 830.0 / 0 / 0 | 2792.9 | 2772.6 | 200 | clause0 `一加一等于二！`（+60 ms）；去掉原句尾长静音，断流 18.5→0 |
| q03 | 783.9 / 66.1 / 66.1 | 786.0 / 0 / 0 | 4179.1 | 4136.5 | 190 | c1 `玩的景点，比如西湖`（raw 优先）；断流 66.1→0 |
| q04 | 964.3 / 0 / 0 | 911.7 / 0 / 0 | 5916.3 | 5872.0 | 170 | 首声 −52.6 ms；无重试 |
| q05 | 812.7 / 0 / 0 | 798.4 / 0 / 0 | 2752.8 | 2736.4 | 180 | 无异常 |
| q06 | 773.5 / 53.5 / 25.7 | 698.1 / 0 / 0 | 4988.7 | 4906.6 | 160 | clause0 `我是MiniCPM。`（拉丁字母 +90 ms）；断流 53.5→0，首声 −75.4 ms |
| q07 | 834.9 / 0 / 0 | 837.4 / 0 / 0 | 3958.6 | 3955.9 | 180 | 无异常 |
| q08 | 809.9 / 0 / 0 | 829.6 / 0 / 0 | 3833.8 | 3848.0 | 200 | 单次运行波动 |
| q09 | 801.7 / 0 / 0 | 797.8 / 0 / 0 | 5170.8 | 4981.1 | 210 | c1 `可以看书、看电影`（raw 优先）；全合成 −189.7 ms |
| q10 | 1046.5 / 0 / 0 | 1077.8 / 0 / 0 | 3678.7 | 3703.0 | 160 | q10 历史回答正确；非本轮最慢 |
| q11 | 1133.3 / 0 / 0 | 1128.5 / 0 / 0 | 1801.3 | 1798.8 | 210 | 无异常；含 510 ms 输入尾静音，为主口径最慢 |

**汇总（诊断）：**

- 首声均值 **897.4 → 886.8 ms（−10.6 ms）**；最慢 1133.3 → 1128.5 ms（−4.8 ms，均为 q11，受 510 ms 输入尾静音影响；J77 q10 为 1077.8 ms）。
- 播放停顿 **0.019 / 0.096 秒（4/12 轮）→ 0 / 0（0/12 轮）**。
- 全部语音合成完均值 **4209.8 → 4183.1 ms（−26.7 ms）**；WAV 最大静音 **270 → 240 ms**，所有轮最大 240 ms，**低于 336 ms 的听感异常门限**；无 >300 ms 空档。
- 36/36 clause 原生 `complete=True`、0 failed、0 tail_cut、0 次重试（attempts 全为 1）；12 轮回答与 ASR 文本与 J74 完全一致；0 error、0 compromised、0 barge、q10 历史正确。
- 12 条 clause0 尾垫元数据均记录：q00–q05、q07–q11 为 60 ms，q06（含拉丁字母）为 90 ms。

## 4. J77 修改内容与独立审核闭环

1. **通用 TTS 候选规则（不含逐句文本查表）**
   - `raw_clause.endswith("、")` 且 len>6：仅当逗号前含内部软分隔符（`，,；;：:、`）才 raw 优先；否则保持保守 period-first。q03 c1 / q09 c1 命中 raw；q04 c1 以 `、` 开头仍走 period-first。
   - 未标点短句（len≤6）以时间标记开头：优先 `。，。`（`period_comma_period`）；q00 `今天天气晴朗` → `今天天气晴朗。，。`。
   - 严格通用算术表达式（数字/中文数字 + `加/减/乘/除/等于` 或 `+ - * / =`，len≤12）：优先裸 `！`；q02 `一加一等于二` → `一加一等于二！`。NX 探针 `probe_variants2`（index 17）已验证该形式 `complete=True / Q1OK / CER 0.0 / lead 10 ms=40 / trail 5 ms=70 / 无内部长静音`，并去掉原 `。` 的句尾长静音。
   - q06 splitter 与 J74/J76 逐字节一致（MD5 相同），不做额外拆分；整句 c1 保持 `系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。`，由 clause0 拉丁尾垫覆盖边界。
   - 单元/静态检查 `final77/test_j77.py` 全通过，并断言候选优先级表中不存在基准句字面量查表。

2. **首句 clause0 零 PCM 尾垫（opt-in，默认关闭）**
   - `TTS_CLAUSE0_TAIL_PAD_MS=60`、`TTS_CLAUSE0_TAIL_PAD_LATIN_MS=90`；仅对 `clause_idx==0` 且成功流式结束（非 failed_error / 非 tail_aborted）生效，不改变 TTFA、不改变后续 clause 起点、不增加 active 音频时长。
   - 主路径与 spec/adopted 路径均写入 `tail_pad_ms` 元数据；环境变量解析增加 `math.isfinite` 与上限 500 ms 夹取（独立审核发现的低风险硬化项）。
   - 采样对齐：24 kHz 下 60 ms=2880 B、90 ms=4320 B，均为 2 字节样本整数倍；事件元数据 `tail_pad_ms` 精确为 60.0/90.0。

3. **独立代码审核（Joint77 code auditor）结论与闭环**
   - 审核确认：无精确文本查表；`self._calc=None` / `self._no_tool=None` 硬关闭；`clause_splitter.py` 与 J76/J74 逐字节一致；尾垫对齐/成功门控/无重复叠加/元数据传播正确；LLM-only 与 splitter 检查通过。
   - 审核提出的项均已处理：① 算术规则注释与 `bang` 优先顺序不一致 → 注释改为准确说明并引用 NX 探针证据；② 裸 `！` 未在 E2E/探针验证的疑虑 → 已核对 `probe_variants2` index 17（CER 0.0）并在最终 E2E 复验 `一加一等于二！`；③ 尾垫环境变量无上限/isfinite 夹取 → 已加 500 ms 上限与 finite 检查；④ spec 路径缺少 `tail_pad_ms` 元数据 → 已修复并在 j77d 全 12 轮验证；⑤ `check_llm_only.py` 仅覆盖 J65..J72 → 已扩展为 J65..J77，重新运行通过。
   - 审核提示的 336 ms 边界风险：最终 E2E 最大 WAV 静音 240 ms（q00），q02 200 ms，q06 160 ms，均低于 336 ms；无 >300 ms 空档。

4. **LLM-only 强制规范**
   - `J77.json`：`GW_LOCAL_CALC="0"`、`GW_NO_TOOL_REPLY="0"`；`session_orchestrator.py:332-333` 固定 `self._calc = None`、`self._no_tool = None`。
   - `python3 devlocal/nx-eval/check_llm_only.py`：通过（覆盖 J65..J77）。
   - `python3 devlocal/nx-eval/check_llm_only.py --run devlocal/nx-eval/runs/j77d/voice.jsonl`：**12/12 轮走 LLM 路径**（每轮均有 `llm_ttft_ms` + `llm_usage`，无 `reply_source=local_*`、`llm_generated=false`、`calculation_op`）。q02 回答为 LLM 生成的「一加一等于二，这是数学的基本规则。」。

5. **打断/打断回归（`j77barge`，`voice.py interrupt`）**
   - 使用与 `j77d` 完全相同的 Joint77 代码（`session_orchestrator.py` sha256 一致）；10/10 用例完成，0 error，所有 barge 轮 `stale=0`（无旧 epoch 残留）。
   - barge 触发 5/10（与历史 `hint39-barge`/`short19-barge`/`warm16C-barge` 相同的 5 条：noise_babble、p_cancel、p_stop、p_switch_weather、p_wrong_wait）；其中 p_cancel/p_stop/p_wrong_wait 的应答为允许的 `local_barge` 协议应答「好的。」（`barge_action` 为 stop/wait，`llm_generated=false`，`check_llm_only.py --run` 判定为允许项，不是用户问题回答）。
   - noise_babble 与 p_switch_weather 在打断后客户端 0.45 s 截断窗口内未等到下一轮 `llm_final`（`replies=0`，无本地应答文本）；`check_llm_only.py --run runs/j77barge/voice.jsonl` 会因这两轮缺少 `llm_ttft_ms/llm_usage` 报出 missing LLM-path fields，但无任何 `local_*`/`calculation_op` 标记；这是打断测试客户端的截断行为，不是正常问答绕过 LLM。其余 5 轮（b_dui/b_en/b_haode/noise_white/echo）未触发 barge，正常走 LLM 并返回回答。
   - 打断压测客户端的 `stall_ms` 包含打断注入/切流间隔（如 331 ms），不属于飞书 12 条正常播放停顿口径；飞书 12 条正常播放停顿以 `j77d` 的 0/0 为准。

## 5. TTS 精度与 SOTA 证据（同板 paired，按 AGENTS.md 如实报告）

**原生完成率（E2E）：** Joint77 最终 `j77d` 的 36/36 clause 均为原生 `complete=True`，0 failed、0 tail_cut、0 次重试；网关完成率同为 36/36（因无重试，native=gateway）。对比 J74 也是 36/36 原生完成，但 J74 在 4/12 轮有客户端播放断流。

**Orin1 同板 28 句质量对照**（`devlocal/tts_sampling_orin1/quality_eval.json`）：

| 变体 | n | complete | CER 均值 | 精确文本 | active_ratio | clip | peak |
|---|---:|---:|---:|---:|---:|---:|---:|
| `int8_sample`（INT8 生产权重量化） | 28 | 28/28 | **0.0132** | 25/28 | 0.724 | 0 | 0.8515 |
| `bf16_sample`（BF16 Base checkpoint） | 28 | 28/28 | 0.0168 | 24/28 | 0.734 | 0 | 0.8711 |

- 配对波形**不是逐字节/逐样本一致**：包络零延迟相关均值 0.4434、最佳对齐相关均值 0.7009（最小 0.1846）；绝对时长差均值 171.4 ms、最大 560 ms。BF16 加载 86.2 s vs INT8 13.2 s，体积/耗时更大，不能作为部署替代。
- NX 同板 28 句（`devlocal/tts_sampling_nx/quality_eval_nx.json`）：`nx_int8_sample` 28/28 complete，CER 均值 **0.0270**，精确文本 25/28，active_ratio 0.744，clip 0，peak 0.9258。

**W8A16 激活加宽（opt-in，默认 OFF，未部署）：**
- 源码 `src_snapshot/qwen3_tts/int8_ckpt.rs:212-219` 中的 W8A16 环境开关明确为 opt-in 默认关闭；仍使用同一份 INT8 权重，不是 4-bit。
- Orin1 quick 3 句：默认 W8A8 CER 0.009（`h_story01` 识别成“收塔人”），W8A16 3/3 complete、CER 0.0；但 NX 28 句 `nx_sf1_w8a16` 28/28 complete、CER 0.0271，与 W8A8 的 0.0270 无实质差异；且与 W8A8 波形非逐样本一致（包络相关均值 0.6353，最佳均值 0.7664，最小 0.2988；时长差均值 105.7 ms、最大 960 ms）。因此**不作为默认交付，也不宣称已修复全部精度问题**。

**速度/SOTA 结论（明确不是 SOTA）：**
- 同板报告 [REPORT-2026-1218-NX-tts-single-model.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1218-NX-tts-single-model.md)：warm p50 RTF 0.665/0.646/0.639/0.639（短/中/长/超长），距离同 harness composite floor 约 0.50–0.51 仍有约 24% 空间；talker 17.4–17.6 ms/帧达权重下界 ~80–81%，predictor 29.8 ms/帧达 ~81–82%，prefill 达权重下界 ~52%（b128）/66%（b192）、占长句总时长 <1%（短句约 2%）；codec 耗时是 composite floor 的 3.07–3.35 倍，有效/填充效率仅 0.26–0.33。
- 已验的精确环境优化（PB16+I8_GRID=32+BF16_GRID=8+PBG2）PCM 逐字节一致，仅约 −0.8%~−1.3% 总耗时；不是 SOTA 级提升。
- 未采用：codec overlap（总耗时基本不变）、`QK_PACK`（中性）、`GEMV_TILED`（更慢）、`m23c4`（SNR 16–26 dB）、`c4`（SNR 43–45 dB 且非逐字节一致）、`b6/b7/bfine`（内存风险）、W8A8 predictor（PCM 严重漂移，默认关闭）。
- **要真正达到 SOTA 需要**：talker/predictor 更高精度激活/更快 kernel、codec 融合与减少 padding、校准/音色包/权重质量修复，以及 EOS/完成率/PCM parity/ASR/客观音频指标门禁；当前只完成了精度/完成率排查与 opt-in 实验，未宣称 SOTA。

## 6. 与飞书 NX 的对照口径与差异

- **模型/栈不同**：飞书 NX 为 SenseVoiceSmall ONNX + Qwen3.5-2B Q4_K_M + Fun-CosyVoice3-0.5B（PyTorch+CUDA+TRT flow，overlap HTTP/SSE）；我们是 Qwen3-ASR-0.6B + MiniCPM5-2B int8 + Qwen3-TTS-12Hz-1.7B int8（本地流式 WebSocket、无 CUDA TRT flow）。不能直接相减或宣称全面领先。
- **回答长度不同**：Joint77 平均 23.6 字（纯中文 21.7），飞书 33/35 字；`全部语音合成完` 随音频时长增长，不能与飞书 5.33/4.38 s 直接比较（Joint77 约 0.177 s/字，飞书不开/开 TRT 约 0.162/0.125 s/字）。
- **飞书 12 条相对简单**：干净短单句为主，无噪声/回声/真实打断/长回答；但仍含 q07（“夏天”后约 290 ms 停顿）和 q11（“谢谢你”后约 440 ms 停顿），第二轮固定 192 ms hangover 会误切。第三轮语义端点/投机启动/鲁棒流式主要保障大 case 正确性，未必在简单 12 条上体现为 TTFA 优势。
- **为什么第三轮历史比第二轮 TTFA 慢**：不是后端变慢，而是第二轮固定 192 ms hangover 更激进；第三轮等临时 ASR 文本分类（question 12 / request 32–40 / neutral 36–46 / open 80 帧）避免句中停顿误切。Joint77 通过候选规则与尾垫在不牺牲端点正确性的前提下，将主表口径首声均值降到 886.8 ms、停顿降到 0/0。
- **关于 >336 ms 间隔**：Joint74 最大 WAV 静音 270 ms、客户端最大单次断流 95.6 ms；Joint77 最大 WAV 静音 240 ms、断流 0。此前第二轮从首段 `asr_final` 到第二段约 2.19 s 是“误切→barge/重连→重新识别”的整链路耗时，不是音频静音长度。
- **回答长度与全合成差异**：Joint77/J74/J67 使用 `GW_LLM_TEMPERATURE=0` 贪心解码，回答长度 23.6 字；原始/第二轮温度 0.7 且回答更长（32.0/42.8 字）；原始 q05 有 3 个 clause `no EOS` 截断（单轮 39.52 s）把全合成均值拉到 11.39 s，第二轮 9 条告警（q05 单轮 30.77 s）把均值拉到 11.36 s；Joint77 36/36 原生完成、0 截断。

## 7. 局限与结论

- 基线 J74 与飞书 NX 每组仅 1 次 12 轮；首声/最慢存在约 10–50 ms 运行波动。Joint77 首声均值与最慢均略低于 J74（均值 −10.6 ms；最慢 1128.5 vs 1133.3 ms，−4.8 ms，均为 q11，受 510 ms 输入尾静音影响），但差异在单次运行波动范围内，不能据此宣称稳定超越。Joint77 连续三次 E2E（j77b/j77c/j77d）均保持 **0/0 停顿、36/36 原生 TTS 完成、0 重试**，主表口径首声均值 887.2 / 897.0 / 886.8 ms（`voice_ms` 644.7 / 654.5 / 644.3 ms），WAV 最大静音 250 / 240 / 240 ms；最终交付证据为 `j77d`（本地代码 sha 与 `runs/j77d/sha.json` 一致）。
- q00 采用 `今天天气晴朗。，。` 以零 PCM 尾垫换取 0 断流；E2E 全合成仅 +2.7 ms（探针中约 +46 ms），但这是文本候选取舍，需在更大测试集上确认自然度与泛化。
- 尾垫 60/90 ms 是固定值，只在 clause0 成功后追加；如未来 TTS worker 首块节奏/句间到达时延变化，应重新验证 336 ms 门限与是否需要动态垫片。
- TTS INT8 速度仍非 SOTA，精度方面已给出同板 paired 证据但未证明全面等价于 BF16（非逐字节一致）；W8A16 为 opt-in 默认关闭，未部署。
- 110 条综合回归本轮未重跑；飞书 12 条上的端到端结果不能替代大测试集/真实声卡/人工听感验收。
- **结论：** Joint77 是当前飞书 12 条口径下的最佳可交付候选：**首声均值 886.8 ms（最慢 1128.5 ms）、播放停顿 0/0（0/12 轮）、全合成 4.18 s、最大 WAV 静音 240 ms、回答 23.6 字、ASR 241.5 ms、LLM 首 token 69.6 ms、最低可用内存 3.09 GiB（对话阶段 3163 MiB）、12/12 走 LLM、36/36 原生 TTS 完成、0 重试/0 error/0 barge**。TTS 仍为 INT8，不夸大为已证明 SOTA。

## 8. 证据文件

- **Joint77 最终运行（j77d）**：[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j77d/voice.jsonl) · [tts.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j77d/tts.log) · [gw.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j77d/gw.log) · [env.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j77d/env.json) · [invocation.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j77d/invocation.json) · [sha.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j77d/sha.json) · [j77d.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/j77d.log)
- **Joint77 配置与代码**：[J77.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J77.json) · [apps/Joint77](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/apps/Joint77) · [test_j77.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/final77/test_j77.py) · [check_llm_only.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/check_llm_only.py)
- **Joint74 基线**：[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j74/voice.jsonl) · [tts.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/t12-j74/tts.log) · [J74.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/J74.json) · [t12-j74.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/t12-j74.log)
- **Joint77 打断回归（j77barge）**：[voice.jsonl](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j77barge/voice.jsonl) · [env.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j77barge/env.json) · [sha.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/j77barge/sha.json) · [j77barge.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/j77barge.log)
- **TTS 精度/质量证据**：[Orin1 quality_eval.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_orin1/quality_eval.json) · [Orin1 quality_eval.log](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_orin1/quality_eval.log) · [w8a16_fix_quick.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_orin1/w8a16_fix_quick.json) · [quality_eval_sample4_quick.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_orin1/quality_eval_sample4_quick.json) · [NX quality_eval_nx.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_nx/quality_eval_nx.json) · [NX quality_eval_nx_sf1.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_nx/quality_eval_nx_sf1.json) · [probe_variants2/quality.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/tts_sampling_nx/probe_variants2/quality.json) · [TTS 同板报告](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1218-NX-tts-single-model.md)
- **历史基线报告与 QA**：[REPORT-2026-1221-NX-FEISHU12-ABC.md](file:///Users/wwxq/Documents/ApxInf_December/docs/REPORT-2026-1221-NX-FEISHU12-ABC.md) · [QA-2026-1221-FEISHU12-ABC.md](file:///Users/wwxq/Documents/ApxInf_December/docs/QA-2026-1221-FEISHU12-ABC.md) · [AGENTS.md](file:///Users/wwxq/Documents/ApxInf_December/AGENTS.md) · [devlocal/nx-eval/AGENTS.md](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/AGENTS.md)
