#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
for f in asr/noise22/test_varied.py llm/calc28/test_calc.py tts/url28/test_url.py edge28/test_second.py tts/edge29/test_compare.py; do python3 -B -W error "$f";done
python3 -B - <<'PY'
from matched import *
# Retain B's original prompt for factual dialogue, keep prompt-only KV and complete turns.
cfg=json.loads(P('E28.json').read_text()); cfg.update(GW_VOICE_BRIEF='0',EDGE_MODULATED_VOICE='1')
assert cfg['GW_SPEECH_STYLE']=='0' and cfg['APXINF_LLM_KV_PROMPT_ONLY']=='1' and cfg['APP_VARIANT']=='Edge28'
f=P('F32.json');s=json.dumps(cfg,indent=2,sort_keys=True)+'\n'
if not f.exists():f.write_text(s)
assert f.read_text()==s
for f in P('apps/Edge28').rglob('*.py'):compile(f.read_bytes(),str(f),'exec')
PY
ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e F32.json && test ! -e runs/fitF32 && df -h .'
./nx.sh put F32.json
shasum -a 256 apps/Edge28/gateway/{clause_splitter,session_orchestrator}.py apps/Edge28/workers/{qwen3_tts_server,asr_worker}.py F32.json guard.py B.env voice.py paced14/voice.py asr/noise22/varied.patch llm/calc28/calc.patch tts/url28/url.patch edge28/second.patch | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c -'
./bench.sh F32 fitF32 all 'voice.py w00_weather w03_fruits n02_short_command n03_math_question w01_greet w_30s'
python3 -B - <<'PY'
from matched import *
p=P('runs/fitF32');cmd,=json.loads((p/'invocation.json').read_text())['commands'];admit('F32',p.name,cmd.split()[1:]);identity(p,'F32')
rows=list(map(json.loads,(p/'voice.jsonl').read_text().splitlines()));assert validate_rows(cmd,rows,{r['id']:r for r in json.loads(P('catalog.json').read_text())})==6
for r in rows:
 c=[e for _,e in r['events'] if e['type']=='tts_clause']; print(r['id'],r['reply'],[(z['text'],z['failed']) for z in c]);assert c and not any(z['failed'] for z in c) and '\ufffd' not in r['reply']
 if r['id']=='n03_math_question':assert r['metrics']['reply_source']=='local_calculation' and not r['metrics']['llm_generated'] and r['reply']=='等于五百七十九。'
PY
python3 -B -u paced14/run.py --arm F32:cycle32:fitF32 turns common hard --execute
python3 -B -u matched.py --arm F32:cycle32:fitF32 recovery wire --execute
python3 -B -u meeting10/run.py F32 fitF32 meeting32F --execute
python3 -B -u paced14/run.py --arm F32:cycle32:fitF32 barge controls --execute
./validation.sh rb rb32F cycle32-turns cycle32-common cycle32-hard cycle32-controls
