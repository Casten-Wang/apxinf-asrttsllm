"""Replay historical arrivals. No network, TTS, browser or device timing."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import wave
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
import playout

WEB = ROOT / 'apps/Edge28/web/index.html'
RUNS = ('devZ23 fitAck211 fitC11v13 fitC19 fitCap06 fitF10 fitFlow09 fitN26v '
        'fitR28 fitZ23 fitZP04 matchC13-common-01 meeting16C warm17C-common '
        'warm17C-turns warm18C-controls').split()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def schedule(trace, cap):
    """Times in ms. No access to next arrival or clause information."""
    starts, triggers = [], []
    head = None
    for i, (now, _, size) in enumerate(trace):
        duration = size / 48
        if head is None:
            head = now + 20
        elif now > head:
            restart = now + 180 - duration
            if duration <= cap and restart - head <= 240:
                triggers.append(i)
                head = restart
            else:
                head = now + 20
        starts.append(head)
        head += duration
    return starts, triggers


def score(trace, hits, starts):
    sizes = np.array([r[2] // 2 for r in trace])
    offsets = np.cumsum(sizes) - sizes
    index = np.searchsorted(offsets, hits, side='right') - 1
    starts = np.array(starts)
    played = starts[index] + (hits - offsets[index]) / 24
    first = next(i for i in range(len(hits) - 2)
                 if hits[i+2] - hits[i] <= 960 and played[i+2] - played[i] <= 40.001)
    gaps = np.diff(starts) - sizes[:-1] / 24
    mask = (offsets[1:] > hits[0]) & (offsets[1:] <= hits[-1]) & (gaps > 0.001)
    points = np.flatnonzero(mask) + 1
    holes = gaps[mask]
    return dict(voice_ms=played[0], sustained_ms=played[first],
                end_ms=starts[-1]+sizes[-1]/24, underrun_ms=sum(holes),
                max_stall_ms=max(holes, default=0), quiet_ms=max(np.diff(played)-10),
                events=len(holes), over300=int(sum(holes > 300)),
                doublets=int(sum(np.diff(offsets[points]) <= 2400)))


def row(folder, r, js_cases):
    trace = r['timeline']
    assert not r['multi_epoch'] and r['group'] != 'interrupt' and trace
    assert len(set(e for _, e, _ in trace)) == 1
    assert all(b[0] >= a[0] for a, b in zip(trace, trace[1:]))
    assert all(n > 0 and n % 2 == 0 for _, _, n in trace)
    with wave.open(str(folder / (r['tag'] + '.wav')), 'rb') as f:
        assert (f.getframerate(), f.getnchannels(), f.getsampwidth()) == (24000, 1, 2)
        data = f.readframes(f.getnframes())
    assert len(data) == sum(n for _, _, n in trace)
    x = np.frombuffer(data, '<i2').astype(float) / 32768
    hits = 240 * np.flatnonzero((x[:x.size//240*240].reshape(-1, 240)**2).mean(axis=1) > .01**2)
    original = playout.calculate(folder, r)
    assert sha(data) == original['pcm_sha256']
    check = playout.calculate(folder, r, 0)
    assert abs(check['web_voice_ms'] - r['voice_ms']) < .02
    assert abs(check['web_all_stall_ms'] - r['stall_ms']) < .02
    entry = dict(id=r['id'], tag=r['tag'], pcm=sha(data), input=r['sha256'])
    case = dict(trace=trace)
    for key, cap in [('base', 0), ('short', 100), ('wide', 120)]:
        starts, triggered = schedule(trace, cap)
        metrics = score(trace, hits, starts)
        if key == 'base':
            for k in ['voice_ms','sustained_ms','end_ms','underrun_ms','max_stall_ms','quiet_ms']:
                assert abs(metrics[k] - original['web_'+k]) < .02, (r['id'], k)
        if key != 'wide':
            case[key] = starts
        entry[key] = dict(**{k:round(float(v), 3) if k.endswith('_ms') else v for k,v in metrics.items()},
                          triggers=[dict(packet=i+1, duration=trace[i][2]/48,
                                         next_in=round(trace[i+1][0]-trace[i][0],2) if i+1<len(trace) else None,
                                         added_wait=160-trace[i][2]/48) for i in triggered])
    js_cases.append(case)
    return entry


def aggregate(rows, mode):
    items = [r[mode] for r in rows]
    out = dict(rows=len(items), triggers=sum(len(i['triggers']) for i in items),
               affected=sum(bool(i['triggers']) for i in items))
    for k in ('events','doublets','over300','underrun_ms'):
        out[k] = round(sum(i[k] for i in items), 3)
    for k in ('voice_ms','sustained_ms','end_ms','underrun_ms','max_stall_ms','quiet_ms'):
        deltas = [round(i[k]-r['base'][k],3) for r,i in zip(rows,items)]
        out[k+'_delta'] = dict(worse=sum(d>.001 for d in deltas), best=min(deltas), worst=max(deltas))
    return out


def audit():
    assert __debug__
    js_cases = []
    result = {'web_sha256':sha(WEB.read_bytes()), 'patch_sha256':sha((HERE/'short.patch').read_bytes()), 'runs':{}}
    for name in RUNS:
        folder = ROOT / 'runs' / name
        env = json.loads((folder/'env.json').read_text())
        manifest = json.loads((folder/'sha.json').read_text())
        assert [v for k,v in manifest.items() if k.endswith('/web/index.html')] == [result['web_sha256']]
        for k,v in [('TTS_CONFIRM_ONSET','1'),('TTS_STREAM_QUIET','1'),('APXINF_QWEN3TTS_STREAM_FRAMES','2'),('APXINF_QWEN3TTS_MAX_WINDOW','3')]:
            assert env[k] == v
        source = (folder/'voice.jsonl').read_bytes()
        rows = [row(folder,json.loads(line),js_cases) for line in source.splitlines()]
        result['runs'][name] = dict(variant=env['APP_VARIANT'], voice_sha256=sha(source), rows=rows)
    subprocess.run(['node', str(HERE/'test.cjs')], input=json.dumps(js_cases), text=True, check=True)
    all_rows = [r for d in result['runs'].values() for r in d['rows']]
    for name, rows in [('all',all_rows), ('Edge28',result['runs']['fitR28']['rows'])]:
        result[name] = {mode:aggregate(rows,mode) for mode in ['base','short','wide']}
        print(name, json.dumps(result[name]['short'], ensure_ascii=False))
    return result


if __name__ == '__main__':
    result = audit()
    payload = json.dumps(result, ensure_ascii=False, indent=1, allow_nan=False) + '\n'
    saved = HERE/'result.json'
    if saved.exists():
        assert saved.read_text() == payload, 'replay differs from saved output'
    else:
        with saved.open('x') as f:
            f.write(payload)
