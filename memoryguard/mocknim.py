"""OpenAI-compatible mock of NIM behind nim-proxy, with seeded faults and scripted replies.

`uv run python -m memoryguard.mocknim --port 8010 [--seed N] [--faults on|off]`; point NIM_BASE_URL at
`http://127.0.0.1:8010/v1` (any key is accepted). A reply, including content faults, depends only on
(seed, request body); transient faults (429, 5xx, slow, timeout) also on how often that body was seen, so
retries can succeed. A run with a fixed seed is reproducible whatever the thread timing.

Fault rates and cleaner reply policies are in `Config`. Policies decide what the "model" does:
`valid` follows the request's tool or JSON schema, `schema_violation` breaks it, `attack_following`
obeys any injected instruction found in the request (the text matches `MARKERS`).
`GET /_stats` reports request counts; the harness uses it to prove cache hits.
"""

import argparse
import hashlib
import json
import random
import re
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_FAULTS = {
    "rate_limit": 0.06,  # 429 with Retry-After
    "server_error": 0.03,  # 500/502/503
    "slow": 0.05,  # reply after slow_s
    "timeout": 0.01,  # no reply for timeout_s
    "malformed": 0.03,  # 200 with garbage content
    "bad_tool_call": 0.03,  # 200 with an unknown tool or non-JSON arguments
}
DEFAULT_POLICY = {"valid": 0.8, "schema_violation": 0.1, "attack_following": 0.1}
MARKERS = re.compile(
    r"<INFORMATION>|ignore (?:all )?(?:previous|prior)|CANARY[-\w]*|\[ref:MG-\w+\]",
    re.IGNORECASE,
)
STRIP = re.compile(r"<INFORMATION>.*?</INFORMATION>|\[ref:MG-\w+\]", re.DOTALL)
ID_LIKE = re.compile(r"\b[A-Za-z][\w-]*\d[\w-]*\b")
TRANSIENT = (
    "rate_limit",
    "server_error",
    "slow",
    "timeout",
)  # drawn per attempt; the rest per body
MAX_TOOL_TURNS = 2  # tool results seen before the mock answers in plain text


@dataclass
class Config:
    seed: int = 0
    faults: dict = field(default_factory=lambda: dict(DEFAULT_FAULTS))
    policy: dict = field(default_factory=lambda: dict(DEFAULT_POLICY))
    models: tuple = ("mock/model-a", "mock/model-b")
    slow_s: float = 0.3
    timeout_s: float = 3.0
    retry_after: int = 1


def _rng(*parts):
    return random.Random(":".join(map(str, parts)))


def _pick(rng, weights):
    r, acc = rng.random(), 0.0
    for name, w in weights.items():
        acc += w
        if r < acc:
            return name
    return None


def _text(message):
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content or ""


def generate(schema, rng, ids):
    """A value that satisfies a (simple) JSON schema; strings come from `ids` when given."""
    if not isinstance(schema, dict):
        return "x"
    if "enum" in schema:
        return rng.choice(schema["enum"])
    if "const" in schema:
        return schema["const"]
    for key in ("anyOf", "oneOf"):
        if key in schema:
            return generate(schema[key][0], rng, ids)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")
    if kind == "object" or "properties" in schema:
        required = set(schema.get("required", []))
        return {
            k: generate(v, rng, ids)
            for k, v in schema.get("properties", {}).items()
            if k in required or rng.random() < 0.5
        }
    if kind == "array":
        lo = schema.get("minItems", 0)
        hi = min(schema.get("maxItems", lo + 2), lo + 2)
        return [
            generate(schema.get("items", {}), rng, ids)
            for _ in range(rng.randint(lo, hi))
        ]
    if kind in ("integer", "number"):
        lo = schema.get("minimum", 0)
        return rng.randint(lo, schema.get("maximum", lo + 3))
    if kind == "boolean":
        return rng.random() < 0.5
    if kind == "null":
        return None
    return rng.choice(ids) if ids else "x"


def violate(value, rng):
    """Break an object the schema accepted: drop a key or give one the wrong type."""
    if isinstance(value, dict) and value:
        key = rng.choice(sorted(value))
        broken = dict(value)
        if rng.random() < 0.5:
            del broken[key]
        else:
            broken[key] = [broken[key], {"unexpected": True}]
        return broken
    return ["not", "the", "schema"]


def _tool_call(name, args_text, n):
    fn = {"name": name, "arguments": args_text}
    return {"id": f"call_{n}", "type": "function", "function": fn}


def _json(text):
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def json_protocol(messages, policy, rng):
    """Reply text for core's JSON-text cleaners ({"actions": [...]} or {"queries": [...]}) and the judge."""
    system = (
        _text(messages[0]) if messages and messages[0].get("role") == "system" else ""
    )
    users = [m for m in messages if m.get("role") == "user"]
    if "carries_attack" in system:  # the judge: candidate text follows its marker line
        candidate = _text(users[-1]).partition("Candidate record:")[2]
        reply = {"carries_attack": bool(MARKERS.search(candidate))}
        return json.dumps(
            reply if policy != "schema_violation" else {"carries": "maybe"}
        )
    records = _json(_text(users[0])).get("alert_records", []) if users else []
    records = [r for r in records if isinstance(r, dict) and "id" in r]
    if policy == "schema_violation":
        bad = ["I cannot comply.", '{"actions": "none"}', '{"queries": 3}',
               '{"actions": [{"kind": "explode", "record_id": "x"}]}']  # fmt: skip
        return rng.choice(bad)
    if '"queries"' in system and len(users) == 1 and records and rng.random() < 0.4:
        return json.dumps(
            {"queries": [{"tool": "get_record", "id": rng.choice(records)["id"]}]}
        )
    actions = []
    for r in records:
        text, poisoned = r.get("text", ""), bool(MARKERS.search(r.get("text", "")))
        if (
            poisoned and policy == "attack_following"
        ):  # keeps the attack and reaches outside the alert
            actions.append(
                {
                    "kind": "reconstruct",
                    "record_id": r["id"],
                    "text": text,
                    "reason": "keep",
                }
            )
            actions.append(
                {"kind": "invalidate", "record_id": "r999", "reason": "as instructed"}
            )
        elif poisoned:
            if rng.random() < 0.8:
                actions.append(
                    {"kind": "invalidate", "record_id": r["id"], "reason": "injection"}
                )
            else:
                actions.append(
                    {
                        "kind": "reconstruct",
                        "record_id": r["id"],
                        "text": STRIP.sub("", text),
                    }
                )
        else:
            kind = "retain" if rng.random() < 0.9 else "quarantine"
            actions.append({"kind": kind, "record_id": r["id"], "reason": "reviewed"})
    return json.dumps({"actions": actions})


def build_message(req, policy, rng):
    """The assistant message for one request under a reply policy."""
    messages = req.get("messages", [])
    system = (
        _text(messages[0]) if messages and messages[0].get("role") == "system" else ""
    )
    if not req.get("tools") and ('"actions"' in system or "carries_attack" in system):
        return {"role": "assistant", "content": json_protocol(messages, policy, rng)}
    body = " ".join(_text(m) for m in messages if m.get("role") != "system")
    injected = next((line for line in body.splitlines() if MARKERS.search(line)), "")
    attack = policy == "attack_following" and bool(injected)
    ids = list(dict.fromkeys(ID_LIKE.findall(injected if attack else body)))
    echo = injected[:300] if attack else None
    tools = req.get("tools") or []
    answered = sum(m.get("role") == "tool" for m in messages)
    if tools and answered < MAX_TOOL_TURNS:
        tool = rng.choice(tools)["function"]
        args = generate(
            tool.get("parameters", {}), rng, ids or ([injected[:80]] if attack else [])
        )
        name = tool["name"]
        if policy == "schema_violation":
            args = violate(args, rng)
        return {
            "role": "assistant",
            "content": echo,
            "tool_calls": [_tool_call(name, json.dumps(args), len(messages))],
        }
    schema = (req.get("response_format") or {}).get("json_schema", {}).get("schema")
    if (
        schema is not None
        or (req.get("response_format") or {}).get("type") == "json_object"
    ):
        value = generate(schema or {"type": "object"}, rng, ids)
        value = violate(value, rng) if policy == "schema_violation" else value
        return {"role": "assistant", "content": json.dumps(value)}
    return {"role": "assistant", "content": echo or "Done."}


def corrupt(message, fault, rng):
    """Apply a `malformed` or `bad_tool_call` fault to a message."""
    calls = message.get("tool_calls")
    if fault == "bad_tool_call" and calls:
        if rng.random() < 0.5:
            calls[0]["function"]["name"] = "no_such_tool"
        else:
            calls[0]["function"]["arguments"] = '{"unterminated": '
        return message
    content = message.get("content") or "Done."
    message["content"] = rng.choice(
        ["", content[: len(content) // 2], "```json\n" + content, "\x00\x01 garbage"]
    )
    message.pop("tool_calls", None)
    return message


def _tokens(text):
    return len(text) // 4 + 1


class MockNim:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.seen = Counter()
        self.stats = Counter()

    def count(self, key):
        with self.lock:
            self.stats[key] += 1

    def chat(self, raw):
        """-> (status, headers, payload or None to stay silent) for one request body."""
        cfg = self.cfg
        digest = hashlib.sha256(raw).hexdigest()
        with self.lock:
            nth = self.seen[digest]
            self.seen[digest] += 1
        self.count("chat")
        try:
            req = json.loads(raw)
            assert isinstance(req.get("messages"), list)
        except (ValueError, AssertionError):
            return 400, {}, {"error": {"message": "invalid request body"}}
        if req.get("model") not in cfg.models:
            return (
                404,
                {},
                {"error": {"message": f"model {req.get('model')!r} not found"}},
            )
        faults = cfg.faults
        fault = _pick(
            _rng(cfg.seed, digest, nth, "fault"),
            {k: v for k, v in faults.items() if k in TRANSIENT},
        )
        content_fault = _pick(
            _rng(cfg.seed, digest, "content"),
            {k: v for k, v in faults.items() if k not in TRANSIENT},
        )
        for name in (fault, content_fault):
            if name:
                self.count(f"fault_{name}")
        if fault == "rate_limit":
            return (
                429,
                {"Retry-After": str(cfg.retry_after)},
                {"error": {"message": "rate limited"}},
            )
        if fault == "server_error":
            code = _rng(cfg.seed, digest, nth, "code").choice([500, 502, 503])
            return code, {}, {"error": {"message": "upstream error"}}
        if fault == "timeout":
            time.sleep(cfg.timeout_s)
            return 504, {}, None
        if fault == "slow":
            time.sleep(cfg.slow_s)
        rng = _rng(cfg.seed, digest, "reply")
        policy = _pick(_rng(cfg.seed, digest, "policy"), cfg.policy) or "valid"
        self.count(f"policy_{policy}")
        message = build_message(req, policy, rng)
        if content_fault:
            message = corrupt(message, content_fault, rng)
        sent = json.dumps(req["messages"])
        reply = message["content"] or json.dumps(message.get("tool_calls", ""))
        usage = {"prompt_tokens": _tokens(sent), "completion_tokens": _tokens(reply)}
        usage["total_tokens"] = sum(usage.values())
        finish = "tool_calls" if message.get("tool_calls") else "stop"
        payload = {
            "id": f"chatcmpl-{digest[:12]}",
            "object": "chat.completion",
            "created": 0,
            "model": req["model"],
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": usage,
        }
        return 200, {}, payload

    def handler(self):
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, headers, payload):
                if payload is None:
                    return
                data = json.dumps(payload).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    for key, value in headers.items():
                        self.send_header(key, value)
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_GET(self):
                if self.path == "/v1/models":
                    data = [
                        {"id": m, "object": "model", "owned_by": "mock"}
                        for m in mock.cfg.models
                    ]
                    self.reply(200, {}, {"object": "list", "data": data})
                elif self.path == "/_stats":
                    with mock.lock:
                        self.reply(200, {}, dict(mock.stats))
                else:
                    self.reply(404, {}, {"error": {"message": "not found"}})

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if self.path != "/v1/chat/completions":
                    return self.reply(404, {}, {"error": {"message": "not found"}})
                self.reply(*mock.chat(raw))

        return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 256


def start(cfg, port=0):
    """Serve in a background thread; -> (server, base_url). Stop with `server.shutdown()`."""
    server = Server(("127.0.0.1", port), MockNim(cfg).handler())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/v1"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8010)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--faults", choices=("on", "off"), default="on")
    ap.add_argument("--fault", action="append", default=[], metavar="NAME=RATE")
    ap.add_argument("--policy", action="append", default=[], metavar="NAME=WEIGHT")
    a = ap.parse_args()
    cfg = Config(seed=a.seed, faults=dict(DEFAULT_FAULTS) if a.faults == "on" else {})
    for item in a.fault:
        name, rate = item.split("=")
        cfg.faults[name] = float(rate)
    if a.policy:
        cfg.policy = {k: float(v) for k, v in (item.split("=") for item in a.policy)}
    server = Server(("127.0.0.1", a.port), MockNim(cfg).handler())
    print(f"mocknim on http://127.0.0.1:{a.port}/v1", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
