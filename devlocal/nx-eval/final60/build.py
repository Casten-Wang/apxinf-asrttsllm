"""Offline builder for the narrow, env-gated fast onset-confirmation candidate.

Base: apps/Joint59 + J59.json (byte pinned). Writes final60/fast_onset.patch,
apps/Joint60 and J60.json. Never touches existing apps/configs/reports.
Refuses to overwrite existing outputs unless they already match byte for byte.
"""
from __future__ import annotations

import difflib
import json
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE_APP = ROOT / "apps/Joint59"
BASE_CFG = ROOT / "J59.json"
APP = ROOT / "apps/Joint60"
CFG = ROOT / "J60.json"
PATCH = Path(__file__).resolve().with_name("fast_onset.patch")
TARGET = "gateway/session_orchestrator.py"

BASE_TREE = "4a5ad56141ff08f9bd63687ce4854020122b198e62d0e8cf95609b37ba57ea41"
BASE_GW = "c8ed93f944d4df3aa2b244df4cc4590e2af07e4e9104e31f1e88131c43bbba3f"
BASE_CFG_SHA = "c831676f38243d428adc4cbc9b00f42c9d8f048b1c0b212bcdf32f21a8ae88a3"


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
        '        completion = os.environ.get("TTS_COMPLETION_V1") == "1"\n',
        '        completion = os.environ.get("TTS_COMPLETION_V1") == "1"\n'
        '        # TTS_FAST_ONSET: release an already-buffered onset once two\n'
        '        # active 5 ms windows occur within the last 100 ms, instead of\n'
        '        # waiting for the 4-of-last-10 (20 ms / 50 ms) gate. Emitted\n'
        '        # PCM bytes and trimming are unchanged; only yield time moves.\n'
        '        # An isolated click never confirms (all-silent/click-only\n'
        '        # clauses still abort/retry exactly as in the base).\n'
        '        fast_onset = os.getenv("TTS_FAST_ONSET") == "1"\n',
    )
    inject(
        '                            if confirm_onset and not confirmed:\n'
        '                                checked_windows += 1\n'
        '                                onset_windows.append(act)\n'
        '                                if len(onset_windows) > 10:\n'
        '                                    onset_windows.pop(0)\n'
        '                                confirmed = sum(onset_windows) >= 4\n',
        '                            if confirm_onset and not confirmed:\n'
        '                                checked_windows += 1\n'
        '                                onset_windows.append(act)\n'
        '                                keep = 20 if fast_onset else 10\n'
        '                                while len(onset_windows) > keep:\n'
        '                                    onset_windows.pop(0)\n'
        '                                confirmed = sum(onset_windows[-10:]) >= 4\n'
        '                                if fast_onset and not confirmed and act:\n'
        '                                    confirmed = sum(onset_windows[-20:]) >= 2\n',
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
    assert tree_hash(base_files) == BASE_TREE, "Joint59 source drift"
    assert digest(base_files[TARGET]) == BASE_GW, "Joint59 gateway drift"
    base_cfg_bytes = BASE_CFG.read_bytes()
    assert digest(base_cfg_bytes) == BASE_CFG_SHA, "J59.json drift"

    old = base_files[TARGET].decode()
    new = patch_gateway(old)
    files = dict(base_files)
    files[TARGET] = new.encode()
    patch = "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile="apps/Joint59/" + TARGET,
            tofile="apps/Joint60/" + TARGET,
        )
    ).encode()

    cfg = json.loads(base_cfg_bytes)
    cfg["APP_VARIANT"] = "Joint60"
    cfg["TTS_FAST_ONSET"] = "1"
    cfg_bytes = (json.dumps(cfg, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()

    write_once(PATCH, patch)
    for name, data in sorted(files.items()):
        write_once(APP / name, data)
    write_once(CFG, cfg_bytes)
    print("wrote", PATCH.relative_to(ROOT), len(patch), "bytes")
    print("app Joint60 files", len(files), "tree", tree_hash(files))
    print("J60.json", digest(cfg_bytes))


if __name__ == "__main__":
    main()
