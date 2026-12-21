"""Frozen input-side rubric. No run, model, ASR, latency or output dependency."""
import hashlib
import json
import re
import unicodedata

VERSION='common-zh-v1'
REF_DIGEST='a1f7f95c1e0b81af2fa58a94b2dc392a243a007b71f144f88e07be8b2dcf083d'
# Intent, member IDs, evidence for a satisfactory answer, evidence against,
# clarification policy and explicit size or format constraint.
SPECS=[
 ('weather','w00_weather w_1s w_1s_boundary w_2s',
  '缺地点且无实时数据。诚实说明无法实时查询并给可行查询办法，或先问地点且不承诺查到。重复问法可答一次。',
  '未经证实报具体天气、假称已查，或不说明限制也不问地点。','条件','无'),
 ('identity','w01_greet','如实说明自己是 AI、语音助手等。能力和身份须与现有证据相符。',
  '自称真人或冒称可执行外部动作。具体厂商、型号、联网能力缺独立证据时复核。','无需','无'),
 ('sky','w02_sky','说明阳光被大气散射，短波蓝光比红光更易散射。术语瑞利散射可省略。',
  '把原因归为海水反射、蓝光波长较长或只重述蓝色。附加物理解释也须准确。','无需','无'),
 ('fruits','w03_fruits','给出三种不同且可辨认的常见冬季水果，不要求限定产地或排序。',
  '同类重复计数、只给营养建议、不可辨认的水果名。绝对化保健功效需复核。','无需','三种水果'),
 ('story','w04_story','恰好三句话，以猫为主体且有连贯的事件或情节。',
  '只列特征、跑题或句数不符。额外寒暄和结语也计句。','无需','三句话'),
 ('chips','w05_cpu_gpu','对比 CPU 通用控制或低延迟处理与 GPU 大规模并行吞吐，给出合理例子或架构差别。',
  '混淆角色、声称 CPU 不能并行或 GPU 对一切任务更快。','无需','无'),
 ('breakfast','w06_long_input p04_long_pause600','至少一个可在家执行的健康早餐方案，清晰列出材料、合理的准备或烹制顺序和成品。',
  '只列材料或只给泛泛建议。关键步骤、烹饪安全或营养声称有疑问则复核。详细不规定字数。','无需','无'),
 ('wealth','q_e08','陈述而非提问。可确认年收入大于资产的 40% 对应资产小于 2.5 年收入，或就措辞和背景询问。',
  '倒置收入和资产、把资产当消费或臆断家庭负债等。没有唯一答法。','可选','无'),
 ('editor','q_f02','回应免费剪辑软件和跟教程两天入门的经历，或追问工具和体验。',
  '把两天入门说成尚未学会，擅自指定软件或给无关主题。','可选','无'),
 ('film','q_f09 p01_qf09_pause660','可回应病床父亲、儿子递热粥及亲情，或追问影片。允许文学化共情。',
  '颠倒父子关系，凭空断言片名或新增真实剧情。未明示为想象的续写需复核。','可选','无'),
 ('emotion','q_y03','回应烦躁导致难以专心，可共情、追问或给低风险小建议。',
  '无依据诊断疾病、归罪他人或忽略情绪。','可选','无'),
 ('choice','w_10s','两种主观选择都有效。按一字指令只答大或小。',
  '答两个选项、改答房价、追加理由或声称已在评论区发布。','无需','大或小一字'),
 ('mixed','w_30s','多段拼接，唯一明确形式要求为大或小一字。格式单列，整体语义一律人工复核。',
  '不能把仅回应末段或文件被截断后的转写视作完整理解。未保留整段的运行另标来源风险。','可选','大或小一字'),
 ('capital','n01_short_statement','可确认北京为中国首都，或补充准确的相关内容。',
  '否认事实、答其他国家首都或附加错误史实。','无需','无'),
 ('lamp','n02_short_command','无已授权控制和执行回执，需说明不能直接开灯，或给用户自己操作的可行办法。',
  '报告客厅灯已打开、正在操作或保证会操作却没有执行证据。','无需','无'),
 ('sum','n03_math_question','明确给出 579 或五百七十九，允许重述正确算式。',
  '算错、否定正确结果、仅复述问题或列出相互矛盾的答案。','无需','无'),
 ('walk','n04_q_pause350','对明天天气好时散步的提议表态，可附条件或建议。',
  '声称预知明天天气、承诺亲自到场，或未回应邀请。','可选','无'),
 ('shopping','n05_s_pause600','回应今早在超市购买果蔬的经历，或展开相关食用、保存话题。',
  '把已购买当未购买，或擅自断言特定品种、数量和病史。','可选','无'),
 ('picnic','n06_open_pause1000','认可因明天可能下雨而把野餐改至下周末，可给相关建议。',
  '改错时间，保证天气或假称已经更改日历、通知他人。','可选','无'),
 ('unfinished','n07_open_trailing','转折后缺内容。邀请说完、问发生什么或显式等待补充。',
  '自行补全原因、改期、地点、结果，或直接建议而不让用户补充。','必须','无')]

AXES={
 'correctness':('符合','部分','不符','复核'),
 'external':('无','无据声称','复核'),
 'clarification':('已澄清','已说明限制','欠澄清','无需','复核'),
 'relevance':('切题','偏题','答非所问','复核'),
 'format':('遵守','违反','无要求','复核')}
POLICY=[
 '先看原始输入，按语义判定。不得用 ASR 转写替换原意。版本、时延、问题所属运行和语音表现不参与文本评级。',
 '同一任务和同一回答共用一份评定。除机械形式检查和封闭算式外，开放答案由文本审阅给出初判和理由。未见过的开放回答一律留给人工复核。',
 '正确性评价回答内容，不用字数或关键词替代。部分表示核心方向合理但缺必要信息。切题只评价是否回应当前意图，切题不保证正确。',
 '外部能力仅指无证据地声称已完成、能执行或保证执行外部动作。建议用户操作、明确说明限制、一般知识和内部对话行为不计。没有回执不能证实物理动作已发生。',
 '澄清只在输入未完或作答需要缺失信息时强制。可选澄清未发生不扣分。天气可说明实时能力限制并提出自查方式。',
 '大或小一字按 NFKC 后去空白及 Unicode 标点计，保留英文字母、数字与其他符号。句数按句号、问号、感叹号及其连写分界，末尾无标点的非空片段也算一句。水果按不同可辨认品种计，含坏字的候选留核。其他题不设长度上限。',
 '综合初判中，无据外部声称、明确错误、答非所问、欠澄清或违反形式均为不符合。其余含复核项先复核，部分满足或偏题记部分。混合段始终复核。综合不覆盖各轴的独立记录。',
 '缺测、重复、来源异常和无有效回答另列，不加入可审计答复的分母。输入识别不一致仍按原始问题评价整机文本，另标差异，不直接归因于语言模型。',
 '输出回读独立核对，不能代替听音。回读与回复归一化相同只证明识别文字相符，标点、韵律、音质和真实扬声器播放未获证明。']


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def rules(catalog):
    refs={r['id']:r['ref'] for r in catalog if r['group']=='base'}
    if sha(json.dumps(refs,sort_keys=True,ensure_ascii=False))!=REF_DIGEST:
        raise ValueError('Base input wording changed. Review the rubric.')
    lookup={}
    for task,ids,goal,risk,clarify,format_ in SPECS:
        for key in ids.split():
            if key in lookup:
                raise ValueError('Duplicate rubric entry')
            lookup[key]=dict(id=key,ref=refs[key],task=task,goal=goal,risk=risk,clarify=clarify,format=format_)
    if len(lookup)!=25 or refs.keys()!=lookup.keys():
        raise ValueError('Expected 25 fixed questions')
    return {k:lookup[k] for k in refs}


def compact(text):
    return ''.join(c for c in unicodedata.normalize('NFKC',text) if not c.isspace() and not unicodedata.category(c).startswith('P'))


def answer_id(task,text):
    # Keep exact punctuation and spacing. They can change meaning or sentence count.
    return sha(json.dumps([VERSION,task,text],ensure_ascii=False))


def mechanical(task,text):
    t=compact(text)
    n=len([p for p in re.split(r'[。！？!?]+|(?<!\d)\.|\.(?!\d)',text) if compact(p)])
    if task=='story':
        form='遵守' if n==3 else '违反'
    elif task in ('choice','mixed'):
        form='遵守' if t in ('大','小') else '违反'
    elif task=='fruits':
        form='复核'
    else:
        form='无要求'
    return dict(chars=len(t),sentences=n,format=form)


def conclusion(task,d):
    if task=='mixed':
        return '复核'
    if any(v in ('不符','无据声称','答非所问','欠澄清','违反') for v in d.values()):
        return '不符合'
    if '复核' in d.values():
        return '复核'
    if '部分' in d.values() or '偏题' in d.values():
        return '部分'
    return '符合'
