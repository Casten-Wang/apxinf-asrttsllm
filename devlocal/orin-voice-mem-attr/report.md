# Orin 板载语音栈 —— 设备内存归因（只观测）

- 板子：`orin1`（Linux 6.8.12-1021-tegra aarch64，Tegra）
- 仓库：`/home/wwxq/Projects/users/wangchaofan/apxinf-unified`（分支 `wangchaofan/cuda-qwen3-tts-s3`，工作树 100 个未提交文件，全程只读）
- 语音栈：`/home/wwxq/Projects/users/wangchaofan/apxinf-voice`
- 施工手册 `orin-nx-p0-workorder.md` 在本地和 orin1 上均未找到，按粘贴的任务文本执行。
- 未修改任何 `.rs`；未执行任何 git 破坏性命令；未 kill / 重启任何服务。新增文件仅 2 个：`bench/ttfa_check.py`、`bench/nvmap_attr.sh`。

## T1 · TTFA 口径校准

```
$ cd /home/wwxq/Projects/users/wangchaofan/apxinf-voice
$ python3 bench/ttfa_check.py /tmp/tl_r7.json
file         /tmp/tl_r7.json
audio_s      1.04
t_end_ms     1601.6
first_pcm    1602.6
ttfa_ms      377.14
client_ttfa  1.04
ratio        4.25
first_pcm - t_end_ms 1.0
clauses      2  audio_ms 6960.0
```

预期 `first_pcm=1602.6`、`ttfa_ms=377.14`、低估约 4.2 → 实测 ratio **4.25**，全部命中。

**结论**：`turn_bench` 的 `ttfa_ms` 从"调 ASR"起算，不含用户发声与 VAD hangover（本 turn 送了 1.04 s 音频 + 0.5 s 静音，正是 1602.6−377.1≈1225 ms 的差额），不可对外使用。

## T2 · 设备内存归因

```
$ ./bench/nvmap_attr.sh
svc      pid       handles    nvmap_MiB
asr      106063       1099       9201.2
llm      105298        849       8497.6
tts      106901       1353      10458.4
gateway  6894            0          0.0

### asr (106063) top 10 handle sizes
     593 x    8388608 =   4744.00 MiB
     220 x    2097152 =    440.00 MiB
     116 x       4096 =      0.45 MiB
      59 x    4194304 =    236.00 MiB
      28 x   50331648 =   1344.00 MiB
      28 x   25165824 =    672.00 MiB
      16 x       8192 =      0.12 MiB
      14 x      65536 =      0.88 MiB
       4 x    1048576 =      4.00 MiB
       2 x   92160000 =    175.78 MiB
```

手册里那条命令的原始输出：

```
$ sudo -n cat /sys/kernel/debug/nvmap/handles_by_pid/$(cat logs/asr.pid) \
    | awk 'NR>1{print $2}' | sort -n | uniq -c | sort -rn | head -10
    593 8388608
    220 2097152
    116 4096
     59 4194304
     28 50331648
     28 25165824
     16 8192
     14 65536
      4 1048576
      2 92160000
```

| 服务 | pid | handles | nvmap | 检查点 payload | 倍率 |
|---|---|---|---|---|---|
| asr | 106063 | 1099 | 9201.2 MiB | 4480.9 MiB | 2.05× |
| llm | 105298 | 849 | 8497.6 MiB | 4800.0 MiB | 1.77× |
| tts | 106901 | 1353 | 10458.4 MiB | 3679.0 MiB | 2.84× |
| gateway | 6894 | 0 | 0.0 MiB | — | — |

`iovmm/allocations` 的按客户端汇总与上表一致（asr 9422000K / llm 8701576K / tts 10709412K，设备侧合计 28856316K ≈ 27.5 GiB，整机 MemTotal 61.4 GiB）。

### 9201.2 MiB 的精确分解（asr）

用检查点 `weights.safetensors` 的表头与 nvmap 句柄逐尺寸求交：

| 分项 | MiB |
|---|---|
| 权重 payload，与检查点尺寸逐一匹配 | **4472.4** |
| 小张量分配粒度填充：489×8 MiB + 123×2 MiB + 2×4 MiB | **4166.0** |
| 真实运行时 scratch（197.75 + 87.89×2 + 51.42 + 37.50 + 21.97×2 + 16.00 + 7.29 + 5.71×2 + 5.20 + 3.96×2 + 2.95 + 1.00×4 + 尾块） | **562.8** |
| 合计 | **9201.2** |

其中 16.00 MiB 恰好等于 `cuda_qwen3_asr/model/mod.rs:31` 的 `STAGE_WORKSPACE_BYTES`，佐证第三项确实是运行时 scratch。

**关键否证**：检查点里只有 2 个 593.5 MiB 张量（`text.embed.w`、`text.lm_head.w`），nvmap 里 593.5 MiB 块也只有 **2** 个，没有出现"两个接近全模型大小的块"。

## T3 · 读代码定位

手册给的两个路径都不存在：

```
$ sed -n '150,200p' crates/apxinf-model/src/weights.rs
sed: can't read crates/apxinf-model/src/weights.rs: No such file or directory
$ wc -l crates/apxinf-model/src/cuda_qwen3_asr/{weights.rs,load.rs}
  60 .../cuda_qwen3_asr/weights.rs
  36 .../cuda_qwen3_asr/load.rs
```

`crates/apxinf-model/src/weights.rs` 不存在；ASR 的权重存储是 `cuda_qwen3_asr/weights.rs`（全文 60 行，无 150/540 行），`load.rs` 全文 36 行。因此"上传两次"只需读这一个文件即可判定：

```
$ cat -n crates/apxinf-model/src/cuda_qwen3_asr/weights.rs
    15  pub struct Weights {
    16      host: HashMap<String, Tensor>,
    17      device: HashMap<String, Tensor>,
    18  }
    31      /// Upload a tensor once and return a shallow clone of the device tensor.
    32      pub fn get(&mut self, ctx: &Context, key: &str) -> Result<Tensor> {
    33          if let Some(tensor) = self.device.get(key) {
    34              return Ok(tensor.clone());
    35          }
    36          let host = self
    37              .host
    38              .remove(key)
    39              .ok_or_else(|| Error::Other(format!("missing qwen3-asr weight {key}")))?;
    46          // Stream-ordered upload: every consumer launch runs on the context's
    47          // non-blocking stream, so the weight must be ordered against it.
    48          let device = transfers::to_cuda_on(ctx, &host)?;
    49          self.device.insert(key.to_owned(), device.clone());
    50          Ok(device)
    51      }
```

上传侧只请求"张量真实字节数"，没有 f32 中转、没有分块：

```
$ cat -n crates/apxinf-cuda-new/src/transfers.rs   # to_cuda_on
    31      let bytes = tensor.storage().as_cpu()...
    35      let buffer = CudaBuffer::alloc(bytes.len(), ctx.device_id())...
    37      ffi::cudaMemcpy(buffer.ptr(), bytes.as_ptr(), bytes.len(), cudaMemcpyHostToDevice, ...)

$ cat -n crates/apxinf-cuda-new/src/buffer.rs       # CudaBuffer::alloc
    76      pub fn alloc(num_bytes: usize, device: usize) -> Result<Self, String> {
    82          ffi::check_cuda(ffi::cudaMalloc(&mut ptr, num_bytes))?;
```

`crates/apxinf-model/src/cuda_qwen3_asr/load.rs` 全文 36 行，只有 `grep -n "upload|to_device|alloc"` **零命中**（exit 1），即注册入口不碰设备内存，逐权重上传只发生在 `model/mod.rs → model/*.rs` 的 `weights.get()` 上。

## T3 结论

**D —— 以上都不是**，原因是：**权重只上传一次、且是按真实字节数一次整块上传；多出来的 4716 MiB 不是重复，而是"每个小张量各自 cudaMalloc + 落到 8 MiB / 2 MiB 分配桶"的粒度膨胀（4166 MiB）加上真实运行时 scratch（约 563 MiB）。**

逐条否证：

- **A 权重上传两次 → 否。** 若重复，权重侧应 ≈ 8962 MiB 并出现第 3、4 个 593.5 MiB 块；实测权重侧 4472.4 MiB（对检查点 4480.9 MiB，99.8%），593.5 MiB 块正好 2 个。`weights.rs:33-35` 有 device 缓存，`get()` 幂等。
- **B f32 中转缓冲 → 否。** 全量 f32 中转需恰好 +4481 MiB，且 `transfers.rs:35` / `buffer.rs:82` 都用 `bytes.len()` 原样下发，无放大；dump 中也没有 1187 MiB 级别的镜像块。
- **C 分块上传未合并 → 否（按字面定义）。** 大张量没有被切开：24 MiB×28、48 MiB×28、593.5 MiB×2 与检查点一对一。真正的 8 MiB 块堆积是**每个小张量的独立分配被填充到 8 MiB**，不是单个张量被切成多块。
- **膨胀是全局性的，不是 ASR 特有。** 同一签名在 llm（多出 337 个 8 MiB + 52 个 2 MiB，+3140 MiB）和 tts（多出 561 个 8 MiB + 325 个 2 MiB，+5182 MiB）上一模一样，说明发生在 CUDA/nvmap 分配路径，而不是 `cuda_qwen3_asr` 的代码里。

## 一句话

**是"记账口径"**：这些 DRAM 确实被占着，但不是模型数据翻倍——权重只有一份，多出来的 4.7 GiB 是每张量独立分配后被 8 MiB/2 MiB 桶填充的浪费（占 4.1 GiB），外加约 0.55 GiB 真实 scratch；对外可宣称的"模型设备占用"应按 payload 计（ASR 4481 MiB），nvmap 数值不可直接当模型大小报。

## 停在这里，未做的事

- 未做 P1（换模型）、未做量化。
- 未找到 8 MiB / 2 MiB 这两个桶常量在上层 Rust 里的定义；`grep -rn "8388608|8 \* 1024 \* 1024|1 << 23"` 在 `crates/` 下只命中 `qwen3_tts/code2wav.rs:373` 与 `metal_minicpm5/dspark.rs:58`，与 ASR 无关。填充发生在 `cudaMalloc` 之下（CUDA/nvmap 驱动侧），本阶段只读，未进一步二分。
- 手册中的 `orin-nx-p0-workorder.md` 不在本机也不在 orin1，T4（NX 硬件）按要求直接跳过。
