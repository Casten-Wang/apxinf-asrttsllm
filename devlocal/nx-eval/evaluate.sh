#!/bin/bash
# All commands take the existing NX lock via bench.sh. Labels must be new.
set -euo pipefail
cd "$(dirname "$0")"
kind=$1; arm=$2; label=$3; shift 3
[[ "$arm" =~ ^[A-Za-z0-9]+$ && "$label" =~ ^[A-Za-z0-9_-]+$ && ! -e "runs/$label" && ! -e "$label.log" ]]
case "$kind" in
    kv) ./bench.sh "$arm" "$label" llm 'llm/common.py' "llm/kv_diff.py --require-ids --out runs/$label/kv.json" 'llm/stream_check.py --tokenizer auto --common --require-split --require-kv';;
    native) ./bench.sh "$arm" "$label" tts "tts/tts_probe.py --rounds ${1:-1} --out runs/$label/results.json --pcm-dir runs/$label/pcm";;
    lang) ./bench.sh "$arm" "$label" tts 'tts/mandarin.py';;
    asr) ./bench.sh "$arm" "$label" asr "asr/worker_eval.py --split ${1:-all} --mode ${2:-pcm} --out runs/$label/asr.json";;
    dev) ./bench.sh "$arm" "$label" all 'voice.py w00_weather w02_sky w03_fruits w04_story n02_short_command n04_q_pause350 n05_s_pause600 s1_t01 s1_t02 s1_t03 interrupt';;
    memory) ./bench.sh "$arm" "$label" all 'voice.py w00_weather w_10s w_30s s1_t01 s1_t02 s1_t03';;
    suite) ./suite.sh "$arm" "$label" common turns barge hard controls wire recovery;;
    *) exit 2;;
esac
