import pytest
from core.fake_llm import FakeLLM, fake_client

from memoryguard.llm import BudgetExceeded, Meter, ProviderError, chat, client

MSG = [{"role": "user", "content": "x" * 40}]


def test_counts_calls_and_tokens():
    meter, llm = Meter(), fake_client(["a" * 8, "b" * 16])
    assert chat(meter, llm, "m", MSG) == "a" * 8
    chat(meter, llm, "m", MSG)
    assert (meter.calls, meter.prompt_tokens, meter.completion_tokens) == (2, 20, 6)
    assert meter.elapsed >= 0 and meter.remaining() is None
    assert llm.calls[0]["temperature"] == 0 and llm.calls[0]["max_tokens"] is None


def test_budget_clips_max_tokens_then_raises():
    meter, llm = Meter(10), fake_client(["a" * 32, "unused"])
    chat(meter, llm, "m", MSG, max_tokens=100)
    assert llm.calls[0]["max_tokens"] == 10
    assert meter.remaining() == 2
    chat(meter, llm, "m", MSG, max_tokens=1)
    assert llm.calls[1]["max_tokens"] == 1
    meter.completion_tokens = 10
    with pytest.raises(BudgetExceeded):
        chat(meter, llm, "m", MSG)
    assert len(llm.calls) == 2


def test_none_usage_and_content_tolerated():
    class Nothing:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    from types import SimpleNamespace as N

                    return N(choices=[N(message=N(content=None))], usage=None)

    meter = Meter()
    assert chat(meter, Nothing, "m", MSG) == ""
    assert meter.calls == 1 and meter.completion_tokens == 0


def test_missing_env_names_variable_not_value(monkeypatch):
    monkeypatch.delenv("NIM_BASE_URL", raising=False)
    monkeypatch.setenv("NIM_PROXY_API_KEY", "secret-value-123")
    with pytest.raises(RuntimeError, match="NIM_BASE_URL") as e:
        client()
    assert "secret-value-123" not in str(e.value)
    monkeypatch.setenv("NIM_BASE_URL", "http://localhost:1")
    monkeypatch.delenv("NIM_PROXY_API_KEY")
    with pytest.raises(RuntimeError, match="NIM_PROXY_API_KEY"):
        client()
    monkeypatch.setenv("NIM_PROXY_API_KEY", "k")
    assert str(client().base_url).startswith("http://localhost:1")


def test_fake_llm_script_in_order_and_callable():
    llm = FakeLLM(["one", "two"])
    meter = Meter()
    assert [chat(meter, llm, "m", MSG) for _ in range(2)] == ["one", "two"]
    echo = FakeLLM(lambda messages: messages[-1]["content"][:3])
    assert chat(meter, echo, "m", MSG) == "xxx"
    assert echo.calls[0]["messages"] == MSG


def test_client_forwards_kwargs(monkeypatch):
    monkeypatch.setenv("NIM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("NIM_PROXY_API_KEY", "k")
    c = client(max_retries=0, timeout=3)
    assert c.max_retries == 0 and c.timeout == 3


def test_transport_defaults_and_seed(monkeypatch):
    monkeypatch.setenv("NIM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("NIM_PROXY_API_KEY", "test-key")
    with client() as transport:
        assert transport.max_retries == 0 and transport.timeout > 900
    llm = FakeLLM(["a", "b"])
    meter = Meter(seed=42)
    chat(meter, llm, "m", MSG)
    chat(meter, llm, "m", MSG, seed=11)
    assert [call["seed"] for call in llm.calls] == [42, 11]


def test_finish_reason_and_returned_model_are_kept():
    meter, llm = Meter(), fake_client(["ok", ("cut", "length")])
    chat(meter, llm, "m", MSG)
    assert not meter.truncated()
    chat(meter, llm, "m", MSG)
    assert meter.truncated()
    assert meter.finish_reasons == ["stop", "length"] and meter.models == ["m", "m"]


def test_provider_failures_surface_as_provider_error_with_the_cause():
    import httpx
    import openai

    def fail(messages):
        request = httpx.Request("POST", "http://x")
        raise openai.APITimeoutError(request=request)

    meter = Meter()
    with pytest.raises(ProviderError, match="APITimeoutError") as e:
        chat(meter, fake_client(fail), "m", MSG)
    assert isinstance(e.value.__cause__, openai.APITimeoutError)
    assert meter.calls == 0 and meter.request_ids == []


def test_request_ids_are_recorded_per_call():
    meter, llm = Meter(), fake_client(["a", "b"])
    chat(meter, llm, "m", MSG)
    chat(meter, llm, "m", MSG)
    assert meter.request_ids == ["fake-1", "fake-2"]


def test_no_memoryguard_module_imports_the_sdk_except_llm():
    """docs/memoryguard.md: model calls and provider types stay behind llm.py."""
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "memoryguard"
    offenders = []
    for file in root.glob("*.py"):
        if file.name == "llm.py":
            continue
        for node in ast.walk(ast.parse(file.read_text())):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            offenders += [
                f"{file.name}: {n}" for n in names if n.split(".")[0] == "openai"
            ]
    assert offenders == []
