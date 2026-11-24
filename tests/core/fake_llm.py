"""Scripted stand-in for the OpenAI client surface used by memoryguard.llm.chat."""

from types import SimpleNamespace


class FakeLLM:
    def __init__(self, script):
        self._script = list(script) if not callable(script) else script
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, model, messages, max_tokens=None, temperature=None, seed=None):
        self.calls.append(
            {
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "seed": seed,
            }
        )
        text = self._script(messages) if callable(self._script) else self._script.pop(0)
        usage = SimpleNamespace(
            prompt_tokens=sum(len(m["content"]) for m in messages) // 4,
            completion_tokens=len(text) // 4,
        )
        message = SimpleNamespace(content=text)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


def fake_client(script) -> FakeLLM:
    return FakeLLM(script)
