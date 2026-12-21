"""Build an independent, bounded quote-aware clause splitter from the F32 source."""
import hashlib,json,difflib
from pathlib import Path as P
src=P('apps/Edge28'); dst=P('apps/Quote45'); target=P('gateway/clause_splitter.py')
old=(src/target).read_text(); init='        self._url_notice = os.getenv("TTS_URL_NOTICE") == "1"';choose='            hard_c = max_c\n'
assert old.count(init)==old.count(choose)==1
insert=r'''            if self._quote_first and not self.first_emitted:
                # At most six extra Han characters after an opening quote near
                # the first cut. Stop deferring as soon as the pattern fails.
                quoted = re.match(r'^[\u3400-\u9fff]{2,6}“', self.buf)
                if quoted and quoted.end() <= max_c + 1:
                    rest = self.buf[quoted.end():]
                    if re.fullmatch(r'[\u3400-\u9fff]{0,6}”?', rest):
                        break
                    end = re.match(r'[\u3400-\u9fff]{1,6}”[。，？！、；]', rest)
                    if end:
                        split_idx = quoted.end() + end.end()

'''
new=old.replace(init,'        self._quote_first = os.getenv("CLAUSE_QUOTE_FIRST") == "1"\n'+init).replace(choose,insert+choose)
assert len(new)>len(old);compile(new,'clause_splitter.py','exec')
def save(p,b):
    if not p.exists():
        p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
    assert p.read_bytes()==b,p
for p in src.rglob('*'):
    if p.is_file() and '__pycache__' not in p.parts:
        rel=p.relative_to(src);save(dst/rel,new.encode() if rel==target else p.read_bytes())
save(P('tts/quote45/edge28.patch'),''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),'a/'+str(target),'b/'+str(target))).encode())
cfg=json.loads(P('F32.json').read_bytes());cfg.update(APP_VARIANT='Quote45',CLAUSE_QUOTE_FIRST='1');save(P('Q45.json'),(json.dumps(cfg,sort_keys=True,indent=2)+'\n').encode());print(hashlib.sha256(new.encode()).hexdigest())
