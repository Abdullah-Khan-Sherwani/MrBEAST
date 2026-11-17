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

.PHONY: check mock mock-ci
