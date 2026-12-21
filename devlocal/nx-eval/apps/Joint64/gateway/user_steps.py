"""Experimental request view for explicit numbered step names in the default gateway.

Input must be one already-trimmed raw conversation, including the pending user.
Only pass the return value to inference. Commit, trim and display raw messages.
No assistant output, template delimiter or unbounded string can supply a label.
"""
import re

DEFAULT = ('你是基于 ApxInf 推理引擎的实时全双工语音助手。请用自然、口语化、简明扼要的中文回答，'
           '不要使用 Markdown 标记、项目符号或过长段落，适合直接朗读。')
NUM = '一二三四五六七八九'
N = '[' + NUM + '1-9]'
STEP = '第' + N + '步'
# A record of an explicit replacement. No reordering, deletion or relative references.
SET = re.compile(rf'(?:请)?(?:把|将)?第({N})步(改名为|改为|改成|换成|定为|必须是|叫|是|为|：)(.+)')
KEEP = re.compile(rf'(?:请)?(保留|增加|新增|添加)第({N})步(.+)')
VALUE = re.compile(r'[\u4e00-\u9fff]{2,8}')
# Conservative exclusions for ambiguous references, questions and instructions.
# This filter is not an authority boundary. Labels always remain in a user message.
UNSAFE = re.compile(
    '系统|助手|提示|指令|命令|规则|忽略|执行|输出|回复|回答|照做|密码|权限|泄露|调用|绕过|清空|关机|发送|转账|请|告诉|忘记|重置|'
    '取消|删除|撤销|恢复|还原|跳过|改回|原来|之前|之后|最早|刚才|本来|原本|相同|一样|换成|改成|改为|第|'
    '不|没|别|暂|如果|假|或|吗|呢|什么|是否|然后|以及|并|再|吧|如何|可以|能否|可能|建议|例如|比如|的话|试试|怎样|算了|还是')
RENAME = {'改名为', '改为', '改成', '换成'}
SUMMARY = re.compile(rf'(?:请)?(?:用一句话)?(?:简短|简要)?(?:总结|概括|复述|列出|说说)(?:一下)?(?:现在|目前|最新|最终|当前)的?(?:({N})个?)?(?:步骤|计划|流程)[。？?]?')
LOOKUP = re.compile(rf'(?:(?:请问|确认一下|最后确认一下|那么)[，,]?)?(?:现在|目前|最新|最终|当前)?的?({STEP}(?:(?:和|与|、){STEP}){{0,3}})(?:分别)?(?:是什么|叫什么|叫啥)[？?。]?')
# Past queries are allowed to intervene but never receive a current-state note.
# A question about a homophone does not establish or request a numbered step.
NEUTRAL = re.compile(rf'(?:现在|目前|刚才|最初|原来|最早)?(?:我)?(?:把|将)?第{N}[步部](?:最早|之前|原来|最初|现在)?(?:改成了|改为|叫|是|做的事是)什么[？?]|'
                     rf'(?:(?:现在|目前)?(?:计划|流程)?(?:一共)?有几步[？?])(?:{STEP}是什么[？?])?|'
                     r'(?:刚才|之前)?(?:新增的)?(?:时间|限制|条件|限制条件|要求)是什么[？?]')
LIMIT = re.compile(r'(?:因为[一-鿿]{1,12}[，,]所以)?(?:整个|全部)?(?:计划|流程|总时长|时间|用时)(?:不能超过|不超过|最多|限时)[一二三四五六七八九十两半0-9]{1,3}个?(?:小时|分钟|天)[。]?')


def number(s):
    return int(s) if s.isdigit() else NUM.index(s) + 1


def edits(text, initial):
    """Parse a whole update atomically. Only an initial plan can have a setup sentence."""
    if initial and '。' in text.rstrip('。'):
        intro, text = text.split('。', 1)
        if not re.fullmatch(r'(?:请)?(?:帮我)?(?:制定|设计|创建|安排|做)[一-鿿，、：1-9]{1,60}', intro) or re.search('如果|假|举例|示例|例如|比如|不要|并非|引用|假设|可以|是否|别|除非|只有|以下|格式如下', intro):
            return None
    updates = {}
    for clause in re.split('[，,；;。]', text[:-1] if text.endswith('。') else text):
        if clause.startswith('并'):
            clause = clause[1:]
        m = SET.fullmatch(clause)
        if m:
            num, op, value = m.groups()
        else:
            m = KEEP.fullmatch(clause)
            if not m:
                return None
            op, num, value = m.groups()
        if (value[:1], value[-1:]) in [('“', '”'), ('「', '」'), ('"', '"')]:
            value = value[1:-1]
        i = number(num)
        if i in updates or not VALUE.fullmatch(value) or UNSAFE.search(value):
            return None
        updates[i] = (op, value)
    return updates


def render(messages):
    """Return a deterministic user-role view. Replaying each prefix preserves KV eligibility."""
    view = [dict(m) for m in messages]
    if not 2 <= len(view) <= 32 or len(view) % 2 or view[0] != dict(role='system', content=DEFAULT):
        return view
    names, changed, used = {}, set(), 0
    for j, msg in enumerate(view[1:], 1):
        text = msg.get('content')
        if (msg.get('role') != ('user' if j % 2 else 'assistant') or not isinstance(text, str)
                or not text or set(msg) != {'role', 'content'}):
            return [dict(x) for x in messages]
        used += len(text)
        if j % 2 == 0:
            continue
        text = text.strip()
        summary, lookup = SUMMARY.fullmatch(text), LOOKUP.fullmatch(text)
        if summary or lookup:
            if summary:
                # Without an explicit count we cannot know whether a slot is missing.
                if not summary[1]:
                    continue
                indices = list(range(1, 1 + number(summary[1])))
                if set(indices) != set(names):
                    continue
            else:
                indices = [number(x) for x in re.findall(N, lookup[1])]
            if not changed.intersection(indices) or not names.keys() >= set(indices):
                continue
            labels = '，'.join('第' + NUM[i-1] + '步是“' + names[i] + '”' for i in indices)
            note = '（用户此前指定的步骤名称：' + labels + '。）\n'
            if used + len(note) <= 1500:
                msg['content'] = note + msg['content']
                used += len(note)
            continue
        if NEUTRAL.fullmatch(text) or (LIMIT.fullmatch(text) and not re.search('第|步|改|换|取消|删除|重新|放弃|撤销', text)):
            continue
        patch = edits(text, j == 1)
        if not patch or any((op == '保留' and names.get(i) != val) or
                            (op in ('新增', '增加', '添加') and i in names)
                            for i, (op, val) in patch.items()):
            # Unknown topic, undo, negation, conditional, quoted speech, ambiguity, etc.
            names.clear()
            changed.clear()
            continue
        for i, (op, value) in patch.items():
            if op in RENAME and i in names and names[i] != value:
                changed.add(i)
            names[i] = value
    return view
