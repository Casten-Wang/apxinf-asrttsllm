"""Offline builder for the env-gated raw-clause-first TTS candidate (Joint61).

Base: apps/Joint60 + J60.json (byte pinned). Writes final61/raw_first.patch,
apps/Joint61 and J61.json. Never touches existing apps/configs/reports.
Refuses to overwrite existing outputs unless they already match byte for byte.
"""
from __future__ import annotations

import difflib
import json
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE_APP = ROOT / "apps/Joint60"
BASE_CFG = ROOT / "J60.json"
APP = ROOT / "apps/Joint61"
CFG = ROOT / "J61.json"
PATCH = Path(__file__).resolve().with_name("raw_first.patch")
TARGET = "gateway/session_orchestrator.py"

BASE_TREE = "3b22a641b6c5c717e3e340400885fc60a6b4d85a2b9c049ce32019c0196f47d4"
BASE_GW = "ec5a25a9475a0eb38a1c707651ba95d8f2324a1ecae2e584db9133b06459fdee"
BASE_CFG_SHA = "16d65ad9f1c192f888e4efde532846355d322b0d7646d29007c60134ea2eb573"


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


def patch_gateway(src: str) -> str:
    def inject(old: str, new: str, count: int = 1) -> None:
        nonlocal src
        assert src.count(old) == count, ("anchor", old[:100], src.count(old), count)
        src = src.replace(old, new)

    inject(
        '    @staticmethod\n'
        '    def _tts_robust_clean_text(text: str) -> str:\n',
        '    @staticmethod\n'
        '    def _tts_robust_clean_text(text: str, *, ensure_period: bool = True) -> str:\n',
    )
    inject(
        '        if t[-1] not in "。！？!?.":\n'
        '            t += "。"\n'
        '        return t\n',
        '        if ensure_period and t[-1] not in "。！？!?.":\n'
        '            t += "。"\n'
        '        return t\n',
    )
    inject(
        '    def _tts_robust_candidates(self, clause: str) -> List[str]:\n'
        '        base = self._tts_clause_base(clause)\n'
        '        clean = self._tts_robust_clean_text(base)\n'
        '        out: List[str] = []\n'
        '\n'
        '        def add(cand: str) -> None:\n'
        '            if cand and cand not in out and len(out) < 10:\n'
        '                out.append(cand)\n',
        '    def _tts_robust_candidates(self, clause: str) -> List[str]:\n'
        '        base = self._tts_clause_base(clause)\n'
        '        clean = self._tts_robust_clean_text(base)\n'
        '        out: List[str] = []\n'
        '        raw_first = os.environ.get("TTS_RAW_FIRST") == "1"\n'
        '        max_cands = 11 if raw_first else 10\n'
        '\n'
        '        def add(cand: str) -> None:\n'
        '            if cand and cand not in out and len(out) < max_cands:\n'
        '                out.append(cand)\n'
        '\n'
        '        if raw_first:\n'
        '            # TTS_RAW_FIRST: keep the cleaned clause without forcing a\n'
        '            # terminal full stop as the first candidate (mirrors the\n'
        '            # historical 351.9 ms path, where "我无法获取" produced ~105 ms\n'
        '            # model leading silence vs ~175 ms for "我无法获取。").  Only\n'
        '            # clauses with no internal terminal punctuation are eligible;\n'
        '            # the existing canonical candidates remain as fallbacks.\n'
        '            raw = self._tts_robust_clean_text(base, ensure_period=False)\n'
        '            if (\n'
        '                raw\n'
        '                and raw != clean\n'
        '                and len(raw) <= 120\n'
        '                and not re.search(r"[。！？!?\\r\\n]", raw)\n'
        '                and raw[-1] not in "，,、；;：:"\n'
        '            ):\n'
        '                add(raw)\n',
    )
    return src


def write_once(path: Path, data: bytes) -> None:
    if path.exists():
        assert path.read_bytes() == data, f"refusing to overwrite mismatched {path}"
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def main() -> None:
    base_files = snapshot(BASE_APP)
    assert tree_hash(base_files) == BASE_TREE, "Joint60 source drift"
    assert digest(base_files[TARGET]) == BASE_GW, "Joint60 gateway drift"
    base_cfg_bytes = BASE_CFG.read_bytes()
    assert digest(base_cfg_bytes) == BASE_CFG_SHA, "J60.json drift"

    old = base_files[TARGET].decode()
    new = patch_gateway(old)
    files = dict(base_files)
    files[TARGET] = new.encode()
    patch = "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile="apps/Joint60/" + TARGET,
            tofile="apps/Joint61/" + TARGET,
        )
    ).encode()

    cfg = json.loads(base_cfg_bytes)
    cfg["APP_VARIANT"] = "Joint61"
    cfg["TTS_RAW_FIRST"] = "1"
    cfg_bytes = (json.dumps(cfg, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()

    write_once(PATCH, patch)
    for name, data in sorted(files.items()):
        write_once(APP / name, data)
    write_once(CFG, cfg_bytes)
    print("wrote", PATCH.relative_to(ROOT), len(patch), "bytes")
    print("app Joint61 files", len(files), "tree", tree_hash(files))
    print("J61.json", digest(cfg_bytes))


if __name__ == "__main__":
    main()
