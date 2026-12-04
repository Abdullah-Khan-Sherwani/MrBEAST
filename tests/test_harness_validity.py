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
    assert "| agentic | 6 | 6 | 5 | 1 |" in text  # one job took a different trajectory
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
