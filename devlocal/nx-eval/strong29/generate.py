"""Prepare intact changed spans from archived tokens. Deduplicate identical conversations."""
import sys,json,os,hashlib
from pathlib import Path as P
from unittest.mock import patch
from difflib import unified_diff
sys.path.insert(0,str(P.cwd()))
from assemble_safe import assemble, write
file='gateway/clause_splitter.py'
old=P('apps/Edge28',file).read_text()
anchor='                if ch in self.STRONG_PUNCT and pos >= min_c:'
assert old.count(anchor)==1
new=old.replace(anchor,'''                early_stop = (self._emitted_count == 1 and ch in "。！？!?" and pos >= 5
                              and os.getenv("CLAUSE_SECOND_SENTENCE") == "1"
                              and sum("\\u4e00" <= c <= "\\u9fff" for c in self.buf[:idx]) >= 4)
                if early_stop or (ch in self.STRONG_PUNCT and pos >= min_c):''')
p=P('strong29/boundary.patch')
diff=''.join(unified_diff(old.splitlines(True),new.splitlines(True),'a/'+file,'b/'+file))
if not p.exists():p.write_text(diff)
assert p.read_text()==diff
assemble('Strong29','Edge28',[p]);write('S29','R28',APP_VARIANT='Strong29',CLAUSE_SECOND_SENTENCE=1)
sys.path.insert(0,str(P('apps/Strong29/gateway').resolve()))
from clause_splitter import AdaptiveClauseSplitter

def replay(row, flag):
    with patch.dict(os.environ,**json.loads(P('R28.json').read_text()),CLAUSE_SECOND_SENTENCE=str(flag),CLAUSE_SECOND_SOFT_MIN_CHARS='0'):
        s=AdaptiveClauseSplitter(3,6,8,48)
        out=[c for _,event in row['events'] if event['type']=='llm_delta' for c in s.feed(event['delta'])]
        tail=s.flush()
        if tail:out.append(tail)
        return out

def spans():
    pairs={};texts={}; seen={}
    for row in map(json.loads,P('runs/warm17C-common/voice.jsonl').read_text().splitlines()):
        a,b=[replay(row,v) for v in (0,1)]
        assert a[:1]==b[:1] and ''.join(a)==''.join(b)
        if a==b:continue
        a,b=a[1:],b[1:]
        while a and b and a[-1]==b[-1]: a.pop();b.pop()
        assert not any(x.needs_continuation for x in a+b)
        k=row['id'];joined=''.join(a)
        if joined in seen:
            pairs[seen[joined]]['ids'].append(k);continue
        seen[joined]=k
        pair=pairs[k]={'ids':[k]}
        for name,cs in ([('a',a),('b',b)] if len(pairs)%2 else [('b',b),('a',a)]):
            pair[name]=[]
            for i,c in enumerate(cs):
                key=f'{k}_{name}{i}';texts[key]=str(c);pair[name].append(key)
    assert len(pairs)==4
    return dict(pairs=pairs,texts=texts)
if __name__=='__main__':
    data=spans();path=P('strong29/plan.json')
    if not path.exists():path.write_text(json.dumps(data,ensure_ascii=False,indent=2))
    assert data==json.loads(path.read_text());print(data)
