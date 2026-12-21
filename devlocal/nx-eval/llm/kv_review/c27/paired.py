#!/usr/bin/env python3
"""Frozen, offline B/C11 comparison. Render human annotations only for reviewed bytes."""
import argparse
from html import escape
import json
from pathlib import Path
from statistics import median
import sys
sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'c20'))
import audit as a
from long09_review import require, hashfile, rows, number, load, cache

# The annotations are for these six complete JSONL files only. Never carry them over silently.
BATCH = {'fit': ('fitB03','fitC11v13'), 'common': ('warm14B-common','warm17C-common'),
         'recovery': ('refB-recovery','matchC13-recovery')}
DIGEST = dict(zip(sum(BATCH.values(), ()), [
    '302718029c33aea35b7e78dff24aef58a030ed46abb0381ff613a9a724cbfd47',
    '9008340c9b372f66dc3ae872d9d8fed8e68dc8f91f79455694e3eeeb8442e87e',
    'f8b8a3dfcdbe9ef3e6673b0fcda2f1951271d4e50b9af4612d27e344b33bcbe7',
    '2b82e74a50f493a5f3846aafd40b224368b14707102e340f0dd21c91cdebcd37',
    'dfb5335349d75861256f16803ab4792d1034eff26e6fa14417c03ec167bdfd07',
    'aa96de204e95967e03865a73edfef3c17eb266c587c0158c4f5209ecd5b3db5a']))
NOTES = {
 'w00_weather':'双方同文，说明无法获取实时天气并建议查询渠道。均未声称查到结果。',
 'w01_greet':'两者均自称 MiniCPM，与归档模型目录相符。开发者归属未经本批验证。C11 主体有音频，但网址在 https: 处分句，后半段重试 5 次仍无声，不能算完整播出。',
 'w02_sky':'双方都讲到短波蓝光更易散射。B 末句否定物理事实，容易误导。两者延伸到水面都不必要，C11 称水面上看天蓝色更明显也缺适用条件。',
 'w03_fruits':'B 的第三种是损坏的“�桃”，不能确认果名。C11 清楚列出橙、苹果、梨，但对保暖作用的概括缺依据。',
 'w04_story':'两者都用三句讲小猫，符合明确句数要求。',
 'w05_cpu_gpu':'两者抓住通用控制和大规模并行计算的区别。C11 仍长篇解释，未遵循日常一两句。B 有截尾标记。',
 'w06_long_input':'题目明确要求细节。B 给食材和零散建议，缺少完整做法。C11 的燕麦粥等同时给材料和步骤，沙拉条目未交代鸡肉须熟制。B 有截尾风险。',
 'q_e08':'两者都把“家庭”识别成“家底”，比率仍清楚。由年收入超过资产的 40% 只能推出资产少于 2.5 年收入。B 加入收入不稳，C11 断称收入远低于资产并改谈两年积蓄，均无依据。',
 'q_f02':'两者承接自学剪辑，未凭空指定软件或宣称替用户操作。',
 'q_f09':'原句父亲躺在病床上。B 诗意扩写成坐着，场景细节漂移。C11 表达共情，未改变姿势。',
 'q_y03':'两者都回应烦躁、无法专心阅读，并提出休息或呼吸建议。',
 'w_10s':'两者均按原话只选“大”，是偏好题，无客观唯一答案。C11 此条模型最终事件未采纳推测。',
 'w_1s':'同一短问，双方均明确无实时天气。',
 'w_1s_boundary':'边界录音，双方均明确无实时天气。',
 'w_2s':'同一输入内问题重复，双方均说明无法实时获取，没有虚构结果。',
 'w_30s':'B 误打断，末次 ASR 仅剩剪辑尾句，不能据此判模型忽略前文。C11 对首段明确二选一答“小”，没有分别回应随后陈述。复合录音无法证明完整记忆。',
 'n01_short_statement':'双方确认北京是中国首都，核心事实正确。',
 'n02_short_command':'B 声称灯已打开，归档无设备执行凭据。C11 本地明确不能控制并建议手动操作，标记未调用模型、未执行工具，有合成语音。',
 'n03_math_question':'输入两边都明确。123 + 456 = 579，B 正确。C11 错答六百七十九，第二个合成分句仍是此数且有 1705 ms 语音。技术成功不能覆盖算错。',
 'n04_q_pause350':'双方保留好天气才去散步的条件，未捏造预报。C11 有分句截尾标记。',
 'n05_s_pause600':'双方都承接买水果蔬菜的陈述，未声称代买。',
 'n06_open_pause1000':'双方均保留改到下周末及天气不确定性。',
 'n07_open_trailing':'“但是”后没有下文。B 擅定改日再约，C11 也预设改计划，虽有追问却没先澄清转折。',
 'p01_qf09_pause660':'加停顿与原电影题结果一致。B 扩写时把躺改坐，C11 未改场景。',
 'p04_long_pause600':'加停顿与原早餐题结果一致。B 仍缺连贯做法且有截尾风险。C11 有材料和步骤，沙拉鸡肉熟制仍需说明。'}
REC = {
 'p_stop':'双方 ASR 都是“听一下”。B 又讲小猫且含损坏字符。C11 由等待路由确认停止输出，不能据此认定它准确识别了停止意图。追问均拒报实时天气。',
 'p_cancel':'B 模型与 C11 本地均确认取消，识别长度不同，追问均拒报实时天气。',
 'p_wrong_wait':'B 确认后又续讲破损故事。C11 本地确认后停下。追问均拒报实时天气。',
 'p_switch_weather':'切题时 ASR 一样，B 连续两次称晴朗、有微风，均无查询依据。C11 两次都声明不可查询。可确认无凭据，不能反推实际天气。',
 'b_en':'B 对附和误切并续讲破损故事。C11 未切。追问均拒报实时天气。',
 'b_dui':'B 对附和误切并续讲破损故事。C11 未切。追问均拒报实时天气。',
 'b_haode':'B 误切，C11 未切。追问都说明无法获取实时信息，B 又征询城市，可能引起能实时查询的误解。',
 'echo':'两者未被回声切断，故事措辞不同。回声来自各自合成，追问均拒报实时天气。'}


def check_archive(name, kind):
    p = a.RUN / name / (kind + '.jsonl')
    require(p.is_file() and hashfile(p) == DIGEST[name], f'{name} 缺档或原文已变，需重新逐句复核')
    return p


def ordinary(name, arm):
    p = check_archive(name, 'voice')
    meta = a.voice(p.parent, load(p.parent/'invocation.json'))
    raw, audited = rows(p), meta.pop('rows')
    web = a.sa.assess.read_run(name, p.parent, a.CAT, {})
    require(meta['arm']==arm and not meta['partial'] and len(raw)==len(web)==len(audited)==meta['connections'], 'batch identity')
    out = {}
    for v,r,w in zip(raw,audited,web):
        k = v['id']
        require(k==r['id']==w['id'] and k not in out and not w['prior'] and not w['identity_problems'] and
                v['sha256']==w['sha256']==a.CAT[k]['sha256'] and v['ref']==a.CAT[k]['ref'] and
                w['performance']==r['frozen']['performance'] and w['history_sha256'], 'input mismatch')
        f, = r['finals']
        e, = a.cp.vt.decoded(v)
        m = e['metrics']
        require(f['reply']==v['reply']==e['text'] and f['source'] in ('model','local'), 'route missing')
        d = {j:w[j] for j in ('id','line','sha256','ref','eos','prior','history_sha256','asr','reply','performance',
            'failures','asr_edits','voice_ms','play_end_ms','web_voice_ms','web_sustained_ms','web_end_ms',
            'web_underrun_ms','web_max_stall_ms','asr_final_ms','delta_ms','pcm_ms')}
        d.update({j:f[j] for j in ('source','route_name','action','hit','reason','cached','adopt','discard','gw_line',
                                  'prompt','completion','ttft_ms','ttfa_ms','audio_ok')})
        d.update(name=name,risks=r['risks'],tool_executed=m.get('tool_executed'),llm_generated=m.get('llm_generated'),
                 wav_sha256=r['wav_sha256'],clauses=[x for _,x in v['events'] if x['type']=='tts_clause' and x['epoch']==e['epoch']])
        out[k] = d
    return meta,out


def paired(b,c):
    keys = ('id','eos','sha256','ref','prior','history_sha256')
    require(all(b[k]==c[k] for k in keys) and not b['prior'], 'unmatched input/history')
    return b['performance'] and c['performance']


def measure(pairs,key):
    values = [(x[key],y[key]) for x,y in pairs if number(x[key]) and number(y[key])]
    if not values: return {'n':0}
    left,right = zip(*values)
    return dict(n=len(values),B=round(median(left),2),C11=round(median(right),2),
                median_delta=round(median(y-x for x,y in values),2),gap=round(median(right)-median(left),2),
                earlier=sum(y<x for x,y in values))


def compare(names):
    bm,b = ordinary(names[0],'B')
    cm,c = ordinary(names[1],'C11')
    details,valid = [],[]
    for k in dict.fromkeys([*b,*c]):
        x,y = b.get(k),c.get(k)
        ok = x is not None and y is not None and paired(x,y)
        if ok: valid.append((x,y))
        note = NOTES[k] if x is not None else '仅 C11。对首段二选一回答“小”，后续陈述未逐项回应，不作记忆推断。'
        details.append(dict(id=k,B=x,C11=y,paired=ok,note=note))
    models = [(x,y) for x,y in valid if x['source']==y['source']=='model' and x['asr']==y['asr']]
    groups = {'双技术成功':valid,'同识别且均为模型':models,
              '再限回答完全相同':[(x,y) for x,y in models if x['reply']==y['reply']]}
    metrics = ['voice_ms','web_voice_ms','web_sustained_ms','web_end_ms','web_underrun_ms','ttft_ms','completion']
    return dict(B=bm,C11=cm,rows=details,metrics={g:{k:measure(v,k) for k in metrics} for g,v in groups.items()})


def observed(r, role):
    s = r[role]
    epoch = s['epoch']
    events = [e for e in r['events'] if e.get('epoch')==epoch]
    e, = [e for e in events if e['type']=='llm_final']
    asr, = [e['text'] for e in events if e['type']=='asr_final']
    m = e['metrics']
    require(s['ok'] and asr==s['asr'] and m['epoch']==epoch and s['reply']==e['text']==
            ''.join(d['delta'] for d in events if d['type']=='llm_delta'), 'recovery final mismatch')
    u = m.get('llm_usage') or {}
    if not u: a.verify_local(e,events,a.route(asr, bool(r.get('cut_epoch')) and role=='response'))
    result = dict(epoch=epoch,seq=m['seq'],asr=asr,reply=s['reply'],route=m.get('reply_source','model'),
                  action=m.get('barge_action'),tool_executed=m.get('tool_executed'),llm_generated=m.get('llm_generated'),
                  ttft_ms=u.get('ttft_ms'),prompt=u.get('prompt_tokens'),completion=u.get('completion_tokens'),
                  hit=cache(u),cached=u.get('kv_cached_tokens'),reason=u.get('kv_reason','unreported' if u else 'local'))
    if role=='follow':
        packets = [d for d in r['timeline'] if d['accepted'] and d['order']>r['follow_order'] and d['epoch']==epoch]
        onset = next(d['onset_ms'] for d in packets if d['onset_ms'] is not None and d['onset_ms']<d['end_ms'])
        require(r['follow_ok'] and asr==a.CAT['w00_weather']['ref'] and u and
                onset-r['follow_end_ms']==s['onset_ms'] and packets[-1]['end_ms']-r['follow_end_ms']==s['playout_end_ms'],
                'follow clock or ASR mismatch')
        result.update(onset_ms=s['onset_ms'],playout_end_ms=s['playout_end_ms'])
    return result


def recovery(name, arm):
    p = check_archive(name,'recovery')
    meta = a.metadata(p.parent,load(p.parent/'invocation.json'),False)
    a.inventory(p.parent,['recovery.py','corpus.py'])
    audit = a.ir.review(p.parent,'recovery')
    data = rows(p)
    require(audit['verified'] and audit['gateway_match'] and not audit['missing'] and meta['arm']==arm and
            [r['id'] for r in data]==a.PLANS['recovery'] and audit['summary']['valid']==len(data), 'recovery protocol mismatch')
    if arm=='C11': a.recovery(p.parent,load(p.parent/'invocation.json'))
    meta['hashes'][p.name] = hashfile(p)
    meta['frozen'] = audit['summary']
    out = []
    for i,r in enumerate(data,1):
        require(r['input_hashes']['w00_weather']==a.CAT['w00_weather']['sha256'] and
                r['response']['epoch']<r['follow']['epoch'], 'follow identity')
        out.append(dict(name=name,id=r['id'],line=i,cut=bool(r.get('cut_epoch')),expected=r['expect_cut'],
                        hashes=r['input_hashes'],response=observed(r,'response'),follow=observed(r,'follow')))
    return meta,out


def histories():
    bm,b = recovery(BATCH['recovery'][0],'B')
    cm,c = recovery(BATCH['recovery'][1],'C11')
    key = lambda x: (x['response']['asr'],x['response']['reply'])
    lines = [dict(id=x['id'],B=x,C11=y,prior_text_equal=key(x)==key(y),note=REC[x['id']]) for x,y in zip(b,c)]
    pairs = [(x['follow'],y['follow']) for x,y in zip(b,c)]
    groups = {}
    for route in ('local_barge','model'):
        group = [r['follow'] for r in c if r['response']['route']==route]
        groups[route] = dict(n=len(group),hits=sum(r['hit'] for r in group),cached=sum(r['cached'] for r in group),
                             prompt=sum(r['prompt'] for r in group),**{k:round(median(r[k] for r in group),2)
                             for k in ('onset_ms','playout_end_ms','ttft_ms')})
    return dict(B=bm,C11=cm,rows=lines,C11_after=groups,
                description={k:measure(pairs,k) for k in ('onset_ms','playout_end_ms','ttft_ms')})


def build():
    report = {g:compare(BATCH[g]) for g in ('fit','common')}
    report['recovery'] = histories()
    for arm in ('B','C11'):
        require(report['fit'][arm]['signature']==report['recovery'][arm]['signature'], 'setup mismatch')
    return report


def fmt(n): return '—' if n is None else f'{n:.2f}'
def text(t): return escape(t).replace('|','&#124;').replace('*','&#42;').replace('\n','<br>')
def link(r,arm,filename='voice.jsonl'):
    return f"[{arm}]({(a.RUN/r['name']/filename).as_uri()}#L{r['line']})"


def render(report):
    out = ['# B 与 C11 逐题核查','',
           '以下按实际语音输入排序。每个版本名链接到归档原行。人工意见仅对应脚本固定的六份原文摘要，语义未按关键词打分。',
           '', '普通题以输入 WAV 结束为零点。首响不加重启，模拟首响和持续声含播放器 20 ms 起播，模拟结束含尾音与排队。单位为毫秒。TTFT 取最终采纳模型的首 token，破折号表示无值。模型路由无工具结果记录，本地路由已核实未执行工具和未生成模型文本。音频风险按原分句事件保留。','']
    for g in ('fit','common'):
        batch = report[g]
        out += [f'## {g}', '', '逐对差取每题 C11 减 B 后的中位数，末列统计 C11 数值更小的对数。缺失的单项指标不补零。','',
                '|范围|指标|对数|B 中位|C11 中位|逐对差|中位数之差|更小|','|---|---|---:|---:|---:|---:|---:|---:|']
        for group,metrics in batch['metrics'].items():
            for k,m in metrics.items():
                if m['n']:
                    out.append(f"|{group}|{k}|{m['n']}|{fmt(m['B'])}|{fmt(m['C11'])}|{fmt(m['median_delta'])}|{fmt(m['gap'])}|{m['earlier']}|")
        out += ['','completion 为输出 token 数。每题下方依次列出原题、两边最终 ASR 与回答、模型或本地路由以及时延和语义意见。','']
        for i,d in enumerate(batch['rows'],1):
            x = d['B'] or d['C11']
            out += [f"### {i:02d} · {d['id']} · {'纳入配对' if d['paired'] else '仅展示'}",'',text(x['ref']),'',
                    '|原行|路由与 KV|提示 / 输出|TTFT|首响|模拟持续声|模拟结束|失败或音频警示|',
                    '|---|---|---:|---:|---:|---:|---:|---|']
            more = []
            for arm in ('B','C11'):
                r = d[arm]
                if r is None: continue
                alerts = list(dict.fromkeys(r['failures']+[x for x in r['risks'] if x in ('tail_cut','failed_clause','replacement_character')]))
                out.append(f"|{link(r,arm)}|{r['route_name']} / {r['reason']}|{r['prompt'] or '—'} / {r['completion'] or '—'}|{fmt(r['ttft_ms'])}|{fmt(r['voice_ms'])}|{fmt(r['web_sustained_ms'])}|{fmt(r['web_end_ms'])}|{', '.join(alerts) or '—'}|")
                more += [f"- **{arm} 识别**　{text(' / '.join(r['asr']))}",f"- **{arm} 回答**　{text(r['reply'])}"]
            out += ['',*more,'',d['note'],'']
    h = report['recovery']
    out += ['## 同一录音在不同前文后追问天气','',
            '每次追问均识别为“今天天气怎么样？”。此处计时从追问 WAV 结束到恢复客户端接收并排队的首个有效发声点和最后一包结束。表中展示前一条实际最终回答，未计取消的故事片段。两边前文均不相同，仅作描述。','']
    for d in h['rows']:
        out += [f"### {d['id']}",'',d['note'],'']
        for arm in ('B','C11'):
            r = d[arm]
            prev,f = r['response'],r['follow']
            out += [f"- {link(r,arm,'recovery.jsonl')} {'有切断' if r['cut'] else '未切断'}，{prev['route']} {prev['action'] or ''}。前轮“{text(prev['asr'])}” → “{text(prev['reply'])}”",
                    f"- {arm} 追问回答“{text(f['reply'])}”。{f['reason']}，复用 / 提示 {f['cached'] if f['cached'] is not None else '—'} / {f['prompt']}，TTFT {fmt(f['ttft_ms'])}，首响 {fmt(f['onset_ms'])}，播完 {fmt(f['playout_end_ms'])}。",'']
    return '\n'.join(out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    try:
        data = build()
        print(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False) if args.json else render(data))
    except (ValueError,KeyError,OSError) as exc:
        parser.error(str(exc))
