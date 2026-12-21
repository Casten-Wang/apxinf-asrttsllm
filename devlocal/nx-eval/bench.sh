#!/bin/bash
set -euCo pipefail
label="$2"
[[ $label =~ ^[A-Za-z0-9_-]+$ && ! -e runs/$label ]] || { echo "invalid or used label $label" >&2; exit 2; }
# Claim before joining the board queue. Two pending pipelines may share a suffix.
exec 3> "$label.log" || exit 2
rc=0
./nx.sh run "$@" >&3 || rc=$?
exec 3>&-
grep -E 'MiB|Error|Traceback|exit_code|failed|^RUN' "$label.log" | cut -c1-240 | tail -20
./nx.sh get "$label"
exit "$rc"
