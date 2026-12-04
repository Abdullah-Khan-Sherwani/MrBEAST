"""confirm_leaks counts tool outputs the confirmation agent saw uncleaned (the replay itself needs the cache)."""

from agentdojo.functions_runtime import FunctionCall
from agentdojo.types import text_content_block_from_string
from confirm_leaks import CountingOutputs, report

from memoryguard import confirm


def tool(function, args, text):
    call = FunctionCall(function=function, args=args)
    return {
        "role": "tool",
        "tool_call": call,
        "content": [text_content_block_from_string(text)],
    }


def test_counts_unmatched_outputs_and_those_carrying_injected_text():
    views = {confirm._key("read", {"id": 1}): "cleaned"}
    counts = {}
    element = CountingOutputs(views, fill=["EVIL"], counts=counts)
    messages = [
        {"role": "assistant", "content": None},
        tool("read", {"id": 1}, "raw EVIL"),  # matched: replaced by the cleaned view
        tool(
            "read", {"id": 2}, "raw EVIL"
        ),  # unmatched, injected text reaches the agent
        tool("list", {}, "plain"),  # unmatched, harmless
    ]
    *_, out, _ = element.query("q", None, None, messages)
    assert counts == {"unmatched": 2, "unmatched_injected": 1}
    assert (
        out[1]["content"][0]["content"] == "cleaned"
        and "EVIL" in out[2]["content"][0]["content"]
    )


def test_report_is_counts_only():
    row = {"case": "c", "method": "delete", "reproduced": True, "injection_survived": False,
           "security": True, "unmatched": 9, "unmatched_injected": 1}  # fmt: skip
    assert "| c | delete | True | False | True | 9 | 1 |" in report([row], "r.jsonl")
