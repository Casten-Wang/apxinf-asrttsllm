#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
case $1 in
 direct) label=hold33F32; part=tts; cmd='tts/thermal.py direct';;
 gateway) label=clause33F32; part=tts; cmd='tts/thermal.py holdout';;
 llm) label=llm33F; part=llm; cmd='llm/common.py';;
 asr|raw) label=${1}33F; part=asr; mode=pcm; if [[ $1 = raw ]]; then mode=raw16; fi; cmd="asr/worker_eval.py --split all --mode $mode --out runs/$label/asr.json";;
 *) exit 2;;
esac
if [[ ${2:-} != verify ]];then
 test ! -e "$label.log" && test ! -e "runs/$label" || exit 2
 shasum -a 256 -c reports/evidence/hold48-pre.sha256
 shasum -a 256 F32.json guard.py B.env apps/Edge28/workers/{asr_worker,qwen3_tts_server}.py apps/Edge28/gateway/session_orchestrator.py tts/{heldout,thermal,clause_eval,tts_probe}.py llm/common.py asr/{manifest.jsonl,worker_eval.py} | ssh nx "cd ~/apxopt/results/nx_eval_953de4 && test ! -e runs/$label && sha256sum -c - && df -h ."
 if [[ $part = tts ]];then python3 -B tts/test_thermal.py;fi
 ./bench.sh F32 "$label" "$part" "$cmd"
fi
python3 -B - "$label" "$part" "$cmd" "${2:-}" <<'PY'
from matched import *
label,part,cmd,stage=sys.argv[1:];d=P('runs',label);inv=json.loads((d/'invocation.json').read_bytes());s=summarize(d)
assert (inv['arm'],inv['parts'],inv['commands'])==('F32',part,[cmd]);assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['extra_swap_MiB']<32 and s['min_available_MiB']>dict(tts=6500,asr=7500,llm=5000)[part],s
assert f"reaped ['{part}', 'probe']" in P(label+'.log').read_text()
cfg,files=identity(d,'F32');assert json.loads(P('F32.json').read_text()).items()<=cfg.items()
if stage=='verify':assert identity(P('runs/fitF32'),'F32')==(cfg,files)
remote=P(inv['app']).parents[1];sha=json.loads((d/'sha.json').read_bytes())
for f in {'llm':['llm/common.py'],'asr':['asr/manifest.jsonl','asr/worker_eval.py'],'tts':['tts/thermal.py','tts/heldout.py','tts/tts_probe.py','tts/clause_eval.py']}[part]:assert sha[str(remote/f)]==hashlib.sha256(P(f).read_bytes()).hexdigest()
if part=='tts':
 steps=list(map(json.loads,(d/'thermal.jsonl').read_text().splitlines()));assert [x['index'] for x in steps]==list(range(1,49)) and all(10000<x['start_mC']<=75800 for x in steps)
 assert len(json.loads((d/'results.json').read_bytes())['rows'])==48
if part=='asr':assert len(json.loads((d/'asr.json').read_bytes())['items'])==448
print(label,s['min_available_MiB'],s['peak_C'],s['extra_swap_MiB'])
PY
if [[ ${2:-} = verify ]];then exit;fi
case $1 in
 direct) ./validation.sh rb rbhold33 "$label";;
 gateway) ./validation.sh rb rbclause33 "$label"; python3 -B tts/clauses_audit/audit.py --mode holdout --out reports/clause33 --rb runs/rbclause09 --rb runs/rbclause33 runs/clause09{A,B,CapP} runs/clause33F32;;
 llm) python3 -B llm/fixed_report.py runs/llmA runs/llmB runs/llmPrompt02 runs/llm33F --out reports/llm33;;
 asr) python3 -B asr/compare.py --strict --out reports/asr33 A=runs/asrA/asr.json B=runs/asrB/asr.json F32=runs/asr33F/asr.json;;
 raw) python3 -B asr/compare.py --strict --out reports/raw33 ASn=runs/asrNativeFull/asr.json F32=runs/raw33F/asr.json;;
esac
