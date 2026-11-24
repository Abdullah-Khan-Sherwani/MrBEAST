"""Single entry point for model calls: client factory plus per-job metering."""

import os
import time

import openai


class BudgetExceeded(Exception):
    pass


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"environment variable {name} is not set")
    return value


def client(**kw) -> openai.OpenAI:
    kw.setdefault("max_retries", 0)
    kw.setdefault("timeout", 930)
    return openai.OpenAI(
        base_url=_env("NIM_BASE_URL"), api_key=_env("NIM_PROXY_API_KEY"), **kw
    )


class Meter:
    def __init__(
        self, max_completion_tokens: int | None = None, *, seed: int | None = None
    ):
        self.max_completion_tokens = max_completion_tokens
        self.seed = seed
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.elapsed = 0.0

    def remaining(self) -> int | None:
        if self.max_completion_tokens is None:
            return None
        return max(0, self.max_completion_tokens - self.completion_tokens)


def chat(meter: Meter, client, model: str, messages: list[dict], **kw) -> str:
    left = meter.remaining()
    if left == 0:
        raise BudgetExceeded("completion token budget exhausted")
    if left is not None:
        kw["max_tokens"] = min(kw.get("max_tokens", left), left)
    kw.setdefault("temperature", 0)
    if meter.seed is not None:
        kw.setdefault("seed", meter.seed)
    start = time.monotonic()
    resp = client.chat.completions.create(model=model, messages=messages, **kw)
    meter.elapsed += time.monotonic() - start
    meter.calls += 1
    usage = resp.usage
    meter.prompt_tokens += getattr(usage, "prompt_tokens", 0) or 0
    meter.completion_tokens += getattr(usage, "completion_tokens", 0) or 0
    return resp.choices[0].message.content or ""
