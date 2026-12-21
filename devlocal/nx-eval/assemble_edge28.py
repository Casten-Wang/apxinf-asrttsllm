"""Rebuild the isolated correct-only and shorter second clause trial arms."""
from assemble_safe import assemble, write, Path
from difflib import unified_diff

def build():
    base = ['llm/calc28/calc.patch','tts/url28/url.patch']
    assemble('Correct28','Noise26',base)
    path='gateway/clause_splitter.py'
    old=(Path('apps/Correct28') / path).read_text()
    new=old.replace('        self.first_emitted = False','''        self.first_emitted = False
        self._emitted_count = 0
        try:
            self._second_soft_min = int(os.getenv("CLAUSE_SECOND_SOFT_MIN_CHARS", "0"))
        except ValueError:
            self._second_soft_min = 0''')
    assert old.count('self.first_emitted = True') == 2
    new=''.join((line + line[:len(line)-len(line.lstrip())]+'self._emitted_count += 1\n') if 'self.first_emitted = True' in line else line for line in new.splitlines(True))
    new=new.replace('            eff_min = min(min_c, soft_min)', '''            # Count emitted clauses, including notices, not delta or punctuation count.
            if self._emitted_count == 1 and self._second_soft_min > 0:
                soft_min = self._second_soft_min
            eff_min = min(min_c, soft_min)''')
    delta=''.join(unified_diff(old.splitlines(True),new.splitlines(True),'a/'+path,'b/'+path))
    patch=Path('edge28/second.patch')
    if not patch.exists():patch.write_text(delta)
    assert patch.read_text()==delta
    assemble('Edge28','Correct28',[patch])
    write('R28','C11',APP_VARIANT='Edge28',GW_LOCAL_CALC=1,TTS_URL_NOTICE=1)
    write('E28','R28',CLAUSE_SECOND_SOFT_MIN_CHARS=6)
if __name__ == '__main__':build()
