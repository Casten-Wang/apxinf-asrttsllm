#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B integration37/quiet.py build
test ! -e runs/fitF37 && test ! -e fitF37.log || exit 2
ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e apps/Quiet37 && test ! -e F37.json && test ! -e runs/fitF37 && df -h .'
./nx.sh put apps/Quiet37 F37.json
shasum -a 256 F37.json B.env guard.py voice.py catalog.json apps/Quiet37/{gateway/*.py,workers/*.py} | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c -'
./bench.sh F37 fitF37 all 'voice.py w00_weather w03_fruits n02_short_command n03_math_question w01_greet w_30s'
python3 -B integration37/quiet.py
python3 -B voice_report.py --out reports/fitQuiet37 --tails runs/semProbe/tails.json F32=runs/fitF32 F37=runs/fitF37
