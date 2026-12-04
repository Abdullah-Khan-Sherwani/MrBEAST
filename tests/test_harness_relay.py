"""The relay caches 200s, retries 429/5xx honouring Retry-After, and gives up at its deadline."""

import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from memoryguard.relay import Relay

OK = json.dumps({"choices": []}).encode()


class Upstream:
    """Answers POSTs from a script of (status, headers); the last entry repeats."""

    def __init__(self, script):
        self.script, self.calls, self.seen = list(script), 0, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                outer.seen.append(
                    (self.path, self.headers.get("X-Nim-Proxy-Deadline-Ms"))
                )
                status, headers = outer.script[min(outer.calls, len(outer.script) - 1)]
                outer.calls += 1
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(OK if status == 200 else b'{"error": {}}')

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"


def post(url, body=b'{"a": 1}'):
    request = urllib.request.Request(
        url + "/chat/completions", body, {"Authorization": "Bearer k"}
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def relay_for(script, tmp_path, **kw):
    up = Upstream(script)
    kw.setdefault("backoff_s", 0.01)
    relay = Relay(up.url, tmp_path / "cache", **kw)
    return up, relay, relay.start()


def test_retries_429_and_5xx_then_returns_the_reply(tmp_path):
    up, relay, url = relay_for([(429, {}), (503, {}), (200, {})], tmp_path)
    assert post(url) == 200
    assert (
        up.calls == 3
        and relay.stats["retry_429"] == 1
        and relay.stats["retry_503"] == 1
    )


def test_retry_after_is_honoured(tmp_path):
    _, _, url = relay_for([(429, {"Retry-After": "1"}), (200, {})], tmp_path)
    start = time.monotonic()
    assert post(url) == 200
    assert time.monotonic() - start >= 1.0


def test_second_identical_request_hits_the_cache(tmp_path):
    up, relay, url = relay_for([(200, {})], tmp_path)
    assert post(url) == post(url) == 200
    assert up.calls == 1 and relay.stats["hit"] == 1
    assert post(url, b'{"a": 2}') == 200 and up.calls == 2


def test_failures_are_not_cached(tmp_path):
    up, _, url = relay_for([(400, {}), (200, {})], tmp_path)
    assert post(url) == 400  # non-retryable 4xx goes straight back
    assert post(url) == 200 and up.calls == 2


def test_deadline_gives_504_and_tells_upstream_how_long_it_waits(tmp_path):
    up, relay, url = relay_for([(429, {})], tmp_path, deadline_s=0.3)
    assert post(url) == 504
    assert relay.stats["deadline"] == 1
    assert 0 < int(up.seen[0][1]) <= 300


def test_cache_survives_a_new_relay(tmp_path):
    up, _, url = relay_for([(200, {})], tmp_path)
    post(url)
    other = Relay(up.url, tmp_path / "cache")
    assert post(other.start()) == 200 and up.calls == 1


def test_connection_errors_are_retried_until_the_deadline(tmp_path):
    relay = Relay(
        "http://127.0.0.1:9/v1", tmp_path / "c", deadline_s=0.3, backoff_s=0.01
    )
    assert post(relay.start()) == 504 and relay.stats["retry_connection"] >= 1


def test_get_is_forwarded_and_retried(tmp_path):
    relay = Relay(
        "http://127.0.0.1:9/v1", tmp_path / "c", deadline_s=0.2, backoff_s=0.01
    )
    url = relay.start()
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(url + "/models", timeout=5)
    assert e.value.code == 504


def test_retry_after_accepts_seconds_and_http_dates():
    from email.utils import formatdate

    from memoryguard.relay import parse_retry_after

    assert (
        parse_retry_after("3") == 3.0
        and parse_retry_after("") is None
        and parse_retry_after("soon") is None
    )
    assert 8 < parse_retry_after(formatdate(time.time() + 10, usegmt=True)) <= 10
    assert parse_retry_after(formatdate(time.time() - 100, usegmt=True)) == 0.0


def test_routed_sends_calls_through_a_caching_relay_and_restores_the_env(
    tmp_path, monkeypatch
):
    import os

    from memoryguard.relay import routed

    up = Upstream([(200, {})])
    monkeypatch.setenv("NIM_BASE_URL", up.url)
    with routed(tmp_path / "cache", deadline_s=5) as relay:
        assert os.environ["NIM_BASE_URL"] != up.url
        assert post(os.environ["NIM_BASE_URL"]) == 200
        assert (
            post(os.environ["NIM_BASE_URL"]) == 200
        )  # same body: served from the cache
        assert json.loads(relay.summary()) == {"hit": 1, "miss": 1}
    assert up.calls == 1 and os.environ["NIM_BASE_URL"] == up.url


def test_routed_is_a_no_op_without_an_endpoint(tmp_path, monkeypatch):
    from memoryguard.relay import routed

    monkeypatch.delenv("NIM_BASE_URL", raising=False)
    with routed(tmp_path / "cache") as relay:
        assert relay is None
