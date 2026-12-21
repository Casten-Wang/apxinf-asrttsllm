#!/usr/bin/env python3
"""Generate a linked Markdown review of long09, fixed calibration runs and optional matched shards."""
import argparse
from pathlib import Path
import sys
sys.dont_write_bytecode=True
import long09_review
from voice_turns import ROOT,RUN,DEFAULT,analyze,select,require

HERE=Path(__file__).resolve().parent
GW=ROOT/'apps/Z/gateway/session_orchestrator.py'


def link(path,name=None,line=None):
    require(path.is_file(),str(path))
    if line:require(0<line<=len(path.read_text().splitlines()),str(line))
    return f'[{name or path.name}]({path.as_uri()}'+(f'#L{line}' if line else '')+')'


def cell(x):return '—' if x is None else str(x).replace('|','\\|').replace('\n',' ')
def table(names):return ['| '+' | '.join(names.split())+' |','|'+'---|'*len(names.split())]
def row(*items):return '| '+' | '.join(map(cell,items))+' |'


def latency(g,k='all'):
    data=g['timing'][k]
    return ' / '.join(str(data[key]['p50']) if data[key] else '—' for key in ('ttft_ms','ttfa_ms','voice_ms'))


def report(matches=False):
    d=long09_review.audit()
    require(not d['changes'] and d['full']==d['hits']==34 and d['capped_non_eos']==[(18,38773),(39,38773)],'long09 changed')
    archive=RUN/'long09'/'long.jsonl'
    extra=select([],True) if matches else []
    runs=[analyze(p) for p in select(DEFAULT,False)+extra]
    z,m,p,cap,b=runs[:5]
    require(all(x['aligned'] for x in runs[:5]),'gateway alignment failed')
    require(z['turns']['hits']==m['turns']['hits']==4 and z['turns']['cached']==893 and m['turns']['beyond_prompt']==37 and
            z['turns']['gap_hits']==m['turns']['gap_hits']==1 and cap['local_stage']==1 and b['last_counter'] is None,'reference run changed')
    require([(r['id'],r['asr'],r['reply'],r['prompt']) for r in z['records'] if r['group']=='s1']==
            [(r['id'],r['asr'],r['reply'],r['prompt']) for r in m['records'] if r['group']=='s1'],'s1 comparison changed')
    a=d['timings']
    v=RUN/'fitZP04'/'voice.jsonl'
    out=['# 真实语音多轮 KV 与 long09 独立复核','',
         'fitZP04 的 5 个语音续轮中，最终回复命中 4 次，共复用 893 个 token。另有一次命中只出现在服务累计计数里。将它算入最终回复会把 4/5 错报为 5/5。long09 用冻结历史测量冷、热差异，不能据此预测端到端语音提速。','',
         '## long09 配对结果','',
         f"{link(HERE/'long09_review.py','独立复核程序')}从 {link(archive)} 重建两段各 21 轮的输入，逐一核对冷、热请求及{link(ROOT/'long09.log','启动计划摘要',14)}。会话 0 先冷后热，会话 1 顺序相反。共 84 条记录，{d['exact']}/42 对原文、生成 ID、末次采样、输入及输出长度一致。在复用侧，{d['hit_exact']}/{d['hits']} 个命中一致，全部保留整个上轮输入，共 {d['cached']:,}/{d['hit_prompt']:,} 个输入 token。服务累计值按命中从零逐条递增。",'',
         f"每段第 1、18 轮 reset，第 {link(archive,'17',38)} 轮滑窗、第 {link(archive,'20',41)} 轮改写旧消息触发 history，均复用 0。第 12 轮的新更正仍在末尾追加，可以命中。最大输入 {d['max_prompt']} 个 token，命中新算 {d['min_tail']}–{d['max_tail']} 个，{d['long_tail']} 条超过 64。第 0 段第 18 轮{link(archive,'冷',18)}和{link(archive,'复用侧',39)}均达到 32 token 上限，末采样 38773 不在{link(archive.parent/'llm.log','结束 ID 列表',5)}。它们属于 reset 对照，输出一致仍可能没有说完。",'',
         *table('命中子集 对数 首字更快数 冷TTFT 热TTFT 配对TTFT节省 服务TTFT节省 配对总耗时节省')]
    for label,q in zip(['全部','先冷','先热'],[a]+d['by_session']):
        out.append(row(label,*[q[k] for k in ('n','faster','cold_ms','reuse_ms','saved_ms','server_saved_ms','total_saved_ms')]))
    out+=['',f"时间单位均为毫秒，冷、热列各自取中位数，节省列先逐对相减再取中位数。{link(archive.parent/'thermal.jsonl','逐请求准入')}中有 {d['cooled']} 次先冷却，合计等待 {d['wait_s']} 秒，最高准入温度 {d['max_admit_mC']/1000} °C。{link(archive.parent/'memory.tsv','运行监控')}峰值 {d['peak_mC']/1000} °C，最低可用内存 {d['min_available_MiB']} MiB。归档未记录输入 token ID、动态会话 UUID 或原始 HTTP 请求。这里按计划和服务回执核验。固定的历史助手每轮主动复述答案，不能用来证明真实记忆。",'',
          '## 语音归档逐批核对','',
          '每个服务启动独立计数。阶段为网关打印的 llm_start 与 local_reply 次数，来源按最终事件的 usage 和本地标记归类。下界为带模型用量的最终事件数加累计命中差额。未产生回执的额外未命中调用无法计数。', '',
          *table('归档 策略 输入 阶段模型/本地 最终模型/本地/未知 KV已报告 最终命中 最后累计 差额 模型调用下界')]
    for r in runs:
        q=r['all']
        out.append(row(link(RUN/r['label']/'voice.jsonl',r['label']),r['policy'],r['inputs'],f"{r['model_stage']}/{r['local_stage']}",
                       '/'.join(str(q['sources'].get(k,0)) for k in ('model','local','unknown')),q['reported'],q['hits'] if q['reported'] else None,
                       r['last_counter'],q['gap_hits'] if q['reported'] else None,r['min_model_calls']))
    out+=['',f"{link(RUN/cap['label']/'gw.log','本地拒绝设备操作',27)}在{link(RUN/cap['label']/'voice.jsonl','最终事件',3)}标注 `local_no_tool`、`llm_generated=false`、`tool_executed=false`，网关打印 `llm_ttft=local`。不计入模型 TTFT 或 KV 分母。fitB03 有模型用量但无 KV 字段。devP 明确 disabled。两种情况均不进入开启 KV 的续轮分母。",'',
          '### 多轮会话','',
          '只纳入 s1、s2。续轮按每个连接序号大于 1 的最终事件计数。续轮分母包括异常事件，缺失最终事件和新连接首轮不进入分母。干净续轮需从会话开头到该轮均有可核验的语音与回复。推测和旧事实两项统计整个会话。时延依次是服务 TTFT、网关判定轮次结束到首音频 TTFA、客户端最后一包输入到首个可听帧的等待时间，单位毫秒。', '',
          *table('归档 干净续轮/续轮 命中/开启KV续轮 复用/命中输入 超过旧输入 推测采纳/显式弃用 额外推测任务 旧用户事实词面通过 续轮时延p50 命中时延p50')]
    for r in runs:
        t,f=r['turns'],r['followups']
        if not t['finals']:continue
        out.append(row(r['label'],f"{f['clean']}/{f['finals']}",f"{f['hits']}/{f['active']}" if f['active'] else None,
                       f"{f['cached']}/{f['hit_prompt']}" if f['hits'] else None,f['beyond_prompt'] if f['hits'] else None,
                       f"{t['adopt']}/{t['discard']}",t['shadow_extra'] if t['shadow_known'] else None,
                       f"{t['past_user_pass']}/{t['past_user_present']}" if t['past_user_present'] else None,latency(f),latency(f,'hits')))
    out+=['',f"fitZP04 与 devMK 的 s1 六轮识别、显示回复和输入长度逐项相同。devMK 多保留的 37 个位置越过上轮输入边界，符合使用生成缓存的 full 策略。两次运行的其他配置和温度没有随机配平。devP 连系统词和输入长度也不同。不能把组间时延或回答差异归因给 KV。devMK 的独立问题{link(RUN/'devMK/voice.jsonl','第 3 行',3)}和{link(RUN/'devMK/voice.jsonl','第 6 行',6)}存在 TTS 尾部截断，已标记，未污染新连接的 s1。",'',
          '### 逐次来源与历史','',
          f"{link(v,'fitZP04 第 2 轮',5)}最终是 reset，缓存 0，服务累计从 0 增至 1。{link(GW,'网关日志阶段',2807)}在判断采纳前就输出 llm_start，不能当作独立请求。{link(GW,'推测任务',1677)}与{link(GW,'采纳',2048)}各自累计，{link(GW,'比率',513)}按四位小数取整。前两轮均采纳且采用率均 0.5，累计尝试依次为 2、4。六轮合计可反推 8 次尝试、6 次采纳、2 次未采纳。显式 `spec_discard=0` 只描述当前选中的任务。任务可能在真正发请求前被取消。",'',
          f"{link(ROOT/'llm/kv.patch','恢复成功',346)}已增加计数，{link(ROOT/'llm/kv.patch','中止',399)}可以早于发送用量。{link(GW,'请求键与取消',1004)}按请求分配并可失效。{link(v.parent/'llm.log','服务日志')}只记加载、预热和监听，缺少逐请求 ID。差额能证实额外成功恢复，但无法确定对应哪个推测任务、是否完整生成、复用了多少或节省多少。推测任务估算和额外命中可能重叠，不能相加。",'']
    if not extra:out+=['当前报告只含开发归档。后续带 `--matches` 读取本机已有的匹配分片。未出现的分片不计入分母。','']
    for r in [z]+runs[5:]:
        path=RUN/r['label']
        out+=[f"#### {r['label']}",'']
        if r['label']=='matchB-turns-01':
            t=r['turns']
            require(t['audio_ok']==10 and t['history_checked']==14 and t['orphan']==4 and t['shadow_extra']==5 and
                    [x['seq'] for x in r['records'] if x['lexical'] is False]==[10] and
                    [x['seq'] for x in r['records'] if x['tail_cut']]==[1,2,7] and
                    [x['seq'] for x in r['records'] if x['failed']]==[4],'matched B reference changed')
            out+=[f"B 的 s1 单连接 14 个模型最终事件全部与网关阶段对齐，缺少 KV 回执。由采纳率推得 19 次推测任务、14 次采纳。第 1、2、7 轮尾截，第 4 轮合成失败，均为分句下标 1。其余 10 轮单轮音频检查通过。首轮已经尾截，连续干净续轮为 0。{link(ROOT/'apps/B/gateway/session_orchestrator.py','旧版提交',2005)}仍把完整助手文本加入历史。第 11 至 14 轮裁剪后均由孤立助手消息开头。",'',
                  f"词面通过 {t['lexical_pass']}/{t['lexical_checked']}。{link(path/'voice.jsonl','第 10 轮',10)}答‘你之前住在北京，但现在住在上海。’语义已纠正旧城市，规则还要求出现‘不’，因此误判。第 13、14 轮正确说出小刚、上海、忌口香菜，旧用户的香菜原句在 B 的窗口外，仍可从较近助手的复述中读取。词面达标不能证明原用户消息仍在上下文中。",'']
        out+=[*table('语音记录 网关 来源 KV 输入 复用 累计 差额 TTFT TTFA 可听 本轮音频 文字历史 词面 回复')]
        for x in r['records']:
            if x['group'] not in ('s1','s2'):continue
            flag='无法核验' if x['history_messages'] is None else '孤立助手开头' if x['orphan'] else '首轮' if x['seq']==1 else '追加' if x['append'] else '裁剪或变化'
            audio='通过' if x['audio_ok'] else '失败' if x['failed'] else '尾截' if x['tail_cut'] else '异常'
            out.append(row(link(path/'voice.jsonl',x['id'],x['line']),link(path/'gw.log',str(x['gw_line']),x['gw_line']) if x['gw_line'] else None,x['source'],x['reason'],
                           x['prompt'],x['cached'],x['counter'],x['gap_hits'] if x['counter'] is not None else None,x['ttft_ms'],x['ttfa_ms'],
                           round(x['voice_ms'],2) if x['voice_ms'] is not None else None,audio,flag,{None:'—',True:'有',False:'缺'}[x['lexical']],x['reply']))
        out+=['',f"原始记录 SHA-256 为 `{r['voice_sha256']}`。归档异常列表为 `{r['issues']}`。",'']
    out+=['## 复核范围与复现','',
          f"- {link(HERE/'voice_turns.py','语音审计程序')}用调用清单、语料目录和源码哈希检查输入次序、来源与分组。按{link(ROOT/'voice.py','客户端',105)}的事件提取每条 llm_final，顶层 metrics 只作末条镜像校验。多响应、缺失响应、错误、跨 epoch、未提交、语音通知替代和音频截断均保留异常。阶段数不一致时停止逐条日志配对。",
          f"- 依据{link(GW,'历史裁剪',565)}以及{link(ROOT/'apps/B/gateway/session_orchestrator.py','旧版历史裁剪',533)}重建已知的非系统历史，检查缓存长度和消息追加。单轮音频异常会终止干净续轮统计。文字历史依据实际版本的提交逻辑单独检查。遇到未提交或通知替代，后续停止推断该连接的文字历史。历史只代表可见事件与已知源码相容，无法读取实际在内存中提交的消息或验证输入逐 token 相同。词面项取自{link(ROOT/'catalog.json','语料目录')}。旧用户事实限定所有目标词组都在可见旧用户输入中出现且当前问题未直接提供任一目标词。助手也可能复述过，否定、归属和旧事实冲突仍须人工判断。",
          f"- 按{link(ROOT/'voice.py','播放队列',15)}从录制 WAV 重新计算首个 10 毫秒活跃帧和排队时刻。它是客户端可听起点估计，不能证明听者实际听见。JSON 同时报告 p50、最近秩 p95 和样本数。",
          '- 默认按归档独立展示。匹配分片 01 校验 s1、02 校验 s2，按语料顺序各 14 个输入。传入一批标签即可限制范围，自动发现只覆盖已回收目录。每个新服务累计从零起算。多个批次不能共用命中计数器。未能唯一反推的尝试数留空，额外尝试合计只覆盖可反推区间。', '',
          '在评测根目录运行以下离线检查。`--strict` 还会因为实际会话或音频异常返回非零。末行按本次选择范围重建报告。`--matches` 自动加入已回收匹配分片。没有匹配归档时，带该选项的命令将明确报错。', '',
          '```bash','python3 -B llm/kv_review/long09_review.py','python3 -B llm/kv_review/voice_turns.py fitZP04 --strict','python3 -B llm/kv_review/voice_turns.py --summary','python3 -B llm/kv_review/voice_turns.py --matches --summary',"python3 -B -m unittest discover -s llm/kv_review -p 'test_*.py'",'python3 -B llm/kv_review/turn_evidence.py --write'+(' --matches' if extra else ''),'```','']
    return '\n'.join(out)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--write',action='store_true')
    ap.add_argument('--matches',action='store_true')
    args=ap.parse_args()
    result=report(args.matches)
    if args.write:Path(__file__).with_suffix('.md').write_text(result)
    else:print(result,end='')
