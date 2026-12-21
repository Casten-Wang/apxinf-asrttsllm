#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B assemble_edge28.py
python3 -B -W error edge28/test_second.py
assets=(apps/Edge28 R28.json E28.json edge28/second.patch llm/calc28/calc.patch tts/url28/url.patch)
ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e apps/Edge28 && test ! -e R28.json && test ! -e E28.json && test ! -e runs/fitR28 && test ! -e runs/fitE28 && df -h .'
./nx.sh put "${assets[@]}"
shasum -a 256 "${assets[@]:1}" apps/Edge28/gateway/{clause_splitter,session_orchestrator}.py B.env guard.py voice.py paced14/voice.py | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c -'
for a in R28 E28;do
    ./bench.sh "$a" "fit$a" all 'voice.py w00_weather w03_fruits n02_short_command n03_math_question w01_greet w06_long_input w_2s p04_long_pause600'
    python3 -B - "$a" <<'PY'
from matched import *
arm=sys.argv[1]; label='fit'+arm; root=P('runs',label)
admit(arm,label,['w00_weather','w03_fruits','n02_short_command','n03_math_question','w01_greet'])
identity(root,arm)
rows=list(map(json.loads,(root/'voice.jsonl').read_text().splitlines()))
cmd,=json.loads((root/'invocation.json').read_text())['commands']
assert validate_rows(cmd,rows,{r['id']:r for r in json.loads(P('catalog.json').read_text())})==8
for r in rows:
    clauses=[e for _,e in r['events'] if e['type']=='tts_clause']
    print(r['id'],r['asr'],r['reply'],[(c['text'],c['failed'],c['attempts'],c['audio_ms']) for c in clauses])
    if r['id']=='n03_math_question':
        assert r['metrics']['llm_generated'] is False and r['metrics']['reply_source']=='local_calculation'
        assert r['reply']=='等于五百七十九。' and clauses and not any(c['failed'] for c in clauses)
    if 'https://' in r['reply']:
        assert any('链接请看屏幕' in c['text'] and not c['failed'] for c in clauses)
PY
done
./validation.sh rb rbEdge28 fitR28 fitE28
