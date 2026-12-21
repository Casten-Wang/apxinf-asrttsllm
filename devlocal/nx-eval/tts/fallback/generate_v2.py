"""Offline regeneration for W23. Preserve the original 900-only patch and ABI."""
import hashlib
import shutil
import tempfile
from pathlib import Path
import generate as g

LEGACY = ['fixed_prompt.patch', 'predictor_kv4.patch', 'extra/codec_tail.patch', 'extra/onset.patch']
BASE_WORKER = g.NATIVE.parent/'nx_tools/qwen3_tts_server.py'
GW1, WORKER1 = g.gateway, g.worker


def gateway(source):
    return g.once(GW1(source), 'abort_ms == 900.0', 'abort_ms in (640.0, 900.0)')


def worker(source):
    return g.once(WORKER1(source), 'limit.abort_ms == 900', 'limit.abort_ms in (640, 900)')


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate():
    with tempfile.TemporaryDirectory(dir=g.HERE) as tmp:
        tmp = Path(tmp)
        root = tmp/'apxinf-unified'
        native = [g.MODEL, g.TRAIT, g.BINDING, g.RUNNER, g.FRONTEND,
                  'crates/apxinf-cuda-new/native/kernels/custom/gemv.cu',
                  'crates/apxinf-model/src/qwen3_tts/code2wav.rs']
        for name in native:
            (root/name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(g.NATIVE/name, root/name)
        for patch in [g.HERE.parent/n for n in LEGACY] + [g.HERE/'native.patch']:
            g.apply(tmp, patch.read_text())
        (tmp/'workers').mkdir()
        shutil.copyfile(BASE_WORKER, tmp/g.WORKER)
        g.apply(tmp, (g.HERE.parent/'worker_pcm.patch').read_text())
        output = ''.join(f'{checksum(tmp/p)}  {p}\n' for p in [g.WORKER]+['apxinf-unified/'+n for n in native])
        app = ''
        for name, transform in ((g.GW,gateway), (g.WORKER,worker)):
            if checksum(g.W/name) != g.APP_HASH[name]:
                raise ValueError('W changed: '+name)
            source = (g.W/name).read_text()
            (tmp/name).parent.mkdir(exist_ok=True)
            (tmp/name).write_text(source)
            app += g.diff(name,source,transform(source))
        g.apply(tmp,app)
        for name,transform in ((g.GW,gateway),(g.WORKER,worker)):
            text = (tmp/name).read_text()
            compile(text,name,'exec')
            if text != transform((g.W/name).read_text()):
                raise ValueError(name)
        return {'app_v2.patch':app, 'patched.sha256':output}


if __name__ == '__main__':
    for name, data in generate().items():
        (g.HERE/name).write_text(data)
        print(name,checksum(g.HERE/name))
