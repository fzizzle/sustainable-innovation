import json

import pandas as pd
import pytest

from velib import elevation


class FakeOpener:
    """Stands in for urlopen. Records the URLs it was asked for."""

    def __init__(self, per_point=42.0):
        self.urls = []
        self.per_point = per_point

    def __call__(self, url, timeout=None):
        self.urls.append(url)
        n = len(url.split("latitude=")[1].split("&")[0].split(","))
        payload = json.dumps({"elevation": [self.per_point] * n}).encode()

        class R:
            def read(self_inner):
                return payload

            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *a):
                return False

        return R()


def test_fetch_elevations_returns_one_value_per_coordinate():
    opener = FakeOpener()
    coords = [(48.86, 2.27), (48.87, 2.33), (48.84, 2.33)]
    out = elevation.fetch_elevations(coords, opener=opener)
    assert out == [42.0, 42.0, 42.0]
    assert len(opener.urls) == 1


def test_fetch_elevations_batches_at_the_api_limit():
    opener = FakeOpener()
    coords = [(48.0 + i / 1000, 2.0 + i / 1000) for i in range(250)]
    out = elevation.fetch_elevations(coords, batch_size=100, opener=opener)
    assert len(out) == 250
    assert len(opener.urls) == 3, "250 points in batches of 100 is 3 requests"


def test_fetch_elevations_handles_empty_input():
    opener = FakeOpener()
    assert elevation.fetch_elevations([], opener=opener) == []
    assert opener.urls == []


def test_fetch_elevations_rejects_a_short_response():
    """A truncated reply must fail loudly, not silently misalign stations."""
    class Short:
        def __call__(self, url, timeout=None):
            payload = json.dumps({"elevation": [1.0]}).encode()

            class R:
                def read(self_inner):
                    return payload

                def __enter__(self_inner):
                    return self_inner

                def __exit__(self_inner, *a):
                    return False

            return R()

    with pytest.raises(RuntimeError, match="returned 1 values for 2 points"):
        elevation.fetch_elevations([(48.1, 2.1), (48.2, 2.2)], opener=Short())


def test_fetch_elevations_retries_on_rate_limit(monkeypatch):
    """
    Open-Meteo rate-limits the free tier. 1,465 stations is 15 batches, which
    trips a 429 when fired back to back, so a 429 must back off and retry rather
    than abort the whole fetch.
    """
    import urllib.error

    calls = {"n": 0}

    def limited(url, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
        payload = json.dumps({"elevation": [7.0]}).encode()

        class R:
            def read(self_inner):
                return payload

            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *a):
                return False

        return R()

    monkeypatch.setattr(elevation.time, "sleep", lambda s: None)
    out = elevation.fetch_elevations([(48.1, 2.1)], opener=limited)
    assert out == [7.0]
    assert calls["n"] == 2


def test_fetch_elevations_retries_transient_dns_failure(monkeypatch):
    """
    This machine's DNS drops intermittently — it cost the collector a snapshot and
    it killed a full elevation fetch mid-run. A URLError must back off and retry,
    not abandon 1,469 stations.
    """
    import urllib.error

    calls = {"n": 0}

    def flaky(url, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.URLError("nodename nor servname provided")
        payload = json.dumps({"elevation": [11.0]}).encode()

        class R:
            def read(self_inner):
                return payload

            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *a):
                return False

        return R()

    monkeypatch.setattr(elevation.time, "sleep", lambda s: None)
    assert elevation.fetch_elevations([(48.1, 2.1)], opener=flaky) == [11.0]
    assert calls["n"] == 2


def test_load_or_fetch_keeps_partial_progress_on_failure(tmp_path):
    """A failure partway through must not throw away the batches already fetched."""
    import urllib.error

    class DiesOnSecondBatch:
        def __init__(self):
            self.n = 0

        def __call__(self, url, timeout=None):
            self.n += 1
            if self.n > 1:
                raise urllib.error.HTTPError(url, 500, "boom", {}, None)
            count = len(url.split("latitude=")[1].split("&")[0].split(","))
            payload = json.dumps({"elevation": [5.0] * count}).encode()

            class R:
                def read(self_inner):
                    return payload

                def __enter__(self_inner):
                    return self_inner

                def __exit__(self_inner, *a):
                    return False

            return R()

    stations = pd.DataFrame({
        "station_key": [f"s{i}" for i in range(150)],
        "lat": [48.0 + i / 1000 for i in range(150)],
        "lon": [2.0 + i / 1000 for i in range(150)],
    })
    cache = tmp_path / "elev.parquet"
    with pytest.raises(urllib.error.HTTPError):
        elevation.load_or_fetch(stations, cache_path=cache,
                                opener=DiesOnSecondBatch())
    assert cache.is_file(), "the first 100 must have been saved"
    assert len(pd.read_parquet(cache)) == 100


def test_fetch_elevations_paces_between_batches(monkeypatch):
    """There must be a deliberate pause between batches, not a tight loop."""
    slept = []
    monkeypatch.setattr(elevation.time, "sleep", lambda s: slept.append(s))
    opener = FakeOpener()
    coords = [(48.0 + i / 1000, 2.0 + i / 1000) for i in range(250)]
    elevation.fetch_elevations(coords, batch_size=100, opener=opener, pause=1.5)
    assert len(opener.urls) == 3
    assert sum(slept) >= 3.0, "at least one pause between each of the 3 batches"


def test_load_or_fetch_writes_a_cache_then_reuses_it(tmp_path):
    stations = pd.DataFrame({
        "station_key": ["a", "b"],
        "lat": [48.86, 48.87],
        "lon": [2.27, 2.33],
    })
    cache = tmp_path / "elev.parquet"
    opener = FakeOpener(per_point=66.0)

    first = elevation.load_or_fetch(stations, cache_path=cache, opener=opener)
    assert list(first["elevation_m"]) == [66.0, 66.0]
    assert cache.is_file()
    assert len(opener.urls) == 1
    # an object-dtype column silently breaks nlargest/corr downstream
    assert first["elevation_m"].dtype.kind == "f"
    assert first["lat"].dtype.kind == "f"

    second = elevation.load_or_fetch(stations, cache_path=cache, opener=opener)
    assert list(second["elevation_m"]) == [66.0, 66.0]
    assert len(opener.urls) == 1, "cached run must not call the network"


def test_load_or_fetch_only_requests_stations_missing_from_cache(tmp_path):
    cache = tmp_path / "elev.parquet"
    pd.DataFrame({"station_key": ["a"], "lat": [48.86], "lon": [2.27],
                  "elevation_m": [60.0]}).to_parquet(cache, index=False)

    stations = pd.DataFrame({
        "station_key": ["a", "b"],
        "lat": [48.86, 48.87],
        "lon": [2.27, 2.33],
    })
    opener = FakeOpener(per_point=99.0)
    out = elevation.load_or_fetch(stations, cache_path=cache, opener=opener)

    by_key = out.set_index("station_key")["elevation_m"]
    assert by_key["a"] == 60.0, "cached value must be kept"
    assert by_key["b"] == 99.0
    assert len(opener.urls) == 1
    assert "48.87" in opener.urls[0] and "48.86," not in opener.urls[0]
