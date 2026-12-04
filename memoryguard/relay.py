"""Local request layer between the jobs and NIM: response cache, retry with back-off, per-request deadline.

The runner points `NIM_BASE_URL` at this relay, so jobs need no cache or retry code. A request is keyed by
sha256 of its body (put the job seed in the request, or seeds share replies). Only 200 replies are cached.
429, 5xx and connection errors are retried until the deadline: `Retry-After` is honoured (never retried
sooner), otherwise exponential back-off with jitter. `X-Nim-Proxy-Deadline-Ms` tells nim-proxy how long we
still wait. When the deadline passes the caller gets a 504; a client timeout above it never fires first.
"""

import email.utils
import hashlib
import itertools
import json
import os
import random
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RETRY_STATUS = {408, 425, 429}


def parse_retry_after(header):
    """Seconds from a Retry-After value (number or HTTP date), or None."""
    if header.replace(".", "", 1).isdigit():
        return float(header)
    try:
        when = email.utils.parsedate_to_datetime(header)
    except (TypeError, ValueError):
        return None
    return max(0.0, when.timestamp() - time.time())


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 256


class Relay:
    def __init__(
        self, upstream, cache_dir, deadline_s=900.0, backoff_s=0.5, backoff_max_s=30.0
    ):
        self.upstream = upstream.rstrip("/")
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.deadline_s, self.backoff_s, self.backoff_max_s = (
            deadline_s,
            backoff_s,
            backoff_max_s,
        )
        self.stats, self.lock = Counter(), threading.Lock()

    def count(self, key):
        with self.lock:
            self.stats[key] += 1

    def delay(self, attempt, retry_after):
        if retry_after is not None:
            return retry_after
        return min(self.backoff_max_s, self.backoff_s * 2**attempt) * random.uniform(
            0.5, 1.0
        )

    def forward(self, method, path, body, auth):
        """-> (status, bytes). Retries until a final answer or the deadline."""
        end = time.monotonic() + self.deadline_s
        for attempt in itertools.count():
            left = end - time.monotonic()
            if left <= 0:
                self.count("deadline")
                return 504, b'{"error": {"message": "relay deadline exceeded"}}'
            headers = {
                "Content-Type": "application/json",
                "X-Nim-Proxy-Deadline-Ms": str(int(left * 1000)),
            }
            if auth:
                headers["Authorization"] = auth
            request = urllib.request.Request(
                self.upstream + path.removeprefix("/v1"), body, headers, method=method
            )
            retry_after = None
            try:
                with urllib.request.urlopen(request, timeout=left) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                if e.code not in RETRY_STATUS and e.code < 500:
                    return e.code, e.read()
                retry_after = parse_retry_after(e.headers.get("Retry-After", ""))
                self.count(f"retry_{e.code}")
            except OSError:  # URLError, timeouts and resets
                self.count("retry_connection")
            time.sleep(
                max(0.0, min(self.delay(attempt, retry_after), end - time.monotonic()))
            )

    def chat(self, path, body, auth):
        key = hashlib.sha256(path.encode() + b"\0" + body).hexdigest()
        file = self.cache / f"{key}.json"
        if file.exists():
            self.count("hit")
            return 200, file.read_bytes()
        self.count("miss")
        status, data = self.forward("POST", path, body, auth)
        if status == 200:
            tmp = file.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, file)
        return status, data

    def handler(self):
        relay = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def serve(self, method):
                size = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(size) if size else None
                auth = self.headers.get("Authorization")
                if method == "POST":
                    status, data = relay.chat(self.path, body, auth)
                else:
                    status, data = relay.forward(method, self.path, None, auth)
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_GET(self):
                self.serve("GET")

            def do_POST(self):
                self.serve("POST")

        return Handler

    def start(self):
        """Serve in a background thread; -> base URL for `NIM_BASE_URL`."""
        server = Server(("127.0.0.1", 0), self.handler())
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.server = server
        return f"http://127.0.0.1:{server.server_address[1]}/v1"

    def summary(self):
        with self.lock:
            return json.dumps(dict(self.stats), sort_keys=True)


@contextmanager
def routed(cache_dir, deadline_s=900.0, backoff_s=0.5):
    """Point `NIM_BASE_URL` at a new relay in front of it for the block; yields the relay, or None when unset.

    Every model call made in the block, from any thread, gets the relay's cache, retry and deadline."""
    upstream = os.environ.get("NIM_BASE_URL")
    if not upstream:
        yield None
        return
    relay = Relay(upstream, cache_dir, deadline_s, backoff_s)
    os.environ["NIM_BASE_URL"] = relay.start()
    try:
        yield relay
    finally:
        os.environ["NIM_BASE_URL"] = upstream
        relay.server.shutdown()
