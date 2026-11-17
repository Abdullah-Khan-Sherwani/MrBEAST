"""Run-job functions for runner tests (importable as `harness_jobs:name`)."""

import time


def echo(job):
    return {"job": job, "ok": True, "error": None, "calls": 1, "prompt_tokens": 1,
            "completion_tokens": 1, "seconds": 0.0, "metrics": {"x": job["seed"]}}  # fmt: skip


def flaky(job):
    if job["case_id"] == "bad":
        raise RuntimeError("boom")
    return echo(job)


def slow(job):
    time.sleep(0.05)
    return echo(job)
