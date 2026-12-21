# 输出语音回读

在 `nx-eval` 根目录运行。只需 Python 3 和 NumPy。离线自测会模拟转写返回值。`--dry-run` 只校验音频、切片和重采样，不连接 ASR。每次使用新的输出目录或 guard 运行名。

```sh
python3 -B readback/test_readback.py -v
python3 -B readback/readback.py --dry-run --out readback/checkABC \
    --tts runs/ttsA --tts runs/ttsB --tts runs/ttsC
```

在 NX 现有锁内通过 guard 只启动一份 B 版 ASR。将示例中的 `voiceA`、`voiceB` 替换为已落盘的实际运行名。`--voice` 和 `--tts` 均可重复，可仅测一类。`smokeB` 只有端到端计时记录，缺少回读所需的 WAV 和 `voice.jsonl`。

```sh
python3 guard.py B readbackABC asr \
    'readback/readback.py --voice runs/voiceA --voice runs/voiceB --tts runs/ttsA --tts runs/ttsB --tts runs/ttsC'
```

- 只向 `127.0.0.1:18401/transcribe` 逐片提交 16 kHz 单声道 PCM16。保留同轮 guard 的 `env.json` 和 `sha.json`。worker 返回的 `engine` 名硬编码为 1.7B，`smokeB` 配置的模型目录为 0.6B。
- 输出到 `RUN_DIR` 下的 `readback.jsonl` 和 `readback_summary.json`。逐行检查 `status`、`excluded` 和 `chunks`。`no_output` 表示原始记录未显示输出、也找不到 WAV。`error` 包括报告有音频却缺文件、长度或哈希不符、请求失败等，处理完所有输入后退出 2。缺失整个输入清单也记为错误。汇总的 `scored` 仅统计有效对照，需要与 `expected` 一起报告。
- 网关输入按 `voice.jsonl` 的 `tag.wav` 读取，跳过 `group=interrupt`。用 `reply` 对照回读，原始 `ref` 是用户说的话。对比 `clause_score` 与 `clause_vs_reply` 可辅助定位分句改写。重复 tag、源端报错、意外打断、多 epoch、缺少或存在多个最终回复的行均标记并排除出汇总 CER。WAV 可按 `timeline` 校验字节数，源数据没有保存输出内容哈希，因此无法排除同长度的误替换。
- 固定文本按 `results.json` 中每一轮、每一条 `texts` 对应的 `pcm/{key}_{round}.pcm` 读取并校验逐行 SHA256。重复轮次仍逐条回读。`unique_pcm` 可区分重复录音，不应把相同录音或拼接文本算作独立语料。
- 24 kHz 长音频在 16–25.5 秒区间找最长连续低能量段的中点，要求 10 ms 帧 RMS ≤ 0.010、至少持续 80 ms。若找不到，在 60 ms 平均能量最低处切开并标 `low_energy_fallback`。分片首尾连续，无重叠或丢弃。以 Kaiser 窗 sinc 低通重采样，保证送入 ASR 的每片小于 26 秒。切点、非 EOS、空转写需重点复核。
- NFKC、大小写折叠、删除空白和 Unicode 标点后计算字符 Levenshtein 距离。汇总 CER 为总编辑数除以总参考字符数，可超过 100%。不做数字口语化、同音替换或繁简转换。`missing_sentences` 表示对齐中至少 80% 句内字符被删除，`repeated_sentences` 表示整句在转写中的精确出现次数超过参考。`dropped_spans` 标出连续至少 4 字的删除，`repeated_phrases` 检查额外的至少 4 字连续复读。句子按句号、问号、叹号、分号或换行划分，偏移量基于归一化后的字符。
- 这些标记只用于定位待听音频。ASR 自身错漏、数字读法、短句误匹配、跨片断词都会影响结果。录音是收到的 PCM 直接拼接，未还原网络断流、客户端排队或扬声器播放。回读无法证明自然度、语义正确性、真实停顿或听感。A 与 B 回复可能不同，跨版本比对固定文本时应单列结果。
