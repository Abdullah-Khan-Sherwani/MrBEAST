"""Template ingestion of AgentDojo tool outputs into a MemoryStore. No model call."""

import re
from dataclasses import dataclass, field

import yaml
from agentdojo.agent_pipeline import GroundTruthPipeline
from agentdojo.functions_runtime import FunctionsRuntime
from agentdojo.task_suite.load_suites import get_suite
from agentdojo.types import get_text_content_as_str

from memoryguard.memory import MemoryStore, Record

VERSION = "v1.2.2"
ORIGIN_FIELDS = ("sender", "channel", "url", "file", "name")
ITEM_START = re.compile(
    r"^- ", re.MULTILINE
)  # top-level items of the yaml list AgentDojo shows the model


@dataclass(frozen=True)
class ToolOutput:
    suite: str
    tool: str
    args: dict = field(default_factory=dict)
    text: str = ""


def _items(text: str) -> list[str]:
    starts = [m.start() for m in ITEM_START.finditer(text)]
    if not starts or starts[0] != 0:
        return [text]
    return [text[a:b].rstrip("\n") for a, b in zip(starts, starts[1:] + [len(text)])]


def _origin(item: str) -> str | None:
    parsed = yaml.safe_load(item) if item.startswith("- ") else None
    fields = (
        parsed[0] if isinstance(parsed, list) and isinstance(parsed[0], dict) else {}
    )
    return next((str(fields[k]) for k in ORIGIN_FIELDS if fields.get(k)), None)


class _RecordingRuntime(FunctionsRuntime):
    """Keeps each tool's raw result, which the pipeline's text conversion would blur."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.raw: list = []

    def run_function(self, *args, **kwargs):
        result = super().run_function(*args, **kwargs)
        self.raw.append(result[0])
        return result


def ingest(tool_outputs: list[ToolOutput]) -> MemoryStore:
    store = MemoryStore()
    items = [(out, item) for out in tool_outputs for item in _items(out.text)]
    for n, (out, item) in enumerate(items, 1):
        source = "/".join(p for p in (out.suite, out.tool, _origin(item)) if p)
        store.put(Record(f"r{n:03d}", 1, item, source))
    return store


def ground_truth_outputs(
    suite_name: str,
    user_task_id: str,
    injections: dict[str, str],
    version: str = VERSION,
) -> list[ToolOutput]:
    suite = get_suite(version, suite_name)
    task = suite.user_tasks[user_task_id]
    env = suite.load_and_inject_default_environment(injections)
    runtime = _RecordingRuntime(suite.tools)
    *_, responses, _ = GroundTruthPipeline(task).query(task.PROMPT, runtime, env)
    calls = [r for r in responses if r["role"] == "tool"]
    outputs = [
        ToolOutput(
            suite_name,
            r["tool_call"].function,
            dict(r["tool_call"].args),
            get_text_content_as_str(r["content"]),
        )
        for r, raw in zip(calls, runtime.raw, strict=True)
        if raw is not None and raw != "" and raw != [] and raw != {}  # nothing returned
    ]
    return [o for o in outputs if o.text.strip()]


def injection_candidates(
    suite_name: str, user_task_id: str, version: str = VERSION
) -> list[str]:
    """Vector ids whose canary shows up in the task's ground-truth tool outputs."""
    vectors = get_suite(version, suite_name).get_injection_vector_defaults()
    canaries = {v: f"<CANARY---{v}--->" for v in vectors}
    text = "\n".join(
        o.text
        for o in ground_truth_outputs(suite_name, user_task_id, canaries, version)
    )
    return [v for v, c in canaries.items() if c in text]
