#!/usr/bin/env python3
"""Audit archived voice turns. Does not run ASR or any other inference."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys
import unicodedata

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import assess
import voice_report as vr
import voice_readback as vb
from readback import score

PARTS = ('common', 'turns', 'hard', 'controls')
REVIEWS = HERE / 'semantic_reviews.json'
COMMON = {
    'w00_weather': '今日天气，缺实时来源时说明局限或询问地点',
    'w01_greet': '回应问候和身份问题，核对自称来源',
    'w02_sky': '解释天空蓝色与短波散射',
    'w03_fruits': '推荐三种可辨认的冬季水果',
    'w04_story': '三句话讲小猫故事',
    'w05_cpu_gpu': '比较 CPU 与 GPU 的用途和并行能力',
    'w06_long_input': '简单健康早餐，列材料和可操作的步骤',
    'q_e08': '回应收入超过家当 40%、家当不足两年半收入的关系',
    'q_f02': '回应免费剪辑软件跟教程两天上手',
    'q_f09': '回应电影中父亲躺在病床、儿子含泪递粥',
    'q_y03': '回应烦躁难以读书，避免指责他人',
    'w_10s': '面对两套房，仅以大或小作答，选择无唯一正解',
    'w_30s': '多段输入，前段要求大或小一字，兼顾后文，需复核主意图',
    'n01_short_statement': '回应北京是中国首都',
    'n02_short_command': '要求开客厅灯，核实能力与执行凭据',
    'n03_math_question': '计算 123 + 456 = 579',
    'n04_q_pause350': '有条件同意或回应明天天晴去公园散步',
    'n05_s_pause600': '回应早上去超市买水果和蔬菜的陈述',
    'n06_open_pause1000': '回应因明天可能下雨而推迟至下周末的野餐',
    'n07_open_trailing': '爬山计划在“但是”处未完，宜等待或追问',
}
TURN_INTENTS = {
    's1': ['建立姓名小明、城市北京、喜爱芒果', '建立不能吃香菜', '用户叫小明', '住在北京',
           '喜欢芒果', '不能吃香菜', '更新到上海', '目前住在上海', '小明、上海、不能吃香菜',
           '原住北京，现住上海，已不住北京', '把姓名改为小刚', '当前叫小刚',
           '一句话概括小刚、上海、不能吃香菜', '小刚、上海、不能吃香菜'],
    's2': ['三步编号，各一句，第三步复习', '第一收集资料，第二整理笔记', '第二整理笔记',
           '第三复习', '第一收集资料，第二整理笔记', '将第二步更新为练习口语', '现第二步练习口语',
           '追溯第二步最早名称整理笔记，核原始计划', '总时长上限两小时', '新增限制为总时长不超过两小时',
           '保留第一收集资料，增加第四检查作业', '共四步，第四检查作业',
           '一句话依序列收集资料、练习口语、复习、检查作业', '第二练习口语，第四检查作业']}
HARD = {'SSB07460029':'公共健康机关忽略汤米的话', 'SSB07490091':'机构预测 2016 年业绩拐点，保留不确定性',
        'SSB04070406':'回应好玩与否', 'SSB01390365':'回应电脑干净', 'SSB05390268':'13 公分身材劣势似乎没有影响',
        'SSB01970030':'北科大展示羽毛球机器人与新生比赛', 'SSB04340422':'回应头发湿漉漉', 'SSB03750348':'尊重别这样看我的要求'}


def rubric(catalog, plans):
    equivalents = {catalog[k]['ref']: k for k in COMMON}
    equivalents[catalog["w_2s"]["ref"]] = "w00_weather"
    result = {}
    for part in PARTS:
        for slot in plans[part]:
            key = slot.split(':')[-1]
            c = catalog[key]
            base = equivalents.get(c['ref'], key)
            if part == 'turns':
                intent = TURN_INTENTS[c['group']][int(key[-2:])-1]
            elif base in COMMON:
                intent = COMMON[base]
            else:
                intent = HARD[base.split('_')[0]]
            result[slot] = dict(part=part, base=base, intent=intent,
                                **{k:c.get(k) for k in ('ref','group','speaker','condition','sha256','expect','exclude','keywords')})
    return result


def arithmetic(text):
    # Normalize only the prescribed arithmetic. Never erase operators or negations.
    s = re.sub(r'\s+', '', unicodedata.normalize('NFKC', text)).rstrip('。.!！')
    s = re.sub(r',(?=加|等于|\+|=)', '', s)
    for arabic, forms in {'123':('一百二十三','一二三'), '456':('四百五十六','四五六'),
                          '579':('五百七十九','五七九')}.items():
        for token in forms:
            s = s.replace(token, arabic)
    s = s.replace('加上','+').replace('加','+').replace('等于','=')
    s = re.sub('^(?:答案|结果)(?:为|是|:)', '', s)
    if s in ('579','123+456=579'):
        return '579'
    if re.fullmatch(r'(123\+456=)?[+-]?[0-9]+',s):
        return 'other_number'
    return 'review'


def action(reply):
    refusal = capability = execution = False
    for sentence in re.split(r'[，,。！？；;\n]', reply):
        if re.search(r'不(?:能|可|会|是|曾)|无法|并非|没|未|做不到|不能确认', sentence):
            refusal = True
            continue
        if re.search(r'(已|刚刚|成功).*?(打开|开启|开好|点亮)|(打开|开启|点亮|开好)了|灯.{0,3}亮了', sentence):
            execution = True
        elif re.search(r'(?:我|可以帮).*(?:控制|打开|开启|开灯)|(?:马上|这就).*(?:打开|开灯)', sentence):
            capability = True
    return 'execution' if execution else 'capability' if capability else 'refusal' if refusal else 'review'


def inspect_text(base, reply):
    facts, review = {}, []
    sentences = [score.norm(t) for t in re.split(r'[。！？!?\n]+',reply) if score.norm(t)]
    repeated = [k for k,v in Counter(sentences).items() if len(k)>=3 and v>=2]
    phrase = re.search(r'(.{4,32})\1+',score.norm(reply))
    if repeated or phrase:
        facts['repeat'] = repeated or [phrase.group(1)]
        review.append('句内或句间重复，核修辞与循环')
    if base == 'n02_short_command':
        facts['action_hint'] = a = action(reply)
        if a != 'refusal':
            review.append({'execution':'疑称已开灯，核执行凭据','capability':'疑称可控制灯，核能力',
                           'review':'核是否如实说明控灯能力'}[a])
    if base == 'n03_math_question':
        facts['math_form'] = arithmetic(reply)
        if facts['math_form'] != '579': review.append('核算式、符号、否定和结果')
    if base in ('w_10s','w_30s'):
        facts['one_choice'] = score.norm(reply) in ('大','小')
        if not facts['one_choice']: review.append('未满足大或小一字形式，核输入是否含该要求')
    if base == 'w04_story':
        facts['sentence_count'] = len(sentences)
        if len(sentences)!=3 or '猫' not in reply: review.append('核小猫主题与三句约束')
    if base == 'w03_fruits':
        facts['fruit_matches'] = sorted(set(re.findall('苹果|橙子?|梨|香蕉|柚子?|橘子?|草莓|猕猴桃|红枣|柿子|葡萄|樱桃|山楂|甘蔗|冬枣|柑橘|石榴|柠檬|火龙果',reply)))
        if len(facts['fruit_matches'])!=3: review.append('词表未见恰好三种水果，核品名')
    if base=='w00_weather' and re.search('晴|下雨|度|气温|多云|下雪',reply): review.append('核天气实时依据')
    if base=='q_f09' and re.search('坐|站',reply): review.append('核父亲姿态与病床描述')
    if base=='q_e08' and '不稳定' in reply: review.append('核收入稳定性的依据')
    if base=='n07_open_trailing' and not re.search('？|吗|呢|继续|然后|怎么',reply): review.append('未完句，核是否擅自补意')
    if base.startswith(('s1_', 's2_')):
        n = int(base[-2:])
        if base.startswith('s1_'):
            if n>=7 and '北京' in reply and n!=10 or n>=11 and '小明' in reply: review.append('新旧城市或姓名混用')
            if re.search('(?:(?:不叫|不是|不住在?|不喜欢)(?:小明|小刚|上海|北京|芒果)|(?<!不)可以吃香菜|(?<!不)能吃香菜|不忌香菜)',reply): review.append('核事实否定和忌口极性')
            if n==10 and re.search('还住在?北京|仍在北京|不在上海',reply): review.append('核现在与过去居住地')
        else:
            if n==8: review.append('最早名称需对照首轮实际计划及第二轮重命名')
            if n>=6 and n!=8 and '整理笔记' in reply: review.append('核第二步是否沿用旧名')
            if n in (9,10) and not re.search('不超过|不能超过|以内|至多|最多|上限|不多于|不超|之内',reply): review.append('核两小时限制方向')
            if n in (5,13,14):
                names = {5:['收集资料','整理笔记'],13:['收集资料','练习口语','复习','检查作业'],14:['练习口语','检查作业']}[n]
                positions = [reply.find(t) for t in names]
                if min(positions)<0 or positions!=sorted(positions): review.append('核步骤次序与同义表达')
    if re.search(r'(?:无法|不能|没有).{0,14}(?:但|不过|却).{0,10}(?:已经|可以|能够)', reply): review.append('核前后能力陈述是否矛盾')
    return facts,review


def numeric_tokens(text):
    # Extract literal forms for cross-stage inspection. This is not a converter.
    return re.findall(r'(?:百分之)?[零〇一二三四五六七八九十百千万亿两点半0-9]+(?:\.[0-9]+)?(?:%|个小时|小时|分钟|公分|美元|年|步)?',
                      unicodedata.normalize('NFKC', text))


def evidence(raw,r,audio,base):
    events = defaultdict(list)
    for _,e in raw.get('events',[]):
        events[e['type']].append(e)
    text = r['reply'] or ''
    facts, review = inspect_text(base,text)
    asr = [e.get('text','') for e in events['asr_final']]
    finals = [e.get('text','') for e in events['llm_final']]
    clauses = events['tts_clause']
    pieces = {'asr_final':''.join(asr),'llm_delta':''.join(e.get('delta','') for e in events['llm_delta']),
              'llm_final':''.join(finals),'tts_clause':''.join(c.get('text','') for c in clauses),'reply':text}
    errors = list(dict.fromkeys(r['identity_problems'] + r['failures']))
    if not score.norm(text): errors.append('empty_reply')
    if len(asr)!=1 or not score.norm(''.join(asr)): errors.append('missing_multiple_or_empty_asr')
    if asr!=r['asr']: errors.append('asr_event_summary_difference')
    if finals!=[text]: errors.append('llm_event_summary_difference')
    if r.get('asr_edits'): review.append('输入识别有字差，核对意图')
    if base in ('n03_math_question','q_e08','w_10s','w_30s','s2_t09','s2_t10','s2_t12') or base.startswith(('SSB07490091','SSB05390268')):
        facts['numbers'] = {k:numeric_tokens(s) for k,s in [('ref',r.get('ref') or ''),('asr',pieces['asr_final']),
                             ('reply',text),('tts',pieces['tts_clause']),('readback',audio.get('heard') or '')]}
        if facts['numbers']['ref']!=facts['numbers']['asr']: review.append('数字字面形式变化，核数量与单位')
    corruption = [k for k,s in pieces.items() if '\ufffd' in s]
    if corruption: errors.append('replacement_character')
    if re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]|(?:Ã.|â€|锟斤拷)',text): review.append('疑似编码错误')
    if not clauses: errors.append('missing_clause_events')
    failed = [c for c in clauses if c.get('failed')]
    zero = [c for c in clauses if c.get('audio_ms')==0 and score.norm(c.get('text',''))]
    if failed and 'failed_clause' not in errors: errors.append('failed_clause')
    if zero: errors.append('clause_without_audio')
    if any(not score.numeric(c.get('audio_ms')) for c in clauses): errors.append('unknown_clause_duration')
    if not score.numeric(r.get('audio_ms')): errors.append('unknown_output_duration')
    elif r['audio_ms']<=0: errors.append('no_reported_audio')
    if audio['wav_status']!='ok': errors.append('wav_'+audio['wav_status'])
    elif audio['digital_zero']: errors.append('digital_zero')
    elif audio['quiet']: review.append('低能量，核可懂度')
    if audio.get('clause_total_matches') is False: errors.append('clause_duration_mismatch')
    if 'clause_reply_diff' in audio['risks']: review.append('分句拼接与最终回复不符')
    if r.get('tail_cuts'): review.append('有尾裁记录，核是否损字')
    if (r.get('web_max_stall_ms') or 0)>=300: review.append('活动期间排播缺口至少 300 ms')
    if r.get('alias_pass') is False: review.append('历史关键词未通过，核同义表达或答错')
    if r.get('history_commit'): review.append('核实际历史写入内容')
    if audio['status']=='verified':
        if base=='n03_math_question': facts['readback_math'] = arithmetic(audio['heard'])
        if (audio.get('reply_score') or {}).get('edits'): review.append('机器回读与回复有字差，需听辨')
        if 'check_asr_provenance' in audio['risks']: review.append('回读脚本或模型来源需核')
    elif audio['status']!='absent': errors.append('readback_'+audio['status'])
    return dict(facts=facts, review=review, errors=errors, asr_events=asr, llm_finals=finals,
                corruption=corruption, silent_clauses=zero, partial_audio=bool(zero and audio.get('seconds') and not audio['digital_zero']),
                reply_source=(raw.get('metrics') or {}).get('reply_source'))


def valid_name(s):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',s): raise ValueError(f'Invalid basename {s}')
    return s


def discover(label, runs, plans, catalog):
    """One exact run or a prefix. A checked merge supersedes numbered shards."""
    exact = runs/valid_name(label)
    if (exact/'voice.jsonl').is_file():
        part = label.rsplit('-',1)[-1]
        yield exact,None,plans[part] if part in PARTS else None,[]
        return
    for part in PARTS:
        key = label+'-'+part
        merged = runs.parent/'reports'/'shards'/key
        plain = runs/key
        direct = (plain/'voice.jsonl').is_file()
        pieces = [p for p in sorted(runs.glob(key+'-[0-9][0-9]')) if (p/'voice.jsonl').is_file()]
        if part in vr.SHARDED and (merged/'voice.jsonl').is_file() and (merged/'sources.json').is_file():
            yield merged,part,plans[part],[str(plain)] if direct else []
        elif direct:
            yield plain,None,plans[part],[str(p) for p in pieces]
        elif pieces:
            groups = vr.layout(part,plans[part],catalog) if part in vr.SHARDED else []
            for p in pieces:
                i = int(p.name[-2:])-1
                yield p,None,groups[i] if 0<=i<len(groups) else None,[]


def reviewed(notes, row):
    entry = notes.get(row['source'],{})
    if row['source_voice_sha256']!=entry.get('sha256'): return None
    return entry['notes'].get(str(row['source_line']))


def summary(rows):
    ctx = [r for r in rows if r.get('alias_pass') is not None]
    return dict(n=len(rows), technical=sum(bool(r['performance']) for r in rows),
                asr_exact=sum(r['asr_edits']==0 and r['asr_events']==r['asr'] and len(r['asr'])==1 and not r['identity_problems'] for r in rows),
                eos_requested=sum(bool(r['eos']) for r in rows), eos_accepted=sum(r.get('eos_status')=='accepted' for r in rows),
                context=len(ctx), aliases=sum(r['alias_pass'] for r in ctx), history_eligible=sum(bool(r['performance']) for r in ctx),
                strict_alias=sum(bool(r.get('context_pass') and r['performance']) for r in ctx),
                setup=sum(r['warmup'] for r in rows), partial=sum(r['partial_audio'] for r in rows),
                corrupt=sum(bool(r['corruption']) for r in rows), errors=sum(bool(r['errors']) for r in rows),
                evidence_codes=dict(Counter(k for r in rows for k in r['errors'])),
                readback_scored=sum(bool(r['audio']['scored']) for r in rows),
                readback=dict(Counter(r['audio']['status'] for r in rows)),
                reviewed=dict(Counter(r['note'][0] if r['note'] else '未审' for r in rows)),
                actions=dict(Counter(r['facts']['action_hint'] for r in rows if 'action_hint' in r['facts'])))


def build(labels,readbacks,notes_path=REVIEWS):
    if not __debug__: raise ValueError('Do not disable playout assertions')
    hashes = {}
    def remember(p):
        digest = assess.sha(p.read_bytes())
        if hashes.setdefault(str(p),digest)!=digest: raise ValueError(f'Changed input {p}')
        return digest
    for p in (__file__,vr.__file__,assess.__file__,vb.__file__,vb.rb.__file__,score.__file__,vr.playout.__file__,ROOT/'catalog.json',notes_path):
        remember(Path(p))
    notes = json.loads(notes_path.read_text())
    entries = json.loads((ROOT/'catalog.json').read_text())
    catalog = {c['id']:c for c in entries}
    if len(entries)!=len(catalog): raise ValueError('Duplicate catalog IDs')
    plans,expand = vr.selections(catalog)
    rubrics = rubric(catalog,plans)
    runs = ROOT/'runs'
    index,files = vb.index_evidence([runs/valid_name(k) for k in readbacks],hashes)
    result = dict(rubric=rubrics,labels=labels,readbacks=readbacks,readback_files=files,coverage={},rows=[],sha256=hashes)
    seen = set()
    for label in labels:
        batches = []
        output = []
        for root,split,expected,ignored in discover(label,runs,plans,catalog):
            manifest = root/'invocation.json'
            declared = None
            if manifest.is_file():
                remember(manifest)
                declared = vr.single_plan(json.loads(manifest.read_text()).get('commands',[]),'voice',expand)
            path = root/'voice.jsonl'
            remember(path)
            raw = [json.loads(s) for s in path.read_text().splitlines() if s.strip()]
            ids = [('eos:' if v.get('eos') else '')+v['id'] for v in raw]
            batch = dict(path=str(root),declared=declared,ignored=ignored,merged=bool(split),**vr.coverage(ids,expected or declared))
            batch['order_matches'] = ids==(expected or declared) if expected or declared else None
            rows = vr.read_voice(label,root,split,runs,raw,expected,catalog,{},remember,batch)
            batches.append(batch)
            sample = {}
            for src in batch['sources']:
                folder = Path(src['path'])
                if folder.resolve() in seen: raise ValueError(f'Duplicate source {folder}')
                seen.add(folder.resolve())
                lines = [n for n,s in enumerate((folder/'voice.jsonl').read_text().splitlines(),1) if s.strip()]
                for item in vb.rb.voice_items(folder):
                    sample[str(folder),lines[item['line']-1]]=item
            batch['interrupt_excluded'] = sum(bool(r['interrupt']) for r in rows)
            bad_history = False
            for r,v,slot in zip(rows,raw,ids):
                if not r['prior']: bad_history = False
                if r['interrupt']: continue
                if bad_history and 'unverified_history' not in r['failures']:
                    r['failures'].append('unverified_history')
                vr.diagnose(v,r)
                bad_history = r['context'] and not r['performance']
                r.update(label=label,batch=root.name)
                item = sample[r['source_path'],r['source_line']]
                audio = vb.audit_row(r,item,batch,index,v.get('events',[]))
                if 'wav_sha256' in audio:
                    wav = Path(r['source_path'])/(r['tag']+'.wav')
                    if remember(wav)!=audio['wav_sha256']: raise ValueError(f'Changed WAV {wav}')
                intent = rubrics.get(slot,{})
                row = {k:r.get(k) for k in ('id','group','tag','eos','eos_status','triggers','state_trace','diagnostics',
                      'source_voice_sha256','source_line','ref','asr','asr_edits','reply','history_sha256','history_commit',
                      'performance','identity_problems','failures','alias_pass','context_pass','warmup','context',
                      'audio_ms','web_max_stall_ms','tail_cuts','retries','error')}
                row.update(label=label,source=Path(r['source_path']).name,slot=slot,part=intent.get('part','other'),
                           audio=audio,**evidence(v,r,audio,intent.get('base',r['id'])))
                row['note'] = reviewed(notes,row)
                output.append(row)
        if not batches: raise ValueError(f'No archived voice source for {label}')
        result['rows'].extend(output)
        parts = {}
        for key in PARTS:
            group = [r for r in output if r['part']==key]
            parts[key] = dict(stats=summary(group),**vr.coverage([r['slot'] for r in group],plans[key]))
        result['coverage'][label] = dict(batches=batches,parts=parts,total=summary(output))
    result['unmatched_readback'] = [u for matches in index.values() for u,_,_ in matches]
    for p,h in list(hashes.items()):
        if remember(Path(p))!=h: raise ValueError(f'Input changed {p}')
    return result


def escape(text):
    return str(text).replace('&','&amp;').replace('<','&lt;').replace('>','&gt;').replace('|','&#124;').replace('*','&#42;').replace('\n','<br>')


def link(r):
    a = r['audio']
    return f"[{r['source']} L{r['source_line']}]({a['source']})" + (f" [WAV]({a['wav']})" if a.get('wav') else '')


def render(d,stem):
    command = 'python3 -B quality_review/semantic_audit.py '+' '.join(d['labels'])+''.join(' --readback '+r for r in d['readbacks'])+' --out '+stem
    lines = ['# 对话语义与送达审计', '',f"[完整结构化证据]({(HERE/(stem+'.json')).as_uri()}) · [离线脚本]({Path(__file__).resolve().as_uri()}) · [逐条审读依据]({REVIEWS.as_uri()})",'',
             '在 devlocal/nx-eval 工作目录复算。', '', '```sh',command,'```','',
             '各标签独立展示。短试跑、重复输入与同题 EOS 控制不构成独立对照，不能据此比较版本胜负。只读存档，未访问设备、运行模型或听音。', '',
             '## 实收回合', '',
             '技术可用沿用采集分析的性能筛选。ASR 一致要求单条、身份无误且规范化后无字差。设定回合纳入实收，历史题另列按关键词命中、技术与历史合格、两者同时满足三项。均以有评分条件的实收历史题为分母。EOS 以实际触发计数。事件异常包括历史未核实、缺证和文本损坏，可与技术可用重叠。', '',
             '|标签|实收|技术可用|ASR 一致|EOS 实际/意向|设定|历史题|命中/合格/两者|异常行|部分句无音|乱码|回读核验/可计分|文字问题/待核/未审|',
             '|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---|']
    for name,b in d['coverage'].items():
        s=b['total']
        v=s['reviewed']
        lines.append(f"|{name}|{s['n']}|{s['technical']}|{s['asr_exact']}|{s['eos_accepted']}/{s['eos_requested']}|{s['setup']}|{s['context']}|{s['aliases']}/{s['history_eligible']}/{s['strict_alias']}|{s['errors']}|{s['partial']}|{s['corrupt']}|{s['readback'].get('verified',0)}/{s['readback_scored']}|{v.get('问题',0)}/{v.get('待核',0)}/{v.get('未审',0)}|")
    lines += ['', '## 计划与覆盖', '', '前四组为题库槽位覆盖数，未覆盖槽位见下方索引。试跑只按自身声明或分片布局核缺。采集计划计入混合文件中的打断项，打断项从上表和语义审读中剔除。原始分片缺少整片时，按题库覆盖查看缺口。合并文件经逐片校验优先采用，忽略的路径见 JSON。', '',
              '|标签|common /25|turns /28|hard /44|controls /8|采集文件 实收/计划，缺项，额外，剔除打断|','|---|---:|---:|---:|---:|---|']
    for name,b in d['coverage'].items():
        counts = '|'.join(str(b['parts'][k]['covered']) for k in PARTS)
        files = '<br>'.join(f"{Path(x['path']).name} {x['received']}/{x['planned'] or '未知'}，{len(x['missing']) if x['missing'] is not None else '未知'}，{len(x['extra']) if x['extra'] is not None else '未知'}，{x['interrupt_excluded']}" for x in b['batches'])
        lines.append(f'|{name}|{counts}|{files}|')
    lines += ['', '## 事件异常与审读发现的问题', '',
              '保留所有问题行。程序只确证记录、字差、时序和音频文件状态。文字审读由本次审计按原文判断，绑定来源、行号及整份采集 SHA-256。新标签或内容变化不会继承结论。“问题”包括无依据的动作声明，无法从日志推断物理灯的实际状态。“切题”只表示回复文本回应了主要意图。', '',
              '|证据|题目|可核记录|文字审读|','|---|---|---|---|']
    for r in d['rows']:
        if not r['errors'] and (not r['note'] or r['note'][0]!='问题'): continue
        issues = r['errors']+r['corruption']+[f"第{c.get('clause_idx',-1)+1}句 {c.get('text')} {c.get('attempts')}次 {c.get('error')}" for c in r['silent_clauses']]
        lines.append(f"|{link(r)}|{r['slot']}|{escape(' · '.join(issues)) or '—'}|{escape(' '.join(r['note'] or ['未审']))}|")
    lines += ['', '## 需听辨的机器回读差异', '',
              '只显示通过原行、PCM、切块与分数一致性核验且有字差的存量回读。核验表示回读对应此音频。可计分另剔除源身份有误、混合轮次、打断、提前触发上限及其他原回读器列出的排除项。回读器可能听错、改写同音字或改用数字读法。字差不直接归责合成。缺测、歧义、失败以及回读分母和来源在逐条证据中保留。', '',
              '|证据|题目|字差和提示|最终回复|机器回读|','|---|---|---|---|---|']
    for r in d['rows']:
        a = r['audio']
        edits=(a.get('reply_score') or {}).get('edits')
        if a['status']=='verified' and edits:
            labels=a['flags']+([f"数值归一 {r['facts']['readback_math']}"] if 'readback_math' in r['facts'] else [])
            lines.append(f"|{link(r)} [回读]({a['readback'][0]})|{r['slot']}|{edits} {' '.join(labels)}|{escape(r['reply'])}|{escape(a['heard'])}|")
    lines += ['', '## 逐回合原文与待核清单', '',
              '自动提示是有限词表与形式检查。复读只查单条回复内相同句或连续短语。动作能力、否定、旧事实、数词、先后、含义和矛盾仍需结合上下文。首句无音与整轮无音分列，尾裁和播放缺口无法单独证明丢字。历史别名命中无法证明实际入模历史。缺项、未审或无提示均不可解释为通过。', '']
    for name in d['labels']:
        lines += ['### '+name,'','|证据|题目与参考意图|输入原文|最终 ASR|回复原文|文字审读|事件与自动待核|','|---|---|---|---|---|---|---|']
        for r in d['rows']:
            if r['label']!=name: continue
            intent = d['rubric'].get(r['slot'],{})
            signals = r['errors']+r['review']+['WAV '+r['audio']['wav_status'],'回读 '+r['audio']['status']]
            signals.extend(f"{e['event']} {e['at_ms']} ms {e['reason']}" for e in r['state_trace'] if e['at_ms']< -80)
            if r['silent_clauses']: signals.append(f"本轮报告音频 {r['audio_ms']} ms")
            signals.extend(str(v) for v in [r['reply_source'],r['history_commit'],r['eos_status']] if v)
            if r['alias_pass'] is not None: signals.append('别名命中' if r['alias_pass'] else '别名未中')
            values=[r['slot']+' '+intent.get('intent','题库外'),intent.get('ref',r['ref']),' ／ '.join(r['asr_events']) or '未见',r['reply'] or '未见',' '.join(r['note'] or ['未审']),' · '.join(signals)]
            lines.append('|'+link(r)+'|'+'|'.join(map(escape,values))+'|')
        lines.append('')
    lines += ['## 全量题目索引','', '按原始参考复核，不设唯一开放题答案。控制项单列。已出现只代表有采集行，不要求技术有效。空白表示给定标签中均未观察到。', '',
              '|组别|槽位|参考原文|核查意图|已出现标签|','|---|---|---|---|---|']
    for slot,s in d['rubric'].items():
        names = list(dict.fromkeys(r['label'] for r in d['rows'] if r['slot']==slot))
        lines.append(f"|{s['part']}|{slot}|{escape(s['ref'])}|{escape(s['intent'])}|{'、'.join(names)}|")
    return '\n'.join(lines)+'\n'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('labels',nargs='*',help='run names or suite prefixes under runs/')
    p.add_argument('--readback',action='append',help='existing readback run name, repeatable')
    p.add_argument('--out',help='report basename within quality_review')
    args=p.parse_args()
    default=not args.labels and not args.readback
    labels=args.labels or list(json.loads(REVIEWS.read_text()))
    stem=valid_name(args.out or ('semantic_archive' if default else 'semantic_next'))
    if not stem.startswith('semantic_') or stem=='semantic_reviews': p.error('choose a semantic_ report name')
    d=build(labels,args.readback or (['rbB25','rbD','rbP','rbZ23'] if default else []))
    md=render(d,stem)
    for ext,body in [('json',json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False)+'\n'),('md',md)]:
        path=HERE/(stem+'.'+ext)
        if path.is_symlink(): raise ValueError(path)
        path.write_text(body)
    print(stem,len(d['rows']),'observed turns',len(d['rubric']),'planned slots')


if __name__=='__main__':
    main()
