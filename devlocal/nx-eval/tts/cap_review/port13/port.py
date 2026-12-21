"""Regenerate and verify the C11 delta locally. Never write a source tree."""
from contextlib import contextmanager
import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = ROOT / 'apps/Interrupt'
FB = ROOT / 'tts/fallback'
DELTA = HERE / 'app_c11.patch'
FLAG = 'TTS_ONSET_FALLBACK_V1'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check(directory, manifest):
    for line in (HERE / manifest).read_text().splitlines():
        digest, name = line.split('  ', 1)
        if sha((directory / name).read_bytes()) != digest:
            raise ValueError('fingerprint mismatch: ' + name)


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


check(ROOT, 'inputs.sha256')
g = load(FB / 'generate.py', 'original_generator')
with patch.dict(sys.modules, generate=g):
    v2 = load(FB / 'generate_v2.py', 'v2_generator')


def gateway(source):
    once = g.once
    text = v2.gateway(source)
    text = once(text, '        spec.onset_epoch = epoch\n', '''        if os.getenv("TTS_ONSET_FALLBACK_V1") == "1":
            spec.onset_epoch = epoch
''')
    text = once(text, '                    and sr == 24000 and threshold == 0.010 and abort_ms in',
                '''                    and os.getenv("APXINF_TTS_ZH_ONSET") != "1"
                    and sr == 24000 and threshold == 0.010 and abort_ms in''')
    # A speculative primary may run before adoption while the final ASR is pending.
    # Never grant a retry during this gap. A discarded object cannot send at all.
    text = once(text, '                        spec_clause_meta["_onset_current"] = lambda: (', '''                        spec_clause_meta["_onset_primary_live"] = lambda: self._spec_alive(spec) and not spec.overflow
                        spec_clause_meta["_onset_current"] = lambda: (''')
    text = once(text, '        current = meta.pop("_onset_current", None)\n', '''        current = meta.pop("_onset_current", None)
        primary_live = meta.pop("_onset_primary_live", current)
''')
    text = once(text, '                meta["attempts"] = attempt + 1 + native_attempt\n', '''                if fallback and not (current() if attempt else primary_live()):
                    return
                meta["attempts"] = attempt + 1 + native_attempt
''')
    text = once(text, '                    if offer and current():\n', '''                    if fallback and not (current() if attempt else primary_live()):
                        return
                    if offer and current():
''')
    # A silent first clause can end during the epoch-to-adoption gap. If
    # adopted as a success it would skip clause 0. Reuse C11's pre_error path.
    site = '                        if first_ms is None and not (\n                            spec_robust_mode and spec_clause_meta.get("failed")'
    text = once(text, site, '''                        if (clause_idx == 0 and not spec.live and self.epoch != spec.epoch
                                and first_ms is None and spec_clause_meta.get("failed")
                                and os.getenv("TTS_ONSET_FALLBACK_V1") == "1"):
                            # Final ASR is pending. Never adopt a silent first
                            # clause after the old epoch lost retry permission.
                            raise RuntimeError("first TTS clause expired before adoption")
''' + site)
    # C11's unconfirmed-onset branch breaks before the W23 handshake site.
    start = text.index('                        if trimming and lead_ms >= abort_ms:\n                            if (not offer')
    end = text.index('                    if not trimming and emitted and not tail_aborted:', start)
    handshake = text[start:end]
    text = text[:start] + '                        if trimming and lead_ms >= abort_ms:\n                            break\n' + text[end:]
    handshake = once(handshake, '''                        if trimming and lead_ms >= abort_ms:
                            if (not offer or emitted or native_attempt or rem or not current()
''', '''                        if fallback and not emitted and not (current() if attempt or native_attempt else primary_live()):
                            return
                        if offer and trimming and lead_ms >= abort_ms:
                            if (emitted or pending_onset or out or tail_aborted or native_attempt or rem or not current()
''')
    handshake = once(handshake, '''                            pending_win.clear()
                            buf.clear()
                            lead_ms = 0.0
''', '''                            # Do not charge the first attempt's silence to C11's
                            # 4-of-10 confirmation window, or replay its preroll.
                            pending_win.clear()
                            pending_onset.clear()
                            onset_windows.clear()
                            checked_windows = 0
                            confirmed = False
                            buf.clear()
                            rem.clear()
                            held_sil.clear()
                            tail_sil_ms = lead_ms = 0.0
                            chunk_idx = 0
                            trimming = True
''')
    site = '                        if not emitted and confirm_onset:\n'
    return once(text, site, handshake + site)


def outputs():
    targets = ((g.GW, v2.gateway), (g.WORKER, v2.worker))
    old = {name: (g.W / name).read_text() for name, _ in targets}
    exact = ''.join(g.diff(name, old[name], fn(old[name])) for name, fn in targets)
    if exact != (FB / 'app_v2.patch').read_text():
        raise ValueError('upstream W23 patch is not reproducible')
    sources = {name: (BASE / name).read_text() for name, _ in targets}
    after = {g.GW: gateway(sources[g.GW]), g.WORKER: v2.worker(sources[g.WORKER])}
    for name, text in after.items():
        compile(text, name, 'exec')
    delta = ''.join(g.diff(name, sources[name], text) for name, text in after.items())
    locks = ''.join(f'{sha(text.encode())}  {name}\n' for name, text in after.items())
    return {DELTA: delta, HERE/'patched.sha256': locks}, after


@contextmanager
def staged():
    files, after = outputs()
    for path, text in files.items():
        if path.read_bytes() != text.encode():
            raise ValueError('regeneration mismatch: ' + path.name)
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        app = Path(tmp) / 'Interrupt'
        for folder in ('gateway', 'workers'):
            shutil.copytree(BASE / folder, app / folder, ignore=shutil.ignore_patterns('__pycache__'))
        result = subprocess.run(['patch', '-f', '-F', '0', '-p1', '-i', str(DELTA)],
                                capture_output=True, text=True, check=True, cwd=app, env={**os.environ, 'TMPDIR':tmp})
        if any(term in (result.stdout + result.stderr).lower() for term in ('offset', 'fuzz')):
            raise ValueError(result.stdout + result.stderr)
        check(app, 'patched.sha256')
        for name, text in after.items():
            if (app / name).read_bytes() != text.encode():
                raise ValueError('application mismatch: ' + name)
        yield app
    check(ROOT, 'inputs.sha256')


if __name__ == '__main__':
    if sys.argv[1:] == ['--generate']:
        for path, text in outputs()[0].items():
            path.write_text(text)
    elif sys.argv[1:]:
        raise ValueError('only --generate or no arguments are allowed')
    with staged():
        print(sha(DELTA.read_bytes()), DELTA.name)
        print((HERE / 'patched.sha256').read_text(), end='')
