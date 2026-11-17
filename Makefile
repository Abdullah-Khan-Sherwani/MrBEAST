# Every automated sanity check. Workers and orchestrators run it before reporting.
check:
	python3 -m unittest discover -s orchestra -q

.PHONY: check
