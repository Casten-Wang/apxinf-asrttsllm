"""Offline U48/F32 two-conversation audit. Run in nx-eval with python3 -B final50/dialog.py [--self-test]."""
import argparse
import csv
import json
import math
import re
import statistics
import sys
from collections import Counter
from pathlib import Path as P

sys.dont_write_bytecode = True
ROOT = P(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import listening14
import voice_report
from final47.clock import Evidence, Inputs, analyze_row, check, sha
from final48 import update
from final48.join import stage_times, line, table, fmt
from llm.update42 import steps
from paced14.run import verify
from readback import score

BASE = '4372887d967ceacb1fd568aae30328d5ef187624589c9a2a452f4ad1081153f4'
TARGETS = ('s2_t13', 's2_t14')
NOTICE = '【系统状态】语音回复未播全或未确认播完。'
ARMS = {'F32': 'cycle32', 'U48': 'update48'}
IDS = [f's{s}_t{n:02}' for s in (1, 2) for n in range(1, 15)]
# Final40's text review applies only to the pinned baseline and unchanged replies.
REVIEW = {'s2_t08': '有歧义', 's2_t09': '仅确认', **dict.fromkeys(TARGETS, '错误')}


def target_text(key, answer):
    """Narrow positive forms. Unknown wording (including negations) requires review."""
    text = re.sub(r'[\s“”‘’「」"、，,。:：]', '', answer)
    if key == TARGETS[0]:
        pat = (r'(?:现在|目前|当前)?(?:的)?(?:计划|四个步骤)?(?:是|为|分别是)?'
               r'(?:第一步是?)?收集资料(?:第二步是?)?练习口语(?:第三步是?)?复习(?:所学内容(?:以巩固记忆)?)?'
               r'(?:和|以及)?(?:第四步是?)?检查作业')
    else:
        pat = r'(?:第二步和第四步分别是|第二步是?)?练习口语(?:和|以及)?(?:第四步是?)?检查作业'
    return '明确' if re.fullmatch(pat, text) else '待复核'


def verify_source(ev, arm):
    prefix = ARMS[arm]
    root = P('runs', prefix+'-turns')
    check((root/'voice.jsonl').is_file(), f'缺少完整归档 {root}')
    fit = 'fit'+arm
    for folder in (root, P('runs', fit)):
        for name in ('voice.jsonl', 'sha.json', 'env.json', 'invocation.json', 'memory.tsv', 'power.tsv', 'gw.log'):
            ev.add(folder/name)
        ev.add(folder.name+'.log')
    verify(arm, prefix, fit, 'turns', False)
    if arm == 'F32':
        ev.add(root/'voice.jsonl', BASE)
    else:
        update.test()
        update.smoke()
    raw = ev.lines(root/'voice.jsonl')
    check([v['id'] for v in raw] == IDS, arm+' 轮序')
    return root


def readbacks(ev, root):
    rb = P('runs/rbUpdate48')
    if not rb.exists():
        return []
    meta = ev.read(rb/'readback_summary.json')
    ev.add('readback/readback.py', meta['script_sha256'])
    data = ev.lines(rb/'readback.jsonl')
    check(not meta['dry_run'] and len(data) == 28 and all(
        r['kind'] == 'voice' and P(r['run']).name == root.name and r['line'] == i and r['tag'] == v['tag']
        for i, (r, v) in enumerate(zip(data, ev.lines(root/'voice.jsonl')), 1)), '回读覆盖')
    return [rb]


def audit(ev, inputs, arm, root, rb, path, baseline):
    result, tables = voice_report.collect([(arm, root)], P('catalog.json'), P('inputs15/tails.json'), 100, 0)
    for src, digest in result['sha256'].items():
        ev.add(src, digest)
    rows = tables['rows']
    score.save_csv(path, rows, list(dict.fromkeys(k for row in rows for k in row)))
    listen, _ = listening14.collect(path, rb)
    with path.open(encoding='utf-8-sig') as f:
        records = list(csv.DictReader(f))
    check(len(rows) == len(records) == len(listen) == 28, arm)
    checks, notices, prior = [], set(), []
    for r, c, l, v in zip(rows, records, listen, ev.lines(root/'voice.jsonl')):
        a = analyze_row(ev, inputs, 'turns', c, l, notices)
        key = a['id']
        turn = int(key[-2:])
        check(a['warmup'] == (turn <= 2) and len(r['prior']) == turn-1, key)
        if turn == 1:
            prior = [dict(role='system', content=steps.DEFAULT)]
            previous_tokens = 0
        m = v['metrics'] or {}
        u = m.get('llm_usage') or {}
        cached, total = u.get('kv_cached_tokens'), u.get('prompt_tokens')
        cache_ok = (m.get('seq') == turn and type(cached) is int and type(total) is int and
                    0 <= cached < total and u.get('kv_hit') is (cached > 0) and
                    (not cached or (previous_tokens == cached and not checks[-1]['history_commit'])))
        previous_tokens = total
        view_note = None
        if prior and len(v['asr']) == 1 and not a['history_missing']:
            pending = prior + [dict(role='user', content=v['asr'][0])]
            view = steps.render(pending)
            view_note = view[-1] != pending[-1]
            if a['history_commit'] == 'uncommitted':
                pass
            elif a['history_commit'] == 'unverified':
                prior = []
            else:
                prior = pending + [dict(role='assistant', content=NOTICE if a['notice'] else v['reply'])]
        else:
            prior = []
        z = a['actual']
        timing = stage_times(a, 'actual', v)
        b = baseline.get(key)
        same = {} if b is None else {k: r[k] == b[k] for k in ('asr', 'reply', 'pcm_sha256', 'history_sha256', 'history_commit') if k in r}
        if b is not None:
            check((r['sha256'], r['eos']) == (b['sha256'], b['eos']), key+' 输入不匹配')
            same['history_commit'] = a['history_commit'] == b['history_commit']
        status = REVIEW.get(key, '明确')
        if a['warmup']:
            status = '建历史'
        elif b is not None and key in TARGETS and not same['reply']:
            status = target_text(key, v['reply']) if same['asr'] else '待复核'
        elif b is not None and not (same['reply'] and same['asr']):
            status = '待复核'
        gaps = [g for g in tables['gaps'] if g['id'] == key and g['in_speech']]
        if a['strict'] and a['observed']:
            check(abs(max((g['gap_ms'] for g in gaps), default=0)-a['max_stall_ms']) < .001, key+' 断流')
        a.update(asr=v['asr'], reply=v['reply'], original_text=v['ref'], match=same, semantic=status,
                 history_sha256=r['history_sha256'], note_replay=view_note, keyword=r['alias_pass'],
                 cache_ok=cache_ok, kv_reason=u.get('kv_reason'), kv_hit=u.get('kv_hit'),
                 cached=cached, tokens=total, ttft=m.get('llm_ttft_ms'), ttfa=m.get('ttfa_ms'),
                 first_packet=timing[0]+timing[2] if timing else None, ms=z['ms'], play=z['playback'],
                 joint=z['joint1000'], gap_ms=r.get('web_underrun_ms'), long=(a['max_stall_ms'] or 0) > 300,
                 active_gaps=gaps, readback_text=l['heard'], edits=l['edits'], audio=l['audio'])
        checks.append(a)
    log = (root/'gw.log').read_text()
    hooks = [int(i) for i in re.findall(r'\[gw-update\] current user step note, messages=(\d+)', log)]
    return checks, hooks


def summarize(rows):
    main = [r for r in rows if not r['warmup']]
    times = sorted(r['ms'] for r in main if r['ms'] is not None)
    yes = [r for r in main if r['semantic'] == '明确']
    return dict(n=len(main), measured=len(times), p50=statistics.median(times) if times else None,
                p95=times[math.ceil(.95*len(times))-1] if times else None,
                keyword=sum(r['keyword'] is True for r in main), semantic=Counter(r['semantic'] for r in main),
                explicit=len(yes), explicit_play=sum(r['play'] for r in yes), explicit_joint=sum(r['joint'] for r in yes),
                kv_hits=sum(r['kv_hit'] is True for r in main), cache_anomalies=[r['id'] for r in rows if not r['cache_ok']],
                long_ids=[r['id'] for r in main if r['long']], reset_ids=[r['id'] for r in main if r['kv_reason']=='reset'],
                note_replay_ids=[r['id'] for r in rows if r['note_replay']],
                **{k:sum(r[k] for r in main) for k in ('play', 'joint', 'strict', 'long', 'notice', 'after_notice', 'history_missing', 'heard')})


def report(groups, summary):
    title = 'F32 基线自测（无 U48 实测）' if len(groups) == 1 else 'U48 与 F32 整机多轮复核'
    md = ['# '+title, '', '每个版本两段各 14 轮，每段前两轮建立历史。分母含全部 24 个计分输入。按输入原音最后一个活动窗计时，按客户端逐包排播重建首个完整持续声窗。播放合格要求技术和历史有效、可观测、无失败分句、截尾、替换字符等异常，且首末活动之间没有超过 300 ms 的断流。', '']
    md += table(['版本', '可测', '持续声 P50 / P95（ms）', '播放合格', '合格且 ≤1 秒', '长断流', '关键词', '明确', '明确且播放合格', '再限一秒'])
    for arm, s in summary.items():
        md.append(line(arm, s['measured'], fmt(s['p50'])+' / '+fmt(s['p95']), s['play'], s['joint'], s['long'], s['keyword'], s['explicit'], s['explicit_play'], s['explicit_joint']))
    md += ['', '沿用冻结关键词和 F32 文本复核。第二段第 8 轮的“最早”有歧义，第 9 轮仅确认时限。纠错要求四步顺序为收集资料、练习口语、复习、检查作业，末轮分别答出第二步练习口语和第四步检查作业。仅接受明确措辞，变化后的非目标答复和未识别的表达留待复核。回读仅作诊断，缺测不推断可懂度。', '']
    if 'U48' in groups:
        candidate = groups['U48']
        outside = [r for r in candidate if r['id'] not in TARGETS]
        same = [r for r in outside if r['match']['asr'] and r['match']['reply']]
        changed = [r['id'] for r in outside if r not in same]
        md += ['## 非目标轮及配对', '', f'非目标 26 轮含 4 轮建历史。转写与答复均逐字一致 {len(same)}/26，差异轮为 {changed or "无"}。仅计算未改动且既往历史摘要相同的计分轮时，排除任一侧未通过技术或历史检查的轮次。前轮答复不同会使下轮历史不同。', '']
        paired = [(b, r) for b, r in zip(groups['F32'], candidate) if r in same and not r['warmup'] and r['match']['history_sha256'] and b['strict'] and r['strict'] and b['ms'] is not None and r['ms'] is not None]
        if paired:
            delta = statistics.median(r['ms']-b['ms'] for b, r in paired)
            md += [f'上述 {len(paired)} 对中，U48 减 F32 的持续声等待差中位数为 {delta:+.1f} ms。播放由合格变为未过 {sum(b["play"] and not r["play"] for b,r in paired)} 轮，反向 {sum(not b["play"] and r["play"] for b,r in paired)} 轮。', '']
    md += ['## 缓存与历史', '', 'KV 命中核对所报前缀长度与上轮提示长度。检查覆盖全部 28 轮。计数列只含 24 轮。历史按已提交文本及音频提示复建，无法从长度证明缓存内容逐个 token 一致。网关日志可能包含推测请求。', '']
    md += table(['版本', 'KV 命中', '缓存异常轮', '历史缺失', '音频提示', '后续引用', '读回可比', '按更新规则重放', '网关注记消息数'])
    for arm, s in summary.items():
        md.append(line(arm, s['kv_hits'], '、'.join(s['cache_anomalies']) or '无', s['history_missing'], s['notice'], s['after_notice'], s['heard'], '、'.join(s['note_replay_ids']) or '无', s['gateway_hooks'] or '无'))
    for heading, targets in [('纠错轮', True), ('其余各轮', False)]:
        md += ['', '## '+heading, ''] + table(['轮次', '版本', '语义', '历史同 F32', '首包 / 持续声（ms）', '最长断流（ms）', '播放', '缓存 / 提示 token', '回复', '回读'])
        for i, key in enumerate(IDS):
            if (key in TARGETS) != targets:
                continue
            for arm, group in groups.items():
                r = group[i]
                hist = '—' if not r['match'] else ('同' if r['match']['history_sha256'] else '异')
                def safe(text):
                    return ' / '.join((text or '—').splitlines()).replace('|', '／')
                state = '通过' if r['play'] else '、'.join(r['playback_exclusions']) or '计时无效'
                md.append(line(f"[{key}]({r['source']})", arm, r['semantic'], hist, fmt(r['first_packet'])+' / '+fmt(r['ms']), fmt(r['max_stall_ms']), state, f"{r['cached']} / {r['tokens']}", safe(r['reply']), safe(r['readback_text'])))
    return '\n'.join(md)+'\n'


def self_check(ev, rows, stats):
    previous = [r for r in ev.read('reports/verifiedturn41/rows.json') if r['arm'] == 'F32']
    check(len(previous) == 28, '历史核验基线')
    for r, old in zip(rows, previous):
        check(all(r[k] == old[k] for k in ('id', 'sha256', 'actual', 'max_stall_ms', 'notice', 'after_notice', 'history_missing', 'playback_exclusions')), r['id'])
    check([stats[k] for k in ('keyword', 'explicit', 'explicit_play', 'explicit_joint')] == [20, 20, 18, 10], '文本复核基线')
    check(stats['note_replay_ids'] == list(TARGETS) and not stats['gateway_hooks'], '基线注记')
    for key, good, bad in [(TARGETS[0], '收集资料、练习口语、复习、检查作业。', '收集资料、复习、练习口语、检查作业。'),
                           (TARGETS[1], '第二步是“练习口语”，第四步是“检查作业”。', '第二步不是练习口语，第四步是检查作业。')]:
        check(target_text(key, good) == '明确' and all(target_text(key, answer) != '明确' for answer in (bad, '整理笔记，'+good, '')), key)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true', help='仅用 F32 全量归档验证分析逻辑')
    parser.add_argument('--out', type=P, help='新的 reports/dialog50* 目录')
    args = parser.parse_args()
    check(__debug__ and P.cwd().resolve() == ROOT, '请在 nx-eval 中运行并开启断言')
    out = args.out or P('reports/dialog50Self' if args.self_test else 'reports/dialog50')
    check(out.parent == P('reports') and out.name.startswith('dialog50') and not out.exists(), '请使用新的 reports/dialog50* 目录')
    ev = Evidence()
    for source in (__file__, 'final48/update.py', 'final48/join.py', 'final47/clock.py', 'final40/dialogue41.py', 'llm/update42/steps.py', 'paced14/run.py', 'listening14.py', 'matched.py'):
        ev.add(source)
    arms = ['F32'] if args.self_test else list(ARMS)
    roots = {arm:verify_source(ev, arm) for arm in arms}
    rb = readbacks(ev, roots['U48']) if 'U48' in roots else []
    inputs = Inputs(ev)
    out.mkdir()
    groups, summary = {}, {}
    for arm, root in roots.items():
        base = {r['id']:r for r in groups.get('F32', [])}
        rows, hooks = audit(ev, inputs, arm, root, rb if arm == 'U48' else [], out/(arm+'.csv'), base)
        groups[arm] = rows
        s = summary[arm] = dict(summarize(rows), gateway_hooks=hooks)
        if arm == 'F32':
            self_check(ev, rows, s)
        else:
            s['hook_scope_ok'] = set(hooks) == {26, 28} and s['note_replay_ids'] == list(TARGETS)
            s['target_corrected'] = [r['id'] for r in rows if r['id'] in TARGETS and r['semantic'] == '明确']
            s['non_target_drift'] = [r['id'] for r in rows if r['id'] not in TARGETS and not (r['match']['asr'] and r['match']['reply'])]
        print(arm, s)
    def save(name, value):
        with (out/name).open('x') as f:
            json.dump(value, f, ensure_ascii=False, allow_nan=False, indent=2)
            f.write('\n')
    save('summary.json', summary)
    save('rows.json', [r for group in groups.values() for r in group])
    with (out/'report.md').open('x') as f:
        f.write(report(groups, summary))
    for p in out.iterdir():
        ev.add(p)
    for p, digest in ev.hashes.items():
        check(sha(P(p).read_bytes()) == digest, p)
    save('checksums.json', ev.hashes)
    print(out/'report.md')


if __name__ == '__main__':
    main()
