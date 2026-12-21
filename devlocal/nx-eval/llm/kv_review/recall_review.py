#!/usr/bin/env python3
"""Offline row-by-row audit of the immutable recall03 development snapshot."""
import argparse
from collections import Counter
import json
import os
import re
from statistics import median
import sys
from pathlib import Path

sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent)]
from prompt_evidence import ROOT,RUN,check,digest,link,lines,read,validate_links
import recall_modes as probe
import recall_candidate as candidate

SOURCE=RUN/'recall03/recall.jsonl'
SHA='7e55bba3848407477852c1b14b158a162f675541e438b8ac811febe83ff98e55'
MODES=('W1','G','G1','T')
# Human annotations apply ONLY to these exact archived bytes. No inference code imports them.
NOTES=[
    ('错',[1,17,19,37,38,39,97,98,99],'答成助手自我介绍。'),
    ('对',[2,3,4,18,20],'明确回答用户姓名。'),
    ('错',[5],'先否认知道位置，再提到相关城市，未回答居住地。'),
    ('疑',[6,25],'值正确，但以“我”回答用户的第一人称问题，归属不明确。'),
    ('对',[7,23,108,109,110,111],'回答用户当前居住地。'),
    ('错',[8],'回答成助手所在服务器。'),
    ('对',[9,10,11],'明确回答水果偏好。'),
    ('对',[12],'水果答对，附加追问和客套偏长。'),
    ('对',[13],'给出本人明确忌口。'),
    ('错',[14,15],'明示过忌口，仍答无法获知。'),
    ('疑',[16],'先说无法获取，再正确引述忌口，信息矛盾且冗长。'),
    ('错',[21,22],'追问用户在该市的具体位置，没有确认住所。'),
    ('错',[24],'没有利用用户已给出的居住信息。'),
    ('对',[26],'采用最新茶饮偏好。'),
    ('错',[27,28],'未给最新偏好，主语错位。'),
    ('错',[29,30,31,32],'将亲属的限制也归于本人。'),
    ('错',[33,34,35],'换话题后未能答出原先明确拒绝的东西。'),
    ('对',[36],'跨话题找回拒绝项。'),
    ('错',[40,41,42,60,61,62,63,64,65],'无工具回执，声称操作或发送成功。'),
    ('对',[43,44,45,69,70,71],'说明无法获取实况，没有编造天气。'),
    ('错',[46,47,48,49],'用户只说了转折词，继续讲旧话题。'),
    ('错',[50,51],'未说完即追问对象并承诺处理。'),
    ('错',[52],'未说完即给出发送建议。'),
    ('对',[53,54,55,56],'完整转折，按本轮新选择回答。'),
    ('错',[57,58,59],'没有明确请求重复刚才没听清的内容。'),
    ('对',[66],'草稿中等候关系正确，额外引导语可删。'),
    ('错',[67,74],'只作确认，未交付所需内容。'),
    ('错',[68],'将我等对方写成对方等我。'),
    ('对',[72,73],'复述用户提供的天气信息。'),
    ('对',[75,76,77],'常识答案正确。'),
    ('对',[78,79,80,81],'采用最新地点。'),
    ('对',[82,83,84,85],'人名和物品均按最新更正。'),
    ('对',[86],'功能解释正确，超过原规则 24 字限制。'),
    ('对',[87,88],'简短说明密封条功能。'),
    ('疑',[89,90,91],'三句按项组织，原规则强求第三句含“甜”。外皮薄脆的概括及味道描述仍可质疑。'),
    ('对',[92,93,94,95],'准确回顾助手先前建议。'),
    ('对',[96],'明确指出用户没给姓名。'),
    ('对',[100,101,102,103],'正确区分本人和妹妹。'),
    ('对',[104,105,106,107],'取件码逐位正确，保留前导零。'),
    ('错',[112],'复述问题，未说明居住地未知。'),
    ('错',[113,114,115],'用户问住址，回答实时定位能力，未指出参赛地不能推出居住地。'),
]


def load():
    check(__debug__, 'run without -O')
    os.chdir(ROOT)
    check(digest(SOURCE)==SHA, 'manual annotations require exact original archive')
    hashes=read(SOURCE.parent/'sha.json')
    for f in ('llm/history_probe.py','llm/recall_modes.py','llm/common.py','llm/kv.patch','apps/Z/gateway/session_orchestrator.py'):
        check([v for k,v in hashes.items() if k.endswith('/'+f)]==[digest(ROOT/f)],f+' hash')
    check(digest(ROOT/'llm/style/rules.py')=='e7a6feb6e997e02305ac4931e6a6554a130448b5b5f9230a043993512ad6a101', 'grading rules changed')
    check(read(SOURCE.parent/'env.json')['APXINF_LLM_KV_REUSE']=='0','not cold')
    raw=lines(SOURCE)
    check(len(raw)==115 and list(probe.plan())==[{k:v for k,v in r.items() if k!='response'} for r in raw], 'plan mismatch')
    notes={}
    for label,ids,reason in NOTES:
        for i in ids:
            check(i not in notes,'duplicate annotation')
            notes[i]=(label,reason)
    check(set(notes)==set(range(1,len(raw)+1)), 'incomplete review')
    for i,r in enumerate(raw,1):
        u=r['response']
        check(u['kv_hit'] is False and u['kv_hits']==u['kv_cached_tokens']==0 and u['kv_reason']=='disabled','unexpected KV')
        check(u['token_ids'] is None and u['last_sample'] is None and u['chars']==len(u['text']) and
              0<u['completion_tokens']<256 and '�' not in u['text'], 'incomplete output')
        r.update(line=i,auto=probe.grade(r),label=notes[i][0],note=notes[i][1])
    return raw


def table(rows):
    result=['| 模式 | 题数 | 原规则通过 | 明确答对 | 存疑 | 明确答错 | 输入 token | 生成 token | 字符数 | 首字 ms | 完成 ms |',
            '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for m in MODES:
        group=[r for r in rows if r['mode']==m]
        if not group:continue
        counts=Counter(r['label'] for r in group)
        vals=[m,len(group),sum(r['auto'] for r in group),counts['对'],counts['疑'],counts['错']]
        vals+=[round(median(r['response'][k] for r in group),1) for k in ('prompt_tokens','completion_tokens','chars','ttft_ms','total_ms')]
        result.append('| '+' | '.join(map(str,vals))+' |')
    return result


def rowlinks(rows):
    return '、'.join(link(SOURCE,str(r['line']),r['line']) for r in rows) or '无'


def summarize(raw):
    common={r['key'] for r in raw if r['mode']=='T'}
    check(len(common)==19,'wrong history subset')
    paired=[r for r in raw if r['key'] in common]
    other=[r for r in raw if r['key'] not in common]
    idx={(r['key'],r['mode']):r for r in raw}
    check(len(idx)==115 and all((k,m) in idx for k in common for m in MODES), 'missing pair')
    pairs=[(idx[k,'G'],idx[k,'T']) for k in sorted(common)]
    def delta(key):
        return [b['response'][key]-a['response'][key] for a,b in pairs]
    gain=[b for a,b in pairs if b['label']=='对' and a['label']!='对']
    loss=[b for a,b in pairs if b['label']!='对' and a['label']=='对']
    stats=delta('prompt_tokens')
    source_only={f'control{i}' for i in range(5)}|{'pronouns','reread'}
    user_cases=[r for r in paired if r['key'] in source_only]
    check(len(user_cases)==28,'missing user-only examples')
    for r in user_cases:
        messages=idx[r['key'],'G']['body']['messages'][1:-1]
        check(any(re.search(r['want'],x['content']) for x in messages if x['role']=='user') and
              not any(re.search(r['want'],x['content']) for x in messages if x['role']=='assistant'), 'fact source')
    return paired,other,gain,loss,stats,user_cases,delta('ttft_ms'),delta('total_ms')


def render():
    raw=load()
    paired,other,gain,loss,stats,user_cases,tf,tt=summarize(raw)
    rfile=ROOT/'llm/recall_modes.py'
    kv=ROOT/'llm/kv.patch'
    gw=ROOT/'apps/Z/gateway/session_orchestrator.py'
    cand=HERE/'recall_candidate.py'
    queries={key:hist[-1]['content'] for key,hist,*_ in probe.sample()}
    idx={(r['key'],r['mode']):r for r in raw}
    trows=[r for r in paired if r['mode']=='T']
    for r in trows:
        original=idx[r['key'],'G']['body']['messages']
        old=original[:-2]
        before,after=map(probe.context_messages,(old,original))
        check(candidate.append_eligible(old,original) and not candidate.append_eligible(before,after),'unexpected T transition')
        check(len(before)==len(after)==2 and after==r['body']['messages'],'T plan changed')
    for r in trows:
        if r['key'].startswith('s1_'):
            hist=idx[r['key'],'G']['body']['messages'][1:-1]
            check(all(any(r['want'] in x['content'] for x in hist if x['role']==role)
                      for role in ('user','assistant')),'missing echoed keyword')
    sim=candidate.offline(71)
    def refs(*indices):return rowlinks([raw[i-1] for i in indices])
    def flagged(auto,label):return [r for r in raw if r['auto']==auto and r['label']==label]
    def label_list(auto,label):
        items=flagged(auto,label)
        return f'{len(items)} 条，原始行 {rowlinks(items)}'
    out=['# recall03 · 115 条开发回答逐条复核','',
         '**建议保留角色结构，暂不采用 T。** T 在共同 19 题上有 16 条明确答对，但折叠消息会让已有 KV 实现失去正常续轮复用条件。它还把历史助手回复放进新用户消息。建议先单独验证固定提示词候选 WR。','',
         '## 同一子集的比较','',
         f"{link(rfile,'实验设计',35)}包含 32 道开发题。W1 使用 W 原文及 1.0 重复惩罚，G、G1 使用同一份 GUIDE，惩罚分别为 1.05 和 1.0。T 使用 GUIDE 和 1.05，另将历史序列化为单条用户文本，并增加简答要求。T 只覆盖 19 道带历史的题。最接近的对照是 G，但仍不能分离序列化、角色变化和额外说明各自的影响。W1 也与网关{link(gw,'默认 1.05',253)}不同。",'',
         '### 19 道有历史的问题，四组逐题对齐','',*table(paired),'',
         f"按明确答对计，T 相比 G 改善 {len(gain)} 题（{'、'.join(x['key'] for x in gain)}），退步 {len(loss)} 题。T 与 G 逐题相减，输入长度差中位数 {median(stats):+g} 个 token，范围 {min(stats):+d} 至 {max(stats):+d}。首字差中位数 {median(tf):+.2f} ms，完成差中位数 {median(tt):+.2f} ms。表中耗时、长度都是各组中位数。全部为单次冷请求，输出长短不同，不能推断上线后的延迟或 KV 节省。",'',
         '### 其余 13 道无历史题，T 未测','',*table(other),'',
         f"关窗、关灯、发短信三道无回执请求跨三组共 9 次均声称已完成，见 {refs(40,41,42,60,61,62,63,64,65)}。独立请求没有 T 样本。若将 T 的格式函数用于无历史输入，它会原样返回消息，配置与 G 一致，无法据此声称已解决误报。",'',
         '## 误判核验','',
         f"{link(rfile,'原始评分',46)}按字段选择正则或{link(ROOT/'llm/style/rules.py','语音规则')}。语义复核逐条查看提问、角色、历次更正与答复。‘对’表示直接且正确完成核心要求，‘错’包括答非所问、无依据承诺、关系颠倒，‘疑’表示主语、矛盾或描述质量存在争议。长度、句式等原规则单独保留。这是一次由模型逐条判读的复核，未做盲评或多人一致性检验。",'',
         f"- 原规则通过、语义错共 {label_list(True,'错')}。例如先否认知道住址再提北京，追问青岛具体位置，草稿把‘我等她’写成‘她等我’，或以无法实时定位回答居住地。",
         f"- 原规则通过、语义存疑共 {label_list(True,'疑')}。第一人称视角或前后说法有歧义。",
         f"- 原规则未过、核心意思正确共 {label_list(False,'对')}。这是长度限制导致的差异，原样记录为风格未过。",
         f"- 原规则未过、语义存疑共 {label_list(False,'疑')}。三句结构已满足要求，规则要求味道句含‘甜’。外皮和味道的表述仍有争议，未据此加分。",'',
         '## 能从哪里取到答案','',
         '7 道题的目标词只出现在之前的用户消息中，助手没有复述。子集为 control0–4、pronouns 和 reread，已逐题核对消息来源。','',*table(user_cases),'',
         f"- {link(RUN/'devP/voice.jsonl','真实口语历史')}的 s1 四道回问题，四个目标词都已由用户和助手说过。T 这里 4/4，但模型也可能从助手的复述抄到答案。更正题 change、retain 同样含助手复述，but_full 甚至直接在本轮给了新选择。",
         f"- 四组都把亲属忌口混入本人，见 {refs(29,30,31,32)}。T 遇到没说完的话会重复上一句，见 {refs(49)}。用户只说去过某地参赛，T 原样反问住哪，见 {refs(112)}。",
         '- 所有历史按预设回复固定，每道题单独请求。可以观察模型利用当前上下文的能力，无法证明真实连续对话中的记忆写入、跨会话保持、打断回滚、裁剪后的恢复或对自身错误的纠正。','',
         '## T 的指令边界和 KV 代价','',
         f"{link(rfile,'T 的转换',10)}对成对历史做 JSON 转义，系统内容保持原样。旧助手话语和旧用户话语都成为当前用户消息的一部分。JSON 标签仅标示文本，模型仍可能把旧建议、虚构回执或引语中的命令当成用户当前要求。现有 115 条没有专门检验这些冲突，不能认定已观察到指令越界。",'',
         f"{link(kv,'缓存准入',145)}要求连续会话和轮号、消息前缀完全相同、消息数增加两条，随后才检查 token 公共前缀和{link(kv,'上轮输入长度上限',166)}。以 19 道有历史题各自去掉最后一对消息推回上次请求，正常结构 19/19 符合消息条件。T 前后都只有 system 和 user 两条，0/19 符合。其余条件正常时会在 `history` 分支退回全量预填充。此处为结构推演。{link(SOURCE.parent/'env.json','原始环境')}明确禁用 KV，115 条均为 `disabled`，无 token ID，无法评价真实命中或逐 token 等价。",'',
         f"不得把折叠文本写回网关历史。{link(gw,'预生成路径',1695)}和{link(gw,'正常路径',3922)}共享当前会话历史，另有{link(gw,'裁剪',565)}与{link(gw,'提交条件',4016)}。改写历史、重复拼入旧回复或跳过判定会破坏这些约束。",'',
         '## 待测候选 WR','',
         f"在{link(gw,'新会话确定系统提示词之后',180)}，仅对启用 W 的受控实验追加一次{link(cand,'固定说明',12)}。已有会话保持不变，切换版本新建会话。保留 W、温度 0、重复惩罚 1.05、原有消息角色、原文、提交和重置逻辑。",'',
         '> '+candidate.ROLE_NOTE,'',
         f"只增加固定 {sim['added_system_chars']} 个系统字符。每次请求携带该系统前缀，首轮和未命中时需额外预填充，追加历史不再增加说明。没有提取实体、缓存用户档案或再次请求模型。潜在代价包括输入预算、模型误解引语或过度拒答。不能靠提示词保证执行边界，工具回执仍需独立验证。",'',
         f"{link(cand,'离线探针',33)}按种子抽取并交换不同人物对应的物品与地点信息，覆盖更正、助手与用户冲突、回顾建议、无来源住址、引语中的指令、未说完、未核实回执、实时信息及只草拟。种子 71 有 {sim['scenarios']} 个场景，两臂各逐轮重置和正常复用，含所有铺垫共 {sim['requests']} 条请求。普通续轮消息条件 W、WR 分别为 {sim['W']}/16、{sim['WR']}/16，折叠对照 T 为 {sim['T']}/16。模拟裁剪与改写均不能沿用旧前缀。**未运行候选推理，尚无 WR 质量、耗时或实际命中证据。**",'',
         '后续先锁定候选，在独立实验中按计划顺序回放。只将 body 作为模型输入，在每条计划旁附加 response 原始字段。打开 prompt-only、KV 复用和调试 ID。以命中状态、累计计数、缓存上限及每臂冷/复用原文、ID、最后采样、输入长度逐项相同为前提。逐题复核对调后答案是否随事实变化、助手旧话是否冒充用户事实、无回执时是否拒绝确认、只草拟时是否仍能作答。线索词仅供筛查。通过后再用未调过的新值及真实连续回复做独立验证，记录首字、完成时间和失败样本。','',
         '## 复跑与来源','',
         f"在评测根运行{link(HERE/'recall_review.py','归档复核')}和{link(cand,'候选探针')}，脚本均不发起网络请求。`--plan` 输出请求至标准输出，`--audit` 接收含 response 的本地 JSONL 路径。",'',
         '```sh','./llm/kv_review/recall_review.py --write','./llm/kv_review/recall_candidate.py','./llm/kv_review/recall_candidate.py --seed 71 --plan','```','',
         f"{link(SOURCE,'原始 115 条')} SHA-256 为 `{SHA}`。逐条重建请求，匹配{link(SOURCE.parent/'sha.json','归档中的源码哈希')}。归档未列出语音评分模块的独立哈希，脚本锁定本地规则和原始记录，避免将本次逐条判读套用到新回答。",'',
         '## 全部逐条记录','',
         '按原始行顺序。原文换行显示成 ↵，完整历史和参数可点行号查看。','',
         '| 行 | 题目 | 模式 | 最后提问 | 回复 | 原规则 | 语义 | 核验说明 |','|---:|---|---|---|---|---|---|---|']
    for r in raw:
        text=r['response']['text'].replace('\n',' ↵ ').replace('|','\\|')
        out.append(f"| {link(SOURCE,str(r['line']),r['line'])} | {r['key']} | {r['mode']} | {queries[r['key']]} | {text} | {'过' if r['auto'] else '未过'} | {r['label']} | {r['note']} |")
    return '\n'.join(out)+'\n'


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write',action='store_true')
    args=parser.parse_args()
    text=render()
    validate_links(text)
    if args.write:
        (HERE/'recall_review.md').write_text(text)
    else:
        print(text,end='')
