from datetime import datetime, timedelta, timezone

import pandas as pd

from velib import backtest, feeds, rentals

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, station, docks, disabled):
    ts = pd.Timestamp(T0 + timedelta(minutes=offset_min))
    return {
        "ts": ts, "city": "lyon", "station_id": station,
        "station_name": f"S{station}", "lat": 45.7, "lon": 4.8,
        "capacity": 20, "mechanical": 7, "ebike": 0, "bikes": 7,
        "docks_free": docks, "disabled_bikes": disabled, "disabled_docks": 0,
        "is_installed": True, "is_renting": True, "is_returning": True,
        "last_reported": ts,
    }


def build():
    """`broken` is faulty throughout; `late` only from minute 40."""
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, "broken", docks=10, disabled=3))
        rows.append(snap(m, "late", docks=13, disabled=3 if m >= 40 else 0))
    snaps = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    return snaps, rentals.infer_events(snaps)


def run(snaps, events, k=1):
    return backtest.rolling_backtest(
        snaps, events, start=pd.Timestamp(T0 + timedelta(minutes=30)),
        end=pd.Timestamp(T0 + timedelta(minutes=60)), freq="30min", k=k)


def test_one_row_per_cutoff_with_every_method():
    snaps, events = build()
    out = run(snaps, events)
    assert len(out) == 2
    assert list(out.columns) == list(backtest.COLUMNS)


def test_a_cutoff_cannot_see_labels_from_after_it():
    snaps, events = build()
    assert run(snaps, events)["random"].tolist() == [0.5, 1.0]


def test_the_gap_finds_the_faulty_station():
    snaps, events = build()
    assert run(snaps, events)["gap only"].iloc[0] == 1.0


def test_cutoffs_before_any_data_are_skipped():
    snaps, events = build()
    out = backtest.rolling_backtest(
        snaps, events, start=pd.Timestamp(T0 - timedelta(hours=2)),
        end=pd.Timestamp(T0 - timedelta(hours=1)), freq="30min", k=1)
    assert out.empty
    assert list(out.columns) == list(backtest.COLUMNS)


def test_orderings_are_scored_at_each_cutoff():
    snaps, events = build()
    out = backtest.compare_orderings(
        snaps, events, [pd.Timestamp(T0 + timedelta(minutes=30))], k=1)
    assert set(out["ordering"]) == set(backtest.ORDERINGS)
    assert list(out.columns) == list(backtest.ORDERING_COLUMNS)
    current = out.set_index("ordering").loc[backtest.CURRENT_ORDERING]
    assert current["precision"] == 1.0 and current["units"] == 3


def test_the_sweep_scores_each_weight_at_each_cutoff():
    snaps, events = build()
    cutoffs = [pd.Timestamp(T0 + timedelta(minutes=m)) for m in (30, 60)]
    out = backtest.sweep_over_time(snaps, events, cutoffs, weights=(0.0, 1.0), k=1)
    assert len(out) == 4
    assert list(out.columns) == list(backtest.SWEEP_COLUMNS)


def test_the_report_is_saved_where_the_page_reads_it(tmp_path):
    snaps, events = build()
    paths = backtest.save_report(snaps, events, tmp_path, freq="30min",
                                 sweep_freq="30min", warmup=pd.Timedelta(0),
                                 weights=(0.0, 1.0), k=1)
    assert set(paths) == {"cutoffs", "orderings", "sweep"}
    for path in paths.values():
        assert path.parent == tmp_path and not pd.read_parquet(path).empty
