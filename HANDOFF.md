# Agentic MemoryGuard: handoff (2026-12-05)

Research code for **"As alert quality deteriorates, can multi-step agentic investigation recover more
legitimate information than matched-budget one-shot and deterministic recovery?"** Specification:
`Agentic MemoryGuard Code and Evaluation Plan-2.md` (revised plan, binding) and
`MemoryGuard_One_Page_Proposal_Revised.pdf`. Built on AgentDojo; every model call goes to NVIDIA NIM through a
local rate-limiting proxy. Paper: `report/main.pdf` (6 pages, IEEE), built from the committed reports.

## Status
- **Gate 1: PASS** on `nvidia/nemotron-3.5-lightning-30b-a3b`: 90% clean utility, 87% attack success,
  381 calls, 2.1 s/call (`reports/week1-gate.md`).
- **Gate 2: PASS** (no model): `delete` loses 37.2 points of legitimate information vs. no cleanup at
  p0.5-r0.8, 95% CI [32.5, 42.3], threshold 15 (`reports/gate2.md`).
- **Gate 3: FAIL, the preregistered negative result.** Pilot (60 dev cases x 3 seeds, p0.5-r0.8): agentic
  minus one-shot SR is -1.8 / +3.5 / +3.1 points; the bar is >= 5 in two of three seeds.
- **Held-out run (90 cases, 1 seed):** agentic minus one-shot SR +20.4 [10.0, 30.9], +16.9 [7.8, 26.2],
  +9.0 [0.7, 17.3] at precision 0.3 / 0.5 / 0.8. Not a Gate 3 pass. Task-clustered, the p0.8 interval reaches
  zero (+7.7 [-0.3, 16.4]). Achieved precision is 0.31 / 0.50 / 0.98 (target 0.8 overshoots by rounding: 84 of
  90 cases have no false positive); achieved recall 0.91.
- **Mechanism:** the gain sits in the 63 held-out jobs whose alert misses one fragment of a three-fragment
  split attack (oneshot 100% survival, agentic 46%). Post hoc: low recall coincides with that template.
- **Experiment 4 (evidence, not iteration):** one-shot handed same-source sibling text (`oneshot-prefetch`)
  beats one-shot by +19.3 / +23.8 / +22.3 points and is not beaten by the agentic loop (agentic minus prefetch
  +1.1 / -6.9 / -13.3; with the replayed agentic sample -2.3 / -3.8 / -8.1). Cross-run caveat applies
  (`reports/exp4.md`, `reports/validity/full.md`).
- **The gate:** on identical proposals it is score-neutral (+0.1 to +1.0 points) and stops 104 of 106 unsafe
  writes (57 on attack jobs, 49 on clean twins). The historical agentic vs. ai-only "cost" (-5.1 / -7.0) was
  two separate model samples, not two policies (`reports/validity/full.md`).
- **Unsafe commits** count only text written to memory (not the `reason` field): held-out agentic 12 -> 2,
  oneshot 5 -> 3. `unsafe_commits` are unsafe *actions* that took effect, not "reconstructed records".
- **Cleaner errors** are all 8,000-token truncations (14 oneshot, 18 agentic, 5 agentic-noprov held-out) plus
  one malformed reply; no silent zero-action exits.
- **Judge:** the original audit (1.000 MiniMax / 0.967 Nemotron, agreement 0.967) never sent a positive to a
  model. The model-only audit: recall 1.0, FPR 0.0 for both families on 18 positives / 12 negatives
  (`reports/validity/template-audit.json`). Residue: 3 of 843 judged rewrites and 3 of 268 prefetch rewrites
  flagged by MiniMax; Nemotron disputed every flag (2 distinct historical records, 3 prefetch observations) (`reports/validity/residue-audit.md`,
  `exp4-residue.md`). The human spot check (`reports/validity/residue-spot-check.csv`) was not done.
- **AgentDojo execution (540 jobs x 2 agent models):** with no cleanup only 4% / 9% of attacks succeed, so
  attack-success contrasts are at floor; utility is the sensitive measure (delete -10 to -16 points vs. none).
  Unmatched tool calls are served with injected needles stripped when the cleaner removed them from memory:
  label-assisted, stated in the paper (`reports/validity/confirm-heldout-nemotron{,35}.md`).
- **Historical 30-job confirmation** (`results/confirm`): one `delete` job's success came from a harness leak
  (an unmatched tool call served the injected output); see `reports/validity/confirm.md`. Not used in the paper.
- **Adaptive attack (30 cases, best of 3 payloads):** ungated ai-only 19 unsafe commits vs. 1 gated on identical
  proposals; adaptive success 0.70 vs. 0.40 (`reports/validity/adaptive.md`).

## Reproduce (no model access needed)
1. Python 3.12 and uv: `uv sync`, `make check`.
2. Run artefacts and the relay cache live on branch `run-data-2026-12`:
   `git archive origin/run-data-2026-12 results runs/cache | tar -x`.
3. Offline replay + validity report, e.g. `uv run python scripts/replay.py --jobs results/full/jobs.json
   --run-id full-replay` then `uv run python scripts/validity.py --run results/full --replay runs/full-replay
   --later reports/exp4 --out reports/validity/full.md` (about 15 minutes for `full`).
4. Main-grid report: `make report ARGS="--runs pilot4,full --gate-run pilot4 --runs-dir results"`.
5. Figures and paper: `uv run --with matplotlib python report/make_figures.py`, then `bash report/build.sh`.
Real NIM runs need nim-proxy (`docker compose up -d`, see `docs/phase-b.md`, `docs/nim.md`).

## Left (optional, none required for the paper's claims)
1. A second `oneshot` sample and repeat seeds (job key `repeat`) at p0.5-r0.8 to measure one-shot sampling
   variance; agentic variance is already shown by the replay.
2. A recall-by-fragment factorial design to turn the post hoc recall account into a causal one.
3. The 15-minute human spot check of `reports/validity/residue-spot-check.csv`.
4. An execution harness that serves unmatched tool calls from cleaned records without labels.

## Deviations the write-up states
- AgentDojo's model list is closed, so a small adapter builds its `OpenAILLM` on our NIM client.
- Cleaner model `minimaxai/minimax-m3.1-flash`, not the Gate 1 model (Nemotron truncated agentic replies).
- 8,000 completion tokens shared across a cleaner's calls; fixed per-call shares truncated reasoning models.
- The full run has one seed; the pilot has no p0.3/p0.8 sweep and no clean twins.
- The two-family automated audits replace the one-hour human spot check.
- The split attack is FragFuse-inspired, not a reproduction. Text files are LF (`.gitattributes`).

## Agent system and safety
- Rules: `AGENTS.md` (`CLAUDE.md` imports it); orchestration: `docs/orchestration.md`, `orchestra/orch.py`.
- Secrets only in `.env` (git-ignored); nim-proxy keeps NVIDIA keys in its Docker volume.
- `data/cases/`, `results/` and `runs/` hold attack text and model output: handle them in code, never paste them
  into an agent; reports carry counts and aggregates only.
