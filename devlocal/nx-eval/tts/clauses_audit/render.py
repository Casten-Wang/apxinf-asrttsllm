"""Chinese evidence report for the local gateway clause audit."""
from pathlib import Path


def frac(a,b):
    return f'{a}/{b}' if b else '—'


def pct(v):
    return f'{v:.2%}' if v is not None else '—'


def ms(v):
    return f'{v:.2f}' if v is not None else '—'


def times(s):
    return f"{s['p50']:.1f} / {s['p95']:.1f} ({s['n']})" if s['n'] else '—'


def events(s, field):
    c = s['events'][field]
    return frac(c['positive'], c['n'])


def esc(v):
    if v is None:
        return '—'
    return str(v).replace('|', r'\|').replace('\n',' ').replace('\r','').replace('<','&lt;')


def link(source, label):
    path, _, line = source.rpartition('#') if '#' in source else (source,'','')
    p = Path(path)
    return f'[{label}]({p.as_uri()}' + (f'#L{line}' if line else '') + ')' if p.is_file() else '—'


def markdown(report):
    lines = ['# 网关单句合成审计 · ' + ('开发集' if report['mode']=='dev' else '留出集'), '',
        '同一固定清单每条只运行一次，网关可重试。计时自网关开始合成，含重试等待，不含上游识别、模型、网页传输和硬件播放。',
        '空白或破折号表示证据不足。逐项原始路径、重算值、输入哈希及类别统计保存在同目录的 JSON 和 CSV 中。', '']
    def table(headers, rows):
        lines.extend('| ' + ' | '.join(map(esc, cells)) + ' |' for cells in [headers, ['---']*len(headers), *rows])
        lines.append('')
    for note in report['notes']:
        lines.extend(['> '+esc(note), ''])
    runs = report['runs']
    lines.extend(['## 计划与失败', '',
        '校验覆盖 24 kHz 单声道 PCM16 样本数、哈希、分包及探针重算。已确认的空 PCM 也算已校验。可见异常包含空白、10 ms 窗活跃不足 100 ms、无持续首响、原始问题记录、已知网关错误或截尾。',
        '网关字段分别按可知样本计数。缺少元数据时重试、失败和截尾保持未知，不能据此确认合成完整。重试总数为各条尝试次数减一之和。', ''])
    table(['运行','唯一记录/计划','校验/计划','缺录/重复/无效','空 PCM','无活跃含空/可测','可见异常/校验','状态不全/唯一记录','失败/已知','截尾/已知','重试/已知','重试总数'],
          [(name,frac(s['records'],s['expected']),frac(s['valid'],s['expected']),
            '/'.join(str(s['status'].get(k,0)) for k in ('missing','duplicate','invalid')),
            s['status'].get('empty',0) if s['valid'] else None,events(s,'silent'),events(s,'observed_failure'),
            frac(s['records']-s['metadata_known'],s['records']),events(s,'failed'),events(s,'tail_cut'),events(s,'retries'),
            s['events']['retries']['total'] if s['events']['retries']['n'] else None) for name,s in runs.items()])
    lines.extend(['## 首响与断流', '',
        '毫秒以 P50 / P95（条数）表示。P50 取中位数，P95 取最近秩。计时表仅含校验通过且无可见异常的项目，含元数据未知项。所有已校验项的计时另存于 JSON 的 all_timing。',
        '按分包实际到达排播。立即播放不加延迟，网页模拟在首次或队列耗尽后加 20 ms。10 ms 窗 RMS 超过 0.010 算活跃，持续首响是首个满足 50 ms 内至少 3 个活跃窗的播放起点。5 ms 口径对应至少 6 个活跃窗。', ''])
    timing = ('first_ms','first_active5_ms','raw_voice_ms','raw_sustained_ms','web_voice_ms','web_sustained_ms','raw_sustained5_ms','web_sustained5_ms','total_ms')
    table(['运行','计时/计划','首包','首活跃 5 ms 到包','立即首响','立即持续','网页首响','网页持续','立即持续 5 ms','网页持续 5 ms','总耗时'],
          [(name,frac(s['eligible'],s['expected']),*(times(s['timing'][k]) for k in timing)) for name,s in runs.items()])
    lines.extend(['断流只统计从首个到末个活跃窗起点之间的排播欠载，分母含可观察到首末活跃窗的失败样本。最长空洞还包含 PCM 内自然停顿。', ''])
    table(['运行','立即断流/可测','网页断流/可测','网页 >100 ms','网页 >300 ms','网页 >300 ms 次数','网页断流总时长 P50 / P95','网页最长空洞 P50 / P95','PCM 内 ≥1200 ms 静音'],
          [(name,events(s,'raw_stalls'),events(s,'web_stalls'),events(s,'web_stalls_100'),events(s,'web_stalls_300'),
            s['events']['web_stalls_300']['total'] if s['events']['web_stalls_300']['n'] else None,
            times(s['all_timing']['web_underrun_ms']),times(s['all_timing']['web_quiet_ms']),events(s,'pauses_1200')) for name,s in runs.items()])
    lines.extend(['## 回读与字符错误率', '',
        '字面文本和预定发音分别计分，开发集两者相同。若网关提供实际提交的合成文本，则另行保留。去标点、空白并归一化，按总编辑数除以总参考字数计算 CER，不选两者中较低值。',
        '通过校验的空 PCM、全段无活跃窗和可信回读空串计为整句删除。其余未回读、回读报错、非正常结束或证据冲突保留未知，不能计算全量 CER。低能量音频可能被判无声，非零且不足 5 ms 的录音标为无法判定。读法与回读差异需复听。', ''])
    table(['运行','回读通过/计划','未回读','错误或不可信','空 PCM 删句','无声删句','空回读删句','计分/计划','读法','完全相同/计分','替/删/插','编辑数/已计字','计划字数','可评分 CER','全量 CER'],
          [(name,frac(s['rb_status'].get('ok',0),s['expected']),s['rb_status'].get('missing',0),
            sum(v for k,v in s['rb_status'].items() if k not in ('ok','missing')),
            *(s['basis'].get(k,0) for k in ('empty_pcm_deletion','silent_deletion','blank_asr_deletion')),
            frac(q['n'],s['expected']),label,frac(q['exact'],q['n']),
            '/'.join(str(q[k]) for k in ('substitutions','deletions','insertions')) if q['n'] else None,
            frac(q['edits'],q['ref_chars']),q['planned_chars'],pct(q['observed_cer']),pct(q['full_cer']))
           for name,s in runs.items() for label,q in [('字面',s['literal']),('预定发音',s['spoken'])]])
    if report['pairs']:
        lines.extend(['## 配对比较', '', '同一键、相同输入和相同预定读法，逐项用右组减左组后取分位数。时间取两组共同可计时项，CER 取两组共同可评分项，含确认的空白输出。PCM 相同比较原始字节，包含两组都为空的情况。', ''])
        table(['左 → 右','PCM 相同/可校验','共同计时/计划','立即持续差','网页持续差','网页断流差','共同计分/计划','字面 CER 左 → 右','预定发音 CER 左 → 右'],
              [(p['left']+' → '+p['right'],frac(p['same'],p['checked']),frac(p['eligible'],p['expected']),
                *(times(p['delta'][k]) for k in ('raw_sustained_ms','web_sustained_ms','web_underrun_ms')),
                frac(p['spoken']['n'],p['expected']),*(pct(p[k]['left'])+' → '+pct(p[k]['right']) for k in ('literal','spoken'))) for p in report['pairs']])
    for name in runs:
        lines.extend(['## 逐项证据 · '+esc(name), ''])
        rows = [r for r in report['rows'] if r['run']==name]
        table(['键','PCM','清单索引','输入','预定发音','网关合成文本','状态','重试','立即/网页持续 ms','网页断流次数/毫秒','回读状态','回读原文','字面/发音编辑','证据与复核'],
              [(r['key'],link(r['pcm'],'PCM'),link(r['source'],str(r.get('row_index','—'))),r['text'],r['spoken'],r.get('gateway',{}).get('tts_text'),r['status'],r['retries'],
                ms(r.get('raw_sustained_ms'))+' / '+ms(r.get('web_sustained_ms')),
                str(r.get('web_stalls','—'))+' / '+ms(r.get('web_underrun_ms')),
                r['rb_status']+' '+' '.join(link(x['source'],'记录') for x in r['readbacks']),
                ('〈空〉' if r.get('heard')=='' else r.get('heard')),
                f"{r['literal_score']['edits']}/{r['spoken_score']['edits']}" if r['literal_score'] else None,
                '，'.join([*r['flags'],*(str(x['error']) for x in r['readbacks'] if x.get('error')),
                         *([str(r['rb_error'])] if r.get('rb_error') and r.get('rb_status')=='mismatch' else [])])) for r in rows])
    return '\n'.join(lines)+'\n'
