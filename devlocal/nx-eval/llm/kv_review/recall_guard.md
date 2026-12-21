# W 与 WR 的 prompt-only 复核

这里只做过本机离线检查，尚无 WR 板端结果。[recall_candidate.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/recall_candidate.py#L54-L100) 产生固定历史请求，WR 仅在 W 系统词末尾加 65 字。W 和 WR 各有 16 次满足消息追加条件的续轮。能否命中要看服务返回值。

## 最小上传与依赖

在已有 recall03、llmPrompt02 的评测环境下，上传 [recall_guard.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/recall_guard.py)、[recall_candidate.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/recall_candidate.py)、[audit.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/audit.py) 三个文件。无需上传历史输出、测试或报告。

- [common.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/common.py)、[history_probe.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/history_probe.py)、[recall_modes.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/recall_modes.py) 均与 [llmPrompt02 清单](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/llmPrompt02/sha.json) 和 [recall03 清单](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/recall03/sha.json) 的哈希一致。两次归档都未列出嵌套的 [rules.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/style/rules.py)。若板端缺失或版本不同，确认可同步后将 `llm/style/rules.py` 一并上传。
- [guard.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/guard.py#L20-L27) 虽然仅启动 LLM，仍读取 [B.env](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/B.env)、[KUP.json](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/KUP.json)、B 应用、模型配置及 ASR、TTS 库等原环境文件。守护脚本记录的 Python 哈希只覆盖评测根目录及其下一层和应用树。执行器[额外核对](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/recall_guard.py#L36-L72)真实导入路径，把七个源文件和完整计划的摘要写进命令。摘要或 KUP 配置不符时，在首次发请求前退出。守护脚本此时可能已启动 LLM。
- 旧归档的服务二进制 SHA-256 均为 `3faa6808b9086fcd86841fcf222145ff6344f4f4478e59d90f845a8567753e51`，模型目录均为 `/home/wwxq/models/MiniCPM5-2B-int8`。执行器报告 `binary` 与 `model_dir`，未强制绑定旧二进制哈希，也未核验模型权重字节。跨轮比较时先核对这两项。

## 执行

仅由有权限的操作者在本机运行下段。每次换一个两端均未使用的标签。`--command` 只生成参数。保留 `"$probe"` 作为唯一探针命令，[nx.sh](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/nx.sh#L1-L8) 的 `run` 走 `nx_locked.sh`，再由 [guard.py](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/guard.py#L80-L87) 添加板端解释器。不要单独运行生成的 `--send` 命令。执行器核对守护脚本元数据，锁由外层脚本取得。

```bash
(
  set -eu
  cd /Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval
  label=recallWR71a
  test ! -e "runs/$label"
  probe=$(python3 -B llm/kv_review/recall_guard.py --seed 71 --command)
  ./nx.sh put llm/kv_review/recall_guard.py llm/kv_review/recall_candidate.py llm/kv_review/audit.py
  rc=0
  ./nx.sh run KUP "$label" llm "$probe" || rc=$?
  ./nx.sh get "$label"
  python3 -B llm/kv_review/recall_guard.py --seed 71 --verify "runs/$label"
  exit "$rc"
)
```

若守护脚本失败，命令仍尝试回收诊断记录。标签冲突时旧目录不可当作本次结果。`--verify` 使用原标签、相同种子和相同七份源码，逐行重算原始记录，无需推理。源码更新后重新生成命令并换标签。

## 判读

1. [每条请求准入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/recall_guard.py#L75-L83)读取 thermal_zone8，10–77 °C 放行，超过 77 且低于 84 °C 时每 0.5 秒复查，最多等待 90 秒。无效读数、达到 84 °C 或冷却超时终止。等待时间与准入温度逐条保存。请求执行中仍由[原守护脚本](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/guard.py#L32-L54)独立检查温度、内存、交换空间、磁盘、时限和 STOP 标志。准入温度不能代替运行峰值。
2. [逐条验证](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/recall_guard.py#L86-L143)共 128 个请求，期望 96 次强制 reset、32 次 hit，W 与 WR 各 32 个冷启动对复用配对、16 个命中。冷对照在同一 KUP 服务中每轮强制 reset。只接受 `kv_hit=true`、`kv_reason=hit`、`kv_hits` 从零按命中逐次递增且 `0 < kv_cached_tokens ≤ 上轮 prompt_tokens`、缓存少于本轮 prompt 的回执。异常回执先落盘再停。服务[仅在恢复成功后增加计数](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv.patch#L345-L358)。`hit_rows` 指向原始行，`full_old_prefix` 单列复用全部旧 prompt 的次数。服务未返回输入 token 序列，无法独立复核输入逐 token 公共前缀或证明提速。
3. [冷、热配对](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/recall_candidate.py#L102-L140)比较同一组内的文本、生成 token ID、末次采样与输入长度。`all_exact=false` 会保留报告并返回非零。`changed` 覆盖全部配对，`hit_changes` 只列命中续轮。不能把 W 与 WR 的输出差异算作 KV 漂移。`needs_semantic_review` 中的词面提示仍需逐条核对主语、更正、引用与回执。冻结助手历史允许故意插入冲突，不能由此推断自由对话记忆效果。

归档新增的文件字段可见[记录函数](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/recall_guard.py#L101-L125)和[报告写入](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/recall_guard.py#L158-L173)。

```text
recall_manifest.json   七份源码摘要与计划摘要
thermal.jsonl          准入温度、等待时间、请求体摘要和序号
recall_wr.jsonl        逐行请求体、完整解析回执以及耗时
recall_check.json      完整复核后生成的命中、漂移与语义待审清单
```

## 本机离线回归

在评测根目录执行下列命令。[新增测试](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/llm/kv_review/test_recall_guard.py)用历史清单、合成响应和模拟温度检查正常复核、错误路径、计数、截断、温控、摘要和仅末采样漂移，不调用板端服务。首次回归共 21 项通过，其中新加 8 项。

```bash
python3 -B -m unittest discover -s llm/kv_review -p 'test_*.py' -v
python3 -B llm/kv_review/recall_guard.py --seed 71 --command
```
