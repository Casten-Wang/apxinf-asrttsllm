"""Re-score existing local AISHELL-4 archives only. Run with python3 -B from nx-eval."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compare16
from asr.worker_eval import edits, norm
from listening14 import stats
from review31.joint import qualify


def load(path):
    return json.loads(Path(path).read_bytes())


def direct(cases):
    manifest = Path('asr/natural/manifest.jsonl')
    inventory = {x['id']: x for x in map(json.loads, manifest.read_bytes().splitlines())}
    assert set(cases) == set(inventory)
    results = {}
    reference = None
    for suffix, mode in [('A', 'pcm'), ('B', 'pcm'), ('ASnPCM', 'pcm'), ('ASn', 'raw16')]:
        label = 'natural03' + suffix
        folder = Path('runs', label)
        d = load(folder / 'asr.json')
        assert d['manifest_sha256'] == hashlib.sha256(manifest.read_bytes()).hexdigest()
        assert d['complete'] and d['config']['mode'] == mode and d['summary']['failed'] == 0
        assert load(folder / 'invocation.json')['arm'] == suffix.removesuffix('PCM')
        rows = {r['id']: r for r in d['items']}
        assert len(rows) == len(d['items']) and rows.keys() == cases.keys()
        for key, r in rows.items():
            assert r['sha256'] == inventory[key]['sha256'] and r['ref'] == cases[key]['ref']
            assert r['ok'] and r['stopped_reason'] == 'eos' and r['text']
            assert r['edits'] == edits(norm(r['ref']), norm(r['text']))
        out = {k: r['text'] for k, r in rows.items()}
        if reference is None:
            reference = out
        assert reference == out
        results[label] = dict(mode=mode, n=len(rows), exact=sum(r['edits'] == 0 for r in rows.values()),
                              edits=sum(r['edits'] for r in rows.values()), text=out)
    return results


def score(arm, listening, cases):
    rows = [r for r in listening if r['arm'] == arm]
    assert len(rows) == len(cases) and {r['id'] for r in rows} == cases.keys()
    records = []
    for r in rows:
        c = cases[r['id']]
        assert r['reference'] == c['ref'] and r['sha256'] == c['sha256'] and r['eos'] is False
        count = edits(norm(c['ref']), norm(''.join(r['asr'])))
        ms = r['speech_to_sustained_ms']
        reason = qualify(r)
        ok = reason == '符合播放条件'
        records.append(dict(id=r['id'], edits=count, exact=len(r['asr']) == 1 and count == 0,
                            strict=r['strict'], playback=ok, reason=reason, onset_ms=ms,
                            within_350=ok and ms <= 350, within_1000=ok and ms <= 1000))
    totals = {k: sum(x[k] for x in records) for k in ('strict', 'edits', 'exact', 'playback', 'within_350', 'within_1000')}
    totals['exact_playback'] = sum(x['exact'] and x['playback'] for x in records)
    totals['exact_playback_1000'] = sum(x['exact'] and x['within_1000'] for x in records)
    totals['onset_n_p50_p95_ms'] = stats([x['onset_ms'] for x in records if x['onset_ms'] is not None and x['onset_ms'] >= 0])
    return dict(n=len(rows), **totals, rows=records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--f32', nargs='?', const='meeting32F', help='F32 archive label in runs')
    parser.add_argument('--out', required=True, help='new directory name beginning with meeting50 in reports')
    args = parser.parse_args()
    if not __debug__ or not re.fullmatch('meeting50[a-zA-Z0-9_-]*', args.out):
        parser.error('enable assertions and use a meeting50 output name')
    dest = Path('reports', args.out)
    if dest.exists():
        parser.error(f'{dest} already exists, choose a fresh output name')
    entries = load('reports/meeting31/meeting/evidence.json')['entries']
    assert [e.split(':')[::2] for e in entries] == [['B','meeting14B'], ['C11','meeting16C']]
    if args.f32 is not None:
        if not re.fullmatch('[a-zA-Z0-9_-]+', args.f32) or not Path('runs', args.f32, 'voice.jsonl').is_file():
            parser.error('F32 meeting archive missing or invalid. No run submitted.')
        entries.append('F32:fitF32:' + args.f32)
    cases = {x['id']: x for x in compare16.cases()}
    result = dict(n=len(cases), seconds=round(sum(x['sec'] for x in cases.values()), 3),
                  ref_chars=sum(len(norm(x['ref'])) for x in cases.values()), direct=direct(cases))
    summary = compare16.make('meeting', entries, dest)
    listening = load(dest / 'listening.json')
    result['end_to_end'] = {arm: score(arm, listening, cases) for arm in summary['summary']}
    (dest / 'meeting.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    print('clips / seconds / normalized chars', result['n'], result['seconds'], result['ref_chars'])
    for group in ('direct', 'end_to_end'):
        for k, row in result[group].items():
            print(k, {name: v for name, v in row.items() if name not in ('rows', 'text')})


if __name__ == '__main__':
    main()
