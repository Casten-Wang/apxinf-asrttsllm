#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B -m unittest discover -s asr/trace30 -p 'test_*.py'
python3 -B - <<'PY'
from matched import *
import shutil
f=P('asr/trace30/trace30.patch');assert hashlib.sha256(f.read_bytes()).hexdigest()=='4e2b6dcac0ff43846a10fbd89ac4c3224c04b079f6d10fae0f4156b0c1c81c6f'
d=P('apps/Trace31');shutil.copytree('apps/Edge28',d,ignore=shutil.ignore_patterns('__pycache__'))
subprocess.run(['patch','-p1','-i',str(f.resolve())],cwd=d,check=True)
for p in d.rglob('*.py'):compile(p.read_bytes(),str(p),'exec')
cfg=json.loads(P('R28.json').read_bytes());cfg.update(APP_VARIANT='Trace31',ASR_REQUEST_TRACE30='1')
with open('Tr31.json','x') as out:json.dump(cfg,out,indent=2)
PY
ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e apps/Trace31 && test ! -e Tr31.json && test ! -e runs/trace31 && test ! -e asr/trace30/trace30.patch'
./nx.sh put Tr31.json apps/Trace31 asr/trace30/trace30.patch
shasum -a 256 Tr31.json asr/trace30/trace30.patch apps/Trace31/{gateway/session_orchestrator,workers/asr_worker}.py guard.py B.env voice.py paced14/voice.py | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c -'
./bench.sh Tr31 trace31 all 'paced14/voice.py w00_weather w03_fruits n02_short_command w_10s q_e08 w_30s p04_long_pause600 n06_open_pause1000'
python3 -B admission.py Tr31 trace31 w00_weather w03_fruits n02_short_command
python3 -B - <<'PY'
from matched import *
d=P('runs/trace31');cfg,files=identity(d,'Tr31');assert cfg['ASR_REQUEST_TRACE30']=='1'
rows=list(map(json.loads,(d/'voice.jsonl').read_text().splitlines()));c,=json.loads((d/'invocation.json').read_text())['commands'];assert c.startswith('paced14/')
assert validate_rows(c[len('paced14/'):],rows,{x['id']:x for x in json.loads(P('catalog.json').read_text())})==8
starts=list(map(json.loads,(d/'starts.jsonl').read_text().splitlines()));assert [x['tag'] for x in starts]==[x['tag'] for x in rows] and all(10000<t['temp_mC']<=75800 for t in starts)
PY
python3 -B asr/trace30/analyze.py runs/trace31 > reports/evidence/trace31.json
