#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
for arm in "$@";do
  label=profile$arm
  [[ ! -e $label.log && ! -d runs/$label ]]
  ./bench.sh "$arm" "$label" asr "asr/footprint.py --split dev --limit 56 --mode pcm --out runs/$label/asr.json"
  python3 -B - "$label" <<'PY'
import sys,json
from resources import *
p=Path('runs')/sys.argv[1];s=summarize(p);rows=list(map(json.loads,(p/'footprint.jsonl').read_text().splitlines()))
assert len(rows)==59 and s['exit_ok'] and not s['safety_stop']
for i in [0,1,2,10,30,58]:print(i,{k:round(v/1024,1) for k,v in rows[i].items() if k in ('MemAvailable','RssAnon','RssFile','SwapFree','NvMapMemUsed','NvMapMemFree')})
assert s['min_available_MiB']>7500 and s['extra_swap_MiB']<32 and s['peak_C']<84
PY
done
