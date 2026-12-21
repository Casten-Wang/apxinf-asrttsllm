"""Guarded W23/none build and staging. Never load a model or start a service here."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
NX = Path('/home/wwxq/apxopt/results/nx_eval_953de4')
FLAG = 'TTS_ONSET_FALLBACK_V1'
GW = 'gateway/session_orchestrator.py'
WORKER = 'workers/qwen3_tts_server.py'


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def verify(folder, manifest):
    for line in manifest.read_text().splitlines():
        digest, name = line.split('  ')
        require(sha(folder/name) == digest, 'hash mismatch: '+name)


def tag(value):
    require(re.fullmatch(r'FB2[A-Za-z0-9]{3,24}',value), 'expected FB2 followed by 3-24 ASCII letters/digits')
    return value


def write_new(path, obj):
    with path.open('x') as f:
        json.dump(obj, f, ensure_ascii=False, allow_nan=False, indent=2)


def read(path):
    return json.loads(path.read_text())


def guarded(parts, arm, label, expected):
    out = Path(os.environ['RUN_DIR'])
    require(Path.cwd() == NX and out == NX/'runs'/label and out.resolve() == out,'unexpected job path')
    inv = read(out/'invocation.json')
    require(inv['parts']==parts and inv['arm']==arm and len(inv['commands'])==1,'unexpected guard job')
    require(sha(HERE/'payload.sha256')==expected, 'wrong payload manifest')
    verify(HERE,HERE/'payload.sha256')
    verify(NX,HERE/'inputs.sha256')
    for name in ('payload.sha256','patched.sha256','inputs.sha256'):
        shutil.copyfile(HERE/name,out/name)
    return out


def library(root, source):
    return root/'builds/tts_fallback_v2/runs'/(tag(source)+'Build')/'lib/apxinf_py.so'


def validate_build(root, source, expected=None):
    lib = library(root, source)
    require(lib.resolve()==lib and lib.is_file(), 'missing independent library')
    record = read(root/'runs'/(source+'Build')/'build.json')
    require(record['source']==source and record['lib']==str(lib) and record['sha256']==sha(lib),'library provenance mismatch')
    require(record['payload']==sha(HERE/'payload.sha256'), 'different build inputs')
    if expected is not None:
        require(record['sha256']==expected, 'local build receipt mismatch')
    return record


def configs(root, name, lib):
    cfg = read(root/'W23.json')
    require(cfg['APP_VARIANT']=='W' and cfg['TTS_RETRY_ABORT_MS']=='640' and
            all(cfg[k]=='1' for k in ('TTS_STOP_SILENCE','TTS_COMPLETION_V1','QWEN3_TTS_REUSE_PCM')), 'wrong W23')
    cfg.update(APP_VARIANT=tag(name), TTS_LIB_DIR=str(lib.parent), APXINF_TTS_ZH_ONSET='0',
               TTS_TRIM_THRESHOLD='0.010', TTS_ROBUST_STREAM='1', APXINF_QWEN3TTS_TIMING='1')
    return {name+suffix:dict(cfg, **{FLAG:value}) for suffix, value in [('Off','0'),('On','1')]}


def reserve(root, name):
    targets = [root/'apps'/tag(name)]
    for suffix in ('Off','On'):
        targets += [root/(name+suffix+'.json'),root/'runs'/(name+suffix)]
    for path in targets:
        require(path.resolve()==path and not path.exists() and not path.is_symlink(), 'refusing existing or redirected '+str(path))


def stage(root,out,name,record):
    reserve(root,name)
    app = root/'apps'/name
    shutil.copytree(root/'apps/W',app,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    subprocess.run(['patch','-p1','--batch','--forward','--fuzz=0','-d',str(app)],input=(HERE/'app_v2.patch').read_bytes(),check=True)
    for path in (GW, WORKER):
        compile((app/path).read_bytes(),path,'exec')
    arms = configs(root,name,Path(record['lib']))
    for arm,cfg in arms.items():
        write_new(root/(arm+'.json'),cfg)
        write_new(out/(arm+'.json'),cfg)
    write_new(out/'pair.json',dict(build=record,app={s:sha(app/s) for s in (GW, WORKER)},arms=list(arms)))


def main():
    name, source, payload, expected = sys.argv[1:]
    tag(name); tag(source)
    fresh = name==source
    out = guarded('none','W23',name+('Build' if fresh else 'Prep'),payload)
    reserve(NX,name)
    if fresh:
        require(expected=='new','fresh build expected')
        subprocess.run(['bash',str(HERE/'build_fallback.sh')],check=True)
        lib = library(NX,name)
        write_new(out/'build.json',dict(source=name,lib=str(lib),sha256=sha(lib),payload=payload))
    record = validate_build(NX,source,None if fresh else expected)
    stage(NX,out,name,record)


if __name__=='__main__':
    main()
