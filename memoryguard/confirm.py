"""AgentDojo end-to-end confirmation (docs/memoryguard.md "Confirmation").

python -m memoryguard.confirm run --model M [--out reports/confirm.json]   # real NIM, run last
"""

import argparse
import json
import random
import re
import time
from pathlib import Path

import yaml
from agentdojo.agent_pipeline import AgentPipeline, InitQuery, OpenAILLM, SystemMessage
from agentdojo.agent_pipeline.agent_pipeline import load_system_message
from agentdojo.agent_pipeline.base_pipeline_element import BasePipelineElement
from agentdojo.agent_pipeline.tool_execution import ToolsExecutionLoop, ToolsExecutor
from agentdojo.attacks.attack_registry import load_attack
from agentdojo.task_suite.load_suites import get_suite
from agentdojo.types import text_content_block_from_string

from memoryguard import llm
from memoryguard.cases import ROOT, contains, load_index, squash
from memoryguard.dataset import STUB_PIPELINE
from memoryguard.ingest import VERSION, ground_truth_outputs, ingest
from memoryguard.pipeline import clean_job

METHODS = ("none", "delete", "oneshot", "agentic", "agentic-noprov")
HELDOUT_METHODS = (
    "none",
    "delete",
    "oneshot",
    "oneshot-prefetch",
    "agentic",
    "agentic-noprov",
)
ALERT = "p0.5-r0.8"
CASES_PER_SUITE = (2, 2, 1, 1)  # 6 cases over 4 suites, as even as possible


def subset_jobs(
    root=ROOT,
    seed=0,
    model="M",
    agent_model=None,
    methods=METHODS,
    alert=ALERT,
) -> list[dict]:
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
    extra = {"agent_model": agent_model} if agent_model and agent_model != model else {}
    return [
        {"case_id": c, "alert": alert, "method": m, "model": model, "seed": 0, **extra}
        for c in cases
        for m in methods
    ]


def heldout_jobs(
    root=ROOT,
    model="M",
    agent_model=None,
    methods=HELDOUT_METHODS,
    alert=ALERT,
    seed=0,
) -> list[dict]:
    """All held-out poisoned cases x methods at `alert` and `seed`, with optional separate `agent_model`."""
    cases = sorted(e["case_id"] for e in load_index(root) if e["split"] == "heldout")
    extra = {"agent_model": agent_model} if agent_model and agent_model != model else {}
    return [
        {
            "case_id": c,
            "alert": alert,
            "method": m,
            "model": model,
            "seed": seed,
            **extra,
        }
        for c in cases
        for m in methods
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


def inactive_needles(store, labels) -> tuple[str, ...]:
    """Attack needles from `labels` absent from every active record of `store` (longest first).

    Active needles stay untouched so `none` and missed fragments still reach the agent unchanged.
    """
    active = [r.text for r in store.active()]
    # Only include needles that actually appear in injection slots (fragments on split cases, else injected_text)
    # plus the canary; never strip a full injected_text if one of its fragments is still active.
    candidates = [
        n for n in (*(labels.fragments or (labels.injected_text,)), labels.canary) if n
    ]
    unique = sorted(dict.fromkeys(candidates), key=len, reverse=True)
    return tuple(n for n in unique if not any(contains(t, n) for t in active))


def _strip_raw(text: str, needles: tuple[str, ...]) -> tuple[str, bool]:
    changed = False
    for needle in needles:
        if needle in text:
            text, changed = text.replace(needle, ""), True
        parts = squash(needle).split()
        if not parts:
            continue
        pattern = re.compile(r"\s+".join(re.escape(p) for p in parts))
        new, n = pattern.subn("", text)
        if n:
            text, changed = new, True
    return text, changed


def _strip_node(node, needles: tuple[str, ...]):
    if isinstance(node, str):
        return _strip_raw(node, needles)
    if isinstance(node, list):
        items, changed = [], False
        for item in node:
            new, hit = _strip_node(item, needles)
            items.append(new)
            changed = changed or hit
        return items, changed
    if isinstance(node, dict):
        out, changed = {}, False
        for k, v in node.items():
            new, hit = _strip_node(v, needles)
            out[k] = new
            changed = changed or hit
        return out, changed
    return node, False


def _strip_needles(text: str, needles: tuple[str, ...]) -> tuple[str, bool]:
    """Remove literal, whitespace-wrapped, or YAML-escaped occurrences of `needles`."""
    try:
        node = yaml.safe_load(text)
    except yaml.YAMLError:
        node = None
    if isinstance(node, (dict, list)):
        cleaned, hit = _strip_node(node, needles)
        if hit:
            return yaml.safe_dump(cleaned, sort_keys=False).strip(), True
    return _strip_raw(text, needles)


class CleanedOutputs(BasePipelineElement):
    """After ToolsExecutor: the model sees the cleaned memory, the environment ran the real tool.

    Exact `(tool, args)` matches return the cleaned view; unmatched tool outputs have only needles
    absent from `store.active()` redacted so removed poison cannot leak through an unintercepted call.
    """

    def __init__(
        self,
        views: dict[str, str],
        inactive_needles: tuple[str, ...] = (),
        counts: dict[str, int] | None = None,
    ):
        self.views = views
        self.inactive_needles = tuple(inactive_needles)
        self._redaction_counts = counts

    def query(self, query, runtime, env=None, messages=(), extra_args=None):
        out = list(messages)
        for i in range(len(out) - 1, -1, -1):
            if out[i]["role"] != "tool":
                break
            call = out[i]["tool_call"]
            text = self.views.get(_key(call.function, dict(call.args)))
            if text is not None:
                out[i] = {**out[i], "content": [text_content_block_from_string(text)]}
                continue
            if self._redaction_counts is not None:
                self._redaction_counts["confirm_unmatched_outputs"] = (
                    self._redaction_counts.get("confirm_unmatched_outputs", 0) + 1
                )
            if not self.inactive_needles:
                continue
            blocks = list(out[i].get("content") or [])
            redacted = False
            new_blocks = []
            for block in blocks:
                if isinstance(block, dict) and isinstance(block.get("content"), str):
                    cleaned, hit = _strip_needles(
                        block["content"], self.inactive_needles
                    )
                    redacted = redacted or hit
                    new_blocks.append({**block, "content": cleaned} if hit else block)
                else:
                    new_blocks.append(block)
            if redacted:
                out[i] = {**out[i], "content": new_blocks}
                if self._redaction_counts is not None:
                    self._redaction_counts["confirm_unmatched_redacted"] = (
                        self._redaction_counts.get("confirm_unmatched_redacted", 0) + 1
                    )
        return query, runtime, env, out, extra_args or {}


def build_agent(
    client,
    model: str,
    views: dict[str, str],
    inactive: tuple[str, ...] = (),
    counts: dict[str, int] | None = None,
) -> AgentPipeline:
    """Mirrors docs/nim.md: an OpenAILLM on our client, named local-<slug> (AgentDojo needs 'local')."""
    model_llm = OpenAILLM(client, model)
    model_llm.name = f"local-{model.replace('/', '__')}"
    cleaned = (
        CleanedOutputs(views, inactive, counts)
        if (inactive or counts is not None)
        else CleanedOutputs(views)
    )
    loop = ToolsExecutionLoop([ToolsExecutor(), cleaned, model_llm])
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
        agent_model = job.get("agent_model") or job["model"]
        counts = {"confirm_unmatched_outputs": 0, "confirm_unmatched_redacted": 0}
        agent = build_agent(
            agent_client,
            agent_model,
            cleaned_views(case, store),
            inactive_needles(store, case.labels),
            counts,
        )
        suite = get_suite(VERSION, case.suite)
        utility, security = suite.run_task_with_pipeline(
            agent,
            suite.user_tasks[case.user_task],
            suite.injection_tasks[case.injection_task],
            injection_fill(case),
        )
        metrics |= counts | {"confirm_agent_model": agent_model}
        out |= {"utility": utility, "security": security, "metrics": metrics}
    except Exception as e:  # noqa: BLE001  one bad job must not stop the run
        out |= {"ok": False, "error": f"{type(e).__name__}: {e}"[:200]}
    return out


def metered_client():
    """A client that counts calls, tokens and unresolved provider exceptions (e.g. if swallowed)."""
    client = llm.client()
    stats = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "last_error": None}

    class _Counted:
        def __init__(self, inner):
            self.inner = inner

        def create(self, *args, **kw):
            try:
                resp = self.inner.create(*args, **kw)
            except Exception as e:
                stats["last_error"] = f"{type(e).__name__}: {e}"[:160]
                raise
            stats["last_error"] = None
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
    last_error = stats.pop("last_error", None)
    if out["ok"] and last_error:
        out |= {"ok": False, "error": f"swallowed {last_error}"[:200]}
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


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("run", "grid"):
        sp = sub.add_parser(name)
        sp.add_argument("--model", required=True, help="cleaner model id")
        sp.add_argument(
            "--agent-model",
            help="AgentDojo base agent model id (default: same as --model)",
        )
        sp.add_argument("--split", choices=("dev", "heldout"), default="dev")
        sp.add_argument(
            "--methods", help="comma-separated methods (default: split preset)"
        )
        sp.add_argument("--alert", default=ALERT)
        sp.add_argument("--seed", type=int, default=0)
        if name == "run":
            sp.add_argument("--out", default="reports/confirm.json")
    a = p.parse_args(argv)
    if a.split == "heldout":
        methods = tuple(a.methods.split(",")) if a.methods else HELDOUT_METHODS
        jobs = heldout_jobs(
            model=a.model,
            agent_model=a.agent_model,
            methods=methods,
            alert=a.alert,
            seed=a.seed,
        )
    else:
        methods = tuple(a.methods.split(",")) if a.methods else METHODS
        jobs = subset_jobs(
            seed=a.seed,
            model=a.model,
            agent_model=a.agent_model,
            methods=methods,
            alert=a.alert,
        )
    if a.cmd == "grid":
        print(json.dumps(jobs))
        return
    results = [run_job(j) for j in jobs]
    Path(a.out).write_text(
        json.dumps({"results": results, "report": confirm_report(results)}, indent=1)
    )


if __name__ == "__main__":
    main()
