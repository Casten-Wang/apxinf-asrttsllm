#!/usr/bin/env python3
"""Read captured 24 kHz TTS output through one guard-managed ASR worker."""
import argparse
import base64
from collections import Counter
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import unicodedata
import wave

import numpy as np

SR = 24000
FRAME = SR // 100


def norm(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text).casefold()
                   if not c.isspace() and not unicodedata.category(c).startswith('P'))


def alignment(ref, hyp):
    """Unit-cost Levenshtein, prefer diagonal when paths tie."""
    prev = list(range(len(hyp) + 1))
    trace = [bytearray(b'I' * len(prev))]
    for i, x in enumerate(ref, 1):
        row, ops = [i], bytearray(b'D')
        for j, y in enumerate(hyp, 1):
            diag, delete, insert = prev[j-1] + (x != y), prev[j]+1, row[-1]+1
            cost = min(diag, delete, insert)
            ops.extend((b'=' if x == y else b'S') if cost == diag else b'D' if cost == delete else b'I')
            row.append(cost)
        trace.append(ops)
        prev = row
    i, j = len(ref), len(hyp)
    path = []
    while i or j:
        op = chr(trace[i][j])
        path.append(op)
        i -= op != 'I'
        j -= op != 'D'
    return ''.join(reversed(path))


def score(text, heard):
    ref, hyp = norm(text), norm(heard)
    if not ref:
        return None
    path = alignment(ref, hyp)
    mapped = path.replace('I', '')
    missing, repeated = [], []
    offset = 0
    for sentence in re.split(r'[。！？!?；;\n]+|(?<!\d)\.|\.(?!\d)', text):
        s = norm(sentence)
        if not s:
            continue
        part = mapped[offset:offset+len(s)]
        if part.count('D') >= .8 * len(s):
            missing.append(dict(start=offset, sentence=sentence))
        if hyp.count(s) > ref.count(s) and s not in repeated:
            repeated.append(s)
        offset += len(s)
    # Supplement sentence checks for dropped tails and repeated phrases.
    dropped = [dict(start=m.start(), text=ref[m.start():m.end()])
               for m in re.finditer('D{4,}', mapped)]
    loops = [m.group(1) for m in re.finditer(r'(.{4,}?)\1+', hyp)
             if hyp.count(m.group(1)*2) > ref.count(m.group(1)*2)]
    errors = sum(path.count(k) for k in 'SDI')
    return dict(ref_chars=len(ref), hyp_chars=len(hyp), edits=errors, cer=errors/len(ref),
                substitutions=path.count('S'), deletions=path.count('D'), insertions=path.count('I'),
                missing_sentences=missing, repeated_sentences=repeated,
                dropped_spans=dropped, repeated_phrases=loops)


def spans(x):
    """Choose the middle of the longest quiet run in 16–25.5 s. Never omit samples."""
    start = 0
    # Resampling rounds up. Leave a sample of headroom even for partial frames.
    while len(x) - start >= 26 * SR - 1:
        stop = start + 2550 * FRAME
        frames = x[start+1600*FRAME:stop].astype(float).reshape(-1, FRAME)
        power = (frames**2).mean(axis=1)
        quiet = power <= (.01 * 32768)**2
        edges = np.flatnonzero(np.diff(np.r_[False, quiet, False]))
        runs = [(b-a, (a+b)//2) for a, b in zip(edges[::2], edges[1::2]) if b-a >= 8]
        if runs:
            length, cut = max(runs)
            reason = f'quiet_{length*10}ms'
        else:
            cut = int(np.argmin(np.convolve(power, np.ones(6), 'valid'))) + 3
            reason = 'low_energy_fallback'
        end = start + (1600 + int(cut))*FRAME
        yield start, end, reason
        start = end
    yield start, len(x), 'end'


def resample(x):
    """24→16 kHz. Windowed sinc at input positions 0, 1.5, 3, 4.5, ..."""
    y = np.empty((len(x)*2+2)//3)
    # Two phases avoid an extra dependency and avoid folding >8 kHz into speech.
    for k in range(2):
        kernel = np.sinc((np.arange(-48, 49) - .5*k) * .62) * np.kaiser(97, 8)
        values = np.correlate(np.pad(x.astype(float), 48), kernel/kernel.sum(), 'valid')
        y[k::2] = values[k::3][:len(y[k::2])]
    return np.clip(np.rint(y), -32768, 32767).astype('<i2').tobytes()


def transcribe(pcm):
    body = json.dumps(dict(sample_rate=16000, pcm_s16le_b64=base64.b64encode(pcm).decode()))
    conn = http.client.HTTPConnection('127.0.0.1', 18401, timeout=60)
    try:
        conn.request('POST', '/transcribe', body, {'Content-Type':'application/json'})
        response = conn.getresponse()
        data = response.read()
        if response.status != 200:
            raise ValueError(f'ASR HTTP {response.status} {data[:180]!r}')
        result = json.loads(data)
        if not isinstance(result.get('text'), str) or not result.get('engine', '').startswith('qwen3-asr'):
            raise ValueError(f'Unexpected ASR response {data[:180]!r}')
        return {k: result[k] for k in ('text','stopped_reason','valid_tokens','asr_ms','engine')}
    finally:
        conn.close()


def voice_items(folder):
    rows = [json.loads(line) for line in (folder/'voice.jsonl').read_text().splitlines() if line.strip()]
    counts = Counter(r['tag'] for r in rows)
    for line, row in enumerate(rows, 1):
        if row['group'] == 'interrupt':
            continue
        tag = row['tag']
        timeline = row.get('timeline', [])
        epochs = sorted({e for _, e, _ in timeline})
        events = [e for _, e in row.get('events', [])]
        clauses = [e for e in events if e['type'] == 'tts_clause']
        reasons = []
        if counts[tag] > 1:
            reasons.append('duplicate_tag')
        if row.get('error'):
            reasons.append('source_error')
        if row.get('barge') or len(epochs) > 1:
            reasons.append('interruption_or_mixed_epochs')
        if row.get('replies', 1) != 1 or not norm(row.get('reply', '')):
            reasons.append('ambiguous_or_missing_reply')
        yield dict(kind='voice', run=str(folder), tag=tag, line=line, group=row['group'],
                   file=str(folder/(tag+'.wav')), ref=row.get('reply', ''), excluded=reasons,
                   expected_bytes=sum(n for _, _, n in timeline) if timeline else None,
                   reported_audio=bool(timeline or row.get('audio_ms') or row.get('pcm_ms') is not None),
                   clause_text=''.join(e['text'] for e in clauses), epochs=epochs,
                   failed_clauses=[e.get('clause_idx') for e in clauses if e.get('failed')])


def tts_items(folder):
    report = json.loads((folder/'results.json').read_text())
    rows = {(r['key'],r['round']): r for r in report['rows']}
    for i in range(report['rounds']):
        for key, text in report['texts'].items():
            row = rows.get((key, i), {})
            tag = f'{key}_{i}'
            yield dict(kind='tts', run=str(folder), tag=tag, group=key, round=i,
                       file=str(folder/'pcm'/(tag+'.pcm')), ref=text,
                       expected_sha256=row.get('sha256'), excluded=[] if row.get('sha256') else ['missing_hash'],
                       expected_bytes=2*row['samples'] if 'samples' in row else None)


def process(item, dry_run=False):
    chunks = item['chunks'] = []
    try:
        path = Path(item['file'])
        if path.name != item['tag'] + path.suffix:
            raise ValueError('invalid recording tag')
        if item['kind'] == 'voice':
            if not item['reported_audio'] and not path.exists():
                item.update(status='no_output')
                return
            with wave.open(str(path), 'rb') as f:
                if f.getparams()[:3] != (1, 2, SR):
                    raise ValueError('expected 24 kHz mono PCM16')
                pcm = f.readframes(f.getnframes())
                if len(pcm) != f.getnframes()*2:
                    raise ValueError('truncated WAV')
        else:
            pcm = path.read_bytes()
        if not pcm or len(pcm) % 2:
            raise ValueError('empty or unaligned PCM')
        sha = hashlib.sha256(pcm).hexdigest()
        item.update(pcm_sha256=sha, seconds=len(pcm)/(2*SR))
        if item.get('expected_sha256') and item['expected_sha256'] != sha:
            raise ValueError('PCM SHA256 mismatch')
        if item['expected_bytes'] is not None and item['expected_bytes'] != len(pcm):
            raise ValueError('unexpected PCM length')
        x = np.frombuffer(pcm, '<i2')
        for a, b, reason in spans(x):
            part = resample(x[a:b])
            chunk = dict(start_sample=a, end_sample=b, cut=reason,
                         samples_16k=len(part)//2, asr_input_sha256=hashlib.sha256(part).hexdigest())
            chunks.append(chunk)
            if not dry_run:
                chunk.update(transcribe(part))
        if dry_run:
            item.update(status='dry_run')
            return
        hyp = ''.join(c['text'] for c in chunks)
        item.update(status='ok', heard=hyp, score=score(item['ref'], hyp))
        if item.get('clause_text'):
            item.update(clause_score=score(item['clause_text'], hyp),
                        clause_vs_reply=score(item['ref'], item['clause_text']))
    except (ValueError, KeyError, TypeError, OSError, wave.Error, EOFError, http.client.HTTPException) as exc:
        item.update(status='error', error=repr(exc))


def summary(rows):
    good = [r for r in rows if r.get('score') and not r['excluded']]
    n = sum(r['score']['ref_chars'] for r in good)
    errors = sum(r['score']['edits'] for r in good)
    flags = ('missing_sentences','repeated_sentences','dropped_spans','repeated_phrases')
    return dict(expected=len(rows), statuses=dict(Counter(r['status'] for r in rows)),
                excluded_reasons=dict(Counter(k for r in rows for k in r['excluded'])),
                scored=len(good), unique_pcm=len({r['pcm_sha256'] for r in good}),
                ref_chars=n, edits=errors, cer=errors/n if n else None,
                exact=sum(r['score']['edits']==0 for r in good),
                empty=sum(not r['score']['hyp_chars'] for r in good),
                flagged_rows={k:sum(bool(r['score'][k]) for r in good) for k in flags},
                failed_clause_rows=sum(bool(r.get('failed_clauses')) for r in rows),
                fallback_cuts=sum(c['cut']=='low_energy_fallback' for r in rows for c in r['chunks']),
                non_eos_chunks=sum(c.get('stopped_reason', 'eos')!='eos' for r in rows for c in r['chunks']))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--voice', action='append', type=Path, default=[], help='run directory with voice.jsonl')
    cli.add_argument('--tts', action='append', type=Path, default=[], help='run directory with results.json and pcm/')
    cli.add_argument('--out', type=Path, default=os.getenv('RUN_DIR'), help='new reports in this directory')
    cli.add_argument('--dry-run', action='store_true', help='check inputs and split offline, no ASR')
    args = cli.parse_args()
    if not args.out or not (args.voice or args.tts):
        cli.error('provide --voice or --tts and --out (or RUN_DIR)')
    args.out.mkdir(parents=True, exist_ok=True)
    stem = 'readback_dry' if args.dry_run else 'readback'
    report = args.out/(stem+'_summary.json')
    if report.exists():
        cli.error(f'{report} exists')
    results = dict(dry_run=args.dry_run, asr='127.0.0.1:18401/transcribe',
                   asr_model_dir=os.getenv('ASR_MODEL_DIR'), asr_so_dir=os.getenv('ASR_SO_DIR'),
                   script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), runs={})
    failed = False
    with (args.out/(stem+'.jsonl')).open('x', encoding='utf8') as out:
        for kind, folders, items in [('voice', args.voice, voice_items), ('tts', args.tts, tts_items)]:
            for folder in folders:
                key = f'{kind}:{folder}'
                try:
                    rows = list(items(folder))
                    if not rows:
                        raise ValueError('no eligible input rows')
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    results['runs'][key] = dict(error=repr(exc))
                    failed = True
                    print(key, repr(exc), flush=True)
                    continue
                for row in rows:
                    process(row, args.dry_run)
                    failed |= row['status']=='error'
                    print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
                    print(key, row['tag'], row['status'], row.get('error') or row['excluded'] or
                          (row.get('score') or {}).get('cer'), flush=True)
                stats = summary(rows)
                stats['groups'] = {g:summary([r for r in rows if r['group']==g])
                                   for g in sorted({r['group'] for r in rows})}
                results['runs'][key] = stats
    report.write_text(json.dumps(results, ensure_ascii=False, indent=2)+'\n')
    return 2 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
