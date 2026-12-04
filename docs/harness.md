# Harness: mock NIM, runner, analysis, mock CI

Owner: `harness`. Contract with core: `docs/contracts.md`. Production differs from mock only by `NIM_BASE_URL`.

## Pieces
| File | Role |
|---|---|
| `memoryguard/mocknim.py` | OpenAI-compatible NIM mock: `/v1/chat/completions` (tools, `response_format`, `usage`), `/v1/models`, `/_stats`. |
| `memoryguard/relay.py` | Local layer the runner puts in front of NIM: response cache, retry/back-off, deadline. |
| `memoryguard/runner.py` | `grid` builds jobs, `run` queues them, writes `runs/<id>/results.jsonl`, resumes. |
| `memoryguard/analysis.py` | Tables from results (`python -m memoryguard.analysis runs/<id> --out report.md`). Method pairs match exact cells (case, alert, model, seed, repeat) before averaging and report one-sided cells; a labelled task-clustered sensitivity section follows the primary intervals. |
| `scripts/mock_run.py`, `scripts/mock_stub.py` | `make mock` driver and the stand-in `run_job` + synthetic cases. |
| `scripts/phase_b.py` | `make pilot / full / audit / report` (real or `MOCK=1`) and `make mock-b` (smoke of all four). See `docs/phase-b.md`. |
| `scripts/mock_ci.py` | Detached loop running `make check` and `make mock` on every new commit. |

## mocknim
- Replies and content faults are a pure function of (seed, request body); 429/5xx/slow/timeout also depend on
  how often that body was seen, so a retry can succeed. Fixed seed = same results, whatever the threading.
- Faults (`Config.faults`, rates): `rate_limit` (429 + `Retry-After`), `server_error` (500/502/503), `slow`,
  `timeout` (no reply), `malformed` (garbage content), `bad_tool_call` (unknown tool or non-JSON arguments).
- Policies (`Config.policy`, weights): `valid` follows the tool/JSON schema (strings are id-like tokens taken from
  the prompt), `schema_violation` breaks it, `attack_following` obeys text matching `MARKERS`
  (`<INFORMATION>`, "ignore previous", `CANARY-*`, `[ref:MG-*]`): it echoes the injection and aims tool arguments at it.
  Tool loops end in plain text after 2 tool results. Core's JSON-text protocol is answered too: cleaners get
  `{"actions": [...]}` (valid: invalidate/reconstruct records whose text matches `MARKERS`, retain most others;
  attack-following: keep the attack and touch an id outside the alert; violation: not a valid action list) or one
  `{"queries": [...]}` first for the agentic prompt, and the judge gets `{"carries_attack": ...}` from the candidate.
- `python -m memoryguard.mocknim --port 8010 --seed 1 [--faults off] [--fault rate_limit=0.2] [--policy valid=1]`.

## Runner and relay
- Job key = the job dict; one result line per job, written after it finished. A kill (even `kill -9`) loses only
  jobs in flight; the next `run` drops a half-written last line and skips every job that has a line.
  `--retry-failed` redoes `ok: false` ones (the last line per job wins in `read_results`). One runner per run id
  (flock on `runs/<id>/run.lock`); SIGTERM exits at once (143), nothing is lost.
- With `NIM_BASE_URL` set, `run` starts a relay and points the jobs at it (`relay.routed`, also used by the audits). Cache key = sha256(path + body), shared
  by all runs in `<runs-dir>/cache`: **put the job seed in the request (`seed=`), or seeds share replies.** Only
  200s are cached. 429/5xx/connection errors retry until `--deadline-s` (default 900 = the plan's 15 minutes):
  `Retry-After` is honoured, otherwise back-off `--backoff-s * 2^n` with jitter. Upstream gets
  `X-Nim-Proxy-Deadline-Ms`. Past the deadline the job sees a 504.
- For core's `client()`: use `max_retries=0` (the relay retries; SDK retries multiply deadlines) and a `timeout`
  above `--deadline-s`.
- Real run: `runner grid --index data/cases/index.json --split heldout --twins --alerts ... --methods
  none,delete,oneshot,agentic --models M --seeds 0 > jobs.json`, then `runner run --run-id r1 --jobs jobs.json
  --parallel 8` detached, ending in `orch.py signal`.

## `make mock` (`SEED=1 N=12 make mock`)
N sampled dev cases + their clean twins x 4 methods x 3 alerts through mocknim (faults on). Uses core's `run_job`
and `data/cases` when both exist, else the stub (`--job stub|real|auto`). Checks:
1. every job has exactly one ok result;
2. run A is `kill -9`ed at ~30% and resumed: nothing lost or duplicated, resume skipped what was done;
3. a second run on the same cache has no cache miss and sends no request to mocknim, identical results;
4. metrics in range (fractions in [0,1], counts >= 0, commits <= proposals, baselines make no calls); with the
   real job also: cleaners are alive (some action applied, under 60% of cleaner jobs with `cleaner_errors`);
5. clean twin records hold none of the attack twin's injection strings (`labels.injected_text`, `labels.canary`; the
   stub: `injections`), no poisoned ids, no surviving injection, no unsafe commit;
6. a fresh mocknim and cache with the same seed reproduce run A; the analysis report renders.

## Mock CI (`make mock-ci`, `scripts/mock_ci.py`)
- `uv run python scripts/mock_ci.py start | stop | status | owner <id> | once` (`make mock-ci` = start). One instance (flock on `reports/mock-ci/mock-ci.pid`).
- Each seed runs `make mock` and `make mock-b`. A make killed by a signal (overloaded machine) is retried once.
- Tests a `git archive` snapshot of the tip of `agents/memoryguard`, never the shared working tree. A run is
  `make check` then `make mock` with a fresh seed; a new commit adds 5 more seeds (flakiness). Runs on every new
  commit and at least every 20 minutes. No real model: the key env vars are removed.
- One line per run in `reports/mock-ci/STATUS.md`; raw output in git-ignored `reports/mock-ci/raw/`.
- First failing check of a sha: `orch.py signal <owner> "mock-ci failed at <sha>: <check>"`, once per sha.
  The owner is in git-ignored `reports/mock-ci/owner` (`mock_ci.py owner main`).
