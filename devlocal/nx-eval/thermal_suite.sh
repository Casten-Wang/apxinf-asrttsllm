#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mode=$1; prefix=$2; shift 2
[[ $prefix =~ ^[A-Za-z0-9_-]+$ && $# -ge 1 ]]
python3 -B tts/test_thermal.py
shasum -a 256 -c reports/evidence/hold48-pre.sha256
names=()
for arm in "$@";do
  label=$prefix$arm
  if [[ ! -d runs/$label ]];then ./bench.sh "$arm" "$label" tts "tts/thermal.py $mode";fi
  python3 -B - "$arm" "$label" "$mode" <<'PY'
from resources import *
import hashlib
arm,label,mode=sys.argv[1:];root=Path('runs')/label;s=summarize(root)
i=json.loads((root/'invocation.json').read_text()); assert (i['arm'],i['parts'],i['commands'])==(arm,'tts',['tts/thermal.py '+mode])
sha=json.loads((root/'sha.json').read_text());
for path in ['tts/thermal.py','tts/heldout.py','tts/clause_eval.py','tts/tts_probe.py']:
    assert sha[str(Path(i['app']).parents[1]/path)]==hashlib.sha256(Path(path).read_bytes()).hexdigest()
assert s['exit_ok'] and not s['safety_stop'] and "reaped ['tts', 'probe']" in Path(label+'.log').read_text()
assert s['peak_C']<84 and s['min_available_MiB']>6500 and s['extra_swap_MiB']<32
steps=list(map(json.loads,(root/'thermal.jsonl').read_text().splitlines()));n=24 if mode=='dev' else 48
assert [r['index'] for r in steps]==list(range(1,n+1)) and max(r['start_mC'] for r in steps)<=75800
assert len(json.loads((root/'results.json').read_text())['rows'])==n
print(label,n,'peak',s['peak_C'],'cooling seconds',sum(r['wait_s'] for r in steps))
PY
  names+=("$label")
done
./validation.sh rb "rb$prefix" "${names[@]}"
if [[ $mode = direct ]];then
 for name in "${names[@]}";do python3 -B tts/heldout.py --audit "runs/$name" --rb "runs/rb$prefix" > "reports/$name.json";done
fi
