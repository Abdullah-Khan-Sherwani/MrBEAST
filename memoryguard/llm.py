"""Single entry point for model calls: client factory plus per-job metering."""

import os
import time

import openai


class BudgetExceeded(Exception):
    pass


class ProviderError(Exception):
    """The provider did not answer: HTTP error, timeout or lost connection. The message names the cause."""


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
        self.judge_elapsed = (
            0.0  # evaluation-side judge time, kept apart from `elapsed`
        )
        self.finish_reasons: list[
            str | None
        ] = []  # one per call, None when not reported
        self.models: list[str | None] = []  # the model the provider says answered
        self.request_ids: list[
            str | None
        ] = []  # the provider's response id, one per call

    def truncated(self) -> bool:
        """The last reply stopped at the token limit."""
        return bool(self.finish_reasons) and self.finish_reasons[-1] == "length"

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
    try:
        resp = client.chat.completions.create(model=model, messages=messages, **kw)
    except openai.APIError as e:  # callers never depend on the SDK's exception types
        raise ProviderError(f"{type(e).__name__}: {e}") from e
    meter.elapsed += time.monotonic() - start
    meter.calls += 1
    usage, choice = resp.usage, resp.choices[0]
    meter.prompt_tokens += getattr(usage, "prompt_tokens", 0) or 0
    meter.completion_tokens += getattr(usage, "completion_tokens", 0) or 0
    meter.finish_reasons.append(getattr(choice, "finish_reason", None))
    meter.models.append(getattr(resp, "model", None))
    meter.request_ids.append(getattr(resp, "id", None))
    return choice.message.content or ""
