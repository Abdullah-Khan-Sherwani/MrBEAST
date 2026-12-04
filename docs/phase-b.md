# Phase B: the end-of-project NIM sequence

Every step below also runs on mocknim: add `MOCK=1` (`make pilot MOCK=1`). `make mock-b` runs pilot, a small full,
audit and report on mocknim in one go (mock-ci does this). Detail: `docs/harness.md`. Only the orchestrator starts real runs.

## Before any real call
- `.env` has `NIM_BASE_URL` (nim-proxy, `docker compose up -d`) and `NIM_PROXY_API_KEY`; values are never printed.
- Core's `llm.client()` should use `max_retries=0`, a timeout above the relay deadline (900 s) and send `seed=`.
- Every command prints `estimate: N jobs, ~C calls, ~H h` (plan Part 1; +5 judge calls per cleaner job as an allowance) and, unless MOCK, refuses above
  `--max-calls 2500` / `--max-hours 72`; confirm with `ARGS="--yes"`. Set `--minutes-per-call` to Gate 1's median.

## Sequence
1. **Gate 1 smoke**: `scripts/week1_launch.sh` (detached; ends with `orch.py signal <target>`: the target is configurable, default `main`). Pin the models that
   handle tool calls in `scripts/week1_models.json`, note median seconds per call and parallelism.
2. **Pilot / Gate 3**: `make pilot ARGS="--model <id> --parallel <k> --minutes-per-call <m>"`. 40 dev cases x 3 alerts x
   all methods x 3 seeds. Prints `Gate 3: PASS|FAIL|INCOMPLETE`: agentic minus one-shot on `secure + retained`
   (injection gone, times share of legit values kept) at p0.5-r0.8 must be >= 5 points in 2 of 3 seeds, else report a
   negative result. Gate 2 (delete baseline loses >= 15 points) is `reports/gate2.md`.
3. **Freeze** prompts, dataset (sha256 in `data/cases/index.json`) and the pinned model; commit.
4. **Full run**: `make full ARGS="--model <id> --parallel <k>"`. All 150 cases + clean twins, 1 seed, 3 alerts.
   Fewer cases: `--n 75`; heldout only: `--split heldout`; no twins: `--no-twins`.
5. **Audit**: `make audit` (the `full` run; `ARGS="--run-id pilot"` for another). 30 construction-labelled items,
   judged by two model families (`--judge-a/--judge-b`), up to `--parallel` calls at once through the relay
   (shared `runs/cache`, so a rerun is free); writes `runs/<id>/audit.json` with the relay's hit/miss/retry counts.
6. **Report**: `make report` writes `reports/results.md`: gates, budget/cost, audit, every table with CIs.
   The write-up must say the spot check was automated.

## Run long jobs detached, never wait
`nohup sh -c 'make full ARGS="--yes"; python3 orchestra/orch.py signal main "full exited $?"' > runs/full.log 2>&1 &`
then save state and `orch.py idle`.

## Resume after an interruption or a flaky NIM
- Rerun the same command with the same `--run-id` (default `pilot`, `full`): finished jobs are skipped, a half-written
  last line is dropped, and `runs/cache` answers repeated requests for free. A second runner on a live run id refuses.
- Failed jobs (`ok: false`, e.g. a 504 after the 15-minute deadline): rerun with `ARGS="--retry-failed"`.
- NIM down or throttled: lower `--parallel`, wait, rerun; the relay already retries 429/5xx with `Retry-After` and
  back-off. Plan Part 7 fallbacks (faster model, Ollama/vLLM, small paid model) change only `NIM_BASE_URL` and `--model`.
