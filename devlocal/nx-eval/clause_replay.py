"""Compare first boundaries on saved streaming deltas. No inference latency extrapolation."""
import sys,os,json,statistics,re,hashlib
from pathlib import Path as P
sys.path.insert(0,'apps/Cap/gateway')
from clause_splitter import AdaptiveClauseSplitter

def replay(events,n,m):
    splitter=AdaptiveClauseSplitter(first_min_chars=m,first_max_chars=n,next_min_chars=8,next_max_chars=48)
    clauses=[]
    for step,delta in enumerate(events,1):
        clauses.extend((step,x,x.needs_continuation) for x in splitter.feed(delta))
    rest=splitter.flush()
    if rest:clauses.append((len(events),rest,False))
    def only(x):return re.sub(r'[\W_]+','',x)
    assert only(''.join(events))==only(''.join(x[1] for x in clauses))
    return clauses
if __name__=='__main__':
    os.environ.update(TTS_PROTECT_NUMBERS='1',CLAUSE_NEXT_SOFT_MIN_CHARS='9')
    unique={};sources={}
    for label in ['fitZP04','devMK','devZ23','devP','devJS23','devJ','devB']:
        p=P('runs',label,'voice.jsonl');sources[label]=hashlib.sha256(p.read_bytes()).hexdigest()
        for r in map(json.loads,p.read_text().splitlines()):
            chunks=[e['delta'] for t,e in r['events'] if e['type']=='llm_delta']
            if not chunks or ''.join(chunks)!=r['reply'] or r['group']=='interrupt' or r.get('multi_epoch') or len({t[1] for t in r['timeline']})>1 or '�' in r['reply']:continue
            unique.setdefault(r['reply'],chunks)
    result={};base=None
    for n,m in [(6,3),(8,3),(10,3),(12,3),(14,3),(12,5),(16,5),(20,5)]:
        cases=[replay(ev,n,m) for ev in unique.values()];steps=[c[0][0] for c in cases];base=base or steps
        metrics=dict(n=len(cases),hard_first=sum(c[0][2] and len(c)>1 for c in cases),all_clauses=sum(map(len,cases)),small_first=sum(len(c[0][1])<=4 and len(c)>1 for c in cases),added_deltas=sum(b-a for a,b in zip(base,steps))/len(base))
        print(n,m,metrics); result[f'{n}x{m}']=dict(metrics=metrics,clauses=cases)
    P('reports/evidence/boundaries09.json').write_text(json.dumps(dict(inputs=sources,deltas=unique,result=result),ensure_ascii=False,indent=1))
