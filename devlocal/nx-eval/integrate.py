"""Reproduce J in a staging directory. Do not update existing experimental arms."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess, shutil, json, hashlib
from trials import write

def files(path):
    return {str(p.relative_to(path)):hashlib.sha256(p.read_bytes()).hexdigest() for p in path.rglob('*') if p.is_file() and '__pycache__' not in p.parts}

def assemble():
    root=Path('apps'); dest=root/'J'
    with TemporaryDirectory(dir=root) as tmp:
        work=Path(tmp)/'J'; shutil.copytree(root/'H',work,ignore=shutil.ignore_patterns('__pycache__','*.orig'))
        for p in ('asr/long.patch','tts/extra/flow.patch'):
            with open(p,'rb') as data:subprocess.run(['patch','-p1','-F','0','-f','-d',str(work)],stdin=data,check=True)
        for p in work.rglob('*.orig'):p.unlink()
        for p in work.rglob('*.py'):compile(p.read_bytes(),str(p),'exec')
        if dest.exists():assert files(dest)==files(work),'J changed, choose a new label'
        else:work.rename(dest)
    for arm,base in [('J','H'),('JK','HK'),('J0','H0')]:
        write(arm,base,APP_VARIANT='J',ASR_LONG_TURN=1,EDGE_MAX_BUFFER_SECONDS=36,VAD_MAX_SPEECH_SECONDS=36)
    print(files(dest)['gateway/session_orchestrator.py'])
if __name__=='__main__':assemble()
