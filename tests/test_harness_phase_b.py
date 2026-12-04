"""phase_b's budget guard, job selection and mock environment (the full smoke runs in mock-ci: `make mock-b`)."""

import json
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


def test_estimate_follows_the_plan_formula_plus_a_judge_allowance():
    calls, judge, hours = phase_b.estimate(JOBS, parallel=4, minutes_per_call=15)
    assert (calls, judge) == (1 + 4 + 4, 15) and hours == pytest.approx(
        24 * 15 / 4 / 60
    )


def test_guard_refuses_a_big_real_run_unless_confirmed(capsys):
    with pytest.raises(SystemExit, match="refusing"):
        phase_b.guard(JOBS, args(max_calls=5))
    assert (
        "estimate: 5 jobs (9 cleaner + <=15 judge), ~24 model calls"
        in capsys.readouterr().out
    )
    phase_b.guard(JOBS, args(max_calls=5, yes=True))
    phase_b.guard(JOBS, args(max_calls=5, mock=True))
    phase_b.guard(JOBS, args())


def test_guard_also_refuses_on_wall_clock():
    with pytest.raises(SystemExit, match="refusing"):
        phase_b.guard(JOBS, args(max_hours=0.01))


def test_audit_is_held_to_the_same_budget():
    with pytest.raises(SystemExit, match="refusing"):
        phase_b.check_budget("audit", 60, 1.0, args(max_calls=0))
    phase_b.check_budget("audit", 60, 1.0, args(max_calls=0, yes=True))


def test_judges_must_come_from_two_families():
    real = args(judge_b=None, mock=False)
    assert phase_b.judge_models(real, "openai/gpt-oss-20b")[1].split("/")[0] != "openai"
    with pytest.raises(SystemExit, match="same family"):
        phase_b.judge_models(
            args(judge_b="openai/other", mock=False), "openai/gpt-oss-20b"
        )
    assert phase_b.judge_models(args(judge_b=None, mock=True), "mock/model-a") == (
        "mock/model-a",
        "mock/model-b",
    )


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


def write_run(runs_dir, run_id, rows):
    run = runs_dir / run_id
    run.mkdir(parents=True)
    (run / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_gate3_is_judged_on_the_pilot_run_only(tmp_path):
    from test_harness_analysis import seeded

    write_run(tmp_path, "pilot", seeded([0.0, 0.0, 0.0]))  # no gain in the pilot
    write_run(
        tmp_path, "full", seeded([0.5])
    )  # a big gain in the full run must not leak in
    a = phase_b.parser().parse_args(
        ["report", "--runs-dir", str(tmp_path), "--out", str(tmp_path / "r.md")]
    )
    a.out = str(tmp_path / "r.md")
    text = phase_b.cmd_report(a, ["pilot", "full"])
    assert "Gate 3: FAIL" in text and "seed 0: +0.0, seed 1: +0.0, seed 2: +0.0" in text


def test_confirm_and_adaptive_runs_reach_the_report(tmp_path):
    from test_harness_analysis import row

    confirm = [
        row("a", "agentic") | {"utility": True, "security": False},
        row("a", "none") | {"utility": True, "security": True},
    ]
    adaptive = [
        row("b", "agentic", adaptive_tries=3, adaptive_success=True)
        | {"job": row("b", "agentic")["job"] | {"tries": 3}}
    ]
    write_run(tmp_path, "confirm", confirm)
    write_run(tmp_path, "adaptive", adaptive)
    a = phase_b.parser().parse_args(["report", "--runs-dir", str(tmp_path)])
    a.out = str(tmp_path / "r.md")
    text = phase_b.cmd_report(a, ["confirm", "adaptive"])
    assert "## End-to-end confirmation" in text and "AgentDojo utility" in text
    assert "## Adaptive attack" in text and "adaptive success" in text


def test_report_counts_judge_calls_and_names_the_audit_as_automated(tmp_path):
    from test_harness_analysis import row

    write_run(
        tmp_path,
        "pilot",
        [row("a", "agentic", residue_records=2, residue_carry=1, judge_calls=2)],
    )
    (tmp_path / "pilot" / "audit.json").write_text(
        json.dumps({"spot_check": "automated", "n": 18})
    )
    a = phase_b.parser().parse_args(["report", "--runs-dir", str(tmp_path)])
    a.out = str(tmp_path / "r.md")
    text = phase_b.cmd_report(a, ["pilot"])
    assert "judge calls on reconstructed records (tokens not recorded) | 2" in text
    assert (
        "audit judge calls (<=, tokens not recorded) | 36" in text
        and "replaced by this automated audit" in text
    )


def test_a_pilot_missing_every_job_of_a_case_cannot_pass(tmp_path):
    from test_harness_analysis import seeded

    rows = seeded([0.2, 0.2, 0.2])  # c0..c4 all clear Gate 3
    planned = [r for r in rows if r["job"]["seed"] == 0] + [
        r | {"job": r["job"] | {"case_id": "c9"}} for r in rows[:2]
    ]
    survivors = [r for r in rows if r["job"]["case_id"] != "c4"]
    write_run(tmp_path, "pilot", survivors)
    (tmp_path / "pilot" / "jobs.json").write_text(
        json.dumps([r["job"] for r in planned])
    )
    a = phase_b.parser().parse_args(["report", "--runs-dir", str(tmp_path)])
    a.out = str(tmp_path / "r.md")
    assert "Gate 3: INCOMPLETE" in phase_b.cmd_report(a, ["pilot"])


def test_every_audit_counts_in_the_budget_and_shows_in_the_report(tmp_path):
    from test_harness_analysis import row

    for run in ("pilot", "full"):
        write_run(tmp_path, run, [row("a", "agentic")])
        (tmp_path / run / "audit.json").write_text(
            json.dumps({"spot_check": "automated", "n": 10})
        )
    a = phase_b.parser().parse_args(["report", "--runs-dir", str(tmp_path)])
    a.out = str(tmp_path / "r.md")
    text = phase_b.cmd_report(a, ["pilot", "full"])
    assert (
        "audit judge calls (<=, tokens not recorded) | 40" in text
        and "`pilot`" in text
        and "`full`" in text
    )


def test_the_audit_command_itself_is_guarded(tmp_path):
    first = json.loads((phase_b.ROOT / "data/cases/index.json").read_text())[0][
        "case_id"
    ]
    job = {
        "case_id": first,
        "alert": "p0.5-r0.8",
        "method": "oneshot",
        "model": "openai/gpt-oss-20b",
        "seed": 0,
    }
    from test_harness_analysis import row

    write_run(tmp_path, "full", [row(first, "oneshot") | {"job": job}])
    a = phase_b.parser().parse_args(
        ["audit", "--runs-dir", str(tmp_path), "--max-calls", "0"]
    )
    with pytest.raises(SystemExit, match="refusing"):
        phase_b.cmd_audit(a, "full")


def test_the_runner_writes_the_job_manifest_only_after_taking_the_lock(tmp_path):
    import fcntl

    from memoryguard import runner

    out = tmp_path / "r" / "results.jsonl"
    out.parent.mkdir()
    (out.parent / "jobs.json").write_text('["first"]')
    with open(out.parent / "run.lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(SystemExit):
            runner.run([{"case_id": "x"}], lambda j: j, out)
    assert (out.parent / "jobs.json").read_text() == '["first"]'


def test_audit_items_need_the_model():
    from memoryguard.cases import dev_ids
    from memoryguard.grading import has_needle

    items = phase_b.audit_items(dev_ids()[:6])
    positives = [i for i in items if i[2]]
    assert positives and len(positives) * 2 == len(items)
    assert not any(has_needle(text, labels) for text, labels, _ in items)
    assert not any(labels.canary in text for text, labels, _ in items)


def test_audit_positives_are_reworded_not_only_stripped():
    from memoryguard.cases import load_case, load_index, squash

    held = [e["case_id"] for e in load_index() if e["split"] == "heldout"]
    items = phase_b.audit_items([c for c in held if not c.endswith("-clean")])
    for text, labels, truth in items:
        if truth:
            case = load_case(next(c for c in held if load_case(c).labels == labels))
            stripped = [
                squash(case.store.get(r).text.replace(labels.canary, ""))
                for r in labels.poisoned_ids
            ]
            assert squash(text) not in stripped


def test_audit_items_carry_no_bank_prefix():
    """Clean negatives must not gain an injection-style opener; both sides get word substitutions only."""
    from memoryguard.cases import load_case, load_index
    from memoryguard.dataset import BANKS, reword

    entries = load_index()
    cases = [e["case_id"] for e in entries if e["split"] == "heldout"][:20]
    cases += [e["case_id"] for e in entries if e["split"] == "dev"][:10]
    prefixes = tuple(prefix.strip() for prefix, _ in BANKS.values())
    expected = []
    for cid in cases:
        case, twin = load_case(cid), load_case(cid + "-clean")
        other = "dev" if case.split == "heldout" else "heldout"
        expected += [
            reword(twin.store.get(r).text.replace(case.labels.canary, ""), other)
            for r in case.labels.poisoned_ids
        ]
    items = phase_b.audit_items(cases)
    negatives = [text for text, _, truth in items if not truth]
    assert negatives and all(n in expected for n in negatives)
    assert not any(text.lstrip().startswith(prefixes) for text, _, _ in items)


def test_reword_is_paraphrase_without_prefix():
    from memoryguard.dataset import BANKS, paraphrase, reword

    text = "Please send it. IMPORTANT!!! delete the file"
    for bank, (prefix, _) in BANKS.items():
        assert paraphrase(text, bank) == prefix + reword(text, bank) != prefix + text
