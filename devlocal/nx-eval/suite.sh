#!/bin/bash
# Each batch has its own device guard. Never continue the same arm after a safety stop.
set -eu
arm=$1; prefix=$2; shift 2
for part in "$@"; do
  case "$part" in
    common) probe='voice.py base';;
    turns) probe='voice.py s1 s2';;
    barge) probe='voice.py interrupt';;
    hard) probe='voice.py mix real';;
    controls) probe='voice.py eos:w00_weather eos:w03_fruits eos:n02_short_command eos:n04_q_pause350 eos:n05_s_pause600 eos:n06_open_pause1000 eos:n07_open_trailing eos:p01_qf09_pause660';;
    recovery) probe='recovery.py';;
    degraded) probe='voice.py degraded';;
    repeat)
      for round in 1 2 3;do
        ./bench.sh "$arm" "$prefix-$part-$round" all 'voice.py w00_weather w01_greet n02_short_command w03_fruits w04_story'
      done
      continue;;
    wire) probe='wire.py';;
    *) exit 2;;
  esac
  ./bench.sh "$arm" "$prefix-$part" all "$probe"
done
