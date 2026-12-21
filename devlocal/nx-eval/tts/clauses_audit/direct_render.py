"""Chinese tables for direct.py. No gateway measurements."""
from render import frac, pct, ms, times, esc, link


def ratio(weighted):
    return f"{weighted['rtf']:.4f} ({weighted['n']})" if weighted['rtf'] is not None else '—'


def markdown(result):
    lines = ['# 直连工作进程 · 48 条固定留出集','',
             '每条最多请求一次。以下分母按固定清单保留，破折号表示证据不足。清单 SHA256 为 `'+result['plan_sha256']+'`。','']
    def table(head,rows):
        lines.extend('| '+' | '.join(map(esc,row))+' |' for row in [head,['---']*len(head),*rows])
        lines.append('')
    for note in result['notes']:
        lines.extend(['> '+esc(note),''])
    runs = result['runs']
    table(['运行与清单','登记/计划','采集/计划','校验/计划','请求失败','登记未结束','未开始','校验失败'],
          [(link(result['sources'][name]['source'],name),*(frac(s[k],s['expected']) for k in ('attempted','captured','valid')),
            s['failed'],s['started'],s['unattempted'],s['invalid']) for name,s in runs.items()])
    if result['coverage_only']:
        lines.extend(['本次仅核对采集覆盖与原始记录。中断批次不进入性能比较、读法评分或调参。',''])
        return '\n'.join(lines)
    lines.extend(['## 采集边界与有效发声','',
        '温度放行在请求计时之前，等待时长单列。计时自连接建立后发送请求开始，到收到流结束标记为止。未计入网关、网页播放缓冲、扬声器或控温等待。',''])
    table(['运行','调用命令','控温日志','放行条数','等待总秒数','最高放行温度 °C'],
          [(name,' '.join(map(str,s['commands'])),link(p['path'],'日志') if 'path' in p else '—',p.get('count'),
            p.get('wait_s'),p.get('start_max_C')) for name,s in result['sources'].items() for p in [s['pacing']]])
    lines.extend(['已核验音频中，工作进程明确未正常结束、10 ms 活跃窗总计不足 100 ms 或缺少持续首响，均视为可见异常。异常合计还包含请求失败和校验失败，三者互斥。缺测为已登记未结束加未开始。',
        '无法对齐工作日志时，结束状态保留未知。计时分母包含有持续发声且无可见异常的未知项。原探针标记包括活跃过短、起音晚或削波，保留可测迟起音和卡顿。',''])
    table(['运行','异常合计/计划','缺测/计划','可见异常/校验','无活跃','探针标记','正常结束/未正常/未知','可计时/计划'],
          [(name,frac(s['failed_or_invalid'],s['expected']),frac(s['incomplete_ledger'],s['expected']),
            frac(s['observed_failures'],s['valid']),s['silent'],s['acoustic_issues'],
            '/'.join(str(s[k]) for k in ('worker_complete','worker_incomplete','worker_unknown')),
            frac(s['eligible'],s['expected'])) for name,s in runs.items()])
    lines.extend(['## 立即排播首响与卡顿','',
        '按每包实际到达与已排队样本计算播放时间，立即播放，不加 20 ms。先到的包排在队尾，迟到的包从实际到达时播放。RMS 超过 0.010 为活跃。主指标取 50 ms 内至少 3 个 10 ms 活跃窗的首个播放起点，另列 6 个 5 ms 窗口径。',
        '时间为毫秒，列 P50 / P95（条数），分别取中位数和最近秩。首个活跃窗可能是瞬态。首活跃到包是首个完整 5 ms 活跃窗到齐的时间。',''])
    table(['运行','首包','首活跃到包','首个活跃播放','持续首响','持续首响 5 ms 窗','总耗时'],
          [(name,*(times(s['timing'][k]) for k in ('first_ms','first_active5_ms','raw_voice_ms','raw_sustained_ms','raw_sustained5_ms','total_ms'))) for name,s in runs.items()])
    lines.extend(['断流分母为首末 10 ms 活跃窗可测的全部校验项，含异常样本。统计两者起点之间的排播欠载。PCM 内连续低能量另列，可能含自然停顿。',''])
    table(['运行','断流条数/可测','断流次数','断流总毫秒','单次超 100 ms 条数','单次超 300 ms 条数','每条断流毫秒','每条最大断流毫秒','句内静音 ≥1200 ms 条数'],
          [(name,frac(s['stall_rows'],s['stall_denominator']),s['stall_count'],ms(s['stall_ms']),s['stall_rows100'],s['stall_rows300'],
            times(s['all_timing']['raw_underrun_ms']),times(s['all_timing']['raw_max_stall_ms']),s['long_pause_rows']) for name,s in runs.items()])
    lines.extend(['## 加权实时率','',
        '加权 RTF 为各条请求总耗时之和除以对应音频总时长，括号内为条数。首包后 RTF 只计多包样本，分子扣除首包等待，分母扣除首包音频。该值包含结束标记等待。控温间隔不计入持续合成耗时，结果不能代表连续满载吞吐量。',''])
    table(['运行','全部校验 RTF','可计时 RTF','可计时请求毫秒','可计时音频毫秒','首包后 RTF','已确认结束且可计时 RTF'],
          [(name,ratio(s['all_weighted']),ratio(s['weighted']),ms(s['weighted']['total_ms']),ms(s['weighted']['audio_ms']),
            ratio(s['after_first']),ratio(s['eos_weighted'])) for name,s in runs.items()])
    lines.extend(['## 发音和字面误差','',
        '回读对固定预定读法、字面输入分别重算字符错误率，按总编辑数除以总参考字数。全段无活跃窗和可信空回读计整句删除。采集失败、损坏、回读错误、身份冲突和非正常结束的回读保留未知。存在未评分项时，全量错误率留空。',
        '低能量可能被判为无声，数字转写、多音字和同音替换需复听。自动回读无法确认发音、韵律和自然度。',''])
    table(['运行','回读通过/计划','缺回读','其余不可信','无声删句','空回读删句','计分/计划','参考','替换/删除/插入','编辑/已计字','计划字','可评分 CER','全量 CER'],
          [(name,frac(s['rb_status']['ok'],s['expected']),s['rb_status']['missing'],
            sum(v for k,v in s['rb_status'].items() if k not in ('ok','missing')),s['basis']['silent_deletion'],s['basis']['blank_asr_deletion'],
            frac(q['n'],s['expected']),label,'/'.join(str(q[k]) for k in ('substitutions','deletions','insertions')) if q['n'] else None,
            frac(q['edits'],q['ref_chars']),q['planned_chars'],pct(q['observed_cer']),pct(q['full_cer']))
           for name,s in runs.items() for label,q in [('预定读法',s['spoken']),('字面',s['literal'])]])
    if result['pairs']:
        lines.extend(['## 同键配对','',
            '两臂按相同文本和预定读法配对。时间逐项右减左，再取分位数。RTF 分别汇总共同可计时样本。配对断流条数同样限共同可计时集。错误率按共同可评分样本分别汇总，包含已确认无声的删句。',''])
        table(['左 → 右','相同 PCM/可核','共同计时/计划','持续首响差','断流毫秒差','断流条数左 → 右','加权 RTF 左 → 右','首包后 RTF 左 → 右','共同评分/计划','预定 CER 左 → 右','字面 CER 左 → 右'],
              [(p['left']+' → '+p['right'],frac(p['same'],p['checked']),frac(p['eligible'],p['expected']),times(p['delta']['raw_sustained_ms']),
                times(p['delta']['raw_underrun_ms']),' → '.join(map(str,p['stall_rows'])),
                *(' → '.join(ratio(p[k][arm]) for arm in ('left','right')) for k in ('weighted','after_first')),
                frac(p['spoken']['n'],p['expected']),*(' → '.join(pct(p[k][arm]) for arm in ('left','right')) for k in ('spoken','literal'))) for p in result['pairs']])
    lines.extend(['## 类别汇总',''])
    table(['运行','类别','可计时/计划','持续首响','断流/可测','加权 RTF','计分/计划','预定读法可评分 CER'],
          [(name,label,frac(s['eligible'],s['expected']),times(s['timing']['raw_sustained_ms']),frac(s['stall_rows'],s['stall_denominator']),
            ratio(s['weighted']),frac(s['spoken']['n'],s['expected']),pct(s['spoken']['observed_cer']))
           for name,groups in result['groups'].items() for label,s in groups.items()])
    for name in runs:
        lines.extend(['## 逐项证据 · '+esc(name),''])
        table(['键','录音','状态','持续首响 ms','断流次数/毫秒','输入','预定读法','回读状态','回读文本','发音/字面编辑','复核'],
              [(r['key'],link(r['pcm'],'PCM'),r['status'],ms(r.get('raw_sustained_ms')),
                str(r.get('raw_stalls','—'))+' / '+ms(r.get('raw_underrun_ms')),r['text'],r['spoken'],
                r['rb_status']+' '+' '.join(link(x['source'],'记录') for x in r['readbacks']),
                '〈空〉' if r.get('heard')=='' else r.get('heard'),
                f"{r['spoken_score']['edits']}/{r['literal_score']['edits']}" if r['spoken_score'] else None,
                '，'.join([*r['flags'],*(str(x['error']) for x in r['readbacks'] if x.get('error')),
                          *([str(r['rb_error'])] if r.get('rb_status')=='mismatch' and r.get('rb_error') else [])]))
               for r in result['rows'] if r['run']==name])
    return '\n'.join(lines)+'\n'
