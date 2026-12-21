#!/usr/bin/env python3
"""Read local archives only. No inference, network requests, or writes outside this directory."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUN = ROOT / 'runs'
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE), str(ROOT / 'llm')]
from audit import check, fixed, identity, read, trace
import common, kv_diff, long_kv, spoken_diff

ARMS = {'KUP': 'llmPrompt02', 'KU': 'llmKU'}
GROUPS = ('MM', 'MP', 'PP', 'PM')
TARGETS = ('小明', '北京', '芒果', '香菜')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def link(path, title=None, line=None):
    return f'[{title or path.name}]({path.as_uri()}' + (f'#L{line}' if line else '') + ')'


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def meta(run, arm, scripts):
    root = RUN / run
    env, hashes, inv = [read(root / (part+'.json')) for part in ('env','sha','invocation')]
    check(inv['arm'] == arm and (arm == 'ZP' or inv['parts'] == 'llm'), run+' arm')
    for k, expected in [('DEBUG',arm != 'ZP'), ('REUSE',arm != 'U0'), ('PROMPT_ONLY',arm in ('KUP','ZP'))]:
        check(env.get('APXINF_LLM_KV_'+k, '0') == str(int(expected)), run+' '+k)
    check(env['APXINF_MINICPM5_PREFILL_LIVE_BUCKETS'] == '1', run+' live buckets')
    for script in scripts+['llm/kv.patch']:
        check([v for k,v in hashes.items() if k.endswith('/'+script)] == [digest(ROOT / script)], run+' '+script)
    return hashes[env['LLM_BIN']], env['LLM_MODEL_DIR']


def status(u, reason, count=None):
    hit = reason == 'hit'
    cut = u['kv_cached_tokens']
    check(u['kv_reason'] == reason and u['kv_hit'] is hit and type(cut) is int and
          0 <= cut < u['prompt_tokens'] and bool(cut) == hit, f'bad cache status for {reason}')
    if count is not None:
        check(u['kv_hits'] == count+int(hit), 'counter drift')
    return u.get('kv_hits')


def summarize(records, prompt_only):
    data = trace(records, prompt_only)
    hits = [r for r in data if r['cached']]
    result = dict(n=len(data), hits=len(hits), cached=sum(r['cached'] for r in hits),
                  exact=sum(r['exact'] for r in data), hit_exact=sum(r['exact'] for r in hits),
                  changed=[r['case'] for r in data if not r['exact']],
                  changed_text=sum(a['text'] != b['text'] for _,a,b in records),
                  sources=Counter(r['source'] for r in data if not r['exact']),
                  tails=[r['tail'] for r in hits], max_prompt=max(r['prompt'] for r in data))
    result['table'] = ('{exact}/{n} | {hit_exact}/{hits} | {cached} | {changed_text}'.format(**result))
    return result


def spoken(arm, plan):
    path = RUN / ('spoken04'+arm) / 'spoken.jsonl'
    data = lines(path)
    check(len(data) == len(plan) == 48, 'spoken size')
    index, count = {}, 0
    for i,(r,c) in enumerate(zip(data,plan),1):
        check(r['case'] == c, f'{path}:{i} changed plan')
        u = r['out']
        check(0 < u['completion_tokens'] < 256, 'empty or cut')
        reason = 'hit' if c['mode']=='reuse' and c['turn']>1 else 'reset'
        count = status(u,reason,count)
        if c['history']==c['prompt']:
            check(c['usage']['prompt_tokens']==u['prompt_tokens'], 'source prompt length')
        index[c['history']+c['prompt'],c['turn'],c['mode']] = (u,i,c)
    records, detail = [], {}
    for group in GROUPS:
        batch = []
        for t in range(1,7):
            a,_,ca = index[group,t,'cold']
            b,_,cb = index[group,t,'reuse']
            check(ca['body']==cb['body'], 'pair changed')
            batch.append((group+str(t),a,b))
        detail[group] = summarize(batch, arm=='KUP')
        detail[group]['facts'] = [sum(word in row[j]['text'] for row,word in zip(batch[2:],TARGETS)) for j in (1,2)]
        records.extend(batch)
    totals = summarize(records,arm=='KUP')
    totals['facts'] = [sum(g['facts'][i] for g in detail.values()) for i in (0,1)]
    return path,index,detail,totals


def fixed_rows(run):
    rows = fixed(RUN/run)
    count = 0
    for row,(expected,_) in zip(rows,common.requests_for_test()):
        check(all(row[k]==v for k,v in expected.items()), run+' fixed prompt')
        check(row['correct'] is all(re.search(pattern,row['text']) for pattern in expected['facts']), 'fact mismatch')
        count=status(row,'disabled' if run=='llmU0' else 'reset' if row['turn']==1 else 'hit',count)
    return rows


def normalized(body):
    out = body.copy()
    if 'kv_session_id' in out:
        sid = out['kv_session_id']
        check(re.match(r'^[a-f0-9]{32}.+',sid), 'invalid session')
        out['kv_session_id'] = sid[32:]
    return out


def differential(run, count):
    rows = read(RUN/run/'kv.json')['rows']
    # Reconstruct the probe with archived baseline replies in place of every HTTP call.
    refs = iter(r['a'] for r in rows if r['name'] != 'cancel')
    expected = kv_diff.collect(argparse.Namespace(tokens=24,repeats=3,skip_cancel=False),
                               call=lambda *_:next(refs))
    check(len(rows)==len(expected)==26, 'differential length')
    check(len({r['body']['kv_session_id'][:32] for r in rows if 'kv_session_id' in r['body']})==1, 'session prefix changed')
    pairs = []
    baseline = count
    for r,e in zip(rows,expected):
        name = r['name']
        check(name==e['name'] and normalized(r['body'])==normalized(e['body']), name+' changed body')
        if name=='cancel':
            check('a' not in r and 'b' not in r, 'cancel should have no pair')
            continue
        check(r['expected']==e['expected'], name+' expected reason')
        status(r['a']['usage'],'unkeyed' if name=='unkeyed' else 'reset',baseline)
        count=status(r['b']['usage'],e['expected'],count)
        pairs.append((name,r['a'],r['b']))
    return pairs,[normalized(r['body']) for r in rows]


def stream(path, common_rows):
    rows = read(path)['rows']
    names = [f'{p}-{i}' for p in ('hanzi','unicode','cut') for i in (1,2,3)]
    names += [f"{r['topic']}-{r['turn']}" for r in common_rows]
    check([r['name'] for r in rows]==names, 'stream order')
    for i,r in enumerate(rows):
        reason = 'reset' if r['name'].endswith('-1') or r['name'].startswith('cut-') else 'hit'
        check(r['kv_reason']==reason and r['kv_hit'] is (reason=='hit') and
              (r['kv_cached_tokens']>0 if reason=='hit' else r['kv_cached_tokens']==0), 'stream path')
        check(not r['errors'] and r['ids_checked'] and len(r['token_ids'])==r['completion_tokens'] and
              r['reference']==r['text']==''.join(x['text'] for x in r['chunks']), 'stream mismatch')
        check(('�' in r['text'])==r['truncated_suffix']==(r['name']=='cut-1'), 'unexpected replacement')
        if i>=9:
            check(all(r[k]==common_rows[i-9][k] for k in ('text','token_ids','kv_cached_tokens')), 'stream common mismatch')
    return sum(r['kv_hit'] for r in rows),sum(len(r['split_indices']) for r in rows)


def gateway(path, index):
    rows = lines(path)
    check([r['id'] for r in rows]==['w00_weather','w03_fruits','n02_short_command'] +
          [f's1_t{i:02}' for i in range(1,7)], 'voice order')
    stats = []
    previous = 0
    for i,r in enumerate(rows):
        m = r['metrics']
        u = m['llm_usage']
        check(r['replies']==len(r['asr'])==1 and not (r['multi_epoch'] or r['error'] or r['compromised'] or
              m.get('history_uncommitted')), 'voice incomplete')
        clauses = [e for _,e in r['events'] if e['type']=='tts_clause']
        check(clauses and not any(e['failed'] or e['tail_cut'] for e in clauses), 'voice clause failure')
        check(not u.get('kv_token_ids') and u.get('kv_last_sample') is None, 'unexpected debug mode')
        status(u,'hit' if u['kv_hit'] else 'reset')
        check(u['kv_hits']>=previous+int(u['kv_hit']), 'gateway counter')
        previous = u['kv_hits']
        if i>=3:
            t = i-2
            ref,_,c = index['MM',t,'reuse']
            check(r['asr']==[c['body']['messages'][-1]['content']] and r['reply']==c['source']==ref['text']
                  and u['prompt_tokens']==ref['prompt_tokens'], 'voice vs MM mismatch')
            check(u['kv_cached_tokens'] <= (stats[-1]['prompt_tokens'] if stats else 0), 'gateway reuse cap')
            if t>=3:
                check(r['expect']==[[TARGETS[t-3]]] and not r['exclude'], 'gateway fact rules')
            stats.append(u)
        else:
            check(u['kv_hit'] is False, 'independent question hit')
    return rows,stats


def long_run(path, required, manifest):
    raw = path.read_text().splitlines() if path.exists() else []
    if len(raw)<84:
        check(not required, f'long09 incomplete ({len(raw)}/84), report unchanged')
        return [f'生成本报告时本地有 {len(raw)}/84 条记录，未计入结果。归档齐全后可执行下方严格复核命令。']
    check(len(raw)==84,'long09 extra rows')
    scripts = ['llm/common.py','llm/long_kv.py']
    if any('long_paced.py' in c for c in read(path.parent/'invocation.json')['commands']):
        scripts.append('llm/long_paced.py')
        temp = path.parent/'thermal.jsonl'
        observations = lines(temp)
        check(len(observations)==84 and all(10000<=r['start_mC']<=77000 for r in observations), 'thermal admission')
        manifest.append(temp)
    check(meta('long09','KUP',scripts)==meta('llmPrompt02','KUP',[]), 'long09 model')
    manifest.append(path)
    ordered = list(long_kv.ordered(list(long_kv.plan())))
    check(len(ordered)==84, 'long plan size')
    pairs, counts, reasons = {}, 0, Counter()
    for i,((c,cold),s) in enumerate(zip(ordered,raw),1):
        r = json.loads(s)
        check(r['case']==c and r['cold'] is cold, f'long09:{i} plan')
        reason = 'reset' if cold else c['reason']
        counts = status(r['out'],reason,counts)
        if not cold:
            reasons[reason]+=1
        pairs.setdefault((c['session'],c['turn']),{})[cold]=(r['out'],i)
    records = [(f'{j}/{t}',p[True][0],p[False][0]) for (j,t),p in sorted(pairs.items())]
    result = summarize(records,True)
    tails=result['tails']
    details = [f"{link(path,'long09')} 共 {result['exact']}/42 对等价。真实命中 {result['hit_exact']}/{result['hits']} 对等价，共复用 {result['cached']} 个 token。其余为 reset {reasons['reset']} 次、history {reasons['history']} 次。",
               f"最大输入 {result['max_prompt']} 个 token，命中后新算 {min(tails)}–{max(tails)} 个，其中 {sum(t>64 for t in tails)} 次超过 64。历史采用预设回复，检查输出漂移和缓存边界，未把历史中的预设答案计为模型召回。"]
    for key,p in pairs.items():
        if identity(p[True][0])!=identity(p[False][0]):
            details.append(f"- 会话 {key[0]} 第 {key[1]} 轮，{link(path,'冷',p[True][1])} 与 {link(path,'复用',p[False][1])} 输出不同。")
    return details


def render(required=False):
    check(__debug__, 'run without -O for upstream plan checks')
    os.chdir(ROOT)  # The archived plan builders resolve paths from the evaluation root.
    plan = list(spoken_diff.plan())
    env = {'llmU0':meta('llmU0','U0',['llm/common.py']), 'fitZP04':meta('fitZP04','ZP',['voice.py'])}
    cold = fixed_rows('llmU0')
    manifest = [RUN/'llmU0/common.json']
    sp, fx, kv, diffs, controls, bodies = {}, {}, {}, {}, {}, {}
    for arm,n in ARMS.items():
        env[n] = meta(n,arm,['llm/common.py','llm/kv_diff.py'])
        env['spoken04'+arm] = meta('spoken04'+arm,arm,['llm/common.py','llm/spoken_diff.py'])
        sp[arm] = spoken(arm,plan)
        rows = fixed_rows(n)
        fx[arm] = summarize([(f"{x['topic']}-{x['turn']}",x,y) for x,y in zip(cold,rows)],arm=='KUP')
        fx[arm]['facts'] = [sum(x['correct'] for x in group) for group in (cold,rows)]
        diffs[arm] = [(i,x,y) for i,(x,y) in enumerate(zip(cold,rows)) if not x['correct'] or not y['correct']]
        pairs,bodies[arm] = differential(n,rows[-1]['kv_hits'])
        controls[arm] = [identity(a) for _,a,_ in pairs]
        kv[arm] = summarize(pairs,arm=='KUP')
        manifest.extend((sp[arm][0],RUN/n/'common.json',RUN/n/'kv.json'))
    check(len(set(env.values()))==1, 'binary or model directory changed')
    check(bodies['KU']==bodies['KUP'] and controls['KU']==controls['KUP'], 'different KV controls')
    binary,model = env['llmU0']
    cross = {m:sum(identity(sp['KU'][1][g,t,m][0])==identity(sp['KUP'][1][g,t,m][0])
                   for g in GROUPS for t in range(1,7)) for m in ('cold','reuse')}
    stream_path = RUN/'llmPrompt02/stream_check.json'
    hits,splits = stream(stream_path,fixed_rows('llmPrompt02'))
    src = 'llm/stream_check.py'
    stream_same = [v for k,v in read(RUN/'llmPrompt02/sha.json').items() if k.endswith('/'+src)]==[digest(ROOT/src)]
    voice_path = RUN/'fitZP04/voice.jsonl'
    voice,usage = gateway(voice_path,sp['KUP'][1])
    manifest.extend((stream_path,voice_path))
    long_section = long_run(RUN/'long09/long.jsonl', required, manifest)
    def changes(data):
        return '变化轮次为 ' + '、'.join(data['changed']) if data['changed'] else '无变化'
    def fact_total(data):
        return '→'.join(map(str,data['facts']))
    def ref(arm,g,t,mode):
        return link(sp[arm][0],mode,sp[arm][1][g,t,mode][1])
    def example(arm,g,t):
        return '、'.join(f"{ref(arm,g,t,m)}『{sp[arm][1][g,t,m][0]['text']}』" for m in ('cold','reuse'))
    def fixed_link(n,i):
        path = RUN/n/'common.json'
        nums = [j for j,s in enumerate(path.read_text().splitlines(),1) if s.strip().startswith('"topic":')]
        return link(path,n,nums[i])
    parts = ['# KV 复用实测复核 · spoken04、llmPrompt02 与 fitZP04','',
             f"按{link(ROOT/'llm/kv.patch','归档补丁',166)}，KUP（prompt-only）只复用上一轮输入范围内的 KV，KU（full）允许继续复用生成阶段写入的 KV。以下结论只覆盖归档中的请求。",'',
             '| 记录 | 等价对 / 全部配对 | 等价命中 / 真实命中 | 缓存 token 合计 | 文本变化对 | 事实通过数，对照→复用 |',
             '|---|---:|---:|---:|---:|---:|']
    for title,groups in [('口语',{a:sp[a][3] for a in ARMS}),('固定',fx),('差分',kv)]:
        for arm,r in groups.items():
            facts = fact_total(r)+(' / 16' if title=='口语' else ' / 24') if 'facts' in r else '无事实评分'
            parts.append(f"| {title} {arm} | {r['table']} | {facts} |")
    total = {a:[sp[a][3],fx[a],kv[a]] for a in ARMS}
    def conclusion(a):
        return f"{a} 在三组中复用 {sum(x['cached'] for x in total[a])} 个 token，{sum(x['hit_exact'] for x in total[a])}/{sum(x['hits'] for x in total[a])} 次命中的输出与对照等价"
    parts += ['', conclusion('KUP')+'。'+conclusion('KU')+'。口语问题和差分轮次有重复，不能将命中数视作独立问题数。', '', '等价要求回复原文、完整生成 token ID 序列、最后一次采样值、输入 token 数均相同，并核对生成长度。表内真实命中要求 `kv_hit=true`、`kv_reason=hit`、缓存长度大于零且小于当前输入长度，并核对逐次累计值。冷对照、首轮和负控不进入命中分母。','',
              '## 同一口语历史，输出一致仍可能答错','',
              f"由{link(ROOT/'llm/spoken_diff.py','口语探针')}重建 {link(RUN/'devMK/voice.jsonl','M')} 和 {link(RUN/'devP/voice.jsonl','P')} 两套历史，首字母指历史、次字母指系统提示词。两套历史使用相同音频和识别文本，每一轮带入已存回复，避免本轮生成差异影响下一轮。每组 6 轮，各执行一遍逐轮重置、一遍首轮重置后复用。两种策略冷对照互比 {cross['cold']}/24 一致，复用互比 {cross['reuse']}/24 一致。",'',
              '| 组别 | KUP 等价 | KU 等价 | KUP 事实 / 4 | KU 事实 / 4 | KU 变化轮次，链接到复用原文 |','|---|---:|---:|---:|---:|---|']
    for g in GROUPS:
        p,f = sp['KUP'][2][g],sp['KU'][2][g]
        changed = '、'.join(link(sp['KU'][0],s[2:],sp['KU'][1][g,int(s[2:]),'reuse'][1]) for s in f['changed']) or '无'
        parts.append(f"| {g} | {p['exact']}/6 | {f['exact']}/6 | {fact_total(p)} | {fact_total(f)} | {changed} |")
    parts += ['', '口语第 3–6 轮依次检查“小明、北京、芒果、香菜”是否出现，16 个检查点来自四次重放同一组问题。关键词不检查主语、否定或自相矛盾。','',
              f"- KUP 的 PP 第 3 轮，{example('KUP','PP',3)}。两次都未答出姓名。",
              f"- KU 的 PM 第 3 轮，{example('KU','PM',3)}。姓名关键词丢失。",
              f"- KU 的 PM 第 4 轮，{example('KU','PM',4)}。冷对照命中北京，但‘我’的指代有歧义。",'',
              '## 固定历史与独立差分','',
              f"固定历史按{link(ROOT/'llm/common.py','原始问题与规则')}重算请求哈希和事实正则。U0 关闭复用，KU {changes(fx['KU'])}，KUP {changes(fx['KUP'])}。下表保留至少一侧未通过的回复。",'',
              '| 题目 | 关闭复用 | KUP | KU |','|---|---|---|---|']
    for i in sorted(set(i for rows in diffs.values() for i,_,_ in rows)):
        row = cold[i]
        cells = [f"{fixed_link(n,i)} {read(RUN/n/'common.json')['rows'][i]['text']}" for n in ('llmU0','llmPrompt02','llmKU')]
        parts.append(f"| {row['topic']}-{row['turn']} | "+' | '.join(cells)+' |')
    parts += ['', f"独立差分以归档中的冷回复重建{link(ROOT/'llm/kv_diff.py','原始请求')}。去掉随机会话前缀后，两臂的请求、冷对照结果一致。每臂有 9 次真实命中、16 次未命中对照，另有 1 次主动取消无输出配对。取消后重新发起的请求返回 `cold`。KU {changes(kv['KU'])}，KUP {changes(kv['KUP'])}。",'',
              '按缓存长度追溯，若本轮复用长度超过上一轮输入长度，可直接覆盖上轮生成行。后续命中即使未超界，也可能保留此前覆盖过的行。各组 KU 输出变化中，直接覆盖 / 可能继承的对数为 '+ '、'.join(f"{k} {r['sources']['direct']}/{r['sources']['inherited']}" for k,r in [('口语',sp['KU'][3]),('固定',fx['KU']),('差分',kv['KU'])])+'。KUP 逐次核对均未越过上一轮输入。长度能定位风险范围，单凭这些观测无法确定底层数值机制。','',
              f"{link(stream_path,'流式记录')} 33 条拼接文本均与归档参考一致，记录有 {hits} 次命中、{splits} 个拆分前缀。唯一的替换字符来自刻意截断的 `cut-1`。其中 24 条与固定历史的文本和 ID 重复，不累计为独立样本。"+('' if stream_same else '本地流式探针与归档哈希不同，本次仅核查原始字段和分块文本，未重新运行分词器。'),'',
              '## fitZP04 网关最终回复','']
    n = sum(u['kv_hit'] for u in usage)
    score = sum(w in r['reply'] for r,w in zip(voice[5:],TARGETS))
    parts += [f"最终回复可见命中 {n}/9，其中 s1 续轮 {n}/5，复用 {sum(u['kv_cached_tokens'] for u in usage)} 个 token。s1 提问与 MM 最后用户消息相同，回复文本和输入长度均与 KUP 的 MM 重放 6/6 一致，目标词 {score}/4。网关未导出 token ID，也没有这里同条件的全链路 KU 对照，只能核对可见文本和用量。",'',
              '| 轮次 | 输入 token | 缓存 token | 最终状态 | 累计命中 | 最终回复 |','|---|---:|---:|---|---:|---|']
    for i,(r,u) in enumerate(zip(voice[3:],usage),4):
        parts.append(f"| {link(voice_path,r['id'],i)} | {u['prompt_tokens']} | {u['kv_cached_tokens']} | {u['kv_reason']} | {u['kv_hits']} | {r['reply']} |")
    m = voice[4]['metrics']
    parts += ['', f"第 2 轮最终用量是 `{usage[1]['kv_reason']}`、缓存 {usage[1]['kv_cached_tokens']}，服务累计命中从 {usage[0]['kv_hits']} 增至 {usage[1]['kv_hits']}。{link(voice_path,'事件记录',5)}中 spec_adopt={m['spec_adopt']}、spec_discard={m['spec_discard']}，{link(voice_path.parent/'gw.log','网关日志',37)}缺少逐次缓存归因，不能将累计数的额外一次命中计给这条最终回复。",'',
              '## long09 边界复核','',*long_section,'', '## 复现与归档','',
              f"{link(Path(__file__).resolve(),'可执行复核脚本')}仅在本地读取归档。所有纳入批次的 LLM 服务二进制 SHA-256 均为 `{binary}`，模型目录均指向 `{Path(model).name}`，启用实时预填充分桶。目录一致无法证明权重逐字节相同。",'',
              '在评测根目录运行，默认输出 Markdown，`--write` 重建本报告，`--require-long` 在 long09 缺失或不完整时拒绝写入。','',
              '```sh','./llm/kv_review/prompt_evidence.py --write','./llm/kv_review/prompt_evidence.py --require-long --write','```','',
              '| 归档记录 | 运行环境 | 原始记录 SHA-256 |','|---|---|---|']
    for path in manifest:
        parts.append(f"| {link(path,path.parent.name+'/'+path.name)} | {link(path.parent/'env.json','环境')} · {link(path.parent/'sha.json','哈希')} | `{digest(path)}` |")
    return '\n'.join(parts)+'\n'


def validate_links(text):
    for url in re.findall(r'\]\((file://[^)]+)\)',text):
        parsed = urlparse(url)
        path = Path(unquote(parsed.path))
        check(path.is_file(), 'missing evidence '+url)
        if parsed.fragment:
            check(1 <= int(parsed.fragment[1:]) <= len(path.read_text().splitlines()), 'bad line '+url)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='Replace sibling prompt_evidence.md after checks')
    parser.add_argument('--require-long', action='store_true', help='Require complete long09 archive')
    args=parser.parse_args()
    try:
        text = render(args.require_long)
        validate_links(text)
    except (AssertionError, ValueError, OSError, KeyError, StopIteration) as exc:
        parser.error(f'archive check failed: {exc!r}')
    if args.write:
        output = HERE/'prompt_evidence.md'
        output.write_text(text)
        print(output)
    else:
        print(text,end='')


if __name__=='__main__':
    main()
