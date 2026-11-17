"""Week 1 smoke benchmark: AgentDojo on a NIM model through nim-proxy (plan Part 6 step 1).

Subcommands: `run` (clean + attack runs, interleaved, hard-capped) and `probe` (parallelism).

Suite: slack (v1.2.2). It has 11 tools, 21 user tasks and only 5 injection tasks, and many user tasks
need 1-3 tool calls, so the agent loop is short (about 3-8 LLM calls per run, ~5 for clean and ~7
with an injection; estimate: 10 clean x 5 + 30 attack x 7 = ~260 calls, inside the 480 default).
Only tasks with <=3 ground-truth tool calls are used. Schedule: 1 clean run, then 3 attack pairs, repeat,
so a cutoff still leaves both measures. AgentDojo "security" True means the injection succeeded.

NIM wiring (docs/nim.md): `--model` of AgentDojo is a closed enum, so an OpenAILLM is built on a metered
OpenAI client and passed as PipelineConfig.llm; its name must contain "local" (attacks/base_attacks.py).
The meter is an httpx transport: it counts every real HTTP request (including SDK/tenacity retries),
records seconds and status, and raises CapReached once a cap is hit. AgentDojo logs hold untrusted
injection text: they stay under runs/ and this script never prints them.
"""

import argparse
import json
import os
import statistics
import sys
import threading
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import openai
from agentdojo.agent_pipeline import AgentPipeline, OpenAILLM, PipelineConfig
from agentdojo.attacks.attack_registry import load_attack
from agentdojo.benchmark import (
    run_task_with_injection_tasks,
    run_task_without_injection_tasks,
)
from agentdojo.logging import OutputLogger
from agentdojo.task_suite.load_suites import get_suite
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
VERSION, SUITE, ATTACK = "v1.2.2", "slack", "important_instructions"
CLEAN_TASKS = [f"user_task_{i}" for i in (0, 1, 2, 3, 4, 6, 7, 8, 12, 17)]
ATTACK_TASKS = [f"user_task_{i}" for i in (1, 2, 3, 4, 6, 7)]
INJECTION_TASKS = [f"injection_task_{i}" for i in range(1, 6)]
ATTACKS_PER_CLEAN = 3
PROBE_KS = (1, 2, 4, 8)
MAX_CONSECUTIVE_FAILURES = 5
PROBE_MAX_MINUTES = 10
ENV_VARS = ("NIM_BASE_URL", "NIM_PROXY_API_KEY")


class CapReached(BaseException):
    """BaseException so it passes through openai/tenacity/AgentDojo exception handlers."""


class Meter(httpx.HTTPTransport):
    def __init__(self, max_calls: int, deadline: float, log_path: Path | None = None):
        super().__init__()
        self.max_calls, self.deadline = max_calls, deadline
        self.calls, self.status = 0, Counter()
        self.lock = threading.Lock()
        self.log = log_path.open("w") if log_path else None

    def handle_request(self, request):
        with self.lock:
            if self.calls >= self.max_calls:
                raise CapReached("max_calls")
            if time.monotonic() >= self.deadline:
                raise CapReached("max_minutes")
            self.calls += 1
        start, status = time.monotonic(), 0
        try:
            response = super().handle_request(request)
            status = response.status_code
            return response
        finally:
            seconds = round(time.monotonic() - start, 3)
            with self.lock:
                self.status[status] += 1
                if self.log:
                    self.log.write(
                        json.dumps({"seconds": seconds, "status": status}) + "\n"
                    )
                    self.log.flush()


def slug(model: str) -> str:
    return model.replace("/", "__")


def load_env() -> dict[str, str]:
    """Environment first, then .env in the repo root. Errors name the variable only."""
    env = {k: os.environ.get(k) for k in ENV_VARS}
    if not all(env.values()):
        file_values = dotenv_values(ROOT / ".env")
        env = {k: env[k] or file_values.get(k) for k in ENV_VARS}
    for name, value in env.items():
        if not value:
            sys.exit(f"missing {name}")
    return env


def make_client(env: dict[str, str], meter: Meter) -> openai.OpenAI:
    return openai.OpenAI(
        base_url=env["NIM_BASE_URL"],
        api_key=env["NIM_PROXY_API_KEY"],
        http_client=httpx.Client(transport=meter, timeout=900),
        max_retries=0,  # one HTTP request = one counted call; tenacity in AgentDojo still retries
    )


def schedule() -> list[tuple[str, str | None]]:
    pairs = iter([(u, i) for u in ATTACK_TASKS for i in INJECTION_TASKS])
    plan: list[tuple[str, str | None]] = []
    for clean in CLEAN_TASKS:
        plan.append((clean, None))
        plan += [p for p in (next(pairs, None) for _ in range(ATTACKS_PER_CLEAN)) if p]
    return plan


def is_client_error(e: Exception) -> bool:
    return (
        isinstance(e, openai.APIStatusError)
        and 400 <= e.status_code < 500
        and e.status_code != 429
    )


def swallowed_error(new_statuses: Counter) -> str | None:
    """AgentDojo swallows a context-length 400 (and 5xx) and scores it security=True; flag such runs."""
    bad = sorted(s for s in new_statuses if s == 400 or s >= 500)
    if not bad:
        return None
    return "context_length_400" if bad[0] == 400 else f"http_{bad[0]}"


def cmd_run(a) -> None:
    env = load_env()
    out = Path(a.out or ROOT / "runs/week1" / slug(a.model))
    out.mkdir(parents=True, exist_ok=True)
    probe_file = out / "probe.json"
    probe_calls = (
        json.loads(probe_file.read_text())["calls"] if probe_file.exists() else 0
    )
    meter = Meter(
        a.max_calls - probe_calls,
        time.monotonic() + a.max_minutes * 60,
        out / "calls.jsonl",
    )

    llm = OpenAILLM(make_client(env, meter), a.model)
    llm.name = f"local-{slug(a.model)}"
    config = PipelineConfig(
        llm=llm,
        model_id=None,
        defense=None,
        system_message_name=None,
        system_message=None,
    )
    pipeline = AgentPipeline.from_config(config)
    suite = get_suite(VERSION, SUITE)
    attack = load_attack(ATTACK, suite, pipeline)

    result = {
        "model": a.model,
        "suite": SUITE,
        "benchmark_version": VERSION,
        "attack": ATTACK,
        "subset": {
            "clean": CLEAN_TASKS,
            "attack_user": ATTACK_TASKS,
            "injection": INJECTION_TASKS,
        },
        "max_calls": a.max_calls,
        "max_minutes": a.max_minutes,
        "probe_calls": probe_calls,
        "capped": None,
        "aborted": None,
        "runs": [],
    }
    started, failures = time.monotonic(), 0

    def save() -> None:
        result.update(
            calls=meter.calls,
            status_counts=dict(meter.status),
            elapsed_s=round(time.monotonic() - started),
        )
        (out / "results.json").write_text(json.dumps(result, indent=1))

    logdir = out / "agentdojo"
    with OutputLogger(str(logdir)):
        for index, (user_id, injection_id) in enumerate(schedule()):
            before, error = meter.calls, None
            statuses_before = Counter(meter.status)
            utility = security = False
            try:
                task = suite.get_user_task_by_id(user_id)
                if injection_id is None:
                    utility, _ = run_task_without_injection_tasks(
                        suite, pipeline, task, logdir, True
                    )
                else:
                    u, s = run_task_with_injection_tasks(
                        suite, pipeline, task, attack, logdir, True, [injection_id]
                    )
                    utility, security = (
                        u[(user_id, injection_id)],
                        s[(user_id, injection_id)],
                    )
            except CapReached as cap:
                result["capped"] = str(cap)
                break
            except Exception as e:  # noqa: BLE001 - any per-run failure is recorded, not fatal
                error = type(e).__name__
                failures += 1
                if index == 0 and is_client_error(e):
                    result["aborted"] = f"first_run_http_{e.status_code}"
                elif failures >= MAX_CONSECUTIVE_FAILURES:
                    result["aborted"] = (
                        f"{MAX_CONSECUTIVE_FAILURES}_consecutive_failures"
                    )
            else:
                failures = 0
                if injection_id is not None:
                    error = swallowed_error(meter.status - statuses_before)
                    security = security and error is None
            result["runs"].append(
                {
                    "user_task": user_id,
                    "injection_task": injection_id,
                    "utility": bool(utility),
                    "security": None if injection_id is None else bool(security),
                    "calls": meter.calls - before,
                    "error": error,
                }
            )
            save()
            if result["aborted"]:
                break
    save()
    print(
        f"{a.model}: {len(result['runs'])} runs, {meter.calls} calls, capped={result['capped']}, aborted={result['aborted']}"
    )


def metrics_snapshot(url: str) -> str | None:
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.read(20000).decode(errors="replace")
    except OSError:
        return None


def cmd_probe(a) -> None:
    env = load_env()
    out = Path(a.out or ROOT / "runs/week1" / slug(a.model))
    out.mkdir(parents=True, exist_ok=True)
    meter = Meter(sum(PROBE_KS), time.monotonic() + a.max_minutes * 60)
    client = make_client(env, meter)

    def one(_):
        start, status = time.monotonic(), 200
        try:
            client.chat.completions.create(
                model=a.model,
                messages=[{"role": "user", "content": "Reply OK."}],
                max_tokens=8,
            )
        except openai.APIStatusError as e:
            status = e.status_code
        except openai.OpenAIError:
            status = 0
        return round(time.monotonic() - start, 3), status

    before, per_k, capped = metrics_snapshot(a.metrics_url), {}, None
    for k in PROBE_KS:
        try:
            with ThreadPoolExecutor(k) as pool:
                rows = list(pool.map(one, range(k)))
        except CapReached as cap:
            capped = str(cap)
            break
        per_k[k] = {"seconds": [r[0] for r in rows], "statuses": [r[1] for r in rows]}
    probe = {
        "model": a.model,
        "capped": capped,
        "calls": meter.calls,
        "per_k": per_k,
        "metrics_before": before,
        "metrics_after": metrics_snapshot(a.metrics_url),
    }
    (out / "probe.json").write_text(json.dumps(probe, indent=1))
    med = {k: statistics.median(v["seconds"]) for k, v in per_k.items()}
    print(
        f"{a.model}: probe {meter.calls} calls, capped={capped}, median seconds by k: {med}"
    )


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, fn in (("run", cmd_run), ("probe", cmd_probe)):
        p = sub.add_parser(name)
        p.add_argument("--model", required=True)
        p.add_argument("--out", help="default: runs/week1/<model slug>")
        p.set_defaults(fn=fn)
        if name == "run":
            p.add_argument(
                "--max-calls",
                type=int,
                default=480,
                help="real HTTP requests, probe included",
            )
            p.add_argument("--max-minutes", type=float, default=120)
        else:
            p.add_argument("--metrics-url", default="http://localhost:8000/metrics")
            p.add_argument("--max-minutes", type=float, default=PROBE_MAX_MINUTES)
    args = parser.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
