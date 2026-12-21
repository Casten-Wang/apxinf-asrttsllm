#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash integration32/models33.sh llm verify
if [[ ${1:-run} = run ]];then
  test ! -e runs/llm40off && test ! -e llm40off.log || exit 2
  python3 -B - <<'PY'
from matched import *
cfg=json.loads(P('F32.json').read_text());assert cfg['APXINF_LLM_KV_REUSE']=='1';cfg['APXINF_LLM_KV_REUSE']='0'
with P('Off40.json').open('x') as f:f.write(json.dumps(cfg,indent=2,sort_keys=True)+'\n')
PY
  ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e Off40.json && test ! -e runs/llm40off && df -h .'
  ./nx.sh put Off40.json
  shasum -a 256 Off40.json F32.json guard.py B.env llm/common.py | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c -'
  ./bench.sh Off40 llm40off llm 'llm/common.py'
fi
python3 -B - <<'PY'
from matched import *
d=P('runs/llm40off');a,b=[identity(path,arm) for path,arm in ((d,'Off40'),(P('runs/llm33F'),'F32'))]
assert a[0] | {'APXINF_LLM_KV_REUSE':'1'} == b[0] and a[0]['APXINF_LLM_KV_REUSE']=='0'
assert [{k:v for k,v in obj[1].items() if not k.endswith(('/Off40.json','/F32.json'))} for obj in (a,b)][0]=={k:v for k,v in b[1].items() if not k.endswith('/F32.json')}
inv=json.loads((d/'invocation.json').read_text());assert (inv['arm'],inv['parts'],inv['commands'])==('Off40','llm',['llm/common.py'])
assert json.loads((d/'sha.json').read_text())[str(P(inv['app']).parents[1]/'llm/common.py')]==hashlib.sha256(P('llm/common.py').read_bytes()).hexdigest()
s=summarize(d);assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['extra_swap_MiB']<32 and s['min_available_MiB']>5000 and "reaped ['llm', 'probe']" in P('llm40off.log').read_text()
print('OFF',s['min_available_MiB'],s['peak_C'])
PY
test ! -e reports/kv40
python3 -B llm/fixed_report.py runs/llmA runs/llmB runs/llm40off runs/llm33F --out reports/kv40
grep 'llm40off → llm33F\|^| llm40off |\|^| llm33F |' reports/kv40/report.md | head -12
