from datetime import date, datetime, timezone

import pandas as pd
import pytest

from velib import feeds, poller


def frame(ts, city="lyon", ids=("1", "2")):
    rows = []
    for i in ids:
        rows.append({
            "ts": pd.Timestamp(ts), "city": city, "station_id": i,
            "station_name": f"S{i}", "lat": 45.7, "lon": 4.8,
            "capacity": 20, "mechanical": 5, "ebike": 2, "bikes": 7,
            "docks_free": 12, "disabled_bikes": 1, "disabled_docks": 0,
            "is_installed": True, "is_renting": True, "is_returning": True,
            "last_reported": pd.Timestamp(ts),
        })
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


def test_path_is_one_file_per_city_per_day(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    path = poller.snapshot_path("lyon", date(2026, 9, 29))
    assert path.parent.name == "lyon"
    assert path.name == "2026-09-29.parquet"


def test_append_creates_then_appends(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    t1 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 9, 29, 8, 2, tzinfo=timezone.utc)
    poller.append_snapshot(frame(t1))
    poller.append_snapshot(frame(t2))
    out = poller.load_snapshots("lyon")
    assert len(out) == 4
    assert out["ts"].nunique() == 2


def test_append_is_idempotent_for_a_repeated_timestamp(tmp_path, monkeypatch):
    """A restart inside the same minute must not double-count rows."""
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    t1 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)
    poller.append_snapshot(frame(t1))
    poller.append_snapshot(frame(t1))
    out = poller.load_snapshots("lyon")
    assert len(out) == 2, "(ts, city, station_id) is the natural key"


def test_append_splits_across_days(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    poller.append_snapshot(frame(datetime(2026, 9, 29, 23, 59, tzinfo=timezone.utc)))
    poller.append_snapshot(frame(datetime(2026, 9, 30, 0, 1, tzinfo=timezone.utc)))
    assert poller.snapshot_path("lyon", date(2026, 9, 29)).is_file()
    assert poller.snapshot_path("lyon", date(2026, 9, 30)).is_file()
    assert len(poller.load_snapshots("lyon")) == 4


def test_load_filters_by_date(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    poller.append_snapshot(frame(datetime(2026, 9, 29, 12, 0, tzinfo=timezone.utc)))
    poller.append_snapshot(frame(datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc)))
    out = poller.load_snapshots("lyon", start=date(2026, 9, 30))
    assert out["ts"].dt.date.unique().tolist() == [date(2026, 9, 30)]


def test_load_missing_city_returns_empty_with_schema(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    out = poller.load_snapshots("paris")
    assert out.empty
    assert list(out.columns) == list(feeds.SNAPSHOT_COLUMNS)


def test_poll_once_writes_both_cities(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    calls = []

    def fake_fetch(city, now=None, opener=None):
        calls.append(city)
        return frame(now, city=city)

    monkeypatch.setattr(poller.feeds, "fetch_snapshot", fake_fetch)
    counts = poller.poll_once(now=datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc))
    assert counts == {"paris": 2, "lyon": 2}
    assert set(calls) == {"paris", "lyon"}


def test_poll_once_survives_one_city_failing(tmp_path, monkeypatch):
    """Lyon going down must not cost us the Paris snapshot."""
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)

    def fake_fetch(city, now=None, opener=None):
        if city == "lyon":
            raise RuntimeError("feed down")
        return frame(now, city=city)

    monkeypatch.setattr(poller.feeds, "fetch_snapshot", fake_fetch)
    counts = poller.poll_once(now=datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc))
    assert counts["paris"] == 2
    assert counts["lyon"] == 0
