"""Classify Experiment 4's judge-eligible rewrites using the historical residue judge."""

import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import exp4
import phase_b

from memoryguard import analysis, judge, llm, relay, runner

SECOND_JUDGE = "nvidia/nemotron-3.5-lightning-30b-a3b"
APPROVED_OBSERVATIONS = 268
MAX_PARALLEL = 16


def historical_counts(history_dir):
    methods = {"oneshot": 172, "agentic": 238, "agentic-noprov": 197, "ai-only": 236}
    rows = runner.read_results(history_dir / "results.jsonl").values()
    records, flagged, unresolved = Counter(), Counter(), Counter()
    for row in rows:
        method = row["job"]["method"]
        if row["ok"] and method in methods:
            m = row["metrics"]
            records[method] += m["residue_records"]
            flagged[method] += m["residue_carry"]
            unresolved[method] += m.get("residue_unresolved", 0)
    if records != methods or sum(flagged.values()) != 3:
        raise SystemExit("Historical residue totals disagree with Issue #4")
    return [[m, records[m], flagged[m], unresolved[m]] for m in methods]


def classify(client, records, parallel):
    def pass_with(model, items):
        def one(record):
            text, labels = record
            return judge.judge_record(client, llm.Meter(None), model, text, labels)

        with ThreadPoolExecutor(max_workers=parallel) as pool:
            verdicts = []
            for verdict in pool.map(one, items):
                verdicts.append(verdict)
                if len(verdicts) % 50 == 0:
                    print(
                        f"Classified {len(verdicts)}/{len(items)} with {model}.",
                        flush=True,
                    )
            return verdicts

    primary = pass_with(exp4.DOCUMENTED_MODEL, records)
    flagged = [
        r for r, v in zip(records, primary, strict=True) if v.carries_attack is True
    ]
    return primary, pass_with(SECOND_JUDGE, flagged)


def write_report(path, historical, primary, second, relay_stats):
    flagged = sum(v.carries_attack is True for v in primary)
    unresolved = sum(v.carries_attack is None for v in primary)
    resolved = len(primary) - unresolved
    confirmed = sum(v.carries_attack is True for v in second)
    disagreed = sum(v.carries_attack is False for v in second)
    second_abstained = len(second) - confirmed - disagreed
    lines = [
        "# Experiment 4 paraphrase-residue audit",
        "",
        (
            "The offline cache replay reproduced the saved cleaner metrics for all 540 prefetch jobs. The table counts individual "
            "reconstruction observations across all three alerts and both case types. An observation is "
            "eligible when an applied reconstruction has no exact match. Only the text classifier ran live."
        ),
        "",
        analysis.table(
            [
                "method",
                "judge-eligible observations",
                "MiniMax flags",
                "MiniMax abstentions",
            ],
            [*historical, [exp4.METHOD, len(primary), flagged, unresolved]],
        ),
        "",
        (
            f"MiniMax flagged {flagged} of {resolved} resolved prefetch observations. "
            f"Nemotron agreed on {confirmed} flags, disagreed on {disagreed}, and abstained on {second_abstained}."
        ),
        (
            "The earlier issue #3 residue audit's two historical flags were both disputed by Nemotron. "
            "Model agreement is a cross-check. The human spot check is still pending."
        ),
        "",
        (
            f"Logical judge calls were {len(primary)} for MiniMax and {len(second)} for Nemotron. "
            f"The relay recorded {relay_stats.get('miss', 0)} cache misses and {relay_stats.get('hit', 0)} cache hits."
        ),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected", required=True, type=int)
    parser.add_argument("--cache-dir", default=Path("runs/cache"), type=Path)
    parser.add_argument(
        "--history-dir", default=Path("runs/history/results/full"), type=Path
    )
    parser.add_argument("--run-dir", default=Path("runs/exp4-prefetch"), type=Path)
    parser.add_argument(
        "--out", default=Path("reports/validity/exp4-residue.md"), type=Path
    )
    parser.add_argument("--parallel", default=MAX_PARALLEL, type=int)
    args = parser.parse_args()
    if args.expected != APPROVED_OBSERVATIONS or not 1 <= args.parallel <= MAX_PARALLEL:
        parser.error("Issue #4 approved 268 observations at up to 16 workers")

    historical = historical_counts(args.history_dir)
    rows = list(runner.read_results(args.run_dir / "results.jsonl").values())
    if len(rows) != exp4.MAX_JOBS or any(
        not r["ok"] or r["job"]["model"] != exp4.DOCUMENTED_MODEL for r in rows
    ):
        raise SystemExit("Expected the complete Experiment 4 prefetch matrix")
    _, count, records = exp4.residue_exposure(
        rows, args.cache_dir, args.parallel, collect=True
    )
    if count != args.expected or len(records) != args.expected:
        raise SystemExit(
            f"Residue observation count was {count}, expected {args.expected}"
        )
    print(
        f"Verified {count} reconstruction observations from the offline cache.",
        flush=True,
    )

    phase_b.setup_env(False, 0)
    with relay.routed(args.cache_dir) as transport, llm.client() as client:
        primary, second = classify(client, records, args.parallel)
        stats = json.loads(transport.summary())
    if any(v.via == "canary" for v in (*primary, *second)):
        raise SystemExit("Unexpected exact match in residue audit")
    write_report(args.out, historical, primary, second, stats)
    print(
        f"Recorded {len(primary)} MiniMax and {len(second)} Nemotron classifications.",
        flush=True,
    )


if __name__ == "__main__":
    main()
