"""Offline diagnostics for 24 kHz mono signed 16-bit PCM and NX robust gateway thresholds."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np


def silence(samples, threshold=0.010):
    frames = samples[:samples.size//120*120].astype(np.float32).reshape(-1,120) * (1.0/32768.0)
    active = np.flatnonzero(np.sqrt(np.mean(frames * frames, axis=1)).astype(np.float64) > threshold)
    if not active.size:
        return dict(lead_ms=None, active_ms=0, max_inner_ms=None, tail_ms=None)
    return dict(lead_ms=int(active[0])*5, active_ms=active.size*5,
                max_inner_ms=int((np.diff(active)-1).max(initial=0))*5,
                tail_ms=(frames.shape[0] - 1 - int(active[-1]))*5)


def compare(a,b):
    common = min(a.size,b.size)
    d = a[:common].astype(np.int32)-b[:common]
    changed = np.flatnonzero(d)
    first = int(changed[0]) if changed.size else (None if a.size == b.size else common)
    return dict(exact=first is None, first_diff_sample=first,
                first_diff_frame=first//1920 if first is not None else None,
                changed_samples=changed.size+abs(a.size-b.size), sample_delta=b.size-a.size,
                peak_error_lsb=int(np.abs(d).max(initial=0)),
                rms_error_lsb=round(float(np.sqrt(np.mean(d.astype(np.float64)**2))), 6) if common else None)


def load(p):
    if not p.stat().st_size or p.stat().st_size%2:
        raise ValueError(f'empty or partial PCM sample in {p}')
    return np.fromfile(p, dtype='<i2')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('pcm', type=Path)
    p.add_argument('--ref', type=Path, help='baseline directory, same names, or matching *_0.pcm for more rounds')
    p.add_argument('--abort-ms', type=float, default=900)
    p.add_argument('--stall-ms', type=float, default=1200)
    opt=p.parse_args()
    paths=sorted(opt.pcm.glob('*.pcm'))
    if not paths: p.error('no PCM files')
    failed=False
    report=opt.pcm.parent/'results.json'
    packets={}
    if report.is_file():
        for row in json.loads(report.read_text()).get('rows',[]):
            packets[f"{row['key']}_{row['round']}.pcm"]=row
    for path in paths:
        samples=load(path)
        result=silence(samples)
        row=packets.get(path.name)
        if row is not None and result['lead_ms'] is not None:
            if row['sha256'] != hashlib.sha256(samples.tobytes()).hexdigest():
                raise ValueError(f'PCM differs from corresponding probe data in {report}')
            idx=int(np.searchsorted(np.cumsum(row['packet_samples']), (result['lead_ms']+5)*24))
            result['active_packet_ms']=round(row['arrivals_ms'][idx], 3)
        result['retry']=result['lead_ms'] is None or result['lead_ms'] >= opt.abort_ms
        result['stall']=max(result['max_inner_ms'] or 0, result['tail_ms'] or 0) >= opt.stall_ms
        if opt.ref:
            ref = opt.ref/path.name
            if not ref.exists() and path.stem.rpartition('_')[2].isdigit():
                ref = opt.ref/(path.stem.rpartition('_')[0]+'_0.pcm')
            result.update(compare(load(ref),samples))
        failed |= result['retry'] or result['stall'] or not result.get('exact',True)
        print(json.dumps(dict(file=path.name,**result)))
    return 2 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
