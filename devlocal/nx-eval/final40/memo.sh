#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B tts/memo41/build.py
python3 -B -W error tts/memo41/test_memo41.py
if [[ ${1:-run} = run ]]; then
 for label in fitM41 memo41-turns memo41-recovery; do test ! -e "$label.log" && test ! -e "runs/$label" || exit 2;done
 ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e apps/Memo41 && test ! -e M41.json && test ! -e runs/fitM41 && test ! -e runs/memo41-turns && test ! -e runs/memo41-recovery && df -h .'
 ./nx.sh put apps/Memo41 M41.json
 shasum -a 256 M41.json F32.json guard.py B.env catalog.json voice.py paced14/voice.py meeting10/meeting_probe.py recovery.py apps/Memo41/{gateway/*.py,workers/*.py} | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c --quiet -'
 ./bench.sh M41 fitM41 all 'voice.py w00_weather w03_fruits n02_short_command n03_math_question w01_greet w_30s'
fi
python3 -B - <<'PY'
from matched import *
import re
root=P('runs/fitM41'); inv=json.loads((root/'invocation.json').read_bytes());cmd,=inv['commands']; assert cmd=='voice.py w00_weather w03_fruits n02_short_command n03_math_question w01_greet w_30s'
admit('M41',root.name,cmd.split()[1:]);cfg,files=identity(root,'M41');ref,orig=identity(P('runs/fitF32'),'F32')
assert {k for k in ref.keys()|cfg.keys() if ref.get(k)!=cfg.get(k)}=={'APP_VARIANT','QWEN3_ASR_PY_ROOT','TTS_MEMO41'} and cfg['TTS_MEMO41']=='1'
def common(g):return {k.replace('/Edge28/','/Memo41/'):v for k,v in g.items() if P(k).name not in ('session_orchestrator.py','qwen3_tts_server.py','memo41.py','F32.json','M41.json')}
assert common(files)==common(orig) and any(k.endswith('/workers/memo41.py') for k in files)
rows=list(map(json.loads,(root/'voice.jsonl').read_text().splitlines()));assert validate_rows(cmd,rows,{r['id']:r for r in json.loads(P('catalog.json').read_text())})==6
for a,b in zip(rows,map(json.loads,P('runs/fitF32/voice.jsonl').read_text().splitlines())):
 assert all(a[k]==b[k] for k in ('id','sha256','asr','reply'))
 t=[e for _,e in a['events'] if e['type']=='tts_clause'];assert t and not any(e['failed'] or e['tail_cut'] for e in t)
 assert all(len(e['memo41_sources'])==e['attempts'] and set(e['memo41_sources'])<={'miss','hit','bypass','unknown'} for e in t)
 print(a['id'],[e['memo41_sources'] for e in t]);assert (root/(a['tag']+'.wav')).read_bytes()==P('runs/fitF32',b['tag']+'.wav').read_bytes()
sizes=list(map(int,re.findall(r'resident_bytes=(\d+)',(root/'tts.log').read_text())));assert 0<max(sizes)<=1048576
PY
if [[ ${1:-run} != verify ]];then
 python3 -B -u paced14/run.py --arm M41:memo41:fitM41 turns --execute
 python3 -B -u matched.py --arm M41:memo41:fitM41 recovery --execute
fi
