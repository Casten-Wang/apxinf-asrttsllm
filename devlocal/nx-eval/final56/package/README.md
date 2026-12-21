# Orin NX 16 GB · F32 内部复验包

用于在原 NX 上隔离复验 Edge28。仅供项目内部使用。为保留实测字节，配置、源码和 ELF 含原用户名及绝对路径。未审核对外分发许可。包内没有模型、音色文件、测试音频、语料索引、运行日志、登录配置或密钥。请把解包目录和结果目录当作私有资料保管。

## 在本机验收

需要 Python 3.9+ 和 tar。在受信渠道独立核对归档 SHA-256 后，进入归档所在目录，在新建目录解包。随包摘要可查传输损坏，不能认证来源。

```bash
set -eu
umask 077
shasum -a 256 -c NX-F32-56.tar.gz.sha256
work=$(mktemp -d ./verify56.XXXXXXXX)
tar -xzf NX-F32-56.tar.gz -C "$work"
cd "$work/NX-F32-56"
python3 -B verify.py
```

Linux 可用 `sha256sum -c NX-F32-56.tar.gz.sha256`。默认检查文件集合、链接、内容、权限、Python 语法及配置覆盖关系，不连接设备、不加载 ELF、不启动推理。请勿把额外文件写到包内。

在源项目 `devlocal/nx-eval` 运行 `python3 -B final56/package/assemble.py` 可重新生成 `reports/package56/NX-F32-56.tar.gz` 和同名 `.sha256`。脚本只读取列明的文件，固定归档顺序、时间、属主和权限，并回读每个成员。相同输入、Python 和 zlib 下可比对压缩包字节。已有不同内容会报错，保留旧文件。重打包无需编译，仍需源项目中的历史证据和 `binaries14` 原件。

## 交付边界与证据

- 三批原始记录为 `fitF32`、`cycle32-turns`、`cycle32-common`。打包时分别固定环境、调用记录和文件清单串联后的 SHA-256，并核对移除运行目录和 PID 文件路径后环境、应用路径、内核及文件清单相同。`evidence/` 保留实测环境样本与三次调用，`sources.json` 记载摘要、ELF 直接依赖和外部评测索引。`SHA256SUMS` 覆盖其余包内文件。
- `apps/Edge28/` 包含 54 份原测 Python 和网页文件。`B.env`、`F32.json`、三份 `native/` ELF、`llm/` 的 KV 与 UTF-8 补丁及构建脚本均按实测摘要核对。ASR、TTS 的两个 `apxinf_py.so` 内容不同，必须分进程加载。LLM 为 `apxinf-llm-server`，走 `--precision w8a8`。原构建以 `sm_87` 为目标，先打 `kv.patch` 再打 `stream_utf8.patch`。脚本供追溯，完整上游 Rust 源码、锁定依赖和编译环境未随包提供。
- `eval/` 仅供评测。守护程序、语音探针、语料加载器及冷却计时模块与原测摘要一致。`admission.py`、`resources.py` 和 `readback/score.py` 是单独固定摘要的离线分析工具。原始输出不随包分发。

## 外部依赖

沿用原 Linux AArch64、内核 `5.15.185-tegra`、Jetson GPU 驱动与原 `NX_STACK_PY` 环境。三个 ELF 的 `DT_NEEDED` 均列出 `libstdc++.so.6`、`libcudnn.so.9`、`libcublasLt.so.12`、`libcublas.so.12`、`libcudart.so.12`、`libgcc_s.so.1`、`libm.so.6`、`libc.so.6`、`ld-linux-aarch64.so.1`。此清单不覆盖间接依赖、动态加载及 Python ABI。保留原环境中的 NumPy、SoundFile 与 libsndfile、tokenizers、FastAPI、Pydantic、uvicorn、httpx、websockets、ONNX Runtime、TEN VAD 和它的本地库。未锁定全部 Python 包版本。

`models.sha256` 来自同路径单独采集的 `modelIDs` 静态清单，共 55 项，8,099,711,444 字节。每轮推理未重新哈希权重。原板绝对路径见 `B.env` 和 `evidence/fitF32.env.json`。

| 环境项 | 资产 | 项数 |
|---|---|---:|
| `ASR_MODEL_DIR` | Qwen3-ASR-0.6B-apxinf | 2 |
| `ASR_TOKENIZER_DIR` | Qwen3-ASR-1.7B-hf 分词器 | 8 |
| `LLM_MODEL_DIR` | MiniCPM5-2B-int8 | 13 |
| `TTS_MODEL_DIR` | Qwen3-TTS-12Hz-1.7B-int8 | 24 |
| `TTS_VOICEPACK` | 原授权音色 `vp_17` | 7 |
| `SMART_TURN_ONNX` | smart-turn-v3.2-cpu.onnx | 1 |

## 原板隔离复验

以下仅在获准使用的原 NX 执行。要求原项目的 `nx_locked.sh`、原 `catalog.json`、`asr/manifest.jsonl` 及对应 WAV 均在位。解包在新的私有可执行目录，确保路径只含字母、数字、点、下划线、斜线和短横线。使用普通用户，从包根目录开始。保留包原状，评测目录从未使用过。不要嵌套持锁或并行运行。

```bash
set -euC
umask 077
test -z "${PYTHONOPTIMIZE:-}"
pkg=$(pwd -P)
case "$pkg" in *[!a-zA-Z0-9_./-]*) exit 2 ;; esac
trial="${pkg}_trial_$(date -u +%Y%m%dT%H%M%SZ)_$$"
lock="$HOME/apxopt/scripts/nx_locked.sh"
"$lock" "cd '$pkg' && python3 -B verify.py --stage '$trial'"
```

`--board` 可代替 `--stage '$trial'` 单独检查原板，核验内核、Python 路径、55 项资产、两个索引及三批 WAV 是否存在。原语音程序还会校验转换后的 PCM 摘要。检查不保证 CUDA、动态加载或实际推理成功。`--stage` 先做相同检查，再创建私有评测副本并复制原板的两个已验索引。仅在副本的 `F32.json` 中改写 `LLM_BIN`、`ASR_SO_DIR`、`TTS_LIB_DIR` 指向包内原件。应用、探针和二进制内容不变。若需复测，继续在同一 Bash 会话执行。

```bash
cd "$trial"
ids='w00_weather w03_fruits n02_short_command n03_math_question w01_greet w_30s'
"$lock" "cd '$trial' && python3 -Bu guard.py F32 fit56 all 'voice.py $ids'" >fit56.log 2>&1
python3 -B admission.py F32 fit56 $ids
```

若锁工具未将退出状态或回收信息写入日志，准入会失败，应保留日志检查。六条通过后可按原调用继续复验 28 条多轮和 25 条常规输入，逐批审查结果。

```bash
for batch in turns common
do
  probe=$(python3 -B -c 'import json,sys; print(json.load(open(sys.argv[1]))["commands"][0])' "$pkg/evidence/cycle32-$batch.invocation.json")
  "$lock" "cd '$trial' && python3 -Bu guard.py F32 ${batch}56 all '$probe'" >"${batch}56.log" 2>&1
  python3 -B admission.py F32 "${batch}56" ${probe#* }
done
```

守护程序只用回环端口 18400–18404。启动前可用内存至少 11,500 MiB，运行时低于 2,150 MiB、额外交换超过 64 MiB、温度超过 85 °C、磁盘剩余低于 8 GiB 或运行超过 5,400 秒会停止。准入另要求最低可用内存高于 2,400 MiB、新增交换低于 32 MiB、峰温低于 84 °C、记录完整并回收进程。检查 `runs/` 下音频、错误、尾截、漏答及时间线，准入通过不代表语义、听感或线上安全达标。

## 生产接入与回退

`B.env` 先提供基础值，守护程序注入共用选项，随后叠加 `F32.json`、服务别名和隔离端口。只读取差量会漏掉共用参数。以 `evidence/fitF32.env.json` 对照有效值，包括提示词 KV 复用、预缓冲 150 ms、编解码桶 `4,16,28` 和共享桶 28。运行目录、PID 和路径须按实例重建，切勿直接导入旧 PID 路径。

生产接入另需现有服务管理器隔离进程，按 LLM → TTS → ASR → 网关顺序配置各自库搜索路径与健康检查。实测地址为 `127.0.0.1`，网关 18400，ASR 18401，LLM 18402，TTS 流 18404、24 kHz。18403 是预留 HTTP 地址，这条链路没有启动 HTTP TTS。保持网关回环绑定，单独直接运行其默认配置会监听所有接口。网关可能暂停并恢复 LLM，PID 文件必须只指向同一实例管理的子进程。勿把评测探针、独占锁脚本或测试索引接入生产。本包没有安装器、常驻服务配置或生产准入结论。

复验结束由原守护程序回收本批进程。需要中止时在该批次私有评测根目录创建空 `STOP` 文件，等待并检查 `reaped` 日志。不要按名称清理进程，不修改旧服务、模型或系统库。失败批次保留在私有目录，下一次使用新目录。恢复 B 对照时沿用原评测项目的 `B` 配置与 `fitB03` 证据，换用新标签。生产回退应恢复原先已验收的应用、原生库和完整配置组合，核对服务健康与语音样例，不能仅删除 F32 差量。
