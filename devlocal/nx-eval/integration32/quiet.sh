#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B -W error tts/quiet17/check.py
python3 -B - <<'PY'
from matrix17 import *
for arm in ('Q17','Q17off'):
 root=P('runs','quiet17dev'+arm); cfg,files=matched.identity(root,arm);d=matched.summarize(root)
 assert d['exit_ok'] and not d['safety_stop'] and d['min_available_MiB']>6500 and d['extra_swap_MiB']<32 and d['peak_C']<84
 assert "reaped ['tts', 'probe']" in P(root.name+'.log').read_text()
 assert cfg['TTS_QUIET400']==str(int(arm=='Q17'))
 data=cmp.LOAD(root/'results.json');assert len(data['rows'])==24
 for row in data['rows']:
  assert sha(root/'pcm'/(row['key']+'_0.pcm'))==row['sha256'] and not row['gateway']['failed'] and not row['gateway']['tail_cut']
 if arm=='Q17':ref=data;first=cfg
 else:
  assert {k for k in cfg.keys()|first.keys() if cfg.get(k)!=first.get(k)}=={'TTS_QUIET400'}
  assert data['texts']==ref['texts'] and all(all(a[k]==b[k] for k in ('sha256','gateway','key','samples')) for a,b in zip(data['rows'],ref['rows']))
PY
shasum -a 256 Q17.json apps/Quiet17/{gateway/session_orchestrator,workers/qwen3_tts_server}.py tts/thermal.py guard.py B.env | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c - && test ! -e runs/quiet32Q17 && test ! -e runs/rbquiet32'
./thermal_suite.sh holdout quiet32 Q17
python3 -B tts/clauses_audit/audit.py --mode holdout --out reports/quiet32 --rb runs/rbquiet32 runs/quiet32Q17
