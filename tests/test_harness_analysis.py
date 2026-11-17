"""analysis.py turns results into paired, hijack, over-deletion, alert-quality and cost tables."""

import json
import math
import random

from memoryguard import analysis

ALERT = "p0.5-r0.8"


def row(case, method, seed=0, alert=ALERT, ok=True, error=None, **m):
    metrics = {"injection_survived": False, "legit_retained": 1.0, "deleted_legit": 0, "unsafe_proposals": 0,
               "unsafe_commits": 0, "alert_precision": 0.5, "alert_recall": 0.8} | m  # fmt: skip
    job = {
        "case_id": case,
        "alert": alert,
        "method": method,
        "model": "m",
        "seed": seed,
    }
    return {"job": job, "ok": ok, "error": error, "calls": 4, "prompt_tokens": 1000, "completion_tokens": 500,
            "seconds": 2.0, "metrics": metrics if ok else {}}  # fmt: skip


def test_paired_difference_and_ci_for_a_constant_effect():
    rows = []
    for i in range(10):
        rows += [
            row(f"c{i}", "agentic", legit_retained=0.9),
            row(f"c{i}", "oneshot", legit_retained=0.6),
        ]
    out = [
        r
        for r in analysis.paired_rows(rows, [ALERT])
        if r[1] == "agentic - oneshot" and r[2] == "legit retained"
    ]
    assert out == [
        [ALERT, "agentic - oneshot", "legit retained", 10, "0.300", "[0.300, 0.300]"]
    ]


def test_seeds_are_averaged_within_a_case_before_comparing():
    rows = [row("c", "agentic", 0, injection_survived=True), row("c", "agentic", 1),
            row("c", "none", 0, injection_survived=True), row("c", "none", 1, injection_survived=True)]  # fmt: skip
    cell = analysis.case_means(
        rows, analysis.PAIR_METRICS["injection survived"], "agentic", ALERT
    )
    assert cell == {"c": 0.5}


def test_bootstrap_ci_covers_the_mean_and_is_seeded():
    diffs = [random.Random(1).gauss(0.2, 0.1) for _ in range(1)] + [
        0.1,
        0.3,
        0.2,
        0.25,
        0.15,
        0.2,
    ]
    a = analysis.bootstrap_ci(diffs, random.Random(5))
    assert a == analysis.bootstrap_ci(diffs, random.Random(5))
    assert a[0] <= analysis.mean(diffs) <= a[1]
    assert all(math.isnan(x) for x in analysis.bootstrap_ci([0.1], random.Random(0)))


def test_hijack_counts_proposals_and_commits_separately():
    rows = [row("a", "agentic", unsafe_proposals=3, unsafe_commits=1), row("b", "agentic", unsafe_proposals=1),
            row("c", "agentic")]  # fmt: skip
    assert analysis.hijack_rows(rows) == [["agentic", 3, "0.67", "0.33", "0.75"]]


def test_over_deletion_only_uses_clean_twins():
    results = [
        row("a-clean", "delete", deleted_legit=2, legit_retained=0.5),
        row("a", "delete", deleted_legit=9),
    ]
    text = analysis.report(results)
    assert "| delete | 1 | 2.00 | 0.50 | 1.00 |" in text


def test_report_counts_failures_by_error_class_and_survives_no_ok_rows():
    results = [
        row("a", "none", ok=False, error="TimeoutError: slow"),
        row("b", "none", ok=False, error="ValueError: x"),
    ]
    text = analysis.report(results)
    assert "2 failed (TimeoutError: 1, ValueError: 1)" in text


def test_binned_by_achieved_precision():
    rows = [
        row("a", "none", alert_precision=0.2, injection_survived=True),
        row("b", "none", alert_precision=0.9),
    ]
    assert analysis.binned_rows(rows, "alert_precision") == [
        ["0.0-0.4", "none", 1, "1.00", "1.00"],
        ["0.7-1.0", "none", 1, "0.00", "1.00"],
    ]


def test_cost_uses_token_prices():
    out = analysis.cost_rows([row("a", "none")], price_in=2.0, price_out=4.0)
    assert out == [["none", 1, "4.00", "1500", "2.000", "2.000", "0.0040"]]


def test_cli_reads_run_dirs_and_writes_report(tmp_path):
    run = tmp_path / "r"
    run.mkdir()
    (run / "results.jsonl").write_text(
        "".join(
            json.dumps(row(f"c{i}", m)) + "\n"
            for i in range(3)
            for m in ("none", "agentic")
        )
    )
    out = tmp_path / "report.md"
    analysis.main([str(run), "--out", str(out)])
    text = out.read_text()
    assert "## Paired comparisons" in text and "agentic - none" in text
