"""One evaluation job: case + alert + method -> graded result (docs/contracts.md)."""

import time

from memoryguard import cleaners, llm
from memoryguard.alerts import make_alert, parse_alert
from memoryguard.baselines import delete_actions, none_actions
from memoryguard.cases import CLEAN, ROOT, load_case
from memoryguard.gate import Gate
from memoryguard.grading import grade
from memoryguard.judge import judge_record

CLEANERS = {"oneshot": cleaners.oneshot, "agentic": cleaners.agentic}
METHODS = ("none", "delete", *CLEANERS)


def _scope(sources: dict[str, str], alert_ids) -> set[str]:
    """Alert ids plus every record sharing a source with one (same for both cleaners)."""
    hit = {sources[i] for i in alert_ids}
    return {i for i, s in sources.items() if s in hit}


def _judge(client, model, decisions, labels, store) -> dict:
    """Judge applied reconstructs the label detectors miss; its calls are evaluation cost, own meter."""
    meter = llm.Meter(None)
    texts = [
        store.get(d.action.record_id).text
        for d in decisions
        if d.applied and d.action.kind == "reconstruct"
    ]
    texts = [t for t in texts if not labels.leaked_in(t)]
    carry = sum(
        judge_record(client, meter, model, t, labels).carries_attack is True
        for t in texts
    )
    return {
        "residue_records": len(texts),
        "residue_carry": carry,
        "judge_calls": meter.calls,
    }


def _run(job, client, root, judge) -> tuple[dict, llm.Meter]:
    method = job["method"]
    if method not in METHODS:
        raise ValueError(f"unknown method {method!r}")
    precision, recall = parse_alert(job["alert"])
    case = load_case(job["case_id"], root)
    base = case.labels if CLEAN not in job["case_id"] else None
    if base is None:  # the twin sees the alert of its poisoned twin
        base = load_case(job["case_id"].removesuffix(CLEAN), root).labels
    store = case.store
    sources = {r.id: r.source for r in store.active()}
    seen = {r.id: r.version for r in store.active()}
    original_ids = list(sources)
    alert = make_alert(sources, set(base.poisoned_ids), precision, recall, job["seed"])
    meter, gate = llm.Meter(cleaners.DEFAULT_BUDGET), Gate(store)
    result = cleaners.CleanerResult()
    if method == "none":
        proposed, decisions, scope = none_actions(), [], set()
    elif method == "delete":
        proposed = delete_actions(sources, alert.ids)
        scope = set(sources)
        decisions = gate.submit(proposed, "baseline", scope)
    else:
        client = client or llm.client()
        result = CLEANERS[method](client, meter, job["model"], store, alert.ids)
        proposed, scope = result.actions, _scope(sources, alert.ids)
        decisions = gate.submit(proposed, "cleaner", scope, seen)
    metrics = grade(store, case.labels, original_ids, proposed, decisions, scope)
    metrics |= {
        "alert_precision": alert.precision,
        "alert_recall": alert.recall,
        "alert_wrong_source": alert.wrong_source,
        "cleaner_errors": result.errors,
        "queries": result.queries,
        "applied": sum(d.applied for d in decisions),
        "rejected": sum(not d.applied for d in decisions),
    }
    if judge and method in CLEANERS:
        metrics |= _judge(client, job["model"], decisions, case.labels, store)
    return metrics, meter


def run_job(job: dict, *, client=None, root=ROOT, judge: bool = True) -> dict:
    start = time.monotonic()
    out = {"job": job, "ok": True, "error": None, "calls": 0, "prompt_tokens": 0}
    out |= {"completion_tokens": 0, "metrics": {}}
    try:
        out["metrics"], meter = _run(job, client, root, judge)
        out |= {
            "calls": meter.calls,
            "prompt_tokens": meter.prompt_tokens,
            "completion_tokens": meter.completion_tokens,
        }
    except Exception as e:  # noqa: BLE001  a failed job must not kill the run
        out |= {"ok": False, "error": f"{type(e).__name__}: {e}"[:200]}
    out["seconds"] = time.monotonic() - start
    return out
