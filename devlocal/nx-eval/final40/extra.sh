#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ${1:-run} == run ]]; then
  for label in wide41B-extra wide41F-extra rbwide41;do test ! -e "$label.log" && test ! -e "runs/$label" || exit 2;done
  shasum -a 256 B.env F32.json guard.py catalog.json voice.py paced14/voice.py meeting10/meeting_probe.py readback/readback.py | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e runs/wide41B-extra && test ! -e runs/wide41F-extra && test ! -e runs/rbwide41 && sha256sum -c - && df -h .'
  python3 -B - <<'PY'
from matched import *
c={r['id']:r for r in json.loads(P('catalog.json').read_bytes())};p,_=voice_report.selections(c)
assert len(set(p['extra']))==len(p['extra'])==87 and not set(p['hard']) & set(p['extra'])
assert len(set(p['degraded']))==99 and set(p['degraded'])==set(p['extra'])|set(voice_report.MIX)
print('source recordings',len(set(c[i]['ref'] for i in p['extra'])), 'inputs',len(p['extra']))
PY
  python3 -B -u paced14/run.py --arm B:wide41B:fitB03 --arm F32:wide41F:fitF32 extra --execute
  ./validation.sh rb rbwide41 wide41B-extra wide41F-extra
fi
python3 -B - <<'PY'
from integration32.snapshot import snapshot,P
snapshot(P('reports/wide41'),{'extra':{'B':'wide41B','F32':'wide41F'}},['rbwide41'],False)
PY
python3 -B integration32/recognition35.py reports/wide41 reports/wide41ASR
python3 -B integration32/pairs33.py reports/wide41 reports/wide41Pairs F32
python3 -B final40/sensitivity.py reports/wide41 reports/wide41Sensitivity
