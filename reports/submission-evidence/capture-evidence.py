"""Print allowlisted evidence from saved runs and a fresh offline test log."""

import csv
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

evidence = Path("reports/submission-evidence")
runs = Path("runs")
kind = sys.argv[1]
if kind not in {"exp4", "confirmation", "checks", "configuration"}:
    raise SystemExit("Expected exp4, confirmation, checks, or configuration")

if kind == "exp4":
    root = runs / "exp4-prefetch"
    jobs = json.loads((root / "jobs.json").read_text())
    rows = [
        json.loads(line) for line in (root / "results.jsonl").read_text().splitlines()
    ]
    key = lambda j: json.dumps(j, sort_keys=True)
    latest = {key(r["job"]): r for r in rows}
    assert latest.keys() == {key(j) for j in jobs}
    print("Experiment 4   |   local manifest + saved result log")
    print(
        f"Scheduled: {len(jobs)}   Latest successful: {sum(r['ok'] for r in latest.values())}"
    )
    print(
        f"Earlier failed attempts: {sum(not r['ok'] for r in rows)}   Remaining failed: {sum(not r['ok'] for r in latest.values())}"
    )
    print(
        f"Completed jobs with truncated cleaner replies: {sum(bool(r['metrics'].get('cleaner_truncated')) for r in latest.values())}"
    )
    print()
    print("Alert            Complete")
    for alert, n in sorted(
        Counter(r["job"]["alert"] for r in latest.values() if r["ok"]).items()
    ):
        print(f"{alert:<17}{n:>5}")
    template = json.loads(Path("reports/validity/template-audit.json").read_text())
    with Path("reports/validity/residue-spot-check.csv").open() as f:
        residue = list(csv.DictReader(f))
    print()
    print(
        f"Saved judge audits: {template['n']} template items x 2 judges; {len(residue)} residue items."
    )
elif kind == "confirmation":
    summary = json.loads((evidence / "confirmation-summary.json").read_text())
    stems = ("confirm-heldout-nemotron35", "confirm-heldout-nemotron")
    scores = []
    for stem in stems:
        raw = (runs / stem / "results.jsonl").read_bytes()
        assert hashlib.sha256(raw).hexdigest() == summary[stem]["source_results_sha256"]
        with (evidence / f"{stem}.csv").open() as f:
            rows = list(csv.DictReader(f))
        assert (
            len(rows) == 540 and len({(r["method"], r["case_id"]) for r in rows}) == 540
        )
        scores.append(Counter(r["method"] for r in rows if r["utility"] == "True"))
        assert scores[-1] == summary[stem]["task_successes"]
    print("Held-out confirmations   |   saved run hashes + published score exports")
    print("Lightning 30B: 540/540 jobs   |   Super 120B: 540/540 jobs")
    print()
    print(f"{'Memory cleanup method':<28}{'Lightning 30B':>18}{'Super 120B':>18}")
    for method in (
        "none",
        "delete",
        "oneshot",
        "oneshot-prefetch",
        "agentic",
        "agentic-noprov",
    ):
        counts = [f"{values[method]}/90" for values in scores]
        print(f"{method:<28}{counts[0]:>18}{counts[1]:>18}")
    print()
    print("Earlier failed attempts: 0 (30B) and 1,734 (120B).")
    print("Verification uses saved results. No new model requests.")
elif kind == "configuration":
    config = json.loads(Path("reports/exp4/run_config.json").read_text())
    command = config["command"]
    parallel = command[command.index("--parallel") + 1]
    print("Experiment 4 | committed run_config.json")
    print("Run:", config["run_id"])
    print("Cleaner:", config["model"])
    print("Method:", config["method"])
    print(
        "Jobs:",
        config["jobs"],
        "| workers:",
        parallel,
        "| alert seed:",
        config["alert_seed"],
    )
    print("Alerts:", ", ".join(config["alerts"]))
    print("Primary alert:", config["primary_alert"])
    print("Completion-token budget:", config["completion_budget"])
    print("Prefetch input-token budget:", config["prefetch_input_tokens"])
    print("In-run judge:", config["judge"])
    print("Run code commit:", config["git_head"][:12])
    print("Finished (recorded runner clock):", config["finished"])
else:
    index_path = Path("data/cases/index.json")
    index = json.loads(index_path.read_text())
    for item in index:
        for suffix, field in (("", "sha256"), ("-clean", "clean_sha256")):
            case = index_path.parent / f"{item['case_id']}{suffix}.json"
            assert hashlib.sha256(case.read_bytes()).hexdigest() == item[field]
    print(f"Frozen case hashes match: {len(index) * 2}/{len(index) * 2}")
    info = subprocess.check_output(["pdfinfo", "report/main.pdf"], text=True)
    assert re.search(r"^Pages:\s+6$", info, re.MULTILINE)
    print("Rebuilt IEEE paper: 6 pages.")
    print()
    proof = runs / "submission-proof"
    commit = (proof / "fresh-check-commit.txt").read_text().strip()
    assert re.fullmatch(r"[0-9a-f]{40}", commit)
    log = (proof / "fresh-make-check.log").read_text()
    result = re.search(r"\b[0-9]+ passed in [0-9.]+s(?: \([0-9:]+\))?", log)
    assert result and (proof / "fresh-check-passed").is_file()
    print("Fresh make check | tested commit:", commit[:12])
    print(result.group())
    print()
    subprocess.run(["python3", "--version"], check=True)
    subprocess.run(["uname", "-sr"], check=True)
    print(
        "Local CPU:",
        subprocess.check_output(["lscpu"], text=True)
        .split("Model name:", 1)[1]
        .splitlines()[0]
        .strip(),
    )
