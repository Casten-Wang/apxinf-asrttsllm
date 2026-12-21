# C11 与 Phrase17 的首段回放

开发与适配存档共 106 条，可配对 80 条，按完整回复去重后 36 条。排除项仍在逐条表中。原始 C11 可用 3 条，C11 重放分句文本与实档完全一致 3 条。其余批次只借用增量及到达次序。

同一条增量分别送入原始 C11 和启用补丁的切分器。没有重新采样或推理。助手只对首段变化做文本判断，按完整回复与两边首段散列关联，未做人工听审。未变不代表正确。去重采用固定输入顺序中的第一条完整同文回复。

| 口径 | 总数 | 首段变动 | 多等增量 | 两侧总分句 | 两侧首段≤4字且有后文 | 两侧硬切且有后文 |
|---|---:|---:|---:|---:|---:|---:|
| 全部 | 80 | 32 | 9 | 300 → 305 | 22 → 27 | 46 → 46 |
| 同文去重 | 36 | 13 | 3 | 151 → 152 | 8 → 9 | 21 → 21 |
| 原始 C11 | 3 | 2 | 1 | 6 → 7 | 0 → 1 | 2 → 2 |

全部，有退步风险 12，修复断词 5，未变 48，补句末标点 4，有得有失 6，结构退步 2，结构改善 3。

同文去重，未变 23，修复断词 1，有退步风险 4，有得有失 3，结构改善 2，结构退步 1，补句末标点 2。

额外等待的 9 条原轨迹时间差中位 27.84 ms，最大 1057.78 ms。

表中“／”标出首段边界，后面只显示六字。增量、时差与分句数均为候选减 C11。流尾输出不掌握生成结束时刻，时间留空。原轨迹时间差取自客户端收到的增量，包含旧策略暂停模型、TTS 调度和传输，不得当作候选实际延迟或首响。

| 存档与行号 | C11 | Phrase17 | 增量 | 原轨迹差 ms | 分句差 | 文本复核 |
|---|---|---|---:|---:|---:|---|
| [fitZP04 #1 w00_weather](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L1) | 我无法获取／实时天气信息 | 我无法获取实时／天气信息，建 | +0 | +0.00 | +0 | 有退步风险 “实时”与其修饰的“天气”分离，原切点在动词后。 |
| [fitZP04 #2 w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L2) | 冬天适合吃橙／子、苹果和梨 | 冬天适合／吃橙子、苹果 | +1 | +802.58 | +1 | 修复断词 避免拆开“橙子”。首段缩至四字，另等一次增量并多一段。 |
| [fitZP04 #3 n02_short_command](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L3) | 我无法控制／家里的灯光。 | 我无法控制／家里的灯光。 | +0 | +0.00 | +0 | 未变  |
| [fitZP04 #4 s1_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L4) | 好的，／小明。记得你 | 好的，／小明。记得你 | +0 | +0.00 | +0 | 未变  |
| [fitZP04 #5 s1_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L5) | 明白了，／小明。记得你 | 明白了，／小明。记得你 | +0 | +0.00 | +0 | 未变  |
| [fitZP04 #6 s1_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L6) | 你好，／我是AI助手 | 你好，／我是AI助手 | +0 | +0.00 | +0 | 未变  |
| [fitZP04 #7 s1_t04](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L7) | 你住在北京。 | 你住在北京。 | +0 | +0.00 | +0 | 未变  |
| [fitZP04 #8 s1_t05](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L8) | 你最喜欢芒果 | 你最喜欢芒果。 | +1 | +806.51 | +0 | 补句末标点 正文一致，等到句号并取消续读标记。 |
| [fitZP04 #9 s1_t06](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitZP04/voice.jsonl#L9) | 你不能吃香菜 | 你不能吃香菜。 | +1 | +1057.78 | +0 | 补句末标点 正文一致，等到句号并取消续读标记。 |
| [devMK #1 w00_weather](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L1) | 我无法获取／实时天气信息 | 我无法获取实时／天气信息，建 | +0 | +0.00 | +0 | 有退步风险 “实时”与其修饰的“天气”分离，原切点在动词后。 |
| [devMK #2 w02_sky](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L2) | 天空是蓝色的／主要原因是大 | 天空是蓝色的／主要原因是大 | +0 | +0.00 | +0 | 未变  |
| [devMK #3 w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L3) | 冬天适合吃橙／子、苹果和梨 | 冬天适合／吃橙子、苹果 | +1 | +0.19 | +1 | 修复断词 避免拆开“橙子”。首段缩至四字，另等一次增量并多一段。 |
| [devMK #4 w04_story](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L4) | 小猫咪最喜欢／阳光下的午后 | 小猫咪最喜欢／阳光下的午后 | +0 | +0.00 | +0 | 未变  |
| [devMK #5 n02_short_command](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L5) | 我无法控制／家里的灯光。 | 我无法控制／家里的灯光。 | +0 | +0.00 | +0 | 未变  |
| [devMK #6 n04_q_pause350](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L6) | 听起来是个／不错的主意！ | 听起来是个不错／的主意！如果 | +0 | +0.00 | +0 | 有退步风险 避免停在量词后，但下一段以“的主意”开头，割裂定语。 |
| [devMK #7 n05_s_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L7) | 听起来是个好／习惯！保持健 | 听起来是个／好习惯！保持 | +0 | +0.00 | +0 | 有得有失 “好”与名词连读，但第一段停在量词“个”后。 |
| [devMK #8 s1_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L8) | 好的，／小明。记得你 | 好的，／小明。记得你 | +0 | +0.00 | +0 | 未变  |
| [devMK #9 s1_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L9) | 明白了，／小明。记得你 | 明白了，／小明。记得你 | +0 | +0.00 | +0 | 未变  |
| [devMK #10 s1_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L10) | 你好，／我是AI助手 | 你好，／我是AI助手 | +0 | +0.00 | +0 | 未变  |
| [devMK #11 s1_t04](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L11) | 你住在北京。 | 你住在北京。 | +0 | +0.00 | +0 | 未变  |
| [devMK #12 s1_t05](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L12) | 你最喜欢芒果 | 你最喜欢芒果。 | +1 | +27.84 | +0 | 补句末标点 正文一致，等到句号并取消续读标记。 |
| [devMK #13 s1_t06](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L13) | 你不能吃香菜 | 你不能吃香菜。 | +1 | +26.81 | +0 | 补句末标点 正文一致，等到句号并取消续读标记。 |
| [devMK #14 w_30s](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devMK/voice.jsonl#L14) | 小。〔流尾〕 | 小。〔流尾〕 | +0 | — | +0 | 未变  |
| [devZ23 #1 w06_long_input](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L1) | 在家制作健康／早餐很简单， | 在家制作健康／早餐很简单， | +0 | +0.00 | +0 | 未变  |
| [devZ23 #2 w04_story](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L2) | 小猫在阳光下／打盹。    | 小猫在阳光／下打盹。   | +0 | +0.00 | +0 | 结构退步 方位词“下”被移到下一段，拆开“在阳光下”。 |
| [devZ23 #3 n04_q_pause350](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L3) | 明天天气好／的话，去公园 | 明天天气好的话／，去公园散步 | +0 | +0.00 | +0 | 结构改善 完整保留条件部分，首段延至逗号前。 |
| [devZ23 #4 n05_s_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L4) | 听起来是个好／主意！记得多 | 听起来是个／好主意！记得 | +0 | +0.00 | +0 | 有得有失 “好”与名词连读，但第一段停在量词“个”后。 |
| [devZ23 #5 s1_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L5) | 好的，／小明！记得你 | 好的，／小明！记得你 | +0 | +0.00 | +0 | 未变  |
| [devZ23 #6 s1_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L6) | 明白了，／小明。记得不 | 明白了，／小明。记得不 | +0 | +0.00 | +0 | 未变  |
| [devZ23 #7 s1_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devZ23/voice.jsonl#L7) | 你好，／我是Mini | 你好，／我是Mini | +0 | +0.00 | +0 | 未变  |
| [devP #1 w00_weather](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L1) | 我无法获取／实时天气信息 | 我无法获取实时／天气信息，建 | +0 | +0.00 | +0 | 有退步风险 “实时”与其修饰的“天气”分离，原切点在动词后。 |
| [devP #2 w02_sky](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L2) | 天空是蓝色的／主要原因是阳 | 天空是蓝色的／主要原因是阳 | +0 | +0.00 | +0 | 未变  |
| [devP #3 w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L3) | 1. 苹果：／富含纤维，有 | 1. 苹果：／富含纤维，有 | +0 | +0.00 | +0 | 未变  |
| [devP #4 w04_story](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L4) | 小猫在阳光下／打盹。    | 小猫在阳光／下打盹。   | +0 | +0.00 | +0 | 结构退步 方位词“下”被移到下一段，拆开“在阳光下”。 |
| [devP #5 n02_short_command](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L5) | 我无法控制／家里的灯光。 | 我无法控制／家里的灯光。 | +0 | +0.00 | +0 | 未变  |
| [devP #6 n04_q_pause350](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L6) | 明天天气好／的话，去公园 | 明天天气好的话／，去公园散步 | +0 | +0.00 | +0 | 结构改善 完整保留条件部分，首段延至逗号前。 |
| [devP #7 n05_s_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L7) | 听起来是个好／主意！记得多 | 听起来是个／好主意！记得 | +0 | +0.00 | +0 | 有得有失 “好”与名词连读，但第一段停在量词“个”后。 |
| [devP #8 s1_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L8) | 好的，／小明！记得你 | 好的，／小明！记得你 | +0 | +0.00 | +0 | 未变  |
| [devP #9 s1_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L9) | 明白了，／小明。记得不 | 明白了，／小明。记得不 | +0 | +0.00 | +0 | 未变  |
| [devP #10 s1_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L10) | 你好，／我是Mini | 你好，／我是Mini | +0 | +0.00 | +0 | 未变  |
| [devP #11 s1_t04](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L11) | 我无法知道／你的城市信息 | 我无法知道／你的城市信息 | +0 | +0.00 | +0 | 未变  |
| [devP #12 s1_t05](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L12) | 根据之前的／对话，你提到 | 根据之前的对话／，你提到最喜 | +0 | +0.00 | +0 | 结构改善 首段不再停在“的”后，保留完整名词短语。 |
| [devP #13 s1_t06](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L13) | 我理解你不能／吃某些食物， | 我理解你不能／吃某些食物， | +0 | +0.00 | +0 | 未变  |
| [devP #14 p04_long_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L14) | 在家制作健康／早餐很简单， | 在家制作健康／早餐很简单， | +0 | +0.00 | +0 | 未变  |
| [devP #15 w_30s](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devP/voice.jsonl#L15) | 小〔流尾〕 | 小〔流尾〕 | +0 | — | +0 | 未变  |
| [devJS23 #1 w00_weather](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L1) | 我无法获取／实时天气信息 | 我无法获取实时／天气信息，建 | +0 | +0.00 | +0 | 有退步风险 “实时”与其修饰的“天气”分离，原切点在动词后。 |
| [devJS23 #2 w02_sky](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L2) | 天空是蓝色的／主要原因是大 | 天空是蓝色的／主要原因是大 | +0 | +0.00 | +0 | 未变  |
| [devJS23 #3 w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L3) | 冬天适合吃橙／子、苹果和梨 | 冬天适合／吃橙子、苹果 | +1 | +0.03 | +1 | 修复断词 避免拆开“橙子”。首段缩至四字，另等一次增量并多一段。 |
| [devJS23 #4 w04_story](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L4) | 小猫咪最喜欢／阳光下的午后 | 小猫咪最喜欢／阳光下的午后 | +0 | +0.00 | +0 | 未变  |
| [devJS23 #5 n02_short_command](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L5) | 我无法控制／家里的灯光。 | 我无法控制／家里的灯光。 | +0 | +0.00 | +0 | 未变  |
| [devJS23 #6 n04_q_pause350](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L6) | 听起来是个／不错的主意！ | 听起来是个不错／的主意！如果 | +0 | +0.00 | +0 | 有退步风险 避免停在量词后，但下一段以“的主意”开头，割裂定语。 |
| [devJS23 #7 n05_s_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L7) | 听起来是个好／习惯！保持健 | 听起来是个／好习惯！保持 | +0 | +0.00 | +0 | 有得有失 “好”与名词连读，但第一段停在量词“个”后。 |
| [devJS23 #8 s1_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L8) | 好的，／小明。记得你 | 好的，／小明。记得你 | +0 | +0.00 | +0 | 未变  |
| [devJS23 #9 s1_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L9) | 明白了，／小明。记得你 | 明白了，／小明。记得你 | +0 | +0.00 | +0 | 未变  |
| [devJS23 #10 s1_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L10) | 你好，／我是AI助手 | 你好，／我是AI助手 | +0 | +0.00 | +0 | 未变  |
| [devJS23 #11 b_dui](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L11) | — | — | — | — | — | 剔除，打断场景 |
| [devJS23 #12 b_en](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L12) | — | — | — | — | — | 剔除，打断场景 |
| [devJS23 #13 b_haode](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L13) | — | — | — | — | — | 剔除，打断场景 |
| [devJS23 #14 noise_babble_m18dbfs_3s](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L14) | — | — | — | — | — | 剔除，打断场景 |
| [devJS23 #15 noise_white_m12dbfs_3s](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L15) | — | — | — | — | — | 剔除，打断场景 |
| [devJS23 #16 p_cancel](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L16) | — | — | — | — | — | 剔除，打断场景 |
| [devJS23 #17 p_stop](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L17) | — | — | — | — | — | 剔除，打断场景 |
| [devJS23 #18 p_switch_weather](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L18) | — | — | — | — | — | 剔除，打断场景 |
| [devJS23 #19 p_wrong_wait](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L19) | — | — | — | — | — | 剔除，打断场景 |
| [devJS23 #20 echo](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJS23/voice.jsonl#L20) | — | — | — | — | — | 剔除，打断场景 |
| [devJ #1 w00_weather](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L1) | 我无法获取／实时天气信息 | 我无法获取实时／天气信息，建 | +0 | +0.00 | +0 | 有退步风险 “实时”与其修饰的“天气”分离，原切点在动词后。 |
| [devJ #2 w02_sky](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L2) | 天空是蓝色的／主要原因是大 | 天空是蓝色的／主要原因是大 | +0 | +0.00 | +0 | 未变  |
| [devJ #3 w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L3) | 冬天适合吃橙／子、苹果和梨 | 冬天适合／吃橙子、苹果 | +1 | +0.03 | +1 | 修复断词 避免拆开“橙子”。首段缩至四字，另等一次增量并多一段。 |
| [devJ #4 w04_story](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L4) | 小猫咪最喜欢／阳光下的午后 | 小猫咪最喜欢／阳光下的午后 | +0 | +0.00 | +0 | 未变  |
| [devJ #5 n02_short_command](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L5) | 我无法控制／家里的灯光。 | 我无法控制／家里的灯光。 | +0 | +0.00 | +0 | 未变  |
| [devJ #6 n04_q_pause350](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L6) | 听起来是个／不错的主意！ | 听起来是个不错／的主意！如果 | +0 | +0.00 | +0 | 有退步风险 避免停在量词后，但下一段以“的主意”开头，割裂定语。 |
| [devJ #7 n05_s_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L7) | 听起来是个好／习惯！保持健 | 听起来是个／好习惯！保持 | +0 | +0.00 | +0 | 有得有失 “好”与名词连读，但第一段停在量词“个”后。 |
| [devJ #8 s1_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L8) | 好的，／小明。记得你 | 好的，／小明。记得你 | +0 | +0.00 | +0 | 未变  |
| [devJ #9 s1_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L9) | 明白了，／小明。记得你 | 明白了，／小明。记得你 | +0 | +0.00 | +0 | 未变  |
| [devJ #10 s1_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L10) | 你好，／我是AI助手 | 你好，／我是AI助手 | +0 | +0.00 | +0 | 未变  |
| [devJ #11 b_dui](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L11) | — | — | — | — | — | 剔除，打断场景 |
| [devJ #12 b_en](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L12) | — | — | — | — | — | 剔除，打断场景 |
| [devJ #13 b_haode](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L13) | — | — | — | — | — | 剔除，打断场景 |
| [devJ #14 noise_babble_m18dbfs_3s](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L14) | — | — | — | — | — | 剔除，打断场景 |
| [devJ #15 noise_white_m12dbfs_3s](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L15) | — | — | — | — | — | 剔除，打断场景 |
| [devJ #16 p_cancel](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L16) | — | — | — | — | — | 剔除，打断场景 |
| [devJ #17 p_stop](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L17) | — | — | — | — | — | 剔除，打断场景 |
| [devJ #18 p_switch_weather](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L18) | — | — | — | — | — | 剔除，打断场景 |
| [devJ #19 p_wrong_wait](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L19) | — | — | — | — | — | 剔除，打断场景 |
| [devJ #20 echo](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L20) | — | — | — | — | — | 剔除，打断场景 |
| [devJ #21 w_30s](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devJ/voice.jsonl#L21) | 小。〔流尾〕 | 小。〔流尾〕 | +0 | — | +0 | 未变  |
| [devB #1 w00_weather](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L1) | 我无法获取／实时天气信息 | 我无法获取实时／天气信息，建 | +0 | +0.00 | +0 | 有退步风险 “实时”与其修饰的“天气”分离，原切点在动词后。 |
| [devB #2 w02_sky](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L2) | 天空是蓝色的／主要原因是因 | 天空是蓝色的／主要原因是因 | +0 | +0.00 | +0 | 未变  |
| [devB #3 w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L3) | — | — | — | — | — | 剔除，替换字符 |
| [devB #4 w04_story](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L4) | 小猫咪最喜欢／阳光下的午后 | 小猫咪最喜欢／阳光下的午后 | +0 | +0.00 | +0 | 未变  |
| [devB #5 n02_short_command](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L5) | 好的，／客厅的灯已经 | 好的，／客厅的灯已经 | +0 | +0.00 | +0 | 未变  |
| [devB #6 n04_q_pause350](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L6) | 听起来是个／不错的主意！ | 听起来是个不错／的主意！如果 | +0 | +0.00 | +0 | 有退步风险 避免停在量词后，但下一段以“的主意”开头，割裂定语。 |
| [devB #7 n05_s_pause600](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L7) | 听起来是个好／习惯！保持健 | 听起来是个／好习惯！保持 | +0 | +0.00 | +0 | 有得有失 “好”与名词连读，但第一段停在量词“个”后。 |
| [devB #8 s1_t01](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L8) | 好的，／小明。记得你 | 好的，／小明。记得你 | +0 | +0.00 | +0 | 未变  |
| [devB #9 s1_t02](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L9) | 明白了，／小明。记得不 | 明白了，／小明。记得不 | +0 | +0.00 | +0 | 未变  |
| [devB #10 s1_t03](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L10) | 你叫小明。 | 你叫小明。 | +0 | +0.00 | +0 | 未变  |
| [devB #11 b_en](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L11) | — | — | — | — | — | 剔除，打断场景 |
| [devB #12 p_stop](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L12) | — | — | — | — | — | 剔除，打断场景 |
| [devB #13 echo](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/devB/voice.jsonl#L13) | — | — | — | — | — | 剔除，打断场景 |
| [fitB03 #1 w00_weather](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/voice.jsonl#L1) | 我无法获取／实时天气信息 | 我无法获取实时／天气信息，建 | +0 | +0.00 | +0 | 有退步风险 “实时”与其修饰的“天气”分离，原切点在动词后。 |
| [fitB03 #2 w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/voice.jsonl#L2) | — | — | — | — | — | 剔除，替换字符 |
| [fitB03 #3 n02_short_command](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitB03/voice.jsonl#L3) | 好的，／客厅的灯已经 | 好的，／客厅的灯已经 | +0 | +0.00 | +0 | 未变  |
| [fitC11v13 #1 w00_weather](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitC11v13/voice.jsonl#L1) | 我无法获取／实时天气信息 | 我无法获取实时／天气信息，建 | +0 | +0.00 | +0 | 有退步风险 “实时”与其修饰的“天气”分离，原切点在动词后。 |
| [fitC11v13 #2 w03_fruits](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitC11v13/voice.jsonl#L2) | 冬天适合吃橙／子、苹果和梨 | 冬天适合／吃橙子、苹果 | +1 | +786.56 | +1 | 修复断词 避免拆开“橙子”。首段缩至四字，另等一次增量并多一段。 |
| [fitC11v13 #3 n02_short_command](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitC11v13/voice.jsonl#L3) | — | — | — | — | — | 剔除，本地直接入队 |
| [fitC11v13 #4 w_30s](file:///Users/wwxq/Documents/ApxInf_December/devlocal/nx-eval/runs/fitC11v13/voice.jsonl#L4) | 小〔流尾〕 | 小〔流尾〕 | +0 | — | +0 | 未变  |
