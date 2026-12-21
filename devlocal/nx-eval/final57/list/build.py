"""Build the isolated List57 clause-splitter copy and patch offline.

Base: apps/Joint54 (byte pinned). Writes list.patch, apps/List57 and L57.json.
Refuses to overwrite existing outputs unless they already match byte for byte.
"""
from __future__ import annotations

import difflib
import json
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE_APP = ROOT / "apps/Joint54"
APP = ROOT / "apps/List57"
BASE_CFG = ROOT / "J54.json"
CFG = ROOT / "L57.json"
PATCH = Path(__file__).resolve().with_name("list.patch")
TARGET = "gateway/clause_splitter.py"

BASE_TREE = "64c78030a52a67425e76b4b616c2c24fdeb8c1c73ae0972cca3ea4029cf41101"
BASE_SPLITTER = "9a96bf578212467b61ad691aa53375a494a1248dc7d1201572959b309d47e8a6"
BASE_CFG_SHA = "f9343988c1a8d5ada3f88498850db763f854ec98b958ae1c0097aa55ca8e68b1"


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def tree_hash(files: dict[str, bytes]) -> str:
    hashes = {name: digest(data) for name, data in files.items()}
    return digest(json.dumps(hashes, sort_keys=True).encode())


def snapshot(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in folder.rglob("*")
        if p.is_file() and p.suffix != ".pyc"
    }


def patch_splitter(src: str) -> str:
    def inject(old: str, new: str, count: int = 1) -> None:
        nonlocal src
        assert src.count(old) == count, old
        src = src.replace(old, new)

    inject(
        '        self._quote_first = os.getenv("CLAUSE_QUOTE_FIRST") == "1"\n',
        '        self._quote_first = os.getenv("CLAUSE_QUOTE_FIRST") == "1"\n'
        '        self._list_labels = os.getenv("CLAUSE_LIST_LABELS") == "1"\n',
    )
    inject(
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
    inject(
        '''            split_idx = -1
            for idx, ch in enumerate(self.buf):
                pos = idx + 1
                if ch in self.STRONG_PUNCT and pos >= min_c:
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
                if ch in self.STRONG_PUNCT and pos >= min_c:
''',
    )
    inject(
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
    inject(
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
    compile(src, TARGET, "exec")
    return src


def build() -> tuple[dict[str, bytes], bytes, bytes]:
    base_files = snapshot(BASE_APP)
    assert tree_hash(base_files) == BASE_TREE, "Joint54 tree drift"
    assert digest(base_files[TARGET]) == BASE_SPLITTER, "Joint54 splitter drift"
    raw_cfg = BASE_CFG.read_bytes()
    assert digest(raw_cfg) == BASE_CFG_SHA, "J54.json drift"
    cfg = json.loads(raw_cfg)
    assert cfg["APP_VARIANT"] == "Joint54" and "CLAUSE_LIST_LABELS" not in cfg

    patched = patch_splitter(base_files[TARGET].decode()).encode()
    patch = "".join(
        difflib.unified_diff(
            base_files[TARGET].decode().splitlines(True),
            patched.decode().splitlines(True),
            "a/" + TARGET,
            "b/" + TARGET,
        )
    ).encode()

    files = dict(base_files)
    files[TARGET] = patched
    cfg = dict(cfg, APP_VARIANT="List57", CLAUSE_LIST_LABELS="1")
    data = (json.dumps(cfg, indent=2, sort_keys=True) + "\n").encode()
    return files, data, patch


def write_once(path: Path, data: bytes, current: dict[str, bytes] | None = None) -> None:
    if path.exists() or path.is_symlink():
        if current is None:
            assert not path.is_symlink() and path.is_file(), f"refusing to replace {path}"
            assert path.read_bytes() == data, f"refusing to replace {path}"
        else:
            assert not path.is_symlink() and snapshot(path) == current, f"refusing to replace {path}"
        return
    if current is None:
        with path.open("xb") as f:
            f.write(data)
    else:
        path.mkdir()
        for name, content in sorted(current.items()):
            p = path / name
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("xb") as f:
                f.write(content)
    assert path.read_bytes() == data if current is None else snapshot(path) == current


def main() -> None:
    files, data, patch = build()
    write_once(PATCH, patch)
    write_once(APP, data, files)
    write_once(CFG, data)
    assert snapshot(APP) == files and CFG.read_bytes() == data and PATCH.read_bytes() == patch
    print(APP.name, len(files), tree_hash(files))
    print(TARGET, digest(files[TARGET]))
    print(CFG.name, digest(data))
    print(PATCH.relative_to(ROOT), digest(patch))


if __name__ == "__main__":
    main()
