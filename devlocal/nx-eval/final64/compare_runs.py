#!/usr/bin/env python3
import json,sys,statistics
from pathlib import Path
a,b=sys.argv[1],sys.argv[2]
ra=[json.loads(l) for l in Path(a).read_text().splitlines()]
rb=[json.loads(l) for l in Path(b).read_text().splitlines()]
print('rows',len(ra),len(rb))
for field in ('asr','reply'):
 diff=[(x['id'],x.get(field),y.get(field)) for x,y in zip(ra,rb) if x.get(field)!=y.get(field)]
 print(field,'diff',len(diff),diff[:10])
# clause texts
def clauses(r): return [(e.get('clause_idx'),e.get('text')) for _,e in r['events'] if e.get('type')=='tts_clause']
diffc=[(x['id'],clauses(x),clauses(y)) for x,y in zip(ra,rb) if clauses(x)!=clauses(y)]
print('clauses diff',len(diffc), [d[0] for d in diffc][:10])
