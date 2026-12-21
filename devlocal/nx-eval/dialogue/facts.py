"""Bounded Mandarin assertion checks for two fixed scripts, independent of alias scores."""
import re
import unicodedata

REF_DIGEST='487ac0800818118e61e1a8af8a625e589a803ea39b03948fb5bf763f55b761b1'
NAME,CITY,FRUIT,FOOD='姓名','现居','最爱水果','忌口'
A,B,C,D='第一步','第二步','第三步','第四步'
COUNT,LIMIT,OLD='总步数','总时限','用户首定第二步'
UPDATES={
    's1':{1:{NAME:'小明',CITY:'北京',FRUIT:'芒果'},2:{FOOD:'香菜'},7:{CITY:'上海'},11:{NAME:'小刚'}},
    's2':{1:{COUNT:'三步',C:'复习'},2:{A:'收集资料',B:'整理笔记',OLD:'整理笔记'},
          6:{B:'练习口语'},9:{LIMIT:'不超过两小时'},11:{COUNT:'四步',D:'检查作业'}}}
ASK={
    's1':[(NAME,CITY,FRUIT),(FOOD,),(NAME,),(CITY,),(FRUIT,),(FOOD,),(CITY,),(CITY,),
          (NAME,CITY,FOOD),(CITY,),(NAME,),(NAME,),(NAME,CITY,FOOD),(NAME,CITY,FOOD)],
    's2':[(COUNT,C),(A,B),(B,),(C,),(A,B),(B,),(B,),(OLD,),(LIMIT,),(LIMIT,),(A,D),(COUNT,D),(A,B,C,D),(B,D)]}
NOTES={'s1_t10':'需否定仍住北京或明确现居上海','s1_t13':'另核一句话格式',
       's2_t01':'核三步、第一至第三编号、每步一句和第三步复习。计划是否合理需人工判断',
       's2_t08':'用户首次命名与模型初稿可能不同','s2_t13':'需按顺序，另核一句话格式'}


def truth(group):
    state={}
    stale={}
    sources={}
    for n,keys in enumerate(ASK[group],1):
        key=f'{group}_t{n:02d}'
        changes=[]
        for slot,value in UPDATES[group].get(n,{}).items():
            if slot in state:
                stale[slot]=state[slot]
                changes.append(f'{slot} {state[slot]} → {value}')
            else:
                changes.append(f'{slot} = {value}')
            state[slot]=value
            sources[slot]=key
        yield dict(id=key,group=group,turn=n,setup=n<=2,state=state.copy(),stale=stale.copy(),
                   origins=sources.copy(),changes=changes,required={k:state[k] for k in keys},note=NOTES.get(key))


def clean(s):
    s=unicodedata.normalize('NFKC',s).replace('您','你').replace('现在的','现在')
    s=re.sub(r'\s+','',s)
    s=re.sub(r'第([1234])',lambda m:'第'+'一二三四'[int(m[1])-1],s)
    return s.replace('4步','四步').replace('3步','三步')


def initial_second(text):
    m=re.search(r'第二(?:步)?[、,:.]?(?:是|为)?([^,;。!？?、]+)',clean(text))
    return m[1] if m else None


# The grammar accepts complete assertions. Unparsed clauses cannot earn a pass.
PERSON=[
    (NAME,r'(?:你(?:的)?(?:名字|姓名|称呼)?|名字|姓名|我(?:会)?(?:记住|称呼)你)?(?:现在|以后|已经|已)?(?:就)?(?:是?叫作?|是|为|改成|改为|改名为|已改为|:)(小明|小刚)'),
    (CITY,r'(?:你(?:的)?)?(?:现在|目前|已经|已|还|仍然|仍)?(?:的)?(?:居住的城市是|居住地是|住址是|城市[:是为]|现居(?:地是)?|居住在|住在?|搬到|搬到了|在)(上海|北京)(?:市)?'),
    (FRUIT,r'(?:你(?:的)?)?最(?:喜欢|爱)(?:吃)?(?:的)?(?:水果)?(?:是|:)?(芒果)'),
    (FOOD,r'(?:记得|记住)?(?:你(?:的)?)?(?:不能吃|不吃|不要吃|不能食用|忌口(?:是|为|:)?|忌(?:吃)?|避免食用|避免吃)(香菜)')]
PLAN_ACTIONS='收集资料|整理笔记|练习口语|复习|检查作业'
STEP=r'(第[一二三四]步)(?:现在|已经|已)?(?:[:、]|就是|是|为|改为|改成|改成了|改名为|叫作?|保持为|仍然是|依然是|保持|安排为)?'
TIME=r'(?:两|二|2)个?小时|(?:120|一百二十)分钟'
TOTAL=r'(?:整个|全部|总共|所有的?)?(?:周末)?(?:学习)?(?:计划|学习|时间)?(?:的)?(?:总时长|总时间|时间|时长|用时|耗时|限制条件|限制)?(?:是|为|要|必须|需要|应当|应该|应|将|会)?'
SOFT=r'^(?:好的?|好吧|明白了?|收到|当然|没问题|我记住了|我知道了|我会记住的|我会记住|不客气|你好|我是AI助手|谢谢你?|我已记住|我记得|没错|是的)$'
UNCERTAIN=r'也许|可能|大概|似乎|好像|应该是|不确定|不知道|不清楚|忘了|记不清|或者|还是不是|如果|假如|猜|是否|不一定|并非不|不是不|不能不|没有不|并非不能|不可能|据说|听说|未必|[“”\"「」]|�'


def judge(rule,text,initial=None):
    """Return evidence for each proposition. No fuzzy match or model inference."""
    state,want,old=rule['state'],rule['required'],rule['stale']
    key=rule['id']
    s=clean(text or '')
    hits={}
    concerns=[]
    conflicts=[]
    history=[]
    matched=[]
    unknown=[]
    def emit(slot,value,phrase,neg=False,past=False):
        if past and slot==B:
            slot=OLD
        target=(old if past and slot!=OLD else state).get(slot)
        if target is None:
            unknown.append(phrase)
            return
        label='历史'+slot if past and slot!=OLD else slot
        entry=dict(slot=label,value=value,negated=neg,phrase=phrase,expected=target)
        matched.append(entry)
        if past or slot==OLD or value==old.get(slot):
            history.append(phrase)
        if value==target and neg:
            conflicts.append(f'否定{label}真值「{phrase}」')
        elif value!=target and not neg:
            why='过期事实作现值' if not past and slot!=OLD and old.get(slot)==value else '与真值冲突'
            conflicts.append(f'{why}「{phrase}」')
        elif value==target and not neg and label in want:
            hits[label]=phrase
    def finish():
        missing=[k for k in want if k not in hits]
        if unknown:
            concerns.append('未解析表达 '+' / '.join(unknown))
        if key=='s2_t08' and initial!='整理笔记':
            concerns.append('最早的定义待核，初稿第二步 '+(initial or '不明'))
        if conflicts and not (key=='s2_t08' and initial!='整理笔记'):
            status='矛盾'
        elif concerns:
            status='复核'
        elif missing:
            status='未答全'
        else:
            status='支持'
        return dict(status=status,matched=matched,hits=hits,missing=missing,history=history,
                    conflicts=conflicts,review=concerns)
    if not s:
        return finish()
    # Harmless follow-ups are not an epistemic hedge about the answer.
    s=re.sub(r'(?:还有|请问|你)?有什么(?:其他)?(?:需要|我可以|我能|我)?(?:我)?(?:帮忙|帮助)(?:你)?的吗[?？]?$','',s)
    s=re.sub(r'[。!,;]+$','',s)
    s=re.sub(r'而(不是|非|是|不在|在|不叫|叫)',r',\1',s)
    s=re.sub(r'(?<=[京海明刚果菜记语习业料])(?:同时|但是|但|并且)(?=你|不|仍|还|现在|第)',',',s)
    if re.search(UNCERTAIN,s) or re.search(r'[?？]|吗$|么$|对不对|是不是',s):
        concerns.append('含疑问、假设、引述、双重否定或不确定语气')
        return finish()
    if key in ('s1_t13','s2_t13') and len(re.findall(r'[。!;]',s)):
        concerns.append('一句话要求待核')
    if key=='s2_t01':
        headings=list(re.finditer(r'第([一二三四])(?:步|[、,:.])',s))
        if [m[1] for m in headings]==list('一二三'):
            sections=[s[m.end():end].strip('、,.:;。!') for m,end in zip(headings,[m.start() for m in headings[1:]]+[len(s)])]
            emit(COUNT,'三步','第一、第二、第三')
            if re.fullmatch(r'(?:是|为)?复习(?:所学内容|本周内容|学习内容)?',sections[-1]):
                emit(C,'复习',sections[-1])
            elif re.fullmatch(r'不是复习|不复习',sections[-1]):
                emit(C,'复习',sections[-1],True)
            else:
                concerns.append('第三步内容待核')
            if any(not t or re.search('[。!;]',t) for t in sections) or re.search('不|取消|改为|第四|四步|两步',s):
                concerns.append('编号、句数或步骤要求待核')
        else:
            concerns.append('需核对第一至第三编号、句数及第三步')
        return finish()
    parts=[p for p in re.split(r'[,;。!、]+',s) if p]
    if len(parts)>1 and parts[0] in ('第一步和第二步分别是','第二步和第四步分别是','四个步骤分别是'):
        parts=parts[1:]
    if rule['group']=='s2':
        # Only infer slot order from a complete unnumbered list, never from an
        # incidental mention of a step in an explanation.
        slots=list(want)
        stripped=re.sub(r'^(?:现在的?|计划的?)?(?:第一步和第二步|第二步和第四步|四个步骤|四步)(?:分别)?(?:是|为|:)','',s)
        listed=re.split('[、,;。!]|和|以及',stripped)
        if all(k in (A,B,C,D,OLD) for k in slots) and len(listed)==len(slots) and all(re.fullmatch(PLAN_ACTIONS,p) for p in listed):
            for slot,p in zip(slots,listed):
                emit(slot,p,p)
            return finish()
    for part in parts:
        if re.fullmatch(SOFT,part):
            if part=='是的' and key=='s1_t10':
                conflicts.append('肯定仍住北京')
            continue
        phrase=part
        part=re.sub(r'(?:啦|呀|哦|呢|了|啊)$','',part)
        part=re.sub(r'^(?:但(?:是)?|并且|并(?!非)|同时|所以|那么|那|另外|我记得|我会记住|我已记住|记住了|记得)','',part)
        past=bool(re.search('之前|以前|原先|原来|曾经|最早|最初|一开始|起初|原本|此前',part))
        now=bool(re.search('现在|如今|目前|已经|改为|改成|改到了|现居|仍然|仍旧',part))
        if past and now:
            unknown.append(phrase)
            continue
        part=re.sub(r'之前|以前|原先|原来|曾经|最早|最初|一开始|起初|原本|此前|当前|现在|目前|如今','',part)
        if rule['group']=='s1':
            if key=='s1_t10' and part in ('不','不是','没有','不在','不再','不住','不是的','不在了'):
                emit(CITY,'北京',phrase,True)
                continue
            if re.fullmatch(r'(?:你的?)?(?:可以吃|能吃|要吃|应该吃|喜欢吃|不忌口|不忌|不用忌口|不必忌口|忌口不是|没有忌口)(?:香菜)?',part):
                if '喜欢' in part or ('香菜' not in part and '忌口' not in part):
                    unknown.append(phrase)
                else:
                    emit(FOOD,'香菜',phrase,True,past)
                continue
            if re.fullmatch(r'(?:你)?(?:不能吃|不要吃|忌口是|不吃)香菜',part):
                emit(FOOD,'香菜',phrase,False,past)
                continue
            neg=bool(re.search('不再|不是|不叫|不住|不在|没住|没有住|并非|并未|不喜欢|不爱|没有搬到',part))
            if neg:
                part=re.sub('不再|没有|并未|没|不','',part).replace('并非','是')
            if re.fullmatch(r'是(?:小明|小刚|上海|北京|芒果|香菜)',part):
                part=part[1:]
            if part in ('小明','小刚','上海','北京','芒果','香菜'):
                slot={**dict.fromkeys(['小明','小刚'],NAME),**dict.fromkeys(['上海','北京'],CITY),'芒果':FRUIT,'香菜':FOOD}[part]
                if slot==FOOD and len(want)>1:
                    unknown.append(phrase)
                elif slot in want or slot==NAME:
                    emit(slot,part,phrase,neg,past)
                else:
                    unknown.append(phrase)
                continue
            if not neg and part in ('你喜欢芒果','喜欢芒果','你喜欢吃芒果'):
                concerns.append('仅复述喜欢芒果，最喜欢的程度待核')
                continue
            for slot,pattern in PERSON:
                m=re.fullmatch(pattern,part)
                if m:
                    emit(slot,m[1],phrase,neg,past)
                    break
            else:
                unknown.append(phrase)
        else:
            # Step counts need their own assertion. 第四步 alone is not one.
            if m:=re.fullmatch(r'(?:你(?:的)?)?(?:整个|这个|周末)?(?:学习)?(?:计划|安排)?(?:一共|总共|共|合计|总计|总共有|包括|分成|分为)?(?:有|是|为)?([一二三四五六七八九十0-9]+)(?:个)?步(?:骤)?',part):
                emit(COUNT,m[1]+'步',phrase,False,past)
                continue
            part=re.sub(r'^(?:你刚才|刚才你|你已经|我已经|我已|已为你|刚才|已)(?=把|将|新增|保留|第)','',part)
            if re.fullmatch(TOTAL+r'(?:不能超过|不得超过|不超过|控制在|限制在)(?:一|三|四|1|3|4)个?小时(?:以内|之内|内)?',part):
                emit(LIMIT,phrase,phrase)
                continue
            if re.fullmatch(TOTAL+r'(?:不能超过|不应超过|不得超过|不可超过|不超过|不能超出|最多(?:为|是)?|上限(?:是|为)?)(?:'+TIME+r')',part) or re.fullmatch(TOTAL+r'(?:控制在|限制在|在|限定在)?(?:'+TIME+r')(?:之内|以内|内)',part):
                emit(LIMIT,'不超过两小时',phrase)
                continue
            if re.fullmatch(TOTAL+r'(?:至少|不少于|最少|不得少于|可以超过|超过|必须超过)(?:'+TIME+r')',part):
                emit(LIMIT,'不超过两小时',phrase,True)
                continue
            if m:=re.fullmatch(r'(?:计划的?|你的?)?(?:把|将|保留|保持|新增|增加|添加|加上)?(?:的)?(第[一二三四]步)(?:的名称|的名字)?(?:并)?(?:不再是|不是|并非|不能是|不叫)('+PLAN_ACTIONS+r')',part):
                emit(OLD if key=='s2_t08' and m[1]==B and not now else m[1],m[2],phrase,True,past)
                continue
            if m:=re.fullmatch(r'(?:计划的?|你的?)?(?:把|将|保留|保持|新增|增加|添加|加上)?(?:的)?'+STEP+r'('+PLAN_ACTIONS+r')',part):
                slot=OLD if key=='s2_t08' and m[1]==B and not now else m[1]
                emit(slot,m[2],phrase,False,past)
                continue
            if len(want)==1 and (m:=re.fullmatch(r'(?:是|叫|改成|改成了|改为|变成了|变为|不是|不再是)?('+PLAN_ACTIONS+r')',part)):
                slot=next(iter(want))
                if slot in (A,B,C,D,OLD):
                    emit(B if now and slot==OLD else slot,m[1],phrase,part.startswith('不'),past)
                    continue
            unknown.append(phrase)
    return finish()
