from pathlib import Path as P
import sys,json,random,re,os
from unittest.mock import patch
sys.path.insert(0,str(P(__file__).resolve().parents[2]))
from edge28.test_second import stream,load
base,trial=map(load,['Edge28','Quote45']);rng=random.Random(45)
def run(ds,on=True):
    with patch.dict(os.environ,CLAUSE_QUOTE_FIRST='0'):assert stream(base,ds,6)==stream(trial,ds,6)
    with patch.dict(os.environ,CLAUSE_QUOTE_FIRST=str(int(on))):return stream(trial,ds,6)
for text in ['第二步是“整理笔记”。','第一步是“重读”。','回答是“中国近代史”，再给我一个例子。','第二步是“整理笔记”，第四步是“检查作业”。','他说“再见”','第三步是“复习所学内容以巩固记忆”。','时间为“15:30”，零下-3.5℃。','他问“费用3.88元”，要回复吗？','名字叫“长名字没有引号的结尾所以很长也不会等下去','编号为“ABC-123”，请确认。']:
    for i in range(40):
        cuts=[0]+[n for n in range(1,len(text)) if not i or rng.random()<.45]+[len(text)];ds=[text[a:b] for a,b in zip(cuts,cuts[1:])];r=run(ds)
        assert ''.join(x[1] for x in r)==text,(ds,r)
        if text.startswith(('第二步是“整理','第一步是“重读','回答是“中国')):assert r[0][1].endswith(('”。','”，')),(ds,r)
        if '没有引号' in text:assert r[0][0]<=12
for s in ['请访问https://example.org/abc/123。','我喜欢吃苹果，价格为3.25元。','天气怎么样？','天气“123，零下5℃。','明天是2026-12-19。']:
    assert run(list(s))==run(list(s),False)
counts=[0,0,0]
for name in ['fitF32','cycle32-turns','warm17C-common','warm17C-hard','warm17C-turns']:
    for v in map(json.loads,P('runs',name,'voice.jsonl').read_text().splitlines()):
        ds=[e['delta'] for t,e in v['events'] if e['type']=='llm_delta'];a=run(ds,False);b=run(ds)
        if not ds:continue
        counts[0]+=1
        if a!=b:
            assert ''.join(x[1] for x in a)==''.join(x[1] for x in b),(a,b)
            print(name,v['id'],a[:2],b[:1]);counts[1]+=1;counts[2]+=len(a)-len(b)
assert counts[1] and counts[2]>0;print('replayed, changed, avoided clauses',counts)
