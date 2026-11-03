import pandas as pd
import pytest

from velib import config, metrics


def frame(rows):
    """Build a unified-schema frame from (ts, name, cap, mech, ebike, docks, op)."""
    recs = []
    for ts, name, cap, mech, eb, docks, op in rows:
        recs.append({
            "ts": pd.Timestamp(ts, tz="UTC"), "source": "test",
            "station_key": name.lower(), "station_id": pd.NA,
            "station_name": name, "lat": 48.8, "lon": 2.3,
            "capacity": cap, "mechanical": mech, "ebike": eb,
            "bikes": mech + eb, "docks_free": docks, "operative": op,
        })
    return pd.DataFrame(recs, columns=list(config.UNIFIED_COLUMNS))


def test_add_flags_marks_empty_and_full():
    df = metrics.add_flags(frame([
        ("2026-01-01T00:00", "A", 10, 0, 0, 10, True),   # empty
        ("2026-01-01T00:00", "B", 10, 6, 4, 0, True),    # full (10 of 10)
        ("2026-01-01T00:00", "C", 10, 3, 1, 6, True),    # neither
    ]))
    assert list(df["empty"]) == [True, False, False]
    assert list(df["full_proxy"]) == [False, True, False]
    assert df["valid"].all()


def test_offline_and_zero_capacity_are_not_valid():
    df = metrics.add_flags(frame([
        ("2026-01-01T00:00", "A", 10, 0, 0, 10, False),  # offline
        ("2026-01-01T00:00", "B", 0, 0, 0, 0, True),     # no docks
    ]))
    assert not df["valid"].any()
    assert not df["empty"].any(), "an offline station is not a rebalancing failure"


def test_full_exact_uses_free_docks_and_is_null_safe():
    df = metrics.add_flags(frame([
        ("2026-01-01T00:00", "A", 10, 5, 0, 0, True),    # docks_free 0 -> exact full
        ("2026-01-01T00:00", "B", 10, 5, 0, pd.NA, True),
    ]))
    assert list(df["full_exact"]) == [True, False]
    assert list(df["full_proxy"]) == [False, False]


def test_dock_gap_is_capacity_minus_bikes_minus_free_docks():
    df = metrics.add_flags(frame([
        ("2026-01-01T00:00", "A", 35, 12, 5, 18, True),  # 35-17-18 = 0
        ("2026-01-01T00:00", "B", 40, 0, 0, 0, True),    # 40-0-0  = 40
    ]))
    assert list(df["dock_gap"].dropna()) == [0, 40]


def test_overall_rates():
    df = metrics.add_flags(frame([
        ("2026-01-01T00:00", "A", 10, 0, 0, 10, True),
        ("2026-01-01T00:00", "B", 10, 10, 0, 0, True),
        ("2026-01-01T00:00", "C", 10, 5, 0, 5, True),
        ("2026-01-01T00:00", "D", 10, 5, 0, 5, False),   # excluded
    ]))
    r = metrics.overall_rates(df)
    assert r["obs"] == 3
    assert r["empty_pct"] == pytest.approx(100 / 3)
    assert r["full_pct"] == pytest.approx(100 / 3)
    assert r["either_pct"] == pytest.approx(200 / 3)


def test_by_hour_groups_on_paris_hour():
    """Stored in UTC, read in Paris time: UTC+1 in January."""
    df = metrics.add_flags(frame([
        ("2026-01-01T08:10", "A", 10, 0, 0, 10, True),
        ("2026-01-01T08:40", "A", 10, 1, 0, 9, True),
        ("2026-01-01T09:10", "A", 10, 0, 0, 10, True),
    ]))
    h = metrics.by_hour(df)
    assert h.loc[9, "obs"] == 2
    assert h.loc[9, "empty_pct"] == pytest.approx(50.0)
    assert h.loc[10, "empty_pct"] == pytest.approx(100.0)


def test_station_ranking_sorts_worst_first_and_applies_min_obs():
    rows = []
    for i in range(10):
        rows.append((f"2026-01-01T0{i}:00", "Bad", 10, 0, 0, 10, True))
    for i in range(10):
        rows.append((f"2026-01-01T0{i}:00", "Good", 10, 5, 0, 5, True))
    rows.append(("2026-01-01T00:00", "Rare", 10, 0, 0, 10, True))
    df = metrics.add_flags(frame(rows))

    r = metrics.station_ranking(df, min_obs=5)
    assert list(r["station_name"]) == ["Bad", "Good"], "Rare is below min_obs"
    assert r.iloc[0]["empty_pct"] == pytest.approx(100.0)
    assert r.iloc[0]["bad_pct"] == pytest.approx(100.0)
    assert r.iloc[1]["bad_pct"] == pytest.approx(0.0)


def test_by_timestamp_returns_one_row_per_timestamp():
    df = metrics.add_flags(frame([
        ("2026-01-01T00:00", "A", 10, 0, 0, 10, True),
        ("2026-01-01T00:00", "B", 10, 5, 0, 5, True),
        ("2026-01-01T00:15", "A", 10, 5, 0, 5, True),
    ]))
    t = metrics.by_timestamp(df)
    assert len(t) == 2
    assert t.iloc[0]["obs"] == 2
    assert t.iloc[0]["empty_pct"] == pytest.approx(50.0)
