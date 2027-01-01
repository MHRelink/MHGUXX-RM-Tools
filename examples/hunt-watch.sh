#!/usr/bin/env bash
# Run inside an isolated home with MHGU_CONTROL set. Supply a fresh log and command.
set -eu
log=${1:?log path required}
shift
: "${MHGU_CONTROL:?set the isolated control path first}"
if [[ "$log" != *.log || $# == 0 || -e "$log" || -e "${log%.log}.status" ]]; then
    echo "Expected a fresh .log and a launcher command" >&2
    exit 2
fi
status=${log%.log}.status
"$@" >"$log" 2>&1 &
pid=$!
echo "$pid $(date -Is)" >"$status"
interrupted=0
handle_term() {
    interrupted=1
    echo "TERM $(date -Is)" >>"$status"
    echo sdlquit >>"$MHGU_CONTROL"
}
trap handle_term TERM
rc=0
wait "$pid" || rc=$?
if (( interrupted )); then
    wait "$pid" || true
    rc=143
fi
echo "$rc $(date -Is)" >>"$status"
exit "$rc"
