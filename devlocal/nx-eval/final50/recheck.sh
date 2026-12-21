#!/bin/bash
# Local analysis only. Read the immutable board results. Never submit hardware work.
set -euo pipefail
cd "$(dirname "$0")/.."
function run_python { python3 -B -W error "$@"; }
function require_runs { for batch in "$@"; do test -s "runs/$batch/invocation.json" && test -s "$batch.log" || { echo "缺少完整批次 $batch"; return 2; }; done; }
function validate_outputs {
  run_python - "$@" <<'PY'
from pathlib import Path as P
from hashlib import sha256
import sys,json
for directory in map(P,sys.argv[1:]):
    manifests=[directory/name for name in ['checksums.json','sha256.json','proof.json'] if (directory/name).is_file()]
    assert manifests,directory
    for f in manifests:
        paths=json.loads(f.read_bytes());assert paths
        for name,h in paths.items():assert sha256(P(name).read_bytes()).hexdigest()==h,name
        print(f,len(paths))
PY
}
function derive {
  local output=$1
  shift
  if [[ -e $output ]]; then validate_outputs "$output"; else run_python "$@"; validate_outputs "$output"; fi
}
for part in "$@"; do
 case "$part" in
 tests)
   for test in final48/test_early.py final48/test_join.py final43/codec_test.py final46/variants/test_compare.py tts/hint42/test_audit_turns.py; do run_python "$test"; done
   validate_outputs reports/extra49 reports/extra49Clock reports/duplex49Extra reports/duplex49B;;
 hard)
   require_runs cycle32-hard wide41F-extra
   derive reports/hard49 integration32/snapshot.py reports/hard49 hard=B,C11,N26v,F32
   derive reports/hard49Clock final47/clock.py reports/hard49 reports/hard49Clock
   derive reports/hard49ASR integration32/recognition35.py reports/hard49 reports/hard49ASR
   derive reports/hard49Join final48/join.py reports/hard49ASR reports/hard49Clock reports/hard49Join reference
   derive reports/degraded49 final47/degraded.py reports/degraded49 reports/hard49Clock reports/extra49Clock
   derive reports/early49 final48/early.py reports/early49 B F32
   derive reports/duplex49 final49/duplex.py reports/duplex49 all;;
 repeat)
   require_runs repeat32{B,F}-repeat-{1,2,3}
   validate_outputs reports/repeat33
   derive reports/repeat50 final40/repeats.py reports/repeat33 reports/repeat50
   derive reports/repeat50Clock final47/clock.py reports/repeat33 reports/repeat50Clock;;
 memo)
   require_runs memo41-turns
   derive reports/memo50 final40/memo_eval.py reports/memo50Raw reports/memo50
   derive reports/memo50Clock final47/clock.py reports/memo50Raw reports/memo50Clock;;
 codec)
   require_runs hold43D clause43D rb43D
   bash final43/codec.sh verify
   derive reports/codec50 final43/codec_audit.py reports/codec50
   run_python final43/codec_audit.py reports/codec50 --verify;;
 split)
   require_runs quote45-turns hint42-turns cycle32-turns
   if [[ ! -d reports/split50 ]]; then
     run_python - <<'PY'
from integration32 import snapshot as s
s.matrix.FIT.update(H42='fitH42',Q45='fitQ45')
s.snapshot(s.P('reports/split50'),{'turns':dict(F32='cycle32',H42='hint42',Q45='quote45')},[],False)
PY
   fi
   validate_outputs reports/split50
   derive reports/split50Clock audit42/correct.py reports/split50 reports/split50Clock
   derive reports/split50Delta final46/variants/compare.py reports/split50 reports/split50Clock reports/split50Delta --require H42 Q45;;
 barge)
   require_runs {cycle32,hint39}-{barge,recovery}
   if [[ ! -d reports/interrupt50 ]]; then run_python final40/interrupt.py interrupt50 B C11 F32 F39; fi
   validate_outputs reports/interrupt50 reports/interrupt50Overlap;;
 full)
   require_runs cycle32-{turns,common,hard,controls,barge,recovery,wire} meeting32F rb32F
   if [[ ! -d reports/system50 ]]; then bash final40/matrix.sh system50; fi
   validate_outputs reports/system50
   derive reports/system50Clock final47/clock.py reports/system50 reports/system50Clock --scenes common turns hard meeting controls
   if [[ ! -d reports/meeting50F ]]; then run_python final50/meeting.py --out meeting50F --f32 meeting32F; fi;;
 *) echo "unknown section $part"; exit 2;;
 esac
done
