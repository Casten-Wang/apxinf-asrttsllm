"""Emit the second clause as soon as a qualifying sentence boundary arrives."""
import sys,json,os
from unittest.mock import patch
from pathlib import Path as P
from difflib import unified_diff
sys.path.insert(0,str(P.cwd()))
from assemble_safe import assemble,write
from edge28.test_second import load,stream

def build():
    file='gateway/clause_splitter.py';old=P('apps/Strong29',file).read_text()
    new=old.replace('        self._emitted_count = 0','        self._emitted_count = 0\n        self._second_sentence = os.getenv("CLAUSE_SECOND_SENTENCE") == "1"').replace('            if len(self.buf) < eff_min:', '''            early_sentence = self._emitted_count == 1 and self._second_sentence
            if early_sentence:
                eff_min = min(eff_min, 5)
            if len(self.buf) < eff_min:''').replace('early_stop = (self._emitted_count == 1 and ch','early_stop = (early_sentence and ch').replace('                              and os.getenv("CLAUSE_SECOND_SENTENCE") == "1"\n','')
    assert new.count('early_sentence')==3
    p=P('strong29/early.patch');diff=''.join(unified_diff(old.splitlines(True),new.splitlines(True),'a/'+file,'b/'+file))
    if not p.exists():p.write_text(diff)
    assert p.read_text()==diff
    assemble('Early30','Strong29',[p]);write('S30','S29',APP_VARIANT='Early30')

def test():
    base,old,new=map(load,['Edge28','Strong29','Early30'])
    def run(arm,ds,on='1'):
        with patch.dict(os.environ,CLAUSE_SECOND_SENTENCE=on):return stream(arm,ds)
    for end in '。！？!?':
        ds=['你好，','让人','动容',end,'接下','来说','四个字！','一二三四。','最后一句。']
        a=run(new,ds);assert a[1]==(4,'让人动容'+end,False),a
        assert a[2][1]=='接下来说四个字！' and a[3][1]=='一二三四。最后一句。',a
        assert run(new,ds,'0')==run(base,ds)
    for middle in ['明白了。','测试？','甲12。','好啊！','很好，','甲乙丙丁，','计算3.5','预计14:30','\n**文字**','https://example.cn/','😀😀😀😀。','只有三a？']:
        ds=list('你好，'+middle+'我需要再想一想哦。');assert run(base,ds)==run(new,ds),middle
    changed={};total=0
    for label in ['warm17C-common','meeting16C','warm18B-turns']:
        for row in map(json.loads,P('runs',label,'voice.jsonl').read_text().splitlines()):
            total+=1;ds=[e['delta'] for _,e in row['events'] if e['type']=='llm_delta'];a,b,c=(run(arm,ds) for arm in (base,old,new))
            assert a==run(new,ds,'0') and a[:1]==c[:1]
            source=''.join(z[1] for z in a);result=''.join(z[1] for z in c)
            if source!=result:
                # These numbered lists move a newline to a clause boundary.
                # _clean strips only the resulting leading space here.
                assert label=='warm18B-turns' and row['id'] in {'s2_t02','s2_t06','s2_t11'}
                assert source.replace('。\n第二步：','。第二步：').replace('。\n第三步：','。第三步：')==result
            assert [z[1:] for z in c]==[z[1:] for z in b],row['id']
            if b!=c:
                assert b[1][0]>c[1][0]
                changed[label+'/'+row['id']]=[a[1],b[1],c[1]]
    print(total,len(changed));print(json.dumps(changed,ensure_ascii=False))
    assert changed
if __name__=='__main__':
    assert __debug__;build();test()
