"""The collector must ride out a transient DNS failure, not drop the snapshot."""

import importlib.util
import urllib.error
from pathlib import Path

import pytest

FETCH = Path(__file__).resolve().parents[2] / "velib-data" / "velib_fetch.py"


def load_module():
    spec = importlib.util.spec_from_file_location("velib_fetch", FETCH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_retry_budget_exceeds_two_minutes():
    """A DNS blip lasting a minute must not lose the snapshot."""
    mod = load_module()
    assert sum(mod.backoff_delays()) >= 120


def test_get_json_recovers_after_transient_failures(monkeypatch):
    mod = load_module()
    calls = {"n": 0}

    def flaky(url, timeout=None, context=None):
        calls["n"] += 1
        if calls["n"] < 3:
            raise urllib.error.URLError("nodename nor servname provided")

        class R:
            def read(self):
                return b'{"ok": true}'

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return R()

    monkeypatch.setattr(mod.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    assert mod.get_json("https://example.invalid/x") == {"ok": True}
    assert calls["n"] == 3


def test_get_json_raises_after_exhausting_retries(monkeypatch):
    mod = load_module()

    def always_fail(url, timeout=None, context=None):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(mod.urllib.request, "urlopen", always_fail)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="failed to fetch"):
        mod.get_json("https://example.invalid/x")
