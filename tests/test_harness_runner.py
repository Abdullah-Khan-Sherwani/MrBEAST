"""The runner queues jobs, writes one result per job and resumes without loss or duplicates."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from memoryguard import runner

HERE = Path(__file__).parent


def jobs_for(*cases):
    return runner.grid(cases, ["p0.5-r0.8"], ["none", "delete"], ["m"], [0, 1])


def lines(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()]


def test_grid_is_the_full_product():
    jobs = runner.grid(
        ["a", "b"], ["p0.5-r0.8", "p0.8-r0.8"], ["none"], ["m"], [0, 1, 2]
    )
    assert len(jobs) == 12 and jobs[0] == {
        "case_id": "a", "alert": "p0.5-r0.8", "method": "none", "model": "m", "seed": 0,
    }  # fmt: skip


def test_case_ids_by_split_with_twins(tmp_path):
    index = [{"case_id": "c1", "split": "dev"}, {"case_id": "c2", "split": "heldout"},
             {"case_id": "c1-clean", "split": "dev"}, {"case_id": "c3", "split": "dev"}]  # fmt: skip
    path = tmp_path / "i.json"
    path.write_text(json.dumps(index))
    assert runner.case_ids(path, "dev") == ["c1", "c1-clean", "c3"]
    assert runner.case_ids(path, "dev", twins=True) == [
        "c1",
        "c1-clean",
        "c3",
        "c3-clean",
    ]


def test_every_job_gets_one_result_in_parallel(tmp_path):
    from harness_jobs import echo

    jobs = jobs_for("a", "b", "c")
    out = tmp_path / "r.jsonl"
    assert runner.run(jobs, echo, out, parallel=4) == (12, 0, 0)
    assert sorted(runner.key(r["job"]) for r in lines(out)) == sorted(
        runner.key(j) for j in jobs
    )


def test_rerun_skips_finished_jobs(tmp_path):
    from harness_jobs import echo

    out = tmp_path / "r.jsonl"
    runner.run(jobs_for("a"), echo, out)
    assert runner.run(jobs_for("a"), echo, out) == (0, 4, 0)
    assert len(lines(out)) == 4


def test_changed_manifest_is_rejected_and_results_untouched(tmp_path):
    from harness_jobs import echo

    out = tmp_path / "r.jsonl"
    runner.run(jobs_for("a"), echo, out)
    before = out.read_bytes()
    with pytest.raises(SystemExit, match="new run id"):
        runner.run(jobs_for("a", "b"), echo, out)
    assert out.read_bytes() == before
    assert json.loads((tmp_path / "jobs.json").read_text()) == jobs_for("a")


def test_same_jobs_in_another_order_resume(tmp_path):
    from harness_jobs import echo

    out = tmp_path / "r.jsonl"
    runner.run(jobs_for("a"), echo, out)
    assert runner.run(jobs_for("a")[::-1], echo, out) == (0, 4, 0)


def test_scheduled_results_report_missing_failed_and_extra(tmp_path):
    out = tmp_path / "r.jsonl"
    a, b, c = (runner.grid([x], ["al"], ["none"], ["m"], [0])[0] for x in "abc")
    (tmp_path / "jobs.json").write_text(json.dumps([a, b, c]))
    rows = [
        {"job": a, "ok": True},
        {"job": b, "ok": False},
        {"job": {"case_id": "z"}, "ok": True},
    ]
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    got = runner.scheduled_results(out)
    assert set(got.results) == {runner.key(a), runner.key(b)}
    assert got.missing == [runner.key(c)]
    assert got.failed == [runner.key(b)]
    assert got.extra == [runner.key({"case_id": "z"})]


def test_retry_keeps_the_failed_line_and_latest_state_is_ok(tmp_path):
    from harness_jobs import echo, flaky

    out = tmp_path / "r.jsonl"
    jobs = jobs_for("a", "bad")
    runner.run(jobs, flaky, out)
    runner.run(jobs, echo, out, retry_failed=True)
    assert sum(not r["ok"] for r in lines(out)) == 4
    got = runner.scheduled_results(out)
    assert not got.failed and not got.missing and len(got.results) == 8


def test_exception_becomes_a_failed_result_and_retry_failed_redoes_it(tmp_path):
    from harness_jobs import echo, flaky

    out = tmp_path / "r.jsonl"
    assert runner.run(jobs_for("a", "bad"), flaky, out) == (8, 0, 4)
    failed = [r for r in lines(out) if not r["ok"]]
    assert len(failed) == 4 and failed[0]["error"] == "RuntimeError: boom"
    assert runner.run(jobs_for("a", "bad"), echo, out) == (0, 8, 0)
    assert runner.run(jobs_for("a", "bad"), echo, out, retry_failed=True) == (4, 4, 0)
    assert all(r["ok"] for r in runner.read_results(out).values())


def test_half_written_last_line_is_dropped(tmp_path):
    from harness_jobs import echo

    out = tmp_path / "r.jsonl"
    runner.run(jobs_for("a"), echo, out)
    with open(out, "a") as f:
        f.write('{"job": {"case_id": "a", "al')
    assert runner.run(jobs_for("a"), echo, out) == (0, 4, 0)
    assert len(lines(out)) == 4


def test_kill_and_resume_loses_and_duplicates_nothing(tmp_path):
    jobs = jobs_for(*[f"c{i}" for i in range(15)])
    (tmp_path / "jobs.json").write_text(json.dumps(jobs))
    cmd = [sys.executable, "-m", "memoryguard.runner", "run", "--run-id", "r", "--runs-dir", str(tmp_path),
           "--jobs", str(tmp_path / "jobs.json"), "--run-job", "harness_jobs:slow", "--parallel", "2"]  # fmt: skip
    env = {k: v for k, v in os.environ.items() if k != "NIM_BASE_URL"} | {
        "PYTHONPATH": str(HERE)
    }
    out = tmp_path / "r" / "results.jsonl"
    proc = subprocess.Popen(cmd, env=env)
    while not out.exists() or len(out.read_text().splitlines()) < 10:
        time.sleep(0.05)
    proc.kill()
    proc.wait()
    assert 10 <= len(lines(out)) < len(jobs)
    done = json.loads(
        subprocess.run(cmd, env=env, capture_output=True, text=True, check=True).stdout
    )
    assert done["skipped"] >= 10 and done["jobs"] == len(jobs)
    keys = [runner.key(r["job"]) for r in lines(out)]
    assert len(keys) == len(set(keys)) == len(jobs)


def test_a_second_runner_on_the_same_run_id_is_refused(tmp_path):
    import fcntl

    from harness_jobs import echo

    out = tmp_path / "r.jsonl"
    with open(tmp_path / "run.lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(SystemExit, match="another runner"):
            runner.run(jobs_for("a"), echo, out)


def test_sigterm_stops_at_once_even_with_jobs_in_flight(tmp_path):
    jobs = jobs_for(*[f"c{i}" for i in range(6)])
    (tmp_path / "jobs.json").write_text(json.dumps(jobs))
    cmd = [sys.executable, "-m", "memoryguard.runner", "run", "--run-id", "r", "--runs-dir", str(tmp_path),
           "--jobs", str(tmp_path / "jobs.json"), "--run-job", "harness_jobs:slow", "--parallel", "2"]  # fmt: skip
    env = {k: v for k, v in os.environ.items() if k != "NIM_BASE_URL"} | {
        "PYTHONPATH": str(HERE)
    }
    proc = subprocess.Popen(cmd, env=env)
    out = tmp_path / "r" / "results.jsonl"
    while not out.exists() or not out.read_text():
        time.sleep(0.05)
    start = time.monotonic()
    proc.terminate()
    assert proc.wait(timeout=10) == 143 and time.monotonic() - start < 2
