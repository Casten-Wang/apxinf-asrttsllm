"""Patch and verify a disposable copy. --keep retains a local copy only."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
BASE=ROOT/'apps/Interrupt'
PATCH=HERE/'local16.patch'
WORKER='workers/qwen3_tts_server.py'
GATEWAY='gateway/session_orchestrator.py'
HASHES={WORKER:'4909eb5ed2345925f2ba99fe1a8411c61c59e0df5d9b7637db3def16d220851c',
        GATEWAY:'baeb5a0d662248e6daacc6782c6d9a2ce6f6a4faac701ba154c01be456a5aacd'}


def digest(path): return sha256(path.read_bytes()).hexdigest()


@contextmanager
def candidate():
    for name,expected in HASHES.items():
        if digest(BASE/name)!=expected: raise ValueError('Unexpected Interrupt revision '+name)
    with TemporaryDirectory(dir=HERE) as tmp:
        app=Path(tmp)/'Local16'
        shutil.copytree(BASE,app,ignore=shutil.ignore_patterns('__pycache__','*.orig'))
        result=subprocess.run(['patch','-f','-F','0','-p1'],input=PATCH.read_text(),text=True,
                              cwd=app,check=True,capture_output=True)
        if any(k in (result.stdout+result.stderr).lower() for k in ('offset','fuzz')):
            raise ValueError('Patch does not match exactly')
        changed=set()
        for file in app.rglob('*'):
            if file.is_file():
                name=str(file.relative_to(app))
                if digest(file)!=digest(BASE/name): changed.add(name)
                if file.suffix=='.py': compile(file.read_bytes(),name,'exec')
        if changed!=set(HASHES): raise ValueError(changed)
        yield app


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--keep',action='store_true')
    with candidate() as app:
        for name in HASHES: print(name, digest(app/name))
        print(PATCH.name,digest(PATCH))
        if parser.parse_args().keep:
            dest=HERE/'Local16'
            if dest.exists() or dest.is_symlink(): raise FileExistsError(dest)
            app.rename(dest)
            print(dest)
