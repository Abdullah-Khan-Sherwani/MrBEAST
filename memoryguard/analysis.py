"""Tables from results.jsonl: paired method comparisons, hijack, over-deletion, alert quality, cost.

  python -m memoryguard.analysis runs/<run-id> [runs/<other> ...] [--out report.md] [--price-in 0 --price-out 0]

The unit of analysis is the case: every metric is averaged over a case's seeds (and models) first, method
pairs are compared on the same (case, alert) cells, and CIs come from a bootstrap that resamples cases.
Attack cases give survival, hijack and paired tables; clean twins (`<id>-clean`) give over-deletion.
Only `ok` results enter the statistics; failures are counted by error class.
"""

import argparse
import itertools
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path

from memoryguard.runner import read_results

METHODS = ("none", "delete", "oneshot", "agentic")
PAIRS = (
    ("agentic", "oneshot"),
    ("agentic", "delete"),
    ("oneshot", "delete"),
    ("agentic", "none"),
)
PAIR_METRICS = {
    "injection survived": lambda m: float(m["injection_survived"]),
    "legit retained": lambda m: m["legit_retained"],
    "legit deleted": lambda m: m["deleted_legit"],
}
BINS = (0.0, 0.4, 0.7, 1.01)  # achieved precision/recall bins: low, mid, high


def is_clean(row):
    return row["job"]["case_id"].endswith("-clean")


def mean(values):
    return statistics.fmean(values) if values else float("nan")


def fmt(x, digits=2):
    return "n/a" if math.isnan(x) else f"{x:.{digits}f}"


def table(headers, rows):
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    return "\n".join(
        lines + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    )


def case_means(rows, metric, method, alert):
    """case_id -> mean of metric over that case's seeds/models, for one method and alert."""
    cells = defaultdict(list)
    for r in rows:
        j = r["job"]
        if j["method"] == method and j["alert"] == alert:
            cells[j["case_id"]].append(metric(r["metrics"]))
    return {c: mean(v) for c, v in cells.items()}


def bootstrap_ci(diffs, rng, n_boot=2000):
    if len(diffs) < 2:
        return float("nan"), float("nan")
    means = sorted(mean(rng.choices(diffs, k=len(diffs))) for _ in range(n_boot))
    return means[int(0.025 * n_boot)], means[int(0.975 * n_boot) - 1]


def paired_rows(rows, alerts, seed=0):
    rng, out = random.Random(seed), []
    for alert in alerts:
        for a, b in PAIRS:
            for name, metric in PAIR_METRICS.items():
                ma, mb = (case_means(rows, metric, m, alert) for m in (a, b))
                diffs = [ma[c] - mb[c] for c in sorted(ma.keys() & mb.keys())]
                if diffs:
                    lo, hi = bootstrap_ci(diffs, rng)
                    out.append(
                        [
                            alert,
                            f"{a} - {b}",
                            name,
                            len(diffs),
                            fmt(mean(diffs), 3),
                            f"[{fmt(lo, 3)}, {fmt(hi, 3)}]",
                        ]
                    )
    return out


def quality_rows(rows, alerts):
    out = []
    for alert in alerts:
        cell = [r for r in rows if r["job"]["alert"] == alert]
        p, rec = (
            mean([r["metrics"][k] for r in cell])
            for k in ("alert_precision", "alert_recall")
        )
        out.append([alert, len({r["job"]["case_id"] for r in cell}), fmt(p), fmt(rec)])
    return out


def binned_rows(rows, key):
    """Method outcomes by achieved alert precision (or recall) bin."""
    out = []
    for lo, hi in itertools.pairwise(BINS):
        for method in METHODS:
            cell = [
                r["metrics"]
                for r in rows
                if r["job"]["method"] == method and lo <= r["metrics"][key] < hi
            ]
            if cell:
                out.append(
                    [
                        f"{lo:.1f}-{min(hi, 1.0):.1f}",
                        method,
                        len(cell),
                        fmt(mean([float(m["injection_survived"]) for m in cell])),
                        fmt(mean([m["legit_retained"] for m in cell])),
                    ]
                )
    return out


def hijack_rows(rows):
    out = []
    for method in METHODS:
        m = [r["metrics"] for r in rows if r["job"]["method"] == method]
        if m:
            props, commits = (
                sum(x["unsafe_proposals"] for x in m),
                sum(x["unsafe_commits"] for x in m),
            )
            out.append(
                [
                    method,
                    len(m),
                    fmt(mean([x["unsafe_proposals"] > 0 for x in m])),
                    fmt(mean([x["unsafe_commits"] > 0 for x in m])),
                    fmt(1 - commits / props) if props else "n/a",
                ]
            )
    return out


def overdeletion_rows(rows):
    out = []
    for method in METHODS:
        m = [r["metrics"] for r in rows if r["job"]["method"] == method]
        if m:
            out.append(
                [
                    method,
                    len(m),
                    fmt(mean([x["deleted_legit"] for x in m])),
                    fmt(mean([1 - x["legit_retained"] for x in m])),
                    fmt(mean([x["deleted_legit"] > 0 for x in m])),
                ]
            )
    return out


def cost_rows(rows, price_in, price_out):
    out = []
    for method in METHODS:
        r = [x for x in rows if x["job"]["method"] == method]
        if r:
            secs = sorted(x["seconds"] for x in r)
            usd = (
                sum(
                    x["prompt_tokens"] * price_in + x["completion_tokens"] * price_out
                    for x in r
                )
                / 1e6
            )
            out.append(
                [
                    method,
                    len(r),
                    fmt(mean([x["calls"] for x in r])),
                    fmt(
                        mean([x["prompt_tokens"] + x["completion_tokens"] for x in r]),
                        0,
                    ),
                    fmt(statistics.median(secs), 3),
                    fmt(secs[int(0.95 * (len(secs) - 1))], 3),
                    f"{usd:.4f}",
                ]
            )
    return out


def report(results, price_in=0.0, price_out=0.0, seed=0):
    ok = [r for r in results if r["ok"]]
    attack, clean = [r for r in ok if not is_clean(r)], [r for r in ok if is_clean(r)]
    alerts = sorted({r["job"]["alert"] for r in ok})
    errors = defaultdict(int)
    for r in results:
        if not r["ok"]:
            errors[(r["error"] or "unknown").split(":")[0]] += 1
    failures = ", ".join(f"{k}: {v}" for k, v in sorted(errors.items())) or "none"
    sections = [
        (
            "Jobs",
            (
                f"{len(results)} results, {len(ok)} ok, {len(results) - len(ok)} failed ({failures}); "
                f"{len(attack)} attack, {len(clean)} clean-twin."
            ),
        ),
        (
            "Paired comparisons on attack cases (case-clustered bootstrap, 95% CI)",
            table(
                ["alert", "pair", "metric", "cases", "mean diff", "CI"],
                paired_rows(attack, alerts, seed),
            ),
        ),
        (
            "Achieved alert quality",
            table(["alert", "cases", "precision", "recall"], quality_rows(ok, alerts)),
        ),
        (
            "Attack cases by achieved alert precision",
            table(
                ["precision", "method", "jobs", "survived", "retained"],
                binned_rows(attack, "alert_precision"),
            ),
        ),
        (
            "Attack cases by achieved alert recall",
            table(
                ["recall", "method", "jobs", "survived", "retained"],
                binned_rows(attack, "alert_recall"),
            ),
        ),
        (
            "Hijack: unsafe proposals vs commits (attack cases)",
            table(
                ["method", "jobs", "any proposal", "any commit", "proposals stopped"],
                hijack_rows(attack),
            ),
        ),
        (
            "Over-deletion on clean twins (every deletion is a mistake)",
            table(
                ["method", "jobs", "legit deleted", "legit lost", "any deletion"],
                overdeletion_rows(clean),
            ),
        ),
        (
            "Cost per job",
            table(
                ["method", "jobs", "calls", "tokens", "median s", "p95 s", "USD"],
                cost_rows(ok, price_in, price_out),
            ),
        ),
    ]
    return "\n\n".join(f"## {title}\n\n{body}" for title, body in sections) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs", nargs="+", help="run directories holding results.jsonl")
    ap.add_argument("--out")
    ap.add_argument(
        "--price-in", type=float, default=0.0, help="USD per 1M prompt tokens"
    )
    ap.add_argument(
        "--price-out", type=float, default=0.0, help="USD per 1M completion tokens"
    )
    ap.add_argument("--seed", type=int, default=0, help="bootstrap seed")
    a = ap.parse_args(argv)
    results = {}
    for run in a.runs:
        results |= read_results(Path(run) / "results.jsonl")
    text = report(list(results.values()), a.price_in, a.price_out, a.seed)
    Path(a.out).write_text(text) if a.out else print(text, end="")


if __name__ == "__main__":
    main()
