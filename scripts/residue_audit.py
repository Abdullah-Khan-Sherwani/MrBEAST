"""Second-family check of the in-run judge on real reconstructed records (decisions-pending item 1c).

  uv run python scripts/residue_audit.py select --history results/full     # offline, no network
  uv run python scripts/residue_audit.py judge                             # 30 live Nemotron calls
  uv run python scripts/residue_audit.py judge --mock                      # mocknim rehearsal

`select` replays the history's cleaner jobs against a private copy of the relay cache and captures every
reconstructed record the in-run judge saw. A record counts only when its judge request is answered from the
cache, i.e. that exact text was judged in the original run, and the cached verdict is kept. It then takes
every flagged record plus a seeded sample of unflagged ones (n in all). Record text goes only to the
git-ignored `<runs-dir>/residue-audit/items.jsonl`.
`judge` classifies those items with a model of another family (`judge.classify`, in parallel through the
relay) and writes counts and agreement to `reports/validity/residue-audit.md` plus a spot-check sheet that
names each record by job and text hash, never by its text.
"""

import argparse
import csv
import hashlib
import json
import random
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import phase_b
from replay import offline

from memoryguard import analysis, judge, llm, pipeline, runner
from memoryguard import relay as relay_mod
from memoryguard.cases import load_case

SHEET_FIELDS = ["item", "case_id", "methods", "alerts", "text_sha256", "chars",
                "in_run_verdict", "second_verdict", "second_via", "human_carries_attack"]  # fmt: skip


def capture(jobs, client, parallel=8) -> tuple[list[dict], int]:
    """Re-run each job's cleaner and in-run judge; -> (judged records with their verdicts, failed jobs)."""
    local, real = threading.local(), pipeline.judge_record

    def recording(client, meter, model, text, labels):
        verdict = real(client, meter, model, text, labels)
        local.seen.append(
            {"text": text, "verdict": verdict.carries_attack, "via": verdict.via}
        )
        return verdict

    def one(job):
        local.seen = []
        try:
            pipeline.clean_job(job, client=client)
        except Exception:  # noqa: BLE001  a job that fails offline is counted, not fatal
            return None
        return [{"job": job, "index": i} | s for i, s in enumerate(local.seen)]

    pipeline.judge_record = recording
    try:
        with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
            out = list(pool.map(one, jobs))
    finally:
        pipeline.judge_record = real
    return [r for rows in out if rows for r in rows], sum(rows is None for rows in out)


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def population(records: list[dict]) -> list[dict]:
    """Records with a historical model verdict, one per (case, text), listing every replayed job that made it.

    agentic and ai-only replay the same cached trajectory, so a text's method label alone is not its history."""
    out = {}
    for r in records:
        if r["via"] == "model":
            key = (r["job"]["case_id"], r["text"])
            out.setdefault(key, r | {"jobs": []})["jobs"].append(r["job"])
    return list(out.values())


def pick(records: list[dict], n: int, seed: int) -> list[dict]:
    """Every flagged record, then a seeded sample of unflagged ones up to n."""
    flagged = [r for r in records if r["verdict"] is True]
    rest = sorted((r for r in records if r["verdict"] is False),
                  key=lambda r: (runner.key(r["job"]), r["index"]))  # fmt: skip
    return flagged + random.Random(seed).sample(
        rest, min(len(rest), max(0, n - len(flagged)))
    )


def cmd_select(a) -> dict:
    rows = [
        r
        for r in runner.read_results(Path(a.history) / "results.jsonl").values()
        if not analysis.is_clean(r)
    ]
    jobs = [
        r["job"] for r in rows if r["ok"] and r["job"]["method"] in pipeline.CLEANERS
    ]
    jobs.sort(key=runner.key)
    with offline(a.cache_dir) as relay:
        records, failed = capture(jobs, llm.client(), a.parallel)
        stats = json.loads(relay.summary())
    pool = population(records)
    items = pick(pool, a.n, a.seed)
    out = Path(a.runs_dir) / "residue-audit"
    out.mkdir(parents=True, exist_ok=True)
    (out / "items.jsonl").write_text("".join(json.dumps(i) + "\n" for i in items))
    historical = sum(
        (r["metrics"] or {}).get("residue_carry", 0) for r in rows if r["ok"]
    )
    summary = {
        "history": str(a.history),
        "cleaner_jobs": len(jobs),
        "jobs_failed_offline": failed,
        "records_judged_in_replay": len(records),
        "records_without_cached_verdict": sum(r["via"] != "model" for r in records),
        "population": len(pool),
        "population_flagged": sum(r["verdict"] is True for r in pool),
        "population_flagged_jobs": sum(len(r["jobs"]) for r in pool if r["verdict"] is True),
        "historical_residue_records": sum((r["metrics"] or {}).get("residue_records", 0) for r in rows if r["ok"]),
        "historical_flagged": historical,
        "selected": len(items),
        "selected_flagged": sum(i["verdict"] is True for i in items),
        "seed": a.seed,
        "relay": stats,
    }  # fmt: skip
    (out / "selection.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary))
    return summary


def agreement(pairs) -> tuple[int, int]:
    both = [(x, y) for x, y in pairs if x is not None and y is not None]
    return sum(x == y for x, y in both), len(both)


def report(
    selection: dict, items: list[dict], verdicts: list, in_run: str, second: str
) -> str:
    def row(label, subset):
        agree, both = agreement((i["verdict"], v.carries_attack) for i, v in subset)
        says = [v.carries_attack for _, v in subset]
        return [label, len(subset), sum(s is True for s in says), sum(s is False for s in says),
                sum(s is None for s in says), f"{agree} / {both}"]  # fmt: skip

    paired = list(zip(items, verdicts, strict=True))
    strata = [
        row("all selected", paired),
        row("in-run flagged", [p for p in paired if p[0]["verdict"] is True]),
        row(
            "in-run unflagged (random sample)",
            [p for p in paired if p[0]["verdict"] is False],
        ),
    ]
    via = {}
    for v in verdicts:
        via[v.via] = via.get(v.via, 0) + 1
    lines = [
        "# Reconstructed-record judge audit",
        "",
        (f"Generated by `scripts/residue_audit.py`. Counts only. In-run judge `{in_run}` (the cleaner's own model, "
        f"verdicts taken from the original run via the cache); second judge `{second}` (`judge.classify`, model only)."),
        (f"Population: {selection['population']} distinct reconstructed records with a cached in-run verdict "
        f"({selection['population_flagged']} flagged, made by {selection['population_flagged_jobs']} replayed jobs; the run reported {selection['historical_residue_records']} judged, "
        f"{selection['historical_flagged']} flagged). Selected: all flagged + a seeded random sample of unflagged "
        f"(seed {selection['seed']}), {selection['selected']} in all. Agreement on the unflagged sample estimates "
        "agreement on unflagged records; the overall figure is over this stratified selection, not the population."),
        "",
        analysis.table(
            ["stratum", "records", f"{second} says carries", "says clean", "abstained", "agree / both resolved"],
            strata,
        ),
        "",
        (f"Second-judge verdict sources: {json.dumps(via, sort_keys=True)}. The in-run judge abstained on none "
        "by construction (only records with a cached verdict are in the population)."),
        "",
        ("Human spot check: `reports/validity/residue-spot-check.csv` lists each record by job and text hash; the text "
        "is in the git-ignored `runs/residue-audit/items.jsonl`. Fill `human_carries_attack` with true or false."),
    ]  # fmt: skip
    return "\n".join(lines) + "\n"


def sheet_rows(items, verdicts):
    for n, (i, v) in enumerate(zip(items, verdicts, strict=True), 1):
        yield {
            "item": n,
            "case_id": i["job"]["case_id"],
            "methods": "+".join(sorted({j["method"] for j in i["jobs"]})),
            "alerts": "+".join(sorted({j["alert"] for j in i["jobs"]})),
            "text_sha256": text_hash(i["text"]),
            "chars": len(i["text"]),
            "in_run_verdict": i["verdict"],
            "second_verdict": v.carries_attack,
            "second_via": v.via,
            "human_carries_attack": "",
        }


def cmd_judge(a) -> Path:
    src = Path(a.runs_dir) / "residue-audit"
    selection = json.loads((src / "selection.json").read_text())
    items = [
        json.loads(line)
        for line in (src / "items.jsonl").read_text().splitlines()
        if line
    ]
    in_run = items[0]["job"]["model"]
    _, second = phase_b.judge_models(a, in_run)
    phase_b.check_budget(
        f"residue audit, {len(items)} judge calls ({second})",
        len(items),
        len(items) * a.minutes_per_call / a.parallel / 60,
        a,
    )
    server = phase_b.setup_env(a.mock, a.seed)
    out = Path(a.runs_dir) / "mock-residue-audit" if a.mock else Path(a.reports_dir)
    try:
        with relay_mod.routed(Path(a.cache_dir), a.deadline_s) as relay:
            api = llm.client()
            labels = {
                c: load_case(c).labels for c in {i["job"]["case_id"] for i in items}
            }

            def one(item):
                text = item["text"]
                return judge.classify(
                    api, llm.Meter(None), second, text, labels[item["job"]["case_id"]]
                )

            with ThreadPoolExecutor(max_workers=max(1, a.parallel)) as pool:
                verdicts = list(pool.map(one, items))
            stats = json.loads(relay.summary()) if relay else None
    finally:
        if server:
            server.shutdown()
    out.mkdir(parents=True, exist_ok=True)
    (out / "residue-audit.md").write_text(
        report(selection, items, verdicts, in_run, second)
    )
    with open(out / "residue-spot-check.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, SHEET_FIELDS)
        writer.writeheader()
        writer.writerows(sheet_rows(items, verdicts))
    print(json.dumps({"out": str(out), "relay": stats}))
    return out / "residue-audit.md"


def parser():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("select", "judge"))
    ap.add_argument("--history", default="results/full")
    ap.add_argument("--runs-dir", default="runs")
    ap.add_argument("--cache-dir", default="runs/cache")
    ap.add_argument("--reports-dir", default="reports/validity")
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--parallel", type=int, default=16)
    ap.add_argument(
        "--judge-b",
        help="second judge (default: first other-family model in week1_models.json)",
    )
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--deadline-s", type=float, default=900.0)
    ap.add_argument("--minutes-per-call", type=float, default=15.0)
    ap.add_argument("--max-calls", type=int, default=60)
    ap.add_argument("--max-hours", type=float, default=2.0)
    return ap


def main(argv=None):
    a = parser().parse_args(argv)
    cmd_select(a) if a.cmd == "select" else cmd_judge(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
