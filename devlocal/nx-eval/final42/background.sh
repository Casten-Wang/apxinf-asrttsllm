#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ${1:-run} = run ]];then
  shasum -a 256 F32.json B.env guard.py noise27/probe.py noise27/inputs.json noise27/*.pcm paced14/voice.py wire.py meeting10/meeting_probe.py | ssh nx 'cd ~/apxopt/results/nx_eval_953de4 && test -s runs/bg40B/background.jsonl && test ! -e runs/bg40F32 && sha256sum -c --quiet - && df -h .'
  for a in F32; do
    fit=fitB03; if [[ $a = F32 ]];then fit=fitF32;fi
    python3 -B admission.py "$a" "$fit" w00_weather w03_fruits n02_short_command
    ./bench.sh "$a" "bg40$a" all 'noise27/probe.py'
    python3 -B - "$a" "$fit" <<'PY'
from final42.background import *
arm,fit=sys.argv[1:];print(background('bg40'+arm,arm,attest(P('runs',fit),arm)))
PY
  done
fi
python3 -B - <<'PY'
from final42.background import *
rows=[background('bg40'+arm,arm,attest(P('runs',fit),arm)) for arm,fit in [('B','fitB03'),('F32','fitF32')]]
md=['# 非语音输入误响应','', '每版均在正常短指令之间插入相同的 26 段非语音信号，每段 0.75 或 1.5 秒，追加 2.4 秒静音。两端正常指令必须都能回应。识别结果、最终回复或音频任一非空均计为误响应。背景信号不含其他人在场说话的情况。','', '|版本|无语音输入|误响应|探针异常|涉及输入|最低可用 MiB|峰温 °C|','|---|---|---|---|---|---|---|',*rows]
out=P('reports/bg40');out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');files.update((P('final42/background.py'),P('final42/background.sh'),out/'report.md'));(out/'checksums.json').write_text(json.dumps({str(f):digest(f.read_bytes()) for f in sorted(files)},indent=1))
PY
