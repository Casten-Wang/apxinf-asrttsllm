#!/usr/bin/env python3
"""Offline analysis of one or more nx-eval voice runs. Python standard library only.

python3 -B readback/score.py --out readback/scores runs/devB runs/other
Each directory must contain voice.jsonl. The first run is the pairwise baseline.
Use a fresh output directory. All CSV files are UTF-8 with BOM. JSON preserves raw data.
"""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import median, mean
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
CONTEXT = ('s1', 's2')
TIME_FIELDS = ('pcm_ms', 'voice_ms', 'lead_ms', 'final_ms', 'play_end_ms', 'audio_ms',
               'active_ms', 'stall_ms', 'worst_ms', 'silence_ms', 'late_ms', 'clip')
STAGES = ('asr_ms', 'asr_wait_ms', 'llm_ttft_ms', 'first_clause_ready_ms', 'tts_first_ms',
          'ttfa_ms', 'clauses', 'spec_attempted', 'spec_adopt', 'spec_discard')
METRICS = TIME_FIELDS + STAGES + ('asr_final_ms', 'delta_ms', 'reply_chars', 'stall_ratio', 'asr_cer')
METHOD = {
    'groups':'all includes every row. measured excludes interrupt and the two context setup turns. '
             's1 and s2 include setup. s1_measured and s2_measured exclude setup.',
    'performance':'Only completed single-epoch non-interrupt rows with one ASR and one reply, '
                  'audible PCM, no error, early endpoint, barge, failed clause, compromised session or identity conflict.',
    'clock':'voice_ms is simulated first audible playback from input end. pcm_ms is first packet arrival. '
            'ttfa_ms is server timing. stall_ms sums playback underruns. worst_ms is largest underrun. '
            'silence_ms is the longest internal quiet span in concatenated PCM. stall_ratio = stall_ms/audio_ms.',
    'statistics':'Arithmetic median, nearest-rank p90/p95. Missing values omitted per metric. '
                 'Paired delta is candidate minus baseline, computed per id before aggregation.',
    'pairing':'Unique id + eos per run, matching catalog group and input SHA256. Each metric requires both values. '
              'Interrupts require both source and injection hashes. Echo is never a strict audio pair. '
              'Context also requires matching prior id/eos sequence. Legacy injection traces are descriptive only.',
    'asr':'End-to-end input CER uses concatenated ASR finals (missing counts as full deletion), NFKC, '
          'casefold, remove Unicode punctuation and whitespace. Micro-averaged by reference characters. '
          'The performance subset is also reported separately.',
    'context':'Exact literal substrings in the final reply. Every expected group must hit at least one alias, '
              'and no forbidden alias may hit. Empty rules do not count. Keywords are diagnostic only. '
              'End-to-end pass also requires valid performance eligibility. This is not a semantic entailment test.',
    'interrupt':'Only active_at_inject=true and no errors are evaluable. p_* should cut, b_*, noise_* and echo should not. '
                'cut_ms measures the first barge event after injection. It does not time speaker cutoff. '
                'Multiple epochs are expected after a cut. No interrupt contributes to ordinary latency.',
    'screening':'Review flags for worst_ms >300, silence_ms >300, stall_ms >500, late_ms >16 and clip >0.001 '
                'are descriptive checks only. Failures and excluded rows are retained separately.'
}


def norm(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text).casefold()
                   if not c.isspace() and not unicodedata.category(c).startswith('P'))


def distance(a, b):
    prev = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(prev[j]+1, row[-1]+1, prev[j-1]+(x != y)))
        prev = row
    return prev[-1]


def numeric(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def stats(values):
    v = sorted(x for x in values if numeric(x))
    n = len(v)
    if not n:
        return {'n':0}
    return dict(n=n, min=v[0], mean=mean(v), p50=median(v), p90=v[math.ceil(.90*n)-1],
                p95=v[math.ceil(.95*n)-1], max=v[-1])


def aliases(groups, reply):
    result = []
    for group in groups:
        if isinstance(group, str):
            group = [group]
        if not group or not all(isinstance(a, str) and a for a in group):
            raise ValueError(f'Empty or invalid alias group {group!r}')
        hits = [dict(alias=a, start=reply.index(a)) for a in group if a in reply]
        result.append(dict(aliases=group, hits=hits))
    return result


def context_score(case, reply):
    expect = aliases(case.get('expect', case.get('expect_all_alias_groups', [])), reply)
    forbid = aliases(case.get('forbid', case.get('forbid_alias_groups', [])), reply)
    if 'exclude' in case:
        forbid.extend(aliases(case['exclude'], reply))
    missing = [g['aliases'] for g in expect if not g['hits']]
    blocked = [h['alias'] for g in forbid for h in g['hits']]
    return dict(expect=expect, forbid=forbid, missing=missing, forbidden_hits=blocked,
                keyword_hits=[k for k in case.get('keywords', []) if k in reply],
                alias_pass=(not missing and not blocked) if expect or forbid else None)


def identity(row):
    return row['id'], bool(row.get('eos', False))


def read_run(folder, catalog):
    path = folder/'voice.jsonl'
    raw = [(i, json.loads(s)) for i, s in enumerate(path.read_text().splitlines(), 1) if s.strip()]
    if not raw:
        raise ValueError(f'Empty input {path}')
    counts = Counter(identity(r) for _, r in raw)
    previous, prefix, tainted = None, [], False
    rows = []
    for line, r in raw:
        id_, eos = identity(r)
        case = catalog.get(id_, {})
        group = case.get('group', r.get('group'))
        context, interrupt = group in CONTEXT, group == 'interrupt'
        if not context or group != previous:
            prefix, tainted = [], False
        prior = list(prefix)
        prefix.append([id_, eos, r.get('sha256')])
        previous = group
        identity_problems = []
        if counts[(id_, eos)] > 1:
            identity_problems.append('duplicate_id_eos')
        if not case or group != r.get('group'):
            identity_problems.append('unknown_id_or_group')
        if not r.get('sha256') or r['sha256'] != case.get('sha256'):
            identity_problems.append('input_hash_mismatch')
        if case and r.get('ref') != case.get('ref'):
            identity_problems.append('reference_mismatch')
        problems, flags = [], []
        events = r.get('events', [])
        asr_events = [(t, e) for t, e in events if e['type']=='asr_final']
        clauses = [e for _, e in events if e['type']=='tts_clause']
        stages = r.get('metrics') or {}
        epochs = sorted({e for _, e, _ in r.get('timeline', [])})
        multi = bool(r.get('multi_epoch')) or len(epochs)>1
        compromised = bool(r.get('compromised', tainted))
        ref, reply = case.get('ref', ''), r.get('reply') or ''
        transcript = r.get('asr') or []
        if isinstance(transcript, str):
            transcript = [transcript]
        failed = [e.get('clause_idx') for e in clauses if e.get('failed')]
        row = dict(run=folder.name, line=line, group=group, id=id_, eos=eos, tag=r.get('tag'),
                   sha256=r.get('sha256'), category=case.get('category'), condition=case.get('condition'),
                   speaker=case.get('speaker'),
                   prior=prior, compromised=compromised, multi_epoch=multi, epochs=epochs,
                   early=bool(r.get('early')), barge=r.get('barge', 0), error=r.get('error'),
                   ref=ref, asr=transcript, reply=reply, replies=r.get('replies', 0),
                   reply_chars=len(reply), triggers=[e.get('trigger') for _, e in asr_events],
                   asr_final_ms=asr_events[0][0] if asr_events else None,
                   delta_ms=next((t for t,e in events if e['type']=='llm_delta'), None),
                   failed_clauses=failed, tail_cuts=[e.get('clause_idx') for e in clauses if e.get('tail_cut')],
                   retries=sum(max((e.get('attempts') or 1)-1,0) for e in clauses),
                   warmup=context and id_.endswith(('_t01','_t02')), identity_problems=identity_problems,
                   interrupt=interrupt, context=context, failures=problems, flags=flags)
        row.update({k:r.get(k) for k in TIME_FIELDS})
        row.update({k:stages.get(k) for k in STAGES})
        if row['audio_ms'] and numeric(row['stall_ms']):
            row['stall_ratio'] = row['stall_ms']/row['audio_ms']
        if r.get('error'):
            problems.append('source_error')
            if context:
                tainted = True
        if compromised:
            problems.append('compromised')
        if interrupt:
            kind = ('true' if id_.startswith('p_') else 'backchannel' if id_.startswith('b_')
                    else 'noise' if id_.startswith('noise_') else 'echo' if id_=='echo' else 'unknown')
            row.update({k:r.get(k) for k in ('active_at_inject','inject_ms','inject_sec','cut_ms','stale',
                                            'inject_after_pcm_ms','source_sha256','inject_sha256')})
            row['kind'] = kind
            row['injection_protocol'] = 'playout' if row['inject_after_pcm_ms'] is not None else 'legacy'
            if row['source_sha256'] and row['source_sha256'] != catalog.get('w04_story',{}).get('sha256'):
                identity_problems.append('source_hash_mismatch')
            if kind!='echo' and row['inject_sha256'] and row['inject_sha256'] != case.get('sha256'):
                identity_problems.append('injection_hash_mismatch')
            if kind == 'unknown':
                problems.append('unknown_interrupt_kind')
            if row['active_at_inject'] is not True:
                problems.append('inactive_or_missing_injection')
            if row['cut_ms'] is not None and (not numeric(row['cut_ms']) or row['cut_ms'] < 0):
                problems.append('invalid_cut_time')
            row['interrupt_valid'] = not problems and not identity_problems
            row['cut'] = row['cut_ms'] is not None
            if row['interrupt_valid']:
                if row['cut'] != (kind=='true'):
                    problems.append('missed_cut' if kind=='true' else 'false_cut')
                if row.get('stale'):
                    problems.append('stale_audio')
            row['interrupt_pass'] = not problems if row['interrupt_valid'] else None
        else:
            a, b = norm(ref), norm(''.join(transcript))
            if a:
                d = distance(a,b)
                row.update(asr_chars=len(a), asr_edits=d, asr_cer=d/len(a))
                if d:
                    flags.append('asr_nonexact')
            if len(transcript)!=1 or not b:
                problems.append('missing_or_multiple_asr')
            if row['replies']!=1 or not reply.strip():
                problems.append('missing_or_multiple_reply')
            if multi:
                problems.append('multi_epoch')
            if row['early']:
                problems.append('early_endpoint')
            if row['barge']:
                problems.append('unexpected_barge')
            if not numeric(row['voice_ms']) or not numeric(row['pcm_ms']):
                problems.append('no_audible_output')
            elif row['voice_ms'] < 0 or row['pcm_ms'] < 0:
                problems.append('pre_end_output')
            if failed or stages.get('tts_failed_clauses'):
                problems.append('failed_clause')
            for k, limit in [('worst_ms',300), ('stall_ms',500), ('silence_ms',300), ('late_ms',16), ('clip',.001)]:
                if numeric(row[k]) and row[k]>limit:
                    flags.append(f'{k}>{limit}')
            if row['tail_cuts']:
                flags.append('tail_cut')
            if row['retries']:
                flags.append('tts_retry')
            if '\ufffd' in reply:
                flags.append('replacement_character')
            if context:
                row.update(context_score(case, reply))
                if row['alias_pass'] is False:
                    flags.append('context_miss')
        row['performance'] = not interrupt and not problems and not identity_problems
        if row.get('alias_pass') is not None:
            row['context_pass'] = row['performance'] and row['alias_pass']
        row['failed'] = bool(problems or identity_problems or row.get('alias_pass') is False)
        rows.append(row)
    return rows


def groups(rows):
    buckets = defaultdict(list)
    for r in rows:
        names = ['all', r['group']]
        if r['interrupt']:
            names.append('interrupt_'+r['kind'])
        elif not r['warmup']:
            names.append('measured')
            if r['context']:
                names.extend(('context_measured',r['group']+'_measured'))
        if r.get('condition'):
            names.append(r['group']+'_'+r['condition'])
        for name in names:
            buckets[name].append(r)
        if r['eos']:
            buckets[r['group']+'_explicit_eos'].append(r)
        else:
            buckets[r['group']+'_auto'].append(r)
    return buckets


def recognition(rows):
    items = [r for r in rows if r.get('asr_chars') and not r['identity_problems']]
    n = sum(r['asr_chars'] for r in items)
    edits = sum(r['asr_edits'] for r in items)
    return dict(n=len(items), chars=n, edits=edits, exact=sum(r['asr_edits']==0 for r in items),
                cer=edits/n if n else None)


def summarize(rows):
    valid = [r for r in rows if r['performance']]
    ctx = [r for r in rows if r.get('alias_pass') is not None and not r['identity_problems']]
    intr = [r for r in rows if r.get('interrupt_valid')]
    positive = [r for r in intr if r['kind']=='true']
    negative = [r for r in intr if r['kind']!='true']
    return dict(n=len(rows), performance_n=len(valid), warmup_n=sum(r['warmup'] for r in rows),
                failure_rows=sum(r['failed'] for r in rows),
                context_misses=sum(r.get('alias_pass') is False for r in rows),
                failures=dict(Counter(f for r in rows for f in r['failures']+r['identity_problems'])),
                flags=dict(Counter(f for r in rows for f in r['flags'])),
                asr_all=recognition(rows), asr_performance=recognition(valid),
                context=dict(n=len(ctx), alias_hits=sum(r['alias_pass'] for r in ctx),
                             e2e_pass=sum(r['context_pass'] for r in ctx), eligible=sum(r['performance'] for r in ctx),
                             misses=[r['id'] for r in ctx if not r['context_pass']]),
                interrupt=dict(evaluable=len(intr), positive=len(positive), cuts=sum(r['cut'] for r in positive),
                               negative=len(negative), false_cuts=sum(r['cut'] for r in negative),
                               stale_packets=sum(r['stale'] or 0 for r in intr),
                               protocols=dict(Counter(r['injection_protocol'] for r in intr)),
                               inject_after_pcm_ms=stats(r['inject_after_pcm_ms'] for r in intr),
                               cut_ms=stats(r['cut_ms'] for r in positive),
                               false_cut_ms=stats(r['cut_ms'] for r in negative)),
                metrics={k:stats(r.get(k) for r in valid) for k in METRICS})


def pair_rows(left, right):
    by_key = []
    for rows in (left, right):
        index = defaultdict(list)
        for r in rows:
            index[identity(r)].append(r)
        by_key.append(index)
    for key in sorted(set(by_key[0]) | set(by_key[1])):
        a, b = (index[key] for index in by_key)
        row = (a or b)[0]
        pair = dict(baseline=left[0]['run'], candidate=right[0]['run'], id=key[0], eos=key[1],
                    group=row['group'], warmup=row['warmup'], interrupt=row['interrupt'],
                    context=row['context'], kind=row.get('kind'), condition=row.get('condition'),
                    baseline_lines=[r['line'] for r in a], candidate_lines=[r['line'] for r in b])
        reasons = []
        for side, selected in [('baseline',a),('candidate',b)]:
            if len(selected)!=1:
                reasons.append(side+('_missing' if not selected else '_duplicate'))
            elif selected[0]['identity_problems']:
                reasons.append(side+'_identity_conflict')
        if not reasons:
            x, y = a[0], b[0]
            if x['sha256']!=y['sha256'] or x['group']!=y['group']:
                reasons.append('input_mismatch')
            if x['prior']!=y['prior']:
                reasons.append('session_history_mismatch')
            if row.get('kind')=='echo':
                reasons.append('dynamic_echo')
            elif row['interrupt']:
                for k in ('inject_sha256','source_sha256','injection_protocol'):
                    if not x[k] or not y[k] or x[k]!=y[k]:
                        reasons.append('unverified_'+k)
        pair['matched'] = not reasons
        if not reasons:
            pair.update(baseline_failures=x['failures'], candidate_failures=y['failures'],
                        baseline_context=x.get('context_pass'), candidate_context=y.get('context_pass'),
                        baseline_interrupt=x.get('interrupt_pass'), candidate_interrupt=y.get('interrupt_pass'))
            for side, selected in [('baseline',x),('candidate',y)]:
                eligible = selected.get('interrupt_valid') if row['interrupt'] else selected['performance']
                if not eligible:
                    reasons.append(side+'_ineligible')
        pair['excluded'] = reasons
        if not reasons:
            keys = ('cut_ms','inject_after_pcm_ms') if row['interrupt'] else METRICS + ('asr_edits','asr_chars')
            for k in keys:
                if numeric(x.get(k)) and numeric(y.get(k)):
                    pair['a_'+k], pair['b_'+k], pair['delta_'+k] = x[k], y[k], y[k]-x[k]
            pair.update(same_reply=x['reply']==y['reply'], same_asr=x['asr']==y['asr'])
        yield pair


def paired_summary(rows):
    kept = [r for r in rows if not r['excluded']]
    stats_by_key = {}
    for k in METRICS + ('cut_ms','inject_after_pcm_ms'):
        items = [r for r in kept if 'delta_'+k in r and (k!='cut_ms' or r['kind']=='true')]
        if items:
            delta = [r['delta_'+k] for r in items]
            stats_by_key[k] = dict(baseline=stats(r['a_'+k] for r in items),
                                   candidate=stats(r['b_'+k] for r in items), delta=stats(delta),
                                   lower=sum(d<0 for d in delta), equal=delta.count(0), higher=sum(d>0 for d in delta))
    transitions = {}
    for attr in ('context','interrupt'):
        transitions[attr] = dict(Counter(f"{r['baseline_'+attr]}->{r['candidate_'+attr]}" for r in rows
                                  if r.get('baseline_'+attr) is not None and r.get('candidate_'+attr) is not None))
    asr = [p for p in kept if 'a_asr_chars' in p]
    chars = sum(p['a_asr_chars'] for p in asr)
    return dict(union=len(rows), matched=sum(r['matched'] for r in rows),
                asr_micro=dict(n=len(asr), chars=chars,
                               baseline=sum(p['a_asr_edits'] for p in asr)/chars if chars else None,
                               candidate=sum(p['b_asr_edits'] for p in asr)/chars if chars else None),
                performance_n=sum(not r['interrupt'] for r in kept), interrupt_n=sum(r['interrupt'] for r in kept),
                exclusions=dict(Counter(reason for r in rows for reason in r['excluded'])),
                transitions=transitions, metrics=stats_by_key)


def save_csv(path, rows, fields):
    def cell(x):
        if isinstance(x, (dict,list)):
            return json.dumps(x, ensure_ascii=False)
        if isinstance(x,str) and x.lstrip().startswith(('=', '+', '-', '@')):
            return "'"+x
        return x
    with path.open('x', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        for row in rows:
            writer.writerow({k:cell(row.get(k)) for k in fields})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs', nargs='+', type=Path)
    parser.add_argument('--catalog', type=Path, default=ROOT/'catalog.json')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    cases = json.loads(args.catalog.read_text())
    catalog = {r['id']:r for r in cases}
    if len(catalog)!=len(cases):
        parser.error('Duplicate catalog id')
    if len({p.name for p in args.runs})!=len(args.runs):
        parser.error('Provide distinct run directory names')
    runs = [read_run(folder, catalog) for folder in args.runs]
    all_rows = [r for rows in runs for r in rows]
    pairs = [p for other in runs[1:] for p in pair_rows(runs[0], other)]
    sources = [args.catalog, Path(__file__), *(p/'voice.jsonl' for p in args.runs)]
    report = dict(method=METHOD, sha256={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
                  runs={}, pairs={})
    for rows in runs:
        name = rows[0]['run']
        report['runs'][name] = {g:summarize(bucket) for g,bucket in groups(rows).items()}
        total = report['runs'][name]['all']
        print(name, 'rows', total['n'], 'performance', total['performance_n'], 'failures',total['failure_rows'],
              'context', total['context'], 'interrupt',total['interrupt'])
    for other in runs[1:]:
        name = other[0]['run']
        subset = [p for p in pairs if p['candidate']==name]
        report['pairs'][name] = dict(baseline=runs[0][0]['run'],
            groups={g:paired_summary(bucket) for g,bucket in groups(subset).items()})
    out = args.out
    out.mkdir(parents=True,exist_ok=True)
    paths = ['summary.json','evidence.jsonl','rows.csv','anomalies.csv','failures.csv','context.csv','interrupt.csv','pairs.csv']
    if any((out/f).exists() for f in paths):
        parser.error('Use a fresh output directory')
    (out/'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    with (out/'evidence.jsonl').open('x') as f:
        for row in all_rows:
            print(json.dumps(row, ensure_ascii=False, allow_nan=False), file=f)
    fields = list(dict.fromkeys(k for r in all_rows for k in r))
    for key, subset in [('rows',all_rows), ('anomalies',[r for r in all_rows if r['flags'] or r['failures'] or r['identity_problems']]),
                        ('failures',[r for r in all_rows if r['failed']]),
                        ('context',[r for r in all_rows if r['context']]), ('interrupt',[r for r in all_rows if r['interrupt']])]:
        save_csv(out/(key+'.csv'), subset, fields)
    pair_fields = list(dict.fromkeys(k for p in pairs for k in p)) or ['baseline','candidate','id','eos','group','excluded']
    save_csv(out/'pairs.csv', pairs, pair_fields)


if __name__ == '__main__':
    main()
