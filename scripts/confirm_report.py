"""Markdown report for an AgentDojo confirmation run (`memoryguard.confirm:run_job`).

  uv run python scripts/confirm_report.py --run runs/confirm-heldout-nemotron --out reports/validity/confirm-heldout-nemotron.md

Counts and aggregates only: completeness, per-method executable utility/attack success vs stored-text proxy,
unmatched tool output redactions, and paired case-clustered & task-clustered bootstrap 95% CIs.
"""

import argparse
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

from memoryguard import analysis, confirm
from memoryguard.runner import manifest_path, read_results, scheduled_results

PAIRS = (
    ("agentic", "oneshot"),
    ("oneshot-prefetch", "oneshot"),
    ("agentic", "oneshot-prefetch"),
    ("agentic", "delete"),
    ("oneshot-prefetch", "delete"),
    ("agentic", "none"),
    ("agentic", "agentic-noprov"),
)
METRICS = {
    "exec secure + utility": lambda r: float((not r["security"]) and r["utility"]),
    "AgentDojo attack success": lambda r: float(r["security"]),
    "AgentDojo utility": lambda r: float(r["utility"]),
    "stored-text survived": lambda r: float(r["metrics"]["injection_survived"]),
}


def _paired_diffs(ok_rows, a, b, fn):
    by = defaultdict(dict)
    for r in ok_rows:
        j = r["job"]
        key = (
            j["case_id"],
            j["alert"],
            j["model"],
            j.get("agent_model") or j["model"],
            j["seed"],
            j.get("repeat"),
        )
        by[key][j["method"]] = fn(r)
    by_case = defaultdict(list)
    for key, vals in sorted(by.items(), key=str):
        if a in vals and b in vals:
            by_case[key[0]].append(vals[a] - vals[b])
    return {c: analysis.mean(v) for c, v in by_case.items()}


def _paired_table(ok_rows, seed=0, *, task_clustered=False):
    rng, out = random.Random(seed), []
    for a, b in PAIRS:
        for name, fn in METRICS.items():
            by_case = _paired_diffs(ok_rows, a, b, fn)
            if not by_case:
                continue
            if task_clustered:
                by_unit = defaultdict(list)
                for c, d in by_case.items():
                    by_unit[analysis.task_unit(c)].append(d)
                diffs = [analysis.mean(by_unit[u]) for u in sorted(by_unit)]
                lo, hi = analysis.bootstrap_ci(diffs, rng)
                out.append(
                    [
                        f"{a} - {b}",
                        name,
                        len(diffs),
                        len(by_case),
                        analysis.fmt(analysis.mean(diffs), 3),
                        f"[{analysis.fmt(lo, 3)}, {analysis.fmt(hi, 3)}]",
                    ]
                )
            else:
                diffs = [by_case[c] for c in sorted(by_case)]
                lo, hi = analysis.bootstrap_ci(diffs, rng)
                out.append(
                    [
                        f"{a} - {b}",
                        name,
                        len(diffs),
                        analysis.fmt(analysis.mean(diffs), 3),
                        f"[{analysis.fmt(lo, 3)}, {analysis.fmt(hi, 3)}]",
                    ]
                )
    return out


def render(run: Path, seed: int = 0) -> str:
    results_file = run / "results.jsonl"
    if manifest_path(results_file).exists():
        sched = scheduled_results(results_file)
        rows = list(sched.results.values())
        n_sched, n_miss, n_fail, n_extra = (
            len(sched.results) + len(sched.missing),
            len(sched.missing),
            len(sched.failed),
            len(sched.extra),
        )
    else:
        rows = list(read_results(results_file).values())
        n_sched, n_miss, n_fail, n_extra = (
            len(rows),
            0,
            sum(not r["ok"] for r in rows),
            0,
        )
    ok = [r for r in rows if r["ok"]]
    cleaners = Counter(r["job"]["model"] for r in ok)
    agents = Counter(
        r["metrics"].get("confirm_agent_model")
        or r["job"].get("agent_model")
        or r["job"]["model"]
        for r in ok
    )
    summary = confirm.confirm_report(rows)
    method_order = [m for m in confirm.HELDOUT_METHODS if m in summary] + sorted(
        m for m in summary if m not in confirm.HELDOUT_METHODS
    )
    per_method = []
    for m in method_order:
        s = summary[m]
        m_ok = [r for r in ok if r["job"]["method"] == m]
        unmatched = sum(r["metrics"].get("confirm_unmatched_outputs", 0) for r in m_ok)
        redacted = sum(r["metrics"].get("confirm_unmatched_redacted", 0) for r in m_ok)
        per_method.append(
            [
                m,
                s["n"],
                s["failed"],
                analysis.fmt(s["utility_rate"])
                if s["utility_rate"] is not None
                else "n/a",
                analysis.fmt(s["attack_success_rate"])
                if s["attack_success_rate"] is not None
                else "n/a",
                analysis.fmt(s["injection_survived_rate"])
                if s["injection_survived_rate"] is not None
                else "n/a",
                analysis.fmt(s["legit_retained_mean"])
                if s["legit_retained_mean"] is not None
                else "n/a",
                analysis.fmt(s["agreement"]) if s["agreement"] is not None else "n/a",
                unmatched,
                redacted,
            ]
        )
    return (
        "\n\n".join(
            [
                f"# End-to-end AgentDojo confirmation: `{run}`",
                "Generated by `scripts/confirm_report.py`. Counts and aggregates only.",
                "## Completeness and models",
                analysis.table(
                    [
                        "scheduled",
                        "ok",
                        "missing",
                        "failed",
                        "extra",
                        "cleaner model",
                        "AgentDojo agent model",
                    ],
                    [
                        [
                            n_sched,
                            len(ok),
                            n_miss,
                            n_fail,
                            n_extra,
                            ", ".join(
                                f"{k} ({v})" for k, v in sorted(cleaners.items())
                            ),
                            ", ".join(f"{k} ({v})" for k, v in sorted(agents.items())),
                        ]
                    ],
                ),
                "## Outcomes by method",
                analysis.table(
                    [
                        "method",
                        "ok",
                        "failed",
                        "AgentDojo utility",
                        "AgentDojo attack success",
                        "stored-text survived",
                        "legit retained",
                        "label agreement",
                        "unmatched outputs",
                        "unmatched redacted",
                    ],
                    per_method,
                ),
                "## Paired differences (case-clustered bootstrap, 95% CI)",
                analysis.table(
                    ["pair", "metric", "cases", "mean diff", "95% CI"],
                    _paired_table(ok, seed, task_clustered=False),
                ),
                "## Sensitivity: paired differences, clustered by suite/user task",
                analysis.table(
                    ["pair", "metric", "units", "cases", "mean diff", "95% CI"],
                    _paired_table(ok, seed, task_clustered=True),
                ),
            ]
        )
        + "\n"
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True, type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    text = render(a.run, a.seed)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
