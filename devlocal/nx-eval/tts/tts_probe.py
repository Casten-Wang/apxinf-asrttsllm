"""Probe the native NX TTS TCP worker. Does not launch or stop any process."""
import argparse
import hashlib
import json
import socket
import statistics
import struct
import time
from pathlib import Path

import numpy as np

TEXTS = {
    'short': '你好，今天天气怎么样？',
    'med': '今天天气不错，我们下午去公园散步，顺便买点水果回来。',
    'long': '人工智能正在改变我们的生活方式，语音交互让设备变得更加自然便捷，未来的智能家居体验值得期待。',
    'command': '请把客厅的空调调到二十六度。',
}
TEXTS['xlong'] = TEXTS['long'] + TEXTS['med'] + TEXTS['short']
SR = 24000
METRICS = ('first_ms', 'active_packet_ms', 'lead_ms', 'total_ms', 'rtf', 'max_gap_ms', 'stall_ms', 'trim_stall_ms')


def read_exact(conn, size):
    data = bytearray()
    while len(data) < size:
        part = conn.recv(size - len(data))
        if not part:
            raise EOFError('TTS disconnected before the frame or terminator was complete')
        data.extend(part)
    return bytes(data)


def request(port, text):
    payload = (json.dumps({'text': text}, ensure_ascii=False) + '\n').encode()
    packets, arrivals = [], []
    with socket.create_connection(('127.0.0.1', port), timeout=60) as conn:
        start = time.perf_counter()
        conn.sendall(payload)
        length = 0
        while True:
            size, = struct.unpack('<I', read_exact(conn, 4))
            if not size:
                total = 1e3 * (time.perf_counter() - start)
                break
            length += size
            if size % 2 or length > 2 * SR * 30:
                raise ValueError(f'invalid PCM packet or duration ({size}, {length})')
            packets.append(read_exact(conn, size))
            arrivals.append(1e3 * (time.perf_counter() - start))
    if not packets:
        raise ValueError('empty TTS response')
    return packets, arrivals, total


def measure(packets, arrivals, total):
    pcm = b''.join(packets)
    x = np.frombuffer(pcm, '<i2').astype(np.float32) / 32768
    ends = np.cumsum([len(p) // 2 for p in packets])
    win = SR // 100  # Gateway 10 ms windows and RMS > 0.010
    windows = x[:len(x) // win * win].reshape(-1, win)
    hits = np.flatnonzero(np.sqrt(np.mean(windows * windows, axis=1)) > .010)
    onset = int(hits[0]) * win if hits.size else None
    index = int(np.searchsorted(ends, onset + win)) if hits.size else None
    duration = len(x) * 1e3 / SR
    # For uninterrupted playback, packet i must arrive before all preceding
    # samples have played. The largest cumulative deficit equals total stall.
    def stall(start_packet, offset):
        played = np.maximum(0, np.r_[0, ends[:-1]][start_packet:] - offset)
        return max(0., float(np.max(np.array(arrivals[start_packet:]) - arrivals[start_packet] - played * 1e3 / SR)))
    return dict(first_ms=arrivals[0], active_packet_ms=arrivals[index] if hits.size else None,
                lead_ms=onset * 1e3 / SR if hits.size else None, active_ms=int(hits.size) * 10,
                total_ms=total, rtf=total / duration, audio_ms=duration, samples=len(x),
                max_gap_ms=max((b - a for a, b in zip(arrivals, arrivals[1:])), default=0.),
                stall_ms=stall(0, 0), trim_stall_ms=stall(index, max(0, onset - 720)) if hits.size else None,
                clip_fraction=float(np.mean(np.abs(x) >= 32767 / 32768)),
                rms=float(np.sqrt(np.mean(x*x))), sha256=hashlib.sha256(pcm).hexdigest(),
                arrivals_ms=arrivals, packet_samples=[len(p) // 2 for p in packets])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=18404)
    parser.add_argument('--rounds', type=int, default=2)
    parser.add_argument('--texts', default='short,med,long,xlong,command')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--ref', type=Path)
    parser.add_argument('--pcm-dir', type=Path)
    args = parser.parse_args()
    keys = args.texts.split(',')
    if args.rounds < 1 or len(set(keys)) != len(keys) or not set(keys) <= TEXTS.keys():
        parser.error(f'use positive rounds and distinct keys from {list(TEXTS)}')
    texts = {k: TEXTS[k] for k in keys}
    if args.ref and args.out.resolve() == args.ref.resolve():
        parser.error('reference and output must differ')
    ref = json.loads(args.ref.read_text()) if args.ref else None
    if ref is not None and (ref['texts'] != texts or ref['issues'] or ref['rounds'] != args.rounds):
        parser.error('reference failed validation or has a different corpus/round count')
    rows, issues, hashes = [], [], {}
    if args.pcm_dir:
        args.pcm_dir.mkdir(parents=True, exist_ok=True)
    for r in range(args.rounds):
        for k, text in texts.items():
            packets, arrivals, total = request(args.port, text)
            row = dict(key=k, round=r, **measure(packets, arrivals, total))
            if row['active_ms'] < 100 or row['lead_ms'] >= 900:
                issues.append(f'{k}/{r} silent, too little active audio or late onset')
            if row['clip_fraction'] > .001:
                issues.append(f'{k}/{r} clipping above 0.1%')
            if hashes.setdefault(k, row['sha256']) != row['sha256']:
                issues.append(f'{k}/{r} nondeterministic PCM')
            if ref is not None and ref['hashes'][k] != row['sha256']:
                issues.append(f'{k}/{r} PCM differs from reference')
            if args.pcm_dir:
                (args.pcm_dir / f'{k}_{r}.pcm').write_bytes(b''.join(packets))
            rows.append(row)
            print(k, r, {m: round(row[m], 4) if row[m] is not None else None for m in METRICS}, flush=True)
    summary = {}
    for k in keys:
        summary[k] = {}
        for m in METRICS:
            values = [row[m] for row in rows if row['key'] == k and row[m] is not None]
            if values:
                summary[k][m] = statistics.median(values)
    delta = {k: {m: v - ref['median'][k][m] for m, v in stats.items()} for k, stats in summary.items()} if ref else None
    report = dict(texts=texts, port=args.port, rounds=args.rounds, rows=rows, hashes=hashes,
                  median=summary, delta_vs_ref=delta, issues=issues)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    print(json.dumps({'delta_vs_ref': delta, 'issues': issues}, ensure_ascii=False))
    return 2 if issues else 0


if __name__ == '__main__':
    raise SystemExit(main())
