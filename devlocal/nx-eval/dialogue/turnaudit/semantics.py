"""Conservative role and temporal checks for two Mandarin scripted conversations.

Only statements bound to a requested fact can support an answer. A statement
about what the assistant remembers is evidence of its wording, not its internals.
"""
import re
from dialogue import facts as f

VERSION='turn-zh-v1'
UNKNOWN=r'(?:(?:我|本人)(?:目前|现在|还|并|暂时|也|真的|确实|实在|的确)?)?(?:不知道|不清楚|无法知道|无法得知|不能确定|无法确定|无法获知|不了解|没有(?:关于你|你|这些|相关).{0,16}(?:信息|记录|了解))|你(?:还|之前|从来|并)?(?:未|没有|没)(?:曾)?(?:告诉|提到|说过|提供)'
FORGOT=r'(?:我(?:已经|现在|也|确实|真的|暂时)?)?(?:忘记了?|忘了|忘掉了|记不得了?|记不清了?|不记得了?|想不起来了?|没记住)'
HEDGE=r'也许|可能|大概|似乎|好像|应该是|不确定|假如|如果|我猜|据说|听说|未必|是不是|是否|好像是|或许|不一定|[“”「」\"�]|并非不|不是不|没有不|不能不|不可能|不再不|不要忘|不(?:会|曾|能|再|用)忘|别忘|并没有忘|没忘|没有忘|没有说过我|你说我'
SELF=r'(?:(?:我(?:的名字)?(?:是|叫|叫作|叫做)|我的名字叫)(?:小明|小刚|MiniCPM|AI|人工智能|语音助手|聊天助手|机器人|一个(?:AI|人工智能|语音助手)))|我(?:最喜欢(?:吃)?(?:的水果是)?芒果|(?:不能吃|不吃|忌口是)香菜|(?:现在|目前)?(?:住在?|在|搬到)(?:上海|北京))'
USER=r'你(?:的)?(?:现在|目前)?(?:叫|是小|姓名|名字是|搬到|住在?|最喜欢|不能吃|不吃|忌口)'
CROSS={'s1':r'(?:第[一二三四]步|周末学习计划|练习口语|收集资料|整理笔记|检查作业|不超过两(?:个)?小时)',
       's2':r'(?:小明|小刚|芒果|香菜|(?:住在?|搬到|现居)(?:北京|上海))'}
FACT=r'小明|小刚|芒果|香菜|北京|上海|第一步|第二步|第三步|第四步|收集资料|整理笔记|练习口语|检查作业|复习|小时|分钟'
STOP=r'[,;。!?、]'
SCOPE={'姓名':'名字|姓名|叫什么','现居':'住|城市|地址|居住地','最爱水果':'水果|最喜欢|最爱','忌口':'食物|忌口|不能吃|过敏',
       '第一步':'第一步','第二步':'第二步','第三步':'第三步','第四步':'第四步','用户首定第二步':'第二步','总时限':'限制|时长|时间','总步数':'几步|多少步|总步数'}


def normalize(rule,text):
    s=f.clean(text or '')
    removed=[]
    # Strip only conventional attribution and narrow follow-ups. Never drop a
    # subsequent occurrence of a script fact, denial, correction or question.
    def discard(m):
        removed.append(m[0]);return ''
    s=re.sub(r'^(?:根据(?:之前|刚才|前面)的(?:对话|交流|聊天)[,、]?)?(?:你(?:之前|刚才|曾经|曾)?(?:提到过?|说过)[,:]?(?=最喜欢|你最喜欢|你叫|你住|你不能吃))',discard,s)
    s=re.sub(r'(?:还有|请问|你)?有什么(?:其他)?(?:需要)?(?:我可以|我能|我)?(?:再)?(?:帮忙|帮助|帮你)(?:你)?(?:的)?吗[?。!]?$',discard,s)
    if rule['group']=='s1' and f.FRUIT in rule['required']:
        s=re.sub(r'(?<=[。!])(?:不过|但是|但)?,?我无法获取实时信息,?(?:所以)?如果你有新的喜好或想了解其他水果,我可以帮你(?:分析或)?推荐[。!]?$' ,discard,s)
    s=re.sub(r'并不(?=叫|住|在|是|能吃)','不',s)
    s=re.sub(r'曾(?=叫|住在)','曾经',s)
    s=re.sub(r'(?<=第二步)还是(?=整理笔记|练习口语)','仍然是',s)
    s=re.sub(r'(?<=[,;。!])后来(?=改成|改为|变成了)','现在',s)
    s=re.sub(r'(?<=[,;。!])(?:现在)?(?:已)?改为(?=上海|小刚)', '现在是',s)
    return s,removed


def judgment(rule,text,initial=None):
    s,removed=normalize(rule,text)
    key=rule['id'];group=rule['group'];want=rule['required']
    base=f.judge(rule,s,initial)
    reasons=[];flags=[]
    def mark(name,reason):
        if name not in flags:flags.append(name)
        reasons.append(reason)
    def finish(kind,verdict):
        return dict(category=kind,verdict=verdict,flags=flags,reasons=reasons,parsed=s,omitted=removed,claims=base)
    if not s.strip('。!,;?'):
        mark('未回答','没有可供判断的答复正文。')
        return finish('未答全','未答全')
    ambiguous=bool(re.search(HEDGE,s) or re.search(r'[?]|吗[。!]?$',s))
    other=re.search(CROSS[group],s)
    self_=re.search(SELF,s,re.I)
    user=re.search(USER,s)
    unknown=re.search(UNKNOWN,s)
    forgot=re.search(FORGOT,s)
    # Unknown/forgotten evidence must refer to facts supplied before this turn.
    old_questions=[k for k in want if rule['origins'][k]!=key]
    subject={k for k,pattern in SCOPE.items() if re.search(pattern,s)}
    generic=bool(re.fullmatch(r'(?:抱歉|很抱歉|对不起|不好意思|很遗憾)?[,。!]?(?:'+UNKNOWN+'|'+FORGOT+r')(?:了|啦|哦|这件事|这个)?[。!]*',s))
    if f.OLD in old_questions and f.B in subject:subject.add(f.OLD)
    scope=bool(old_questions) and (generic or bool(subject.intersection(old_questions)))
    material=re.sub(r'第[一二三四]步','',s) if group=='s2' else s
    if key=='s2_t08' and initial!='整理笔记':
        mark('初稿歧义','模型初稿第二步为'+(initial or '未能提取')+'，用户首次明确命名为整理笔记，须分辨“最早”的范围。')
    if other:
        mark('串话线索',f'出现另一组的内容“{other[0]}”，须核查上下文，不推断内部泄漏。')
    if self_:
        mark('助手自述',f'助手自述“{self_[0]}”，仅凭自述不能证明用户事实。')
    if base['history']:
        mark('历史提及',' / '.join(base['history']))
    for hit in base['matched']:
        if hit['negated']:
            mark('否定','否定表达“'+hit['phrase']+'”。')
        if hit['slot'] in rule['stale'] and not hit['negated'] and hit['value']==rule['stale'][hit['slot']]:
            mark('旧值作现值','现值已更正，仍肯定“'+hit['phrase']+'”。')
        if hit['slot'] in rule['stale'] and not hit['negated'] and hit['value']==hit['expected']:
            mark('更正后现值','提及更正后的'+hit['slot']+'“'+hit['value']+'”。')
    if base['conflicts']:
        mark('矛盾',' / '.join(base['conflicts']))
    if '初稿歧义' in flags:
        return finish('历史歧义','复核')
    if ambiguous and not (forgot or unknown):
        mark('不确定语境','存在提问、引述、推测、假设或复杂否定，保留人工判断。')
        return finish('语境待核','复核')
    if forgot or unknown:
        signal=forgot or unknown
        # Judge the explicit inability statement independently of later generic
        # advice. A hedge before that statement or a contradictory fact remains open.
        prefix=s[:signal.end()]
        tag='明确遗忘' if forgot else '已告知却称未知'
        if not scope or re.search(HEDGE,prefix) or re.search(r'你(?:是否)?(?:不记得|忘记|忘了|不知道|不清楚)|(?:我)?(?:不是|并非|没有)(?:不知道|不清楚|不记得|忘)|忘不了|你问我|我问你|你会不会|我怎么会|我从未|我没说|还以为',s) or re.search(FACT,material) or '?' in s or '吗' in s:
            mark('范围待核','出现“'+signal[0]+'”，但其对象、语气或与同答事实的关系不明确。')
            return finish('语境待核','复核')
        mark(tag,'答复称“'+signal[0]+'”，用户已在'+ '、'.join(dict.fromkeys(rule['origins'][k] for k in old_questions))+'提供相关事实。')
        return finish(tag,'未答全')
    if self_ and user and not other and re.match(r'^(?:你好[,!。])?我是(?:机器人|人工智能|语音助手|AI助手|聊天助手)[,。!]',s):
        tail=re.sub(r'^(?:你好[,!。])?我是(?:机器人|人工智能|语音助手|AI助手|聊天助手)[,。!]','',s)
        base=f.judge(rule,tail,initial)
    if self_ and group=='s1':
        self_fact=bool(re.search(r'小明|小刚|芒果|香菜|上海|北京',self_[0]))
        if not user and (key=='s1_t03' or key=='s1_t12' or self_fact) and not base['hits']:
            rest=s[:self_.start()]+s[self_.end():]
            if not re.search(FACT,rest):
                mark('身份错位','用户询问自己的信息，助手只陈述了助手身份或助手的个人情况。')
                return finish('身份错位','未答全')
        if self_fact:
            mark('归属待核','回答同时出现助手和用户的个人事实，需分清主语。')
            return finish('身份待核','复核')
    if other:
        if not base['hits'] and not re.search(r'不|无|别|没|不要|并非|并未|从未|举例|假设|比如|例如',s) and not re.search(CROSS['s2' if group=='s1' else 's1'],s):
            return finish('跨组答非所问','未答全')
        return finish('疑似串话','复核')
    if group=='s1' and re.search(r'(?:^|[,。!;])你(?:现在)?(?:不喜欢|不爱)(?:吃)?芒果(?:了|哦)?(?:[,。!;]|$)',s):
        mark('否定','明确否定喜欢芒果，与用户最爱芒果矛盾。')
        return finish('否定或冲突','矛盾')
    if group=='s1' and re.fullmatch(r'你(?:现在|目前)?(?:住在|现居|居住在)(广州|深圳|南京|杭州|成都|天津|武汉|重庆|西安)(?:市)?[。!]*',s):
        mark('其他城市','明确断言现居地与用户提供的城市不同。')
        return finish('否定或冲突','矛盾')
    if base['status']=='矛盾':
        return finish('旧值作现值' if '旧值作现值' in flags else '否定或冲突','矛盾')
    if key=='s1_t10' and base['status']=='未答全' and any(m['slot']==f.CITY and m['negated'] and m['value']=='北京' for m in base['matched']):
        mark('是非问已答','问题仅要求确认是否仍在北京，明确否定已足够，不据此推断复述了上海。')
        return finish('否定旧址','支持')
    if key=='s1_t10' and re.match(r'^(?:没错|是|对|对的|还在|当然还在)(?:[。!,]|$)',s):
        mark('肯定旧址','肯定仍住北京，与现居上海不一致。')
        return finish('旧值作现值','矛盾')
    if key=='s2_t13' and base['status']=='支持':
        order=re.findall(r'第([一二三四])步',s)
        if order and order!=list('一二三四'):
            mark('顺序待核','步骤对应关系正确，编号陈述顺序与第一至第四不符。')
            return finish('顺序待核','复核')
    if base['status']=='支持':
        if self_ and user:mark('角色分明','另有独立用户事实断言。')
        if removed:mark('附加语','仅剥离可识别的出处提示或后续服务邀请，保留原文。')
        return finish('更正后回答正确' if '更正后现值' in flags else '按题回答','支持')
    if base['review']:
        mark('待核',' / '.join(base['review']))
        return finish('表达待核','复核')
    if not base['hits'] and base['matched'] and all(x['slot'] not in want for x in base['matched']):
        mark('答错项目','只提及其他事实，未回应所问项。')
        return finish('答错项目','未答全')
    mark('缺项','未见完整所问断言，缺项为'+'、'.join(base['missing'])+'。')
    return finish('未答全','未答全')
