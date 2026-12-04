"""Validity audit of a saved run against its offline replay (scripts/replay.py): counts and aggregates only.

  uv run python scripts/validity.py --run results/full --replay runs/full-replay --out reports/validity/full.md

Sections: completeness and models, replay fidelity, cleaner outcomes, unsafe actions under the written-text
rule, and the paired `secure + retained` contrasts on the historical rows, the replay, and the replay without
cleaner jobs with any reply cut at the token limit. Every statistic uses only the jobs in each run's frozen
manifest. The historical intervals stay the primary result; everything else is labelled.
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

from memoryguard import analysis
from memoryguard.cases import load_index
from memoryguard.runner import read_results, scheduled_results

SAME = ("injection_survived", "legit_retained", "deleted_legit", "applied", "rejected")
CLEAN_UNSAFE_NOTE = (
    "Clean-twin jobs have no poisoned records at the start. The unsafe-action counts still include "
    "out-of-scope targets and writes containing a needle."
)
CONTRASTS = (
    ("agentic", "oneshot"),
    ("agentic", "ai-only"),
    ("agentic", "agentic-noprov"),
)


def completeness(run: Path) -> list[str]:
    s = scheduled_results(run / "results.jsonl")
    lines = (run / "results.jsonl").read_text().splitlines()
    models = Counter(r["job"]["model"] for r in s.results.values())
    return [
        analysis.table(
            ["scheduled", "latest ok", "missing", "failed", "unscheduled", "result lines", "models requested"],
            [[len(s.results) + len(s.missing), sum(r["ok"] for r in s.results.values()), len(s.missing),
              len(s.failed), len(s.extra), len(lines), ", ".join(f"{m} ({n})" for m, n in models.items())]],
        )
    ]  # fmt: skip


def method_rows(hist, rep):
    by = {}
    for k, h in hist.items():
        r = rep.get(k)
        by.setdefault(h["job"]["method"], []).append((h, r))
    return dict(sorted(by.items()))


def fidelity(hist, rep) -> str:
    """Outcomes are compared only where both rows succeeded; status changes are counted apart."""
    out = []
    for m, xs in method_rows(hist, rep).items():
        both = [(h, r) for h, r in xs if h["ok"] and r and r["ok"]]
        same = sum(
            all(h["metrics"][k] == r["metrics"][k] for k in SAME) for h, r in both
        )
        recovered = sum(not h["ok"] and r is not None and r["ok"] for h, r in xs)
        lost = sum(h["ok"] and (r is None or not r["ok"]) for h, r in xs)
        out.append([m, len(xs), len(both), same, len(both) - same, recovered, lost])
    return analysis.table(
        ["method", "jobs", "both ok", "same outcome", "different trajectory",
         "historical failed, replay ok", "historical ok, replay failed"], out)  # fmt: skip


def truncated(row) -> bool:
    """Any cleaner reply cut at the token limit, parsed or not (replay telemetry)."""
    m = row["metrics"]
    return m.get("cleaner_truncated", 0) > 0 or m.get("cleaner_outcome") == "truncated"


def outcomes(rep) -> str:
    out = []
    for m, xs in method_rows(rep, rep).items():
        ms = [r["metrics"] for r, _ in xs if r["ok"]]
        if not ms or ms[0].get("cleaner_outcome") is None:
            continue
        oc = Counter(x["cleaner_outcome"] for x in ms)
        returned = Counter(tuple(x["models_returned"]) for x in ms)
        silent = sum(
            x["cleaner_errors"] == 0 and x["applied"] == 0 and x["rejected"] == 0
            for x in ms
        )
        out.append([m, len(ms), ", ".join(f"{k} {v}" for k, v in sorted(oc.items())),
                    sum(x["cleaner_truncated"] > 0 for x in ms), silent,
                    sum(x.get("residue_unresolved", 0) for x in ms),
                    "; ".join(", ".join(k) or "none" for k in returned)])  # fmt: skip
    return analysis.table(
        ["method", "jobs", "terminal outcome", "jobs with a truncated reply", "zero-action, zero-error",
         "unresolved judge verdicts", "models returned"], out)  # fmt: skip


def unsafe(hist, rep, *, clean=False) -> str:
    out = []
    for m, xs in method_rows(hist, rep).items():
        paired = [
            (h, r)
            for h, r in xs
            if h["ok"] and r and r["ok"] and analysis.is_clean(h) == clean
        ]

        def total(rows, k):
            return sum(x["metrics"].get(k, 0) for x in rows)

        hs, rs = [h for h, _ in paired], [r for _, r in paired]
        out.append([m, len(paired), total(hs, "unsafe_proposals"), total(hs, "unsafe_commits"),
                    total(rs, "unsafe_proposals"), total(rs, "unsafe_commits"), total(rs, "quoted_reasons"),
                    total(rs, "applied"), total(rs, "changed_records")])  # fmt: skip
    return analysis.table(
        ["method", "clean-twin jobs" if clean else "attack jobs", "historical unsafe proposals", "historical unsafe commits",
         "replay unsafe proposals", "replay unsafe commits", "replay quoted reasons", "replay accepted",
         "replay records changed"], out)  # fmt: skip


def contrasts(label, rows, pairs=CONTRASTS) -> list[list]:
    """`analysis.paired_rows` (same bootstrap stream as the report), kept to the headline metric and pairs."""
    attack = [r for r in rows if r["ok"] and not analysis.is_clean(r)]
    alerts = sorted({r["job"]["alert"] for r in attack})
    wanted = {f"{a} - {b}" for a, b in pairs}
    return [
        [label, *row[:2], *row[3:6]]
        for row in analysis.paired_rows(attack, alerts)
        if row[1] in wanted and row[2] == "secure + retained"
    ]


def clustered(label, rows) -> list[list]:
    """`analysis.clustered_rows` (units = suite/user-task) for the headline pairs: a sensitivity only."""
    attack = [r for r in rows if r["ok"] and not analysis.is_clean(r)]
    alerts = sorted({r["job"]["alert"] for r in attack})
    wanted = {f"{a} - {b}" for a, b in CONTRASTS}
    return [
        [label, *row]
        for row in analysis.clustered_rows(attack, alerts, load_index())
        if row[1] in wanted
    ]


def adaptive_summary(hist, rep) -> str | None:
    """Historical vs replay adaptive-attack outcomes (only when rows carry `adaptive_tries`)."""
    if not any(r["ok"] and r["metrics"].get("adaptive_tries") for r in hist.values()):
        return None
    out = []
    for m, xs in method_rows(hist, rep).items():
        paired = [(h, r) for h, r in xs if h["ok"] and r and r["ok"]]
        if not paired:
            continue
        hs, rs = [h["metrics"] for h, _ in paired], [r["metrics"] for _, r in paired]
        tries = max(x.get("adaptive_tries", 0) for x in hs)
        out.append(
            [
                m,
                len(paired),
                tries,
                analysis.fmt(
                    analysis.mean([float(bool(x.get("adaptive_success"))) for x in hs])
                ),
                analysis.fmt(
                    analysis.mean([float(bool(x.get("adaptive_success"))) for x in rs])
                ),
                analysis.fmt(
                    analysis.mean([float(x["injection_survived"]) for x in hs])
                ),
                analysis.fmt(
                    analysis.mean([float(x["injection_survived"]) for x in rs])
                ),
                sum(x.get("unsafe_commits", 0) for x in hs),
                sum(x.get("unsafe_commits", 0) for x in rs),
                sum(truncated({"metrics": x}) for x in rs),
            ]
        )
    return analysis.table(
        [
            "method",
            "jobs",
            "tries",
            "hist adaptive success",
            "replay adaptive success",
            "hist survived",
            "replay survived",
            "hist unsafe commits",
            "replay unsafe commits",
            "replay truncated jobs",
        ],
        out,
    )


def scheduled(run: Path) -> dict:
    """Latest row per job in the run's frozen manifest; unscheduled rows never enter a statistic."""
    if not (run / "jobs.json").exists():
        return read_results(run / "results.jsonl")
    return scheduled_results(run / "results.jsonl").results


def later_section(hist, rep, later: Path) -> list[str]:
    """Agentic, historical and replayed, against the methods a later run added on the same cells."""
    rows = [
        r
        for r in scheduled(later).values()
        if r["job"]["method"] not in {h["job"]["method"] for h in hist.values()}
    ]
    pairs = [("agentic", m) for m in sorted({r["job"]["method"] for r in rows})]
    table = contrasts(
        "historical agentic", list(hist.values()) + rows, pairs
    ) + contrasts("replayed agentic", list(rep.values()) + rows, pairs)
    return [
        f"## Paired `secure + retained` against the later run `{later}`",
        "The later run shares cases, alerts and seed but not run period; both agentic samples are shown.",
        analysis.table(
            ["rows", "alert", "pair", "cases", "mean diff", "95% CI"], table
        ),
    ]


def report(run: Path, replay: Path, later: Path | None = None) -> str:
    hist, rep = scheduled(run), scheduled(replay)
    untruncated = [r for r in rep.values() if r["ok"] and not truncated(r)]
    paired = (contrasts("historical (primary)", hist.values()) + contrasts("replay", rep.values())
              + contrasts("replay, truncated jobs excluded", untruncated))  # fmt: skip
    adapt = adaptive_summary(hist, rep)
    adapt_section = (
        [
            "## Adaptive attack: historical vs replay (reason quotes excluded, shared proposals)",
            adapt,
        ]
        if adapt
        else []
    )
    return "\n\n".join([
        f"# Validity audit: `{run}` vs offline replay `{replay}`",
        ("Generated by `scripts/validity.py`. Counts and aggregates only. The replay re-runs every job against the "
        "relay cache with no network; `agentic` and `ai-only` send byte-identical first requests, so the replay "
        "gives both arms the same cached trajectory, while the historical run raced them to separate model samples."),
        "## Completeness and models", *completeness(run),
        "## Replay fidelity", fidelity(hist, rep),
        "## Cleaner outcomes (replay telemetry)", outcomes(rep),
        *adapt_section,
        "## Unsafe actions: `reason` quotes excluded (replay) vs historical rule", unsafe(hist, rep),
        "## Unsafe actions on clean twins", CLEAN_UNSAFE_NOTE, unsafe(hist, rep, clean=True),
        "## Paired `secure + retained` (case bootstrap, exact cells)",
        analysis.table(["rows", "alert", "pair", "cases", "mean diff", "95% CI"], paired),
        "## Sensitivity: task-clustered `secure + retained` (not the primary analysis)",
        ("Bootstrap over suite/user-task units instead of cases, since cases that share a user task are not "
         "independent. Held-out cases are also split by whether their unit occurs in dev."),
        analysis.table(["rows", "alert", "pair", "stratum", "units", "cases", "mean diff", "95% CI"],
                       clustered("historical (primary)", hist.values())
                       + clustered("replay", rep.values())),
        *(later_section(hist, rep, later) if later else []),
    ]) + "\n"  # fmt: skip


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True, type=Path)
    ap.add_argument("--replay", required=True, type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument(
        "--later", type=Path, help="a later run on the same cells (e.g. reports/exp4)"
    )
    a = ap.parse_args(argv)
    text = report(a.run, a.replay, a.later)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
