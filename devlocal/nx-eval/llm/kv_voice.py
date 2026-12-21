#!/usr/bin/env python3
"""Read-only KV accounting for voice.jsonl or GW_METRICS_JSONL. Counts visible finals only."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median


def extract(row, lineno):
    # A voice row duplicates its last final's metrics. Prefer the event stream,
    # including multi-epoch records, and never mix both representations.
    finals = [event for _, event in row.get('events', []) if event.get('type') == 'llm_final']
    if not finals and row.get('metrics'):
        finals = [row]
    if not finals and ('llm_usage' in row or 'seq' in row and 'epoch' in row):
        finals = [{'metrics': row}]
    for index, final in enumerate(finals, 1):
        m = final.get('metrics') or {}
        u = m.get('llm_usage') or {}
        hit, cached, prompt = (u.get(k) for k in ('kv_hit', 'kv_cached_tokens', 'prompt_tokens'))
        reason = u.get('kv_reason')
        state = 'unreported'
        if any(k in u for k in ('kv_hit', 'kv_cached_tokens', 'kv_reason')):
            valid = (type(hit) is bool and type(cached) is int and type(prompt) is int
                     and 0 <= cached < prompt and hit == (cached > 0)
                     and isinstance(reason, str) and bool(reason) and hit == (reason == 'hit'))
            state = ('hit' if hit else 'miss') if valid else 'invalid'
        yield dict(line=lineno, final=index, tag=row.get('tag', row.get('id')), group=row.get('group'),
                   seq=m.get('seq'), epoch=m.get('epoch', final.get('epoch')), state=state,
                   path='adopt' if m.get('spec_adopt') else 'fallback' if m.get('spec_discard') else 'ordinary',
                   reason=reason, cached=cached, prompt=prompt, server_kv_hits=u.get('kv_hits'),
                   ttft_ms=u.get('ttft_ms', m.get('llm_ttft_ms')), ttfa_ms=m.get('ttfa_ms'),
                   flagged=bool(row.get('compromised') or row.get('multi_epoch') or row.get('error') or len(finals) > 1))


def summary(items):
    known = [r for r in items if r['state'] in ('hit', 'miss')]
    hits = [r for r in known if r['state'] == 'hit']
    def median_ttft(state):
        vals = [r['ttft_ms'] for r in known if r['state'] == state and isinstance(r['ttft_ms'], (int, float))]
        return round(median(vals), 2) if vals else None
    return dict(finals=len(items), flagged=sum(r['flagged'] for r in items),
                counts=dict(Counter(r['state'] for r in items)), known=len(known), hits=len(hits),
                hit_rate=round(len(hits)/len(known), 4) if known else None,
                reasons=dict(Counter(r['reason'] for r in known)),
                cached_tokens=sum(r['cached'] for r in known), prompt_tokens=sum(r['prompt'] for r in known),
                ttft_ms_p50_hit=median_ttft('hit'), ttft_ms_p50_miss=median_ttft('miss'))


def analyze(path, detail=False):
    if path.is_dir():
        path = path / 'voice.jsonl'
    items, missing, lines = [], [], 0
    with path.open(encoding='utf-8') as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            lines += 1
            records = list(extract(json.loads(line), n))
            if not records:
                missing.append(n)
            items.extend(records)
    result = dict(file=str(path), lines=lines, no_final_lines=missing, all=summary(items),
                  unflagged=summary([r for r in items if not r['flagged']]))
    for key in ('group', 'path'):
        result[key] = {value: summary([r for r in items if r[key] == value])
                       for value in sorted({r[key] for r in items if r[key]})}
    if detail:
        result['detail'] = items
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', type=Path, help='run directory or JSONL path')
    parser.add_argument('--detail', action='store_true', help='one record per visible final, no raw text or IDs')
    args = parser.parse_args()
    print(json.dumps([analyze(p, args.detail) for p in args.files], ensure_ascii=False, indent=2))
