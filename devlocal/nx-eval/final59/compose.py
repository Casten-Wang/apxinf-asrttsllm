"""Offline only. Compose Joint59 = Joint58 + List57 (CLAUSE_LIST_LABELS=1).

Joint58 = F32 + H42 + U48 + Q45 + S47 + L56 (recomposed and byte-pinned here).
List57 = Joint54 + the list-label clause-splitter patch (byte-pinned here).
Build once with `python3 -B final59/compose.py`, then verify byte for byte by
running it again. No listeners, devices, model calls or NX access.
"""
import difflib
import json
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'apps/Joint59'
CFG = ROOT / 'J59.json'
GW = 'gateway/session_orchestrator.py'
SPLIT = 'gateway/clause_splitter.py'
HINT = 'gateway/hint42.py'
STEPS = 'gateway/user_steps.py'
TTS = '37ce5fbfa14f1958f869356037c3c316c275f2bf2371f1140174109ab553fa9f'

# Pin every local source tree, including files omitted from the fit manifests.
SOURCES = {
    'F32': ('Edge28', None, '7474f3ed4402f98c72ae4565376535c502b273793eafcf5538789aa3f1868f43'),
    'H42': ('Hint42', 'TTS_HINT42', '1032f778a649b2bfb4a3d17ecf99411c963839d77189b89814acf1ef71f70cc3'),
    'U48': ('Update48', 'GW_UPDATED_STEPS', 'e67009fc5f915acb56b14b0f15f1b78a5b2b4352d56d4f86e5a6e1957ccc3847'),
    'Q45': ('Quote45', 'CLAUSE_QUOTE_FIRST', 'b0e98a500fd0d4e8c0c5422ac7df01533675db0f98987f9e6dbbbfc739ebcbef'),
    'S47': ('Bang47', 'CLAUSE_SECOND_BANG', '32eab79972f60fb94aa1abf726f5e4613ee6783de9ba5d112b5df289e9a0d04a'),
    'L56': ('Late56', 'TTS_LATE_ONSET_RETRY', 'e1087176254befb9bb7eadc6ef02514b98eb68343fc3feda8429c896c7c280f4'),
}
# Joint58 and List57 are pinned too: Joint59 must reproduce Joint58 byte for
# byte and may only add the List57 splitter rule plus CLAUSE_LIST_LABELS=1.
JOINT58_TREE = '7b5f596deacb63032d302f9aabe59d75e84c236b81c39ce591f4eb0963dcd051'
JOINT58_CFG = '4039b10964cd785bea5a1f87c52be0151a7873ffd7be75eebc1c6de100bf143d'
LIST57_TREE = '989158e6fca7949598c800ce00577a3a4647bd22de4224bf523135e96d7bc237'
LIST57_SPLITTER = 'b5ee0e2cbb76ecaf493feb35714bd81959f7ced4dde882b8ffc1a4b234d3e4a4'
LIST57_CFG = '0e8cadf4cc183f233336909280ab625d54452d65063bd4346cad6488bce433e4'
EXPECTED_TREE = None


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


def inject(src, old, new, count=1):
    require(src.count(old) == count, ('anchor count', old[:80], src.count(old), count))
    return src.replace(old, new)


def apply_bang(quote_splitter, bang_splitter, base_splitter):
    """Take Quote45's splitter and apply S47's early second bang rule only."""
    out = quote_splitter.decode()
    base = base_splitter.decode()
    bang = bang_splitter.decode()
    old = '                if ch in self.STRONG_PUNCT and pos >= min_c:\n'
    require(base.count(old) == 1 and bang.count(old) == 0, 'bang anchor')
    # Anchor the exact S47 insertion by replaying the base->bang replacement.
    marker = '                # Only complete an emphatic second phrase. Keep short fragments\n'
    start = bang.index(marker)
    end = bang.index('                    split_idx = pos\n', start)
    inserted = bang[start:end]
    out = inject(out, old, inserted)
    # Verify: adding Quote45's two hunks to Bang47 must reproduce the union.
    qtext = quote_splitter.decode()
    qstart = qtext.index('            if self._quote_first and not self.first_emitted:\n')
    qend = qtext.index('            hard_c = max_c\n', qstart)
    qblock = qtext[qstart:qend]
    expected = inject(bang, '            hard_c = max_c\n', qblock + '            hard_c = max_c\n')
    expected = inject(
        expected,
        '        self._url_notice = os.getenv("TTS_URL_NOTICE") == "1"',
        '        self._quote_first = os.getenv("CLAUSE_QUOTE_FIRST") == "1"\n'
        '        self._url_notice = os.getenv("TTS_URL_NOTICE") == "1"')
    require(out == expected, 'splitter union mismatch')
    return out.encode()


def apply_late(gw_text):
    """Apply the L56 late-onset retry block to a Joint54 session orchestrator."""
    src = gw_text
    src = inject(src,
                 '        self.adopted_ts: Optional[float] = None',
                 '        self.adopted_ts: Optional[float] = None\n        self.adopted_epoch: Optional[int] = None')
    src = inject(src,
                 '        spec.state = SPEC_S3_ADOPTED',
                 '        spec.state = SPEC_S3_ADOPTED\n        spec.adopted_epoch = epoch')
    src = inject(src,
                 '                            meta=spec_clause_meta if spec_robust_mode else None,',
                 '                            meta=spec_clause_meta if spec_robust_mode else None,\n                            owner=spec,')
    src = inject(src,
                 '        meta: Optional[Dict[str, Any]] = None,',
                 '        meta: Optional[Dict[str, Any]] = None,\n        *, owner: Optional[SpecTurn] = None,', 2)
    src = inject(src,
                 'self._tts_stream_clause_robust(clause, epoch, clause_idx, meta=meta)',
                 'self._tts_stream_clause_robust(clause, epoch, clause_idx, meta=meta, owner=owner)')
    src = inject(src, '    async def _tts_stream_clause_robust(', '''    def _tts_retry_current(self, epoch: int, owner: Optional[SpecTurn]) -> bool:
        # The producer keeps its original shadow epoch across adoption. A
        # replacement, unadopted shadow or cancelled child cannot extend it.
        task = asyncio.current_task()
        if task is None or getattr(task, "cancelling", lambda: 0)():
            return False
        if owner is None:
            return self.epoch == epoch
        return (self._spec_alive(owner) and owner.state == SPEC_S3_ADOPTED
                and owner.live and owner.epoch == epoch and owner.tts_task is task
                and owner.adopted_epoch == self.epoch)

    async def _tts_stream_clause_robust(''')
    src = inject(src, '''        if trial:
            candidates = trial.ordered(candidates)
''', '''        if trial:
            candidates = trial.ordered(candidates)
        # One longer listen only after every normal candidate failed silently.
        # The first clause and all ordinary retries keep their existing budget.
        late_retry = (
            os.getenv("TTS_LATE_ONSET_RETRY") == "1" and clause_idx > 0
            and completion and sr == 24000 and 0 < abort_ms < 880
            and os.getenv("TTS_CONFIRM_ONSET") == "1"
            and os.getenv("TTS_STOP_SILENCE") == "1"
        )
''')
    src = inject(src, '''                    if trial:
                        trial.finish(meta, attempt, eos and confirmed and not tail_aborted and not failed_error)
''', '''                    if trial and not meta.get("late_onset_retry"):
                        trial.finish(meta, attempt, eos and confirmed and not tail_aborted and not failed_error)
''')
    src = inject(src, '''                if trial:
                    trial.failed(attempt, silent and not failed_error)
                if attempt < len(candidates) - 1:
''', '''                if trial:
                    trial.failed(attempt, silent and not failed_error)
                # Every branch that emitted PCM already returned above. A failed
                # transport, incomplete worker, or stalled tail rules out this
                # extension even if subsequent candidates had no onset.
                if failed_error or tail_aborted or not checked_windows:
                    late_retry = False
                if late_retry and attempt == len(candidates) - 1:
                    # Deliver pending cancellation before opening another socket,
                    # including on Python versions without Task.cancelling().
                    await asyncio.sleep(0)
                    late_retry = self._tts_retry_current(epoch, owner)
                if late_retry and attempt == len(candidates) - 1:
                    late_retry = False
                    abort_ms = 880.0  # also passed to the worker in stop_silence_v1
                    candidates.append(candidates[0])
                    meta["candidates"] = list(candidates)
                    meta["late_onset_retry"] = True
                    print("[gw-tts] late-retry clause=%d adopted=%d budget_ms=880"
                          % (clause_idx, int(owner is not None)), flush=True)
                if attempt < len(candidates) - 1:
''')
    return src


def patch_list_labels(src):
    """Apply List57's Chinese numbered-list hunks to a splitter source text."""
    src = inject(
        src,
        '        self._quote_first = os.getenv("CLAUSE_QUOTE_FIRST") == "1"\n',
        '        self._quote_first = os.getenv("CLAUSE_QUOTE_FIRST") == "1"\n'
        '        self._list_labels = os.getenv("CLAUSE_LIST_LABELS") == "1"\n',
    )
    src = inject(
        src,
        '    def _feed_text(self, delta: str) -> List[str]:\n',
        '''    # Chinese numbered list labels at the start of a line. Quantifiers are
    # bounded so lookahead never grows with the stream.
    _LIST_LABEL = re.compile(
        r"第[一二三四五六七八九十百千万零〇两0-9０-９]{1,4}"
        r"(?:部分|步骤|阶段|步|点|项|条|个|章|节)?[ \\t]{0,4}[：:]"
    )

    def _list_label_state(self, start: int) -> int:
        # 1: label followed by content; 0: no label or no content;
        # -1: buffer ends inside the bounded lookahead.
        match = self._LIST_LABEL.match(self.buf, start)
        if not match:
            return 0
        rest = self.buf[match.end():match.end() + 8]
        skip = 0
        while skip < len(rest) and skip < 4 and rest[skip] in " \\t":
            skip += 1
        if skip == len(rest):
            return -1
        ch = rest[skip]
        if ch in " \\t\\r" or ch in self.STRONG_PUNCT or ch in self.SOFT_PUNCT:
            return 0
        return 1

    def _list_label_colon(self, idx: int) -> bool:
        nl = self.buf.rfind("\\n", 0, idx)
        if nl >= 0:
            start = nl + 1
        elif self.first_emitted:
            start = 0
        else:
            return False
        if not self._LIST_LABEL.fullmatch(self.buf, start, idx + 1):
            return False
        return self._list_label_state(start) != 0

    def _feed_text(self, delta: str) -> List[str]:
''',
    )
    src = inject(
        src,
        '''            split_idx = -1
            for idx, ch in enumerate(self.buf):
                pos = idx + 1
''',
        '''            split_idx = -1
            label_cut = False
            for idx, ch in enumerate(self.buf):
                pos = idx + 1
                if (self._list_labels and ch == "\\n" and idx > 0
                        and self._clean(self.buf[:idx])
                        and self._list_label_state(idx + 1) == 1):
                    split_idx = idx
                    label_cut = True
                    break
''',
    )
    src = inject(
        src,
        '''                if ch in self.SOFT_PUNCT:
                    if not self.first_emitted and pos >= min_c:
''',
        '''                if ch in self.SOFT_PUNCT:
                    if (self._list_labels and ch in "：:"
                            and self._list_label_colon(idx)):
                        continue
                    if not self.first_emitted and pos >= min_c:
''',
    )
    src = inject(
        src,
        '''            if os.getenv("TTS_PROTECT_NUMBERS") == "1":
                split_idx = self._safe_cut(split_idx, min_c)
                if split_idx <= 0:
                    break
''',
        '''            if os.getenv("TTS_PROTECT_NUMBERS") == "1":
                if label_cut:
                    # A newline boundary cannot split a numeric token. Drop any
                    # earlier pending hard cut (it is inside this chunk).
                    self._pending_cut = 0
                else:
                    split_idx = self._safe_cut(split_idx, min_c)
                    if split_idx <= 0:
                        break
''',
    )
    compile(src, SPLIT, 'exec')
    return src


def apply_list(joint58_splitter, quote_splitter, list57_splitter, bang_splitter):
    """Merge List57's list-label rule into Joint58's Q45+S47 splitter.

    The union must reproduce List57 from Quote45 and be commutative with S47's
    early-bang hunk applied to List57.
    """
    expected_list57 = patch_list_labels(quote_splitter.decode()).encode()
    require(expected_list57 == list57_splitter, 'List57 splitter mismatch')
    merged = patch_list_labels(joint58_splitter.decode()).encode()
    bang = bang_splitter.decode()
    marker = '                # Only complete an emphatic second phrase. Keep short fragments\n'
    start = bang.index(marker)
    end = bang.index('                    split_idx = pos\n', start)
    inserted = bang[start:end]
    old = '                if ch in self.STRONG_PUNCT and pos >= min_c:\n'
    union = inject(list57_splitter.decode(), old, inserted).encode()
    require(union == merged, 'splitter list union mismatch')
    return merged


def compose():
    raw = (ROOT / 'F32.json').read_bytes()
    require(digest(raw) == 'b2560673f9563aaf99a3983a3bfcad100a03a297fc9dc9acd2fe5cc8e803417d', 'F32 drift')
    cfg = json.loads(raw)
    base = source('F32', cfg)
    hint, update, quote = [source(k, cfg) for k in ('H42', 'U48', 'Q45')]
    bang, late = [source(k, cfg) for k in ('S47', 'L56')]
    for files, allowed in ((hint, {GW, HINT}), (update, {GW, STEPS}),
                           (quote, {SPLIT}), (bang, {SPLIT}), (late, {GW})):
        require({k for k in base.keys() | files.keys() if files.get(k) != base.get(k)} == allowed,
                f'unexpected changes outside {allowed}')

    # Stage 1: recompose Joint58 and require it to match the pinned artifacts.
    joint58 = dict(base)
    joint58[HINT], joint58[STEPS] = hint[HINT], update[STEPS]
    joint58[SPLIT] = apply_bang(quote[SPLIT], bang[SPLIT], base[SPLIT])
    merged = merge_session(base[GW], hint[GW], update[GW])
    joint58[GW] = apply_late(merged.decode()).encode()
    cfg58 = dict(cfg)
    cfg58.update({flag: '1' for _, flag, _ in SOURCES.values() if flag})
    cfg58['APP_VARIANT'] = 'Joint58'
    data58 = (json.dumps(cfg58, indent=2, sort_keys=True) + '\n').encode()
    require(tree_hash(joint58) == JOINT58_TREE, 'Joint58 tree mismatch')
    require(digest(data58) == JOINT58_CFG, 'Joint58 config mismatch')
    require(snapshot(ROOT / 'apps/Joint58') == joint58, 'apps/Joint58 drift')
    require((ROOT / 'J58.json').read_bytes() == data58, 'J58.json drift')

    # Stage 2: pin List57 as Joint54 + the list-label splitter patch only.
    list57 = snapshot(ROOT / 'apps/List57')
    require(tree_hash(list57) == LIST57_TREE, 'List57 source drift')
    raw57 = (ROOT / 'L57.json').read_bytes()
    require(digest(raw57) == LIST57_CFG, 'L57.json drift')
    cfg57 = json.loads(raw57)
    require(cfg57 == dict(cfg, APP_VARIANT='List57', TTS_HINT42='1',
                          GW_UPDATED_STEPS='1', CLAUSE_QUOTE_FIRST='1',
                          CLAUSE_LIST_LABELS='1'), 'L57.json config mismatch')
    expected57 = dict(base)
    expected57[HINT] = hint[HINT]
    expected57[STEPS] = update[STEPS]
    expected57[GW] = merge_session(base[GW], hint[GW], update[GW])
    expected57[SPLIT] = patch_list_labels(quote[SPLIT].decode()).encode()
    require(digest(list57[SPLIT]) == LIST57_SPLITTER, 'List57 splitter drift')
    require(list57 == expected57, 'List57 differs from Joint54 + list patch')

    # Stage 3: Joint59 = Joint58 with the List57 splitter rule merged in.
    joint59 = dict(joint58)
    joint59[SPLIT] = apply_list(joint58[SPLIT], quote[SPLIT], list57[SPLIT], bang[SPLIT])
    require({k for k in joint58.keys() | joint59.keys()
             if joint58.get(k) != joint59.get(k)} == {SPLIT},
            'unexpected Joint59 changes outside splitter')
    for name, data in joint59.items():
        if name.endswith('.py'):
            compile(data, name, 'exec')
    cfg59 = dict(cfg58)
    cfg59['CLAUSE_LIST_LABELS'] = '1'
    cfg59['APP_VARIANT'] = APP.name
    data59 = (json.dumps(cfg59, indent=2, sort_keys=True) + '\n').encode()
    return joint59, data59


def write_once(app, cfg, files, data):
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
