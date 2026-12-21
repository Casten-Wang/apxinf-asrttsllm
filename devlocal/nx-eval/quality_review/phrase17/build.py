"""Build a single-file opt-in diff for the exact Interrupt baseline, then verify in an isolated copy."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import argparse
import difflib
import inspect
import re
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = ROOT / 'apps/Interrupt'
FILE = Path('gateway/clause_splitter.py')
PATCH = HERE / 'phrase17.patch'
BASE_SHA = 'b765ca699d96bb37bcae36bbdd1ba6f596ad283e60a9adc1f6c9b17196800d7e'
FLAG = 'CLAUSE_PHRASE17'


def _phrase17_first(self, legacy: int) -> int:
    """Only the first unpunctuated 3..6 hard cut. No access to prompt or history."""
    text = self.buf
    if not re.search(r'[\u3400-\u9fff]', text[:6]):
        return legacy
    # Keep the existing, more general numeric scanner authoritative on ASCII
    # expressions. Never replace a pending operator decision.
    if self._pending_cut or re.search(r'[A-Za-z0-9０-９+−%％￥¥$*/.>\-]', text[:7]):
        return legacy
    # Protect an observed numeral and measure, or an introduced short name.
    # Move left immediately when there is a usable prefix. If there is none,
    # allow at most two further characters, including the unit or name suffix.
    atom = (r'(?:负|第|百分之)?[〇零一二两三四五六七八九十百千万亿]+'
            r'(?:点[〇零一二两三四五六七八九]+)?'
            r'(?:小时|分钟|公斤|千米|公里|厘米|毫升|摄氏度|[年月日号时点分秒元块角岁次个本名人件台张条只位米度倍成])?')
    for m in re.finditer(atom, text[:10]):
        left, right = m.span()
        if left < 8 and (right > legacy or right == legacy == len(text)):
            if left >= 3:
                return min(left, legacy)
            if right == len(text) and right < 8:
                return -1
            return min(right, 8)
    for m in re.finditer(r'叫做|名叫|名为|称为|叫|姓|来自|位于|前往|[《“「『]', text[:7]):
        start = m.end()
        if text[start-1] not in '《“「『':
            if 3 <= start <= legacy < start + 3 and not re.search(r'[的在是和与有]', text[start:legacy]):
                return start
            continue
        if start <= legacy:
            end = next((i for i in range(start, min(len(text), 8)) if text[i] in '》”」』'), -1)
            if end >= 0:
                return end + 1
            if start > 3:
                return start - 1
            if len(text) < 8:
                return -1
            return 8
    # A multi-character delta is stronger evidence than an isolated Han
    # character. Prefer a known complete unit even if it ends at 7 or 8.
    # A lone final character at six may await exactly one nonempty delta.
    edges = [i for i in self.boundaries if i <= 8]
    prev = 0
    choices = []
    weak = self.DANGLING | set('不没能会可要想将已正再比跟到为所这那每第')
    for end in edges:
        width, prev = end - prev, end
        if end < 3 or text[end-1] in weak:
            continue
        if end < len(text) and text[end] in '的地得了们着过':
            continue
        if width >= 2:
            choices.append(end)
    if choices and choices[-1] >= 5:
        return choices[-1]
    if len(text) == 6 and legacy == 6 and 5 in edges:
        return -1
    if choices and (legacy not in edges or legacy <= 4 or legacy - 1 in edges):
        return choices[-1]
    # With a character stream, prefer the boundary before a new grammatical
    # group, or the end of a pair following a single initial pronoun.
    for end in reversed(edges):
        if 4 <= end < len(text) and text[end] in '是在把被让给从向但和与也就都还将能会':
            if text[end-1] not in weak:
                return end
    if (len(text) >= 7 and text[0] in '我你他她它请' and text[1] not in weak and 7 in edges
            and text[6] not in weak and all(i in edges for i in (4, 5, 6))):
        return 7
    return legacy


def generate():
    raw = (BASE / FILE).read_bytes()
    if sha256(raw).hexdigest() != BASE_SHA:
        raise ValueError('unexpected Interrupt splitter')
    src = raw.decode()
    anchor = 'class AdaptiveClauseSplitter:'
    point = '                    split_idx = max(cands) if cands else hard_c\n'
    if src.count(anchor) != 1 or src.count(point) != 1:
        raise ValueError('unexpected anchor')
    new = src.replace(anchor, inspect.getsource(_phrase17_first) + '\n\n' + anchor)
    new = new.replace(point, point + '''                    if (not self.first_emitted and not self.punct_only and self.avoid_dangling
                            and (min_c, hard_c) == (3, 6) and os.getenv("CLAUSE_PHRASE17") == "1"):
                        split_idx = _phrase17_first(self, split_idx)
''')
    compile(new, str(FILE), 'exec')
    return ''.join(difflib.unified_diff(src.splitlines(True), new.splitlines(True), 'a/'+str(FILE), 'b/'+str(FILE))), new


@contextmanager
def candidate():
    expected, source = generate()
    if PATCH.read_text() != expected:
        raise ValueError('patch differs from generator')
    with TemporaryDirectory(dir=HERE) as tmp:
        app = Path(tmp) / 'Phrase17'
        shutil.copytree(BASE, app, ignore=shutil.ignore_patterns('__pycache__', '*.orig'))
        p = subprocess.run(['patch', '-f', '-F', '0', '-p1'], input=expected, cwd=app, check=True, capture_output=True, text=True)
        if any(k in (p.stdout+p.stderr).lower() for k in ('offset', 'fuzz')):
            raise ValueError('inexact patch')
        if (app / FILE).read_text() != source:
            raise ValueError('incorrect output')
        for f in app.rglob('*'):
            if f.is_file() and f.relative_to(app) != FILE and f.read_bytes() != (BASE / f.relative_to(app)).read_bytes():
                raise ValueError(f)
            if f.suffix == '.py':
                compile(f.read_bytes(), str(f), 'exec')
        yield app


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--generate', action='store_true')
    ap.add_argument('--keep', action='store_true')
    args = ap.parse_args()
    if args.generate:
        PATCH.write_text(generate()[0])
    with candidate() as app:
        for f in (PATCH, app / FILE):
            print(f.name, sha256(f.read_bytes()).hexdigest())
        if args.keep:
            dest = HERE / 'Phrase17'
            if dest.exists() or dest.is_symlink():
                raise FileExistsError(dest)
            app.rename(dest)
            print(dest)
