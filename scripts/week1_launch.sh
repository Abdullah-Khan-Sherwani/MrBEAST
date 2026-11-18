#!/bin/sh
# Detached Week 1 launcher: probe then run for each model in week1_models.json, one model at a time
# (they share one proxy key and its 40 RPM pace). Logs to runs/week1/launch.log, then signals $ORCH_SIGNAL_TARGET (default main).
# Returns immediately; never waits for the job. Real NIM calls: start it once, from the orchestrator.
ROOT=$(cd "$(dirname "$0")/.." && pwd) || exit 1
cd "$ROOT" || exit 1
mkdir -p runs/week1

if [ -z "$WEEK1_DETACHED" ]; then
    WEEK1_DETACHED=1 nohup "$ROOT/scripts/week1_launch.sh" >/dev/null 2>&1 &
    echo "week1 launched in background (pid $!), log: runs/week1/launch.log"
    exit 0
fi

exec >>runs/week1/launch.log 2>&1
code=0
signalled=
child=
finish() {
    [ -z "$signalled" ] || return 0
    signalled=1
    python3 orchestra/orch.py signal "${ORCH_SIGNAL_TARGET:-main}" "week1-smoke exited $1"
}
stop() {
    [ -z "$child" ] || kill "$child" 2>/dev/null
    finish "$1"
    exit "$1"
}
# Steps run in the background so a TERM/INT trap fires at once instead of after the step ends.
step() {
    "$@" &
    child=$!
    wait "$child"
    status=$?
    child=
    return "$status"
}
trap 'finish "$code"' EXIT
trap 'stop 143' TERM
trap 'stop 130' INT
if [ -f .env ]; then
    set -a
    . ./.env
    set +a
fi
models=$(uv run python -c 'import json; print("\n".join(m["id"] for m in json.load(open("scripts/week1_models.json"))["models"]))') || code=$?
for model in $models; do
    step uv run python scripts/week1_smoke.py probe --model "$model" || code=$?
    step uv run python scripts/week1_smoke.py run --model "$model" || code=$?
done
step uv run python scripts/week1_report.py || code=$?
exit "$code"
