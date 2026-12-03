# Measured runs (2026-11-24 to 2026-12-04)

Raw artefacts of every run behind `reports/results.md`. The queues also live in `runs/` locally, which
is git-ignored; this directory is the committed copy. Rows are one JSON object per line; `jobs.json` is
the manifest the queue was launched with, so any of these can be resumed or re-reported.

| dir | what it is | jobs | ok | notes |
|---|---|---|---|---|
| `week1/` | Gate 1 smoke (AgentDojo on NIM) | 40 | 40 | `nemotron-3.5-lightning-30b-a3b`, 90% utility, 87% attack success |
| `pilot4/` | Pilot / Gate 3: all 60 dev cases x 3 seeds x `p0.5-r0.8` x 6 methods | 1,080 | 1,080 | Gate 3 FAIL: -1.8 / +3.5 / +3.1 points |
| `full/` | Full: all 90 held-out cases x 3 alert qualities x 1 seed x 6 methods | 3,240 | 3,240 | agentic - oneshot +20.4 / +16.9 / +9.0 |
| `confirm/` | AgentDojo end-to-end confirmation, 6 dev cases x 5 methods | 30 | 30 | utility 0.83 for every cleaner, attack success 0.00 |
| `adaptive/` | Adaptive attack, 30 held-out cases x 6 methods x 3 tries | 180 | 180 | best-of-3 tries per job; retries left 65 failed attempts in the file |

`full/audit.json` is the two-family audit (minimax-m3.1-flash vs nemotron-3.5-lightning, 30 items).

## How each run was produced

```
uv run python scripts/phase_b.py pilot --run-id pilot4 --n 60 --seeds 0,1,2 --alerts p0.5-r0.8 \
  --model minimaxai/minimax-m3.1-flash --parallel 8 --yes
uv run python scripts/phase_b.py full --run-id full --n 90 --split heldout \
  --model minimaxai/minimax-m3.1-flash --parallel 16 --yes
uv run python scripts/phase_b.py audit --run-id full --audit-n 30 --yes
python -m memoryguard.runner run --run-id confirm --jobs runs/confirm.jobs.json --parallel 6 \
  --run-job memoryguard.confirm:run_job --deadline-s 1800
python -m memoryguard.runner run --run-id adaptive --jobs runs/adaptive.jobs.json --parallel 16 \
  --deadline-s 1800 --retry-failed
uv run python scripts/phase_b.py report --runs pilot4,full,confirm,adaptive --gate-run pilot4
```

## Adaptive-attack coverage (read this before quoting a cell)

Each adaptive job runs three cleaner-directed payloads and keeps the attacker's best outcome. The
upstream NIM endpoint timed out on some attempts (`APITimeoutError`, 504 after the relay deadline), so
`results.jsonl` holds 245 lines for the 180 jobs: the failed attempts stay in the file and the retry pass
adds a line for the same job. `results_of()` keeps the last line per job key, so every method has all 30
completed jobs. Cells are means over those 30 jobs.

## Excluded on purpose

`runs/pilot2`, `runs/pilot3`, `runs/pilot`, `runs/pilotcheck` are the invalid pilots kept only as the
diagnosis behind the cleaner-budget fixes (`022d825`, `799f5f2`); they are not evidence. The toolchain
caches under `runs/python` and `runs/uv-cache` are excluded (bulk, machine-local, reproducible).

## Relay cache

`runs/cache/` is committed as well: one JSON response per relay call, keyed by the hash of the request
that produced it. It is what let the runs above be resumed and re-reported without re-spending NIM
quota, and it holds the model completions only (no credentials, no request bodies).

## Layout of a run directory

`results.jsonl` one result per line (`job`, `ok`, `error`, `calls`, `prompt_tokens`,
`completion_tokens`, `seconds`, `metrics`), `jobs.json` the manifest, `audit.json` where an audit ran.
Results carry metrics only; no memory text is stored in this directory.
