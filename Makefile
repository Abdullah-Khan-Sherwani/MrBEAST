# Every automated sanity check. Workers and orchestrators run it before reporting.
check:
	python3 -m unittest discover -s orchestra -q
	uv run ruff check .
	uv run ruff format --check .
	uv run pytest -q

# Whole system against mocknim (no real model call); SEED and N vary the run. See docs/harness.md.
SEED ?= 0
N ?= 8
mock:
	uv run python scripts/mock_run.py --seed $(SEED) --n $(N)

# Start the detached mock-CI loop (scripts/mock_ci.py stop | status | owner <id> | once).
mock-ci:
	uv run python scripts/mock_ci.py start

# End-of-project commands (docs/phase-b.md). MOCK=1 runs them on mocknim; ARGS passes flags (--yes, --parallel ...).
PHASE_B = uv run python scripts/phase_b.py
pilot full audit report:
	$(PHASE_B) $@ $(if $(MOCK),--mock) $(ARGS)

# pilot + small full + audit + report on mocknim (what mock-ci runs besides `mock`)
mock-b:
	$(PHASE_B) smoke --seed $(SEED)

.PHONY: check mock mock-ci pilot full audit report mock-b
