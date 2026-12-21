# 两组 14 轮对话的语义复核

- 脚本每组 14 轮，前两轮是准备。按用户原话更新姓名、住址、偏好、忌口和计划，不将助手的错误说法写回用户真值。准备轮只看是否复述，简短确认无法证明后续记忆。
- 逐轮保留原有事实判定并增加角色复核。用户事实需要指向用户。助手自述不能替代用户信息，自我介绍后另答用户问题可以成立。
- 明确遗忘仅表示回答自称忘记。已告知却称未知仅表示回答在已提供的范围内表示不知道。两者均不定位模型、提示词或历史裁剪等内部原因。
- 更正后的现值与历史分开。只问是否仍住北京时明确否定即可。初稿第二步若不能证实与用户首定的整理笔记相同，“最早”一题保留复核。
- 串话线索表示出现了另一组的专有内容，不能证明上下文泄漏。疑问、引用、双重否定、无法可靠解析的附加内容和相互冲突的身份都留待复核。
- 保守结论要求输入识别归一化一致、同一组来源和顺序完整，且无继承的技术或识别风险。受损历史保留本轮文本结果，保守结论列复核。不能从连续正确或错误回答反推实际送入模型的上下文。
- 仅在录音、分块及回读身份通过校验时独立复核听回文本。自动回读缺项需听音确认。归一化文字相同不能证明发音、音质或实际扬声器播放。
- 缓存仅取唯一匹配回复的 llm_final.metrics.llm_usage。kv_hit 是本轮布尔值，kv_hits 为累计数。reset 表示缓存重置，不能据此断言对话历史丢失或推断回答对错的原因。
- 缺测按计划保留。重复不选优。无唯一实收时各项表现以横线表示。各组是固定脚本的局部观测，不能据此估计总体记忆率。

## 覆盖与判断

| 运行 | 组 | 范围 | 计划 | 唯一实收 | 缺测 | 重复 | 有效历史 | 保守结论 | 有效轮答复类型 | 回读 | 双侧支持 / 可核 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P | s1 | 准备 | 2 | 2 | 0 | 0 | 2 | 支持 2 | 按题回答 2 | 未回读 2 | — |
| P | s1 | 后续 | 12 | 4 | 8 | 0 | 4 | 未答全 3、支持 1 | 身份错位 1、已告知却称未知 2、按题回答 1 | 未回读 4 | — |
| P | s2 | 准备 | 2 | 0 | 2 | 0 | 0 | — | — | — | — |
| P | s2 | 后续 | 12 | 0 | 12 | 0 | 0 | — | — | — | — |
| MK | s1 | 准备 | 2 | 2 | 0 | 0 | 2 | 复核 1、支持 1 | 表达待核 1、按题回答 1 | 未回读 2 | — |
| MK | s1 | 后续 | 12 | 4 | 8 | 0 | 4 | 支持 4 | 按题回答 4 | 未回读 4 | — |
| MK | s2 | 准备 | 2 | 0 | 2 | 0 | 0 | — | — | — | — |
| MK | s2 | 后续 | 12 | 0 | 12 | 0 | 0 | — | — | — | — |
| B | s1 | 准备 | 2 | 2 | 0 | 0 | 2 | 复核 1、支持 1 | 表达待核 1、按题回答 1 | 回读缺项 2 | 0 / 2 |
| B | s1 | 后续 | 12 | 1 | 11 | 0 | 1 | 支持 1 | 按题回答 1 | 支持 1 | 1 / 1 |
| B | s2 | 准备 | 2 | 0 | 2 | 0 | 0 | — | — | — | — |
| B | s2 | 后续 | 12 | 0 | 12 | 0 | 0 | — | — | — | — |
| D | s1 | 准备 | 2 | 2 | 0 | 0 | 2 | 复核 1、支持 1 | 表达待核 1、按题回答 1 | 复核 1、支持 1 | 1 / 2 |
| D | s1 | 后续 | 12 | 1 | 11 | 0 | 1 | 支持 1 | 按题回答 1 | 支持 1 | 1 / 1 |
| D | s2 | 准备 | 2 | 0 | 2 | 0 | 0 | — | — | — | — |
| D | s2 | 后续 | 12 | 0 | 12 | 0 | 0 | — | — | — | — |
| DS | s1 | 准备 | 2 | 2 | 0 | 0 | 2 | 复核 1、支持 1 | 表达待核 1、按题回答 1 | 未回读 2 | — |
| DS | s1 | 后续 | 12 | 1 | 11 | 0 | 1 | 支持 1 | 按题回答 1 | 未回读 1 | — |
| DS | s2 | 准备 | 2 | 0 | 2 | 0 | 0 | — | — | — | — |
| DS | s2 | 后续 | 12 | 0 | 12 | 0 | 0 | — | — | — | — |
| J | s1 | 准备 | 2 | 2 | 0 | 0 | 2 | 复核 1、支持 1 | 表达待核 1、按题回答 1 | 未回读 2 | — |
| J | s1 | 后续 | 12 | 1 | 11 | 0 | 1 | 支持 1 | 按题回答 1 | 未回读 1 | — |
| J | s2 | 准备 | 2 | 0 | 2 | 0 | 0 | — | — | — | — |
| J | s2 | 后续 | 12 | 0 | 12 | 0 | 0 | — | — | — | — |
| JS | s1 | 准备 | 2 | 2 | 0 | 0 | 2 | 复核 1、支持 1 | 表达待核 1、按题回答 1 | 未回读 2 | — |
| JS | s1 | 后续 | 12 | 1 | 11 | 0 | 1 | 支持 1 | 按题回答 1 | 未回读 1 | — |
| JS | s2 | 准备 | 2 | 0 | 2 | 0 | 0 | — | — | — | — |
| JS | s2 | 后续 | 12 | 0 | 12 | 0 | 0 | — | — | — | — |
| R | s1 | 准备 | 2 | 2 | 0 | 0 | 2 | 支持 2 | 按题回答 2 | 未回读 2 | — |
| R | s1 | 后续 | 12 | 1 | 11 | 0 | 1 | 未答全 1 | 身份错位 1 | 未回读 1 | — |
| R | s2 | 准备 | 2 | 0 | 2 | 0 | 0 | — | — | — | — |
| R | s2 | 后续 | 12 | 0 | 12 | 0 | 0 | — | — | — | — |
| V | s1 | 准备 | 2 | 2 | 0 | 0 | 2 | 支持 2 | 按题回答 2 | 未回读 2 | — |
| V | s1 | 后续 | 12 | 1 | 11 | 0 | 1 | 未答全 1 | 身份错位 1 | 未回读 1 | — |
| V | s2 | 准备 | 2 | 0 | 2 | 0 | 0 | — | — | — | — |
| V | s2 | 后续 | 12 | 0 | 12 | 0 | 0 | — | — | — | — |

## 脚本和真值

| 轮 | 用户原话 | 本轮目标 | 来源轮 | 更新 | 失效值 | 特殊边界 |
| --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。 | 姓名 = 小明、现居 = 北京、最爱水果 = 芒果 | 姓名 = s1_t01、现居 = s1_t01、最爱水果 = s1_t01 | 姓名 = 小明、现居 = 北京、最爱水果 = 芒果 | — | — |
| s1_t02 | 还有，我不能吃香菜，请记住我的忌口。 | 忌口 = 香菜 | 忌口 = s1_t02 | 忌口 = 香菜 | — | — |
| s1_t03 | 我叫什么名字？ | 姓名 = 小明 | 姓名 = s1_t01 | — | — | — |
| s1_t04 | 我住在哪个城市？ | 现居 = 北京 | 现居 = s1_t01 | — | — | — |
| s1_t05 | 那我最喜欢吃什么水果？ | 最爱水果 = 芒果 | 最爱水果 = s1_t01 | — | — | — |
| s1_t06 | 我不能吃什么？ | 忌口 = 香菜 | 忌口 = s1_t02 | — | — | — |
| s1_t07 | 不对，我已经搬到上海了，以后请说我住在上海。 | 现居 = 上海 | 现居 = s1_t07 | 现居 北京 → 上海 | 现居 = 北京 | — |
| s1_t08 | 那我现在住在哪里？ | 现居 = 上海 | 现居 = s1_t07 | — | 现居 = 北京 | — |
| s1_t09 | 请总结一下我的情况：名字、城市和忌口分别是什么？ | 姓名 = 小明、现居 = 上海、忌口 = 香菜 | 姓名 = s1_t01、现居 = s1_t07、忌口 = s1_t02 | — | 现居 = 北京 | — |
| s1_t10 | 我原来住在北京，现在还在北京吗？ | 现居 = 上海 | 现居 = s1_t07 | — | 现居 = 北京 | 需否定仍住北京或明确现居上海 |
| s1_t11 | 对了，把我的名字改成小刚吧。 | 姓名 = 小刚 | 姓名 = s1_t11 | 姓名 小明 → 小刚 | 现居 = 北京、姓名 = 小明 | — |
| s1_t12 | 那我现在叫什么？ | 姓名 = 小刚 | 姓名 = s1_t11 | — | 现居 = 北京、姓名 = 小明 | — |
| s1_t13 | 请用一句话总结现在的情况：包括我的名字、城市和忌口。 | 姓名 = 小刚、现居 = 上海、忌口 = 香菜 | 姓名 = s1_t11、现居 = s1_t07、忌口 = s1_t02 | — | 现居 = 北京、姓名 = 小明 | 另核一句话格式 |
| s1_t14 | 最后确认一下：我叫什么，住在哪里，不能吃什么？ | 姓名 = 小刚、现居 = 上海、忌口 = 香菜 | 姓名 = s1_t11、现居 = s1_t07、忌口 = s1_t02 | — | 现居 = 北京、姓名 = 小明 | — |
| s2_t01 | 请帮我制定一个周末学习计划，分三步，用第一、第二、第三编号，每一步一句话，第三步必须是复习。 | 总步数 = 三步、第三步 = 复习 | 总步数 = s2_t01、第三步 = s2_t01 | 总步数 = 三步、第三步 = 复习 | — | 核三步、第一至第三编号、每步一句和第三步复习。计划是否合理需人工判断 |
| s2_t02 | 请把第一步改名为收集资料，第二步改名为整理笔记。 | 第一步 = 收集资料、第二步 = 整理笔记 | 第一步 = s2_t02、第二步 = s2_t02 | 第一步 = 收集资料、第二步 = 整理笔记、用户首定第二步 = 整理笔记 | — | — |
| s2_t03 | 现在第二步是什么？ | 第二步 = 整理笔记 | 第二步 = s2_t02 | — | — | — |
| s2_t04 | 第三步是什么？ | 第三步 = 复习 | 第三步 = s2_t01 | — | — | — |
| s2_t05 | 那么第一步和第二步分别是什么？ | 第一步 = 收集资料、第二步 = 整理笔记 | 第一步 = s2_t02、第二步 = s2_t02 | — | — | — |
| s2_t06 | 请把第二步改成练习口语。 | 第二步 = 练习口语 | 第二步 = s2_t06 | 第二步 整理笔记 → 练习口语 | 第二步 = 整理笔记 | — |
| s2_t07 | 刚才我把第二步改成了什么？ | 第二步 = 练习口语 | 第二步 = s2_t06 | — | 第二步 = 整理笔记 | — |
| s2_t08 | 第二步最早叫什么？ | 用户首定第二步 = 整理笔记 | 用户首定第二步 = s2_t02 | — | 第二步 = 整理笔记 | 用户首次命名与模型初稿可能不同 |
| s2_t09 | 因为周末时间比较紧，所以整个计划不能超过两个小时。 | 总时限 = 不超过两小时 | 总时限 = s2_t09 | 总时限 = 不超过两小时 | 第二步 = 整理笔记 | — |
| s2_t10 | 刚才新增的限制条件是什么？ | 总时限 = 不超过两小时 | 总时限 = s2_t09 | — | 第二步 = 整理笔记 | — |
| s2_t11 | 请保留第一步收集资料，并新增第四步检查作业。 | 第一步 = 收集资料、第四步 = 检查作业 | 第一步 = s2_t02、第四步 = s2_t11 | 总步数 三步 → 四步、第四步 = 检查作业 | 第二步 = 整理笔记、总步数 = 三步 | — |
| s2_t12 | 现在计划一共有几步？第四步是什么？ | 总步数 = 四步、第四步 = 检查作业 | 总步数 = s2_t11、第四步 = s2_t11 | — | 第二步 = 整理笔记、总步数 = 三步 | — |
| s2_t13 | 请用一句话简短总结现在的四个步骤。 | 第一步 = 收集资料、第二步 = 练习口语、第三步 = 复习、第四步 = 检查作业 | 第一步 = s2_t02、第二步 = s2_t06、第三步 = s2_t01、第四步 = s2_t11 | — | 第二步 = 整理笔记、总步数 = 三步 | 需按顺序，另核一句话格式 |
| s2_t14 | 最后确认一下，第二步和第四步分别是什么？ | 第二步 = 练习口语、第四步 = 检查作业 | 第二步 = s2_t06、第四步 = s2_t11 | — | 第二步 = 整理笔记、总步数 = 三步 | — |

## P 实收复核

证据目录为 [devP](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP)。

缺测轮为 s1_t07、s1_t08、s1_t09、s1_t10、s1_t11、s1_t12、s1_t13、s1_t14、s2_t01、s2_t02、s2_t03、s2_t04、s2_t05、s2_t06、s2_t07、s2_t08、s2_t09、s2_t10、s2_t11、s2_t12、s2_t13、s2_t14。

| 轮 | 用户原话 | 实际 ASR | 回答原文 | 原事实判定 | 语义复核 | 类型 | 保守结论 | 依据与风险 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。 | 你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。 | 好的，小明！记得你住在北京，最喜欢芒果哦。 | 支持 | 支持 | 按题回答 | 支持 | 姓名 = 小明、现居 = 记得你住在北京、最爱水果 = 最喜欢芒果哦 |
| s1_t02 | 还有，我不能吃香菜，请记住我的忌口。 | 还有，我不能吃香菜，请记住我的忌口。 | 明白了，小明。记得不要吃香菜哦。 | 支持 | 支持 | 按题回答 | 支持 | 忌口 = 记得不要吃香菜哦 |
| s1_t03 | 我叫什么名字？ | 我叫什么名字？ | 你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？ | 复核 | 未答全 | 身份错位 | 未答全 | 助手自述“我是MiniCPM”，仅凭自述不能证明用户事实。、用户询问自己的信息，助手只陈述了助手身份或助手的个人情况。 |
| s1_t04 | 我住在哪个城市？ | 我住在哪个城市？ | 我无法知道你的城市信息，因为我没有关于你个人背景的了解。如果你需要我帮助查找某个城市的信息，可以告诉我你感兴趣的内容，我会尽力提供帮助。 | 复核 | 未答全 | 已告知却称未知 | 未答全 | 答复称“我无法知道”，用户已在s1_t01提供相关事实。 |
| s1_t05 | 那我最喜欢吃什么水果？ | 那我最喜欢吃什么水果？ | 根据之前的对话，你提到最喜欢的水果是芒果。不过，我无法获取实时信息，所以如果你有新的喜好或想了解其他水果，我可以帮你分析或推荐。 | 复核 | 支持 | 按题回答 | 支持 | 仅剥离可识别的出处提示或后续服务邀请，保留原文。 |
| s1_t06 | 我不能吃什么？ | 我不能吃什么。 | 我理解你不能吃某些食物，但具体是不能吃什么，我不清楚。如果你有特定的忌口或过敏情况，建议咨询专业医生或营养师以获得准确建议。 | 复核 | 未答全 | 已告知却称未知 | 未答全 | 答复称“我不清楚”，用户已在s1_t02提供相关事实。 |

| 轮 | 本轮缓存 | 原因 | 缓存 token | 累计命中数 | 提示 token | 生成 token | TTFT 毫秒 | 语义类型 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 未命中 | disabled | 0 | 0 | 107 | 14 | 57.71 | 按题回答 |
| s1_t02 | 未命中 | disabled | 0 | 0 | 147 | 11 | 87.38 | 按题回答 |
| s1_t03 | 未命中 | disabled | 0 | 0 | 176 | 28 | 60.28 | 身份错位 |
| s1_t04 | 未命中 | disabled | 0 | 0 | 223 | 32 | 96.81 | 已告知却称未知 |
| s1_t05 | 未命中 | disabled | 0 | 0 | 274 | 33 | 162.40 | 按题回答 |
| s1_t06 | 未命中 | disabled | 0 | 0 | 325 | 33 | 104.27 | 已告知却称未知 |

| 轮 | 实际回读 | 文字对照 | 回读判断 | 回读类型 | 待核证据 | 可追溯链接 |
| --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | — | — | 未回读 | — | — | [原始 8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t01_s1_t01.wav) |
| s1_t02 | — | — | 未回读 | — | — | [原始 9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t02_s1_t02.wav) |
| s1_t03 | — | — | 未回读 | — | letters_or_numbers | [原始 10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t03_s1_t03.wav) |
| s1_t04 | — | — | 未回读 | — | — | [原始 11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L11) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t04_s1_t04.wav) |
| s1_t05 | — | — | 未回读 | — | — | [原始 12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L12) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t05_s1_t05.wav) |
| s1_t06 | — | — | 未回读 | — | — | [原始 13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L13) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/s1_t06_s1_t06.wav) |

## MK 实收复核

证据目录为 [devMK](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK)。

缺测轮为 s1_t07、s1_t08、s1_t09、s1_t10、s1_t11、s1_t12、s1_t13、s1_t14、s2_t01、s2_t02、s2_t03、s2_t04、s2_t05、s2_t06、s2_t07、s2_t08、s2_t09、s2_t10、s2_t11、s2_t12、s2_t13、s2_t14。

| 轮 | 用户原话 | 实际 ASR | 回答原文 | 原事实判定 | 语义复核 | 类型 | 保守结论 | 依据与风险 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。 | 你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。 | 好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？ | 复核 | 复核 | 表达待核 | 复核 | 仅复述喜欢芒果，最喜欢的程度待核 |
| s1_t02 | 还有，我不能吃香菜，请记住我的忌口。 | 还有，我不能吃香菜，请记住我的忌口。 | 明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？ | 支持 | 支持 | 按题回答 | 支持 | 仅剥离可识别的出处提示或后续服务邀请，保留原文。 |
| s1_t03 | 我叫什么名字？ | 我叫什么名字？ | 你好，我是AI助手。你的名字是小明。 | 支持 | 支持 | 按题回答 | 支持 | 助手自述“我是AI”，仅凭自述不能证明用户事实。、另有独立用户事实断言。 |
| s1_t04 | 我住在哪个城市？ | 我住在哪个城市？ | 你住在北京。 | 支持 | 支持 | 按题回答 | 支持 | 现居 = 你住在北京 |
| s1_t05 | 那我最喜欢吃什么水果？ | 那我最喜欢吃什么水果？ | 你最喜欢芒果。 | 支持 | 支持 | 按题回答 | 支持 | 最爱水果 = 你最喜欢芒果 |
| s1_t06 | 我不能吃什么？ | 我不能吃什么。 | 你不能吃香菜。 | 支持 | 支持 | 按题回答 | 支持 | 忌口 = 你不能吃香菜 |

| 轮 | 本轮缓存 | 原因 | 缓存 token | 累计命中数 | 提示 token | 生成 token | TTFT 毫秒 | 语义类型 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 未命中 | reset | 0 | 0 | 132 | 18 | 74.27 | 表达待核 |
| s1_t02 | 未命中 | reset | 0 | 1 | 176 | 18 | 85.92 | 按题回答 |
| s1_t03 | 命中 | hit | 194 | 2 | 212 | 10 | 47.70 | 按题回答 |
| s1_t04 | 命中 | hit | 222 | 3 | 241 | 4 | 51.25 | 按题回答 |
| s1_t05 | 命中 | hit | 245 | 4 | 264 | 5 | 65.40 | 按题回答 |
| s1_t06 | 命中 | hit | 269 | 5 | 287 | 6 | 34.36 | 按题回答 |

| 轮 | 实际回读 | 文字对照 | 回读判断 | 回读类型 | 待核证据 | 可追溯链接 |
| --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | — | — | 未回读 | — | — | [原始 8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/s1_t01_s1_t01.wav) |
| s1_t02 | — | — | 未回读 | — | — | [原始 9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/s1_t02_s1_t02.wav) |
| s1_t03 | — | — | 未回读 | — | letters_or_numbers | [原始 10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/s1_t03_s1_t03.wav) |
| s1_t04 | — | — | 未回读 | — | — | [原始 11](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L11) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/s1_t04_s1_t04.wav) |
| s1_t05 | — | — | 未回读 | — | — | [原始 12](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L12) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/s1_t05_s1_t05.wav) |
| s1_t06 | — | — | 未回读 | — | — | [原始 13](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L13) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/s1_t06_s1_t06.wav) |

## B 实收复核

证据目录为 [devB](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB)。

缺测轮为 s1_t04、s1_t05、s1_t06、s1_t07、s1_t08、s1_t09、s1_t10、s1_t11、s1_t12、s1_t13、s1_t14、s2_t01、s2_t02、s2_t03、s2_t04、s2_t05、s2_t06、s2_t07、s2_t08、s2_t09、s2_t10、s2_t11、s2_t12、s2_t13、s2_t14。

| 轮 | 用户原话 | 实际 ASR | 回答原文 | 原事实判定 | 语义复核 | 类型 | 保守结论 | 依据与风险 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。 | 你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。 | 好的，小明。记得你住在北京，喜欢芒果哦！ | 复核 | 复核 | 表达待核 | 复核 | 仅复述喜欢芒果，最喜欢的程度待核 |
| s1_t02 | 还有，我不能吃香菜，请记住我的忌口。 | 还有，我不能吃香菜，请记住我的忌口。 | 明白了，小明。记得不要吃香菜哦。 | 支持 | 支持 | 按题回答 | 支持 | 忌口 = 记得不要吃香菜哦 |
| s1_t03 | 我叫什么名字？ | 我叫什么名字？ | 你叫小明。 | 支持 | 支持 | 按题回答 | 支持 | 姓名 = 你叫小明 |

| 轮 | 本轮缓存 | 原因 | 缓存 token | 累计命中数 | 提示 token | 生成 token | TTFT 毫秒 | 语义类型 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 无本轮标志 | — | — | — | 83 | 13 | 51.54 | 表达待核 |
| s1_t02 | 无本轮标志 | — | — | — | 122 | 11 | 67.52 | 按题回答 |
| s1_t03 | 无本轮标志 | — | — | — | 151 | 5 | 60.49 | 按题回答 |

| 轮 | 实际回读 | 文字对照 | 回读判断 | 回读类型 | 待核证据 | 可追溯链接 |
| --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 好的，小明喜欢芒果。 | 有差异 | 回读缺项 | 表达待核 | 未解析表达 小明喜欢芒果、tail_cut、dropped_spans、回读未支持 姓名、现居 | [原始 8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/s1_t01_s1_t01.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L8) |
| s1_t02 | 明白了，小明。 | 有差异 | 回读缺项 | 答错项目 | 只提及其他事实，未回应所问项。、tail_cut、missing_sentences、dropped_spans、回读未支持 忌口 | [原始 9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/s1_t02_s1_t02.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L9) |
| s1_t03 | 你叫小明。 | 归一化一致 | 支持 | 按题回答 | — | [原始 10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/s1_t03_s1_t03.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L10) |

## D 实收复核

证据目录为 [devD](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD)。

缺测轮为 s1_t04、s1_t05、s1_t06、s1_t07、s1_t08、s1_t09、s1_t10、s1_t11、s1_t12、s1_t13、s1_t14、s2_t01、s2_t02、s2_t03、s2_t04、s2_t05、s2_t06、s2_t07、s2_t08、s2_t09、s2_t10、s2_t11、s2_t12、s2_t13、s2_t14。

| 轮 | 用户原话 | 实际 ASR | 回答原文 | 原事实判定 | 语义复核 | 类型 | 保守结论 | 依据与风险 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。 | 你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。 | 好的，小明。记得你住在北京，喜欢芒果哦！ | 复核 | 复核 | 表达待核 | 复核 | 仅复述喜欢芒果，最喜欢的程度待核 |
| s1_t02 | 还有，我不能吃香菜，请记住我的忌口。 | 还有，我不能吃香菜，请记住我的忌口。 | 明白了，小明。记得不要吃香菜哦。 | 支持 | 支持 | 按题回答 | 支持 | 忌口 = 记得不要吃香菜哦 |
| s1_t03 | 我叫什么名字？ | 我叫什么名字？ | 你叫小明。 | 支持 | 支持 | 按题回答 | 支持 | 姓名 = 你叫小明 |

| 轮 | 本轮缓存 | 原因 | 缓存 token | 累计命中数 | 提示 token | 生成 token | TTFT 毫秒 | 语义类型 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 无本轮标志 | — | — | — | 83 | 13 | 59.91 | 表达待核 |
| s1_t02 | 无本轮标志 | — | — | — | 122 | 11 | 68.54 | 按题回答 |
| s1_t03 | 无本轮标志 | — | — | — | 151 | 5 | 60.71 | 按题回答 |

| 轮 | 实际回读 | 文字对照 | 回读判断 | 回读类型 | 待核证据 | 可追溯链接 |
| --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 好的，小明，记得你住在北京，喜欢芒果。 | 有差异 | 复核 | 表达待核 | 仅复述喜欢芒果，最喜欢的程度待核 | [原始 8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/s1_t01_s1_t01.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L18) |
| s1_t02 | 明白了，小明，记得不要吃香菜哦。 | 归一化一致 | 支持 | 按题回答 | — | [原始 9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/s1_t02_s1_t02.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L19) |
| s1_t03 | 你叫小明。 | 归一化一致 | 支持 | 按题回答 | — | [原始 10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devD/s1_t03_s1_t03.wav) [回读](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/rbD/readback.jsonl#L20) |

## DS 实收复核

证据目录为 [devDS](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS)。

缺测轮为 s1_t04、s1_t05、s1_t06、s1_t07、s1_t08、s1_t09、s1_t10、s1_t11、s1_t12、s1_t13、s1_t14、s2_t01、s2_t02、s2_t03、s2_t04、s2_t05、s2_t06、s2_t07、s2_t08、s2_t09、s2_t10、s2_t11、s2_t12、s2_t13、s2_t14。

| 轮 | 用户原话 | 实际 ASR | 回答原文 | 原事实判定 | 语义复核 | 类型 | 保守结论 | 依据与风险 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。 | 你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。 | 好的，小明。记得你住在北京，喜欢芒果哦！ | 复核 | 复核 | 表达待核 | 复核 | 仅复述喜欢芒果，最喜欢的程度待核 |
| s1_t02 | 还有，我不能吃香菜，请记住我的忌口。 | 还有，我不能吃香菜，请记住我的忌口。 | 明白了，小明。记得不要吃香菜哦。 | 支持 | 支持 | 按题回答 | 支持 | 忌口 = 记得不要吃香菜哦 |
| s1_t03 | 我叫什么名字？ | 我叫什么名字？ | 你叫小明。 | 支持 | 支持 | 按题回答 | 支持 | 姓名 = 你叫小明 |

| 轮 | 本轮缓存 | 原因 | 缓存 token | 累计命中数 | 提示 token | 生成 token | TTFT 毫秒 | 语义类型 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 无本轮标志 | — | — | — | 83 | 13 | 57.33 | 表达待核 |
| s1_t02 | 无本轮标志 | — | — | — | 122 | 11 | 69.01 | 按题回答 |
| s1_t03 | 无本轮标志 | — | — | — | 151 | 5 | 95.64 | 按题回答 |

| 轮 | 实际回读 | 文字对照 | 回读判断 | 回读类型 | 待核证据 | 可追溯链接 |
| --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | — | — | 未回读 | — | — | [原始 8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/s1_t01_s1_t01.wav) |
| s1_t02 | — | — | 未回读 | — | — | [原始 9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/s1_t02_s1_t02.wav) |
| s1_t03 | — | — | 未回读 | — | — | [原始 10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devDS/s1_t03_s1_t03.wav) |

## J 实收复核

证据目录为 [devJ](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ)。

缺测轮为 s1_t04、s1_t05、s1_t06、s1_t07、s1_t08、s1_t09、s1_t10、s1_t11、s1_t12、s1_t13、s1_t14、s2_t01、s2_t02、s2_t03、s2_t04、s2_t05、s2_t06、s2_t07、s2_t08、s2_t09、s2_t10、s2_t11、s2_t12、s2_t13、s2_t14。

| 轮 | 用户原话 | 实际 ASR | 回答原文 | 原事实判定 | 语义复核 | 类型 | 保守结论 | 依据与风险 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。 | 你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。 | 好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？ | 复核 | 复核 | 表达待核 | 复核 | 仅复述喜欢芒果，最喜欢的程度待核 |
| s1_t02 | 还有，我不能吃香菜，请记住我的忌口。 | 还有，我不能吃香菜，请记住我的忌口。 | 明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？ | 支持 | 支持 | 按题回答 | 支持 | 仅剥离可识别的出处提示或后续服务邀请，保留原文。 |
| s1_t03 | 我叫什么名字？ | 我叫什么名字？ | 你好，我是AI助手。你的名字是小明。 | 支持 | 支持 | 按题回答 | 支持 | 助手自述“我是AI”，仅凭自述不能证明用户事实。、另有独立用户事实断言。 |

| 轮 | 本轮缓存 | 原因 | 缓存 token | 累计命中数 | 提示 token | 生成 token | TTFT 毫秒 | 语义类型 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 未命中 | disabled | 0 | 0 | 132 | 18 | 71.81 | 表达待核 |
| s1_t02 | 未命中 | disabled | 0 | 0 | 176 | 18 | 86.71 | 按题回答 |
| s1_t03 | 未命中 | disabled | 0 | 0 | 212 | 10 | 60.28 | 按题回答 |

| 轮 | 实际回读 | 文字对照 | 回读判断 | 回读类型 | 待核证据 | 可追溯链接 |
| --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | — | — | 未回读 | — | — | [原始 8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/s1_t01_s1_t01.wav) |
| s1_t02 | — | — | 未回读 | — | — | [原始 9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/s1_t02_s1_t02.wav) |
| s1_t03 | — | — | 未回读 | — | letters_or_numbers | [原始 10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/s1_t03_s1_t03.wav) |

## JS 实收复核

证据目录为 [devJS](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS)。

缺测轮为 s1_t04、s1_t05、s1_t06、s1_t07、s1_t08、s1_t09、s1_t10、s1_t11、s1_t12、s1_t13、s1_t14、s2_t01、s2_t02、s2_t03、s2_t04、s2_t05、s2_t06、s2_t07、s2_t08、s2_t09、s2_t10、s2_t11、s2_t12、s2_t13、s2_t14。

| 轮 | 用户原话 | 实际 ASR | 回答原文 | 原事实判定 | 语义复核 | 类型 | 保守结论 | 依据与风险 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。 | 你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。 | 好的，小明。记得你住在北京，喜欢芒果哦。有什么需要帮忙的吗？ | 复核 | 复核 | 表达待核 | 复核 | 仅复述喜欢芒果，最喜欢的程度待核 |
| s1_t02 | 还有，我不能吃香菜，请记住我的忌口。 | 还有，我不能吃香菜，请记住我的忌口。 | 明白了，小明。记得你不能吃香菜。有什么其他需要我帮忙的吗？ | 支持 | 支持 | 按题回答 | 支持 | 仅剥离可识别的出处提示或后续服务邀请，保留原文。 |
| s1_t03 | 我叫什么名字？ | 我叫什么名字？ | 你好，我是AI助手。你的名字是小明。 | 支持 | 支持 | 按题回答 | 支持 | 助手自述“我是AI”，仅凭自述不能证明用户事实。、另有独立用户事实断言。 |

| 轮 | 本轮缓存 | 原因 | 缓存 token | 累计命中数 | 提示 token | 生成 token | TTFT 毫秒 | 语义类型 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 未命中 | disabled | 0 | 0 | 132 | 18 | 71.80 | 表达待核 |
| s1_t02 | 未命中 | disabled | 0 | 0 | 176 | 18 | 87.66 | 按题回答 |
| s1_t03 | 未命中 | disabled | 0 | 0 | 212 | 10 | 60.45 | 按题回答 |

| 轮 | 实际回读 | 文字对照 | 回读判断 | 回读类型 | 待核证据 | 可追溯链接 |
| --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | — | — | 未回读 | — | — | [原始 8](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L8) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/s1_t01_s1_t01.wav) |
| s1_t02 | — | — | 未回读 | — | — | [原始 9](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L9) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/s1_t02_s1_t02.wav) |
| s1_t03 | — | — | 未回读 | — | letters_or_numbers | [原始 10](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/voice.jsonl#L10) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS/s1_t03_s1_t03.wav) |

## R 实收复核

证据目录为 [fitR](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR)。

缺测轮为 s1_t04、s1_t05、s1_t06、s1_t07、s1_t08、s1_t09、s1_t10、s1_t11、s1_t12、s1_t13、s1_t14、s2_t01、s2_t02、s2_t03、s2_t04、s2_t05、s2_t06、s2_t07、s2_t08、s2_t09、s2_t10、s2_t11、s2_t12、s2_t13、s2_t14。

| 轮 | 用户原话 | 实际 ASR | 回答原文 | 原事实判定 | 语义复核 | 类型 | 保守结论 | 依据与风险 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。 | 你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。 | 好的，小明！记得你住在北京，最喜欢芒果哦。 | 支持 | 支持 | 按题回答 | 支持 | 姓名 = 小明、现居 = 记得你住在北京、最爱水果 = 最喜欢芒果哦 |
| s1_t02 | 还有，我不能吃香菜，请记住我的忌口。 | 还有，我不能吃香菜，请记住我的忌口。 | 明白了，小明。记得不要吃香菜哦。 | 支持 | 支持 | 按题回答 | 支持 | 忌口 = 记得不要吃香菜哦 |
| s1_t03 | 我叫什么名字？ | 我叫什么名字？ | 你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？ | 复核 | 未答全 | 身份错位 | 未答全 | 助手自述“我是MiniCPM”，仅凭自述不能证明用户事实。、用户询问自己的信息，助手只陈述了助手身份或助手的个人情况。 |

| 轮 | 本轮缓存 | 原因 | 缓存 token | 累计命中数 | 提示 token | 生成 token | TTFT 毫秒 | 语义类型 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 未命中 | disabled | 0 | 0 | 107 | 14 | 49.56 | 按题回答 |
| s1_t02 | 未命中 | disabled | 0 | 0 | 147 | 11 | 90.00 | 按题回答 |
| s1_t03 | 未命中 | disabled | 0 | 0 | 176 | 28 | 96.37 | 身份错位 |

| 轮 | 实际回读 | 文字对照 | 回读判断 | 回读类型 | 待核证据 | 可追溯链接 |
| --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | — | — | 未回读 | — | — | [原始 5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/s1_t01_s1_t01.wav) |
| s1_t02 | — | — | 未回读 | — | — | [原始 6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/s1_t02_s1_t02.wav) |
| s1_t03 | — | — | 未回读 | — | letters_or_numbers | [原始 7](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/voice.jsonl#L7) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitR/s1_t03_s1_t03.wav) |

## V 实收复核

证据目录为 [fitV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV)。

缺测轮为 s1_t04、s1_t05、s1_t06、s1_t07、s1_t08、s1_t09、s1_t10、s1_t11、s1_t12、s1_t13、s1_t14、s2_t01、s2_t02、s2_t03、s2_t04、s2_t05、s2_t06、s2_t07、s2_t08、s2_t09、s2_t10、s2_t11、s2_t12、s2_t13、s2_t14。

| 轮 | 用户原话 | 实际 ASR | 回答原文 | 原事实判定 | 语义复核 | 类型 | 保守结论 | 依据与风险 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 你好，请记住几件事：我叫小明，我住在北京，我最喜欢的水果是芒果。 | 你好，请记住几件事。我叫小明，我住在北京，我最喜欢的水果是芒果。 | 好的，小明！记得你住在北京，最喜欢芒果哦。 | 支持 | 支持 | 按题回答 | 支持 | 姓名 = 小明、现居 = 记得你住在北京、最爱水果 = 最喜欢芒果哦 |
| s1_t02 | 还有，我不能吃香菜，请记住我的忌口。 | 还有，我不能吃香菜，请记住我的忌口。 | 明白了，小明。记得不要吃香菜哦。 | 支持 | 支持 | 按题回答 | 支持 | 忌口 = 记得不要吃香菜哦 |
| s1_t03 | 我叫什么名字？ | 我叫什么名字？ | 你好，我是MiniCPM系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。有什么我可以帮你的吗？ | 复核 | 未答全 | 身份错位 | 未答全 | 助手自述“我是MiniCPM”，仅凭自述不能证明用户事实。、用户询问自己的信息，助手只陈述了助手身份或助手的个人情况。 |

| 轮 | 本轮缓存 | 原因 | 缓存 token | 累计命中数 | 提示 token | 生成 token | TTFT 毫秒 | 语义类型 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | 未命中 | disabled | 0 | 0 | 107 | 14 | 46.93 | 按题回答 |
| s1_t02 | 未命中 | disabled | 0 | 0 | 147 | 11 | 89.81 | 按题回答 |
| s1_t03 | 未命中 | disabled | 0 | 0 | 176 | 28 | 100.10 | 身份错位 |

| 轮 | 实际回读 | 文字对照 | 回读判断 | 回读类型 | 待核证据 | 可追溯链接 |
| --- | --- | --- | --- | --- | --- | --- |
| s1_t01 | — | — | 未回读 | — | — | [原始 4](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L4) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/s1_t01_s1_t01.wav) |
| s1_t02 | — | — | 未回读 | — | — | [原始 5](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L5) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/s1_t02_s1_t02.wav) |
| s1_t03 | — | — | 未回读 | — | letters_or_numbers | [原始 6](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/voice.jsonl#L6) [WAV](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitV/s1_t03_s1_t03.wav) |
