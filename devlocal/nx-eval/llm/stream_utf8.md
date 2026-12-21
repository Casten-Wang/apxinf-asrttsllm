# 可选的 ByteLevel 流式解码修复

此补丁只应用在已合入 `kv.patch` 的隔离构建目录。原 `build.sh` 和 `kv.patch` 保持原样。先在此目录执行以下命令，`out` 选用新的构建路径。

```bash
set -euo pipefail
here=$PWD
out=$PWD/build-kv-utf8
export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"
bash build.sh "$out" --stage
cd "$out/src"
patch -p1 -F 0 -f < "$here/stream_utf8.patch"
rustc --edition 2021 --test llm-server/src/stream_text.rs -o "$out/utf8-tests"
"$out/utf8-tests"
export CARGO_TARGET_DIR="$out/target" CARGO_BUILD_JOBS=2
bash "$here/replay_utf8.sh" "$out" "$HOME/models/MiniCPM5-2B-int8/tokenizer.json"
export APXINF_CUDA_ARCH=sm_87 APXINF_NVCC_PARALLELISM=2
cargo check --tests --offline --locked --manifest-path llm-server/Cargo.toml
```

若用于 NX 对照实验，需在允许构建时从同一目录、沿用上面的环境变量执行 `cargo build --release --offline --locked --manifest-path llm-server/Cargo.toml`。二进制在 `$out/target/release/apxinf-llm-server`。将修复单独标注为一项变更，避免把文字纠错归因给 KV 复用。

## 回放证据

devB 的 `w03_fruits` 流事件已经出现 `；`、`�`、`桃`，从 `�` 到 `桃` 间隔约 83 ms，约为常规 token 耗时的三倍。网关直接转发 LLM 的 delta。以 MiniCPM5-2B-int8 原分词器（SHA-256 `3e065a558a034185fe299917b398685c1facd0169a9eea1e629eb30c171fed81`）及 `tokenizers 0.20.4` 离线构造“维生素C；猕猴桃酸甜可口，”，旧逻辑重现“维生素C；�桃酸甜可口，”。原始生成 ID 未记录，无法据此确定历史回复的缺字。

| 新增 token ID | 全文解码末尾 | 旧增量 | 修复后增量 |
| --- | --- | --- | --- |
| 3967 | ；� | � | 空 |
| 265 | ；猕 | 空 | 猕 |
| 32971 | ；猕猴 | 空 | 猴 |
| 16515 | ；猕猴桃 | 桃 | 桃 |

修复只提交去掉临时尾部 U+FFFD 后的稳定前缀。首个可见增量保留模型首 token 耗时 `ttft_ms`，实际首次可读文字的延迟由客户端单独计时。正常结束时补齐尚未提交的内容，包括确实为 U+FFFD 或长度上限截断半个字符的情况，与完整解码对齐。连接失败或前缀被改写时中止，不追加 `[DONE]`、不保存该请求的 KV。

`replay_utf8.sh` 用 CPU 检查 8 个样例的所有生成长度，期望为 `PASS 49 full or truncated generations`。它只依赖已缓存的 Rust 依赖和 tokenizer JSON，不加载权重。补丁的 4 项单测另行验证首个可见增量、汉字跨 token、尾部截断和前缀冲突。上述检查不覆盖 GPU 推理和真实网络。若做端到端确认，开启 `APXINF_LLM_KV_DEBUG=1`，以相同确定性请求对比流式和非流式返回，先核对 `usage.kv_token_ids` 完全一致，再核对所有 delta 拼接后与非流式文本逐字相等。
