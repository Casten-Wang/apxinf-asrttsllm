"""Offline only. Build once, then verify byte for byte with python3 -B final54/compose.py."""
import difflib
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'apps/Joint54'
CFG = ROOT / 'J54.json'
GW = 'gateway/session_orchestrator.py'
SPLIT = 'gateway/clause_splitter.py'
HINT = 'gateway/hint42.py'
STEPS = 'gateway/user_steps.py'
TTS = '37ce5fbfa14f1958f869356037c3c316c275f2bf2371f1140174109ab553fa9f'
# Pin the entire local trees, including the README omitted by the fit manifests.
SOURCES = {
    'F32': ('Edge28', None, '7474f3ed4402f98c72ae4565376535c502b273793eafcf5538789aa3f1868f43'),
    'H42': ('Hint42', 'TTS_HINT42', '1032f778a649b2bfb4a3d17ecf99411c963839d77189b89814acf1ef71f70cc3'),
    'U48': ('Update48', 'GW_UPDATED_STEPS', 'e67009fc5f915acb56b14b0f15f1b78a5b2b4352d56d4f86e5a6e1957ccc3847'),
    'Q45': ('Quote45', 'CLAUSE_QUOTE_FIRST', 'b0e98a500fd0d4e8c0c5422ac7df01533675db0f98987f9e6dbbbfc739ebcbef'),
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def tree_hash(files):
    hashes = {name: digest(data) for name, data in files.items()}
    return digest(json.dumps(hashes, sort_keys=True).encode())


def snapshot(folder):
    require(folder.is_dir() and not folder.is_symlink(), folder)
    files = {}
    for p in folder.rglob('*'):
        require(not p.is_symlink() and (p.is_file() or p.is_dir()), p)
        if p.is_file():
            files[p.relative_to(folder).as_posix()] = p.read_bytes()
    return files


def source(label, baseline):
    name, flag, expected = SOURCES[label]
    files = snapshot(ROOT / 'apps' / name)
    require(tree_hash(files) == expected, f'{name} source drift')
    manifest = json.loads((ROOT / 'runs' / ('fit' + label) / 'sha.json').read_bytes())
    prefix = '/apps/' + name + '/'
    recorded = {k.split(prefix)[1]: v for k, v in manifest.items() if prefix in k}
    require(recorded == {k: digest(v) for k, v in files.items() if k.endswith(('.py', '.html'))},
            f'{name} differs from fit manifest')
    require([v for k, v in manifest.items() if k.endswith('/libs/tts/apxinf_py.so')] == [TTS], label)
    cfg = (ROOT / (label + '.json')).read_bytes()
    require([v for k, v in manifest.items() if k.endswith('/' + label + '.json')] == [digest(cfg)], label)
    require(json.loads(cfg) == dict(baseline, APP_VARIANT=name, **({flag: '1'} if flag else {})), label)
    return files


def merge_session(base, hint, update):
    original = base.splitlines(keepends=True)
    changes = []
    for data, count in ((hint, 23), (update, 3)):
        lines = data.splitlines(keepends=True)
        ops = difflib.SequenceMatcher(None, original, lines, autojunk=False).get_opcodes()
        edits = [(i, j, lines[a:b]) for tag, i, j, a, b in ops if tag != 'equal']
        require(len(edits) == count, 'unexpected edit count')
        changes.extend(edits)
    out = original[:]
    boundary = len(out) + 1
    for i, j, replacement in sorted(changes, reverse=True):
        require(j < boundary or (i < j == boundary), 'overlapping edits')
        out[i:j] = replacement
        boundary = i
    return b''.join(out)


def compose():
    raw = (ROOT / 'F32.json').read_bytes()
    require(digest(raw) == 'b2560673f9563aaf99a3983a3bfcad100a03a297fc9dc9acd2fe5cc8e803417d', 'F32 drift')
    cfg = json.loads(raw)
    base = source('F32', cfg)
    hint, update, quote = [source(k, cfg) for k in ('H42', 'U48', 'Q45')]
    for files, allowed in ((hint, {GW, HINT}), (update, {GW, STEPS}), (quote, {SPLIT})):
        require({k for k in base.keys() | files.keys() if files.get(k) != base.get(k)} == allowed,
                f'unexpected changes outside {allowed}')
    joint = dict(base)
    joint[HINT], joint[STEPS], joint[SPLIT] = hint[HINT], update[STEPS], quote[SPLIT]
    joint[GW] = merge_session(base[GW], hint[GW], update[GW])
    for name, data in joint.items():
        if name.endswith('.py'):
            compile(data, name, 'exec')
    cfg.update({flag: '1' for _, flag, _ in SOURCES.values() if flag})
    cfg['APP_VARIANT'] = APP.name
    return joint, (json.dumps(cfg, indent=2, sort_keys=True) + '\n').encode()


def write_once(app, cfg, files, data):
    # Even a partial prior run must be inspected before any new writes.
    if app.exists() or cfg.exists() or app.is_symlink() or cfg.is_symlink():
        require(snapshot(app) == files, f'refusing to replace {app}')
        require(not cfg.is_symlink() and cfg.is_file() and cfg.read_bytes() == data,
                f'refusing to replace {cfg}')
        return
    app.mkdir()
    for name, content in sorted(files.items()):
        path = app / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as f:
            f.write(content)
    with cfg.open('xb') as f:
        f.write(data)
    require(snapshot(app) == files and cfg.read_bytes() == data, 'output verification failed')


if __name__ == '__main__':
    files, config = compose()
    write_once(APP, CFG, files, config)
    print(APP.name, len(files), tree_hash(files))
    for name in (GW, HINT, STEPS, SPLIT):
        print(name, digest(files[name]))
    print(CFG.name, digest(config))
