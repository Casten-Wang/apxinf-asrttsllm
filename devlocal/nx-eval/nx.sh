#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
D=/home/wwxq/apxopt/results/nx_eval_953de4
case "$1" in
 put) shift; COPYFILE_DISABLE=1 tar --no-xattrs --exclude='__pycache__' -czf - "$@" | ssh nx "cd $D && tar xzf -";;
 run) shift; cmd=$(python3 -c 'import sys,shlex;print(shlex.quote("cd /home/wwxq/apxopt/results/nx_eval_953de4 && python3 -u guard.py "+shlex.join(sys.argv[1:])))' "$@"); ssh nx "~/apxopt/scripts/nx_locked.sh $cmd";;
 get) shift; mkdir -p runs; ssh nx "cd $D/runs && tar czf - $*" | tar xzf - -C runs;;
esac
