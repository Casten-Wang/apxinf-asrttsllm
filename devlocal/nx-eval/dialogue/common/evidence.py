"""Local transcript differences and playback timing, independent of text grades."""
from difflib import SequenceMatcher
from readback import readback as rb,score

TIMES='asr_final_ms delta_ms pcm_ms voice_ms web_voice_ms web_sustained_ms speech_to_web_ms speech_to_sustained_ms web_last_ms web_end_ms web_underrun_ms web_max_stall_ms web_stalls_100 web_stalls_300 web_quiet_ms gap_count quiet_over_300_count quiet_over_1000_count tail_status tail_ms audio_ms asr_edits asr_chars'.split()


def changes(a,b):
    # Localize textual disagreements for the reviewer. This is not the CER metric.
    a,b=rb.norm(a),rb.norm(b)
    return [(a[i:j],b[k:l]) for tag,i,j,k,l in SequenceMatcher(None,a,b,autojunk=False).get_opcodes() if tag!='equal']


def annotate(e):
    for k in ('input_diff','output_diff','readback_notes','cuts'):
        e[k]=[]
    elapsed=0
    if e.get('clause_total_matches') is not True:
        elapsed=None
    for c in e.get('clauses',[]):
        dur=c.get('audio_ms')
        end=elapsed+dur if elapsed is not None and score.numeric(dur) else None
        if c.get('tail_cut'):
            e['cuts'].append(dict(index=c.get('clause_idx'),text=c.get('text',''),duration_ms=dur,start_ms=elapsed,end_ms=end))
        elapsed=end
    if e['status']!='verified':
        return
    notes=e['readback_notes']
    e['output_diff']=changes(e['reply'],e['heard'])
    for a,b in e['output_diff']:
        cuts=[c for c in e['cuts'] if a and not b and a in rb.norm(c['text'])]
        if '�' in a+b:
            notes.append('原文或回读含坏字，不能据此恢复原字或确认果名。')
        elif cuts:
            notes.append(f'回读未见“{a}”，与尾裁分句重合，优先听音核验。')
        elif (a,b) in {('它','他'),('剪辑','键集'),('而','二')}:
            notes.append(f'“{a}”与“{b}”同音或近音，需区分回读误识与发音问题。')
        elif (a,b)==('123+456=579','一二三加四五六等于五百七十九'):
            notes.append('数字及符号转成中文，前两数逐位读出，结果仍为五百七十九。')
        else:
            notes.append('存在其他文本差异，需听音核验。')
    if e.get('excluded'):
        notes.append('仅能对照已返回部分，不能证明输入被完整理解。')
    elif not e['output_diff'] and e['audio']=='归一化一致':
        notes.append('与回复归一化一致。')
    if e.get('cuts') and not e['output_diff']:
        notes.append('存在尾裁标记，仍需核听。')


def timing(valid):
    perf=[e for e in valid if e['performance']]
    return dict(valid=len(perf),metrics={k:score.stats(e.get(k) for e in perf) for k in TIMES if k.endswith('_ms')},
                stalls_300=sum(e['web_stalls_300'] for e in perf) if perf else None,
                turns_300=sum(e['web_stalls_300']>0 for e in perf) if perf else None,
                cut_turns=sum(bool(e['cuts']) for e in perf) if perf else None)


def describe(deltas):
    return '、'.join(f'{a or "∅"} → {b or "∅"}' for a,b in deltas) or None


def timing_table(lines,report,row,table):
    lines+=['','## 时序、回读差异和失败定位','',
            '时间单位为毫秒。ASR、首字、首包、网页首响和持续首响从输入文件结束计。网页估算含每次起播 20 ms，持续首响要求 50 ms 内有三帧各 10 ms 的活动语音且两端间无断流。语尾首响从输入最后一个 RMS 超过 0.01 的 10 ms 窗口结束计，仅用哈希匹配的尾静音。', '',
            '仅汇总技术有效且来源唯一的轮次，P50 为中位数，P95 取升序第 ⌈0.95 × n⌉ 项。最大断流只看有声区间，最长空洞也含自然停顿。下表保留失败轮的原始时间便于诊断。','']
    table('组','有效','网页首响 P50 / P95','持续首响 P50 / P95','语尾首响 P50 / P95','断流超 300 ms 轮 / 次','尾裁轮')
    for label,s in report['summary'].items():
        t=s['timing']
        def pair(k):
            v=t['metrics'][k]
            return f"{v['p50']:.1f} / {v['p95']:.1f}（{v['n']}）" if v['n'] else None
        row(label,t['valid'],pair('web_voice_ms'),pair('web_sustained_ms'),pair('speech_to_web_ms'),
            f"{t['turns_300']} / {t['stalls_300']}" if t['valid'] else None,t['cut_turns'])
    lines+=['','差异按归一化文字对齐，∅ 表示该侧没有对应文字。尾裁范围按分句时长累计，仅在总长与 WAV 相符时给出录音内位置。回读遗漏可能来自识别，需结合原声判断。','']
    table('组','ID','文本初判','时序可用','输入差异','回读差异','核验提示','尾裁分句及录音位置','ASR','首字','首包','网页首响','持续首响','语尾首响','断流超 300 ms 次','最大断流','最长空洞','失败或剔除')
    for x in report['rows']:
        for e in x['candidates']:
            cuts=[]
            for c in e['cuts']:
                region=f"{c['start_ms']:g}–{c['end_ms']:g} ms" if c['start_ms'] is not None and c['end_ms'] is not None else '位置待核'
                cuts.append(f"#{c['index']} {c['text']}（{c['duration_ms']} ms，{region}）")
            reasons=e['reject']+e['failures']+([x['state']] if not x['final'] else [])
            row(x['label'],x['id'],x['final'],bool(e['performance'] and x['final']),describe(e['input_diff']),describe(e['output_diff']),
                ''.join(e['readback_notes']) or e['audio'],'、'.join(cuts) or None,
                *[e.get(k) for k in ('asr_final_ms','delta_ms','pcm_ms','web_voice_ms','web_sustained_ms','speech_to_web_ms',
                                     'web_stalls_300','web_max_stall_ms','web_quiet_ms')], '、'.join(dict.fromkeys(reasons)) or None)
