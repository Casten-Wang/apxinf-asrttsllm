#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B - <<'PY'
from matched import *
import itertools
labels=['repeat32'+v+'-repeat-'+str(i) for v,i in itertools.product('BF',[1,2,3])]
for label in labels:assert not P(label+'.log').exists() and not P('runs',label).exists()
subprocess.run(['ssh','nx','cd ~/apxopt/results/nx_eval_953de4 && '+' && '.join('test ! -e runs/'+k for k in labels)],check=True)
PY
shasum -a 256 guard.py B.env F32.json voice.py paced14/voice.py meeting10/meeting_probe.py catalog.json | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c -'
python3 -B -u paced14/run.py --arm B:repeat32B:fitB03 repeat-1 --execute
python3 -B - <<'PY'
from matched import *
d=P('runs/fitF32');cmd,=json.loads((d/'invocation.json').read_text())['commands'];admit('F32',d.name,cmd.split()[1:]);identity(d,'F32')
rows=list(map(json.loads,(d/'voice.jsonl').read_text().splitlines()));assert validate_rows(cmd,rows,{v['id']:v for v in json.loads(P('catalog.json').read_text())})==6
for r in rows:
 c=[e for _,e in r['events'] if e['type']=='tts_clause'];assert c and not any(z['failed'] for z in c) and '\ufffd' not in r['reply']
 if r['id']=='n03_math_question':assert r['metrics']['reply_source']=='local_calculation' and not r['metrics']['llm_generated'] and r['reply']=='等于五百七十九。'
PY
python3 -B -u paced14/run.py --arm B:repeat32B:fitB03 --arm F32:repeat32F:fitF32 repeat-1 repeat-2 repeat-3 --execute
python3 -B integration32/snapshot.py reports/repeat33 repeat-1=B,F32 repeat-2=B,F32 repeat-3=B,F32
python3 -B integration32/pairs33.py reports/repeat33 reports/repeatPairs33 F32
