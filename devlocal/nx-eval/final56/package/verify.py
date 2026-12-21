"""Inspect F32 locally or prepare a new evaluation tree. Never starts a service."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat

ROOT = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    require(path.is_file(), f'not a file: {path}')
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def manifest(path):
    rows = [line.split('  ', 1) for line in path.read_text().splitlines()]
    result = {name: value for value, name in rows}
    require(len(rows) == len(result) and all(re.fullmatch('[a-f0-9]{64}', h) for h in result.values()), path)
    return result


def check():
    expected = manifest(ROOT/'SHA256SUMS')
    found = set()
    for path in ROOT.rglob('*'):
        require(not path.is_symlink(), path)
        if path.is_dir():
            continue
        name = str(path.relative_to(ROOT))
        require(path.is_file(), name)
        if name == 'SHA256SUMS':
            continue
        require(name in expected and digest(path) == expected[name], f'unexpected or changed: {name}')
        allowed_mode = 0o755 if name.startswith('native/') else 0o644
        mode = stat.S_IMODE(path.stat().st_mode)
        require(mode & ~allowed_mode == 0 and mode & 0o700 == allowed_mode & 0o700, f'mode: {name}')
        if name.endswith('.py'):
            compile(path.read_bytes(), name, 'exec')
        found.add(name)
    require(found == set(expected), f'missing: {sorted(set(expected)-found)}')
    info = json.loads((ROOT/'sources.json').read_bytes())
    env = json.loads((ROOT/'evidence/fitF32.env.json').read_bytes())
    require(len(info['native']) == 3 and len(manifest(ROOT/'models.sha256')) == 55, 'inventory')
    require(sum(k.startswith('apps/Edge28/') for k in found) == 54, 'app count')
    for name, row in info['native'].items():
        require(expected[name] == row['sha256'], name)
    cfg = json.loads((ROOT/'F32.json').read_bytes())
    require(all(env[key] == value for key,value in cfg.items()), 'F32 overlay')
    return info, env


def board(info, env):
    require(platform.system() == 'Linux' and platform.machine() == 'aarch64'
            and platform.release() == info['kernel'], 'requires the original NX kernel and architecture')
    py = Path(env['NX_STACK_PY'])
    require(py.is_file() and os.access(py, os.X_OK), py)
    for path, expected in manifest(ROOT/'models.sha256').items():
        require(digest(Path(path)) == expected, f'model mismatch: {path}')
    for path, expected in info['external_eval'].items():
        require(digest(Path(path)) == expected, f'evaluation input mismatch: {path}')
    catalog = json.loads((Path(env['RUN_DIR']).parents[1]/'catalog.json').read_bytes())
    cases = {row['id']: row['path'] for row in catalog}
    for label in info['runs']:
        command, = json.loads((ROOT/'evidence'/f'{label}.invocation.json').read_bytes())['commands']
        for key in command.split()[1:]:
            path = Path(cases[key])
            require(path.is_absolute() and path.is_file(), f'missing input: {key}')


def stage(target, info, env):
    """Copy verified evaluation sources. Only three paths in the new F32 overlay change."""
    require(target.is_absolute() and target.resolve() == target and not target.is_relative_to(ROOT)
            and re.fullmatch(r'[A-Za-z0-9_./-]+', str(target)), 'need a new absolute path outside this package')
    target.mkdir(mode=0o700, exist_ok=False)
    sources = {name.removeprefix('eval/'): ROOT/name for name in manifest(ROOT/'SHA256SUMS')
               if name.startswith(('apps/', 'eval/')) or name == 'B.env'}
    base = Path(env['RUN_DIR']).parents[1]
    for path in info['external_eval']:
        sources[str(Path(path).relative_to(base))] = Path(path)
    for name, source in sources.items():
        dest = target/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = source.read_bytes()
        if str(source) in info['external_eval']:
            require(hashlib.sha256(data).hexdigest() == info['external_eval'][str(source)], source)
        with dest.open('xb') as f:
            f.write(data)
    cfg = json.loads((ROOT/'F32.json').read_bytes())
    cfg.update(LLM_BIN=str(ROOT/'native/llm/apxinf-llm-server'), ASR_SO_DIR=str(ROOT/'native/asr'),
               TTS_LIB_DIR=str(ROOT/'native/tts'))
    with (target/'F32.json').open('x') as f:
        json.dump(cfg, f, indent=2, sort_keys=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--board', action='store_true', help='also verify original NX inputs')
    options.add_argument('--stage', type=Path, help='verify NX inputs and prepare a new private evaluation directory')
    args = parser.parse_args()
    info, env = check()
    print('OK: internal hashes, membership, Python syntax, native records and F32 overlay')
    if args.board or args.stage:
        board(info, env)
        print('OK: original board metadata, Python path, 55 external hashes, two evaluation indexes, WAV presence')
    if args.stage:
        stage(args.stage, info, env)
        print('Prepared', args.stage, 'without starting services')
