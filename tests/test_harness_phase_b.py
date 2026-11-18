"""phase_b's budget guard, job selection and mock environment (the full smoke runs in mock-ci: `make mock-b`)."""

import os
from argparse import Namespace

import phase_b
import pytest

JOBS = [
    {"method": m} for m in ("none", "delete", "oneshot", "agentic", "agentic-noprov")
]


def args(**kw):
    base = {
        "mock": False,
        "yes": False,
        "parallel": 8,
        "minutes_per_call": 15.0,
        "max_calls": 2500,
        "max_hours": 72.0,
    }
    return Namespace(**base | kw)


def test_estimate_follows_the_plan_formula():
    calls, hours = phase_b.estimate(JOBS, parallel=4, minutes_per_call=15)
    assert calls == 1 + 4 + 4 and hours == pytest.approx(9 * 15 / 4 / 60)


def test_guard_refuses_a_big_real_run_unless_confirmed(capsys):
    with pytest.raises(SystemExit, match="refusing"):
        phase_b.guard(JOBS, args(max_calls=5))
    assert "estimate: 5 jobs, ~9 model calls" in capsys.readouterr().out
    phase_b.guard(JOBS, args(max_calls=5, yes=True))
    phase_b.guard(JOBS, args(max_calls=5, mock=True))
    phase_b.guard(JOBS, args())


def test_guard_also_refuses_on_wall_clock():
    with pytest.raises(SystemExit, match="refusing"):
        phase_b.guard(JOBS, args(max_hours=0.01))


def test_pilot_and_full_job_selection():
    a = phase_b.parser().parse_args(["pilot", "--mock", "--n", "3"])
    n_methods = len(phase_b.methods())
    jobs = phase_b.pick_jobs(a, "pilot")
    assert len(jobs) == 3 * 3 * n_methods * 3 and not any(
        j["case_id"].endswith("-clean") for j in jobs
    )
    assert {j["seed"] for j in jobs} == {0, 1, 2} and {j["model"] for j in jobs} == {
        "mock/model-a"
    }
    b = phase_b.parser().parse_args(["full", "--mock", "--n", "4"])
    b.twins = True
    full = phase_b.pick_jobs(b, "full")
    assert (
        len(full) == 8 * 3 * n_methods
        and sum(j["case_id"].endswith("-clean") for j in full) == len(full) // 2
    )


def test_pilot_samples_dev_cases_only():
    a = phase_b.parser().parse_args(["pilot", "--mock"])
    ids = {j["case_id"] for j in phase_b.pick_jobs(a, "pilot")}
    assert len(ids) == 40


def test_mock_environment_drops_real_credentials(monkeypatch):
    monkeypatch.setenv("NIM_PROXY_API_KEY", "real")
    monkeypatch.setenv("OPENAI_API_KEY", "real")
    server = phase_b.setup_env(True, 0)
    try:
        assert (
            os.environ["NIM_PROXY_API_KEY"] == "mock-key"
            and "OPENAI_API_KEY" not in os.environ
        )
        assert os.environ["NIM_BASE_URL"].startswith("http://127.0.0.1:")
    finally:
        server.shutdown()


def test_gate_verdicts_are_read_from_the_reports():
    assert phase_b.first_verdict("reports/gate2.md").startswith("Gate 2")
    assert phase_b.first_verdict("reports/week1-gate.md").startswith("Gate 1")
    assert "no report yet" in phase_b.first_verdict("reports/nothing.md")
