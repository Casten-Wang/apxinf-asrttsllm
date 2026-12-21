#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B tts/quote45/build.py
python3 -B -W error tts/quote45/test_quote.py
if [[ ${1:-run} = run ]];then
 for l in fitQ45 quote45-turns rbquote45;do test ! -e "$l.log" && test ! -e "runs/$l" || exit 2;done
 ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e Q45.json && test ! -e apps/Quote45 && test ! -e runs/fitQ45 && test ! -e runs/quote45-turns && test ! -e runs/rbquote45 && df -h .'
 ./nx.sh put Q45.json apps/Quote45
 shasum -a 256 guard.py B.env Q45.json F32.json apps/Quote45/{gateway/*.py,workers/*.py} voice.py paced14/voice.py catalog.json meeting10/meeting_probe.py readback/readback.py | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c --quiet -'
 ./bench.sh Q45 fitQ45 all 'voice.py w00_weather w03_fruits n02_short_command n03_math_question w01_greet w_30s'
fi
python3 -B - <<'PY'
from matched import *
root=P('runs/fitQ45');cmd,=json.loads((root/'invocation.json').read_bytes())['commands']; assert cmd=='voice.py w00_weather w03_fruits n02_short_command n03_math_question w01_greet w_30s'
admit('Q45',root.name,cmd.split()[1:]); cfg,files=identity(root,'Q45');ref,orig=identity(P('runs/fitF32'),'F32')
assert {k:v.replace('/Quote45/','/Edge28/') for k,v in cfg.items() if k not in ['CLAUSE_QUOTE_FIRST','APP_VARIANT']}=={k:v for k,v in ref.items() if k!='APP_VARIANT'}
assert cfg['CLAUSE_QUOTE_FIRST']=='1' and cfg['APP_VARIANT']=='Quote45'
def common(g):return {k.replace('/Quote45/','/Edge28/'):v for k,v in g.items() if P(k).name not in ('clause_splitter.py','F32.json','Q45.json')}
assert common(files)==common(orig)
rows=list(map(json.loads,(root/'voice.jsonl').read_text().splitlines()));assert validate_rows(cmd,rows,{r['id']:r for r in json.loads(P('catalog.json').read_text())})==6
for a,b in zip(rows,map(json.loads,P('runs/fitF32/voice.jsonl').read_text().splitlines())):
 assert all(a[k]==b[k] for k in ('id','sha256','asr','reply'))
 t=[e for _,e in a['events'] if e['type']=='tts_clause'];assert t and not any(e['failed'] or e['tail_cut'] for e in t)
 assert (root/(a['tag']+'.wav')).read_bytes()==P('runs/fitF32',b['tag']+'.wav').read_bytes()
PY
if [[ ${1:-run} != verify ]];then
 python3 -B -u paced14/run.py --arm Q45:quote45:fitQ45 turns --execute
 ./validation.sh rb rbquote45 quote45-turns
fi
