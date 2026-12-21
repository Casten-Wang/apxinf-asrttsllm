"""Reproduce Memo41 locally. Never modify Edge28 or replace an existing variant."""
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = ROOT / 'apps/Edge28'
APP = ROOT / 'apps/Memo41'
ARM = ROOT / 'M41.json'
BASE_SHA = '67c8ef0685c938266e569ce5095ceb3d83ea432c1139954de7593ae17347158d'
CONFIG_SHA = 'b2560673f9563aaf99a3983a3bfcad100a03a297fc9dc9acd2fe5cc8e803417d'


def tree_hash(root):
    digest = hashlib.sha256()
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            raise ValueError(f'unexpected symlink {path}')
        if path.is_file() and '__pycache__' not in path.parts:
            digest.update(path.relative_to(root).as_posix().encode() + b'\0')
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def main():
    cfg = (ROOT / 'F32.json').read_bytes()
    if hashlib.sha256(cfg).hexdigest() != CONFIG_SHA or tree_hash(BASE) != BASE_SHA:
        raise ValueError('F32 or Edge28 changed, review patch before building')
    arm = json.loads(cfg)
    arm.update(APP_VARIANT='Memo41', TTS_MEMO41='1')
    config = (json.dumps(arm, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode()
    with tempfile.TemporaryDirectory(dir=HERE) as folder:
        staged = Path(folder) / 'Memo41'
        shutil.copytree(BASE, staged, ignore=shutil.ignore_patterns('__pycache__'))
        subprocess.run(['patch', '-s', '-F', '0', '-p1', '-i', str(HERE / 'edge28.patch')],
                       cwd=staged, check=True, stdin=subprocess.DEVNULL)
        shutil.copyfile(HERE / 'memo41.py', staged / 'workers/memo41.py')
        for name in ('gateway/session_orchestrator.py', 'workers/qwen3_tts_server.py', 'workers/memo41.py'):
            compile((staged / name).read_bytes(), name, 'exec')
        digest = tree_hash(staged)
        if APP.is_symlink() or ARM.is_symlink():
            raise ValueError('unexpected output symlink')
        if APP.exists() and tree_hash(APP) != digest:
            raise ValueError('existing Memo41 differs, no changes made')
        if ARM.exists() and ARM.read_bytes() != config:
            raise ValueError('existing M41.json differs, no changes made')
        if not APP.exists():
            staged.rename(APP)
        if not ARM.exists():
            with ARM.open('xb') as output:
                output.write(config)
    print('Memo41', digest, 'M41.json', hashlib.sha256(config).hexdigest())


if __name__ == '__main__':
    main()
