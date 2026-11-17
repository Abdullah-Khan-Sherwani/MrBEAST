# Every automated sanity check. Workers and orchestrators run it before reporting.
check:
	python3 -m unittest discover -s orchestra -q
	uv run ruff check .
	uv run ruff format --check .
	uv run pytest -q

.PHONY: check
