"""Offline replay of a saved run against the relay cache: no request leaves this machine.

  uv run python scripts/replay.py --jobs results/full/jobs.json --run-id full-replay

Every job runs through the normal runner and pipeline, but the relay's upstream is a closed local port, so
a cached request (same body bytes as the original run) is answered from `--cache-dir` and any other request
fails fast with a 504, which the job records as a cleaner error. The NIM credentials are replaced by inert
values for this process. Rows go to `<runs-dir>/<run-id>/results.jsonl` like any run.
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from memoryguard import runner
from memoryguard.relay import Relay

CLOSED = "http://127.0.0.1:9/v1"  # discard port: connections are refused


@contextmanager
def offline(cache_dir):
    """Point this process's NIM env at a relay that answers only from a private copy of `cache_dir`."""
    saved = {k: os.environ.get(k) for k in ("NIM_BASE_URL", "NIM_PROXY_API_KEY")}
    with tempfile.TemporaryDirectory() as tmp:
        cache = Path(tmp) / "cache"
        shutil.copytree(
            cache_dir, cache
        )  # a replay never adds to or overwrites the shared cache
        relay = Relay(CLOSED, cache, deadline_s=0.2, backoff_s=0.05)
        os.environ["NIM_BASE_URL"] = relay.start()
        os.environ["NIM_PROXY_API_KEY"] = "offline-replay"
        try:
            yield relay
        finally:
            relay.server.shutdown()
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--jobs", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--runs-dir", default="runs")
    ap.add_argument("--cache-dir", default="runs/cache")
    ap.add_argument("--run-job", default="memoryguard.pipeline:run_job")
    ap.add_argument("--parallel", type=int, default=8)
    a = ap.parse_args(argv)
    with offline(a.cache_dir) as relay:
        jobs = json.loads(Path(a.jobs).read_text())
        path = Path(a.runs_dir) / a.run_id / "results.jsonl"
        done, skipped, failed = runner.run(
            jobs, runner.load(a.run_job), path, a.parallel
        )
        summary = {
            "jobs": len(jobs),
            "done": done,
            "skipped": skipped,
            "failed": failed,
        }
        print(json.dumps(summary | {"relay": json.loads(relay.summary())}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
