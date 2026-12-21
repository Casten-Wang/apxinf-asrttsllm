#!/bin/bash
set -euCo pipefail
cd "$(dirname "$0")/../.."
umask 077
out=reports/package56Board
base=/home/wwxq/apxopt/results/nx_eval_953de4/verify_package56
name=NX-F32-56
sha=c164bf6e37d9c4c8f658be6de1f79bfd3ae949c2fade2e8bcc831e3701d8757a
lock=/home/wwxq/apxopt/scripts/nx_locked.sh
ids='w00_weather w03_fruits n02_short_command n03_math_question w01_greet w_30s'
echo "$sha  reports/package56/$name.tar.gz" | shasum -a 256 -c -
mkdir "$out"
ssh nx "set -euC; umask 077; mkdir '$base'; cd '$base'; cat > $name.tar.gz; echo '$sha  $name.tar.gz' | sha256sum -c -; tar xzf $name.tar.gz; python3 -B $name/verify.py" < "reports/package56/$name.tar.gz" | tee "$out/copy.log"
ssh nx "$lock \"cd $base/$name && umask 077 && python3 -B verify.py --stage $base/trial\"" | tee "$out/stage.log"
ssh nx "set -euC; umask 077; cd $base/trial; $lock \"cd $base/trial && python3 -Bu guard.py F32 fit56 all 'voice.py $ids'\" > fit56.log 2>&1; python3 -B admission.py F32 fit56 $ids" | tee "$out/accept.log"
ssh nx "cd $base/trial && tar czf - fit56.log runs/fit56 F32.json" | tar xzf - -C "$out"
(cd "$out" && python3 -B ../../admission.py F32 fit56 $ids)
