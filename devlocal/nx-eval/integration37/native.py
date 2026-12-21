"""Read local TC archives only. Emit JSON on stdout. No subprocesses or network calls.

python3 -B integration37/native.py [native02TC0 native02TC3 ...]
The first run must be a TC0 reference. Missing archives are explicitly listed.
"""
import argparse
import csv
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from statistics import median

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tts'))
from tts_probe import measure, TEXTS
from extra.pcm_compare import compare, load, silence

KEYS = ('short', 'med', 'long', 'xlong', 'command')
FLAGS = {'TC0': {}, 'TC1': {'PACK_FIXED_ROWS': '1'}, 'TC2': {'BF16_PERSIST_KV4': '1'},
         'TC3': {'CODEC_READ_SLICE': '1'}}
for width in (8, 16, 32):
    FLAGS[f'TC{width}'] = dict(FLAGS['TC3'], CODEC_TAIL_FRAMES=str(width))
SOURCES = ('guard.py', 'B.env', 'apps/H/workers/qwen3_tts_server.py', 'tts/tts_probe.py',
           'tts/fixed_prompt.patch', 'tts/predictor_kv4.patch', 'tts/extra/codec_tail.patch',
           'tts/build_isolated.sh')
STAGES = ('prompt', 'prefill', 'decode', 'codec', 'pred', 'talker')


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metadata(run, data):
    inv, env, sha = (read(run / f'{key}.json') for key in ('invocation', 'env', 'sha'))
    arm = inv['arm']
    check(arm in FLAGS and inv['parts'] == 'tts', 'unsupported invocation')
    home = Path(inv['app']).parents[1]
    check(Path(inv['app']) == home / 'apps/H', 'wrong worker path')
    cfg = read(ROOT / f'{arm}.json')
    sources = {name: digest(ROOT / name) for name in (*SOURCES, f'{arm}.json')}
    for name, value in sources.items():
        check(sha[str(home / name)] == value, f'source mismatch {name}')
    flags = {'APXINF_TTS_' + k: v for k, v in FLAGS[arm].items()}
    for switch in set().union(*FLAGS.values()):
        key = 'APXINF_TTS_' + switch
        check(env.get(key) == flags.get(key), f'wrong flag {key}')
    check(all(env[k] == v for k, v in cfg.items()), 'arm differs from env')
    check(env['TTS_LIB_DIR'] == env['QWEN3_TTS_LIB_DIR'], 'library path mismatch')
    lib = sha[env['TTS_LIB_DIR'] + '/apxinf_py.so']
    check(re.fullmatch('[0-9a-f]{64}', lib), 'invalid library hash')
    cmd = (f"tts/tts_probe.py --rounds {data['rounds']} --out runs/{run.name}/results.json "
           f"--pcm-dir runs/{run.name}/pcm")
    log = (ROOT / f'{run.name}.log').read_text()
    check(inv['commands'] == [cmd] and f'RUN {cmd}' in log.splitlines(), 'probe command mismatch')
    check(re.findall(r'\[EXIT\] exit_code=(\d+)', log) == ['0'], 'missing clean exit')
    shared = {k: v for k, v in env.items() if k not in {*flags, 'RUN_DIR', 'LLM_PID_FILE'}}
    check(str(data['port']) == shared['QWEN3_TTS_PORT'], 'port mismatch')
    return arm, lib, shared, inv['kernel'], sources


def telemetry(run):
    def table(file):
        with (run / file).open() as stream:
            return list(csv.DictReader(stream, delimiter='\t'))
    mem = table('memory.tsv')
    power = [r for r in table('power.tsv') if r['phase'] == 'tts/tts_probe.py']
    return dict(min_free_mib=min(int(r['avail_kib']) for r in mem) // 1024,
                max_temp_c=max(int(r['temp_mC']) for r in mem) / 1000,
                probe_gpu_mhz=sorted({int(r['gpu_Hz']) / 1e6 for r in power}),
                probe_power_samples=len(power))


def verify_pcm(row, run, ref):
    key = row['key']
    pcm = load(run / 'pcm' / f"{key}_{row['round']}.pcm")
    sizes, times = row['packet_samples'], row['arrivals_ms']
    check(len(times) == len(sizes) > 0 and all(type(n) is int and n > 0 for n in sizes)
          and pcm.size == sum(sizes) == row['samples'], f'{key} packet length')
    check(all(math.isfinite(t) for t in [*times, row['total_ms']]) and times == sorted(times)
          and 0 < times[0] <= times[-1] <= row['total_ms'], f'{key} invalid timestamp')
    packets = []
    offset = 0
    for n in sizes:
        packets.append(pcm[offset:offset+n].tobytes())
        offset += n
    actual = measure(packets, times, row['total_ms'])
    for field, value in actual.items():
        ok = math.isclose(value, row[field], abs_tol=1e-7) if isinstance(value, float) else value == row[field]
        check(ok, f'{key} mismatch {field}')
    raw_ref = load(ref / 'pcm' / f'{key}_0.pcm')
    info = silence(pcm)
    return dict(**compare(raw_ref, pcm), tail_ms=info['tail_ms'], inner_ms=info['max_inner_ms'],
                lead5_ms=info['lead_ms'])


def analyze(run, ref, common):
    data = read(run / 'results.json')
    arm, lib, shared, kernel, sources = metadata(run, data)
    check(data['texts'] == {k: TEXTS[k] for k in KEYS} and data['rounds'] > 0, 'wrong corpus')
    identity = (lib, shared, kernel, data['rounds'])
    if run == ref:
        check(arm == 'TC0', 'reference must be TC0')
    else:
        check(common == identity, 'different library, environment, kernel, rounds or invalid reference')
    rows = data['rows']
    expected = [(key, i) for i in range(data['rounds']) for key in KEYS]
    check([(r['key'], r['round']) for r in rows] == expected, 'missing, reordered or duplicate rows')
    check({p.name for p in (run / 'pcm').glob('*.pcm')} == {f'{k}_{i}.pcm' for k, i in expected}, 'PCM file set')
    log = (run / 'tts.log').read_text()
    check(log.count('sr=24000') == 1 and 'WARNING' not in log and 'Traceback' not in log, 'worker log error')
    body = log.split('sr=24000')[1]  # exclude warmup
    events = re.findall(r'^\[q3tts\] text=(.+?) chunks=(\d+) .*? complete=(\w+)$', body, re.M)
    stages = [dict(re.findall(r'(\w+)=([\d.]+)', line)) for line in body.splitlines()
              if line.startswith('[qwen3-tts] prompt=')]
    check(len(events) == len(stages) == len(rows), 'worker event count')
    details, warnings = [], list(data['issues'])
    for row, event, stage in zip(rows, events, stages):
        key = row['key']
        check(event == (repr(TEXTS[key][:24]), str(len(row['arrivals_ms'])), 'True'), f'{key} completion')
        check(int(stage['frames']) * 1920 == row['samples'], f'{key} frames')
        check(data['hashes'][key] == row['sha256'], f'{key} digest mismatch')
        quality = verify_pcm(row, run, ref)
        if not quality['exact']:
            warnings.append(f"{key}/{row['round']} PCM differs from TC0")
        if (row['active_ms'] < 100 or row['lead_ms'] >= 900 or row['clip_fraction'] > .001
                or max(quality['tail_ms'] or 0, quality['inner_ms'] or 0) >= 1200):
            warnings.append(f'{key} silence/clipping anomaly')
        fields = ('key', 'round', 'first_ms', 'active_packet_ms', 'lead_ms', 'trim_stall_ms', 'stall_ms',
                  'max_gap_ms', 'audio_ms', 'total_ms', 'clip_fraction', 'sha256', 'samples')
        details.append(dict(**{k: row[k] for k in fields}, **quality,
                            **{k: float(stage[k]) for k in STAGES}))
    sums = {k: sum(r[k] for r in details) for k in (*STAGES, 'audio_ms', 'total_ms')}
    summary = dict(arm=arm, library_sha256=lib, source_sha256=sources,
                   bf16_grid=shared.get('APXINF_TTS_BF16_GRID'),
                   complete=len(details), exact=sum(r['exact'] for r in details), warnings=warnings,
                   weighted_rtf=sums['total_ms']/sums['audio_ms'], sums_ms=sums,
                   first_median_ms=median(r['first_ms'] for r in details),
                   first_max_ms=max(r['first_ms'] for r in details),
                   active_packet_max_ms=max((r['active_packet_ms'] for r in details if r['active_packet_ms'] is not None), default=None),
                   trim_stall_max_ms=max((r['trim_stall_ms'] for r in details if r['trim_stall_ms'] is not None), default=None),
                   telemetry=telemetry(run), rows=details)
    return summary, identity


def audit(names):
    results, reference, common = {}, None, None
    for name in names:
        run = ROOT / 'runs' / name
        if not run.is_dir():
            log = ROOT / f'{name}.log'
            codes = re.findall(r'\[EXIT\] exit_code=(\d+)', log.read_text()) if log.exists() else []
            failed = any(code != '0' for code in codes)
            results[name] = dict(status='invalid' if failed else 'missing', exit_codes=codes,
                                 log_bytes=log.stat().st_size if log.exists() else None)
            continue
        try:
            info, identity = analyze(run, ROOT / 'runs' / names[0], common)
            if name == names[0] and not info['warnings']:
                reference, common = info, identity
            if reference:
                info['rtf_reduction_pct'] = 100 * (1 - info['weighted_rtf'] / reference['weighted_rtf'])
                for row, base in zip(info['rows'], reference['rows']):
                    row['delta_total_ms'] = row['total_ms'] - base['total_ms']
                    row['delta_first_ms'] = row['first_ms'] - base['first_ms']
            results[name] = dict(status='warning' if info['warnings'] else 'verified', **info)
        except (ValueError, KeyError, OSError, TypeError, IndexError, AttributeError) as exc:
            results[name] = dict(status='invalid', error=str(exc))
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs', nargs='*', default=['native02' + k for k in FLAGS])
    names = parser.parse_args().runs
    if len(names) != len(set(names)) or any(not re.fullmatch(r'[\w-]+', n) for n in names):
        parser.error('expected unique run directory names')
    result = audit(names)
    print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    raise SystemExit(2 if any(v['status'] in ('invalid', 'warning') for v in result.values()) else
                     1 if any(v['status'] == 'missing' for v in result.values()) else 0)
