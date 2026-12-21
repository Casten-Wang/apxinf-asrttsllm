"""Rebuild the internal F32 archive offline from pinned local evidence. Python 3.9+."""
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / 'reports/package56'
NAME = 'NX-F32-56'
# SHA256 of env.json || invocation.json || sha.json in that order, without separators.
RUNS = {
    'fitF32': '7ce6bb6155c7710656ae7f21776c98b12d175c85034afa7d12079925dedbddf6',
    'cycle32-turns': 'b26e0ee5fa89a77ab7a58b0be63df344f9017a0c8d7040d8aab52e7b74b3c0df',
    'cycle32-common': '8476de23ea169da0c301e132ab5c61f49184eb0701370decd88f52c6152f6a1c',
}
WEIGHTS = 'b827a15df5b81d451b00553d55b20e98ef364137bd99adc7152503d879bd52d6'
# Offline scoring tools were frozen independently, not hashed by the board guard.
SCORING = {
    'resources.py': 'bc79cf2dc9e8d660aeb44be23e3b2c84ee1d926dd597c0e3ef6b5ef86aba4d23',
    'readback/score.py': 'fed61959fa5b2cae78c5680d0664743ff67363564d5cf9be91f0334e60c7109a',
    'admission.py': 'f1e3974a8afddccc8cf90a6b2f82f7c4741897c5f5c1275895b195f70018c81b',
}
ELF = {'llm/apxinf-llm-server': 'LLM_BIN', 'asr/apxinf_py.so': 'ASR_SO_DIR',
       'tts/apxinf_py.so': 'TTS_LIB_DIR'}


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path, expected=None):
    require(path.is_file() and path.resolve() == path, f'missing or linked input: {path}')
    data = path.read_bytes()
    require(expected is None or sha(data) == expected, f'drift: {path}')
    return data


def needed(data):
    """Read ELF64 little-endian AArch64 dynamic section without executing the object."""
    require(data[:6] == b'\x7fELF\x02\x01' and struct.unpack_from('<H', data, 18)[0] == 183,
            'expected AArch64 ELF64')
    start = struct.unpack_from('<Q', data, 40)[0]
    size, count = struct.unpack_from('<HH', data, 58)
    sections = [struct.unpack_from('<IIQQQQIIQQ', data, start + i*size) for i in range(count)]
    dyn, = [s for s in sections if s[1] == 6]  # SHT_DYNAMIC, sh_link identifies .dynstr
    strings = sections[dyn[6]]
    table = data[strings[4]:strings[4]+strings[5]]
    result = []
    for pos in range(dyn[4], dyn[4]+dyn[5], dyn[9]):
        tag, offset = struct.unpack_from('<qQ', data, pos)
        if tag == 1:
            result.append(table[offset:table.index(b'\0', offset)].decode('ascii'))
    require(result, 'missing DT_NEEDED')
    return result


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode()


def payload():
    files = {name: read(HERE / name) for name in ('README.md', 'verify.py')}
    records = []
    for label, digest in RUNS.items():
        raw = [read(ROOT / 'runs' / label / (s+'.json')) for s in ('env', 'invocation', 'sha')]
        require(sha(b''.join(raw)) == digest, label)
        env, invocation, hashes = map(json.loads, raw)
        require(invocation['arm'] == 'F32' and invocation['parts'] == 'all', label)
        files[f'evidence/{label}.invocation.json'] = raw[1]
        if label == 'fitF32':
            files['evidence/fitF32.env.json'] = raw[0]
        require(env['LLM_PID_FILE'] == env['RUN_DIR']+'/llm.pid', 'bad PID path')
        records.append(({k:v for k,v in env.items() if k not in ('RUN_DIR', 'LLM_PID_FILE')},
                        invocation['app'], invocation['kernel'], hashes))
    require(records.count(records[0]) == len(RUNS), 'inconsistent F32 evidence')
    env, app, kernel, hashes = records[0]
    base = Path(app).parents[1]
    require(Path(app) == base/'apps/Edge28', app)
    sources = {str(Path(p).relative_to(base)): v for p,v in hashes.items() if Path(p).is_relative_to(base)}
    code = sorted(k for k in sources if k.startswith('apps/Edge28/'))
    require(len(code) == 54 and all(k.endswith('.py') or k == 'apps/Edge28/web/index.html' for k in code), 'application list')
    for name in code + ['F32.json', 'B.env', 'llm/kv.patch', 'llm/stream_utf8.patch', 'llm/build.sh', 'llm/rebuild.sh']:
        files[name] = read(ROOT/name, sources[name])
    for name in ('guard.py', 'corpus.py', 'voice.py', 'paced14/voice.py', 'meeting10/meeting_probe.py'):
        files['eval/'+name] = read(ROOT/name, sources[name])
    for name, digest in SCORING.items():
        files['eval/'+name] = read(ROOT/name, digest)
    external = {str(base/name): sources[name] for name in ('catalog.json','asr/manifest.jsonl')}
    native = {}
    for name, key in ELF.items():
        original = env[key] if key == 'LLM_BIN' else env[key]+'/apxinf_py.so'
        data = read(ROOT/'binaries14'/name, hashes[original])
        files['native/'+name] = data
        native['native/'+name] = dict(original=original, sha256=sha(data), bytes=len(data), needed=needed(data))
    weights = json.loads(read(ROOT/'runs/modelIDs/weights.json', WEIGHTS))
    model_hashes = {}
    for row in weights:
        p = Path(row['path'])
        require(p.is_relative_to(env[row['kind']]) and '..' not in p.parts, p)
        model_hashes[str(p)] = row['sha256']
    require(len(model_hashes) == len(weights) == 55, 'model count')
    files['models.sha256'] = ''.join(f'{v}  {p}\n' for p,v in sorted(model_hashes.items())).encode()
    files['sources.json'] = json_bytes(dict(kernel=kernel, runs=RUNS, native=native, external_eval=external,
        model_inventory_sha256=WEIGHTS, model_bytes=sum(w['bytes'] for w in weights), scoring=SCORING))
    for name, data in files.items():
        if name.endswith('.py'):
            compile(data, name, 'exec')
        require(not re.search(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:AKIA|ASIA)[A-Z0-9]{16}|ghp_[A-Za-z0-9]{36}',data), name)
    files['SHA256SUMS'] = ''.join(f'{sha(files[k])}  {k}\n' for k in sorted(files)).encode()
    return files


def archive(files):
    stream = io.BytesIO()
    with gzip.GzipFile(filename='', fileobj=stream, mode='wb', mtime=0, compresslevel=6) as gz:
        with tarfile.open(fileobj=gz, mode='w|', format=tarfile.USTAR_FORMAT) as tar:
            for name, data in sorted(files.items()):
                member = tarfile.TarInfo(NAME+'/'+name)
                member.mode = 0o755 if name.startswith('native/') else 0o644
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
    result = stream.getvalue()
    with tarfile.open(fileobj=io.BytesIO(result), mode='r|gz') as tar:
        found = []
        for m in tar:
            name = str(Path(m.name).relative_to(NAME))
            require(m.isfile() and tar.extractfile(m).read() == files[name], name)
            found.append(name)
        require(found == sorted(files), 'archive membership')
    return result


def publish(path, data):
    if path.exists():
        require(read(path) == data, f'refusing to overwrite {path}')
    else:
        with path.open('xb') as f:
            f.write(data)


if __name__ == '__main__':
    os.umask(0o077)
    contents = payload()
    data = archive(contents)
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT/(NAME+'.tar.gz')
    publish(target, data)
    publish(OUT/(target.name+'.sha256'), f'{sha(data)}  {target.name}\n'.encode())
    print(target.name, len(contents), 'files', len(data), 'bytes', sha(data))
