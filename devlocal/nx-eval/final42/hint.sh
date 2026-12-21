#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B tts/hint42/build.py
python3 -B -W error tts/hint42/test_hint42.py
python3 -B tts/hint42/check_archive.py
if [[ ${1:-run} = run ]]; then
 for label in fitH42 hint42-turns hint42-recovery; do test ! -e "$label.log" && test ! -e "runs/$label" || exit 2;done
 ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e apps/Hint42 && test ! -e H42.json && test ! -e runs/fitH42 && test ! -e runs/hint42-turns && test ! -e runs/hint42-recovery && df -h .'
 ./nx.sh put apps/Hint42 H42.json
 shasum -a 256 H42.json F32.json guard.py B.env catalog.json voice.py paced14/voice.py meeting10/meeting_probe.py recovery.py apps/Hint42/{gateway/*.py,workers/*.py} | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c --quiet -'
 ./bench.sh H42 fitH42 all 'voice.py w00_weather w03_fruits n02_short_command n03_math_question w01_greet w_30s'
fi
python3 -B - <<'PY'
from matched import *
import re
root=P('runs/fitH42'); inv=json.loads((root/'invocation.json').read_bytes());cmd,=inv['commands']; assert cmd=='voice.py w00_weather w03_fruits n02_short_command n03_math_question w01_greet w_30s'
admit('H42',root.name,cmd.split()[1:]);cfg,files=identity(root,'H42');ref,orig=identity(P('runs/fitF32'),'F32')
assert {k for k in ref.keys()|cfg.keys() if ref.get(k)!=cfg.get(k)}=={'APP_VARIANT','QWEN3_ASR_PY_ROOT','TTS_HINT42'} and cfg['TTS_HINT42']=='1'
def common(g):return {k.replace('/Edge28/','/Hint42/'):v for k,v in g.items() if P(k).name not in ('session_orchestrator.py','hint42.py','F32.json','H42.json')}
assert common(files)==common(orig) and any(k.endswith('/gateway/hint42.py') for k in files)
rows=list(map(json.loads,(root/'voice.jsonl').read_text().splitlines()));assert validate_rows(cmd,rows,{r['id']:r for r in json.loads(P('catalog.json').read_text())})==6
for a,b in zip(rows,map(json.loads,P('runs/fitF32/voice.jsonl').read_text().splitlines())):
 assert all(a[k]==b[k] for k in ('id','sha256','asr','reply'))
 t=[e for _,e in a['events'] if e['type']=='tts_clause'];assert t and not any(e['failed'] or e['tail_cut'] for e in t)
 assert all(e.get('hint42',{}).get('state') in ('cold','bypass') for e in t), t
 print(a['id'],[e['hint42'] for e in t]);assert (root/(a['tag']+'.wav')).read_bytes()==P('runs/fitF32',b['tag']+'.wav').read_bytes()
PY
if [[ ${1:-run} != verify ]];then
 python3 -B -u paced14/run.py --arm H42:hint42:fitH42 turns --execute
 python3 -B -u matched.py --arm H42:hint42:fitH42 recovery --execute
fi
