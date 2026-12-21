#!/bin/bash
# Rebuild exclusively from complete, previously collected evidence. No board I/O.
set -euo pipefail
cd "$(dirname "$0")/.."
name=${1:-final40}
[[ $name =~ ^[a-zA-Z0-9]+$ ]] || exit 2
for f in cycle32-{turns,common,hard,controls,barge,recovery,wire} meeting32F warm18B-{barge,controls,turns} rb27B rb18BC rb17C rb32F; do
  test -e "runs/$f/invocation.json" || { echo "missing $f"; exit 2; }
done
python3 -B integration32/snapshot.py "reports/$name" common=B,Ah,C11,F32 turns=B,Ah,C11,F32 hard=B,C11,N26v,F32 controls=B,C11,N26v,F32 meeting=B,C11,F32 barge=B,C11,F32 recovery=B,C11,F32 wire=B,C11,F32 --read rb27B rb18BC rb17C rb32F --audio
python3 -B integration32/pairs33.py "reports/$name" "reports/${name}Pairs" F32
python3 -B integration32/recognition35.py "reports/$name" "reports/${name}ASR"
python3 -B integration39/finish.py "reports/$name" "reports/${name}End"
python3 -B final40/boundaries.py "reports/$name" "reports/${name}Gaps"
python3 -B integration32/startup.py "reports/$name" "reports/${name}/../${name}Start.md"
python3 -B integration38/overlap.py "reports/$name" "reports/${name}Overlap"
python3 -B final40/sensitivity.py "reports/$name" "reports/${name}Sensitivity"
python3 -B waits20.py "reports/$name/common" "reports/$name/turns" "reports/$name/meeting" "reports/$name/hard" "reports/$name/controls" --out "reports/${name}Waits"
