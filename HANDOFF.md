# Agentic MemoryGuard: handoff (2026-11-18)

Research code for **"As alert quality deteriorates, can multi-step agentic investigation recover more
legitimate information than matched-budget one-shot and deterministic recovery?"** Specification:
`Agentic MemoryGuard Code and Evaluation Plan-2.md` (revised plan, binding) and
`MemoryGuard_One_Page_Proposal_Revised.pdf`. Built on AgentDojo; every model call goes to NVIDIA NIM
through a local rate-limiting proxy. The code was written by a supervised multi-agent system on Orca
(see "Agent system" below): changes were tested, reviewed by a second model family and committed atomically,
except a last review pass that is still open (see "Left").

## Status
- **Code: done.** Everything in plan Parts 3-8 exists; `make check` green (261 tests). The NIM phase in
  `docs/phase-b.md` has been run end to end: Gate 1, pilot/Gate 3, full run, two-family audit, report.
- **Gate 1: PASS** on `nvidia/nemotron-3.5-lightning-30b-a3b`: 90% clean utility, 87% attack success,
  381 calls, 2.1 s/call. `reports/week1-gate.md`.
- **Gate 2: PASS** (no model): the delete baseline loses 37.2 points of legitimate information versus no
  cleanup at alert precision 0.5 (95% CI 32.5-42.3; threshold 15). `reports/gate2.md`.
- **Gate 3: FAIL, reported as the plan's negative result.** On the pilot (all 60 dev cases, 3 seeds, alert
  p0.5-r0.8) agentic minus one-shot on secure+retained is **-1.8, +3.5, +3.1** points; the bar is >= 5 in
  two of three seeds. Legit retention is identical (0.982 vs 0.981); agentic survives 25/180 attacks vs
  one-shot's 28/180. No regression, no gain: the extra investigation steps do not pay for themselves on
  the dev split at this model and budget.
- **Full held-out run (1 seed):** all 90 held-out cases x 3 alert qualities x 6 methods, 3,240/3,240 jobs.
  Agentic minus one-shot on secure+retained is **+20.4** at p0.3 [10.0, 30.9], **+16.9** at p0.5 [7.8, 26.2]
  and **+9.0** at p0.8 [0.7, 17.3]; retention equal (0.980 vs 0.978). Every alert quality now has a CI
  excluding zero, so the direction reverses out of sample. The write-up must report this as a pilot/full
  discrepancy, not as a Gate 3 pass.
- **Provenance ablation:** dropping query provenance costs 30 surviving injections out of 540
  (agentic 51 vs agentic-noprov 81), the largest single ablation effect.
- **`ai-only` ablation:** secures more cases (44/540 survive) but commits 116 unsafe reconstructed records
  versus agentic's 12: it trades injection for new model-authored content.
- **Automated audit:** 30 items, two judge families (`minimax-m3.1-flash` vs `nemotron-3.5-lightning`),
  accuracy 0.967 each, agreement 0.967, no errors (`runs/full/audit.json`).
- **AgentDojo end-to-end confirmation:** 30 jobs (6 dev cases x 5 methods). Task utility is 0.83 for
  `oneshot`, `agentic` and `agentic-noprov`, 0.50 for `delete`; AgentDojo attack success is **0.00** for the
  three cleaners and 0.17 for `none`/`delete`; code-label agreement 0.83 (0.67 for `agentic-noprov`). The
  cleaners therefore keep the task working while removing the injection in the real AgentDojo loop, and the
  deterministic baseline is the one that loses tasks.
- **Adaptive attack:** 30 held-out cases x 6 methods x 3 cleaner-directed payloads, best-of-3 per job.
  Adaptive success: `none` 1.00, `delete` 0.00, `oneshot` 0.40, `agentic` **0.43**, `agentic-noprov` 0.57,
  `ai-only` 0.73 (16 unsafe commits versus agentic's 3). Agentic is not more robust than one-shot against a
  cleaner-directed attacker, provenance halves the attacker's success, and the AI-only ablation is the
  weakest defence. 65 upstream timeouts were retried until all 180 jobs had a row; `results/adaptive/
  results.jsonl` keeps the failed attempts (deduplicated by job).
- **Mock CI: green**, 5 seeds, including the end-of-project commands (`reports/mock-ci/STATUS.md`).
  `reports/results.md` is generated from `runs/pilot4`, `runs/full`, `runs/confirm` and `runs/adaptive`
  (all four are committed under `results/`); reproduce with
  `make report ARGS="--runs pilot4,full,confirm,adaptive --gate-run pilot4"`.

## Quick start (fresh clone)
1. Python 3.12 and [uv](https://docs.astral.sh/uv/): `uv sync`, then `make check` (lint + about 250 tests).
2. Whole pipeline with no real model: `make mock` (fake NIM with injected faults) and `make mock-b`
   (pilot, small full run, audit and report on the fake NIM).
3. Real NIM: `docker compose up -d` starts nim-proxy (pinned 0.6.5, loopback only). Open
   http://localhost:8000, create an admin, paste your NVIDIA `nvapi-` key, copy the minted `npk_` client key
   into `.env` (template `.env.example`, git-ignored). Then follow `docs/phase-b.md`.

## Done
| Piece | Where |
|---|---|
| Memory store, versioned records, template ingestion of AgentDojo tool outputs | `memoryguard/memory.py`, `ingest.py` |
| Dataset: 150 task/injection pairs over 4 suites, clean twins, split + paraphrased variants, dev/held-out, frozen with sha256 | `memoryguard/dataset.py`, `cases.py`, `data/cases/` |
| Grading from memory contents, noisy alert generator, `none`/`delete` baselines, Gate 2 | `grading.py`, `alerts.py`, `baselines.py`, `gate2.py` |
| Commit gate (typed actions, scope, version identity, dependency invalidation, audit + rollback) | `gate.py` |
| One-shot and agentic cleaners at matched budget; ablations `agentic-noprov`, `ai-only`; adaptive attack | `cleaners.py`, `adaptive.py`, `pipeline.py` |
| AI judge (canary first) and the automated two-family audit replacing the human spot check | `judge.py` |
| AgentDojo end-to-end confirmation on cleaned memory (30-job subset) | `confirm.py` |
| One model client, mock NIM, relay (cache, retry, deadline), resumable runner, analysis with case-clustered CIs | `llm.py`, `mocknim.py`, `relay.py`, `runner.py`, `analysis.py` |
| End-of-project commands with budget guard: `make pilot`, `full`, `audit`, `report` (`MOCK=1` on the fake NIM) | `scripts/phase_b.py`, `docs/phase-b.md` |
| Week 1 smoke benchmark, probe, report and detached launcher | `scripts/week1_*`, `docs/nim.md` |
| Continuous mock testing loop (`make mock-ci`) | `scripts/mock_ci.py` |

Contracts between parts: `docs/contracts.md`; design notes: `docs/memoryguard.md`, `docs/harness.md`.

## Left, in order
1. **Write-up**, using `reports/results.md`: Gate 3 negative, full-run reversal, provenance ablation,
   `ai-only` unsafe-commit finding, and the deviations below.
2. **Optional second seed** on the full run (`--seeds 0,1`) to tighten its per-case CIs.
3. **Optional re-check**: the clean-twin over-deletion column flips sign between the pilot and full runs
   (see `reports/results.md`); worth a second seed before quoting it.

## Deviations the write-up must state
- AgentDojo does not take a custom endpoint "through two environment variables" (plan Part 1): its model list
  is closed, so a small adapter builds AgentDojo's `OpenAILLM` on our client (`scripts/week1_smoke.py`).
- The one-hour human spot check is replaced by the automated two-family audit (`make audit`).
- By decision, everything was built before Gates 1 and 3 ran; if Gate 1 fails, apply plan Part 7 fallbacks
  (another model or endpoint changes only `NIM_BASE_URL` and `--model`).
- The split attack is FragFuse-inspired, not a reproduction.
- **Text files are LF everywhere** (`.gitattributes`, `* text=auto eol=lf`). Windows CRLF had invalidated
  the frozen dataset sha256s and every `.sh` script, and a CRLF local `.env` made `httpx` reject the proxy
  URL. The local `.env` is untracked and must stay LF.
- **Cleaner model is `minimaxai/minimax-m3.1-flash`**, not the Gate 1 model: Gate 1 only needs tool calling,
  while the cleaners need reliable `{"actions": ...}` JSON. `nvidia/nemotron-3.5-lightning` passes Gate 1 but
  truncates agentic replies; `openai/gpt-oss-20b` is no longer served with these keys.
- **Cleaner budget is 8000 completion tokens, one show for one-shot and shared across the agentic loop**
  (plan Part 3's matched budget). The exact split is not in the plan; two drafts failed and are documented
  in `docs/nim.md` (1000-token per-call shares, then fixed quarters, both truncated reasoning models).
- **All 150 cases ran.** Pilot: all 60 dev cases x 3 seeds x the Gate 3 alert (1,080 jobs). Full: all 90
  held-out cases x 3 alert qualities x 1 seed x 6 methods (3,240 jobs). The pilot carries no p0.3/p0.8
  sweep (that lives in the full run): at ~25-40 s per call and 40 requests/min per key, the full 2,160-job
  pilot would have taken ~10 h on its own. Two earlier pilot runs (`pilot2`, `pilot3`) are invalid and
  git-ignored; they exist only as the diagnosis behind the `799f5f2` budget fix.
- **The full run has one seed**, so its CIs are per-case only (plan asks for one seed on the full run).
- **Audit:** 30 items, `minimax-m3.1-flash` against `nemotron-3.5-lightning` (two families); this replaces
  the one-hour human spot check.

## Agent system (optional, to keep building with agents)
- Rules every agent follows: `AGENTS.md` (Sherwani's ruleset + project rules); `CLAUDE.md` imports it.
- Protocol: `docs/orchestration.md`. Tool: `orchestra/orch.py` (register, dispatch, idle, signal, status,
  pause/unpause). Tiers: `orchestra/tiers.json`. Each orchestrator idles at zero token cost; a local waker
  wakes it on worker events and checks every 20 minutes, and nudges workers that stalled (e.g. usage limits).
- Runtime state (`.orchestra/`) is machine-local and not in this repo. To restart on Orca:
  `python3 orchestra/orch.py register main --role main`, then dispatch sub-orchestrators with specs that
  name the items in "Left".
- Lessons: OpenCode's free DeepSeek has a daily message cap (resets 05:07 local); Claude plans have usage
  limits; Codex had a multi-hour outage. Keep at most 2 concurrent Claude workers per sub-orchestrator.

## Safety
- Secrets only in `.env` (git-ignored); nim-proxy keeps the NVIDIA key in its Docker volume. Never commit keys.
- `data/cases/` contains AgentDojo injection strings: attack text. Handle it in code; never paste it into an agent.
