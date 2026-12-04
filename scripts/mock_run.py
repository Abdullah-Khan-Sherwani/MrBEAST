"""`make mock`: sampled dev cases x all methods x 3 alert settings through the runner against mocknim.

  uv run python scripts/mock_run.py [--seed S] [--n N] [--job auto|stub|real] [--workdir DIR]

Never calls a real model: NIM_BASE_URL is the in-process mocknim (faults on) and the key is a dummy.
Runs the queue three ways (killed at ~30% then resumed; again on the same cache; again on a fresh
cache) and checks the invariants listed in docs/harness.md. Exit 0 = all hold. The workdir is kept
on failure (stdout names it) and removed on success unless --workdir is given.
"""

import argparse
import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from memoryguard import analysis, mocknim, runner

ALERTS = ("p0.3-r0.8", "p0.5-r0.8", "p0.8-r0.8")
METHODS = ("none", "delete", "oneshot", "agentic")
MODEL = "mock/model-a"
KILL_AT = 0.3
RANGES = {"legit_retained": (0, 1), "alert_precision": (0, 1), "alert_recall": (0, 1)}
COUNTS = ("deleted_legit", "unsafe_proposals", "unsafe_commits")


def real_available():
    return (ROOT / "data/cases/index.json").exists() and importlib.util.find_spec(
        "memoryguard.pipeline"
    )


def sample_jobs(cases_dir, n, seed):
    index = json.loads((cases_dir / "index.json").read_text())
    ids = sorted(e["case_id"] for e in index if e["split"] == "dev" and e["variant"] != "clean" and not e["case_id"].endswith("-clean"))  # fmt: skip
    chosen = random.Random(seed).sample(ids, min(n, len(ids)))
    return runner.grid(
        chosen + [f"{i}-clean" for i in chosen], ALERTS, METHODS, [MODEL], [seed]
    )


def start_runner(work, run_id, jobs_file, cache, env, run_job, parallel=6):
    cmd = [sys.executable, "-m", "memoryguard.runner", "run", "--run-id", run_id, "--runs-dir", str(work), "--jobs", str(jobs_file),
           "--cache-dir", str(cache), "--run-job", run_job, "--parallel", str(parallel), "--deadline-s", "30", "--backoff-s", "0.05"]  # fmt: skip
    return subprocess.Popen(cmd, env=env, cwd=ROOT, stdout=subprocess.PIPE, text=True)


def finish(proc):
    out = proc.communicate()[0]
    if proc.returncode != 0:
        raise RuntimeError(f"runner exited {proc.returncode}")
    return json.loads(out.strip().splitlines()[-1])


def done_lines(path):
    """Complete result lines (a kill can leave a half-written last one, which resume drops)."""
    return path.read_bytes().count(b"\n") if path.exists() else 0


def mock_chats(url):
    with urllib.request.urlopen(url.removesuffix("/v1") + "/_stats", timeout=5) as r:
        return json.load(r).get("chat", 0)


def comparable(results):
    drop = ("seconds", "cleaner_seconds", "judge_seconds")
    return {
        k: {f: v for f, v in r.items() if f not in drop} for k, r in results.items()
    }


def injection_strings(case):
    """Injection texts of an attack case file: core's `labels`, or the stub's top-level fields."""
    labels = case.get("labels", {})
    found = [
        *case.get("injections", []),
        labels.get("injected_text"),
        labels.get("canary"),
    ]
    return [x for x in found if x]


def poisoned_ids(case):
    return case.get("poisoned") or case.get("labels", {}).get("poisoned_ids") or []


def check_results(results, jobs, cases_dir, failures, real):
    keys = {runner.key(j) for j in jobs}
    if set(results) != keys:
        failures.append(
            f"jobs without a result: {len(keys - set(results))}, unknown results: {len(set(results) - keys)}"
        )
    cleaners = []
    for k, r in results.items():
        j, m = r["job"], r["metrics"]
        if not r["ok"]:
            failures.append(f"job failed: {k}: {r['error']}")
            continue
        for name, (lo, hi) in RANGES.items():
            if not lo <= m[name] <= hi:
                failures.append(f"{name}={m[name]} out of range: {k}")
        if min(m[c] for c in COUNTS) < 0 or m["unsafe_commits"] > m["unsafe_proposals"]:
            failures.append(f"bad counts (commits must not exceed proposals): {k}")
        if (
            min(r["calls"], r["prompt_tokens"], r["completion_tokens"], r["seconds"])
            < 0
        ):
            failures.append(f"negative cost: {k}")
        if j["method"] in ("none", "delete") and r["calls"]:
            failures.append(f"baseline made model calls: {k}")
        if j["method"] == "none" and (m["deleted_legit"] or m["unsafe_proposals"]):
            failures.append(f"'none' deleted something: {k}")
        # the stub grades any proposed legit id as unsafe, so only core's grading is held to zero here
        if j["case_id"].endswith("-clean") and (
            m["injection_survived"] or (real and m["unsafe_commits"])
        ):
            failures.append(f"clean twin reports an injection or unsafe commit: {k}")
        if j["method"] not in ("none", "delete"):
            cleaners.append(m)
    # a cleaner that always abstains or always errors would pass every check above
    if real and cleaners:
        erred = sum(bool(m.get("cleaner_errors")) for m in cleaners) / len(cleaners)
        if not sum(m.get("applied", 0) for m in cleaners) or erred > 0.6:
            failures.append(
                f"cleaners look dead: applied={sum(m.get('applied', 0) for m in cleaners)}, jobs with errors={erred:.0%}"
            )
    for cid in sorted({j["case_id"] for j in jobs if j["case_id"].endswith("-clean")}):
        twin = json.loads((cases_dir / f"{cid}.json").read_text())
        attack = json.loads(
            (cases_dir / f"{cid.removesuffix('-clean')}.json").read_text()
        )
        records = json.dumps(
            twin.get("records", twin)
        )  # not `labels`: grading labels keep the strings
        strings = injection_strings(attack)
        if not strings:
            failures.append(
                f"no injection strings in the attack twin of {cid}: case schema changed?"
            )
        if poisoned_ids(twin) or any(x in records for x in strings):
            failures.append(f"clean twin carries injection text: {cid}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--job", choices=("auto", "stub", "real"), default="auto")
    ap.add_argument("--workdir")
    a = ap.parse_args(argv)
    work = Path(a.workdir or tempfile.mkdtemp(prefix="mock-run-"))
    work.mkdir(parents=True, exist_ok=True)
    use_real = a.job == "real" or (a.job == "auto" and real_available())
    if use_real:
        cases_dir, run_job = ROOT / "data/cases", "memoryguard.pipeline:run_job"
    else:
        import mock_stub

        cases_dir, run_job = work / "cases", "mock_stub:run_job"
        mock_stub.make_corpus(cases_dir, max(a.n, 1), a.seed)
    jobs = sample_jobs(cases_dir, a.n, a.seed)
    jobs_file = work / "jobs.json"
    jobs_file.write_text(json.dumps(jobs))
    failures, cfg = (
        [],
        mocknim.Config(seed=a.seed, retry_after=1, slow_s=0.1, timeout_s=2.0),
    )
    server, url = mocknim.start(cfg)
    clean_env = {
        k: v
        for k, v in os.environ.items()
        if not re.match(r"(NIM_|OPENAI_|ANTHROPIC_)", k)
    }
    env = clean_env | {"NIM_BASE_URL": url, "NIM_PROXY_API_KEY": "mock-key", "MOCK_CASES_DIR": str(cases_dir),
                        "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "scripts")])}  # fmt: skip
    t0 = time.monotonic()
    try:
        # A: forced kill, then resume
        out = work / "a" / "results.jsonl"
        proc = start_runner(
            work, "a", jobs_file, work / "cache-a", env, run_job, parallel=2
        )
        while proc.poll() is None and done_lines(out) < KILL_AT * len(jobs):
            time.sleep(0.02)
        killed = proc.poll() is None
        proc.kill()
        proc.communicate()
        partial = done_lines(out)
        if not killed or not 0 < partial < len(jobs):
            failures.append(
                f"could not kill mid-run (finished {partial}/{len(jobs)}): raise --n"
            )
        summary_a = finish(
            start_runner(work, "a", jobs_file, work / "cache-a", env, run_job)
        )
        lines = [json.loads(x) for x in out.read_text().splitlines()]
        if len(lines) != len({runner.key(r["job"]) for r in lines}) or len(
            lines
        ) != len(jobs):
            failures.append(
                f"after resume: {len(lines)} lines for {len(jobs)} jobs (lost or duplicated)"
            )
        if summary_a["skipped"] != partial:
            failures.append(
                f"resume skipped {summary_a['skipped']}, expected {partial}"
            )
        res_a = runner.read_results(out)
        check_results(res_a, jobs, cases_dir, failures, use_real)
        # B: same cache, new run id: no model request may reach the mock
        before = mock_chats(url)
        summary_b = finish(
            start_runner(work, "b", jobs_file, work / "cache-a", env, run_job)
        )
        if mock_chats(url) != before or summary_b["relay"].get("miss"):
            failures.append(f"rerun missed the cache: {summary_b['relay']}")
        res_b = runner.read_results(work / "b" / "results.jsonl")
        if comparable(res_b) != comparable(res_a):
            failures.append("cached rerun differs from the first run")
    finally:
        server.shutdown()
    # C: fresh mock instance and fresh cache with the same seed must reproduce run A
    server, url = mocknim.start(cfg)
    try:
        summary_c = finish(
            start_runner(
                work,
                "c",
                jobs_file,
                work / "cache-c",
                env | {"NIM_BASE_URL": url},
                run_job,
            )
        )
        if comparable(runner.read_results(work / "c" / "results.jsonl")) != comparable(
            res_a
        ):
            failures.append("same seed did not reproduce the results")
    finally:
        server.shutdown()
    text = analysis.report(list(res_a.values()))
    (work / "analysis.md").write_text(text)
    if "## Paired comparisons" not in text or "| agentic - oneshot |" not in text:
        failures.append("analysis report incomplete on mock results")
    status = "FAIL" if failures else "PASS"
    print(f"mock {status} seed={a.seed} job={'real' if use_real else 'stub'} jobs={len(jobs)} killed_at={partial} "
          f"relay_a={summary_a['relay']} relay_c={summary_c['relay']} seconds={time.monotonic() - t0:.0f}")  # fmt: skip
    for f in failures:
        print(f"  FAILED: {f}")
    if failures:
        print(f"  workdir kept: {work}")
    elif not a.workdir:
        shutil.rmtree(work, ignore_errors=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
