#!/bin/bash
set -euo pipefail
build=$1
lib=$(grep '^QWEN3_TTS_LIB_DIR=' "$build.log" |cut -d= -f2-)
grep -q 'exit_code=0 ' "$build.log"
python3 -B - "$lib" <<'PY'
from trials import R,write
import sys
lib=sys.argv[1];assert lib.startswith(R+'/builds/tts/runs/') and lib.endswith('/lib')
for flag in [0,1]:write('ON'+str(flag),'T23',TTS_LIB_DIR=lib,APXINF_TTS_ZH_ONSET=flag)
PY
./nx.sh put ON0.json ON1.json
./evaluate.sh lang ON0 langON0
./evaluate.sh lang ON1 langON1
./validation.sh rb rbOnset langON0 langON1
python3 -B tts/readback_report.py --out reports/onset --rb runs/rbOnset runs/langON0 runs/langON1
