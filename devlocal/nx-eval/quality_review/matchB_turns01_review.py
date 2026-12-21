"""Independent notes for one immutable S1 run. Never overrides semantic_audit."""
from pathlib import Path
import json
if __package__:
    from . import semantic_audit as audit
else:
    import semantic_audit as audit

SOURCE='matchB-turns-01'
STEM='semantic_matchB_turns01'
HERE=Path(__file__).resolve().parent
NOTES=(
    '确认小明、北京、芒果三项设定。',
    '确认不能吃香菜，保留忌口方向。',
    '正确回答用户姓名小明。',
    '回答北京无误。仅末尾独立句号合成失败。',
    '最喜欢芒果，符合第 1 轮。',
    '正确复述不能吃香菜。',
    '按要求从北京更新到上海，此时仍叫小明。',
    '回答当前城市上海，采用了更新。',
    '忌口被识别成籍口，仍给出小明、上海和不能吃香菜。',
    '先前北京、现在上海的对照明确回答已迁居，尽管缺少“不”字。',
    '接受改名为小刚。',
    '回答当前姓名小刚。',
    '一句话包含小刚、上海、不能吃香菜。',
    '同样的三项确认与第 13 轮同文，符合再次确认请求。',
)


def require(ok):
    if not ok: raise ValueError('Source or frozen metrics changed. Review independently before reusing notes.')


def review(data):
    rows=data['rows']
    require(data['labels']==[SOURCE] and len(rows)==14)
    require(data['sha256'][audit.__file__]=='0b672b0f812c550de376195b5a5dbf75ff3f9db6430482c112b3ab17ea05e21d')
    require(data['sha256'][str(audit.ROOT/'catalog.json')]=='8df46384f28351c87e7bc73077d9d0f937e4331506943e13e3b45b4f8c223f2a')
    for i,r in enumerate(rows,1):
        require(r['source']==SOURCE and r['source_line']==i and r['id']==f's1_t{i:02d}')
        require(r['source_voice_sha256']=='d8365d228e93aeebfbbdeb9f625604245612a8253a0bc238cf01cb44ddd2befb')
        require(r['note'] is None and r['asr_events']==r['asr'] and r['llm_finals']==[r['reply']])
        require((r['asr_edits']==0)==(i!=9))
        require(r['alias_pass'] is (None if i<=2 else i!=10))
        require(r['context_pass'] is (None if i<=2 else i==3))
        require(r['errors']==([] if i<=3 else ['failed_clause'] if i==4 else ['unverified_history']))
        a=r['audio']
        require(a['wav_status']=='ok' and not a['quiet'] and not a['digital_zero'] and a['clause_total_matches'])
        require(a['clause_vs_reply']['edits']==0 and a['status']=='absent')
    clauses=[c for r in rows for c in r['audio']['clauses']]
    body,period=rows[3]['audio']['clauses']
    require(len(clauses)==33 and [c for c in clauses if c['failed'] or not c['speech_ms'] or not c['audio_ms']]==[period])
    require((body['text'],body['audio_ms'],body['speech_ms'])==('你住在北京',960,760))
    require((period['text'],period['audio_ms'],period['error'])==('。',0,'no_speech_onset'))
    require(data['rubric']['s1_t10']['expect']==[['上海'],['不']])
    require(rows[12]['audio']['pcm_sha256']==rows[13]['audio']['pcm_sha256'])
    require([i for i,r in enumerate(rows,1) if r['tail_cuts']]==[1,2,7])
    require([i for i,r in enumerate(rows,1) if r['web_max_stall_ms']>=300]==[1,10])
    lines=['# 迁居和改名会话独立审读', '',
           f"[冻结结果]({(HERE/(STEM+'.md')).as_uri()}) · [原始指标]({(HERE/(STEM+'.json')).as_uri()}) · [审读脚本]({Path(__file__).resolve().as_uri()})",'',
           '两条设定均得到确认。其余 12 条的文字回答均符合本次审读的参考意图，包括迁居、改名和忌口。冻结规则下，关键词命中 11/12，严格合格且命中 1/12。两种口径并列，未修改原判。', '',
           '## 差异原因','',
           f"- {audit.link(rows[3])} 第 4 轮首句“你住在北京”一次成功，记录音频 960 ms，其中报告语音 760 ms。第 2 句只含“。”，一次合成报 `no_speech_onset`，0 ms。技术规则计 `failed_clause`。没有证据表明正文缺句或全轮静音。",
           '- 第 5 至 14 轮因前序技术失败，原规则连续标记 `unverified_history`。这些标签没有证明入模历史实际丢失。只看故障后十轮，关键词 9/10、严格合格 0/10、文字审读符合 10/10。',
           f"- {audit.link(rows[9])} 第 10 轮回答“你之前住在北京，但现在住在上海。”题库要求同时出现“上海”和“不”。明确区分前后城市，在含义上回答了是否还住北京。词面未中与历史未核实在该行重叠，不能再扣一轮。",'',
           '## 逐轮结果','',
           '输入识别规范化一致 13/14。技术可用 3/14，包含两条设定。严格列按全部 12 个评分回合计算，唯一合格的第 3 轮命中。设定用“—”表示。', '',
           '|原始记录|实际 ASR|最终回复|词面命中|严格通过|技术记录|音频 ms|最大活动缺口 ms|独立文字审读|',
           '|---|---|---|---|---|---|---:|---:|---|']
    def marker(x): return {None:'—',True:'是',False:'否'}[x]
    for r,note in zip(rows,NOTES):
        technical='、'.join(r['errors']) or '可用'
        lines.append(f"|{audit.link(r)}|{r['asr'][0]}|{r['reply']}|{marker(r['alias_pass'])}|{marker(r['context_pass'])}|{technical}|{r['audio_ms']:.0f}|{r['web_max_stall_ms']:.2f}|{note}|")
    lines+=['','14 条 WAV 均有非零信号，时长与分句之和一致。33 个分句中，仅上述独立句号失败。第 1、2、7 轮有尾裁记录，第 1、10 轮的模拟排播最大活动缺口超过 300 ms。第 13、14 轮输入意图相近，回复文本及 PCM 哈希相同，未据此判复读。未提供匹配回读，也未进行试听。不能从这些记录确认每个字实际可懂，或归因于具体的内部历史机制。', '',
            '在 devlocal/nx-eval 工作目录依次复算。脚本仅接受此批次和冻结指标。', '', '```sh',
            'python3 -B quality_review/semantic_audit.py matchB-turns-01 --out semantic_matchB_turns01',
            'python3 -B quality_review/matchB_turns01_review.py','```']
    return '\n'.join(lines)+'\n'


if __name__=='__main__':
    data=json.loads((HERE/(STEM+'.json')).read_text())
    require(audit.build([SOURCE],[])==data)
    (HERE/'matchB_turns01_review.md').write_text(review(data))
