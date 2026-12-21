#!/usr/bin/env bash
# 跑 2 轮 bench，同时用 tegrastats 采 GPU/EMC/RAM/power（100 ms 一条，带 epoch 时间戳）。
set -uo pipefail
BASE=/home/wwxq/Projects/users/wangchaofan/apxinf-voice
cd "$BASE" || exit 1

pkill -f "tegrastats --interval 100" 2>/dev/null
: >/tmp/ts.log
setsid -f bash -c 'tegrastats --interval 100 | while IFS= read -r l; do printf "%s %s\n" "$(date +%s.%3N)" "$l"; done > /tmp/ts.log' </dev/null
sleep 1

.venv/bin/python bench/turn_bench.py --wav bench/input_zh_weather.wav --rounds 2 --timeline /tmp/tl_prof.json 2>&1 | tail -5

sleep 1
pkill -f "tegrastats --interval 100" 2>/dev/null
wc -l /tmp/ts.log
head -2 /tmp/ts.log
