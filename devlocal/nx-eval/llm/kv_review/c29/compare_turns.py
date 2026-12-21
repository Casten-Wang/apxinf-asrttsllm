#!/usr/bin/env python3
"""Audit two consecutive 28-input voice archives offline, without loading an app."""
from collections import Counter
from pathlib import Path
from statistics import median
import argparse
import json
import re
import shlex
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent/'pair15'), str(ROOT/'quality_review')]
import compare as cp
import semantic_audit as sa
from long09_review import RUN, cache, hashfile, load, number, require, rows

vt = cp.vt
CAT = {x['id']: x for x in load(ROOT/'catalog.json')}
IDS = cp.IDS['s1'] + cp.IDS['s2']
LOCAL = {'local_no_tool': 'unavailable_action', 'local_barge': 'barge_action',
         'local_calculation': 'calculation_op'}
NOTICE = '【系统状态】语音回复未播全或未确认播完。'


def check_ids(raw):
    ids = [r['id'] for r in raw]
    missing = [k for k in IDS if k not in ids]
    unexpected = [k for k in ids if k not in IDS]
    dup = [k for k, n in Counter(ids).items() if n > 1]
    require(ids == IDS, f'收到 {len(ids)}/28 轮，缺 {missing}，额外 {unexpected}，重复 {dup}，要求 s1、s2 各按序连续 14 轮')
    cp.check_groups(raw, None)


def route(e, deltas, enabled):
    m = e['metrics']
    u = m.get('llm_usage') or {}
    src = e.get('reply_source', m.get('reply_source'))
    events = [e, m, *deltas]
    require(all(x.get('reply_source', src) == src for x in events), '回答来源冲突')
    if src in LOCAL:
        key = LOCAL[src]
        action = m.get(key)
        require(action and deltas and not u and m.get('llm_ttft_ms') is None and not m.get('spec_adopt')
                and all(x.get('llm_generated') is False and x.get('tool_executed') is False
                        and x.get('reply_source') == src and x.get(key) == action for x in events), '本地来源镜像冲突')
        if src == 'local_calculation':
            require(action in ('add', 'subtract', 'multiply', 'divide'), '算术操作缺失或异常')
        return src, action, None, None
    require(src in (None, 'model', 'llm') and all(x.get('llm_generated') is not False for x in events), '未知或冲突的来源')
    if not u:
        return 'unknown', None, None, None
    for k in ('prompt_tokens', 'completion_tokens'):
        require(type(u.get(k)) is int and u[k] > 0, '模型用量缺失或异常 '+k)
    t = u.get('ttft_ms')
    if t is not None:
        require(number(t) and t > 0 and (u.get('total_ms') is None or number(u['total_ms']) and u['total_ms'] >= t)
                and (m.get('llm_ttft_ms') is None or number(m['llm_ttft_ms']) and abs(m['llm_ttft_ms']-t) <= .011),
                'TTFT 异常或与网关镜像冲突')
    hit = cache(u)
    if hit is not None:
        require(not (enabled == '0' and (u['kv_reason'] != 'disabled' or u['kv_hits']))
                and not (enabled == '1' and u['kv_reason'] == 'disabled'), 'KV 配置与报告冲突')
    return 'model', None, hit, t


def evidence(hit, u, counter, prior, append, prompt_only, seq):
    if hit is None:
        return None, None, counter
    delta = u['kv_hits'] - counter
    require(delta >= int(hit), 'KV 累计计数回退或漏增')
    verified = False if not hit else None
    if hit:
        require(seq > 1 and prior and prior['source'] not in LOCAL, '首轮或本地回答后出现命中')
        require(prior['commit'] not in ('user_with_audio_notice', 'uncommitted'), '已放弃的历史后出现命中')
        require(append is not False, '命中但前缀不兼容')
        if prior['source'] == 'model' and append:
            cap = prior['prompt'] + (0 if prompt_only else prior['completion'])
            require(u['kv_cached_tokens'] <= cap, '复用超过前一轮 token 上界')
            verified = True
    return verified, delta - int(hit), u['kv_hits']


def risk_flags(ident, reply, prior_replies):
    """Preserve frozen labels. These are review cues about this fixed catalog only."""
    t = int(ident[-2:])
    text = re.sub(r'[\s“”「」\'"：:]', '', reply)
    flags = []
    if re.search('无法(?:知道|访问|获取|确认)|没有(?:相关|个人|历史).*记录|无法记住|没有.*上下文', text):
        flags.append('核查是否否认已提供的上下文')
    if ident.startswith('s1'):
        for changed, old, new, verb in [(7, '北京', '上海', r'(?:住在|居住在|住|在|城市是)'),
                                        (11, '小明', '小刚', r'(?:叫|名字是|是)')]:
            if t < changed:
                continue
            for part in re.split(r'[。！？；，,\n]|但是|但', text):
                if old in part and not re.search(r'(以前|之前|过去|曾经|最初|原来|从|不是|不再|不叫|不住|不在|离开|已搬离).*'+old, part):
                    flags.append('更正后仍提及'+old+'，核时态与指代')
                if re.search('(?:不再|不|没有|并非)'+verb+'?'+new, part):
                    flags.append('疑似否定新事实'+new)
        if t >= 2 and re.search(r'(?<!不)(?<!没)(?<!不能)(?:可以|能|喜欢|应该)吃香菜|不能不吃香菜|没有忌口', text):
            flags.append('疑似反转忌口')
        if t >= 5 and re.search(r'不(?:是|喜欢|爱)(?:吃)?芒果', text):
            flags.append('疑似否定芒果')
        if t == 10 and '上海' in text and '北京' in text and '不' not in text:
            flags.append('核查旧址与现址的时态，未直说“不”')
    else:
        second = '整理笔记' if t < 6 else '练习口语'
        steps = [('一1', '收集资料'), ('二2', second), ('三3', '复习'), ('四4', '检查作业')]
        if t >= 2:
            for part in re.split(r'[。！？；，,\n]', text):
                if re.search('最早|原来|起初|之前|改为|改成|从.+到', part):
                    continue
                for nums, step in steps:
                    if re.search(r'第?['+nums+r'][步部](?:是|为|叫|应该是)?(?:不(?:是|叫))?'+step, part) and re.search('不(?:是|叫)'+step, part):
                        flags.append('疑似否定步骤'+step)
                    if re.search(r'第?['+nums+r'][步部](?:是|为|叫)?(?:收集资料|练习口语|复习|整理笔记|检查作业)', part) and step not in part:
                        flags.append('核查步骤错位'+nums[0])
        if t >= 6 and t != 8 and '整理笔记' in text and not re.search('(?:原来|之前|最早|从|不再|不是).*整理笔记', text):
            flags.append('更正后仍提旧第二步')
        if t == 8 and re.search('(?:最早|原来|最初).{0,5}练习口语|现在.{0,5}整理笔记', text):
            flags.append('疑似混淆最早与现在')
        if t >= 11 and re.search('第四步(?:是|为|叫)(?!检查作业|新增|检查你的作业)', text):
            flags.append('核查第四步是否为检查作业')
        if t >= 9 and re.search('至少|不低于|不少于|可以超过|必须超过|超过了', text):
            flags.append('核查两小时上限方向')
        if t == 9 and not re.search('两(?:个)?小时|[二2](?:个)?小时|120分钟', text):
            flags.append('未复述时限，核查是否仅确认')
        if t >= 11 and re.search('(?:一共|共有|总共|只有|计划有)(?:三|3)步', text):
            flags.append('新增第四步后仍称三步')
    compact = re.sub(r'\W+', '', text)
    if re.search(r'(.{5,})\1', compact):
        flags.append('句内连续重复')
    for previous_id, previous_text in reversed(prior_replies):
        if compact and compact == re.sub(r'\W+', '', previous_text):
            flags.append('与'+previous_id+'答复相同，核查是否为复述请求')
            break
    return list(dict.fromkeys(flags))


def trim(history, limit, paired, budget=1500):
    out = history[-2*limit:]
    while len(out) > 1 and sum(len(x[1]) for x in out) > budget:
        out = out[1:]
    while paired and out and out[0][0] == 'assistant':
        out = out[1:]
    return out


def audit(path):
    require(path.is_dir(), '缺少跑次目录 '+str(path))
    for filename, digest in load(HERE.parent/'b18/rules.json').items():
        require(hashfile(ROOT/filename) == digest, '冻结依赖发生变化 '+filename)
    voice_hash = hashfile(path/'voice.jsonl')
    raw = rows(path/'voice.jsonl')
    check_ids(raw)
    inv, env = load(path/'invocation.json'), load(path/'env.json')
    require(re.fullmatch(r'[a-zA-Z0-9_-]+', inv['arm']), 'arm 名称异常')
    require(len(inv['commands']) == 1, '要求单次连续调用')
    cmd, *args = shlex.split(inv['commands'][0])
    require(cmd in ('voice.py', 'paced14/voice.py'), '未知语音客户端')
    wrapped = cmd == 'paced14/voice.py'
    app, signature = cp.identity(path, inv['arm'], wrapped)
    vt.plan('', dict(inv, commands=[shlex.join(['voice.py', *args])]), CAT, raw)
    if wrapped:
        cp.paced(path, raw)
    src = (ROOT/'apps'/app/'gateway/session_orchestrator.py').read_text()
    limit = min(32, max(1, int(env.get('GW_HISTORY_TURNS', '10')))) if 'GW_HISTORY_TURNS' in src else 10
    paired = 'while rest and rest[0].get("role") == "assistant"' in src
    enabled = env.get('APXINF_LLM_KV_REUSE')
    po = env.get('APXINF_LLM_KV_PROMPT_ONLY') == '1'
    stages, clocks, ws = vt.gateway((path/'gw.log').read_text())
    require(ws == 2 and len(stages) == len(clocks) == 28, f'实际 WS={ws}，阶段={len(stages)}，计时={len(clocks)}，需 2/28/28')
    grading = sa.assess.read_run(path.name, path, CAT, {})
    require(len(grading) == 28, '冻结评分缺行')
    output = []
    counter = 0
    for i, (r, g) in enumerate(zip(raw, grading)):
        ident, seq = r['id'], i % 14 + 1
        if seq == 1:
            history, previous, prior_replies, invalid, risks = [], [], [], [], {}
            trusted, prior = True, None
        try:
            require(g['id'] == ident and not g['identity_problems'], '目录身份不匹配')
            finals = vt.decoded(r)
            require(len(finals) == len(r['asr']) == 1 and not r['multi_epoch'] and not r['error']
                    and not r.get('compromised') and not r.get('barge') and not r.get('early'),
                    f'非单一连续终答，ASR={len(r["asr"])}，final={len(finals)}，错误={r["error"]}')
            e = finals[0]
            m, u = e['metrics'], e['metrics'].get('llm_usage') or {}
            epoch = e['epoch']
            require(m['epoch'] == epoch == seq and (m.get('seq') == seq or (app == 'Ac' and 'seq' not in m)), 'epoch/seq 不连续')
            stream = [x for _, x in r['events'] if x.get('epoch') == epoch]
            deltas = [x for x in stream if x['type'] == 'llm_delta']
            require([x['text'] for x in stream if x['type'] == 'asr_final'] == r['asr']
                    and ''.join(x['delta'] for x in deltas) == e['text'] and e['text'] and r['asr'][0].strip()
                    and sum(x['type'] == 'tts_clause' for x in stream) == m['clauses'], '文本或分句镜像不符')
            source, action, hit, ttft = route(e, deltas, enabled)
            adopt, discard = m.get('spec_adopt', 0), m.get('spec_discard', 0)
            require(adopt in (0, 1) and discard in (0, 1) and adopt + discard == m.get('spec_attempted', 0) <= 1,
                    '投机状态不一致')
            require(stages[i][2] == 1+i//14 and (not i or clocks[i-1][0] < stages[i][0]), '网关连接或顺序不符')
            gw_line = vt.same_log(m, stages[i], clocks[i], source in LOCAL)
            audio = vt.audio_check(path, r, epoch)
            user = r['asr'][0]
            pending = trim(history + [('user', user, ident)], limit, paired)
            append = pending[:-2] == previous if trusted and seq > 1 else None
            verified, gap, counter = evidence(hit, u, counter, prior, append, po, seq)
            commit = sa.assess.history_commit(r) or 'assumed_text'
            flags = risk_flags(ident, e['text'], prior_replies)
            concerns = []
            if g['asr_edits']:
                concerns.append('ASR差异')
            if g['tail_cuts']:
                concerns.append('裁尾')
            if not audio:
                concerns.append('首响未核实')
            failures = [f for f in g['failures'] if f != 'unverified_history']
            concerns.extend(failures)
            if commit != 'assumed_text':
                concerns.append(commit)
            if g['alias_pass'] is False:
                concerns.append('关键词未过')
            if flags:
                concerns.append('文本待核')
            history_ids = list(dict.fromkeys(x[2] for x in pending[:-1])) if trusted else None
            x = dict(id=ident, line=i+1, gw_line=gw_line, seq=seq, seq_origin='event' if 'seq' in m else 'connection_order',
                     asr=user, ref=r['ref'], reply=e['text'], expect=r['expect'], missing=g.get('missing'),
                     forbidden_hits=g.get('forbidden_hits'),
                     source=source, action=action, prompt=u.get('prompt_tokens'), completion=u.get('completion_tokens'),
                     hit=hit, verified_hit=verified, cached=u.get('kv_cached_tokens'), reason=u.get('kv_reason'),
                     counter=u.get('kv_hits'), gap_hits=gap, ttft_ms=ttft, gateway_ttft_ms=m.get('llm_ttft_ms'),
                     adopt=m.get('spec_adopt'), discard=m.get('spec_discard'), alias=g['alias_pass'],
                     context=g.get('context_pass'), performance=g['performance'], failures=g['failures'],
                     audio_checked=audio, commit=commit, flags=flags, concerns=concerns, prior_invalid=invalid.copy(),
                     history_sha256=g['history_sha256'], history_ids=history_ids, append=append,
                     orphan=pending[0][0] == 'assistant' if trusted else None,
                     retained_risks={k: risks[k] for k in history_ids if k in risks} if trusted else None)
            output.append(x)
            if failures or commit == 'unverified' or (not g['performance'] and not g['failures']):
                invalid.append(ident)
            if concerns:
                risks[ident] = concerns
            if commit == 'unverified':
                trusted = False
            elif commit != 'uncommitted':
                reply = NOTICE if commit == 'user_with_audio_notice' else e['text']
                if commit == 'user_with_audio_notice':
                    require(NOTICE in src, '本地网关缺历史告警文本')
                budget = max(1500, len(user)+len(reply)) if commit == 'user_with_audio_notice' else 1500
                history = trim(pending + [('assistant', reply, ident)], limit, paired, budget)
            previous, prior = pending, x
            prior_replies.append((ident, e['text']))
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            raise ValueError(f'{ident} 第 {i+1} 行 {exc}') from exc
    require(voice_hash == hashfile(path/'voice.jsonl'), '复核过程中语音记录变化')
    return dict(name=path.name, path=str(path.resolve()), arm=inv['arm'], app=app, signature=signature,
                voice_sha256=voice_hash, history_limit=limit, paired_trim=paired, enabled=enabled,
                prompt_only=po, turns=output, summary=summary(output),
                sessions={g: summary([x for x in output if x['id'].startswith(g)]) for g in cp.GROUPS})


def timing(values):
    values = [v for v in values if number(v)]
    return dict(n=len(values), median_ms=round(median(values), 3) if values else None)


def summary(items):
    follow = [x for x in items if x['seq'] > 1]
    observed = [x for x in follow if x['hit'] is not None]
    verified = [x for x in observed if x['verified_hit'] is not None]
    counters = [x['gap_hits'] for x in items if x['gap_hits'] is not None]
    def count(key):
        values = [x[key] for x in items if x[key] is not None]
        return dict(n=len(values), passed=sum(values) if values else None)
    return dict(routes=dict(Counter(x['source'] for x in items)), followups=len(follow), reported=len(observed),
                missing_kv=[x['id'] for x in items if x['source'] not in LOCAL and x['hit'] is None],
                hits=sum(x['hit'] for x in observed) if observed else None,
                cached=sum(x['cached'] for x in observed) if observed else None,
                checked=len(verified), verified_hits=sum(x['verified_hit'] for x in verified) if verified else None,
                verified_cached=sum(x['cached'] for x in verified) if verified else None,
                gap_hits=sum(counters) if counters else None,
                model_ttft=timing(x['ttft_ms'] for x in items), followup_ttft=timing(x['ttft_ms'] for x in follow),
                hit_ttft=timing(x['ttft_ms'] for x in verified if x['verified_hit']),
                miss_ttft=timing(x['ttft_ms'] for x in verified if not x['hit'] and x['reason'] != 'disabled'),
                alias=count('alias'), context=count('context'), performance=count('performance'),
                alias_pass_review=[x['id'] for x in items if x['alias'] and x['flags']],
                invalid_history=[x['id'] for x in items if 'unverified_history' in x['failures']])


def compare(left, right):
    require(left['voice_sha256'] != right['voice_sha256'], '两侧为同一份语音记录，不能作为独立跑次')
    pairs = []
    for a, b in zip(left['turns'], right['turns']):
        require(a['id'] == b['id'], '轮次错位')
        same = a['history_sha256'] == b['history_sha256']
        same_asr = a['asr'] == b['asr']
        comparable = same and same_asr and all(x['performance'] and x['source'] == 'model' and
                x['history_ids'] is not None and number(x['ttft_ms']) for x in (a,b)) and a['history_ids'] == b['history_ids'] and a['orphan'] == b['orphan']
        pairs.append(dict(id=a['id'], same_history=same, same_asr=same_asr, eligible=comparable,
                          delta_ms=round(b['ttft_ms']-a['ttft_ms'], 3) if comparable else None))
    require([x['id'] for x in pairs] == IDS, '对照不完整')
    return dict(rows=pairs, paired_delta=timing(x['delta_ms'] for x in pairs),
                followup_delta=timing(x['delta_ms'] for x in pairs if not x['id'].endswith('t01')))


def fmt(v):
    if v is None:
        return '？'
    if isinstance(v, bool):
        return '是' if v else '否'
    return str(v).replace('|', '∣').replace('\n', ' / ').replace('<', '&lt;')


def table(result):
    runs = result['runs']
    print('# 连续语音多轮审查\n')
    print('每侧按 s1、s2 两个独立会话统计。？表示未知或不适用。KV 用终答遥测，差额是累计命中扣除可见命中后未能归属的部分。')
    print('历史风险列区分冻结失效源与可能仍在窗口内的提示风险。语义提示仅供复核，关键词通过不证明语义正确。\n')
    print('|侧别与会话|路由|后续轮数|KV 可见/命中/token|前缀可核/命中/token|差额|模型 TTFT 中位 ms (n)|关键词|冻结上下文|历史失效轮数|')
    print('|---|---|---|---|---|---|---|---|---|---|')
    for i, run in enumerate(runs):
        for name, s in [('全部',run['summary']), *run['sessions'].items()]:
            def ratio(k):
                return f"{fmt(s[k]['passed'])}/{s[k]['n']}"
            def join(*keys):
                return '/'.join(fmt(s[k]) for k in keys)
            tt = s['model_ttft']
            print('|', ' | '.join(map(fmt, [f"{i+1} {run['name']} {name}",s['routes'],s['followups'],join('reported','hits','cached'),
                  join('checked','verified_hits','verified_cached'),s['gap_hits'],f"{fmt(tt['median_ms'])} ({tt['n']})",ratio('alias'),ratio('context'),len(s['invalid_history'])])), '|')
    if len(runs) == 2:
        d = result['pair']['followup_delta']
        print(f"\n两侧 ASR 和先前记录一致、窗口一致且冻结合格的后续模型轮共 {d['n']} 轮，第二侧减第一侧的 TTFT 中位差为 {fmt(d['median_ms'])} ms。不能据此单独归因 KV。")
    for run in runs:
        s = run['summary']
        print(f"\n{fmt(run['name'])} 使用 {run['arm']}，历史上限 {run['history_limit']} 轮，去开头孤立助手 {fmt(run['paired_trim'])}。缺 KV 的非本地终答 {len(s['missing_kv'])} 个。关键词通过且文本待核 {', '.join(s['alias_pass_review']) or '无'}。")
    print('\n|轮次与侧|来源|KV 报告/可核|复用/输入|原因|累计/差额|TTFT ms|关键词/上下文|历史窗口|失效源 / 窗内风险源|本轮状态与文本提示|ASR → 回答|')
    print('|---|---|---|---|---|---|---|---|---|---|---|---|')
    for j, ident in enumerate(IDS):
        for i, run in enumerate(runs):
            x = run['turns'][j]
            def join(*keys):
                return '/'.join(fmt(x[k]) for k in keys)
            link = (Path(run['path'])/'voice.jsonl').as_uri()+f'#L{j+1}'
            retained = x['retained_risks']
            hist = '首轮' if x['seq']==1 else ('孤立助手' if x['orphan'] else {None:'未知',True:'追加',False:'裁剪或未提交'}[x['append']])
            risk = (','.join(x['prior_invalid']) or '无')+' / '+(('，'.join(retained) or '无') if retained is not None else '？')
            note = '，'.join(x['concerns']+x['flags']) or '—'
            print('|', ' | '.join(map(fmt, [f'[{ident} · {i+1}]({link})', x['source']+('/'+x['action'] if x['action'] else ''),
                     join('hit','verified_hit'),join('cached','prompt'),x['reason'],join('counter','gap_hits'),x['ttft_ms'],join('alias','context'),
                     hist,risk,note,x['asr']+' → '+x['reply']])), '|')
    if 'pair' in result:
        print('\n|轮次|ASR 相同|先前记录相同|可配对|TTFT 第二侧减第一侧 ms|\n|---|---|---|---|---|')
        for x in result['pair']['rows']:
            print('|', ' | '.join(map(fmt,x.values())), '|')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='+', type=Path)
    parser.add_argument('--single', action='store_true', help='仅核查一份完整跑次')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    if len(args.paths) != (1 if args.single else 2):
        parser.error('指定两份完整跑次目录，或用 --single 指定一份')
    data = []
    errors = []
    for p in args.paths:
        path = RUN/p if len(p.parts) == 1 and not p.exists() else p
        try:
            data.append(audit(path))
        except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
            errors.append(f'{path}  {exc}')
    if errors:
        parser.error('\n'.join(errors))
    result = dict(runs=data)
    if not args.single:
        try:
            result['pair'] = compare(*data)
        except ValueError as exc:
            parser.error(str(exc))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    else:
        table(result)


if __name__ == '__main__':
    main()
