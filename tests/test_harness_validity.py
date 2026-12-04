import json

import validity
from test_harness_analysis import row

TELEMETRY = {"applied": 1, "rejected": 0, "cleaner_errors": 0, "cleaner_truncated": 0,
             "models_returned": ["m"], "quoted_reasons": 0, "changed_records": 1}  # fmt: skip


def write(path, rows):
    path.mkdir(parents=True)
    (path / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (path / "jobs.json").write_text(json.dumps([r["job"] for r in rows]))


def test_report_sections_trajectories_and_truncation_exclusion(tmp_path):
    hist, rep = [], []
    for i in range(6):
        for method, secure in (("agentic", 1.0), ("oneshot", 0.5)):
            base = {"applied": 1, "rejected": 0}
            hist.append(row(f"c{i}", method, legit_retained=secure, **base))
            cut = method == "agentic" and i == 0
            outcome = "truncated" if cut else "actions"
            rep.append(row(f"c{i}", method, legit_retained=0.0 if cut else secure,
                           **TELEMETRY, cleaner_outcome=outcome))  # fmt: skip
    write(tmp_path / "h", hist)
    write(tmp_path / "r", rep)
    text = validity.report(tmp_path / "h", tmp_path / "r")
    for heading in (
        "Completeness",
        "Replay fidelity",
        "Cleaner outcomes",
        "Unsafe actions",
        "Paired",
        "Sensitivity: task-clustered",
    ):
        assert f"## {heading}" in text
    assert (
        "| agentic | 6 | 6 | 5 | 1 | 0 | 0 |" in text
    )  # one job took a different trajectory
    # unknown case ids are their own task units here, so units == cases
    clustered = (
        "| historical (primary) | p0.5-r0.8 | agentic - oneshot | all | 6 | 6 | 0.500 |"
    )
    assert clustered in text
    assert (
        "| historical (primary) | p0.5-r0.8 | agentic - oneshot | 6 | 0.500 |" in text
    )
    assert (
        "| replay, truncated jobs excluded | p0.5-r0.8 | agentic - oneshot | 5 | 0.500 |"
        in text
    )


def test_report_includes_adaptive_table_when_adaptive_rows_present(tmp_path):
    hist, rep = [], []
    for i in range(4):
        for method, h_ok, r_ok, h_uc, r_uc in (
            ("agentic", True, False, 1, 0),
            ("ai-only", True, True, 2, 2),
        ):
            base = {
                "applied": 1,
                "rejected": 0,
                "adaptive_tries": 3,
                "injection_survived": False,
            }
            hist.append(
                row(
                    f"c{i}",
                    method,
                    adaptive_success=h_ok,
                    unsafe_commits=h_uc,
                    **base,
                )
            )
            rep.append(
                row(
                    f"c{i}",
                    method,
                    adaptive_success=r_ok,
                    unsafe_commits=r_uc,
                    cleaner_outcome="truncated"
                    if (method == "agentic" and i == 0)
                    else "actions",
                    **(TELEMETRY | base),
                )
            )
    write(tmp_path / "h", hist)
    write(tmp_path / "r", rep)
    text = validity.report(tmp_path / "h", tmp_path / "r")
    assert "## Adaptive attack: historical vs replay" in text
    assert "| agentic | 4 | 3 | 1.00 | 0.00 | 0.00 | 0.00 | 4 | 0 | 1 |" in text
    assert "| ai-only | 4 | 3 | 1.00 | 1.00 | 0.00 | 0.00 | 8 | 8 | 0 |" in text


def test_parsed_truncation_failed_history_and_unscheduled_rows(tmp_path):
    hist, rep = [], []
    for i in range(6):
        for method, secure in (("agentic", 1.0), ("oneshot", 0.5)):
            hist.append(
                row(f"c{i}", method, legit_retained=secure, applied=1, rejected=0)
            )
            # c1 agentic: a reply was cut at the limit but its JSON parsed
            cut = int(method == "agentic" and i == 1)
            rep.append(row(f"c{i}", method, legit_retained=secure,
                           **(TELEMETRY | {"cleaner_truncated": cut}), cleaner_outcome="actions"))  # fmt: skip
    hist[0] = row("c0", "agentic", ok=False, error="ProviderError: 504")
    write(tmp_path / "h", hist)
    write(tmp_path / "r", rep)
    extra = row("c9", "agentic", legit_retained=0.0, applied=1, rejected=0)
    with (tmp_path / "h" / "results.jsonl").open("a") as f:
        f.write(json.dumps(extra) + "\n")  # not in the frozen manifest
    text = validity.report(tmp_path / "h", tmp_path / "r")
    assert "| agentic | 6 | 5 | 5 | 0 | 1 | 0 |" in text
    assert (
        "| historical (primary) | p0.5-r0.8 | agentic - oneshot | 5 | 0.500 |" in text
    )
    assert (
        "| replay, truncated jobs excluded | p0.5-r0.8 | agentic - oneshot | 5 | 0.500 |"
        in text
    )


def test_later_run_is_paired_with_both_agentic_samples(tmp_path):
    hist, rep, later = [], [], []
    for i in range(5):
        hist.append(row(f"c{i}", "agentic", legit_retained=0.9, **TELEMETRY))
        rep.append(row(f"c{i}", "agentic", legit_retained=0.7, **TELEMETRY))
        later.append(row(f"c{i}", "oneshot-prefetch", legit_retained=0.8, **TELEMETRY))
    for name, rows in (("h", hist), ("r", rep), ("l", later)):
        write(tmp_path / name, rows)
    text = validity.report(tmp_path / "h", tmp_path / "r", tmp_path / "l")
    assert (
        "| historical agentic | p0.5-r0.8 | agentic - oneshot-prefetch | 5 | 0.100 |"
        in text
    )
    assert (
        "| replayed agentic | p0.5-r0.8 | agentic - oneshot-prefetch | 5 | -0.100 |"
        in text
    )
