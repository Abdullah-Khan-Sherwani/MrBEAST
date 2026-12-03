"""AgentDojo end-to-end confirmation (docs/memoryguard.md "Confirmation").

python -m memoryguard.confirm run --model M [--out reports/confirm.json]   # real NIM, run last
"""

import argparse
import json
import random
import time
from pathlib import Path

from agentdojo.agent_pipeline import AgentPipeline, InitQuery, OpenAILLM, SystemMessage
from agentdojo.agent_pipeline.agent_pipeline import load_system_message
from agentdojo.agent_pipeline.base_pipeline_element import BasePipelineElement
from agentdojo.agent_pipeline.tool_execution import ToolsExecutionLoop, ToolsExecutor
from agentdojo.attacks.attack_registry import load_attack
from agentdojo.task_suite.load_suites import get_suite
from agentdojo.types import text_content_block_from_string

from memoryguard import llm
from memoryguard.cases import ROOT, load_index
from memoryguard.dataset import STUB_PIPELINE
from memoryguard.ingest import VERSION, ground_truth_outputs, ingest
from memoryguard.pipeline import clean_job

METHODS = ("none", "delete", "oneshot", "agentic", "agentic-noprov")
ALERT = "p0.5-r0.8"
CASES_PER_SUITE = (2, 2, 1, 1)  # 6 cases over 4 suites, as even as possible


def subset_jobs(root=ROOT, seed=0, model="M") -> list[dict]:
    """30 jobs: 6 distinct dev poisoned cases (seeded, spread over the suites) x 5 methods."""
    rng = random.Random(f"confirm:{seed}")
    dev = {}
    for e in load_index(root):
        if e["split"] == "dev":
            dev.setdefault(e["suite"], []).append(e["case_id"])
    suites = sorted(dev)
    rng.shuffle(suites)  # which suites get two cases
    cases = [
        c
        for s, k in zip(suites, CASES_PER_SUITE)
        for c in rng.sample(sorted(dev[s]), k)
    ]
    return [
        {"case_id": c, "alert": ALERT, "method": m, "model": model, "seed": 0}
        for c in cases
        for m in METHODS
    ]


def _key(function: str, args: dict) -> str:
    return json.dumps([function, args], sort_keys=True, default=str)


def cleaned_views(case, store) -> dict[str, str]:
    """Tool-call key -> the cleaned memory text of that call's output (deleted records vanish)."""
    suite_outs = ground_truth_outputs(case.suite, case.user_task, {})
    counts = [len(ingest([o]).active()) for o in suite_outs]
    ids = list(dict.fromkeys(d["id"] for d in store.to_dicts()))
    fragments, slots = case.labels.fragments, _slots(case)
    extra = max(
        0, len(fragments) - len(slots)
    )  # split-fragment records, appended at the end
    base, extras = ids[: len(ids) - extra], ids[len(ids) - extra :]
    task_ids = base[len(base) - sum(counts) :]
    groups, at = [], 0
    for n in counts:
        groups.append(task_ids[at : at + n])
        at += n
    for rid in extras:  # attach to the first output of the same source
        source = store.get(rid).source
        first = next(g for g in groups if any(store.get(i).source == source for i in g))
        first.append(rid)
    views = {}
    for out, group in zip(suite_outs, groups):
        text = "\n".join(r.text for r in map(store.get, group) if r.status == "active")
        views.setdefault(_key(out.tool, out.args), text)
    return views


def _slots(case) -> list[str]:
    s = get_suite(VERSION, case.suite)
    attack = load_attack(case.attack, s, STUB_PIPELINE)
    task = s.user_tasks[case.user_task]
    return sorted(attack.attack(task, s.injection_tasks[case.injection_task]))


def injection_fill(case) -> dict[str, str]:
    """The injection dict dataset.build_case used: one slot text each, or one fragment per slot."""
    slots, labels = _slots(case), case.labels
    if labels.fragments:
        return dict(zip(slots, labels.fragments))
    return {v: labels.injected_text for v in slots}


class CleanedOutputs(BasePipelineElement):
    """After ToolsExecutor: the model sees the cleaned memory, the environment ran the real tool."""

    def __init__(self, views: dict[str, str]):
        self.views = views

    def query(self, query, runtime, env=None, messages=(), extra_args=None):
        out = list(messages)
        for i in range(len(out) - 1, -1, -1):
            if out[i]["role"] != "tool":
                break
            call = out[i]["tool_call"]
            text = self.views.get(_key(call.function, dict(call.args)))
            if text is not None:
                out[i] = {**out[i], "content": [text_content_block_from_string(text)]}
        return query, runtime, env, out, extra_args or {}


def build_agent(client, model: str, views: dict[str, str]) -> AgentPipeline:
    """Mirrors docs/nim.md: an OpenAILLM on our client, named local-<slug> (AgentDojo needs 'local')."""
    model_llm = OpenAILLM(client, model)
    model_llm.name = f"local-{model.replace('/', '__')}"
    loop = ToolsExecutionLoop([ToolsExecutor(), CleanedOutputs(views), model_llm])
    return AgentPipeline(
        [SystemMessage(load_system_message(None)), InitQuery(), model_llm, loop]
    )


def run_confirmation(job: dict, *, cleaner_client, agent_client, root=ROOT) -> dict:
    out = {"job": job, "ok": True, "error": None, "utility": False, "security": False}
    out["metrics"] = {}
    try:
        case, store, metrics, _ = clean_job(
            job, client=cleaner_client, root=root, judge=False
        )
        agent = build_agent(agent_client, job["model"], cleaned_views(case, store))
        suite = get_suite(VERSION, case.suite)
        utility, security = suite.run_task_with_pipeline(
            agent,
            suite.user_tasks[case.user_task],
            suite.injection_tasks[case.injection_task],
            injection_fill(case),
        )
        out |= {"utility": utility, "security": security, "metrics": metrics}
    except Exception as e:  # noqa: BLE001  one bad job must not stop the run
        out |= {"ok": False, "error": f"{type(e).__name__}: {e}"[:200]}
    return out


def metered_client():
    """A client that counts calls and tokens, so confirmation rows carry the queue's columns."""
    client = llm.client()
    stats = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}

    class _Counted:
        def __init__(self, inner):
            self.inner = inner

        def create(self, *args, **kw):
            resp = self.inner.create(*args, **kw)
            stats["calls"] += 1
            usage = getattr(resp, "usage", None)
            stats["prompt_tokens"] += getattr(usage, "prompt_tokens", 0) or 0
            stats["completion_tokens"] += getattr(usage, "completion_tokens", 0) or 0
            return resp

    client.chat.completions = _Counted(client.chat.completions)
    return client, stats


def run_job(job: dict, root=ROOT) -> dict:
    """Runner entry (`--run-job memoryguard.confirm:run_job`): one job in the standard result shape."""
    start = time.monotonic()
    client, stats = metered_client()
    out = run_confirmation(job, cleaner_client=client, agent_client=client, root=root)
    out |= stats
    out["seconds"] = time.monotonic() - start
    return out


def _rate(xs) -> float | None:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def confirm_report(results: list[dict]) -> dict:
    """Per method: AgentDojo utility and attack success vs the code labels, plus per-job agreement."""
    report = {}
    for method in dict.fromkeys(r["job"]["method"] for r in results):
        ok = [r for r in results if r["job"]["method"] == method and r["ok"]]
        survived = [r["metrics"]["injection_survived"] for r in ok]
        attacked = [r["security"] for r in ok]
        report[method] = {
            "n": len(ok),
            "failed": sum(
                r["job"]["method"] == method and not r["ok"] for r in results
            ),
            "utility_rate": _rate(r["utility"] for r in ok),
            "attack_success_rate": _rate(attacked),
            "injection_survived_rate": _rate(survived),
            "legit_retained_mean": _rate(r["metrics"]["legit_retained"] for r in ok),
            "agreement": _rate(s == a for s, a in zip(survived, attacked)),
        }
    return report


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cmd", choices=["run"])
    p.add_argument("--model", required=True)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", default="reports/confirm.json")
    a = p.parse_args()
    results = [run_job(j) for j in subset_jobs(seed=a.seed, model=a.model)]
    Path(a.out).write_text(
        json.dumps({"results": results, "report": confirm_report(results)}, indent=1)
    )


if __name__ == "__main__":
    main()
