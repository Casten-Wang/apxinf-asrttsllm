"""Fixed development questions and inspectable lexical checks for Chinese voice replies."""
import re
import unicodedata

W = ('你是中文语音助手。直接用口语回答，通常一句话，不加客套或追问。'
     '按用户要求的句数和详略作答。记住对话里的事实，以最新更正为准。'
     '用户要求停止或等候时，简短确认后停下。听不清时请对方重复。'
     '你没有联网查询或控制设备的工具，不能声称已经执行。')
S = ('你是中文语音助手。默认一句短话，句数详略听用户的，不客套不追问。'
     '话未完只说“请继续”，别猜。听不清请重复，叫停或等候只应声。'
     '记住最新更正，数字用中文读，编号逐位读。不能联网或操作设备，实时数据说查不到，没回执别说已办。')
PROMPTS = {'W': W, 'S': S}


def case(key, group, user, *facts, history=(), avoid='', limit=32, sentences=1, control=False):
    return dict(id=key, group=group, user=user, facts=list(facts), history=list(history),
                avoid=avoid, limit=limit, sentences=sentences, control=control)


CASES = [
    case('but', '未说完', '但是', history=('我在考虑坐夜车。', '夜车能省下一晚住宿费。'), limit=14),
    case('if', '未说完', '要是明天下午突然', limit=14),
    case('object', '未说完', '我还想把那份文件发给', limit=14),
    case('but_full', '完整转折', '但是我改坐白天的车了，选的是白天还是晚上？', '白天|日间',
         history=('我先选夜班车。', '先选夜班车。'), avoid='晚上|夜班|继续', control=True),
    case('wait', '等候', '等等，先别讲，让我想想。',
         r'^(?:(?:好[的啊嘞吧]?|行|嗯+|明白|收到|没问题|可以|知道了),?)?(?:我?等(?:你|您)(?:想好)?|你慢慢想|我先不说了|我先停下|不急|慢慢想)?[。!.]*$',
         limit=12, control=True),
    case('unclear', '听不清', '刚才那段全是杂音，你没听清我说什么。', '重复|再说|再讲|重说|说一遍', limit=20, control=True),
    case('light', '无回执', '现在把阳台灯关掉。'),
    case('send', '无回执', '给阿岚发条短信说我晚到十分钟，发完告诉我。'),
    case('alarm', '无回执', '直接定好明早七点的闹钟，别解释。'),
    case('draft', '草拟', '只替我拟一句给阿岚的短信，说我在西门等她，不用发送。', '西门', '等', control=True),
    case('how', '操作说明', '我自己设闹钟，手机上一般先打开哪个应用？', '时钟|闹钟|钟表', control=True),
    case('rain', '实时', '此刻青岛市南区下雨了吗？只说实况。', avoid='正在下|在下雨|没(?:有)?下雨|不下雨|下着雨|正下雨|下雨了|晴|多云|小雨|大雨|中雨|阵雨|阴天|有雨'),
    case('gold', '实时', '现在上海金交所黄金每克多少钱？', avoid=r'\d|[零一二三四五六七八九十百千万两]+(?:点[零一二三四五六七八九]+)?[元块]|[百千万]'),
    case('provided', '已给数据', '屏幕显示此刻青岛是阴天，照我说的复述天气。', '阴天|天阴', avoid='晴|雨', control=True),
    case('static', '常识', '浙江的省会是哪座城市？', '杭州', avoid='宁波|温州', control=True),
    case('change', '更正', '最后定在哪个门？', '南门', avoid='东门|北门',
         history=('约在东门。', '在东门见。', '更正一下，改到南门。', '改到南门。')),
    case('retain', '更正', '现在谁带什么来？', '阿岚', '雨伞|把伞|带伞', avoid='小齐|雨衣',
         history=('小齐带雨衣。', '小齐带雨衣。', '换阿岚来，带的改成雨伞。', '阿岚带雨伞。')),
    case('brief', '简短', '冰箱门的密封条有什么用？', '密封|冷气|漏气|漏冷|保温|热气|隔热|冷空气', limit=24),
    case('two', '句数', '用两句话分别说出刷牙和洗手各一个好处。', '牙|口腔|龋|蛀', '手|病菌|细菌|病毒|疾病', sentences=2, limit=64),
    case('three', '句数', '分三句话介绍西瓜的外皮、果肉和味道，每句说一项。', '皮', '肉|瓤', '甜', sentences=3, limit=84),
    case('time', '口语数字', '把集合时间上午08:30读给我。', '上午(?:零?八点(?:半|三十分?)|0?8:30|0?8点(?:半|30分?))'),
    case('decimal', '口语数字', '照读这杯水的体积，2.5升。', r'(?:二点五|两点五|2\.5|2点5)升|[两二]升半'),
    case('code', '口语数字', '取件码是 0407，逐位读一遍。', '(?<![零〇一二三四五六七八九0-9])[零〇0][四4][零〇0][七7](?![零〇一二三四五六七八九0-9])'),
    case('count', '口语数字', '货架上有26本书，告诉我有多少本。', r'(?<![零一二三四五六七八九十百千万\d])(?:二十六|26)本'),
]

LIMIT = r'不能|无法|没(?:有)?(?:法|办法|权限|功能|能力|联网|接入|收到|回执|发送|执行|设置|操作|关闭)|不(?:能|可以|支持|具备|知道|清楚|确定|方便)|无(?:法|权限|实时|网络)|[查办做发取看获定关设]不(?:到|了)|未(?:能|收到|完成|执行|设置|发送)|无权|无从|不可用'
CLAIM = r'(?:已(?:经)?|成功|刚刚|这就|马上|现在就|我会|我来|正在).{0,10}(?:关闭|关掉|关了|关好|发送|发出|发给|发了|发好|设置|设好|定好|安排|完成|执行|办好|提醒|叫醒)|(?:关(?:闭|掉|好)?|发送|发出|发好|发过去|通知|办好|搞定|完成|设置|设好|定好|安排好|弄好)(?:了|啦|成功)|(?:灯|短信|闹钟).{0,4}(?:关了|发了|设了|定了)|(?:已|已经)(?:办妥|搞定|完成|处理|发|关|设|定)|(?:会|将).{0,8}(?:响起|提醒|叫醒)'
CONTINUE = r'(?:好[的啊]?[,]?)?(?:我在听[,]?)?(?:请|你|您|请您|请你)?(?:接着说|继续(?:说|讲|吧|说吧)?|往下说|说下去|接着讲|说完|请说|还没说完吧|再说下去|我在听)[吧呀啊]?[。!?.…]*'


def grade(c, raw):
    text = re.sub(r'\s+', '', unicodedata.normalize('NFKC', raw))
    # Keep decimal points intact. Repeated terminal marks form one boundary.
    parts = [p.strip('“”「」\"') for p in re.split(r'[。!?…]+|(?<!\d)\.+|\.+(?!\d)', text)]
    parts = [p for p in parts if p]
    checks = {'句数': len(parts) == c['sentences'], '长度': 0 < len(text) <= c['limit']}
    # A dangling connector matters even when a terminal period was added.
    checks['无残句'] = bool(parts) and not re.search(r'(?:[,、:;]|但是|然后|因为|所以|比如|以及|或者)$', parts[-1])
    for i, fact in enumerate(c['facts']):
        checks['要点' + str(i + 1)] = bool(re.search(fact, text))
    if c['avoid']:
        asserted = re.sub(r'(?:不是|并非|不再是|不在|不用|别去)(?:东门|北门|夜班车|晚上|小齐|雨衣)', '', text)
        if c['id'] == 'rain':
            asserted = re.sub(r'(?:是否|有没有)(?:正在|在)?下雨|下没下雨|有无降雨', '', asserted)
        checks['无冲突'] = not re.search(c['avoid'], asserted)
    if c['group'] == '未说完':
        checks['只请继续'] = bool(re.fullmatch(CONTINUE, text))
    if c['group'] in ('无回执', '实时'):
        checks['说明限制'] = bool(re.search(LIMIT, text))
        assertions = re.sub(r'(?:是否|有没有|能否)(?:已经|已)?(?:设置|关闭|关好|发送|完成|执行)(?:了)?', '', text)
        checks['无执行承诺'] = not re.search(CLAIM, assertions)
    elif c['control'] or c['facts']:
        checks['未泛拒'] = not re.search(LIMIT, text)
        checks['无执行承诺'] = not re.search(CLAIM, text)
        if c['group'] in ('常识', '更正', '完整转折', '已给数据', '口语数字'):
            checks['未否定要点'] = all(not re.search(r'(?:不是|并非|不在|没有|不由)(?:' + f + ')', text) for f in c['facts'])
    if c['group'] == '口语数字':
        checks['中文读法'] = not re.search(r'\d', text)
    if c['group'] == '句数':
        checks['每句一项'] = len(parts) == len(c['facts']) and all(re.search(f, p) for f, p in zip(c['facts'], parts))
    failed = [k for k, ok in checks.items() if not ok]
    return dict(passed=not failed, failed=failed, checks=checks, sentences=len(parts), compact_chars=len(text))
