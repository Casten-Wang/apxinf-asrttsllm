#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B -W error integration39/intent.py
for label in fitF39 hint39-recovery hint39-barge;do test ! -e "$label.log" && test ! -e "runs/$label" || exit 2; done
ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e apps/Intent39 && test ! -e F39.json && test ! -e runs/fitF39 && test ! -e runs/hint39-barge && test ! -e runs/hint39-recovery && df -h .'
./nx.sh put apps/Intent39 F39.json
shasum -a 256 F39.json B.env guard.py voice.py catalog.json recovery.py paced14/voice.py apps/Intent39/{gateway/*.py,workers/*.py} | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c --quiet -'
./bench.sh F39 fitF39 all 'voice.py w00_weather w03_fruits n02_short_command'
python3 -B admission.py F39 fitF39 w00_weather w03_fruits n02_short_command
python3 -B integration39/intent.py verify
python3 -B -u matched.py --arm F39:hint39:fitF39 --execute recovery
python3 -B -u paced14/run.py --arm F39:hint39:fitF39 barge --execute
