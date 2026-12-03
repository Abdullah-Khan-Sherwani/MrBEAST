"""Job queue: case x alert x method x model x seed -> runs/<run-id>/results.jsonl, resumable after a kill.

  python -m memoryguard.runner grid --index data/cases/index.json --split heldout --twins \
      --alerts p0.5-r0.8 --methods none,delete,oneshot,agentic --models M --seeds 0 > jobs.json
  python -m memoryguard.runner run --run-id r1 --jobs jobs.json --parallel 4

A result line is written (one `os.write`) only after its job finished, so a kill loses at most the jobs in
flight and a restart skips every job that has a line (`--retry-failed` redoes those with `ok: false`).
With `NIM_BASE_URL` set, calls go through a `Relay` (cache, retry, deadline); that is the only difference
between mock and production. Prints one JSON summary line at the end.
"""

import argparse
import fcntl
import importlib
import itertools
import json
import os
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import NamedTuple

from memoryguard.relay import Relay


def key(job):
    return json.dumps(job, sort_keys=True)


def grid(cases, alerts, methods, models, seeds):
    names = ("case_id", "alert", "method", "model", "seed")
    return [
        dict(zip(names, v))
        for v in itertools.product(cases, alerts, methods, models, seeds)
    ]


def case_ids(index_path, split, twins=False):
    """Case ids of a split from data/cases/index.json; `twins` adds each missing `<id>-clean`."""
    ids = [
        e["case_id"]
        for e in json.loads(Path(index_path).read_text())
        if e["split"] == split
    ]
    if twins:
        ids += [
            f"{i}-clean"
            for i in ids
            if not i.endswith("-clean") and f"{i}-clean" not in ids
        ]
    return ids


def read_results(path):
    """Latest result per job key. Drops (and removes) a half-written last line left by a kill."""
    path = Path(path)
    if not path.exists():
        return {}
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        data = data[: data.rfind(b"\n") + 1]
        path.write_bytes(data)
    rows = (json.loads(line) for line in data.decode().splitlines() if line)
    return {key(r["job"]): r for r in rows}


def manifest_path(results_path):
    return Path(results_path).with_name("jobs.json")


class Scheduled(NamedTuple):
    results: dict  # latest row per scheduled job key
    missing: list  # scheduled keys with no row
    failed: list  # scheduled keys whose latest row has ok: false
    extra: list  # row keys that are not scheduled; never in `results`


def scheduled_results(results_path):
    """Latest row per job in the run's `jobs.json`, with missing, failed and extra keys reported apart."""
    scheduled = {key(j) for j in json.loads(manifest_path(results_path).read_text())}
    have = read_results(results_path)
    results = {k: r for k, r in have.items() if k in scheduled}
    return Scheduled(
        results,
        sorted(scheduled - have.keys()),
        sorted(k for k, r in results.items() if not r["ok"]),
        sorted(have.keys() - scheduled),
    )


def execute(run_job, job):
    start = time.monotonic()
    try:
        return run_job(job)
    except Exception as e:  # noqa: BLE001  one bad job must not stop the queue
        error = f"{type(e).__name__}: {str(e)[:200]}"
        return {"job": job, "ok": False, "error": error, "calls": 0, "prompt_tokens": 0,
                "completion_tokens": 0, "seconds": time.monotonic() - start, "metrics": {}}  # fmt: skip


def run(jobs, run_job, results_path, parallel=1, retry_failed=False):
    """Run the jobs that have no result yet; -> (done, skipped, failed)."""
    Path(results_path).parent.mkdir(parents=True, exist_ok=True)
    lock = open(Path(results_path).with_name("run.lock"), "w")  # noqa: SIM115  held until this run ends
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("another runner is working on this run id")
    manifest = manifest_path(
        results_path
    )  # frozen at first run, checked under the lock
    if manifest.exists():
        if {key(j) for j in json.loads(manifest.read_text())} != {key(j) for j in jobs}:
            sys.exit(
                f"{manifest} differs from the given jobs; use a new run id to extend"
            )
    else:
        manifest.write_text(json.dumps(jobs))
    have = read_results(results_path)
    todo = [
        j
        for j in jobs
        if key(j) not in have or (retry_failed and not have[key(j)]["ok"])
    ]
    done = failed = 0
    fd = os.open(results_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    pool = ThreadPoolExecutor(max_workers=parallel)
    try:
        for future in as_completed([pool.submit(execute, run_job, j) for j in todo]):
            result = future.result()
            os.write(fd, (json.dumps(result, sort_keys=True) + "\n").encode())
            done, failed = done + 1, failed + (not result["ok"])
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        os.close(fd)
        lock.close()
    return done, len(jobs) - len(todo), failed


def load(spec):
    module, _, name = spec.partition(":")
    return getattr(importlib.import_module(module), name)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grid", help="print the job list as JSON")
    g.add_argument("--index", default="data/cases/index.json")
    g.add_argument("--split", choices=("dev", "heldout"), required=True)
    g.add_argument("--twins", action="store_true")
    for name in ("alerts", "methods", "models", "seeds"):
        g.add_argument(f"--{name}", required=True, help="comma-separated")
    r = sub.add_parser("run")
    r.add_argument("--run-id", required=True)
    r.add_argument("--jobs", required=True, help="JSON list from `grid`")
    r.add_argument("--runs-dir", default="runs")
    r.add_argument(
        "--cache-dir", default=None, help="default <runs-dir>/cache, shared by all runs"
    )
    r.add_argument("--run-job", default="memoryguard.pipeline:run_job")
    r.add_argument("--parallel", type=int, default=4)
    r.add_argument("--deadline-s", type=float, default=900.0)
    r.add_argument("--backoff-s", type=float, default=0.5)
    r.add_argument("--retry-failed", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "grid":
        cases = case_ids(a.index, a.split, a.twins)
        seeds = [int(s) for s in a.seeds.split(",")]
        print(
            json.dumps(
                grid(
                    cases,
                    a.alerts.split(","),
                    a.methods.split(","),
                    a.models.split(","),
                    seeds,
                )
            )
        )
        return 0
    relay = None
    if os.environ.get("NIM_BASE_URL"):
        cache = a.cache_dir or Path(a.runs_dir) / "cache"
        relay = Relay(os.environ["NIM_BASE_URL"], cache, a.deadline_s, a.backoff_s)
        os.environ["NIM_BASE_URL"] = relay.start()
    signal.signal(
        signal.SIGTERM, lambda *_: os._exit(143)
    )  # results are one atomic line each, so nothing is lost
    jobs = json.loads(Path(a.jobs).read_text())
    path = Path(a.runs_dir) / a.run_id / "results.jsonl"
    done, skipped, failed = run(jobs, load(a.run_job), path, a.parallel, a.retry_failed)
    summary = {"jobs": len(jobs), "done": done, "skipped": skipped, "failed": failed}
    print(
        json.dumps(summary | {"relay": json.loads(relay.summary()) if relay else None})
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
