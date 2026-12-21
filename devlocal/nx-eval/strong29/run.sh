#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B strong29/generate.py
ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e strong29 && test ! -e runs/strong29C && test ! -e runs/rbStrong29'
./nx.sh put strong29/probe.py strong29/plan.json
shasum -a 256 strong29/{probe.py,plan.json} tts/{thermal,clause_eval,tts_probe}.py C11.json guard.py | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c -'
./bench.sh C11 strong29C tts 'strong29/probe.py'
python3 -B - <<'PY'
from matrix17 import *
d=P('runs/strong29C');r=matched.summarize(d)
assert r['exit_ok'] and not r['safety_stop'] and r['min_available_MiB']>6500 and r['extra_swap_MiB']<32 and r['peak_C']<84
assert "reaped ['tts', 'probe']" in P('strong29C.log').read_text()
assert (d/'plan.json').read_bytes()==P('strong29/plan.json').read_bytes()
assert len(cmp.LOAD(d/'results.json')['rows'])==14
PY
./validation.sh rb rbStrong29 strong29C
