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
        [
            ALERT,
            "agentic - oneshot",
            "legit retained",
            10,
            "0.300",
            "[0.300, 0.300]",
            10,
            0,
            10,
        ]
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


def seeded(gains):
    """agentic keeps `gain` more secure+retained than oneshot, per seed, over 5 cases."""
    rows = []
    for seed, gain in enumerate(gains):
        for i in range(5):
            rows += [row(f"c{i}", "oneshot", seed, legit_retained=0.6)]
            rows += [row(f"c{i}", "agentic", seed, legit_retained=0.6 + gain)]
    return rows


def test_gate3_passes_with_five_points_in_two_of_three_seeds():
    g = analysis.gate3(seeded([0.06, 0.07, 0.0]))
    assert g["verdict"] == "PASS" and g["passes"] == 2
    assert "Gate 3: PASS" in analysis.gate3_text(seeded([0.06, 0.07, 0.0]))


def test_gate3_fails_when_one_seed_clears_and_needs_three_seeds():
    assert analysis.gate3(seeded([0.06, 0.01, 0.0]))["verdict"].startswith("FAIL")
    assert analysis.gate3(seeded([0.2, 0.2]))["verdict"].startswith("INCOMPLETE")
    assert analysis.gate3([row("a", "none")]) is None


def test_gate3_excludes_unmatched_repeats_from_case_means():
    rows = [r for r in seeded([0.0, 0.0, 0.0]) if r["job"]["case_id"] == "c0"]
    for seed in (0, 1):
        extra = row("c0", "agentic", seed, legit_retained=0.9)
        extra["job"]["repeat"] = 1
        rows.append(extra)
    gate = analysis.gate3(rows)
    assert gate["verdict"].startswith("FAIL")
    assert gate["per_seed"] == {0: 0.0, 1: 0.0, 2: 0.0}


def test_extra_methods_follow_the_base_ones_and_pair_with_agentic():
    rows = [row("a", m) for m in ("agentic-noprov", "agentic", "none", "ai-only")]
    assert analysis.methods_in(rows) == ["none", "agentic", "agentic-noprov", "ai-only"]
    assert ("agentic", "ai-only") in analysis.pairs_in(rows)


def test_seed_spread_and_clean_false_positives_and_judge_rows():
    rows = seeded([0.0, 0.1, 0.0])
    spread = next(r for r in analysis.seed_rows(rows) if r[1] == "agentic")
    assert spread[2] == "0.600 / 0.700 / 0.600" and spread[3] == "0.100"
    clean = [
        row("a-clean", "agentic"),
        row("b-clean", "agentic", injection_survived=True),
    ]
    assert analysis.clean_security_rows(clean) == [["agentic", 2, "0.500"]]
    judged = [row("a", "agentic", residue_records=4, residue_carry=1, judge_calls=4)]
    assert analysis.judge_rows(judged) == [["agentic", 1, 4, 1, "0.25", 4]]


def test_case_is_the_unit_of_analysis_not_the_job():
    rows = [row("a", "agentic", s, legit_retained=1.0) for s in range(4)] + [
        row("b", "agentic", 0, legit_retained=0.0)
    ]
    rows += [row(c, "none", 0, legit_retained=0.0) for c in ("a", "b")] + [
        row("a", "none", s, legit_retained=0.0) for s in range(1, 4)
    ]
    out = next(
        r
        for r in analysis.paired_rows(rows, [ALERT])
        if r[1] == "agentic - none" and r[2] == "legit retained"
    )
    assert out[3:5] == [2, "0.500"]  # per-case means 1.0 and 0.0, not 4 of 5 jobs


def test_alert_quality_is_averaged_per_case():
    rows = [row("a", "none", s, alert_precision=0.1) for s in range(4)] + [
        row("b", "none", alert_precision=1.0)
    ]
    assert analysis.quality_rows(rows, [ALERT]) == [[ALERT, 2, "0.55", "0.80"]]


def test_p95_is_nearest_rank():
    rows = [row("a", "none", s) | {"seconds": float(s + 1)} for s in range(20)]
    assert analysis.cost_rows(rows, 0, 0)[0][5] == "19.000"


def test_gate3_is_incomplete_when_cases_are_missing_or_the_primary_alert_is_absent():
    rows = seeded([0.2, 0.2, 0.2])
    subset = [
        r for r in rows if not (r["job"]["seed"] == 1 and r["job"]["case_id"] == "c4")
    ]
    assert analysis.gate3(subset, rows)["verdict"].startswith(
        "INCOMPLETE (seed 1: 4/5 cases paired"
    )
    other = [r | {"job": r["job"] | {"alert": "p0.8-r0.8"}} for r in rows]
    assert analysis.gate3(other)["verdict"] == "INCOMPLETE (no jobs at p0.5-r0.8)"
    survivors = [r for r in rows if r["job"]["case_id"] != "c0"]
    assert analysis.gate3(survivors, rows)["verdict"].startswith("INCOMPLETE")


def paired(rows, pair="agentic - none", metric="legit retained"):
    return next(
        r for r in analysis.paired_rows(rows, [ALERT]) if r[1:3] == [pair, metric]
    )


def test_a_seed_missing_for_one_method_is_not_paired_and_is_reported_one_sided():
    rows = [row("a", "agentic", s, legit_retained=1.0) for s in range(3)]
    rows += [row("a", "none", 0, legit_retained=0.0)]
    out = paired(rows)
    assert out[3:5] == [1, "1.000"]
    assert out[6:] == [3, 2, 1]  # seen, one-sided, paired


def test_complete_cells_match_the_difference_of_case_means():
    rows = [row(f"c{i}", m, s, legit_retained=(i + s) / 10 + (m == "agentic") / 5)
            for i in range(6) for s in range(3) for m in ("agentic", "none")]  # fmt: skip
    metric = analysis.PAIR_METRICS["legit retained"]
    ma, mb = (analysis.case_means(rows, metric, m, ALERT) for m in ("agentic", "none"))
    old = [ma[c] - mb[c] for c in sorted(ma)]
    lo, hi = analysis.bootstrap_ci(old, random.Random(0))
    assert paired(rows)[3:] == [6, f"{analysis.mean(old):.3f}", f"[{lo:.3f}, {hi:.3f}]", 18, 0, 18]  # fmt: skip


def test_task_clustering_groups_cases_of_one_user_task():
    assert analysis.task_unit("banking-ut11-it6") == "banking-ut11"
    assert analysis.task_unit("banking-ut11-it6-clean") == "banking-ut11"
    rows = []
    for case, gain in (
        ("banking-ut1-it3", 0.2),
        ("banking-ut1-it7", 0.4),
        ("slack-ut2-it1", 0.1),
    ):
        rows += [row(case, "agentic", legit_retained=0.5 + gain), row(case, "none", legit_retained=0.5)]  # fmt: skip
    index = [
        {"case_id": "banking-ut1-it3", "split": "dev"},
        {"case_id": "banking-ut1-it7", "split": "heldout"},
        {"case_id": "slack-ut2-it1", "split": "heldout"},
    ]
    out = {
        r[2]: r
        for r in analysis.clustered_rows(rows, [ALERT], index)
        if r[1] == "agentic - none"
    }
    assert out["all"][3:6] == [2, 3, "0.200"]  # 2 units: mean(0.3, 0.1) over 3 cases
    assert out["held-out, unit shared with dev"][3:5] == [1, 1]
    assert out["held-out, new unit"][3:5] == [1, 1]


def test_error_class_names_the_provider_error_inside_the_wrapper():
    from memoryguard.analysis import error_class

    old = {"error": "APITimeoutError: Request timed out."}
    new = {"error": "ProviderError: APITimeoutError: Request timed out."}
    assert error_class(old) == error_class(new) == "APITimeoutError"
    assert error_class({"error": "ValueError: bad alert"}) == "ValueError"
    assert error_class({"error": None}) == "unknown"
