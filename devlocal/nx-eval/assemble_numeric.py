"""Protect contiguous numbers and identifiers on every TTS path, including retries."""
from assemble_safe import assemble,write,Path
from difflib import unified_diff

def change(path,s):
    if path.endswith('clause_splitter.py'):
        # Keep incomplete tokens until a delimiter or flush. Bound added latency for pathological strings.
        return s.replace('    def feed(self, delta:',r'''    def _safe_cut(self, cut: int, minimum: int) -> int:
        # A delta may end just after the ':' of a time, the sign of a
        # temperature, or the first digit of a decimal. Wait for lookahead.
        for match in re.finditer(r"[+\-−￥¥$]?[A-Za-z0-9０-９]+(?:[.:：,/\-][A-Za-z0-9０-９]+)*[%％℃]?|[+\-−￥¥$]", self.buf):
            left, right = match.span()
            if right < len(self.buf) and self.buf[right] in '.:：,/-' and right+1 == len(self.buf):
                right += 1
            if left < cut and (cut < right or cut == right == len(self.buf)):
                if left >= minimum:
                    return left
                if right-left > 64:
                    return cut
                return right if right < len(self.buf) else -1
        return cut

    def feed(self, delta:''').replace('            raw_chunk = self.buf[:split_idx]', '''            if os.getenv("TTS_PROTECT_NUMBERS") == "1":
                split_idx = self._safe_cut(split_idx, min_c)
                if split_idx <= 0:
                    break
            raw_chunk = self.buf[:split_idx]''')
    old=r'''        t = re.sub(r"^\s*(?:[-*•·]|\d+\s*[\.、)）])\s*", "", t)'''
    assert old in s
    s=s.replace(old,r'''        if os.getenv("TTS_PROTECT_NUMBERS") == "1":
            # A leading decimal or minus sign is content, not a list marker.
            t = re.sub(r"^\s*(?:[-*•·](?!\d|\.\d)|\d+\s*(?:\.(?!\d)|[、)）]))\s*", "", t)
        else:
    '''+old)
    old=r'''        t = re.sub(r"(^|[，,、；;：:。！？!?])\s*[-•·]+\s*", r"\1", t)'''
    assert old in s
    s=s.replace(old,r'''        if os.getenv("TTS_PROTECT_NUMBERS") == "1":
            t = re.sub(r"(^|[，,、；;：:。！？!?])\s*[-•·]+(?!\d|\.\d)\s*", r"\1", t)
        else:
    '''+old)
    # Numeric punctuation is meaningful, even in the last-resort fallback.
    return s.replace('                if plain:\n                    add(plain',r'''                if plain and not (os.getenv("TTS_PROTECT_NUMBERS") == "1" and re.search(r"\d", core)):
                    add(plain''')

if __name__=='__main__':
    text=''
    for f in ['gateway/session_orchestrator.py','gateway/clause_splitter.py']:
        orig=(Path('apps/V')/f).read_text();s=change(f,orig);assert s!=orig
        text+=''.join(unified_diff(orig.splitlines(True),s.splitlines(True),'a/'+f,'b/'+f))
    patch=Path('tts/extra/numeric.patch')
    if patch.exists():assert patch.read_text()==text
    else:patch.write_text(text)
    assemble('W','V',[str(patch)])
    write('W23','V23',APP_VARIANT='W',TTS_PROTECT_NUMBERS=1)
