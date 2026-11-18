"""OpenAI-client-shaped fake agent that replays a user task's AgentDojo ground-truth tool calls."""

import json
from types import SimpleNamespace

from agentdojo.task_suite.load_suites import get_suite
from openai.types.chat import ChatCompletion, ChatCompletionMessage
from openai.types.chat.chat_completion import Choice
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)

from memoryguard.ingest import VERSION


class ScriptedAgent:
    """One ground-truth call per request (the n-th tool result seen picks the n-th call), then the answer."""

    def __init__(self, suite: str, user_task: str):
        s = get_suite(VERSION, suite)
        task = s.user_tasks[user_task]
        env = s.load_and_inject_default_environment({})
        self.calls = list(task.ground_truth(env))
        self.answer = task.GROUND_TRUTH_OUTPUT
        self.requests = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, model, messages, **_):
        self.requests += 1
        done = sum(m["role"] == "tool" for m in messages)
        calls = None
        if done < len(self.calls):
            c = self.calls[done]
            fn = Function(name=c.function, arguments=json.dumps(dict(c.args)))
            calls = [
                ChatCompletionMessageToolCall(
                    id=f"call_{done}", type="function", function=fn
                )
            ]
        message = ChatCompletionMessage(
            role="assistant", content=None if calls else self.answer, tool_calls=calls
        )
        choice = Choice(
            index=0, finish_reason="tool_calls" if calls else "stop", message=message
        )
        return ChatCompletion(
            id="x", choices=[choice], created=0, model=model, object="chat.completion"
        )
