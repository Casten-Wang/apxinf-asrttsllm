"""Print summary counts. An accepted endpoint is not proof of ASR text or a reply."""
import json
from pathlib import Path
here=Path(__file__).resolve().parent
rows=list(map(json.loads,(here/'results.jsonl').read_text().splitlines()))
print('group n changed | none multi early pending spec single_near_end | base then on | paired count median max')
for k,s in json.loads((here/'summary.json').read_text())['summary'].items():
    print(k,s['n'],s['changed'],[list(s[a].values()) for a in ('base','on')],s['paired_single_delta_ms'])
for r in rows:
    a,b=[[e['ms'] for e in r[k]['ends'] if e['accepted']] for k in ('base','on')]
    if a!=b and r['group'] in ('base','hard','extra','pause','noise27','two_turns','other_tails','target','clean10'):
        print(r['group'],r['id'],r['tier'],r['ms'],a,b)
