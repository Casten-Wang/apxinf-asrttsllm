"""Keep the real delta boundaries. Do not predict hypothetical audio or latency."""
from pathlib import Path as P
import sys,json,os,statistics
from unittest.mock import patch
sys.path.insert(0,str(P(__file__).resolve().parents[1]/'apps/Noise26/gateway'))
from clause_splitter import AdaptiveClauseSplitter

def play(r,first,soft,second):
    with patch.dict(os.environ,TTS_PROTECT_NUMBERS='1',CLAUSE_NEXT_SOFT_MIN_CHARS=str(soft)):
        s=AdaptiveClauseSplitter(3,first,8,48)
        out=[]
        tokens=[e['delta'] for t,e in r['events'] if e['type']=='llm_delta']
        for i,d in enumerate(tokens,1):
            if second:s.next_soft_min_chars=second if len(out)==1 else soft
            out.extend((i,str(c)) for c in s.feed(d))
        last=s.flush()
        if last:out.append((len(tokens),str(last)))
        return out

def run(path,controls):
    rows=[r for r in map(json.loads,path.read_text().splitlines()) if r['replies']==1 and not r['barge'] and r['metrics'].get('llm_generated') is not False]
    actual={r['id']:[e['text'] for t,e in r['events'] if e['type']=='tts_clause'] for r in rows}
    for first,soft,second in controls:
        pairs=[(r['id'],play(r,first,soft,second)) for r in rows]
        exact=sum([c for i,c in p]==actual[k] for k,p in pairs)
        c1=[p[0][0] for k,p in pairs if p];c2=[p[1][0]-p[0][0] for k,p in pairs if len(p)>1]
        print(path.parent.name,first,soft,second, 'exact',exact,len(rows),'clauses',sum(len(p) for k,p in pairs),'tokens',round(statistics.mean(c1),2),round(statistics.mean(c2),2),'second >=10',sum(v>=10 for v in c2),'short first',sum(len(p[0][1])<4 for k,p in pairs if p))
        if (first,soft,second)==(6,9,0):assert exact==len(rows)
        if (first,soft,second)==(5,9,6):
            for k,p in pairs:print(k,p[:2])
if __name__=='__main__':
    run(P('runs/warm17C-common/voice.jsonl'),[(6,9,0),(5,9,0),(5,9,6),(6,9,6),(7,9,6),(8,9,6)])
