"""replay.offline answers only from a private cache copy and restores the NIM env afterwards."""

import os

from replay import offline
from test_harness_relay import post, relay_for


def test_offline_serves_cached_requests_and_fails_the_rest(tmp_path, monkeypatch):
    monkeypatch.setenv("NIM_BASE_URL", "http://real.example/v1")
    monkeypatch.delenv("NIM_PROXY_API_KEY", raising=False)
    _, relay, url = relay_for([(200, {})], tmp_path)
    assert post(url) == 200  # fills tmp_path/cache
    relay.server.shutdown()
    before = sorted(p.name for p in (tmp_path / "cache").iterdir())
    with offline(tmp_path / "cache") as r:
        url = os.environ["NIM_BASE_URL"]
        assert post(url) == 200 and post(url, b'{"b": 2}') == 504
        assert '"hit": 1' in r.summary()
    assert sorted(p.name for p in (tmp_path / "cache").iterdir()) == before
    assert os.environ["NIM_BASE_URL"] == "http://real.example/v1"
    assert "NIM_PROXY_API_KEY" not in os.environ
