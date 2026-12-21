"""Check real stream boundaries, clause text, and optional second soft split."""
import importlib.util, os, json, statistics
from unittest.mock import patch
from pathlib import Path as P

def load(app):
    spec=importlib.util.spec_from_file_location(app, P('apps',app,'gateway/clause_splitter.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.AdaptiveClauseSplitter

def stream(arm,deltas,value='0',url='1'):
    with patch.dict(os.environ,CLAUSE_SECOND_SOFT_MIN_CHARS=str(value),TTS_URL_NOTICE=url,CLAUSE_NEXT_SOFT_MIN_CHARS='9',TTS_PROTECT_NUMBERS='1'):
        s=arm(3,6,8,48);out=[]
        for i,d in enumerate(deltas,1):
            out.extend((i,str(c),c.needs_continuation) for c in s.feed(d))
        c=s.flush()
        if c:out.append((len(deltas),str(c),c.needs_continuation))
        assert not s.flush()
        return out

def main():
    assert __debug__
    base,trial=map(load,['Correct28','Edge28'])
    middle='再来一句话，';text='你好，'+middle+middle+'还是要继续说下去。'
    for ds in ([text],list(text),['，，，',text]):
        cases=stream(trial,ds,6)
        assert [x[1] for x in cases]==['你好，',middle,middle+'还是要继续说下去。'], cases
        for v in ['0','-1','invalid','']:
            assert stream(trial,ds,v)==stream(base,ds)
    assert stream(trial,['https://abc.org。'+middle+middle],6)[1][1]==middle
    for t in ['你好，当前时间是15:30，下午再见。','你好，气温大约是-12.5℃，今天很冷。']:
        assert ''.join(v[1] for v in stream(trial,list(t),6))==t
    gaps=[[],[]];ids=[];counts=[0,0]
    for r in map(json.loads,P('runs/warm17C-common/voice.jsonl').read_text().splitlines()):
        ds=[e['delta'] for _,e in r['events'] if e['type']=='llm_delta']
        a=stream(base,ds); b=stream(trial,ds,6)
        assert a==stream(trial,ds)
        assert a[:1]==b[:1] and ''.join(v[1] for v in a)==''.join(v[1] for v in b),r['id']
        if r['metrics'].get('llm_generated') is False:continue
        if a!=b:ids.append(r['id']); print(r['id'],a[1],b[1])
        for i,data in enumerate([a,b]):
            counts[i]+=len(data)
            if len(data)>1:gaps[i].append(data[1][0]-data[0][0])
    print('clauses',counts,'deltas before #2',[(len(g),statistics.mean(g)) for g in gaps]);assert ids
if __name__=='__main__':main()
