#!/usr/bin/env bash
# Capture actual terminal pixels from verification commands on Linux or WSLg.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
evidence=reports/submission-evidence
scratch=runs/submission-proof
mkdir -p "$evidence/terminal-screenshots" "$scratch"

if [[ ${1:-} == --in-terminal ]]; then
    mode=$2
    printf '\033[1mMemoryGuard | observed terminal output\033[0m\n'
    TZ=Asia/Karachi date '+Captured %d %b %Y at %H:%M:%S %Z'
    printf '\n'
    set -x
    PYTHONUNBUFFERED=1 python3 "$evidence/capture-evidence.py" "$mode"
    set +x
    printf '\033[?25l\nVerification command completed successfully.\n'
    touch "$scratch/capture-$mode.done"
    exit
fi

for mode in "$@"; do
    case "$mode" in exp4|confirmation|checks|configuration) ;; *) exit 2;; esac
    title="MemoryGuard evidence: $mode"
    stamp="$scratch/capture-$mode.done"
    rm -f -- "$stamp"
    xterm -title "$title" -fa 'DejaVu Sans Mono' -fs 13 -geometry 92x22+0+0 \
        -bg '#0d1620' -fg '#e5edf5' -b 18 -hold -e bash "$evidence/capture-terminal.sh" \
        --in-terminal "$mode" >"$scratch/xterm-$mode.log" 2>&1 &
    terminal=$!
    trap 'kill "$terminal" 2>/dev/null || true' EXIT
    for _ in $(seq 1 100); do
        [[ ! -f "$stamp" ]] || break
        sleep .2
    done
    [[ -f "$stamp" ]] || { echo "Verification did not finish for $mode"; exit 1; }
    sleep .3
    xwd -silent -name "$title" | convert xwd:- "$evidence/terminal-screenshots/$mode.png"
    kill "$terminal" 2>/dev/null || true
    trap - EXIT
done
