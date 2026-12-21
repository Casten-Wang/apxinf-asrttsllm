"""Emit the separate Cap number-protection patch without editing an app tree."""
from pathlib import Path
from difflib import unified_diff
HERE=Path(__file__).resolve().parent
CAP=HERE.parents[1]/'apps/Cap'

def change(src,old,new):
    assert src.count(old)==1,old
    return src.replace(old,new)


def splitter(src):
    src=change(src,'        self.first_emitted = False','        self.first_emitted = False\n        self._pending_cut = 0')
    src=change(src,'        self.boundaries.clear()','        self.boundaries.clear()\n        self._pending_cut = 0')
    src=change(src,'    def _safe_cut(self, cut: int, minimum: int) -> int:',r'''    @staticmethod
    def _read_operators(text: str) -> str:
        # Only inline numeric operators. An asterisk or '>' at the start of a
        # Markdown line still introduces a list/quote. Never cross a newline.
        if os.getenv("TTS_PROTECT_NUMBERS") != "1" or not (">" in text or "*" in text):
            return text
        words = {">": "大于", ">=": "大于等于", "*": "乘以"}
        return re.sub(r"(?<=\d)([%％]?)[ \t]*(>=?|\*)[ \t]*(?=[+\-−]?\d)",
                      lambda m: m[1] + words[m[2]], text)

    def _safe_cut(self, cut: int, minimum: int) -> int:''')
    src=change(src,r'''        for match in re.finditer(r"[+\-−￥¥$]?[A-Za-z0-9０-９]+(?:[.:：,/\-][A-Za-z0-9０-９]+)*[%％℃]?|[+\-−￥¥$]", self.buf):''',r'''        # Keep operands together across streamed deltas, including a trailing
        # operator or horizontal space while the right operand is incomplete.
        if self._pending_cut:
            cut, self._pending_cut = self._pending_cut, 0
        token = r"[A-Za-z0-9０-９]+"
        join = r"(?:[.:：,/\-]|(?<=\d)[%％]?[ \t]*(?:>=?|\*)[ \t]*[+\-−]?(?=\d))"
        for match in re.finditer(rf"[+\-−￥¥$]?{token}(?:{join}{token})*[%％℃]?|[+\-−￥¥$]", self.buf):''')
    src=change(src,'''                right += 1
            if left < cut''',r'''                right += 1
            elif (left < cut and len(self.buf) - left <= 64
                  and (self.buf[right-1].isdigit() or self.buf[right-1] in "%％")
                  and right < len(self.buf)
                  and re.fullmatch(r"[ \t]*(?:(?:>=?|\*)[ \t]*[+\-−]?)?", self.buf[right:])):
                # Retry this exact cut when 5*8 vs closing emphasis 5** is clear.
                self._pending_cut = cut
                return -1
            if left < cut''')
    return change(src,'''    def _clean(text: str) -> str:
''','''    def _clean(text: str) -> str:
        text = AdaptiveClauseSplitter._read_operators(text)
''')


def gateway(src):
    src=change(src,'''        t = str(text)
        if not t:
            return t
        t = t.replace("\\ufffd", "，")''','''        t = str(text)
        if not t:
            return t
        if ">" in t or "*" in t:
            t = AdaptiveClauseSplitter._read_operators(t)
        t = t.replace("\\ufffd", "，")''')
    src=change(src,'''        t = str(text or "")
        if not t:
            return t
        t = t.replace("\\ufffd", "，")''','''        t = str(text or "")
        if not t:
            return t
        if ">" in t or "*" in t:
            t = AdaptiveClauseSplitter._read_operators(t)
        t = t.replace("\\ufffd", "，")''')
    return src

if __name__=='__main__':
    parts=[]
    for name,transform in [('gateway/clause_splitter.py',splitter),('gateway/session_orchestrator.py',gateway)]:
        src=(CAP/name).read_text();new=transform(src);compile(new,name,'exec')
        parts.extend(unified_diff(src.splitlines(True),new.splitlines(True),'a/'+name,'b/'+name))
    (HERE/'math.patch').write_text(''.join(parts))
