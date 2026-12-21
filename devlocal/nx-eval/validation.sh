#!/bin/bash
# Each batch reacquires the board lock. Require a fresh label and abort on failure.
set -euo pipefail
cd "$(dirname "$0")"
case "$1" in
    native)
        build=$2; prefix=$3
        grep -q 'exit_code=0 ' "$build.log"
        lib=$(grep '^QWEN3_TTS_LIB_DIR=' "$build.log" |cut -d= -f2-)
        python3 -B trials.py "$lib"
        ./nx.sh put TC*.json
        list=()
        for p in TC0 TC1 TC2 TC3 TC8 TC16 TC32;do
            ./evaluate.sh native "$p" "$prefix$p" 1
            list+=("runs/$prefix$p")
        done
        python3 -B tts/compare.py "reports/$prefix" runs/ttsB "${list[@]}"
        python3 -B tts/cost.py "reports/$prefix/cost.json" runs/ttsB "${list[@]}";;
    asr)
        grep -q 'exit_code=0 ' "$2.log"
        ./evaluate.sh asr AS0 "${3}off" dev pcm
        ./evaluate.sh asr AS1 "$3" dev pcm
        python3 -B asr/compare.py --out "reports/$3" --strict B=runs/asrDev/asr.json "off=runs/${3}off/asr.json" "packed=runs/$3/asr.json";;
    baseline)
        arm=$2; fit=$3; prefix=$4
        python3 -B - "$arm" "$fit" <<'PY'
import sys,json
from pathlib import Path
from resources import summarize
p=Path('runs')/sys.argv[2]; m=summarize(p)
assert json.loads((p/'invocation.json').read_text())['arm']==sys.argv[1]
assert m['exit_ok'] and not m['safety_stop'] and m['min_available_MiB']>2400 and m['extra_swap_MiB']<32, m
assert all(r['asr'] and r['replies']==1 and not r['error'] and r.get('voice_ms') for r in map(json.loads,(p/'voice.jsonl').read_text().splitlines()))
PY
        ./suite.sh "$arm" "$prefix" common turns barge recovery hard controls;;
    rb)
        label=$2; shift 2
        cmd='readback/readback.py'
        for run in "$@";do
            [[ "$run" =~ ^[A-Za-z0-9_-]+$ ]]
            grep -q 'exit_code=0 ' "$run.log"
            if [[ -f runs/$run/results.json ]];then cmd+=" --tts runs/$run";else test -f "runs/$run/voice.jsonl";cmd+=" --voice runs/$run";fi
        done
        ./bench.sh B "$label" asr "$cmd";;
    *) exit 2;;
esac
