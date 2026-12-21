#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ${1:-run} == run ]];then
python3 -B - <<'PY'
from matched import *
from integration37.native import audit
r=audit(['native02TC0','native02TC8'])['native02TC8'];assert r['status']=='warning' and len(r['warnings'])==5 and all(w.endswith(' PCM differs from TC0') for w in r['warnings']) and all(x['sample_delta']==0 for x in r['rows'])
c=json.loads(P('F32.json').read_text());c.update({k:v for k,v in json.loads(P('TC8.json').read_text()).items() if k!='APP_VARIANT'});c.update(APXINF_QWEN3TTS_CODEC_BUCKETS='4,16,48',APXINF_QWEN3TTS_CODEC_SHARED_BUCKET='48',APXINF_TTS_PACK_FIXED_ROWS='1');s=json.dumps(c,indent=2,sort_keys=True)+'\n';p=P('D43.json');assert not p.exists() or p.read_text()==s
if not p.exists():p.write_text(s)
print(r['library_sha256'],c['TTS_LIB_DIR']);assert 'APP_VARIANT' in c and c['APP_VARIANT']=='Edge28'
for l in ['hold43D','clause43D','rb43D']:assert not P(l+'.log').exists() and not P('runs',l).exists()
PY
python3 -B tts/extra/check_codec.py
python3 -B tts/test_thermal.py
shasum -a 256 -c reports/evidence/hold48-pre.sha256
ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test ! -e D43.json && test ! -e runs/hold43D && test ! -e runs/clause43D && test ! -e runs/rb43D && df -h .'
./nx.sh put D43.json
{ shasum -a 256 D43.json F32.json B.env guard.py tts/{thermal,heldout,clause_eval,tts_probe}.py apps/Edge28/{workers/qwen3_tts_server,gateway/session_orchestrator}.py readback/readback.py; python3 -B - <<'PY'
import json
lib=json.load(open('D43.json'))['TTS_LIB_DIR']+'/apxinf_py.so';print(json.load(open('runs/native02TC8/sha.json'))[lib], ' '+lib)
PY
} | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && sha256sum -c -'
fi
for label in hold43D clause43D; do
  mode=direct; if [[ $label = clause43D ]];then mode=holdout; fi
  if [[ ${1:-run} != verify && ! -e runs/$label ]];then ./bench.sh D43 "$label" tts "tts/thermal.py $mode"; fi
  python3 -B - "$label" "$mode" <<'PY'
from matched import *
label,mode=sys.argv[1:];d=P('runs',label);cfg,files=identity(d,'D43');assert json.loads(P('D43.json').read_bytes()).items()<=cfg.items()
lib=cfg['TTS_LIB_DIR']+'/apxinf_py.so';assert files[lib]==json.loads(P('runs/native02TC8/sha.json').read_bytes())[lib]
inv=json.loads((d/'invocation.json').read_bytes());assert (inv['arm'],inv['parts'],inv['commands'])==('D43','tts',['tts/thermal.py '+mode]);s=summarize(d);assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['min_available_MiB']>6500 and s['extra_swap_MiB']<32 and "reaped ['tts', 'probe']" in P(label+'.log').read_text()
t=list(map(json.loads,(d/'thermal.jsonl').read_text().splitlines()));assert [x['index'] for x in t]==list(range(1,49)) and all(10000<x['start_mC']<=75800 for x in t)
a,b=[json.loads((p/'results.json').read_bytes())['rows'] for p in (d,P('runs','hold33F32' if mode=='direct' else 'clause33F32'))]; assert len(a)==len(b)==48 and [x['key'] for x in a]==[x['key'] for x in b]
print(label,s['peak_C'],s['min_available_MiB'],s['extra_swap_MiB'])
PY
done
if [[ ${1:-run} != verify ]];then ./validation.sh rb rb43D hold43D clause43D; fi
