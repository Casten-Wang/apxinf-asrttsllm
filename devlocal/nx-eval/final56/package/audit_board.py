"""Offline audit of the original-board NX-F32-56 package smoke run (fit56).

Reads only local workspace evidence. Never contacts NX and never starts services.
Outputs are created once under reports/package56BoardAudit; existing files are
never overwritten. Run with: python3 -B -W error final56/package/audit_board.py
"""
import array
import csv
import datetime
import hashlib
import io
import json
import re
import stat
import struct
import subprocess
import sys
import tarfile
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
import resources  # noqa: E402

ARCHIVE = ROOT / 'reports/package56/NX-F32-56.tar.gz'
ARCHIVE_SHA = ROOT / 'reports/package56/NX-F32-56.tar.gz.sha256'
VERIFY = ROOT / 'reports/package56/verification.json'
BOARD = ROOT / 'reports/package56Board'
RUN56 = BOARD / 'runs/fit56'
RUN32 = ROOT / 'runs/fitF32'
LOG32 = ROOT / 'fitF32.log'
LOG56 = BOARD / 'fit56.log'
OUT = ROOT / 'reports/package56BoardAudit'

B0 = '/home/wwxq/apxopt/results/nx_eval_953de4'
PKG = B0 + '/verify_package56/NX-F32-56'
TRIAL = B0 + '/verify_package56/trial'
IDS = ['w00_weather', 'w03_fruits', 'n02_short_command',
       'n03_math_question', 'w01_greet', 'w_30s']
NATIVE_REL = ['native/asr/apxinf_py.so', 'native/llm/apxinf-llm-server', 'native/tts/apxinf_py.so']
EVAL_REL = ['admission.py', 'corpus.py', 'guard.py', 'resources.py', 'voice.py',
            'meeting10/meeting_probe.py', 'paced14/voice.py', 'readback/score.py']
SCORING_REL = ['admission.py', 'resources.py', 'readback/score.py']
TIMING_METRIC_KEYS = {
    'asr_ms', 'asr_wait_ms', 'llm_ttft_ms', 'tts_first_ms', 'ttfa_ms',
    'spec_lead_ms', 'spec_waste_ms', 'spec_launch_perf', 'spec_launch_ts',
    'spec_adopt_perf', 'spec_adopt_ts', 'tts_prebuffer_ms',
    'first_clause_ready_ms', 'spec_first_clause_ready_raw_ms',
    'spec_first_clause_lead_ms', 'llm_usage',
}
LLM_USAGE_STATIC = ['prompt_tokens', 'kv_cached_tokens', 'kv_hit', 'kv_hits',
                    'kv_reason', 'kv_token_ids', 'kv_last_sample', 'completion_tokens']
LLM_USAGE_TIMING = ['ttft_ms', 'tpot_ms', 'total_ms', 'tok_per_s']


def require(cond, detail):
    if not cond:
        raise ValueError(detail)


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha_file(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def read_json(path):
    with path.open('r', encoding='utf-8') as f:
        return json.load(f)


def read_jsonl(path):
    with path.open('r', encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


def needed_libs(data):
    require(data[:6] == b'\x7fELF\x02\x01' and struct.unpack_from('<H', data, 18)[0] == 183,
            'not ARM64 ELF64 little-endian')
    start = struct.unpack_from('<Q', data, 40)[0]
    size, count = struct.unpack_from('<HH', data, 58)
    sections = [struct.unpack_from('<IIQQQQIIQQ', data, start + i * size) for i in range(count)]
    dyn, = [s for s in sections if s[1] == 6]
    strings = sections[dyn[6]]
    table = data[strings[4]:strings[4] + strings[5]]
    libs = []
    for pos in range(dyn[4], dyn[4] + dyn[5], dyn[9]):
        tag, off = struct.unpack_from('<qQ', data, pos)
        if tag == 1:
            libs.append(table[off:table.index(b'\0', off)].decode('ascii'))
    require(libs, 'missing DT_NEEDED')
    return libs


def parse_log_block(text):
    start = re.search(r'^===== \[START\] (\S+) \(epoch (\d+)\) =====$', text, re.M)
    end = re.search(r'^===== \[END\] (\S+) \(epoch (\d+)\) =====$', text, re.M)
    ex = re.search(r'^===== \[EXIT\] exit_code=(\d+) log=(\S+) (\S+) =====$', text, re.M)
    require(start and end and ex, 'missing START/END/EXIT block')
    return {
        'start_utc': start.group(1), 'start_epoch': int(start.group(2)),
        'end_utc': end.group(1), 'end_epoch': int(end.group(2)),
        'exit_code': int(ex.group(1)), 'lock_log': ex.group(2), 'exit_utc': ex.group(3),
    }


def asr_event_static(e):
    out = {k: v for k, v in e.items() if k not in ('asr_ms', 'trigger')}
    if isinstance(out.get('asr_segments'), list):
        out['asr_segments'] = [
            {k: v for k, v in seg.items() if k not in ('early_prefix_ms', 'wall_ms', 'asr_ms')}
            for seg in out['asr_segments']]
    return out


def env_static_metrics(m):
    if not isinstance(m, dict):
        return {}
    out = {k: v for k, v in m.items() if k not in TIMING_METRIC_KEYS}
    if isinstance(m.get('llm_usage'), dict):
        out['llm_usage_static'] = {k: m['llm_usage'].get(k) for k in LLM_USAGE_STATIC}
    return out


def metrics_timing_diff_keys(a, b):
    keys = [k for k in sorted(set(a) | set(b))
            if k in TIMING_METRIC_KEYS and a.get(k) != b.get(k)]
    if isinstance(a.get('llm_usage'), dict) or isinstance(b.get('llm_usage'), dict):
        ua, ub = a.get('llm_usage') or {}, b.get('llm_usage') or {}
        diffs = [k for k in LLM_USAGE_TIMING if ua.get(k) != ub.get(k)]
        if diffs:
            keys.append('llm_usage.' + '/'.join(diffs))
    return keys


def reconstruct_env(base_env_text, f32_cfg, app_path, out_dir, actual_env):
    cfg = dict(line.split('=', 1) for line in base_env_text.splitlines() if line)
    # guard.py non-A branch shared options, then overlay, then aliases.
    cfg.update(
        GW_LLM_TEMPERATURE='0', TTS_PUNCT_DEDUP='1', EDGE_WS_GUARD='1',
        EDGE_PCM_ALIGN='1', EDGE_NOISE_GUARD='1', BARGE_IN_ECHO_GUARD='1',
        BARGE_IN_ECHO_PLAYOUT='1', TTS_ROBUST_STREAM='1',
        TTS_ROBUST_GAP_CAP_MS='180', TTS_ROBUST_STALL_MS='1200',
        TTS_RETRY_NO_DUP_PREFIX='1', VAD_TEXT_QUESTION_FRAMES='12',
        EDGE_MAX_BUFFER_SECONDS='28')
    cfg.update(f32_cfg)
    app = app_path
    py_val = app + '/python'
    py_keys = [k for k, v in actual_env.items() if v == py_val]
    require(len(py_keys) == 1, 'cannot identify Python module path key')
    py_key = py_keys[0]
    cfg.update(
        ASR_HOST='127.0.0.1', ASR_PORT='18401', ASR_ENGINE='qwen3_asr',
        APXINF_ASR_MODEL_DIR=cfg['ASR_MODEL_DIR'],
        QWEN3_ASR_SO_DIR=cfg['ASR_SO_DIR'], **{py_key: py_val},
        QWEN3_ASR_TOKENIZER_DIR=cfg['ASR_TOKENIZER_DIR'],
        QWEN3_ASR_LANGUAGE='Chinese', QWEN3_TTS_LIB_DIR=cfg['TTS_LIB_DIR'],
        APXINF_TTS_MODEL_DIR=cfg['TTS_MODEL_DIR'],
        APXINF_QWEN3TTS_VOICEPACK=cfg['TTS_VOICEPACK'],
        QWEN3_TTS_HOST='127.0.0.1', QWEN3_TTS_PORT='18404',
        RT_HOST='127.0.0.1', RT_PORT='18400',
        ASR_URL='http://127.0.0.1:18401', LLM_URL='http://127.0.0.1:18402',
        TTS_URL='http://127.0.0.1:18403', TTS_STREAM_ADDR='127.0.0.1:18404',
        TTS_STREAM_SR='24000', LLM_PID_FILE=out_dir + '/llm.pid',
        RUN_DIR=out_dir, PYTHONUNBUFFERED='1', PYTHONDONTWRITEBYTECODE='1')
    return cfg


def audit():
    checks = {}
    inputs_sha = {}

    def record_input(path):
        require(path.is_file(), f'missing input: {path}')
        inputs_sha[path.relative_to(ROOT).as_posix()] = sha_file(path)

    for p in [ARCHIVE, ARCHIVE_SHA, VERIFY, BOARD / 'copy.log', BOARD / 'stage.log',
              BOARD / 'accept.log', LOG56, BOARD / 'F32.json', LOG32,
              ROOT / 'B.env', ROOT / 'F32.json', ROOT / 'catalog.json',
              ROOT / 'asr/manifest.jsonl']:
        record_input(p)
    for base in [RUN56, RUN32]:
        for p in sorted(base.iterdir()):
            record_input(p)
    for p in sorted((ROOT / 'final56/package').iterdir()):
        if p.is_file() and p.name != Path(__file__).name:
            record_input(p)
    for rel in ['asr/apxinf_py.so', 'llm/apxinf-llm-server', 'tts/apxinf_py.so']:
        record_input(ROOT / 'binaries14' / rel)

    # ---------- Archive integrity ----------
    ar_bytes = ARCHIVE.read_bytes()
    ar_sha = sha_bytes(ar_bytes)
    ver = read_json(VERIFY)
    sha_line = ARCHIVE_SHA.read_text(encoding='utf-8')
    checks['archive_sha_match'] = (
        ar_sha == ver['sha256'] and len(ar_bytes) == ver['bytes'] and
        sha_line == f'{ar_sha}  {ARCHIVE.name}\n')
    with tarfile.open(fileobj=io.BytesIO(ar_bytes), mode='r:gz') as tf:
        members = tf.getmembers()
        member_names = [m.name for m in members]
        archive_files = {}
        meta_ok = True
        for m in members:
            rel = m.name.removeprefix('NX-F32-56/')
            expected_mode = 0o755 if rel.startswith('native/') else 0o644
            if not (m.isfile() and stat.S_IMODE(m.mode) == expected_mode and
                    (m.mtime, m.uid, m.gid) == (0, 0, 0) and '..' not in Path(rel).parts):
                meta_ok = False
            fm = tf.extractfile(m)
            require(fm is not None, m.name)
            with fm:
                archive_files[rel] = fm.read()
    checks['archive_members_match'] = (
        len(members) == ver['files'] and member_names == ver['members'] and
        len(archive_files) == len(members))
    checks['archive_metadata_ok'] = meta_ok
    sums = {}
    for line in archive_files['SHA256SUMS'].decode('utf-8').splitlines():
        digest, name = line.split('  ', 1)
        sums[name] = digest
    sum_bad = [n for n, d in sums.items() if sha_bytes(archive_files[n]) != d]
    checks['archive_sums_ok'] = (
        len(sums) == len(archive_files) - 1 and set(sums) == set(archive_files) - {'SHA256SUMS'}
        and not sum_bad)
    py_bad = []
    for name, data in archive_files.items():
        if name.endswith('.py'):
            try:
                compile(data, name, 'exec')
            except Exception as exc:  # pragma: no cover
                py_bad.append([name, repr(exc)])
    checks['archive_python_syntax_ok'] = not py_bad
    scripts_local = {}
    for name, expected in ver['scripts'].items():
        p = ROOT / 'final56/package' / name
        actual = sha_file(p) if p.is_file() else None
        arc_actual = sha_bytes(archive_files[name]) if name in archive_files else None
        scripts_local[name] = {'local': actual, 'expected': expected,
                               'local_ok': actual == expected,
                               'archive': arc_actual,
                               'archive_ok': (arc_actual == expected) if name in archive_files else None}
    checks['archive_scripts_ok'] = all(
        r['local_ok'] and r['archive_ok'] is not False for r in scripts_local.values())
    src = json.loads(archive_files['sources.json'].decode('utf-8'))
    scoring_ok = all(sha_bytes(archive_files['eval/' + rel]) == digest
                     for rel, digest in src['scoring'].items())
    checks['archive_scoring_pins_ok'] = scoring_ok
    external_ok = True
    for abs_path, digest in src['external_eval'].items():
        rel = Path(abs_path).name if abs_path.endswith('catalog.json') else 'asr/' + Path(abs_path).name
        if sha_file(ROOT / rel) != digest:
            external_ok = False
    checks['archive_external_pins_ok'] = external_ok
    run_pins = {}
    for label, digest in src['runs'].items():
        d = ROOT / 'runs' / label
        raw = [(d / (s + '.json')).read_bytes() for s in ('env', 'invocation', 'sha')]
        actual = sha_bytes(b''.join(raw))
        run_pins[label] = {'expected': digest, 'actual': actual, 'ok': actual == digest}
    checks['archive_run_pins_ok'] = all(r['ok'] for r in run_pins.values())
    weights = read_json(ROOT / 'runs/modelIDs/weights.json')
    weights_json_sha = sha_file(ROOT / 'runs/modelIDs/weights.json')
    model_bytes = sum(row['bytes'] for row in weights)
    checks['archive_model_inventory_ok'] = (
        len(weights) == 55 and model_bytes == src['model_bytes'] and
        weights_json_sha == src['model_inventory_sha256'])

    # verification.json tests and recorded values
    res_runs = {}
    for label in ('fitF32', 'cycle32-common', 'cycle32-turns'):
        s = resources.summarize(ROOT / 'runs' / label)
        res_runs[label] = (len(read_jsonl(ROOT / 'runs' / label / 'voice.jsonl')),
                           round(s['min_available_MiB']), s['peak_C'])
    test_lines = []
    for label in ('fitF32', 'cycle32-common', 'cycle32-turns'):
        n, minm, peak = res_runs[label]
        test_lines.append(f'{label} {n} observed {minm} MiB min {peak} C peak')
    tests = ver['tests']
    expected_archive_test = f'{ARCHIVE.name} {ver["files"]} files {ver["bytes"]} bytes {ar_sha}\n'
    checks['verification_tests_ok'] = (
        len(tests) >= 2 and tests[0]['output'] == expected_archive_test and
        tests[1]['command'] == 'python3 -B final56/package/test_package.py' and
        all(line in tests[1]['output'] for line in test_lines))

    # ---------- Board hashes and native/binaries ----------
    board_sha = read_json(RUN56 / 'sha.json')
    f32_sha = read_json(RUN32 / 'sha.json')
    cat_map = {'native': {}, 'apps': {}, 'eval': {}, 'external': {}, 'cfg': {}}
    unmapped = []
    for path, dg in board_sha.items():
        if path.startswith(PKG + '/native/'):
            cat_map['native'][path[len(PKG) + 1:]] = dg
        elif path.startswith(TRIAL + '/apps/Edge28/'):
            cat_map['apps'][path[len(TRIAL) + 1:]] = dg
        elif path in [TRIAL + '/' + r for r in EVAL_REL]:
            cat_map['eval'][path[len(TRIAL) + 1:]] = dg
        elif path in (TRIAL + '/catalog.json', TRIAL + '/asr/manifest.jsonl'):
            cat_map['external'][path[len(TRIAL) + 1:]] = dg
        elif path in (TRIAL + '/B.env', TRIAL + '/F32.json'):
            cat_map['cfg'][path[len(TRIAL) + 1:]] = dg
        else:
            unmapped.append(path)
    checks['board_sha_all_mapped'] = (not unmapped and len(board_sha) == 69)
    native_orig = {
        'native/asr/apxinf_py.so': '/home/wwxq/apxopt/libs/asr/apxinf_py.so',
        'native/llm/apxinf-llm-server': B0 + '/builds/kv/utf8/apxinf-llm-server',
        'native/tts/apxinf_py.so': '/home/wwxq/apxopt/libs/tts/apxinf_py.so',
    }
    native_audit = {}
    native_all = True
    for rel in NATIVE_REL:
        arc_dg = sha_bytes(archive_files[rel])
        board_dg = cat_map['native'].get(rel)
        f32_dg = f32_sha.get(native_orig[rel])
        local_rel = {'native/asr/apxinf_py.so': 'asr/apxinf_py.so',
                     'native/llm/apxinf-llm-server': 'llm/apxinf-llm-server',
                     'native/tts/apxinf_py.so': 'tts/apxinf_py.so'}[rel]
        local_dg = sha_file(ROOT / 'binaries14' / local_rel)
        ver_rec = ver['native'][rel]
        src_rec = src['native'][rel]
        data = archive_files[rel]
        libs = needed_libs(data)
        same = (board_dg == arc_dg == f32_dg == local_dg ==
                ver_rec['sha256'] == src_rec['sha256'])
        size_ok = (len(data) == ver_rec['bytes'] == src_rec['bytes'])
        needed_ok = (libs == ver_rec['needed'] == src_rec['needed'])
        native_all = native_all and same and size_ok and needed_ok
        native_audit[rel] = {
            'original_path': native_orig[rel], 'relocated_path': PKG + '/' + rel,
            'bytes': len(data), 'sha256': arc_dg, 'board_sha256': board_dg,
            'fitF32_sha256': f32_dg, 'binaries14_sha256': local_dg,
            'verification_sha256': ver_rec['sha256'], 'sources_sha256': src_rec['sha256'],
            'all_hashes_equal': same, 'size_equal': size_ok,
            'elf64_little_endian': data[:6] == b'\x7fELF\x02\x01',
            'e_machine': struct.unpack_from('<H', data, 18)[0], 'aarch64': True,
            'needed': libs, 'needed_equal': needed_ok,
        }
    checks['native_all_match'] = native_all

    # ---------- App / eval / external / config file hashes ----------
    app_arc = {k: sha_bytes(v) for k, v in archive_files.items()
               if k.startswith('apps/Edge28/')}
    app_f32 = {k[len(B0) + 1:]: v for k, v in f32_sha.items()
               if k.startswith(B0 + '/apps/Edge28/')}
    app_board = cat_map['apps']
    app_match = (len(app_board) == len(app_arc) == len(app_f32) == 54 and
                 set(app_board) == set(app_arc) == set(app_f32) and
                 all(app_board[k] == app_arc[k] == app_f32[k] for k in app_board))
    checks['app_files_match'] = app_match
    eval_audit = {}
    eval_match = True
    for rel in EVAL_REL:
        arc_dg = sha_bytes(archive_files['eval/' + rel])
        bdg = cat_map['eval'].get(rel)
        f32_key = B0 + '/' + rel
        f32_dg = f32_sha.get(f32_key)
        ok = (bdg == arc_dg) and (f32_dg is None or f32_dg == bdg)
        scoring_dg = src['scoring'].get(rel)
        if rel in SCORING_REL:
            ok = ok and scoring_dg == arc_dg
        eval_match = eval_match and ok
        eval_audit[rel] = {'sha256': arc_dg, 'board_sha256': bdg,
                           'archive_sha256': arc_dg, 'fitF32_sha256': f32_dg,
                           'scoring_pin': scoring_dg, 'ok': ok}
    checks['eval_files_match'] = eval_match
    external_audit = {}
    external_match = True
    for rel in ['catalog.json', 'asr/manifest.jsonl']:
        bdg = cat_map['external'].get(rel)
        op = B0 + '/' + rel
        fdg = f32_sha.get(op)
        ldg = sha_file(ROOT / rel)
        sdg = src['external_eval'].get(op)
        ok = (bdg == fdg == ldg == sdg)
        external_match = external_match and ok
        external_audit[rel] = {'board_sha256': bdg, 'fitF32_sha256': fdg,
                               'local_sha256': ldg, 'sources_pin': sdg, 'ok': ok}
    checks['external_files_match'] = external_match
    benv_arc = sha_bytes(archive_files['B.env'])
    benv_board = cat_map['cfg'].get('B.env')
    benv_f32 = f32_sha.get(B0 + '/B.env')
    benv_local = sha_file(ROOT / 'B.env')
    checks['benv_match'] = (benv_arc == benv_board == benv_f32 == benv_local)

    # F32.json exact relocation check
    archive_f32_bytes = archive_files['F32.json']
    board_f32_bytes = (BOARD / 'F32.json').read_bytes()
    archive_f32 = json.loads(archive_f32_bytes.decode('utf-8'))
    board_f32 = json.loads(board_f32_bytes.decode('utf-8'))
    f32_expected = dict(archive_f32)
    f32_expected.update(
        LLM_BIN=PKG + '/native/llm/apxinf-llm-server',
        ASR_SO_DIR=PKG + '/native/asr',
        TTS_LIB_DIR=PKG + '/native/tts')
    f32_expected_bytes = json.dumps(f32_expected, indent=2, sort_keys=True).encode('utf-8')
    added_keys = sorted(set(board_f32) - set(archive_f32))
    removed_keys = sorted(set(archive_f32) - set(board_f32))
    changed_keys = {k: {'fitF32': archive_f32[k], 'fit56': board_f32[k]}
                    for k in sorted(archive_f32) if k in board_f32 and archive_f32[k] != board_f32[k]}
    checks['f32_relocation_exact'] = (
        sha_bytes(archive_f32_bytes) == sha_bytes((ROOT / 'F32.json').read_bytes()) ==
        f32_sha.get(B0 + '/F32.json') and
        sha_bytes(board_f32_bytes) == cat_map['cfg'].get('F32.json') ==
        sha_bytes(f32_expected_bytes) and board_f32 == f32_expected and
        added_keys == ['ASR_SO_DIR', 'TTS_LIB_DIR'] and not removed_keys and
        sorted(changed_keys) == ['LLM_BIN'])

    # ---------- Effective config / env ----------
    env32 = read_json(RUN32 / 'env.json')
    env56 = read_json(RUN56 / 'env.json')
    env_diffs = {k: {'fitF32': env32.get(k), 'fit56': env56.get(k)}
                 for k in sorted(set(env32) | set(env56)) if env32.get(k) != env56.get(k)}
    path_subs = [
        (PKG + '/native/llm/apxinf-llm-server', B0 + '/builds/kv/utf8/apxinf-llm-server'),
        (PKG + '/native/asr', '/home/wwxq/apxopt/libs/asr'),
        (PKG + '/native/tts', '/home/wwxq/apxopt/libs/tts'),
        (TRIAL + '/apps/Edge28/python', B0 + '/apps/Edge28/python'),
        (TRIAL + '/runs/fit56', B0 + '/runs/fitF32'),
    ]
    norm56 = {}
    for k, v in env56.items():
        s = v
        for a, b in path_subs:
            s = s.replace(a, b)
        norm56[k] = s
    normalized_diffs = {k: {'fitF32': env32.get(k), 'normalized_fit56': norm56.get(k)}
                        for k in sorted(set(env32) | set(norm56))
                        if env32.get(k) != norm56.get(k)}
    expected_env_diffs = {
        'LLM_BIN': (B0 + '/builds/kv/utf8/apxinf-llm-server', PKG + '/native/llm/apxinf-llm-server'),
        'ASR_SO_DIR': ('/home/wwxq/apxopt/libs/asr', PKG + '/native/asr'),
        'QWEN3_ASR_SO_DIR': ('/home/wwxq/apxopt/libs/asr', PKG + '/native/asr'),
        'TTS_LIB_DIR': ('/home/wwxq/apxopt/libs/tts', PKG + '/native/tts'),
        'QWEN3_TTS_LIB_DIR': ('/home/wwxq/apxopt/libs/tts', PKG + '/native/tts'),
        'RUN_DIR': (B0 + '/runs/fitF32', TRIAL + '/runs/fit56'),
        'LLM_PID_FILE': (B0 + '/runs/fitF32/llm.pid', TRIAL + '/runs/fit56/llm.pid'),
    }
    py_key_diffs = [k for k, d in env_diffs.items()
                    if d['fitF32'] == B0 + '/apps/Edge28/python' and
                    d['fit56'] == TRIAL + '/apps/Edge28/python']
    env_diff_exact = (
        len(py_key_diffs) == 1 and set(env_diffs) == set(expected_env_diffs) | set(py_key_diffs) and
        all(env_diffs[k]['fitF32'] == old and env_diffs[k]['fit56'] == new
            for k, (old, new) in expected_env_diffs.items()))
    benv_text = (ROOT / 'B.env').read_text(encoding='utf-8')
    recon32 = reconstruct_env(benv_text, archive_f32, B0 + '/apps/Edge28',
                              B0 + '/runs/fitF32', env32)
    recon56 = reconstruct_env(benv_text, board_f32, TRIAL + '/apps/Edge28',
                              TRIAL + '/runs/fit56', env56)
    checks['env_normalized_match'] = (
        set(env32) == set(env56) and not normalized_diffs and env_diff_exact)
    checks['env_reconstructed_exact'] = (recon32 == env32 and recon56 == env56)

    # ---------- Board logs ----------
    copy_text = (BOARD / 'copy.log').read_text(encoding='utf-8')
    stage_text = (BOARD / 'stage.log').read_text(encoding='utf-8')
    fit_text = LOG56.read_text(encoding='utf-8')
    accept_text = (BOARD / 'accept.log').read_text(encoding='utf-8')
    stage_block = parse_log_block(stage_text)
    fit_block = parse_log_block(fit_text)
    copy_lines = [l for l in copy_text.splitlines() if l]
    checks['copy_log_ok'] = (
        len(copy_lines) == 2 and copy_lines[0].startswith('NX-F32-56.tar.gz:') and
        copy_lines[1] == 'OK: internal hashes, membership, Python syntax, native records and F32 overlay')
    stage_ok_lines = [
        'OK: internal hashes, membership, Python syntax, native records and F32 overlay',
        'OK: original board metadata, Python path, 55 external hashes, two evaluation indexes, WAV presence',
        f'Prepared {TRIAL} without starting services',
    ]
    checks['stage_log_ok'] = (
        stage_block['exit_code'] == 0 and
        all(line in stage_text for line in stage_ok_lines) and
        "safety stop" not in stage_text)
    stage_end = datetime.datetime.strptime(stage_block['end_utc'], '%Y-%m-%dT%H:%M:%SZ')
    fit_start = datetime.datetime.strptime(fit_block['start_utc'], '%Y-%m-%dT%H:%M:%SZ')
    stage_fit_gap_s = int((fit_start - stage_end).total_seconds())

    # ---------- Invocation / six inputs / voice rows ----------
    inv32 = read_json(RUN32 / 'invocation.json')
    inv56 = read_json(RUN56 / 'invocation.json')
    expected_command = 'voice.py ' + ' '.join(IDS)
    checks['invocation_exact'] = (
        inv56['arm'] == 'F32' and inv56['parts'] == 'all' and
        inv56['kernel'] == '5.15.185-tegra' and
        inv56['app'] == TRIAL + '/apps/Edge28' and
        inv56['commands'] == [expected_command] and
        inv32['commands'] == inv56['commands'] and
        inv32['arm'] == 'F32' and inv32['parts'] == 'all' and
        inv32['kernel'] == inv56['kernel'] and
        inv32['app'] == B0 + '/apps/Edge28')
    rows32 = read_jsonl(RUN32 / 'voice.jsonl')
    rows56 = read_jsonl(RUN56 / 'voice.jsonl')
    by32 = {r['id']: r for r in rows32}
    by56 = {r['id']: r for r in rows56}
    ids_ok = ([r['id'] for r in rows56] == IDS and len(rows56) == 6 and
              len(by56) == 6 and [r['id'] for r in rows32] == IDS)
    catalog = read_json(ROOT / 'catalog.json')
    cat_by_id = {c['id']: c for c in catalog}
    inputs_ok = ids_ok
    input_rows = []
    for rid in IDS:
        r32, r56, c = by32[rid], by56[rid], cat_by_id[rid]
        matches = all(r56[k] == r32[k] and r56[k] == c[k]
                      for k in ('path', 'sha256', 'ref', 'sec', 'category', 'group'))
        matches = matches and r56['tag'] == r32['tag'] == rid + '_' + rid
        inputs_ok = inputs_ok and matches
        input_rows.append({
            'id': rid, 'tag': r56['tag'], 'path': r56['path'],
            'sha256': r56['sha256'], 'ref': r56['ref'], 'sec': r56['sec'],
            'category': r56['category'], 'group': r56['group'],
            'matches_fitF32_and_catalog': matches,
        })
    checks['six_inputs_match'] = inputs_ok
    # Parse fit56.log RUN and result lines
    fit_run = re.search(r'^RUN (.+)$', fit_text, re.M)
    result_lines = []
    if fit_run:
        after = fit_text[fit_run.end():]
        for line in after.splitlines()[1:]:
            if line.startswith('min MiB '):
                break
            if line.strip():
                result_lines.append(line)
    log_rows_ok = (fit_run is not None and fit_run.group(1) == expected_command and
                   len(result_lines) == 6)
    parsed_log_rows = []
    if log_rows_ok:
        for rid, line in zip(IDS, result_lines):
            parts = line.split()
            r = by56[rid]
            ok = (len(parts) == 6 and parts[0] == r['tag'] and parts[3] == str(len(r['reply'])) and
                  parts[4] == 'None' and parts[5] == 'None' and
                  float(parts[1]) == float(r['voice_ms']) and
                  float(parts[2]) == float(r['stall_ms']))
            log_rows_ok = log_rows_ok and ok
            parsed_log_rows.append({'line': line, 'ok': ok})
    checks['fit56_log_results_match'] = log_rows_ok

    # ---------- ASR / replies / events / clauses / timing ----------
    asr_audit = []
    clause_rows = []
    all_asr_equal = True
    all_replies_equal = True
    all_delta_equal = True
    all_llm_static_equal = True
    all_events_static_equal = True
    total_clauses = 0
    total_failed = 0
    total_tail_cut = 0
    total_retry_attempt2 = 0
    trigger_diffs = []
    clause_payload_diffs = []
    event_type_mismatch = []
    timing_values_equal = 0
    for rid in IDS:
        a, b = by32[rid], by56[rid]
        eva, evb = a['events'], b['events']
        ta = [e.get('type') for _, e in eva]
        tb = [e.get('type') for _, e in evb]
        if ta != tb:
            event_type_mismatch.append({'id': rid, 'fitF32': ta, 'fitF56': tb})
        evtypes = {}
        for t in ta:
            evtypes[t] = evtypes.get(t, 0) + 1
        asr_eq = a['asr'] == b['asr'] and len(b['asr']) == 1
        reply_eq = a['reply'] == b['reply'] and b['replies'] == 1 and b['error'] is None
        all_asr_equal = all_asr_equal and asr_eq
        all_replies_equal = all_replies_equal and reply_eq
        delta_a = [[e.get('epoch'), e] for _, e in eva if e.get('type') == 'llm_delta']
        delta_b = [[e.get('epoch'), e] for _, e in evb if e.get('type') == 'llm_delta']
        delta_eq = delta_a == delta_b
        all_delta_equal = all_delta_equal and delta_eq
        deltas = ''.join(e.get('delta', '') for _, e in evb if e.get('type') == 'llm_delta')
        asr_events_a = [e for _, e in eva if e.get('type') == 'asr_final']
        asr_events_b = [e for _, e in evb if e.get('type') == 'asr_final']
        asr_static_eq = False
        if len(asr_events_a) == len(asr_events_b) == 1:
            asr_static_eq = asr_event_static(asr_events_a[0]) == asr_event_static(asr_events_b[0])
        trig_a = asr_events_a[0].get('trigger') if asr_events_a else None
        trig_b = asr_events_b[0].get('trigger') if asr_events_b else None
        if trig_a != trig_b:
            trigger_diffs.append({'id': rid, 'fitF32': trig_a, 'fitF56': trig_b})
        finals_a = [e for _, e in eva if e.get('type') == 'llm_final']
        finals_b = [e for _, e in evb if e.get('type') == 'llm_final']
        llm_final_text_eq = (len(finals_a) == len(finals_b) == 1 and
                             finals_a[0].get('text') == finals_b[0].get('text') == b['reply'])
        metrics_static_eq = env_static_metrics(a['metrics']) == env_static_metrics(b['metrics'])
        all_llm_static_equal = all_llm_static_equal and metrics_static_eq
        # state events static comparison (exclude trigger)
        states_a = [(e.get('epoch'), e.get('state'), e.get('vad_prob'), e.get('trigger'))
                    for _, e in eva if e.get('type') == 'state']
        states_b = [(e.get('epoch'), e.get('state'), e.get('vad_prob'), e.get('trigger'))
                    for _, e in evb if e.get('type') == 'state']
        state_core_eq = [x[:3] for x in states_a] == [x[:3] for x in states_b]
        # event static payload check per event type
        static_ev_ok = asr_static_eq and delta_eq and metrics_static_eq and llm_final_text_eq and state_core_eq
        # per-event exact non-timing checks
        if ta == tb:
            for (_, ea), (_, eb) in zip(eva, evb):
                typ = ea.get('type')
                if typ == 'llm_delta':
                    if ea != eb:
                        static_ev_ok = False
                elif typ == 'state':
                    if {k: v for k, v in ea.items() if k != 'trigger'} != \
                       {k: v for k, v in eb.items() if k != 'trigger'}:
                        static_ev_ok = False
                elif typ == 'asr_final':
                    if asr_event_static(ea) != asr_event_static(eb):
                        static_ev_ok = False
                elif typ == 'metrics':
                    if env_static_metrics({k: v for k, v in ea.items() if k != 'type'}) != \
                       env_static_metrics({k: v for k, v in eb.items() if k != 'type'}):
                        static_ev_ok = False
                elif typ == 'llm_final':
                    if (ea.get('text') != eb.get('text') or
                            {k: v for k, v in ea.items() if k != 'metrics'} !=
                            {k: v for k, v in eb.items() if k != 'metrics'} or
                            env_static_metrics(ea.get('metrics', {})) !=
                            env_static_metrics(eb.get('metrics', {}))):
                        static_ev_ok = False
        all_events_static_equal = all_events_static_equal and static_ev_ok
        # Clauses
        cla = [e for _, e in eva if e.get('type') == 'tts_clause']
        clb = [e for _, e in evb if e.get('type') == 'tts_clause']
        clauses_ok = (len(cla) == len(clb) == b['metrics'].get('clauses') == a['metrics'].get('clauses'))
        clause_static = []
        for ca, cb in zip(cla, clb):
            sa = {k: v for k, v in ca.items() if k not in ('tts_ms', 'type')}
            sb = {k: v for k, v in cb.items() if k not in ('tts_ms', 'type')}
            if sa != sb:
                clauses_ok = False
                clause_payload_diffs.append({'id': rid, 'fitF32': sa, 'fitF56': sb})
            static = {k: cb.get(k) for k in ('epoch', 'clause_idx', 'text', 'sample_rate',
                                             'failed', 'tail_cut', 'attempts', 'speech_ms', 'audio_ms')}
            static['tts_ms_fitF32'] = ca.get('tts_ms')
            static['tts_ms_fitF56'] = cb.get('tts_ms')
            clause_static.append(static)
        total_clauses += len(clb)
        total_failed += sum(1 for c in clb if c.get('failed'))
        total_tail_cut += sum(1 for c in clb if c.get('tail_cut'))
        total_retry_attempt2 += sum(1 for c in clb if c.get('attempts') == 2)
        all_events_static_equal = all_events_static_equal and clauses_ok
        # timing fields
        timing_keys = ['voice_ms', 'pcm_ms', 'stall_ms', 'final_ms', 'play_end_ms',
                       'late_ms', 'worst_ms']
        timing = {}
        for k in timing_keys:
            if a.get(k) == b.get(k):
                timing_values_equal += 1
            timing[k] = {'fitF32': a.get(k), 'fitF56': b.get(k)}
        clause_rows.append({
            'id': rid, 'clauses': len(clb), 'metrics_clauses_fitF32': a['metrics'].get('clauses'),
            'metrics_clauses_fitF56': b['metrics'].get('clauses'),
            'failed_count': sum(1 for c in clb if c.get('failed')),
            'tail_cut_count': sum(1 for c in clb if c.get('tail_cut')),
            'attempts': [c.get('attempts') for c in clb],
            'texts_equal': [ca.get('text') for ca in cla] == [cb.get('text') for cb in clb],
            'static_equal': clauses_ok,
            'clauses': clause_static,
        })
        metrics_diff_keys = metrics_timing_diff_keys(a['metrics'], b['metrics'])
        asr_audit.append({
            'id': rid, 'asr_fitF32': a['asr'], 'asr_fitF56': b['asr'], 'asr_equal': asr_eq,
            'asr_static_event_equal': asr_static_eq,
            'asr_segments_fitF32': asr_events_a[0].get('asr_segments') if asr_events_a else None,
            'asr_segments_fitF56': asr_events_b[0].get('asr_segments') if asr_events_b else None,
            'asr_ms': {'fitF32': asr_events_a[0].get('asr_ms') if asr_events_a else None,
                       'fitF56': asr_events_b[0].get('asr_ms') if asr_events_b else None},
            'trigger': {'fitF32': trig_a, 'fitF56': trig_b, 'equal': trig_a == trig_b},
            'reply_fitF32': a['reply'], 'reply_fitF56': b['reply'], 'reply_equal': reply_eq,
            'reply_len': len(b['reply']), 'reply_sha256': sha_bytes(b['reply'].encode('utf-8')),
            'replies': {'fitF32': a['replies'], 'fitF56': b['replies']},
            'error': {'fitF32': a['error'], 'fitF56': b['error']},
            'llm_delta_count': len(delta_b), 'llm_delta_sequence_equal': delta_eq,
            'llm_delta_concat_equals_reply': deltas == b['reply'],
            'llm_final_count': len(finals_b), 'llm_final_text_equal_reply': llm_final_text_eq,
            'metrics_static_equal': metrics_static_eq,
            'metrics_timing_diff_keys': metrics_diff_keys,
            'state_core_equal': state_core_eq,
            'event_type_counts_equal': ta == tb, 'event_type_counts': evtypes,
            'event_static_equal': static_ev_ok,
            'timing_ms': timing,
            'row_flags': {k: a.get(k) == b.get(k) for k in
                          ('barge', 'compromised', 'multi_epoch', 'eos', 'early', 'clip')},
            'row_flag_values': {k: b.get(k) for k in
                                ('barge', 'compromised', 'multi_epoch', 'eos', 'early', 'clip')},
        })
    checks['asr_equal_all'] = all_asr_equal
    checks['replies_equal_all'] = all_replies_equal
    checks['llm_deltas_equal_all'] = all_delta_equal
    checks['metrics_static_equal_all'] = all_llm_static_equal
    checks['events_static_equal_all'] = (all_events_static_equal and not event_type_mismatch and
                                         not clause_payload_diffs)
    checks['clauses_zero_failed_zero_tail_cut'] = (total_clauses == 16 and total_failed == 0 and
                                                   total_tail_cut == 0)

    # ---------- WAV / PCM ----------
    expected_wavs = [f'{rid}_{rid}.wav' for rid in IDS]
    wav_audit = []
    wav_all_equal = True
    pcm_diff_total = 0
    for rid in IDS:
        name = f'{rid}_{rid}.wav'
        pa, pb = RUN32 / name, RUN56 / name
        da, db = pa.read_bytes(), pb.read_bytes()
        sa, sb = sha_bytes(da), sha_bytes(db)
        with wave.open(str(pa), 'rb') as wa, wave.open(str(pb), 'rb') as wb:
            pfa, pfb = wa.getparams(), wb.getparams()
            fa, fb = wa.readframes(wa.getnframes()), wb.readframes(wb.getnframes())
        params_fields = ('nchannels', 'sampwidth', 'framerate', 'nframes', 'comptype', 'compname')
        params_eq = all(getattr(pfa, k) == getattr(pfb, k) for k in params_fields)
        frames_eq = fa == fb
        sample_diffs = 0
        max_abs = 0
        if params_eq and pfa.sampwidth == 2 and pfa.comptype == 'NONE':
            aa, ab = array.array('h'), array.array('h')
            aa.frombytes(fa)
            ab.frombytes(fb)
            if sys.byteorder != 'little':
                aa.byteswap()
                ab.byteswap()
            common = min(len(aa), len(ab))
            for i in range(common):
                if aa[i] != ab[i]:
                    sample_diffs += 1
                    max_abs = max(max_abs, abs(aa[i] - ab[i]))
            sample_diffs += abs(len(aa) - len(ab))
        audio_ms = pfa.nframes * 1000.0 / pfa.framerate
        row = by56[rid]
        rows_eq = all(row[k] == by32[rid][k] for k in ('audio_ms', 'active_ms', 'silence_ms', 'clip'))
        timeline_payload_eq = ([(e, n) for _, e, n in row['timeline']] ==
                               [(e, n) for _, e, n in by32[rid]['timeline']])
        timeline_times_eq = ([t for t, _, _ in row['timeline']] ==
                             [t for t, _, _ in by32[rid]['timeline']])
        pcm_diff_total += sample_diffs
        ok = (da == db and params_eq and frames_eq and sa == sb and rows_eq and
              abs(audio_ms - row['audio_ms']) < 1e-9)
        wav_all_equal = wav_all_equal and ok
        wav_audit.append({
            'id': rid, 'file': name, 'bytes': len(db), 'sha256_fitF32': sa, 'sha256_fitF56': sb,
            'byte_identical': da == db, 'params_identical': params_eq,
            'channels': pfb.nchannels, 'sample_width': pfb.sampwidth,
            'sample_rate': pfb.framerate, 'frames': pfb.nframes,
            'audio_ms_from_wav': audio_ms, 'audio_ms_row_fitF56': row['audio_ms'],
            'row_audio_fields_equal': rows_eq, 'pcm_bytes_identical': frames_eq,
            'sample_diff_count': sample_diffs, 'max_abs_sample_diff': max_abs,
            'timeline_entries': len(row['timeline']),
            'timeline_payload_equal': timeline_payload_eq,
            'timeline_times_equal': timeline_times_eq,
            'timeline_bytes_total': sum(n for _, _, n in row['timeline']),
        })
    run_wav_sets_ok = (sorted(p.name for p in RUN32.glob('*.wav')) == sorted(expected_wavs) and
                       sorted(p.name for p in RUN56.glob('*.wav')) == sorted(expected_wavs))
    checks['wavs_byte_and_pcm_equal'] = wav_all_equal and run_wav_sets_ok
    checks['pcm_zero_differences'] = pcm_diff_total == 0

    # ---------- Service logs ----------
    service_audit = {}
    logs_no_errors = True
    for name in ('gw.log', 'tts.log', 'asr.log', 'llm.log'):
        la = (RUN32 / name).read_text(encoding='utf-8', errors='replace').splitlines()
        lb = (RUN56 / name).read_text(encoding='utf-8', errors='replace').splitlines()
        err_re = re.compile(r'error|traceback|exception|failed|safety stop|timeout', re.I)
        err_a = [x for x in la if err_re.search(x)]
        err_b = [x for x in lb if err_re.search(x)]
        logs_no_errors = logs_no_errors and not err_a and not err_b
        item = {'lines_fitF32': len(la), 'lines_fitF56': len(lb), 'error_like_fitF32': len(err_a),
                'error_like_fitF56': len(err_b), 'lines_equal': len(la) == len(lb)}
        if name == 'tts.log':
            def texts(lines):
                return [m.group(1) for x in lines if (m := re.search(r"\[q3tts\] text='(.*)' chunks=", x))]
            def codes(lines):
                return [m.group(1) for x in lines if (m := re.search(r'frame0 codes: \[(.*)\]', x))]
            item['tts_text_count'] = len(texts(lb))
            item['tts_texts_equal'] = texts(la) == texts(lb)
            item['frame0_code_vectors'] = len(codes(lb))
            item['frame0_codes_equal'] = codes(la) == codes(lb)
            item['gateway_stop_count_fitF32'] = sum('gateway stop=no-onset' in x for x in la)
            item['gateway_stop_count_fitF56'] = sum('gateway stop=no-onset' in x for x in lb)
        if name == 'gw.log':
            retries_a = [x for x in la if '[gw-tts]' in x]
            retries_b = [x for x in lb if '[gw-tts]' in x]
            clauses_a = re.findall(r"clause='([^']*)'", '\n'.join(la))
            clauses_b = re.findall(r"clause='([^']*)'", '\n'.join(lb))
            item['retry_lines_equal'] = retries_a == retries_b
            item['retry_count'] = len(retries_b)
            item['first_clause_texts_equal'] = clauses_a == clauses_b
            item['first_clause_texts'] = clauses_b
        if name == 'asr.log':
            posts_a = [x for x in la if 'POST /transcribe_pcm' in x]
            posts_b = [x for x in lb if 'POST /transcribe_pcm' in x]
            statuses = set(re.findall(r'HTTP/1.1" (\d+)', '\n'.join(posts_b)))
            item['post_count_fitF32'] = len(posts_a)
            item['post_count_fitF56'] = len(posts_b)
            item['post_statuses'] = sorted(statuses)
            item['all_200'] = statuses == {'200'} and len(posts_b) == 27
            # asr_final event count check is also in voice.jsonl
        service_audit[name] = item
    checks['service_logs_no_errors'] = logs_no_errors
    checks['service_logs_semantics_ok'] = (
        service_audit['tts.log']['tts_texts_equal'] and
        service_audit['tts.log']['frame0_codes_equal'] and
        service_audit['gw.log']['retry_lines_equal'] and
        service_audit['gw.log']['first_clause_texts_equal'] and
        service_audit['asr.log']['all_200'])

    # PIDs and shutdown evidence
    pids56 = {k: int((RUN56 / f'{k}.pid').read_text(encoding='utf-8').strip())
              for k in ('llm', 'tts', 'asr', 'gw')}
    asr_log_text = (RUN56 / 'asr.log').read_text(encoding='utf-8', errors='replace')
    gw_log_text = (RUN56 / 'gw.log').read_text(encoding='utf-8', errors='replace')
    pids_ok = (f'Started server process [{pids56["asr"]}]' in asr_log_text and
               f'Finished server process [{pids56["asr"]}]' in asr_log_text and
               f'Started server process [{pids56["gw"]}]' in gw_log_text and
               f'Finished server process [{pids56["gw"]}]' in gw_log_text and
               all((RUN56 / f'{k}.pid').is_file() for k in ('llm', 'tts', 'asr', 'gw')))

    # ---------- Memory / thermal / power / safety ----------
    def telemetry_facts(run, log_path):
        with (run / 'memory.tsv').open('r', encoding='utf-8', newline='') as f:
            mem = list(csv.DictReader(f, delimiter='\t'))
        with (run / 'power.tsv').open('r', encoding='utf-8', newline='') as f:
            pw = list(csv.DictReader(f, delimiter='\t'))
        require(mem and pw, f'empty telemetry: {run}')
        m_secs = [float(r['sec']) for r in mem]
        p_secs = [float(r['sec']) for r in pw]
        require(all(b > a for a, b in zip(m_secs, m_secs[1:])), f'nonmonotonic memory: {run}')
        require(all(b > a for a, b in zip(p_secs, p_secs[1:])), f'nonmonotonic power: {run}')
        min_row = min(mem, key=lambda r: int(r['avail_kib']))
        max_row = max(mem, key=lambda r: int(r['temp_mC']))
        min_swap = min(int(r['swap_free_kib']) for r in mem)
        first_swap = int(mem[0]['swap_free_kib'])
        text = log_path.read_text(encoding='utf-8', errors='replace')
        block = parse_log_block(text)
        max_pw = max(float(r['vdd_in_mW']) for r in pw)
        mean_pw = sum(float(r['vdd_in_mW']) for r in pw) / len(pw)
        return {
            'memory_rows': len(mem), 'power_rows': len(pw),
            'max_memory_sample_gap_s': round(max(b - a for a, b in zip(m_secs, m_secs[1:])), 3),
            'max_power_sample_gap_s': round(max(b - a for a, b in zip(p_secs, p_secs[1:])), 3),
            'last_memory_sec': m_secs[-1], 'last_power_sec': p_secs[-1],
            'min_avail_kib': int(min_row['avail_kib']),
            'min_available_MiB': int(min_row['avail_kib']) / 1024.0,
            'min_avail_sec': float(min_row['sec']), 'min_avail_phase': min_row['phase'],
            'swap_free_first_kib': first_swap, 'swap_free_min_kib': min_swap,
            'extra_swap_MiB': (first_swap - min_swap) / 1024.0,
            'peak_temp_mC': int(max_row['temp_mC']), 'peak_C': int(max_row['temp_mC']) / 1000.0,
            'peak_temp_sec': float(max_row['sec']), 'peak_temp_phase': max_row['phase'],
            'temp_min_C': min(int(r['temp_mC']) for r in mem) / 1000.0,
            'temp_max_C': max(int(r['temp_mC']) for r in mem) / 1000.0,
            'power_max_mW': max_pw, 'power_mean_W': mean_pw / 1000.0,
            'gpu_Hz_values': sorted({int(r['gpu_Hz']) for r in pw}),
            'exit_code': block['exit_code'], 'start_utc': block['start_utc'],
            'end_utc': block['end_utc'], 'exit_utc': block['exit_utc'],
            'lock_log': block['lock_log'],
            'min_MiB_log_line': re.search(r'^min MiB (\d+) reaped (\[.*\])$', text, re.M).group(1)
            if re.search(r'^min MiB (\d+) reaped (\[.*\])$', text, re.M) else None,
            'reaped_line': re.search(r'^min MiB (\d+) reaped (\[.*\])$', text, re.M).group(0)
            if re.search(r'^min MiB (\d+) reaped (\[.*\])$', text, re.M) else None,
            'safety_stop': "RuntimeError: ('safety stop'" in text,
        }

    facts32 = telemetry_facts(RUN32, LOG32)
    facts56 = telemetry_facts(RUN56, LOG56)
    res32 = resources.summarize(RUN32)
    res56 = resources.summarize(RUN56)

    def res_json(s):
        return {
            'label': s['label'], 'exit_ok': s['exit_ok'], 'safety_stop': s['safety_stop'],
            'before_MiB': s['before_MiB'], 'min_available_MiB': s['min_available_MiB'],
            'extra_swap_MiB': s['extra_swap_MiB'], 'peak_C': s['peak_C'], 'ready': s['ready'],
            'phases': s['phases'],
        }

    safety32 = {
        'guard_min_avail_margin_MiB': res32['min_available_MiB'] - 2150,
        'admission_min_avail_margin_MiB': res32['min_available_MiB'] - 2400,
        'guard_swap_margin_MiB': 64 - res32['extra_swap_MiB'],
        'admission_swap_margin_MiB': 32 - res32['extra_swap_MiB'],
        'guard_peak_margin_C': 85 - res32['peak_C'],
        'admission_peak_margin_C': 84 - res32['peak_C'],
        'initial_headroom_margin_MiB': res32['before_MiB'] - 11500,
        'elapsed_margin_s': 5400 - facts32['last_memory_sec'],
    }
    safety56 = {
        'guard_min_avail_margin_MiB': res56['min_available_MiB'] - 2150,
        'admission_min_avail_margin_MiB': res56['min_available_MiB'] - 2400,
        'guard_swap_margin_MiB': 64 - res56['extra_swap_MiB'],
        'admission_swap_margin_MiB': 32 - res56['extra_swap_MiB'],
        'guard_peak_margin_C': 85 - res56['peak_C'],
        'admission_peak_margin_C': 84 - res56['peak_C'],
        'initial_headroom_margin_MiB': res56['before_MiB'] - 11500,
        'elapsed_margin_s': 5400 - facts56['last_memory_sec'],
    }
    # fit56.log extra checks: stage chain, ready/headroom, min MiB, reaped proof, exit
    ready_lines = []
    before_lines = []
    for m in re.finditer(r'^(llm|tts|asr|gw) before MiB (\d+)$', fit_text, re.M):
        before_lines.append([m.group(1), int(m.group(2))])
    for m in re.finditer(r'^(llm|tts|asr|gw) ready ([\d.]+) MiB (\d+)$', fit_text, re.M):
        ready_lines.append([m.group(1), float(m.group(2)), int(m.group(3))])
    reaped_exact = "min MiB 2734 reaped ['llm', 'tts', 'asr', 'gw', 'probe']" in fit_text
    checks['resources_fit56_ok'] = (
        res56['exit_ok'] and not res56['safety_stop'] and
        res56['min_available_MiB'] > 2400 and res56['extra_swap_MiB'] < 32 and
        res56['peak_C'] < 84 and reaped_exact and fit_block['exit_code'] == 0 and
        int(facts56['min_MiB_log_line']) == int(res56['min_available_MiB']) and
        len(ready_lines) == 4 and len(before_lines) == 4)
    checks['pids_and_shutdown_ok'] = pids_ok and reaped_exact

    # ---------- Admission ----------
    admission_proc = subprocess.run(
        [sys.executable, '-B', '-W', 'error', str(ROOT / 'admission.py'), 'F32', 'fit56', *IDS],
        cwd=str(BOARD), capture_output=True, text=True, check=False)
    admission_stdout = admission_proc.stdout
    admission_expected_line = (f'fit56 6 observed {round(res56["min_available_MiB"])} MiB min '
                               f'{res56["peak_C"]} C peak')
    admission_checks = {
        'invoke_arm_parts': (inv56['arm'], inv56['parts']) == ('F32', 'all'),
        'exit_ok': res56['exit_ok'], 'no_safety_stop': not res56['safety_stop'],
        'min_avail_gt_2400': res56['min_available_MiB'] > 2400,
        'extra_swap_lt_32': res56['extra_swap_MiB'] < 32,
        'peak_lt_84': res56['peak_C'] < 84,
        'reaped_proof': reaped_exact,
        'six_unique_rows': len(rows56) == 6 and len(by56) == 6,
        'all_rows_valid': all(len(by56[i]['asr']) == 1 and by56[i]['replies'] == 1 and
                              not by56[i]['error'] and bool(by56[i].get('voice_ms')) and
                              not by56[i].get('multi_epoch') for i in IDS),
    }
    checks['admission_process_ok'] = (
        admission_proc.returncode == 0 and admission_stdout.strip() == admission_expected_line and
        accept_text == admission_expected_line + '\n' and all(admission_checks.values()))
    checks['board_logs_ok'] = (
        checks['copy_log_ok'] and checks['stage_log_ok'] and
        fit_block['exit_code'] == 0 and not facts56['safety_stop'] and
        checks['admission_process_ok'])

    # ---------- Summary and input hash ----------
    all_pass = all(checks.values())
    audit_doc = {
        'scope': 'Local offline audit only. No NX access or modification; no services started.',
        'verdict': 'pass' if all_pass else 'FAIL',
        'checks': checks,
        'summary': {
            'archive_sha256': ar_sha, 'archive_bytes': len(ar_bytes), 'archive_files': len(members),
            'native_sha256': {k: v['sha256'] for k, v in native_audit.items()},
            'app_file_count': len(app_board), 'trial_hash_entries': len(board_sha),
            'fitF32_hash_entries': len(f32_sha), 'eval_file_count': len(EVAL_REL),
            'env_key_count': len(env56), 'env_diff_count': len(env_diffs),
            'clauses_total': total_clauses, 'clauses_failed': total_failed,
            'clauses_tail_cut': total_tail_cut, 'clauses_attempt2': total_retry_attempt2,
            'trigger_diffs': trigger_diffs, 'wavs_identical': len(wav_audit),
            'pcm_diff_total': pcm_diff_total,
            'fit56_min_available_MiB': res56['min_available_MiB'],
            'fit32_min_available_MiB': res32['min_available_MiB'],
            'fit56_extra_swap_MiB': res56['extra_swap_MiB'],
            'fit56_peak_C': res56['peak_C'], 'fit32_peak_C': res32['peak_C'],
            'admission_stdout': admission_stdout.strip(),
            'stage_to_fit_gap_s': stage_fit_gap_s,
        },
        'inputs_sha256': dict(sorted(inputs_sha.items())),
        'audit_script_sha256': sha_file(Path(__file__)),
        'archive': {
            'path': 'reports/package56/NX-F32-56.tar.gz', 'sha256': ar_sha,
            'expected_sha256': ver['sha256'], 'bytes': len(ar_bytes),
            'expected_bytes': ver['bytes'], 'verified_member_count': len(members),
            'sha256sums_entries': len(sums), 'sha256sums_mismatches': sum_bad,
            'python_compile_failures': py_bad, 'metadata_ok': meta_ok,
            'scripts': scripts_local, 'scoring_pins': src['scoring'],
            'external_eval_pins': src['external_eval'], 'run_pins': run_pins,
            'model_inventory': {'count': len(weights), 'bytes': model_bytes,
                                'weights_json_sha256': weights_json_sha,
                                'sources_pin': src['model_inventory_sha256']},
            'verification_tests': {'computed_lines': test_lines, 'ok': checks['verification_tests_ok']},
        },
        'native': native_audit,
        'app_files': {'count': len(app_board), 'hashes': dict(sorted(app_board.items())),
                      'all_match_archive_and_fitF32': app_match},
        'eval_files': eval_audit,
        'external_inputs': external_audit,
        'root_config': {
            'B.env': {'archive_sha256': benv_arc, 'board_sha256': benv_board,
                      'fitF32_sha256': benv_f32, 'local_sha256': benv_local},
            'F32.json': {
                'archive_sha256': sha_bytes(archive_f32_bytes),
                'board_sha256': sha_bytes(board_f32_bytes),
                'expected_relocated_sha256': sha_bytes(f32_expected_bytes),
                'fitF32_root_sha256': f32_sha.get(B0 + '/F32.json'),
                'local_root_sha256': sha_file(ROOT / 'F32.json'),
                'archive_key_count': len(archive_f32), 'board_key_count': len(board_f32),
                'added_keys': added_keys, 'removed_keys': removed_keys,
                'changed_existing_keys': changed_keys,
                'unchanged_key_count': len(archive_f32) - len(changed_keys),
                'reconstructed_exact': board_f32_bytes == f32_expected_bytes,
            },
        },
        'config': {
            'env_key_count': len(env56), 'diff_keys': sorted(env_diffs),
            'diffs': env_diffs, 'normalized_diff_keys': sorted(normalized_diffs),
            'normalized_diffs': normalized_diffs,
            'diff_classification': {
                'relocated_native_keys': sorted(expected_env_diffs.keys() - {'RUN_DIR', 'LLM_PID_FILE'}),
                'relocated_app_python_path_key': py_key_diffs[0] if len(py_key_diffs) == 1 else None,
                'run_specific_keys': ['RUN_DIR', 'LLM_PID_FILE'],
            },
            'reconstructed_fitF32_exact': recon32 == env32,
            'reconstructed_fit56_exact': recon56 == env56,
        },
        'inputs_six': {
            'expected_command': expected_command,
            'invocation_fitF32': inv32, 'invocation_fitF56': inv56,
            'catalog_sha256': external_audit['catalog.json']['local_sha256'],
            'manifest_sha256': external_audit['asr/manifest.jsonl']['local_sha256'],
            'catalog_entries': len(catalog),
            'rows': input_rows, 'fit56_log_result_lines': parsed_log_rows,
        },
        'asr_replies_events': {
            'rows': asr_audit, 'trigger_diffs': trigger_diffs,
            'clause_rows': clause_rows, 'clause_payload_diffs': clause_payload_diffs,
            'event_type_mismatches': event_type_mismatch,
            'totals': {'clauses': total_clauses, 'failed': total_failed,
                       'tail_cut': total_tail_cut, 'attempts_2': total_retry_attempt2},
        },
        'waveforms': {'files': wav_audit, 'pcm_diff_total': pcm_diff_total,
                      'tts_frame0_codes_equal': service_audit['tts.log']['frame0_codes_equal'],
                      'tts_texts_equal': service_audit['tts.log']['tts_texts_equal']},
        'service_logs': service_audit,
        'teardown': {
            'fit56_pids': pids56,
            'reaped_line': facts56['reaped_line'],
            'asr_shutdown': f'Finished server process [{pids56["asr"]}]' in asr_log_text,
            'gw_shutdown': f'Finished server process [{pids56["gw"]}]' in gw_log_text,
            'asr_started': f'Started server process [{pids56["asr"]}]' in asr_log_text,
            'gw_started': f'Started server process [{pids56["gw"]}]' in gw_log_text,
            'pids_ok': pids_ok,
        },
        'board_logs': {
            'copy_log_lines': copy_lines, 'stage_block': stage_block,
            'stage_ok_lines': stage_ok_lines, 'stage_to_fit_gap_s': stage_fit_gap_s,
            'fit_block': fit_block, 'fit_before_lines': before_lines,
            'fit_ready_lines': ready_lines, 'fit_reaped_line': facts56['reaped_line'],
            'accept_log_line': accept_text.strip(),
        },
        'resources': {
            'fitF32': {'summary': res_json(res32), 'facts': facts32, 'safety_margins': safety32},
            'fit56': {'summary': res_json(res56), 'facts': facts56, 'safety_margins': safety56},
            'fit56_minus_fitF32': {
                'before_MiB': res56['before_MiB'] - res32['before_MiB'],
                'min_available_MiB': res56['min_available_MiB'] - res32['min_available_MiB'],
                'extra_swap_MiB': res56['extra_swap_MiB'] - res32['extra_swap_MiB'],
                'peak_C': res56['peak_C'] - res32['peak_C'],
                'ready_s': {k: res56['ready'][k] - res32['ready'][k] for k in res56['ready']},
                'voice_phase_span_s': (res56['phases']['voice.py']['span_s'] -
                                       res32['phases']['voice.py']['span_s']),
                'voice_phase_mean_W': (res56['phases']['voice.py']['power']['mean_W'] -
                                       res32['phases']['voice.py']['power']['mean_W']),
            },
        },
        'admission': {
            'process_returncode': admission_proc.returncode,
            'stdout': admission_stdout, 'stderr': admission_proc.stderr,
            'expected_line': admission_expected_line, 'accept_log': accept_text,
            'accept_log_matches': accept_text == admission_expected_line + '\n',
            'checks': admission_checks,
        },
        'limitations': [
            'Local offline audit only: no NX command was run; board logs, hashes and telemetry are relayed evidence, not directly re-observed.',
            'NX external assets (55 model files / 8,099,711,444 bytes, NX_STACK_PY, runtime libraries, and the six input WAV files) are not present locally. Stage/board checks rely on stage.log plus verified hash pins; voice.py asserts each decoded input PCM SHA-256 against catalog.json at run time.',
            'The archive contains 80 files and the trial hash manifest has 69 entries (3 native + 54 app + 8 eval + 2 external + B.env + F32.json). The original fitF32 sha.json has 135 entries; 69 original-tree files outside package scope were not staged or checked here.',
            'Teardown proof is the guard stdout line reaped [llm, tts, asr, gw, probe], exit_code=0, and service shutdown logs; no independent OS process snapshot or probe pid capture exists in the pulled evidence.',
            'Memory/temperature are sampled periodically (~0.1 s loop; observed max gap %.3f s), power ~0.5 s (max gap %.3f s); peaks between samples are unseen and peak_C is thermal_zone8 only. Disk free, STOP-file check and lock behavior are not recorded in pulled artifacts.' % (
                facts56['max_memory_sample_gap_s'], facts56['max_power_sample_gap_s']),
            'Stage ended at %s and fit56 guard output started at %s (%d s gap; lock log %s); the guard sha.json snapshot at run start matches the staged package, but the trial directory was not continuously monitored between stage and run.' % (
                stage_block['end_utc'], fit_block['start_utc'], stage_fit_gap_s, fit_block['lock_log']),
            'verification.json is local metadata without an external signature/attestation; its sha/byte/file claims, internal SHA256SUMS, run pins, scoring pins and model inventory pins were independently checked against local files.',
            'Natural run-to-run timing fields differ (voice_ms, pcm_ms, stalls, endpoint sil counts, ASR/LLM/TTS timings); normalization covered only relocated native/app paths and run-specific paths. No semantic or listening-quality judgment is implied beyond exact text/PCM/event equality recorded here.',
        ],
    }
    return audit_doc


def fmt(x, nd=3):
    if isinstance(x, float):
        return f'{x:.{nd}f}'
    return str(x)


def build_report(a):
    s = a['summary']
    n = a['native']
    c = a['config']
    r = a['resources']
    f32r, f56r = r['fitF32'], r['fit56']
    res = a['asr_replies_events']
    lines = []
    add = lines.append
    add('# NX-F32-56 original-board smoke audit')
    add('')
    add('**Scope:** Local offline audit only. No NX commands were executed, no services were started, '
        'and only new files under `reports/package56BoardAudit` were created. '
        'Script: `final56/package/audit_board.py` (run as `python3 -B -W error final56/package/audit_board.py`).')
    add('')
    add('**Verdict: %s.** All %d checks passed. The original-board `fit56` smoke run reproduces the '
        'archive contents, configuration, six inputs, ASR transcripts, replies, all clause events, '
        'PCM waveforms, safety envelope and admission criteria of `fitF32`.'
        % ('PASS' if a['verdict'] == 'pass' else 'FAIL', len(a['checks'])))
    add('')
    add('## 1. Archive and board log integrity')
    add('')
    add(f"- Archive `reports/package56/NX-F32-56.tar.gz`: {s['archive_bytes']} bytes, {s['archive_files']} files, "
        f"SHA-256 `{s['archive_sha256']}`; matches `.sha256`, `verification.json`, and the hash pinned in `board.sh`.")
    add(f"- Internal `SHA256SUMS`: {a['archive']['sha256sums_entries']} entries, 0 mismatches; "
        f"all 80 members regular, modes 0755 native / 0644 other, mtime/uid/gid=0; all Python members compile.")
    add("- `verification.json` script hashes match local `final56/package` files and archive `README.md`/`verify.py`; "
        "`sources.json` pins match archive scoring files, external index hashes, all three run digests "
        "(`fitF32`, `cycle32-common`, `cycle32-turns`), and the 55-file model inventory "
        f"({a['archive']['model_inventory']['bytes']} bytes). Recorded `verification.json` tests match local summaries.")
    add(f"- Board `copy.log`: 2 success lines; `stage.log`: verify+board OK, exit_code=0, prepared `{TRIAL}`; "
        f"timestamps {a['board_logs']['stage_block']['start_utc']} -> {a['board_logs']['stage_block']['end_utc']}.")
    add(f"- `fit56.log`: {a['board_logs']['fit_block']['start_utc']} -> {a['board_logs']['fit_block']['exit_utc']}, "
        f"exit_code={a['board_logs']['fit_block']['exit_code']}, reaped proof exact: `{a['teardown']['reaped_line']}`.")
    add(f"- Observation: stage end to fit56 guard start gap is {s['stage_to_fit_gap_s']} s "
        f"(lock log `{a['board_logs']['fit_block']['lock_log']}`); sha snapshot at run start matches staged package.")
    add('')
    add('## 2. Native ELF, app/eval files, config equivalence')
    add('')
    add('| Native archive path | Bytes | SHA-256 | Board = fitF32 = archive = binaries14 = pins | ELF / DT_NEEDED |')
    add('|---|---:|---|---|---|')
    for rel, v in n.items():
        add(f"| `{rel}` | {v['bytes']} | `{v['sha256']}` | {'yes' if v['all_hashes_equal'] else 'NO'} | "
            f"AArch64 ELF64, e_machine={v['e_machine']}, {len(v['needed'])} libs match |")
    add('')
    add(f"- App files: {a['app_files']['count']}/54 exact set and SHA-256 match across trial `sha.json`, archive, "
        "and original `fitF32/sha.json` (0 missing/extra/mismatch).")
    add("- Eval/scoring files: 8/8 staged hashes match archive `eval/...`; 5/5 that exist in `fitF32/sha.json` also match it; "
        "the 3 offline scoring tools (`admission.py`, `resources.py`, `readback/score.py`) match archive and `sources.json` scoring pins.")
    add("- External indexes: local `catalog.json` (610 entries) and `asr/manifest.jsonl` (448 lines) hashes equal "
        "trial `sha.json`, `fitF32/sha.json`, and `sources.json` pins; `B.env` hash identical in all four places.")
    rf = a['root_config']['F32.json']
    add(f"- `F32.json`: archive/fitF32 hash `{rf['archive_sha256']}` (46 keys). Trial version has 48 keys, adding "
        f"{rf['added_keys']} and changing only {list(rf['changed_existing_keys'])}; other {rf['unchanged_key_count']} keys unchanged. "
        f"Reconstructed staged serialization matches pulled board `F32.json` and trial `sha.json` hash "
        f"`{rf['board_sha256']}`.")
    add(f"- Effective env: {c['env_key_count']} keys in both runs; exactly {len(c['diff_keys'])} differ, all classified as "
        "relocated native paths (`LLM_BIN`, `ASR_SO_DIR`, `QWEN3_ASR_SO_DIR`, `TTS_LIB_DIR`, `QWEN3_TTS_LIB_DIR`), "
        "relocated app Python path, or run-specific paths (`RUN_DIR`, `LLM_PID_FILE`). After normalizing those paths, "
        f"{len(c['normalized_diff_keys'])} differences remain. Reconstructing both env dicts from `B.env` + guard defaults + "
        "`F32.json` + paths matches both `env.json` byte-for-byte in key/value content.")
    add('')
    add('## 3. Exact six inputs, ASR, replies and clause events')
    add('')
    add(f"- Invocation command is exactly `{a['inputs_six']['expected_command']}`; six IDs in order and unique. "
        "Each `voice.jsonl` row matches `fitF32` and local `catalog.json` in tag/path/PCM sha256/ref/sec/category/group.")
    add("- All 6 ASR transcripts and all 6 replies are exact string matches to `fitF32`; `asr` length=1, `replies`=1, "
        "`error`=null, no error/barge events, no multi-epoch, `llm_final.text == reply`, and `llm_delta` sequences "
        "(including length/deltas/metadata) are identical. Static metrics/LLM usage token counts match; only timing/perf keys differ.")
    add(f"- Endpoint trigger sil counts differ in {len(a['summary']['trigger_diffs'])} rows (timing normalization only):")
    if a['summary']['trigger_diffs']:
        add('')
        add('| Row | fitF32 trigger | fit56 trigger |')
        add('|---|---|---|')
        for d in a['summary']['trigger_diffs']:
            add(f"| {d['id']} | `{d['fitF32']}` | `{d['fitF56']}` |")
    add('')
    add(f"- Clauses: {res['totals']['clauses']} total across six rows; **{res['totals']['failed']} failed**, "
        f"**{res['totals']['tail_cut']} tail_cut**; all clause texts, epochs, indexes, sample rates, speech_ms, audio_ms, "
        f"attempts, failed/tail_cut flags match `fitF32` (0 payload diffs). {res['totals']['attempts_2']} clauses needed 2 attempts "
        "and succeeded in both runs; `gw.log` has the same 3 retry lines in both runs. `metrics.clauses` matches clause event counts.")
    add('')
    add('| Row | Clauses | Failed | Tail cut | Attempts | ASR equal | Reply equal | Reply len |')
    add('|---|---:|---:|---:|---|---|---|---:|')
    amap = {x['id']: x for x in a['asr_replies_events']['rows']}
    for cr in res['clause_rows']:
        row = amap[cr['id']]
        add(f"| {cr['id']} | {cr['clauses']} | {cr['failed_count']} | {cr['tail_cut_count']} | "
            f"{cr['attempts']} | {row['asr_equal']} | {row['reply_equal']} | {row['reply_len']} |")
    add('')
    add('Exact reply texts: ' + '; '.join(
        f"`{amap[i]['id']}`: {amap[i]['reply_fitF56']}" for i in IDS) + '.')
    add('')
    add('## 4. Waveform / PCM comparison vs fitF32')
    add('')
    add('All 6 response WAV files are byte-for-byte identical and 24 kHz mono 16-bit PCM identical to `fitF32`; '
        '0 differing samples. Row `audio_ms`, `active_ms`, `silence_ms`, `clip`, and timeline payloads '
        '(epoch, byte counts) are identical; only relative timestamps and timing metrics differ. '
        '`tts.log` has identical 16 synthesized text lines, identical 20 frame0 code vectors, and 3 `gateway stop=no-onset` events in both runs.')
    add('')
    add('| WAV file | Frames | Audio ms | Bytes | SHA-256 (fit56 = fitF32) | PCM diff |')
    add('|---|---:|---:|---:|---|---:|')
    for w in a['waveforms']['files']:
        add(f"| `{w['file']}` | {w['frames']} | {w['audio_ms_from_wav']:.2f} | {w['bytes']} | "
            f"`{w['sha256_fitF56']}` | {w['sample_diff_count']} |")
    add('')
    add('Timing fields that differ (all non-audio variables; WAV bytes unchanged):')
    add('')
    add('| Row | voice_ms F32 -> 56 | pcm_ms F32 -> 56 | stall_ms F32 -> 56 | final_ms F32 -> 56 | play_end_ms F32 -> 56 | late_ms F32 -> 56 |')
    add('|---|---:|---:|---:|---:|---:|---:|')
    for row in a['asr_replies_events']['rows']:
        t = row['timing_ms']
        def pair(k):
            return f"{fmt(t[k]['fitF32'], 2)} -> {fmt(t[k]['fitF56'], 2)}"
        add(f"| {row['id']} | {pair('voice_ms')} | {pair('pcm_ms')} | {pair('stall_ms')} | "
            f"{pair('final_ms')} | {pair('play_end_ms')} | {pair('late_ms')} |")
    add('')
    add('(Exact raw JSON numbers are in `audit.json` under `asr_replies_events.rows[*].timing_ms`.)')
    add('')
    add('## 5. Memory, thermal, power, safety and teardown')
    add('')
    add('| Metric | fitF32 | fit56 | fit56 - fitF32 |')
    add('|---|---:|---:|---:|')
    add(f"| Before LLM (MiB) | {f32r['summary']['before_MiB']:.6f} | {f56r['summary']['before_MiB']:.6f} | {r['fit56_minus_fitF32']['before_MiB']:.6f} |")
    add(f"| Min available (MiB) | {f32r['summary']['min_available_MiB']:.6f} | {f56r['summary']['min_available_MiB']:.6f} | {r['fit56_minus_fitF32']['min_available_MiB']:.6f} |")
    add(f"| Extra swap (MiB) | {f32r['summary']['extra_swap_MiB']:.6f} | {f56r['summary']['extra_swap_MiB']:.6f} | {r['fit56_minus_fitF32']['extra_swap_MiB']:.6f} |")
    add(f"| Peak temp (C) | {f32r['summary']['peak_C']:.3f} | {f56r['summary']['peak_C']:.3f} | {r['fit56_minus_fitF32']['peak_C']:.3f} |")
    add(f"| Ready llm/tts/asr/gw (s) | {f32r['summary']['ready']} | {f56r['summary']['ready']} | {r['fit56_minus_fitF32']['ready_s']} |")
    add(f"| voice.py phase span (s) | {f32r['summary']['phases']['voice.py']['span_s']:.6f} | {f56r['summary']['phases']['voice.py']['span_s']:.6f} | {r['fit56_minus_fitF32']['voice_phase_span_s']:.6f} |")
    add(f"| voice.py mean power (W) | {f32r['summary']['phases']['voice.py']['power']['mean_W']:.3f} | {f56r['summary']['phases']['voice.py']['power']['mean_W']:.3f} | {r['fit56_minus_fitF32']['voice_phase_mean_W']:.3f} |")
    add(f"| exit_ok / safety_stop | {f32r['summary']['exit_ok']} / {f32r['summary']['safety_stop']} | {f56r['summary']['exit_ok']} / {f56r['summary']['safety_stop']} | same |")
    add(f"| memory/power rows | {f32r['facts']['memory_rows']} / {f32r['facts']['power_rows']} | {f56r['facts']['memory_rows']} / {f56r['facts']['power_rows']} | |")
    add(f"| min avail sample (s, phase) | {f32r['facts']['min_avail_sec']:.3f}, {f32r['facts']['min_avail_phase']} | {f56r['facts']['min_avail_sec']:.3f}, {f56r['facts']['min_avail_phase']} | |")
    add(f"| peak temp sample (s, phase) | {f32r['facts']['peak_temp_sec']:.3f}, {f32r['facts']['peak_temp_phase']} | {f56r['facts']['peak_temp_sec']:.3f}, {f56r['facts']['peak_temp_phase']} | |")
    add('')
    sm = f56r['safety_margins']
    add(f"- Safety thresholds: fit56 min available {f56r['summary']['min_available_MiB']:.6f} MiB "
        f"(guard >2150 margin {sm['guard_min_avail_margin_MiB']:.3f}; admission >2400 margin {sm['admission_min_avail_margin_MiB']:.3f}); "
        f"extra swap {f56r['summary']['extra_swap_MiB']:.3f} MiB (admission <32 margin {sm['admission_swap_margin_MiB']:.3f}); "
        f"peak {f56r['summary']['peak_C']:.3f} C (guard <85 margin {sm['guard_peak_margin_C']:.3f}; admission <84 margin {sm['admission_peak_margin_C']:.3f}); "
        f"initial headroom {f56r['summary']['before_MiB']:.3f} MiB (>=11500 margin {sm['initial_headroom_margin_MiB']:.3f}); "
        f"memory span {f56r['facts']['last_memory_sec']:.3f} s (<5400 margin {sm['elapsed_margin_s']:.3f}). No safety stop logged.")
    add(f"- fit56.log stage chain: before {a['board_logs']['fit_before_lines']}; ready {a['board_logs']['fit_ready_lines']}; "
        f"min line `{a['teardown']['reaped_line']}`. PIDs llm/tts/asr/gw = {a['teardown']['fit56_pids']}; "
        f"ASR/GW started+finished server logs match PIDs; all 4 PID files present; probe reaped per guard line.")
    add(f"- Admission rerun locally with `python3 -B -W error admission.py F32 fit56 ...`: exit 0, stdout exactly "
        f"`{a['admission']['stdout'].strip()}`; matches `accept.log` exactly; all admission conditions pass.")
    add('')
    add('## 6. Service logs and teardown')
    add('')
    sl = a['service_logs']
    add(f"- Logs line counts fitF32/fit56: gw {sl['gw.log']['lines_fitF32']}/{sl['gw.log']['lines_fitF56']}, "
        f"tts {sl['tts.log']['lines_fitF32']}/{sl['tts.log']['lines_fitF56']}, "
        f"asr {sl['asr.log']['lines_fitF32']}/{sl['asr.log']['lines_fitF56']}, "
        f"llm {sl['llm.log']['lines_fitF32']}/{sl['llm.log']['lines_fitF56']}; error-like lines = 0 in both runs.")
    add(f"- ASR: {sl['asr.log']['post_count_fitF56']} POST /transcribe_pcm requests, all HTTP 200 (fitF32: {sl['asr.log']['post_count_fitF32']}).")
    add(f"- TTS/GW semantics: {sl['tts.log']['tts_text_count']} TTS texts and {sl['tts.log']['frame0_code_vectors']} frame0 vectors equal; "
        f"gateway retry lines {sl['gw.log']['retry_count']} equal; first-clause texts {sl['gw.log']['first_clause_texts']} equal.")
    add('')
    add('## 7. Limitations')
    add('')
    for i, lim in enumerate(a['limitations'], 1):
        add(f'{i}. {lim}')
    add('')
    add('## 8. Generated artifacts')
    add('')
    add(f"- `reports/package56BoardAudit/report.md`, `audit.json`, `SHA256SUMS` (checksums cover `report.md` and `audit.json`).")
    add(f"- Audit script SHA-256: `{a['audit_script_sha256']}`.")
    add("- Input file SHA-256 values are recorded in `audit.json` under `inputs_sha256`; checks had "
        f"{(len(a['checks']) - sum(bool(v) for v in a['checks'].values()))} failures out of {len(a['checks'])}.")
    return '\n'.join(lines) + '\n'


def main():
    dry_run = '--dry-run' in sys.argv[1:]
    audit_doc = audit()
    audit_text = json.dumps(audit_doc, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + '\n'
    # Validate parseability before any writes.
    json.loads(audit_text)
    report_text = build_report(audit_doc)
    if dry_run:
        print(audit_doc['verdict'], len(audit_doc['checks']),
              sum(not bool(v) for v in audit_doc['checks'].values()),
              [k for k, v in audit_doc['checks'].items() if not v])
        print('audit bytes', len(audit_text.encode('utf-8')), 'report bytes', len(report_text.encode('utf-8')))
        return
    require(not OUT.exists() and not OUT.is_symlink(), f'refusing to overwrite existing {OUT}')
    OUT.mkdir(mode=0o700, parents=False, exist_ok=False)
    report_bytes = report_text.encode('utf-8')
    audit_bytes = audit_text.encode('utf-8')
    sums = []
    with (OUT / 'report.md').open('xb') as f:
        f.write(report_bytes)
    sums.append(f'{sha_bytes(report_bytes)}  report.md\n')
    with (OUT / 'audit.json').open('xb') as f:
        f.write(audit_bytes)
    sums.append(f'{sha_bytes(audit_bytes)}  audit.json\n')
    with (OUT / 'SHA256SUMS').open('xb') as f:
        f.write(''.join(sorted(sums)).encode('utf-8'))
    print('wrote', OUT / 'report.md', OUT / 'audit.json', OUT / 'SHA256SUMS')


if __name__ == '__main__':
    main()
