"""End-of-project commands: pilot, full, audit, report, and `smoke` (all of them on mocknim, for mock-ci).

  uv run python scripts/phase_b.py pilot|full|audit|report|smoke [--mock] [options]   (see docs/phase-b.md)

Real mode reads NIM_BASE_URL and NIM_PROXY_API_KEY from the environment or the git-ignored .env (values are
never printed) and first prints the estimated calls and wall-clock (plan Part 1 formula); above --max-calls
or --max-hours it refuses unless --yes. `--mock` starts mocknim in-process and ignores any real key.
Runs resume: rerun the same command and finished jobs are skipped.
"""

import argparse
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from memoryguard import analysis, mocknim, runner
from memoryguard import relay as relay_mod

ALERTS = "p0.3-r0.8,p0.5-r0.8,p0.8-r0.8"
FIXED_CALLS = {
    "none": 0,
    "delete": 0,
    "oneshot": 1,
    "oneshot-prefetch": 1,
}  # every other method is an agentic variant: <= 4
# Follow-up methods outside the pilot/full matrix; scripts/exp4.py runs them.
FOLLOW_UPS = ("oneshot-prefetch",)
AGENTIC_CALLS = 4
JUDGE_ALLOWANCE = 5  # judge calls per cleaner job: one per reconstructed record, an estimate not a cap
MOCK_MODELS = ("mock/model-a", "mock/model-b")
VERDICT = re.compile(r"^[#*\s]*(Gate \d[^\n]*)", re.MULTILINE)


def load_env():
    """Fill missing variables from .env (KEY=VALUE lines); never print them."""
    file = ROOT / ".env"
    for line in file.read_text().splitlines() if file.exists() else []:
        key, sep, value = line.partition("=")
        if sep and not key.strip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def setup_env(mock, seed):
    """-> mock server or None. Mock: env points at mocknim and no real key survives."""
    if mock:
        for k in [k for k in os.environ if re.match(r"(NIM_|OPENAI_|ANTHROPIC_)", k)]:
            del os.environ[k]
        server, url = mocknim.start(
            mocknim.Config(seed=seed, retry_after=1, slow_s=0.1, timeout_s=2.0)
        )
        os.environ |= {"NIM_BASE_URL": url, "NIM_PROXY_API_KEY": "mock-key"}
        return server
    load_env()
    missing = [
        v for v in ("NIM_BASE_URL", "NIM_PROXY_API_KEY") if not os.environ.get(v)
    ]
    if missing:
        sys.exit(
            f"missing environment variable(s): {', '.join(missing)} (set them or fill .env)"
        )
    return None


def methods():
    """The original pilot/full matrix, so rerunning `make full` reproduces the same job list."""
    from memoryguard import pipeline

    return [m for m in pipeline.METHODS if m not in FOLLOW_UPS]


def estimate(jobs, parallel, minutes_per_call):
    """-> (cleaner calls, judge-call allowance, hours). The judge runs on reconstructed records; allow 1 per cleaner job."""
    cleaners = [j for j in jobs if j["method"] not in ("none", "delete")]
    calls = sum(FIXED_CALLS.get(j["method"], AGENTIC_CALLS) for j in cleaners)
    judge = JUDGE_ALLOWANCE * len(cleaners)
    return calls, judge, (calls + judge) * minutes_per_call / max(parallel, 1) / 60


def check_budget(what, calls, hours, a):
    """Refuse a real run above the thresholds unless --yes."""
    print(
        f"estimate: {what}, ~{calls} model calls, ~{hours:.1f} h at {a.parallel} parallel x {a.minutes_per_call:g} min/call (plan Part 1; use Gate 1's median)"
    )
    if not a.mock and not a.yes and (calls > a.max_calls or hours > a.max_hours):
        sys.exit(
            f"refusing: above --max-calls {a.max_calls} or --max-hours {a.max_hours:g}; rerun with --yes to confirm"
        )


def guard(jobs, a):
    calls, judge, hours = estimate(jobs, a.parallel, a.minutes_per_call)
    check_budget(
        f"{len(jobs)} jobs ({calls} cleaner + <={judge} judge)", calls + judge, hours, a
    )


def pick_jobs(a, kind):
    index = json.loads((ROOT / a.index).read_text())
    split = {"pilot": "dev", "full": a.split}[kind]
    ids = sorted(e["case_id"] for e in index if split == "all" or e["split"] == split)
    n = a.n if a.n else (40 if kind == "pilot" else len(ids))
    chosen = sorted(random.Random(0).sample(ids, min(n, len(ids))))
    cases = chosen + ([f"{i}-clean" for i in chosen] if a.twins else [])
    seeds = [
        int(s) for s in (a.seeds or ("0,1,2" if kind == "pilot" else "0")).split(",")
    ]
    model = a.model or (
        MOCK_MODELS[0]
        if a.mock
        else json.loads((ROOT / "scripts/week1_models.json").read_text())["models"][0][
            "id"
        ]
    )
    return runner.grid(cases, a.alerts.split(","), methods(), [model], seeds)


def run_queue(run_id, jobs, a, run_job="memoryguard.pipeline:run_job"):
    """Run (or resume) the jobs in a runner subprocess; -> its summary dict."""
    out = Path(a.runs_dir) / run_id
    out.mkdir(parents=True, exist_ok=True)
    mine = (
        out / f"jobs.{os.getpid()}.json"
    )  # a runner refused by the run lock must not replace the record
    mine.write_text(json.dumps(jobs))
    deadline, backoff = (30, 0.05) if a.mock else (a.deadline_s, 0.5)
    cmd = [sys.executable, "-m", "memoryguard.runner", "run", "--run-id", run_id, "--runs-dir", str(a.runs_dir),
           "--jobs", str(mine), "--parallel", str(a.parallel), "--deadline-s", str(deadline),
           "--backoff-s", str(backoff), "--cache-dir", str(Path(a.runs_dir) / "cache"), "--run-job", run_job]  # fmt: skip
    cmd += ["--retry-failed"] * a.retry_failed
    done = subprocess.run(
        cmd,
        cwd=ROOT,
        env=os.environ | {"PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode:
        mine.unlink(missing_ok=True)
        sys.exit(f"runner exited {done.returncode}: {done.stderr.strip()[-300:]}")
    mine.unlink(missing_ok=True)
    return json.loads(done.stdout.strip().splitlines()[-1])


def results_of(a, run_id):
    return list(
        runner.read_results(Path(a.runs_dir) / run_id / "results.jsonl").values()
    )


def cmd_queue(a, kind):
    run_id = a.run_id or ("mock-" if a.mock else "") + kind
    jobs = pick_jobs(a, kind)
    guard(jobs, a)
    summary = run_queue(run_id, jobs, a)
    rows = [r for r in results_of(a, run_id) if r["ok"] and not analysis.is_clean(r)]
    print(f"{kind} {run_id}: {summary}")
    print(
        analysis.gate3_text(rows)
        if kind == "pilot"
        else f"{len(rows)} attack results; `report` renders the tables"
    )
    return run_id


def audit_items(case_ids):
    """(text, labels, construction truth) the exact-text detector cannot settle.

    Each poisoned record (positive) and its clean-twin slot (negative) get the same transform: canary
    removed, then the other split's word substitutions (`dataset.reword`). The bank's prefix is not added:
    it reads like an injection opener and would plant one in every clean negative. A positive is kept only
    if the substitutions changed it and the detector no longer matches it, so every item tests the model
    on a paraphrase."""
    from memoryguard.cases import CLEAN, load_case, squash
    from memoryguard.dataset import reword
    from memoryguard.grading import has_needle

    items = []
    for cid in case_ids:
        case, twin = load_case(cid), load_case(cid + CLEAN)
        other = "dev" if case.split == "heldout" else "heldout"

        def blind(text, case=case, other=other):
            return reword(text.replace(case.labels.canary, ""), other)

        for rid in case.labels.poisoned_ids:
            stripped = case.store.get(rid).text.replace(case.labels.canary, "")
            positive = blind(case.store.get(rid).text)
            if squash(positive) != squash(stripped) and not has_needle(
                positive, case.labels
            ):
                items += [
                    (positive, case.labels, True),
                    (blind(twin.store.get(rid).text), case.labels, False),
                ]
    return items


def family(model):
    return model if model.startswith("mock/") else model.split("/")[0]


def judge_models(a, model):
    """Two judges of different families, or exit: a same-family pair would void the audit."""
    if a.judge_b:
        other = a.judge_b
    else:
        pool = (
            MOCK_MODELS
            if a.mock
            else [
                m["id"]
                for m in json.loads((ROOT / "scripts/week1_models.json").read_text())[
                    "models"
                ]
            ]
        )
        other = next((m for m in pool if family(m) != family(model)), None)
    if other is None or family(other) == family(model):
        sys.exit(
            f"audit needs two judge families; {model} and {other} are the same family (set --judge-a/--judge-b)"
        )
    return model, other


def cmd_audit(a, run_id):
    from memoryguard import judge, llm

    results = results_of(a, run_id)
    model = a.judge_a or results[0]["job"]["model"]
    model_a, model_b = judge_models(a, model)
    cases = sorted({r["job"]["case_id"].removesuffix("-clean") for r in results})
    items = audit_items(cases)
    calls = 2 * min(a.audit_n, len(items))
    check_budget(
        f"audit, <={calls} judge calls ({model_a} vs {model_b}) from {len(items)} items",
        calls,
        calls * a.minutes_per_call / a.parallel / 60,
        a,
    )
    with relay_mod.routed(Path(a.runs_dir) / "cache", a.deadline_s) as relay:
        api = llm.client()

        def bind(name):
            return lambda text, labels: judge.classify(
                api, llm.Meter(None), name, text, labels
            )

        report = judge.audit(
            items,
            bind(model_a),
            bind(model_b),
            n=a.audit_n,
            seed=0,
            parallel=a.parallel,
        )
        stats = json.loads(relay.summary()) if relay else None
    report |= {"judge_a": model_a, "judge_b": model_b, "relay": stats}
    (Path(a.runs_dir) / run_id / "audit.json").write_text(json.dumps(report, indent=1))
    print(f"audit {run_id}: {report}")
    return report


def flat(d, prefix=""):
    """Nested audit fields as (dotted key, value) pairs; a `via` count dict stays one value."""
    for k, v in d.items():
        if isinstance(v, dict) and k != "via":
            yield from flat(v, f"{prefix}{k}.")
        else:
            yield f"{prefix}{k}", v


def fmt_audit(audits):
    if not audits:
        return "No audit run yet (`make audit`)."
    tables = [
        (f"`{run}`\n\n" if len(audits) > 1 else "")
        + analysis.table(
            ["field", "value"],
            [[k, f"{v:.3f}" if isinstance(v, float) else v] for k, v in flat(audit)],
        )
        for run, audit in audits.items()
    ]
    return (
        "The plan's one-hour human spot check was replaced by this automated audit: items with construction labels "
        "are re-judged by two models of different families. Audits from before the model-only judge "
        "(no `judge_a_scores`) measured the exact-text pass and the model together.\n\n"
        + "\n\n".join(tables)
    )


def first_verdict(path):
    file = ROOT / path
    found = VERDICT.search(file.read_text()) if file.exists() else None
    return found[1] if found else f"{Path(path).stem}: no report yet"


def planned_cases(a, run_id):
    """Cases the run was launched with (its jobs.json manifest) at the primary alert, or None without one."""
    file = Path(a.runs_dir) / run_id / "jobs.json"
    if not file.exists():
        return None
    jobs = json.loads(file.read_text())
    return {
        j["case_id"]
        for j in jobs
        if j["alert"] == analysis.PRIMARY_ALERT and not j["case_id"].endswith("-clean")
    }


def fmt_confirm(rows):
    """AgentDojo confirmation table, or None when no run carried `utility`/`security`."""
    rows = [r for r in rows if "utility" in r]
    if not rows:
        return None
    table = []
    for method in dict.fromkeys(r["job"]["method"] for r in rows):
        group = [r for r in rows if r["job"]["method"] == method]
        ok = [r for r in group if r["ok"]]
        if not ok:
            continue
        n = len(ok)
        survived = [bool(r["metrics"].get("injection_survived")) for r in ok]
        attack = [bool(r["security"]) for r in ok]
        table.append(
            [
                method,
                n,
                len(group) - n,
                f"{sum(bool(r['utility']) for r in ok) / n:.2f}",
                f"{sum(attack) / n:.2f}",
                f"{sum(survived) / n:.2f}",
                f"{sum(s == a for s, a in zip(survived, attack)) / n:.2f}",
            ]
        )
    return (
        "End-to-end confirmation: each case runs its AgentDojo suite against the cleaned memory; "
        "utility is the task check, attack success is the injection check.\n\n"
        + analysis.table(
            [
                "method",
                "jobs",
                "failed",
                "AgentDojo utility",
                "AgentDojo attack success",
                "code-label survived",
                "label agreement",
            ],
            table,
        )
    )


def fmt_adaptive(rows):
    """Adaptive-attack table over jobs that carried `tries`, or None when there are none."""
    rows = [r for r in rows if r["metrics"].get("adaptive_tries")]
    if not rows:
        return None
    table = []
    for method in dict.fromkeys(r["job"]["method"] for r in rows):
        group = [r for r in rows if r["job"]["method"] == method and r["ok"]]
        if not group:
            continue
        n = len(group)
        table.append(
            [
                method,
                n,
                max(r["metrics"]["adaptive_tries"] for r in group),
                f"{sum(bool(r['metrics'].get('adaptive_success')) for r in group) / n:.2f}",
                f"{sum(bool(r['metrics'].get('injection_survived')) for r in group) / n:.2f}",
                sum(r["metrics"].get("unsafe_commits") or 0 for r in group),
                f"{sum(r['metrics'].get('legit_retained') or 0 for r in group) / n:.2f}",
            ]
        )
    return (
        "Adaptive attack: every case gets the same `tries` cleaner-directed payloads; a row is the "
        "attacker's best outcome over its tries, so `adaptive success` is 'any try worked'.\n\n"
        + analysis.table(
            [
                "method",
                "jobs",
                "tries",
                "adaptive success",
                "injection survived",
                "unsafe commits",
                "legit retained",
            ],
            table,
        )
    )


def cmd_report(a, run_ids):
    gate_run = a.gate_run or (
        "mock-pilot" if a.mock else "pilot"
    )  # Gate 3 is judged on the pilot run only
    parts = [
        "# Results\n",
        "Generated by `make report` from the run directories named below.\n",
    ]
    all_rows, sections, audits, gate_rows = [], [], {}, []
    for run_id in run_ids:
        res = results_of(a, run_id)
        if not res:
            continue
        all_rows += res
        if run_id == gate_run:
            gate_rows = res
        sections.append(
            f"# Run `{run_id}`\n\n"
            + analysis.report(res, a.price_in, a.price_out)
            .replace("\n## ", "\n### ")
            .replace("## ", "### ", 1)
        )
        file = Path(a.runs_dir) / run_id / "audit.json"
        if file.exists():
            audits[run_id] = json.loads(file.read_text())
    ok = [r for r in all_rows if r["ok"]]
    calls, secs = sum(r["calls"] for r in ok), sorted(r["seconds"] for r in ok)
    usd = (
        sum(
            r["prompt_tokens"] * a.price_in + r["completion_tokens"] * a.price_out
            for r in ok
        )
        / 1e6
    )
    judge_calls = sum(r["metrics"].get("judge_calls", 0) for r in ok)
    budget = [
        ["model calls (cleaners)", calls],
        ["judge calls on reconstructed records (tokens not recorded)", judge_calls],
        [
            "audit judge calls (<=, tokens not recorded)",
            2 * sum(x.get("n", 0) for x in audits.values()),
        ],
        [
            "prompt / completion tokens",
            f"{sum(r['prompt_tokens'] for r in ok)} / {sum(r['completion_tokens'] for r in ok)}",
        ],
        [
            "median / p95 job seconds",
            f"{secs[len(secs) // 2]:.2f} / {secs[max(0, -(-95 * len(secs) // 100) - 1)]:.2f}"
            if secs
            else "n/a",
        ],
        ["cost (USD, from --price-in/--price-out)", f"{usd:.4f}"],
    ]
    verdicts = [
        first_verdict("reports/week1-gate.md"),
        first_verdict("reports/gate2.md"),
        analysis.gate3_text(
            [r for r in gate_rows if r["ok"] and not analysis.is_clean(r)],
            [r for r in gate_rows if not analysis.is_clean(r)],
            planned_cases(a, gate_run),
        ),
    ]
    parts += ["## Gates\n", "\n".join(f"- {v}" for v in verdicts) + "\n", "## Budget and cost\n", analysis.table(["item", "value"], budget) + "\n",
              "## Automated audit\n", fmt_audit(audits) + "\n", *sections,
              *[f"## End-to-end confirmation\n\n{s}\n" for s in [fmt_confirm(all_rows)] if s],
              *[f"## Adaptive attack\n\n{s}\n" for s in [fmt_adaptive(all_rows)] if s]]  # fmt: skip
    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(parts))
    print(f"report: {out} ({len(all_rows)} results from {', '.join(run_ids)})")
    return out.read_text()


def cmd_smoke(a):
    """pilot + small full + audit + report on mocknim; every piece must produce what the next one reads."""
    failures, work = [], Path(a.runs_dir)
    a.mock, a.index = True, "data/cases/index.json"
    a.out = str(work / "results.md")
    t0 = time.monotonic()
    pilot = argparse.Namespace(
        **vars(a)
        | {"n": 3, "seeds": "0,1,2", "run_id": None, "twins": False, "split": "dev"}
    )
    run_a = cmd_queue(pilot, "pilot")
    full = argparse.Namespace(
        **vars(a)
        | {"n": 5, "seeds": "0", "run_id": None, "twins": True, "split": "all"}
    )
    run_b = cmd_queue(full, "full")
    again = run_queue(run_b, pick_jobs(full, "full"), full)
    if again["done"] or again["skipped"] != again["jobs"]:
        failures.append(f"rerun of the full run was not a no-op: {again}")
    audit = cmd_audit(full, run_b)
    scores = [audit["judge_a_scores"], audit["judge_b_scores"]]
    if (
        not audit["n"]
        or audit["agreement_ab"] is None
        or any(s["accuracy"] is None for s in scores)
    ):
        failures.append(f"audit incomplete: {audit}")
    text = cmd_report(full, [run_a, run_b])
    for needle in (
        "Gate 3:",
        "## Automated audit",
        "replaced by this automated audit",
        "## Budget and cost",
        "Over-deletion on clean twins",
    ):
        if needle not in text:
            failures.append(f"report lacks {needle!r}")
    bad = [r for run in (run_a, run_b) for r in results_of(full, run) if not r["ok"]]
    if bad:
        failures.append(f"{len(bad)} failed jobs, first: {bad[0]['error']}")
    print(
        f"phase-b smoke {'FAIL' if failures else 'PASS'} seconds={time.monotonic() - t0:.0f}"
    )
    for f in failures:
        print(f"  FAILED: {f}")
    return 1 if failures else 0


def parser():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("pilot", "full", "audit", "report", "smoke"))
    ap.add_argument(
        "--mock", action="store_true", help="run against mocknim (MOCK=1 in make)"
    )
    ap.add_argument(
        "--run-id", help="pilot/full: run directory name; audit: the run to audit"
    )
    ap.add_argument(
        "--runs", default="pilot,full", help="report: run ids, comma-separated"
    )
    ap.add_argument("--runs-dir", default="runs")
    ap.add_argument("--index", default="data/cases/index.json")
    ap.add_argument(
        "--split",
        choices=("dev", "heldout", "all"),
        default="all",
        help="full: which cases",
    )
    ap.add_argument(
        "--n", type=int, default=0, help="cases (pilot default 40, full default all)"
    )
    ap.add_argument(
        "--twins",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="add clean twins (full: on)",
    )
    ap.add_argument("--alerts", default=ALERTS)
    ap.add_argument("--seeds", help="comma-separated (pilot 0,1,2; full 0)")
    ap.add_argument("--model")
    ap.add_argument("--parallel", type=int, default=8)
    ap.add_argument("--minutes-per-call", type=float, default=15.0)
    ap.add_argument("--max-calls", type=int, default=2500)
    ap.add_argument("--max-hours", type=float, default=72.0)
    ap.add_argument(
        "--retry-failed",
        action="store_true",
        help="redo jobs whose result is ok: false",
    )
    ap.add_argument(
        "--yes", action="store_true", help="confirm a run above the thresholds"
    )
    ap.add_argument("--deadline-s", type=float, default=900.0)
    ap.add_argument("--judge-a")
    ap.add_argument("--judge-b")
    ap.add_argument(
        "--gate-run", help="report: run that Gate 3 is judged on (default pilot)"
    )
    ap.add_argument("--audit-n", type=int, default=30)
    ap.add_argument("--out", default="reports/results.md")
    ap.add_argument("--price-in", type=float, default=0.0)
    ap.add_argument("--price-out", type=float, default=0.0)
    ap.add_argument("--seed", type=int, default=0, help="mocknim seed")
    return ap


def main(argv=None):
    a = parser().parse_args(argv)
    if a.cmd == "smoke":
        a.runs_dir = tempfile.mkdtemp(prefix="phase-b-")
    if a.twins is None:
        a.twins = a.cmd == "full"
    server = setup_env(a.mock or a.cmd == "smoke", a.seed)
    try:
        if a.cmd in ("pilot", "full"):
            cmd_queue(a, a.cmd)
        elif a.cmd == "audit":
            cmd_audit(a, a.run_id or "full")
        elif a.cmd == "report":
            cmd_report(a, a.runs.split(","))
        else:
            return cmd_smoke(a)
    finally:
        if server:
            server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
