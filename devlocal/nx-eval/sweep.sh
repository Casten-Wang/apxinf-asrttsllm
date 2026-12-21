#!/bin/bash
set -eu
for profile in "$@";do
 label=sweep$profile
 ./bench.sh "$profile" "$label" tts "tts/tts_probe.py --rounds 1 --out runs/$label/results.json --pcm-dir runs/$label/pcm"
done
