# NX (Jetson Orin NX 16GB) Qwen3-TTS 单模型优化与 SOTA 差距实测报告

日期：2026-12-18（UTC 基准；本机日期）
范围：仅 **Qwen3-TTS-12Hz-1.7B-int8 单体**（prefill / talker decode / code predictor decode / codec / speech tokenizer / streaming），不涉及生产、不改模型权重、不 `git push`。
只读引用的历史文件（未修改）：`docs/REPORT-2026-1217-NX-voice-pipeline-optimization.md`（管线 A/B，其中 TTS 隔离基线 warm p50 short 1225.06 ms / long 4767.45 ms）、`docs/orin1_optimized.md`（Orin1 不同硬件口径，first 163 ms / RTF 0.54 等不可与 NX 直接混比）、`scratch/tts_single/nx_tts_report.md`（前一轮 NX 隔离 TTS 基线与调优；本报告明确区分其已有结论与本次新增证据）。

## 0. 结论摘要（先看数字）

**口径提示**：除特别注明外，以下均为 NX 隔离端口 18405、固定 4 句中文文本（`short/med/long/xlong`）、`BASE_ENV`（NX trim：`PREFILL_CACHE_LENGTHS=1`、`PREFILL_GRAPH_BUCKETS=1`、`CODEC_BUCKETS=4,16,48`、`CODEC_GRAPHS=3`、`MAX_WINDOW=16`、`SHARED_BUCKET=48`、`CODEC_OVERLAP=0`、`STREAM_FRAMES=1`）下的 warm 计时（`STREAM_FRAMES=1` → 首块 1 帧/80 ms/3840 B；chunk 数与 codec window 数一一对应）。Baseline 为 fresh worker、prewarm=2、repeats=3（n=3 p50）；筛选实验为 fresh worker、prewarm=1、repeats=1（n=1 warm）。**精确性判定**：仅当 4 条文本全部 PCM SHA-256（sha16）与 NX 基线完全相同才称 exact；不把 Orin1 golden 当 NX 真值（旧报告已证明 cuDNN 9.16/9.20 vs NX cuDNN 9.3 跨平台漂移，仅诊断）。本轮 `--no-tegra`，未做 per-window clock/温度门禁；结果适合同机同 lib 对照，筛选 n=1 存在几 ms 噪声。

1. **当前基线尚未 SOTA，且离硬件复合下界仍有明显差距。** 基线（lib md5 `488dd74af3d8d9bc00420d267f2f4de0`）warm p50：short total 1223.4 ms / first 69.13 ms / RTF 0.665；med 2892.5 / 70.84 / 0.646；long 4757.0 / 71.11 / 0.639；xlong 8690.7 / 88.05 / 0.639。主要耗时是 code predictor（约 56–58% wall）与 talker（约 33–35% wall）；codec 占 6.4–8.4%。按 harness 下界模型（8 SM、~1.173 GHz、102.4 GB/s DRAM、19.218432 TFLOPS 参考）：talker 17.4–17.6 ms/帧达权重下界 13.910 ms/帧的 **~80–81%**，predictor 29.8 ms/帧达 24.273 ms/帧的 **~81–82%**；prefill 26.5–26.7 ms（b128）达权重下界 13.910 ms 的 **~52%**（相对现实估计 15.4–15.9 ms 约 1.7×），xlong 42.4 ms（b192，2-pass 权重下界 27.821 ms）约 **66%**；codec 102.6/202.7/303.2/553.9 ms 为复合下界 33.44/62.79/92.14/165.50 ms 的 **3.07/3.23/3.29/3.35×**（仅达 compute floor 的 22–24%），有用帧/填充帧效率仅 **0.26–0.33**。把所有阶段压到 harness 下界的理想 RTF 约 **0.50–0.51**，当前 0.639–0.665 仍差约 24%（不含任何权重压缩/近似）。
2. **可落地的精确优化（全 4 句 PCM 逐字节一致，默认 OFF、纯环境变量、无需重编）：**`APXINF_QWEN3TTS_PREFILL_BUCKET=16` + `APXINF_TTS_I8_GRID=32` + `APXINF_TTS_BF16_GRID=8`（`exact_lean` 组合；本次 n=1 全四件套 `exact_combo` 另含 `PREFILL_GRAPH_BUCKETS=2`）。`exact_combo` 全 4 句 exact：short/med/long/xlong total = 1211.4/2864.0/4712.2/8585.3 ms；相对同批 n=1 `base_ctl`（1227.0/2902.1/4750.7/8679.3）为 **−15.6（−1.27%）/−38.1（−1.31%）/−38.5（−0.81%）/−94.0 ms（−1.08%）**；xlong first 88.54→82.12 ms（**−6.42 ms，−7.25%**），xlong prefill 42.67(b192)→36.71(b144)（−5.96 ms，−14.0%）；talker/f 17.00–17.24 ms（相对 base_ctl −1.8%～−2.7%），pred/f 29.63–29.65 ms（−0.5%）。`PREFILL_BUCKET=16` 将 prefill 桶集改为 112/128/144（3 张图，PBG=1 时只驻留 1 张，VmHWM pb16 +13.8 MB）；`PREFILL_GRAPH_BUCKETS=2` 多驻留 1 张图（exact_combo VmHWM +64.6 MB），其收益是跨文本切换避免重捕获（旧报告 5-cycle 配对 AB 每次 short↔xlong 重捕获节省 ~25–27 ms；本次单文本 warm 筛选不体现切换收益，因此**不主张本轮新配对显著性**）。`exact_lean`（PBG=1）预估与 exact_combo 相近计时、内存仅 +~14 MB，但因 NX 锁排队被取消，未实测；建议部署前按需 A/B `PBG1 vs PBG2`。
3. **非精确 codec 窗口/桶探索（PCM 改变，默认 OFF，仅研究）：**`MAX_WINDOW=23 + CODEC_BUCKETS=4,16,31,48 + CODEC_GRAPHS=4`（`m23c4`）n=1：codec = 83.2/164.2/233.8/416.0 ms，相对基线 102.6/202.7/303.2/553.9 **−19%/−19%/−23%/−25%**，total 1207.0/2862.1/4686.1/8567.9 ms（−1.3%/−1.1%/−1.5%/−1.4%），padded 71/150/215/390（基线 88/184/280/520），VmHWM +266 MB；但 PCM diff 显示其 med/long/xlong 有明显漂移（SNR 25.7/16.8/16.1 dB，max_abs 0.073/0.173/0.393，corr 0.999/0.990/0.988），风险不可忽略。`c4`（`CODEC_BUCKETS=4,16,31,41, CODEC_GRAPHS=4`，+266 MB）codec 83.0/162.7/242.3/442.6 ms、total 1209.1/2859.7/4696.9/8607.1 ms，PCM 漂移很小（4 句长度不变，max_abs ≤0.0156，SNR 43–45 dB，corr ≥0.999976），同样是**字节非精确**。`b6/b7/bfine` 漂移也小（SNR 42–52 dB）且 codec 更快（bfine 62.9/145.2/227.3/427.5 ms），但显存 +0.82/+0.83/+1.98 GiB、bfine MemAvailable 低至 1.92 GiB，拒绝。`b24`（+279 MB）仅 short 非精确（SNR 45.3 dB），med/long/xlong 与基线逐字节一致。**没有任何 codec 配置在 4 句上同时 byte-exact 且明显加速**；如未来允许非精确，`c4` 在性能/质量风险上比 `m23c4` 更稳（几乎相同总时长、PCM 漂移小 20+ dB），但仍须听感/MOS 门禁。
4. **实验性 W8A8 code predictor（补丁默认 OFF，非精确）：** 15 个 codebook head + 36 个层内 linear（共 51 个投影）量化为 per-output-column 对称 W8A8（talker checkpoint 配方），单行 GEMV/QKV/SwiGLU 走 native INT8 kernel。`pred/f` 从基线 29.8 降到 **19.37–19.41 ms（−35%）**（`I8_GRID=64 + I8_STREAM=1 + I8_PREFETCH=1`，`g64sp`）或 19.76–19.77（`I8_GRID=32`）；short total 1131.8 ms（−7.5% vs 基线 n=3；−7.8% vs base_exp 1224.7），long total 3725.5 ms（−21.7%）；VmHWM +~109 MB，启动 ~17.9–18.2 s。所有 W8A8 配置的 short/long PCM sha 完全一致（`3553687e1f67c25b` / `cd61c13a8fef99a3`，确定性），但相对基线非精确且帧数/时长漂移（short 23→27 帧，+0.32 s，samples 44160→51840；long 93→92 帧，−0.08 s）；PCM 质量严重漂移：short SNR −1.88 dB、corr 0.09、max_abs 0.492；long SNR −2.63 dB、corr 0.033、max_abs 0.795。ASR CER 仍为 0（文本正确、eos），但**不能证明听感安全**。旧 `APXINF_QWEN3TTS_W8=1` 同样非精确且质量漂移更重、帧数漂移更大（short 30/26/22 帧等）。结论：W8A8 作为性能上界研究保留补丁，**默认 OFF、不入生产**，除非完成混合精度/校准与 MOS 门禁。
5. **失败/无效实验（诚实记录）：**（a）codec 分段插桩 `APXINF_QWEN3TTS_CODEC_PROFILE` 虽 PCM 精确，但启用时绕过 captured graph 改走未捕获 `forward_uploaded` 并在每 stage 边界同步，计时完全失真（short total 4282 ms、codec 3026 ms），**仅可作诊断，不能用于性能归因**；变量用 `var_os().is_some()`，存在即开，必须 unset（不要设 `=0`）。（b）`APXINF_CONV1D_CUDNN_FASTEST=1`：codec 215.6/403.5/591.9/1061.3 ms（2–3× 慢）、启动 80 s、+1.45 GB、4 句非精确，拒绝。（c）`PREFILL_QK_FUSE=1` 精确但 prefill 慢 ~3 ms（~10%），拒绝。（d）`QK_PACK=1` 精确但无收益（+22 MB），拒绝。（e）`PREFILL_GRAPH_BUCKETS=4` 额外 +141 MB、无收益，拒绝。（f）NX 无 nsys/CUPTI per-kernel 计时，codec 激活 ledger 为 source-shape 估算（无 L2-reuse credit）；本轮多为 n=1，不能把 1–3 ms 当显著收益。
6. **有界收尾说明：** 原计划 E/E2/F 批次（W8A8 全 4 句、lean exact 内存、m23c4_full/lean、ASR 批量、7-cycle 配对 AB）在 `nx_gate.lock` 后排队等待其它 agent 长任务（`suite3_payload`，锁持有 >20 min）超时未获执行机会；按父会话“有界收尾、不阻塞其它 agent”要求在 03:52–03:53 UTC 取消并清理我们的等待进程（未绕过锁、未影响持有者）。因此本报告的精确性由已完成的全 4 句 n=1 gate 支撑；**没有本轮新配对 AB、没有 W8A8 全 4 句、没有 codec 变体的批量 ASR**，下文明确标注。PCM diff 由已保存 PCM 在本地 CPU 计算；ASR 使用已有 `smoke_exp`/`screen_w8` 结果。

---

## 1. 基线与测量方法

### 1.1 资产、隔离与安全

- 生产库（只读，未改动）：`/home/wwxq/apxopt/libs/tts/apxinf_py.so`，md5 `488dd74af3d8d9bc00420d267f2f4de0`（40,510,600 B），源码快照 `bbcf1c4`；隔离只读副本 `/home/wwxq/apxopt/results/nx_tts_single/lib_base/apxinf_py.so` md5 相同。清理后复核生产库 md5 仍为 `488dd74af3d8d9bc00420d267f2f4de0`。
- 实验二进制：在隔离副本 `/home/wwxq/apxopt/src/tts_single/apxinf-unified`（从 `bbcf1c4` 拷贝）应用 `docs/patches/nx-voice-tts-single/tts_single_all.patch` 后构建，产物只放 `/home/wwxq/apxopt/results/nx_tts_single/lib_exp_prof/apxinf_py.so`，md5 `421d710f42161b6192c70e8a493e5412`；未覆盖任何生产库/模型/voicepack。模型 `/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8`、voicepack `/home/wwxq/.nx16g/vp_17` 只读使用。
- Worker 隔离副本 `qwen3_tts_server.py` md5 `0cb53b8c236609f163f21d10dc35e3d2`（与旧报告 live 一致）；bench `tts_nx_bench.py` md5 `0ea3ea54460ce061ccf761cc041baf41`；lib `tts_nx_lib.py` md5 `d948c30b7f3e4560ff1faa32caed9d2f`（本次仅修正任意 `CODEC_BUCKETS` 的下界插值，对默认桶保持原公式一致）；`screen_tts.sh` md5 `9d811f34a8de5aa12dedde02e27833d7`（用 `+` 分隔带逗号的 env 值；旧 CLI 单 `--env` 不分号拆分的坑已规避）。
- 所有 NX 编译/GPU benchmark/ASR 任务均经 `ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh '<cmd>'"` 串行（`nx_gate.lock`，nice 10）。测试仅使用隔离端口 **18405**；未触碰生产端口 8100–8104、`/home/wwxq/apxopt/nx_stack/app` 及任何生产进程，未干预其它 agent 的端口 18400–18404 或进程/锁持有者。未 `git push`。
- 结果与工具：NX `/home/wwxq/apxopt/results/nx_tts_single/{runs,tools,lib_base,lib_exp_prof}`；本机镜像 `scratch/tts_single/runs_local`（已含 PCM 与 PCM diff）。历史 run/报告未修改。

### 1.2 固定输入与 `BASE_ENV`

4 条固定中文文本（`make_asr_manifest.py` 参考文本；ASR 回读用 Qwen3-ASR-0.6B-apxinf）：

| text | 文本 | 基线帧数 | 采样数(24 kHz) | 音频 s | chunks | PCM sha16 |
|---|---|---:|---:|---:|---:|---|
| short | 你好，今天天气怎么样？ | 23 | 44160 | 1.84 | 5 | `1a13f3ec73d71aa9` |
| med | 今天天气不错，我们下午去公园散步，顺便买点水果回来。 | 56 | 107520 | 4.48 | 7 | `c682fbc38a9cb6f8` |
| long | 人工智能正在改变我们的生活方式，语音交互让设备变得更加自然便捷，未来的智能家居体验值得期待。 | 93 | 178560 | 7.44 | 9 | `56557e5c8015d7af` |
| xlong | 人工智能正在改变我们的生活方式，语音交互让设备变得更加自然便捷，未来的智能家居体验值得期待。今天天气不错，我们下午去公园散步，顺便买点水果回来。你好，今天天气怎么样？ | 170 | 326400 | 13.6 | 14 | `ff0bd5a9ae221637` |

`BASE_ENV`：`APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS=1`、`APXINF_TTS_PREFILL_GRAPH_BUCKETS=1`、`APXINF_QWEN3TTS_CODEC_BUCKETS=4,16,48`、`APXINF_QWEN3TTS_MAX_WINDOW=16`、`APXINF_QWEN3TTS_CODEC_GRAPHS=3`、`APXINF_QWEN3TTS_CODEC_SHARED_BUCKET=48`、`APXINF_QWEN3TTS_CODEC_OVERLAP=0`、`APXINF_QWEN3TTS_STREAM_FRAMES=1`。因 `STREAM_FRAMES=1`，首 chunk 为 1 帧（80 ms 音频 = 3840 B PCM），`chunk_count == codec window 数`（worker `chunks_match_windows=true`）。基线 codec 窗口桶：short `[4,4,16,16,48]`、med `[4,4,16,16,48,48,48]`、long 再加 2 个 48、xlong 再加 7 个 48。

### 1.3 测量口径、硬件参考与正确性判据

- **Baseline**：fresh worker，`--prewarm 2 --repeats 3`，每文本 3 次 timed warm，报中位数；记录 `startup_wall_s` 与 VmHWM。
- **筛选（screen）**：每配置一个 fresh worker，`--prewarm 1 --repeats 1`，4 条文本各 1 次 timed warm（n=1），同 worker 内顺序 short→med→long→xlong；每文本先 1 次 untimed prewarm 再 1 次 timed warm。因每文本都 prewarm 自己，**筛选不覆盖跨文本 graph 重捕获延迟**（那是旧报告 switch AB 的测量对象）。
- **硬件参考**：NX 8 SM，~1.173 GHz，理论 DRAM 102.4 GB/s，BF16 19.218432 TFLOPS（harness 参考）。
- **正确性**：exact 必须 4 句 `sha256_16` 与基线一致；非精确变体用 `--allow-mismatch` 运行，并另算 PCM diff（共同长度上 max_abs、RMS、20log10(RMS_sig/RMS_diff)=SNR、corr、长度差、非零样本数）。ASR CER 用去空白/标点小写规范化；**CER=0 不代表 PCM/听感一致**。
- **显存**：worker 进程 VmHWM（kB，里程碑最大值）、`MemAvailable_kb` 最小采样；不等于 GPU nvmap 独占。delta 以 baseline（5,237,004 kB）为参照。
- **本轮限制**：未启用 tegrastats，未做 per-window clock gate；无 nsys/CUPTI；n=1 筛选存在几 ms 噪声。

### 1.4 基线（n=3 warm p50）与重复方差

| text | first ms | total ms | RTF | prefill ms (bucket) | talker ms/帧 | pred ms/帧 | codec ms | frames | rows | chunks | samples | audio s | sha16 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| short | 69.13 | 1223.4 | 0.665 | 26.69 (b128) | 17.375 | 29.819 | 102.62 | 23 | 106 | 5 | 44160 | 1.84 | `1a13f3ec73d71aa9` |
| med | 70.84 | 2892.5 | 0.646 | 26.48 (b128) | 17.479 | 29.797 | 202.66 | 56 | 116 | 7 | 107520 | 4.48 | `c682fbc38a9cb6f8` |
| long | 71.11 | 4757.0 | 0.639 | 26.50 (b128) | 17.565 | 29.813 | 303.15 | 93 | 120 | 9 | 178560 | 7.44 | `56557e5c8015d7af` |
| xlong | 88.05 | 8690.7 | 0.639 | 42.43 (b192) | 17.616 | 29.813 | 553.85 | 170 | 142 | 14 | 326400 | 13.6 | `ff0bd5a9ae221637` |

基线启动 21.05 s，VmHWM 5,237,004 kB，MemAvailable min 3,430,268 kB，0 warnings/errors。重复原始值：short total 1223.4/1222.3/1226.2 ms；med 2892.1/2892.5/2892.9；long 4746.5/4757.3/4757.0；xlong 8690.7/8692.4/8688.8（同文本方差小，但 fresh-worker 顺序/预热仍可能引入几 ms）。旧报告基线 1225.06/2899.01/4767.45/8705.09 ms（同 lib md5，差异 ±12 ms 内），确认同一二进制与同一 NX trim 配置。

### 1.5 下界模型、分段占比与核算

下界（`tts_nx_lib.py`/旧报告公式，本次沿用）：
- Talker 每帧权重读取下界 `13.91026 ms`（含 ctx 假设 floor 14.08946；~81 GB/s）、predictor 每帧权重下界 `24.272775 ms`（含 embed 24.273375；~83 GB/s）。
- Prefill：b128 1-pass 权重下界 13.910 ms（compute floor 9.485 ms），现实估计 15.4–15.9 ms；b192 2-pass 权重下界 27.821 ms（compute floor 14.301 ms）。
- Codec：按窗口桶累加 `max((streamed weights + source-shape activation-ledger bytes)/102.4 GB/s, FLOPs/19.218432 TF)` 得 composite（另有权重-only、compute-only、practical 102.368 GB/s 下界）；激活字节为源码形状估算，无 L2 reuse credit，非硬件计数器。

| text | talker/f ms（下界 13.910，%floor） | pred/f ms（下界 24.273，%floor） | prefill ms（下界；%floor） | codec ms（composite 下界；倍数） | codec/compute floor 倍数 | padded/useful frames（效率） |
|---|---:|---:|---:|---:|---:|---:|
| short | 17.375（80.1%） | 29.819（81.4%） | 26.69（13.910；51.3%） | 102.62（33.44；3.07×） | 4.52× | 88 / 23（0.261） |
| med | 17.479（79.6%） | 29.797（81.5%） | 26.48（13.910；52.5%） | 202.66（62.79；3.23×） | 4.27× | 184 / 56（0.304） |
| long | 17.565（79.2%） | 29.813（81.4%） | 26.50（13.910；52.5%） | 303.15（92.14；3.29×） | 4.19× | 280 / 93（0.332） |
| xlong | 17.616（79.0%） | 29.813（81.4%） | 42.43（27.821；65.6%） | 553.85（165.50；3.35×） | 4.13× | 520 / 170（0.327） |

Codec 下界明细（权重-only / compute / composite / practical）：short 10.323/22.708/33.445/34.213 ms；med 14.458/47.482/62.791/64.290；long 18.592/72.256/92.136/94.367；xlong 28.927/134.192/165.501/169.559。实测 codec 有效算力 4.25/4.50/4.58/4.66 TFLOPS（仅参考 19.218 TFLOPS 的 22.1/23.4/23.8/24.2%），compulsory 有效带宽 33.4/31.7/31.1/30.6 GB/s（~30–33% of 102.4）；除带宽外，大量小窗口未填满/图复用差和低算力利用率同样明显。

**Wall 阶段占比（典型 baseline 请求）**：
- short total 1223.4：prompt 2.83，prefill 26.93（2.2%），talker 399.62（32.7%），pred 685.83（56.1%），embed 1.24，codec 102.68（8.4%；首块 67.40 ms，首帧 85.36 ms）。
- med total 2892.5：prompt 5.75，prefill 26.48（0.9%），talker 978.3（33.8%），pred 1668.48（57.7%），codec 202.95（7.0%）。
- long total 4757.0：prompt 5.98，prefill 26.50（0.6%），talker 1625.79（34.2%），pred 2770.68（58.3%），codec 303.02（6.4%）。
- xlong total 8690.7：prompt 6.86，prefill 42.59（0.5%），talker 2994.71（34.5%），pred 5068.3（58.3%），codec 553.85（6.4%）。

**核算闭合（stage/model 级，非 per-kernel）**：`worker_total − (prompt+prefill+decode+tail_codec_est)` 的 unexplained 比例 short/med/long/xlong = 0.55%/0.15%/0.08%/0.03%（client 侧 0.59%/0.18%/0.10%/0.04%），远低于 ≤5% 目标；tail codec 估计占 composite share（43.9%/23.4%/15.9%/8.9%）。该闭合只说明分段账一致，**不能**替代 per-kernel 剖析（NX 无 nsys/CUPTI）。

**瓶颈排序**：① predictor+talker 合计占 88–91% wall，各自离权重下界 ~19–21%，每帧合计 gap ~8.8 ms（short 对应 ~201 ms，long ~816 ms；压到权重下界 RTF ~0.52）；② codec wall 占 6–8%，但相对自身 composite 下界差 3.07–3.35×（若压到下界可回收 ~4–5% wall，short ~69 ms，xlong ~388 ms），且填充效率 0.26–0.33；③ prefill 26–42 ms，占长句总时长 <1%、短句 2%，但决定首包（首块含 prefill + 首帧 + 首窗口 codec），PB16 对 xlong 首包 −6 ms；④ 显存/启动：baseline VmHWM 5.24 GB、启动 21 s，任何 +260 MB~+2 GB 的多图方案在 16GB 多模型同机下都是硬约束。

---

## 2. 精确优化（全 4 句 PCM exact，默认 OFF，无需重编）

### 2.1 精确筛选结果表（n=1 warm，fresh worker，prewarm=1；baseline n=3 作对照）

| tag | 关键 env | startup s | VmHWM kB (Δ vs base) | MemAvail min kB | prefill captures（累计捕获事件） | codec captures | short total/first/prefill(桶)/tf/pf | med total/first/prefill(桶)/tf/pf | long total/first/prefill(桶)/tf/pf | xlong total/first/prefill(桶)/tf/pf | 4 句 sha 与基线 |
|---|---|---:|---:|---:|---|---|---|---|---|---|---|
| base (n=3) | BASE_ENV | 21.05 | 5,237,004 (0) | 3,430,268 | (128,534),(192,534) | 4,16,48 | 1223.4 / 69.13 / 26.69(128) / 17.375 / 29.819 | 2892.5 / 70.84 / 26.48(128) / 17.479 / 29.797 | 4757.0 / 71.11 / 26.50(128) / 17.565 / 29.813 | 8690.7 / 88.05 / 42.43(192) / 17.616 / 29.813 | exact |
| base_ctl | `PREFILL_BUCKET=64` | 17.13 | 5,229,992 (−7,012) | 3,777,020 | (128,534),(192,534) | 4,16,48 | 1227.0 / 71.07 / 27.02(128) / 17.427 / 29.774 | 2902.1 / 71.03 / 26.57(128) / 17.609 / 29.818 | 4750.7 / 71.31 / 26.81(128) / 17.556 / 29.752 | 8679.3 / 88.54 / 42.67(192) / 17.609 / 29.745 | exact |
| pb16 | `PREFILL_BUCKET=16` | 18.07 | 5,250,800 (+13,796) | 3,763,456 | (112),(128),(144) | 4,16,48 | 1225.4 / 69.75 / 25.78(112) / 17.405 / 29.810 | 2898.2 / 71.97 / 27.24(128) / 17.555 / 29.795 | 4747.7 / 71.04 / 26.49(128) / 17.522 / 29.755 | 8683.0 / 82.01 / 36.59(144) / 17.644 / 29.766 | exact |
| pb8 | `PREFILL_BUCKET=8` | 15.95 | 5,222,128 (−14,876) | 3,747,312 | (112),(120),(144) | 4,16,48 | 1224.1 / 69.89 / 25.81(112) / 17.326 / 29.819 | 2890.1 / 70.72 / 26.50(120) / 17.442 / 29.789 | 4758.8 / 70.77 / 26.14(120) / 17.577 / 29.822 | 8691.5 / 82.47 / 36.61(144) / 17.634 / 29.823 | exact |
| grids | `PBG=2,I8_GRID=32,BF16_GRID=8` | 15.85 | 5,301,916 (+64,912) | 3,793,712 | (128),(192) | 4,16,48 | 1211.9 / 70.39 / 26.75(128) / 17.002 / 29.637 | 2874.2 / 71.50 / 26.67(128) / 17.242 / 29.688 | 4712.2 / 71.05 / 26.50(128) / 17.228 / 29.667 | 8609.0 / 88.23 / 43.08(192) / 17.284 / 29.656 | exact |
| exact_combo | `PB16,PBG=2,I8_GRID=32,BF16_GRID=8` | 18.18 | 5,301,616 (+64,612) | 3,807,892 | (112),(128),(144) | 4,16,48 | 1211.4 / 69.63 / 25.78(112) / 16.973 / 29.636 | 2864.0 / 70.88 / 26.92(128) / 17.129 / 29.631 | 4712.2 / 71.03 / 26.59(128) / 17.239 / 29.654 | 8585.3 / 82.12 / 36.71(144) / 17.223 / 29.637 | exact |
| pb16b4 | `PB16,PBG=4` | 19.18 | 5,378,176 (+141,172) | 3,654,428 | (112),(128),(144) | 4,16,48 | 1222.6 / 69.80 / 26.02(112) / 17.323 / 29.772 | 2893.8 / 71.67 / 26.99(128) / 17.500 / 29.781 | 4754.1 / 70.96 / 26.49(128) / 17.541 / 29.798 | 8688.6 / 82.23 / 36.59(144) / 17.636 / 29.803 | exact |
| qkpack | `QK_PACK=1` | 17.11 | 5,258,956 (+21,952) | 3,727,080 | (128),(192) | 4,16,48 | 1226.5 / 70.40 / 26.74(128) / 17.412 / 29.817 | 2899.1 / 71.27 / 26.76(128) / 17.578 / 29.796 | 4755.7 / 71.24 / 26.55(128) / 17.586 / 29.782 | 8698.3 / 87.73 / 42.30(192) / 17.676 / 29.794 | exact |
| prefqk | `PREFILL_QK_FUSE=1` | 19.44 | 5,234,436 (−2,568) | 3,747,176 | (128),(192) | 4,16,48 | 1233.6 / 73.46 / 29.57(128) / 17.357 / 30.057 | 2914.1 / 74.26 / 29.48(128) / 17.549 / 30.052 | 4784.1 / 74.12 / 29.15(128) / 17.584 / 30.059 | 8745.7 / 92.21 / 46.38(192) / 17.658 / 30.066 | exact |

表内 total/first/prefill 单位 ms，tf=talker ms/帧，pf=pred ms/帧；单位均为 median（n=1 时为单值）。PCM 逐字节验证：以上每个 tag 的 4 句 `sha256_16` 与基线逐字相同（本地 `runs_local/pcm_diff_all.json` 中全部 `n_diff_samples=0`、`snr=None`、`corr=1.0`）。`prefill captures` 是 worker 生命周期内累计**捕获事件**，不等于常驻图数量：`PREFILL_GRAPH_BUCKETS` 限制保留的 prefill 图数（BASE_ENV=1；PBG=2 保留 2；PBG=4 保留至多 3 个不同桶），每张 prefill 图约 50–64 MB VmHWM。`base_ctl` 与 baseline 同为 PB64/BASE_ENV，仅作 n=1 同批对照，其 total 比 baseline n=3 略高 ~4–25 ms（fresh-worker/n=1 噪声）。

### 2.2 收益与机制分析（n=1 对照 + 旧报告配对 AB）

- **`PREFILL_BUCKET=16`（及其 8 桶备选）**：把 prefill 长度向上取整步长由 64 改为 16 后，4 句落在 b112/b128/b144（PB8 为 b112/b120/b144），不再出现 b192。xlong prefill 42.67→36.59/36.71 ms（−6.1/−6.0 ms，−14%），xlong first 88.54→82.12–82.47 ms（−6.0～−6.4 ms，−7%）；short prefill 27.02→25.78 ms（−1.24 ms，b112 小于 b128）；med/long prefill 基本不变（仍 b128 或 b120，±0.4 ms 噪声）。代价：多 1 张 prefill 图，pb16 VmHWM +13.8 MB、启动 ~18 s（+~1 s 噪声/图捕获）；pb8 在本轮 VmHWM 反低 14.9 MB（因 b120 桶复用/时机差异），两者精确性均 4 句 exact，性能量级相当。
- **网格 `I8_GRID=32 + BF16_GRID=8`**：`grids`（PBG=2+两网格，无 PB16）rel base_ctl：total −15.1/−27.9/−38.5/−70.3 ms（−1.23/−0.96/−0.81/−0.81%），talker/f 17.002–17.284（−0.36 ms 左右，~−2.0～−2.3%），pred/f 29.637–29.688（−0.10～−0.19 ms，~−0.4～−0.6%）；首包 first 仅 −0.7～+0.5 ms（对首包基本无感）。`exact_combo` 在 grids 基础上叠加 PB16，相对 base_ctl：total −15.6/−38.1/−38.5/−94.0 ms，first −1.44/−0.15/−0.28/−6.42 ms；talker/f 16.973–17.239，pred/f 29.631–29.654。相对 baseline n=3（p50）total 差 −12.0/−28.5/−44.8/−105.4 ms（−0.98%/−0.99%/−0.94%/−1.21%）。
- **`PREFILL_GRAPH_BUCKETS=2`**：本次筛选不能体现其切换重捕获收益（每文本独立 prewarm 后再计时）。旧报告 `cycles=5` 平衡顺序配对 AB（同 lib md5 `488dd...`、同 worker，`lean_ab_switch`）测得：short↔xlong 交替时 PBG2 vs PBG1 每次重捕获节省 ~25–27 ms（slot2 short-after-xlong total −25.41 ms，first −23.45，prefill −23.45；另一次 single-switch −27.64/−28.87 ms），代价 before_close VmHWM +78,084 kB（+76.3 MiB），min MemAvailable 8.14M vs 7.99M kB（均远高于 2 GiB）。本次测得 PBG2 相对 PBG1 额外 +50,816–64,912 kB（~50–63 MB）与旧报告一致量级。注意：PBG=2 只能常驻 2 张图；若 PB16 下交替 3 种桶（112/128/144）仍可能触发淘汰，部署前需按真实会话桶分布测试 PBG=1 vs 2 vs 4；pb16b4（PBG=4，+141 MB）在本文 4 句顺序下未显示收益，默认不推荐。
- **`PREFILL_GRAPH_BUCKETS=2` + grids 的精确性**：旧报告 5-cycle AB 已证明 PBG2 与 `PBG2+I8_GRID=32+BF16_GRID=8` 在 short/xlong 上 `cross_variant_exact=True`，各网格单独 short/long exact；**med 当时未显式 gate**（旧 bug：单 `--env` 分号不分拆，导致网格未生效）。本次 `exact_combo`/`grids` 在 4 句（含 med）均验证 `sha256_16` 完全一致、PCM diff 0，补齐了 med 的 exact 证据；但仅为 n=1 而非配对统计。旧报告还证明 PB16 并非旧报告推荐（新增），本报告将其纳入 exact 候选。

### 2.3 未完成与拒绝项

- **未执行/已取消**：E2 的 `exact_lean`（PB16+I8_32+BF16_8，无 PBG2）、`grids_nopbg`、`i8g32`、`bf16g8`、`m23c4_lean`，以及 E 的 W8A8 全 4 句与批量 ASR、F 的 7-cycle 配对 AB（`batch_e.sh`/`batch_e2.sh`/`batch_f.sh` 已写好并上传 NX tools，但在 `nx_gate.lock` 排队等待其它 agent 长任务 >20 min 后于 03:52–03:53 UTC 取消）。**不引用这些未跑配置的任何数字**；`exact_lean` 的收益/内存为基于已测单变量（pb16 + grids）的推定，需后续补测。
- **拒绝**：`pb16b4`（+141 MB 无收益）；`qkpack`（exact 但 neutral，+22 MB）；`prefqk`（exact 但 prefill 慢 ~10%）；`PREFILL_BUCKET=8` 与 16 相比没有明确优势，可作备选而非首选；`APXINF_CONV1D_CUDNN_FASTEST_ALLOW_APPROX` 永不开启。

---

## 3. 非精确 codec 窗口/桶探索（PCM 改变，仅研究，默认 OFF）

### 3.1 候选配置与性能/显存表（n=1 warm，fresh worker；baseline n=3 对照）

| tag | 关键 env | startup s | VmHWM kB (Δ vs base) | MemAvail min kB | codec captures | short total/codec/padded/frames | med total/codec/padded/frames | long total/codec/padded/frames | xlong total/codec/padded/frames | 4 句 sha（与基线） |
|---|---|---:|---:|---:|---|---|---|---|---|---|
| baseline | BASE_ENV | 21.05 | 5,237,004 (0) | 3,430,268 | 4,16,48 | 1223.4 / 102.62 / 88 / 23 | 2892.5 / 202.66 / 184 / 56 | 4757.0 / 303.15 / 280 / 93 | 8690.7 / 553.85 / 520 / 170 | 全 exact |
| b24 | `CODEC_BUCKETS=4,16,24,48, CODEC_GRAPHS=4` | 16.92 | 5,516,348 (+279,344) | 3,592,512 | 4,16,48,24 | 1203.7 / 77.13 / 64 / 23 | 2890.1 / 203.14 / 184 / 56 | 4749.3 / 303.41 / 280 / 93 | 8673.4 / 554.22 / 520 / 170 | short `f8b9...`；med/long/xlong exact |
| b6 | `CODEC_BUCKETS=4,16,24,32,40,48, CODEC_GRAPHS=6` | 17.22 | 6,058,584 (+821,580) | 2,917,000 | 4,16,32,48,24,40 | 1214.2 / 77.12 / 64 / 23 | 2883.8 / 177.65 / 160 / 56 | 4747.1 / 277.82 / 256 / 93 | 8704.2 / 528.88 / 496 / 170 | 全非精确 |
| b7 | `CODEC_BUCKETS=1,7,15,23,31,41,48, CODEC_GRAPHS=7` | 17.21 | 6,064,596 (+827,592) | 2,987,152 | 1,7,15,31,41,23 | 1202.2 / 66.43 / 53 / 23 | 2840.4 / 152.25 / 143 / 56 | 4680.7 / 231.88 / 225 / 93 | 8563.9 / 431.32 / 430 / 170 | 全非精确 |
| bfine | `CODEC_BUCKETS=1,3,7,15,23,31,34,36,39,41,48, CODEC_GRAPHS=12` | 18.02 | 7,214,756 (+1,977,752) | 1,923,832 | 1,3,7,15,31,41,23,34,39,36 | 1197.6 / 62.86 / 49 / 23 | 2848.9 / 145.23 / 132 / 56 | 4720.5 / 227.32 / 219 / 93 | 8610.7 / 427.54 / 421 / 170 | 全非精确 |
| c4 | `CODEC_BUCKETS=4,16,31,41, CODEC_GRAPHS=4` | 16.37 | 5,502,712 (+265,708) | 3,558,192 | 4,16,31,41 | 1209.1 / 82.97 / 71 / 23 | 2859.7 / 162.74 / 153 / 56 | 4696.9 / 242.28 / 235 / 93 | 8607.1 / 442.63 / 440 / 170 | 全非精确（tiny diff） |
| m23 | `MAX_WINDOW=23` | 16.56 | 5,227,084 (−9,920) | 3,857,880 | 4,16,48 | 1227.4 / 103.01 / 88 / 23 | 2890.3 / 202.92 / 184 / 56 | 4705.7 / 253.57 / 232 / 93 | 8582.9 / 454.93 / 424 / 170 | short exact；med/long/xlong 非精确 |
| m23c | `MAX_WINDOW=23,PB16,PBG=2,I8_GRID=32,BF16_GRID=8` | 16.20 | 5,298,840 (+61,836) | 3,804,236 | 4,16,48 | 1214.6 / 102.86 / 88 / 23 | 2871.4 / 203.29 / 184 / 56 | 4662.7 / 253.66 / 232 / 93 | 8505.7 / 452.49 / 424 / 170 | short exact；med/long/xlong 非精确（同 m23） |
| m23c4 | `MAX_WINDOW=23,CODEC_BUCKETS=4,16,31,48, CODEC_GRAPHS=4` | 16.86 | 5,503,364 (+266,360) | 3,491,020 | 4,16,31,48 | 1207.0 / 83.23 / 71 / 23 | 2862.1 / 164.21 / 150 / 56 | 4686.1 / 233.82 / 215 / 93 | 8567.9 / 415.95 / 390 / 170 | 全非精确（short tiny；med/long/xlong 较大） |

baseline 各文本 sha 对照见 §1.2；非精确新 sha：
- b24：short `f8b9e3247e052e93`（med/long/xlong 与基线同）。
- b6：short `f8b9e3247e052e93`、med `a5f4a6b2251a44c8`、long `4fd9c1eb683fe115`、xlong `f0a8e45539bd77df`。
- b7：short `3692b0dc7b55e74d`、med `f90b204837d0b39e`、long `3d7e6bc4acee2603`、xlong `51db1fa09f971ec2`。
- bfine：short `d8cc3b87b0fd513d`、med `77f21b1faad2da91`、long `43c9eb9e06cae078`、xlong `092fa00831155e1c`。
- c4：short `cfec82d24fe51515`、med `e2fdce9fdb963307`、long `abc4eb856b71d2c3`、xlong `16d1f9e8c39a8506`。
- m23 / m23c：short 与基线同 `1a13f3ec73d71aa9`；med `3a395e21a7bcf361`、long `e2b654986b9a4e2f`、xlong `dc9967296f553547`。
- m23c4：short `cfec82d24fe51515`、med `328c9a005c3e74ee`、long `11626b3a95c7e1d8`、xlong `bb54698d4eeb4efb`。
- 未执行：`m23c4_full`/`m23c4_lean`（E/E2 取消，无数据）。

### 3.2 PCM 质量对比（本地 `pcm_diff_all.json`；ASR 批量未执行）

| variant | 文本 | lenΔ samples | max_abs | rms_diff | SNR dB | corr | 非零 diff 样本 |
|---|---|---:|---:|---:|---:|---:|---:|
| b24 | short | 0 | 0.007690 | 0.000411 | 45.309 | 0.999985 | 11751 |
| b24 | med/long/xlong | 0 | 0 | 0 | —（逐字节相同） | 1.0 | 0 |
| b6 | short / med / long / xlong | 0 / 0 / 0 / 0 | 0.0077 / 0.0156 / 0.0068 / 0.0071 | 2.6e-4～5.2e-4 | 45.3 / 44.8 / 50.6 / 52.0 | ≥0.999984 | 2.4–2.5 万/句 |
| b7 | short / med / long / xlong | 0 / 0 / 0 / 0 | 0.0096 / 0.0156 / 0.0068 / 0.0072 | 2.6e-4～6.3e-4 | 42.6 / 43.1 / 44.6 / 45.0 | ≥0.999972 | 2.2–22.6 万 |
| bfine | short / med / long / xlong | 0 / 0 / 0 / 0 | 0.0096 / 0.0156 / 0.0068 / 0.0107 | 2.6e-4～6.1e-4 | 42.6 / 43.4 / 44.6 / 44.9 | ≥0.999977 | 2.2–21.2 万 |
| c4 | short / med / long / xlong | 0 / 0 / 0 / 0 | 0.0107 / 0.0156 / 0.0068 / 0.0072 | 4.9e-4～6.2e-4 | 44.9 / 43.2 / 45.1 / 45.4 | ≥0.999976 | 1.6–23 万 |
| m23 / m23c | short | 0 | 0 | 0 | —（逐字节相同） | 1.0 | 0 |
| m23 / m23c | med / long / xlong | 0 / 0 / 0 | 0.0725 / 0.1729 / 0.3935 | 0.00464 / 0.01269 / 0.01302 | 25.8 / 16.8 / 16.1 | 0.9987 / 0.9896 / 0.9879 | 1.6 万 / 8.6 万 / 22.8 万 |
| m23c4 | short | 0 | 0.010742 | 0.000430 | 44.915 | 0.999984 | — |
| m23c4 | med / long / xlong | 0 / 0 / 0 | 0.0725 / 0.1729 / 0.3935 | 0.00467 / 0.01269 / 0.01302 | 25.7 / 16.8 / 16.1 | 0.9987 / 0.9896 / 0.9879 | 同 m23 |

解释（基于波形证据，非听感/MOS 结论）：
- 仅改 codec 桶（b24/b6/b7/bfine/c4）且不改 `MAX_WINDOW` 时，输出帧数/长度不变，PCM 只有 max_abs ≤0.016、SNR 42–52 dB 的极小数值差异（远低于满幅，rms ~2–6e-4；可能源于不同 batch 形状/累加次序的数值非结合性）。然而按本任务严格定义它们仍是 **非精确**（SHA 不同），不能称 exact；是否听感可接受未验收。
- `MAX_WINDOW=23` 的 `m23`/`m23c`/`m23c4` 在 med/long/xlong 的 PCM 漂移明显更大（SNR 16–26 dB，corr 0.988–0.999，max_abs 最高 0.393），说明改变最大窗口/上下文分组比单纯桶填充差异更影响波形；short 因窗口序列未触及变化而 PCM 精确/近精确。把 `m23c4` 当“接近无损加速”不严谨，风险显著高于 c4。
- b6/b7/bfine 的 PCM 漂移虽小、codec 性能好（尤其 b7/bfine 达 66/232/431 或 63/227/428 ms），但显存 +0.82/+0.83/+1.98 GiB（bfine MemAvail min 仅 1.92 GiB，接近 2 GiB 门禁）且全部 4 句非精确，**不推荐部署**。
- **候选排序（若业务允许非精确）**：`c4`（+266 MB，codec −19～−20%，4 句极小数值漂移 SNR 43–45 dB，风险相对最低）→ `b24`（+279 MB，仅 short codec −25%，med/long/xlong 字节精确；适合只需短句优化的特定场景）→ `b6/b7/bfine`（性能更强但 +0.8–2 GB 显存，性价比差）→ `m23c4`（−19～−25% codec 但 PCM SNR 16–26 dB，听感风险最高）→ `m23/m23c`（零新增图但同样大漂移，仅作研究）。**均非默认开启项**。
- 显存账单：基线 VmHWM 5,237,004 kB；codec 每多 1 张图约 +270–280 MB（b24 +279,344；c4 +265,708；m23c4 +266,360；b6 6 图 +821,580；b7 7 图 +827,592；bfine 12 图 +1,977,752）；prefill 每多 1 张常驻图约 +50–64 MB（PBG2；PB16 额外桶 13.8 MB；PBG4 +127 MB 于 pb16）。

---

## 4. 实验性 W8A8 code predictor（补丁，默认 OFF，非精确）

### 4.1 设计与补丁

新增 `APXINF_QWEN3TTS_W8A8_PRED=1`（默认 OFF），修改 5 个文件（`code_predictor.rs`、`decoder.rs`、`int8_ckpt.rs`、`model.rs`、`weights.rs`；`w8a8_predictor.patch` 268 行）：
- `Weights::register_w8a8_pred` 在 `upload_all` 前从 host BF16 量化 predictor 的 51 个投影：15 个 `predictor.head.*.w` + 每层 `self_attn.{q,k,v,o}.w`、`mlp.gate_up.w`、`mlp.down.w`（6 层）。按 talker checkpoint 配方 per-output-column 对称 W8A8：`scale=amax/127`（全零列 1.0），`round_half_even`，clamp [-127,127]；用 `RepackedWeight::upload_row_channel` 上传 native INT8 权重并注册到 BF16 设备地址。`predictor.smtp.w`（带 bias GEMM）保持 BF16。
- `decoder.rs` 在 `a_dims[0]==1 && b.dtype()==BF16 && w8a8_pred_enabled()` 时把单行 GEMV 路由到 `int8_ckpt::gemm`；`code_predictor.rs` 单 token 融合 QKV/SwiGLU 优先走 W8A8 `gemv_qkv`/`gemv_swiglu`。
- 与 `APXINF_QWEN3TTS_W8=1` 互斥（同时设置会打印 warning 并禁用 predictor W8A8）。
- 补丁默认 OFF 验证：`base_exp`（只设 `PREFILL_BUCKET=64` 与基线环境，不设 W8A8）short/long PCM 与基线逐字节相同（`1a13...`/`5655...`）。隔离实验库 md5 `421d710f42161b6192c70e8a493e5412`。

### 4.2 性能扫描（`i8grid` + `smoke_exp`；n=1 warm，fresh worker prewarm=1；short/long）

所有行均设置 `APXINF_QWEN3TTS_W8A8_PRED=1`（`base_exp` 除外）。基准对照：baseline n=3 total 1223.4/4757.0 ms，first 69.13/71.11，pred/f 29.819/29.813，talker/f 17.375/17.565；`base_exp`（lib_exp，无 W8A8）total 1224.7/4760.1，pred/f 29.812/29.831，talker/f 17.328/17.575，VmHWM 5,236,296 kB（与基线一致，证明补丁默认 OFF 无性能回退）。

| tag | env 叠加 | startup s | VmHWM kB (Δbase) | first short/long | total short/long | RTF short/long | talker/f short/long | pred/f short/long | codec short/long | frames short/long | sha short/long |
|---|---|---:|---:|---|---|---|---|---|---|---|---|---|
| g8 | `I8_GRID=8` | 19.39 | 5,328,440 (+91,436) | 74.06/75.23 | 1764.4/5900.6 | 0.817/0.802 | 26.19/26.35 | 33.96/33.97 | 102.81/303.71 | 27/92 | `3553...`/`cd61...` |
| g16 | `I8_GRID=16` | 18.68 | 5,341,092 (+104,088) | 64.43/64.54 | 1285.1/4262.0 | 0.595/0.579 | 19.12/19.29 | 23.22/23.22 | 103.29/303.86 | 27/92 | 同上 |
| g24 | `I8_GRID=24` | 20.13 | 5,337,656 (+100,652) | 62.05/62.10 | 1189.0/3925.9 | 0.550/0.533 | 17.85/17.94 | 20.95/20.93 | 103.22/303.58 | 27/92 | 同上 |
| g32 | `I8_GRID=32` | 17.86 | 5,342,824 (+105,820) | 61.50/61.07 | 1137.3/3751.9 | 0.527/0.510 | 17.11/17.22 | 19.77/19.76 | 102.72/303.17 | 27/92 | 同上 |
| g48 | `I8_GRID=48` | 18.07 | 5,341,728 (+104,724) | 58.32/62.45 | 1195.8/3980.4 | 0.554/0.541 | 18.12/18.31 | 21.10/21.14 | 102.69/303.77 | 27/92 | 同上 |
| g64 | `I8_GRID=64`（默认） | 18.18 | 5,355,832 (+118,828) | 61.40/61.37 | 1158.7/3820.2 | 0.536/0.519 | 17.42/17.51 | 20.26/20.21 | 102.88/303.23 | 27/92 | 同上 |
| g64s | `GRID=64,I8_STREAM=1` | 18.02 | 5,350,292 (+113,288) | 58.27/60.98 | 1136.1/3767.6 | 0.526/0.512 | 17.20/17.36 | 19.76/19.77 | 102.67/304.02 | 27/92 | 同上 |
| g64p | `GRID=64,I8_PREFETCH=1` | 18.07 | 5,340,872 (+103,868) | 60.52/60.64 | 1144.7/3795.0 | 0.530/0.516 | 17.47/17.69 | 19.72/19.75 | 102.62/303.24 | 27/92 | 同上 |
| g64sp | `GRID=64,I8_STREAM=1,I8_PREFETCH=1` | 17.87 | 5,345,852 (+108,848) | 60.98/60.97 | 1131.8/3725.5 | 0.524/0.506 | 17.25/17.30 | 19.41/19.37 | 103.07/304.18 | 27/92 | 同上 |
| g64u2 | `GRID=64,I8_UNROLL=2` | 17.87 | 5,342,164 (+105,160) | 60.93/61.18 | 1150.2/3800.8 | 0.533/0.516 | 17.51/17.65 | 19.87/19.86 | 102.73/303.40 | 27/92 | 同上 |
| g64u4 | `GRID=64,I8_UNROLL=4` | 17.92 | 5,342,572 (+105,568) | 61.22/62.06 | 1161.6/3839.8 | 0.538/0.522 | 17.35/17.48 | 20.46/20.45 | 102.83/303.48 | 27/92 | 同上 |
| smoke w8a8 | 仅 `W8A8_PRED=1`（未设 GRID） | 18.13 | 5,345,452 (+108,448) | 61.33/61.74 | 1155.5/3820.6 | 0.535/0.519 | 17.40/17.54 | 20.19/20.19 | 102.66/303.35 | 27/92 | `3553687e1f67c25b`/`cd61c13a8fef99a3` |

（sha 列简化记号：`3553...`=`3553687e1f67c25b`，`cd61...`=`cd61c13a8fef99a3`；`i8grid` 全部 10 个配置的 short/long PCM sha 完全一致；samples short 51840、long 176640，全部与 baseline 不同。）

要点：
- 网格呈明显 U 型：太小（8/16/24）occupancy/分块差，32 最佳平衡（pred/f 19.77）；48 开始变差；默认 64 为 20.2–20.3；32+stream/prefetch 或 64+stream/prefetch 最好：`g32s`/`g32p`/`g32sp`、`g24sp`/`g48sp` 在 E 批未执行；已测 `g64sp` pred/f 19.37–19.41、total 1131.8/3725.5（相对基线 −7.5%/−21.7%；相对 `g32` −5.5/−26.4 ms，n=1 噪声内但方向一致）。`I8_UNROLL=2/4` 无收益（20.46 更差）。
- 所有 W8A8 的 talker/f（17.1–18.3）与 codec（102.7–103.3 / 303.2–304.2）与基线近似（W8A8 只改 predictor）；short/long 帧数固定 27/92（相对基线 23/93：short +4 帧、long −1 帧），说明 EOS/logits 分布被量化改变。
- 显存 +~91–119 MB（VmHWM 5.329–5.356 GB vs 5.237 GB），启动 ~17.9–20.1 s（与基线同量级，图捕获略增）。MemAvailable min 约 3.71M–3.80M kB（基线 3.43M），与其它进程占内存有关；未见异常。

### 4.3 正确性/质量证据（PCM diff + 现有 ASR）

**PCM diff（vs 基线，短/长）**：

| variant | text | lenΔ samples (s) | max_abs | rms_diff | SNR dB | corr | 非零 diff 样本 |
|---|---|---:|---:|---:|---:|---:|---:|
| W8A8（smoke w8a8；i8grid 同 sha） | short | +7680 (+0.320 s) | 0.492126 | 0.094083 | −1.879 | 0.090207 | 44101 / 44160 |
| W8A8 | long | −1920 (−0.080 s) | 0.794861 | 0.119235 | −2.629 | 0.033281 | 175757 / 176640 |
| w8（权重-only） | short / long | +13440 (+0.560 s) / −5760 (−0.240 s) | 0.5317 / 1.1484 | 0.1009 / 0.1234 | −2.483 / −2.897 | 0.0158 / 0.0385 | 44107 / 172595 |
| w8_nofuse | short / long | +5760 (+0.240 s) / −1920 (−0.080 s) | 0.5048 / 0.7978 | 0.0966 / 0.1217 | −2.105 / −2.803 | −0.0170 / −0.0047 | 44083 / 176149 |
| w8_qk_nofuse | short / long | −1920 (−0.080 s) / +1920 (+0.080 s) | 0.4379 / 0.9570 | 0.1068 / 0.1216 | −2.801 / −2.847 | −0.0657 / 0.0078 | 40266 / 178319 |
| w8_qkpack | short / long | −3840 (−0.160 s) / −1920 (−0.080 s) | 0.5302 / 0.8652 | 0.1017 / 0.1227 | −2.266 / −2.880 | 0.0366 / 0.0131 | 40266 / 176394 |

**ASR roundtrip（已有的 `smoke_exp/asr_smoke.json` 与 `screen_w8/asr_w8.json`；Qwen3-ASR-0.6B-apxinf，加载 1.83/1.81 s；本轮未新跑批量 ASR）**：
- baseline：short/med/long/xlong CER 0.0，valid=7/17/21/43，`stopped_reason=eos`；`base_exp` short/long CER 0.0。
- `w8a8`：short audio 2.16 s（基线 1.84，+0.32 s）、CER **0.0**、valid 7、eos，转写文本与参考一致；long audio 7.36 s（基线 7.44，−0.08 s）、CER **0.0**、valid 21、eos，文本与参考一致（标点后有句号差异但规范化后 CER=0）。
- `screen_w8` 4 个 W8 变体（w8/w8_qkpack/w8_nofuse/w8_qk_nofuse）short/long 全部 CER 0.0、valid 7/21、eos，转写文本正确；但音频时长显著漂移（short 1.68–2.40 s vs 1.84；long 7.20–7.52 vs 7.44），与 PCM diff 的长度漂移一致。
- **结论**：ASR CER=0 只说明内容可识别，**掩盖了** W8A8/W8 的严重波形变化（负 SNR、corr ~0）与帧数/时长漂移；在无人工听感/MOS、无客观质量（PESQ/STOI）与无校准的情况下，不可部署 W8A8/W8。codec 非精确变体（b24/c4 等）也没有批量 ASR，仅有 PCM diff，同样需后续验证。

### 4.4 与旧 W8 权重-only 对照

| tag | env | startup s | VmHWM kB (Δbase) | short total / pred/f / talker/f / frames | long total / pred/f / talker/f / frames | first short/long | sha short/long |
|---|---|---:|---:|---|---|---|---|
| w8 | `APXINF_QWEN3TTS_W8=1` | 17.37 | 5,363,432 (+126,428) | 1481.1 / 27.41 / 17.29 / 30 | 4386.8 / 27.42 / 17.43 / 90 | 67.73/69.18 | `a772...`/`869b...` |
| w8_qkpack | `W8=1,QK_PACK=1` | 15.86 | 5,448,332 (+211,328) | 1026.2 / 24.92 / 17.32 / 21 | 4259.0 / 24.96 / 17.53 / 92 | 65.17/66.02 | `36ee...`/`4f30...` |
| w8_nofuse | `W8=1,BF16_QKV_FUSE=0,BF16_SWIGLU_FUSE=0` | 16.83 | 5,365,372 (+128,368) | 1138.5 / 21.06 / 17.32 / 26 | 3897.5 / 21.08 / 17.48 / 92 | 62.07/62.38 | `55fe...`/`a569...` |
| w8_qk_nofuse | `W8=1,QK_PACK=1,QKV_FUSE=0,SWIGLU_FUSE=0` | 17.32 | 5,399,432 (+162,428) | 967.0 / 20.37 / 17.21 / 22 | 3903.3 / 20.38 / 17.42 / 94 | 61.37/62.13 | `5497...`/`b56d...` |
| w8a8 g64sp | `W8A8_PRED=1,GRID=64,STREAM=1,PREFETCH=1` | 17.87 | 5,345,852 (+108,848) | 1131.8 / 19.41 / 17.25 / 27 | 3725.5 / 19.37 / 17.30 / 92 | 60.98/60.97 | `3553687e...`/`cd61c13a...` |

（旧 W8 结果来自此前 `screen_w8`，非本轮重跑；`w8` sha 全称见 `runs_local/pcm_diff_all.json`/JSON。）W8A8 predictor 的 pred/f（19.4）优于所有 W8 变体，且无需关闭融合/打开 QK_PACK，帧数漂移较 W8 温和（27/92 vs 21–30/90–94），但非精确与质量漂移本质相同；两者均不建议生产默认开启。

---

## 5. 失败/无效实验与限制（诚实记录）

1. **Codec profile 插桩失效**（`APXINF_QWEN3TTS_CODEC_PROFILE`，补丁 236 行，改 `code2wav.rs`）：PCM 4 句全部与基线一致（sha 同，本地 PCM diff 全 0），但计时严重膨胀（short/med/long/xlong total 4282.1/7696.9/11329.3/19571.2 ms；codec 3026.1/4851.5/6678.9/11222.2 ms；short first 500 ms）。根因：profile 分支绕过 captured CUDA graph 改走未捕获 `forward_uploaded` 路径，在 stage 边界逐次同步、每 op prepare/upload，且 marker 位置使部分 snake 操作归属错位；idle clock 采样出现 918 MHz（22–40 条）。**不可用于任何性能百分比或分段归因**；仅保留为诊断补丁，且代码用 `var_os().is_some()`（存在即开；禁用必须 unset，别设 `=0`）。
2. **`APXINF_CONV1D_CUDNN_FASTEST=1`**：启动 80.25 s、VmHWM 6,675,140 kB（+1.45 GB）、codec 215.6/403.5/591.9/1061.3 ms（2–3× 慢）、total 1336.8/3093.3/5047.1/9191.7 ms、4 句非精确（但 PCM 漂移本身很小：SNR 40–41 dB，max_abs ≤0.028；慢且耗内存仍拒绝）；`ALLOW_APPROX` 未运行（硬约束禁止）。
3. **`PREFILL_QK_FUSE=1`**：prefill 精确但慢 ~3 ms（b128 29.15–29.57 vs 26.5；b192 46.38 vs 42.4），first +2–4 ms；拒绝。
4. **`QK_PACK=1`**：精确、timings 与基线重合、VmHWM +22 MB；拒绝。
5. **`PREFILL_GRAPH_BUCKETS=4`**（pb16b4）：+141 MB，无性能收益；拒绝。
6. **限制/未覆盖**：
   - **E/E2/F 取消**：未完成 W8A8 全 4 句、`exact_lean`/`i8g32`/`bf16g8`/`grids_nopbg` 单因子、`m23c4_full`/`m23c4_lean`、批量 ASR/PCM diff（`asr_single.json`/`pcm_diff_single.json`）与 7-cycle 配对 AB；原因：其它 agent 持有 `nx_gate.lock`（`suite3_payload`，03:32:32Z 起 >20 min，含 `mt_s1`/`mt_s2` 两阶段），按有界收尾取消我们的等待进程。本文未引用这些未跑数字。
   - `PREFILL_GRAPH_BUCKETS=2` 的切换收益来自旧报告 5-cycle AB（同 lib md5、旧 worker 同一代码；其 med 网格 exact 缺口已由本次 `exact_combo`/`grids` n=1 全 4 句 gate 补齐，但非配对统计）。
   - 无 nsys/CUPTI per-kernel 剖析；roofline 下界为模型级（激活 ledger 是源码形状估算、无 L2 reuse credit），不能声称达到/证明硬件上限。
   - 筛选 n=1、baseline n=3；新配对 AB 缺失；无多用户并发/三模型联跑/冷启动重复统计/长稳/热衰减；未测 `tegrastats` clock gate（--no-tegra）。
   - 未做人工 MOS/听感、噪声环境、长文本多句真实业务语料；ASR 仅覆盖少量文本（W8A8 short/long、W8 short/long 及 baseline 4 句），codec 非精确变体未 ASR。
   - 非精确变体的 PCM diff 已确认 b24/c4/b6/b7/bfine 与 m23 系列的漂移量级差异；但“SNR 40+ dB 是否听感无损”需主观/客观听感测试，当前不作断言。
   - env 陷阱：旧 CLI 单 `--env` 不分号拆分（本次 `screen_tts.sh` 改 `+` 分隔并核对 worker.env）；`CODEC_PROFILE` 存在即开。
   - 测试期间 `--no-tegra`，无本轮每请求温度/频率；共享机器上其它 agent 的测试可能造成轻微背景负载（均串行在 GPU 锁外时无 GPU 任务，但系统负载存在）。

---

## 6. 硬件下界 / SOTA 差距评估（诚实结论）

**判定：NX 上 Qwen3-TTS-12Hz-1.7B-int8 单体当前不是 SOTA。** 依据全部来自本次实测与 harness 下界，不外推未测指标：
1. **不压缩模型的理论上限**：talker/predictor 分别达到权重下界 ~80–81%，但剩余每帧 ~8.8 ms gap 占总 wall ~16–17%；prefill 仅 51–66% 权重下界（现实估计 ~1.7×）；codec 为 composite 下界的 3.07–3.35×、compute floor 的 4.1–4.5×、有用/填充效率 0.26–0.33。把各阶段均压到 harness 下界的理想 RTF ~**0.50–0.51**（当前 0.639–0.665，差 ~24%）。该上限未包含可通过 kernel fusion/L2 reuse/布局改善的空间，也不含 INT8/更低精度带来的下界下降。
2. **各阶段差距来源**：
   - Predictor/talker：GEMV 权重带宽利用率 ~81–83 GB/s（~80% 理论峰值，未达旧报告 practical pass ≥90.8 GB/s）；gap ~3.5 + 5.5 ms/帧（short ~201 ms，long ~816 ms 可回收）。
   - Prefill：b128 26.5 vs 现实 15.4–15.9 ms（~1.7×）；xlong 42.4 vs 2-pass 27.8 ms（1.53×）。主要影响首包（xlong first 由 88 降至 82 ms 后仍远高于 short 69 ms）。
   - Codec：composite 下界已含权重+激活估算，仍 3.1–3.35×；填充浪费大（88/184/280/520 padded vs 23/56/93/170 useful），小窗口低利用率，算力仅 4.25–4.66 TFLOPS（22–24% 参考）；说明存在显著的调度/融合/窗口策略空间。
3. **本次优化后的位置**：准确率无损的精确优化只带来 ~1% 总时长（xlong first −6.4 ms/−7.3%），没有缩小阶段性大 gap（talker/pred 仍 ~80%，codec 3.07–3.35×）；非精确 codec 最好情况 `m23c4` 把 codec 降到 2.5–2.6× composite floor，但 med/long/xlong 波形 SNR 16–26 dB，且 +266 MB；低漂移 `c4` codec ~2.5–2.7× composite floor，仍远未近下界且非字节精确；W8A8 predictor 把 pred/f 压到 19.4 ms（较权重下界仍 ~1.25×；理论 INT8 权重下界约为 BF16 一半 ~12 ms，实际仅 19.4，说明 kernel/occupancy 仍有大空间），但质量漂移（负 SNR、corr ~0–0.09、长度改变）不可部署。**没有任何配置在保持 PCM byte-exact 下达到 SOTA，任何“已达到 SOTA”的说法均不成立。**
4. **下一步建议（按证据优先级）**：
   - **先补剖析**：在锁窗口内用 nsys/CUPTI 或安全的、不绕过 graph 的 per-kernel 事件计时，拆解 talker/pred 19–20% 带宽 gap 与 codec 3× gap（包括窗口规模、H2D/D2H、launch 开销、L2 命中、occupancy、padding 比例）。
   - **Codec 优化**：寻找不依赖 MAX_WINDOW 大改的窗口/桶调度（c4 证明无需 MAX_WINDOW=23 已能 −19%，且数值漂移小）；探索固定/共享图、减少每窗口权重与激活重复、提高 bucket 满载率；所有非精确候选需 ASR + 客观指标 + 人工 MOS 门禁。
   - **Predictor/talker**：围绕 W8A8 的量化和 kernel（当前 19.4 ms vs 理论 INT8 下界 ~12 ms）做混合精度/校准、L2/权重常驻、fused GEMV；`I8_STREAM/PREFETCH` 在 g64 有小幅收益，需配对 AB 验证；`I8_GRID=32` 可作为非精确扫描的默认点。
   - **精确项**：把 `PB16 + I8_GRID=32 + BF16_GRID=8` 做成显式 opt-in 小 A/B（补测 `exact_lean` PBG=1 vs `exact_combo` PBG=2 在短↔超长切换/多轮对话的内存-延迟权衡，较长 cycle 配对、全 4 句），再决定是否入 pilot；当前默认仍全部 OFF。
   - **工程验证**：16GB 三模型并发内存（c4 +266 MB / W8A8 +109 MB / PBG2 +63 MB）、启动/长稳、多文本/真实噪声与主观听感；当前未测。

---

## 7. 补丁、清单、复现与最终清理

### 7.1 补丁与校验和（`docs/patches/nx-voice-tts-single/`）

| 文件 | 行数 | md5 | sha256 | 说明 |
|---|---:|---|---|---|
| `w8a8_predictor.patch` | 268 | `a785ce1e9e1a39477aae38964365a37c` | `c2bff77683700ef2c842355cbc2e52fdd1eb85d2d4e562020620bcd591bda0f5` | W8A8 predictor（默认 OFF，非精确） |
| `codec_profile.patch` | 236 | `0d7259657754b304092d6946af1b2023` | `a030fd084825d5f12664a27e4049a130b44a6e9ad9c549ad873414cae18c1855` | 仅诊断 codec profile；计时无效，默认未设置（存在即开，需 unset） |
| `tts_single_all.patch` | 504 | `993fdac431a02f2d13dfe35d539da524` | `2f927841b53fd919fa87e0ee8665a4cce8022176284d2b4d27ce4a71847583ad` | 两补丁合并（6 文件互不重叠） |
| `README.md` | 70 | `d988297cfdbb0bdfc1125a4564ab0541` | `7492e68ead9e07faa7e0dbf1ebd75a0b65b1d850454f5c251cba24fb31f2bcf4` | 环境变量契约/构建/回滚/清理说明 |
| `MANIFEST.json` | 104 | `1680bac3b6f9e787c635c47ba8079891` | `cbfe9c745001a17ffdcf484bbb48b71aaebd3f07d51c7536e6d9cc01e50adabe` | 机器可读摘要（lib md5、env、范围、结果路径、清理） |

- 补丁均以 `patch -p1 --dry-run -d scratch/tts_single/nx_src` 验证可干净应用；`tts_single_all.patch` 应用后隔离构建得到 md5 `421d710f42161b6192c70e8a493e5412`；默认 OFF（`base_exp`）4 句与基线逐字节一致。
- 所有精确优化（`PREFILL_BUCKET`、`PREFILL_GRAPH_BUCKETS`、`I8_GRID`、`BF16_GRID`）与非精确 codec env（`MAX_WINDOW`、`CODEC_BUCKETS`、`CODEC_GRAPHS`）均为源码快照 `bbcf1c4` 已有功能，不需要应用补丁；补丁只新增 W8A8 predictor 与 codec profile。
- 回滚：`unset` 对应环境变量（`CODEC_PROFILE` 必须 unset）；W8A8 与 `W8=1` 互斥；生产库 md5 结束复核仍为 `488dd74af3d8d9bc00420d267f2f4de0`。

### 7.2 复现命令与产物路径

- 本机报告：`docs/REPORT-2026-1218-NX-tts-single-model.md`；补丁目录：`docs/patches/nx-voice-tts-single/`。
- 本机脚本/镜像：`scratch/tts_single/`：`nx_tools/`（harness/server 副本）、`runs_local/`（全部 JSON/PCM/局部 ASR/PCM diff；新增 `runs_local/pcm_diff_all.json`）、`screen_tts.sh`、`build_exp.sh`、`report_data.py`、`gen_tables.py`、`all_metrics.txt`、`batch_e.sh`/`batch_e2.sh`/`batch_f.sh`（已写好但未执行，见 §5）。
- NX 结果（保留）：`/home/wwxq/apxopt/results/nx_tts_single/runs/`：`baseline`、`screen_exact1`、`screen_exact2`、`screen_codec`、`screen_codec2`、`screen_codec3`、`screen_w8`、`smoke_exp`、`i8grid`、`prof`、`conv_summary`；工具 `/home/wwxq/apxopt/results/nx_tts_single/tools/`；隔离库 `lib_base/apxinf_py.so`（`488dd...`）与 `lib_exp_prof/apxinf_py.so`（`421d...`）。
- 未完成/已取消批次对应路径不存在结果：`runs/screen_final`、`runs/screen_w8a8`、`runs/ab_exact`、`runs/ab_m23c4`；`batch_e.sh`/`batch_e2.sh`/`batch_f.sh` 仅保存在本机与 NX `tools/`，未执行。历史 run/报告未改。
- 复现命令（须经锁与隔离端口 18405；单配置例）：
```bash
# 隔离构建（从 bbcf1c4 拷贝源后应用 docs/patches/nx-voice-tts-single/tts_single_all.patch）
bash /home/wwxq/apxopt/results/nx_tts_single/tools/build_exp.sh
# 单配置筛选（+ 分隔带逗号 env；screen_tts.sh 用法：group lib texts prewarm repeats tag spec ...）
ssh nx "/home/wwxq/apxopt/scripts/nx_locked.sh 'bash /home/wwxq/apxopt/results/nx_tts_single/tools/screen_tts.sh screen_exact2 /home/wwxq/apxopt/results/nx_tts_single/lib_base short,med,long,xlong 1 1 exact_combo APXINF_QWEN3TTS_PREFILL_BUCKET=16+APXINF_TTS_PREFILL_GRAPH_BUCKETS=2+APXINF_TTS_I8_GRID=32+APXINF_TTS_BF16_GRID=8'"
```
（构建脚本位于 `/home/wwxq/apxopt/results/nx_tts_single/tools/build_exp.sh` 与本地 `scratch/tts_single/build_exp.sh`；重建需先重建隔离源目录，禁止覆盖生产库。）

### 7.3 最终核对与清理（2026-12-18T03:55Z 左右）

- **隔离源清理**：删除 `/home/wwxq/apxopt/src/tts_single/apxinf-unified`（719 MB，含 target）并移除空父目录；删除空目录 `/home/wwxq/apxopt/results/nx_tts_single/lib_exp`。保留 `/home/wwxq/apxopt/results/nx_tts_single`（130 MB：runs/tools/lib_base/lib_exp_prof）；磁盘 `/` 清理前 74G used / 37G free（67%）→ 清理后 73G used / 38G free（67%），余量充足。未触碰其它 agent 的 `/tmp/suite3_payload`、`nx_system` 等文件/进程。
- **进程/端口**：已取消本地 task-1162/1221/1337 并终止我们排队中的远程 flock 等待进程 118589/119011/120456（均在等锁、未持有锁、未跑 GPU）；当前无我们的 `qwen3_tts_server`；隔离端口 **18405** bind 检查空闲。未触碰其它 agent 的 `qwen3_tts_server`（120489，属 `nx_system/final_v2`）及锁持有者 118084（`suite3_payload`，03:55Z 时仍活动）。
- **生产保护**：`/home/wwxq/apxopt/libs/tts/apxinf_py.so` md5 仍为 `488dd74af3d8d9bc00420d267f2f4de0`；模型/voicepack、`/home/wwxq/apxopt/nx_stack/app`、端口 8100–8104 均未改动；未 `git push`。
- **残余风险**：未跑完的 E/E2/F 证据（全 4 句 W8A8、codec 批量 ASR、配对 AB、lean exact 内存）以及非精确变体的听感/MOS 验证、16GB 并发内存压力、无 nsys/CUPTI per-kernel 证据，构成部署前必须补齐的验证项。所有默认 OFF 建议已写入补丁 README/MANIFEST；精确推荐仅作为 opt-in pilot 候选。
