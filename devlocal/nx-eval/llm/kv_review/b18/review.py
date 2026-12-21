#!/usr/bin/env python3
"""Read one complete local two-session batch. No inference, writes or source discovery across prefixes."""
import argparse
import array
import json
from pathlib import Path
import re
import sys
import wave

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent / 'pair15'), str(ROOT / 'quality_review')]
import compare as cp
import semantic_audit as sa
from long09_review import load, rows, hashfile, require


def sources(prefix, arm):
    require(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]*', prefix), 'invalid prefix')
    block = cp.RUN / (prefix + '-turns')
    parts = [cp.RUN / (block.name + '-' + i) for i in ('01', '02')]
    found = {p for p in [block, *parts] if p.is_dir()}
    require(found == {block} or found == set(parts), 'need one 28-turn block or exactly two 14-turn shards for ' + prefix)
    paths = [block] if block in found else parts
    labels = {load(p / 'invocation.json')['arm'] for p in paths}
    require(len(labels) == 1 and labels <= set(cp.ARMS) and (arm is None or labels == {arm}), 'unexpected or inconsistent ARM')
    return paths, labels.pop()


def packet_audit(path, raw):
    """Match actual packet boundaries and timestamps before measuring affected clauses."""
    samples = array.array('h')
    with wave.open(str(path), 'rb') as w:
        require((w.getframerate(), w.getnchannels(), w.getsampwidth()) == (24000, 1, 2), 'expected 24 kHz PCM16')
        samples.frombytes(w.readframes(w.getnframes()))
    if sys.byteorder != 'little':
        samples.byteswap()
    start = pos = 0
    packets = raw['timeline']
    index = 0
    result = []
    for t, c in raw['events']:
        if c['type'] != 'tts_clause':
            continue
        packet_count = 0
        while index < len(packets) and packets[index][0] <= t:
            _, epoch, size = packets[index]
            index += 1
            require(epoch == c['epoch'] and size % 2 == 0, 'packet epoch or size')
            pos += size // 2
            packet_count += 1
        match = c.get('audio_ms') is not None and abs(pos - start - c['audio_ms'] * 24) < .01
        if c.get('failed') or c.get('tail_cut') or not match:
            result.append(dict(text=c['text'], index=c.get('clause_idx'), failed=c.get('failed'),
                               tail_cut=c.get('tail_cut'), error=c.get('error'), speech_ms=c.get('speech_ms'),
                               audio_ms=c.get('audio_ms'), packets=packet_count, matches=match,
                               start=start, end=pos))
        start = pos
    # A delayed relay can combine clauses. Never ascribe samples unless every boundary agrees.
    if pos == len(samples) and all(c['matches'] for c in result):
        for c in result:
            a, b = c['start'], c['end']
            c['active_5ms_windows'] = sum(sum(v*v for v in samples[i:i+120]) > 120*(32768*.01)**2
                                         for i in range(a, b-119, 120))
            c['full_windows'] = (b-a)//120
    return result


def build(prefix='matchB', arm=None):
    rules = load(HERE / 'rules.json')
    for file, digest in rules.items():
        require(hashfile(ROOT / file) == digest, 'review changed dependency before use: ' + file)
    paths, arm = sources(prefix, arm)
    frozen = sa.build([p.name for p in paths], [])
    audit = []
    by_id = cp.unique(frozen['rows'])
    require(list(by_id) == cp.IDS['s1'] + cp.IDS['s2'], 'expected all 28 frozen rows')
    data = []
    for path in paths:
        meta, evidence = cp.read_archive(path, arm)
        audit.append(meta)
        raw = rows(path / 'voice.jsonl')
        require(len(raw) == len(evidence), 'missing evidence rows')
        for x, v in zip(evidence, raw):
            row = by_id[x['id']]
            require((row['source'], row['source_line'], row['source_voice_sha256'], row['asr'], row['reply']) ==
                    (path.name, x['line'], meta['voice_sha256'], v['asr'], v['reply']), 'row join mismatch')
            a = row['audio']
            note = {k: row[k] for k in ('performance','alias_pass','context_pass','asr_edits','failures','errors',
                                         'review','web_max_stall_ms','history_sha256','history_commit')}
            note.update(intent=frozen['rubric'][x['id']]['intent'], wav=a.get('wav'), wav_sha256=a.get('wav_sha256'),
                        cut_count=sum(bool(c.get('tail_cut')) for c in a['clauses']) if a['clauses'] and all('tail_cut' in c for c in a['clauses']) else None,
                        failed_count=sum(bool(c.get('failed')) for c in a['clauses']) if a['clauses'] and all('failed' in c for c in a['clauses']) else None,
                        wav_status=a['wav_status'], clause_match=a.get('clause_total_matches'),
                        clauses=len(a['clauses']), risks=a['risks'], voice=a['source'])
            note['clauses_flagged'] = packet_audit(path / (v['tag'] + '.wav'), v) if a['wav_status'] == 'ok' else []
            note['tool_markers'] = [s['tool_executed'] for s in [v['metrics']] + [e for _,e in v['events'] if e['type']=='llm_final'] if 'tool_executed' in s]
            data.append(dict(x, frozen=note))
    require(len({m['signature'] for m in audit}) == 1, 'different shard settings')
    require(list(cp.unique(data)) == list(by_id), 'duplicate or missing inputs')
    groups = {}
    for g in ('s1','s2','all'):
        group = [x for x in data if g == 'all' or x['group'] == g]
        s = sa.summary([by_id[x['id']] for x in group])
        cuts = [x['frozen']['cut_count'] for x in group]
        failures = [x['frozen']['failed_count'] for x in group]
        groups[g] = dict(frozen={k:s[k] for k in ('n','technical','asr_exact','context','aliases','history_eligible','strict_alias','evidence_codes')},
                         all_turns=cp.stats(group), after_first=cp.stats([x for x in group if x['followup']]),
                         clauses=sum(x['frozen']['clauses'] for x in group),
                         cuts=sum(cuts) if None not in cuts else None,
                         cut_rows=sum(n > 0 for n in cuts) if None not in cuts else None,
                         failed=sum(failures) if None not in failures else None,
                         adopted=sum(x.get('adopt',0) for x in group), discarded=sum(x.get('discard',0) for x in group))
    return dict(prefix=prefix, arm=arm, rules=rules, sources=audit, groups=groups, rows=data)


def render(d):
    lines = [f"# {d['prefix']} 多轮核对表（实测 {d['arm']}）", '',
             '按冻结规则计分。前两轮为设定，技术可用和 ASR 一致按全部输入计。历史题按每场第 3 至 14 轮计。', '',
             '|会话|输入|技术可用|ASR 一致|历史题|词面命中|技术和历史合格|两者同时|分句数|尾裁轮 / 句|失败句|',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for g, group in d['groups'].items():
        group = {k: '？' if v is None else v for k, v in group.items()}
        s = group['frozen']
        lines.append(f"|{g}|{s['n']}|{s['technical']}|{s['asr_exact']}|{s['context']}|{s['aliases']}|{s['history_eligible']}|{s['strict_alias']}|{group['clauses']}|{group['cut_rows']} / {group['cuts']}|{group['failed']}|")
    lines += ['', '## 各轮原文与证据', '', '“严格”要求关键词和技术历史条件同时通过。“仅助手”列为推定保留窗内只见于此前助手回复的目标词。缺少历史用问号。尾裁按分句数另列，不改变冻结判定。KV 列仅列最终事件的原因，未报告时不能推断命中数。', '',
              '|题目与录音|ASR|最终回答|词面 / 严格|技术失败或历史限制|尾裁|仅助手|KV|',
              '|---|---|---|---|---|---:|---|---|']
    def mark(x):return '是' if x else '否' if x is False else '—'
    for x in d['rows']:
        s = x['frozen']
        only = '？' if x.get('sources') is None else '、'.join(words[0] for words in x['assistant_only']) or '—'
        wav = f"[音频]({s['wav']})" if s['wav_status']=='ok' else '音频缺证'
        terms = '、'.join(s['failures']) or ('通过' if s['performance'] else '待核')
        cuts = '？' if s['cut_count'] is None else s['cut_count']
        lines.append(f"|[{x['id']}]({s['voice']}) {wav}|{sa.escape(' '.join(x['input_asr']))}|{sa.escape(x.get('reply',''))}|{mark(s['alias_pass'])} / {mark(s['context_pass'])}|{terms}|{cuts}|{only}|{x.get('reason','缺最终事件')}|")
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', nargs='?', default='matchB')
    parser.add_argument('--arm', choices=cp.ARMS)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    try:
        d = build(args.prefix, args.arm)
    except (OSError, ValueError, KeyError, AssertionError) as e:
        parser.error(str(e))
    print(json.dumps(d, ensure_ascii=False, indent=2, allow_nan=False) + '\n' if args.json else render(d), end='')
