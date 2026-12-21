#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B -m unittest discover -s llm/update42 -p 'test_*.py'
if [[ ${1:-run} = run ]];then
 test ! -e fix42LLM.log && test ! -e runs/fix42LLM
 cmd=$(python3 -B llm/update42/probe.py --command)
 echo "$cmd"
 ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e runs/fix42LLM && test ! -e llm/update42 && df -h .'
 ./nx.sh put llm/update42
 shasum -a 256 llm/update42/*.{py,json} F32.json guard.py B.env llm/common.py apps/Edge28/gateway/session_orchestrator.py | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c -'
 ./bench.sh F32 fix42LLM llm "$cmd"
fi
python3 -B llm/update42/probe.py --verify runs/fix42LLM
python3 -B - <<'PY'
from matched import *
d=P('runs/fix42LLM');assert identity(d,'F32')==identity(P('runs/llm33F'),'F32')
s=summarize(d);assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['extra_swap_MiB']<32 and s['min_available_MiB']>5000 and "reaped ['llm', 'probe']" in P('fix42LLM.log').read_text()
PY
