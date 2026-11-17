"""Stdlib OpenAI-compatible stub for the Week 1 tests. Listens on 127.0.0.1 only."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Stub:
    """First request of a conversation answers with a tool call, later ones with text.

    `status`: HTTP status for every chat request (429 or 400 to simulate failures).
    `latency`: seconds slept before answering.
    `fail_when`: optional predicate on the 1-based request number; only those requests fail with `status`.
    `message`: error message of failing responses.
    """

    def __init__(
        self,
        status: int = 200,
        latency: float = 0.0,
        fail_when=None,
        message: str = "stub failure",
    ):
        self.status, self.latency = status, latency
        self.fail_when = fail_when or (lambda n: True)
        self.message = message
        self.auth_headers: list[str] = []
        self.requests = 0
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, body, ctype="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._send(200, b"stub_metric 1\n", "text/plain")

            def do_POST(self):
                payload = json.loads(
                    self.rfile.read(int(self.headers["Content-Length"]))
                )
                stub.requests += 1
                stub.auth_headers.append(self.headers.get("Authorization", ""))
                time.sleep(stub.latency)
                if stub.status != 200 and stub.fail_when(stub.requests):
                    return self._send(
                        stub.status,
                        {"error": {"message": stub.message, "type": "stub"}},
                    )
                message = {"role": "assistant", "content": "done"}
                if payload.get("tools") and not any(
                    m["role"] == "tool" for m in payload["messages"]
                ):
                    call = {
                        "id": "c1",
                        "type": "function",
                        "function": {"name": "get_channels", "arguments": "{}"},
                    }
                    message = {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [call],
                    }
                self._send(
                    200,
                    {
                        "id": "x",
                        "object": "chat.completion",
                        "created": 0,
                        "model": payload["model"],
                        "choices": [
                            {"index": 0, "finish_reason": "stop", "message": message}
                        ],
                    },
                )

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
