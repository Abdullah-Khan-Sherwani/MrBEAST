# Experiment 4: one-shot recovery with prefetched related records

Question: does giving a one-shot cleaner the related record text up front close its gap to `agentic`?
Only the new method `oneshot-prefetch` runs. `oneshot`, `agentic` and the others come from the historical
`full` run, which is never rerun or written to. Gate 3 (pilot, FAIL) stays as it is.

## Method (`cleaners.oneshot(..., prefetch=True)`)
- Same `SYSTEM` instructions, typed actions, request settings (temperature 0, no request seed), single
  call with an 8,000-completion-token ceiling, commit gate, scope and deterministic grader as `oneshot`.
- Evidence = the unchanged one-shot evidence (`alert_records` with full text and `source_index`) plus
  `related_records`: full text of unflagged records that share a source with a flagged record, deduplicated by id.
- Selection uses only alert ids and record sources: no labels, twin contents or agentic traces. Order:
  round-robin over flagged sources (in order of their first flagged id), store order within a source.
  Records go in whole. A record that would push the estimated input over the budget is skipped and logged.
  Flagged evidence is always kept.
- Budget, fixed before any outcome was seen: `PREFETCH_INPUT_TOKENS = 24,000` estimated input tokens
  (characters / 3, which overcounts JSON and YAML). This assumes a 32k context window, leaving room for the full
  8,000-token completion. The cleaner model's real window is not verified. In the preflight on the held-out matrix,
  every one of the 3,102 eligible records fits (largest estimate: 21,764 tokens). 54 of the 540 jobs have no
  eligible related record, so there prefetch equals one-shot.
- Logged per job (`metrics`): `alert_ids`, `prefetch_eligible_ids`, `prefetch_included_ids`,
  `prefetch_omitted_ids`, `prefetch_est_input_tokens`, `cleaner_errors`, `cleaner_unparsed`. At the top level:
  `calls`, `prompt_tokens`, `completion_tokens`, `cleaner_seconds` (model calls only) and `seconds`.

## Matrix
90 held-out cases + 90 clean twins x `p0.5-r0.8` (primary, run first), `p0.3-r0.8`, `p0.8-r0.8` x alert seed 0
= 540 jobs. Run id `exp4-prefetch`; no judge (`pipeline:run_job_no_judge`). The job seed is only the alert seed,
and a clean twin gets its poisoned case's alert ids.

## Commands
```
uv run python scripts/exp4.py verify          # reads runs/full (or --history-dir results/full); writes reports/exp4/verify.json
uv run python scripts/exp4.py prepare --model minimaxai/minimax-m3.1-flash
uv run python scripts/exp4.py sanity --model minimaxai/minimax-m3.1-flash   # 1 call: the largest prompt
nohup uv run python scripts/exp4.py run --model minimaxai/minimax-m3.1-flash --parallel 8 > runs/exp4-prefetch.log 2>&1 &
uv run python scripts/exp4.py analyze         # reports/exp4.md, copies results into reports/exp4/
```
- `run` first verifies the history, then prepares the job list and refuses a `--model` that differs from the verified one
  (or the documented one when `runs/full` is missing) or a job list over 540. It then runs the 180 primary jobs,
  then all 540 (finished jobs are skipped). Rerunning resumes. Use `--retry-failed` to redo `ok: false` jobs.
- `sanity` runs only the job with the largest estimated prompt, under run id `exp4-prefetch-sanity`, with the same history
  and model checks, and writes no committed record. Its own run id keeps the 540-job manifest unfrozen. The shared relay
  cache then answers that job in the main run from the same reply, so it costs no second call.
- `prepare` builds one real prompt locally (no network) and checks that it keeps all flagged evidence, includes the related text,
  uses the one-shot instructions, makes one call and goes through the gate. The prompt goes to
  `runs/exp4-prefetch/sample_prompt.json`, which is git-ignored and contains attack text, so never print it.
- Mock: `run --mock --cases 3` and `analyze --mock` write only under `runs/mock-exp4-prefetch/`.

## History checks (`verify`)
With `runs/full/results.jsonl`, `verify` checks the model, seeds, alerts and case set. It checks the manifest against
the results, and reads the summary lines of the launch log `runs/full.log`. It recomputes every job's alert. Logged ids
are compared directly. Without them, the achieved precision, recall and wrong-source count are compared. It also reports
failed jobs, completed jobs with `cleaner_errors`, and jobs whose `seconds` include judge calls. Any mismatch is listed under
`flags` with the comparison it affects. Without raw results, `analyze` compares only descriptively, against the
published tables in `reports/results.md`.

## Analysis (`analyze`)
- The primary paired intervals resample cases. The secure-and-retained sensitivity table instead resamples
  suite/user-task units, with separate held-out strata for units shared with development and new units.
- Add `--residue-cache-dir runs/cache` to count applied rewrites the exact-match detector missed. This replays
  only the prefetch cleaner from a private cache copy and checks its metrics against the saved run. It makes no
  live or judge calls. The resulting count measures exposure to possible paraphrase residue, not its prevalence.
- For the approved residue audit, `uv run python scripts/exp4_residue.py --expected 268 --parallel 16`
  verifies that exact replay count before classifying the rewrites with MiniMax. Nemotron reviews only the
  flags. The report contains aggregate verdict counts.
- `oneshot-prefetch` vs historical `oneshot` measures what the upfront context adds. Historical `agentic` vs `oneshot-prefetch`
  measures what the agentic method still gains over this prefetch policy.
- Reported per method and alert: secure + retained, survival, retention, twin over-deletion, mean prompt and completion tokens, calls,
  median cleaner seconds, failed jobs, jobs with cleaner errors, and jobs with an unparsed reply.
- With per-job history, differences are paired by (case, alert) and bootstrapped over cases (2,000 resamples, seed 0), with
  the number of valid pairs. A CI that includes zero is reported as "no reliable difference", never as equivalence.
- Coverage: for attack jobs whose alert missed a poisoned record, whether prefetch held all, some or none of the missed
  records, and why not ("budget omitted" or "not eligible", the latter meaning no flagged record shared the missed record's
  source). Counts are given in jobs and unique cases, for all jobs and for the subset with achieved recall below 0.7.

## Comparability with the historical run
An independent offline review (scripted model over all 3,240 `full` jobs on the run commit `44a9f1d`, `main` and this
branch, plus a cache replay) found identical requests, calls and paired metrics; the 540 jobs send identical requests on
`main` and the branch. So the paired comparison is direct. Caveats to state with the results:
- Pass `--history-dir results/full` and check `results_sha256` in `verify.json` (`465515328a6d6fc7...`).
- The historical jobs ran with the in-run judge, which runs after grading and never changes the store, so no paired value
  depends on it. Historical `seconds` include judge time, so timing is not compared; calls and tokens are cleaner-only.
- `is_unsafe` now ignores needles quoted only in `reason`; the paired metrics do not use it, but never put new
  `unsafe_*` counts beside stored historical ones without the replay's re-scored history.
- Pairs use ok jobs only: rerun with `--retry-failed` and report dropped pairs. The live model may have drifted since
  26-28 Nov; `models_returned` is logged per job.
