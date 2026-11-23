from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from velib import backtest, detect, feeds, rentals

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, station, docks, disabled, is_renting=True, bikes=7,
         capacity=20):
    ts = pd.Timestamp(T0 + timedelta(minutes=offset_min))
    return {
        "ts": ts, "city": "lyon", "station_id": station,
        "station_name": f"S{station}", "lat": 45.7, "lon": 4.8,
        "capacity": capacity, "mechanical": bikes, "ebike": 0, "bikes": bikes,
        "docks_free": docks, "disabled_bikes": disabled, "disabled_docks": 0,
        "is_installed": True, "is_renting": is_renting, "is_returning": True,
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
    assert set(paths) == {"cutoffs", "orderings", "sweep", "dispatch", "methods"}
    assert paths["dispatch"].name == "backtest_dispatch.parquet"
    for path in paths.values():
        assert path.parent == tmp_path and not pd.read_parquet(path).empty


def test_dispatch_scores_the_flagged_round_only():
    rows = []
    for m in (0, 1, 2):
        # Held gap 6 for 3 polls, disabled -> on the dispatched round and a hit.
        rows.append(snap(m, "held", docks=7, disabled=3))
        # Gap 6 only on the last poll -> persistence 1 < 3, not dispatched.
        rows.append(snap(m, "brief", docks=7 if m == 2 else 13, disabled=0))
        # Renting dark station (0 bikes, 0 free docks) -> set aside, not in round.
        rows.append(snap(m, "dark", docks=0, disabled=0, bikes=0))
    snaps = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    events = rentals.infer_events(snaps)

    out = backtest.score_dispatch(
        snaps, events, [pd.Timestamp(T0 + timedelta(minutes=2))])
    assert list(out.columns) == list(backtest.DISPATCH_COLUMNS)
    assert len(out) == 1
    row = out.iloc[0]
    assert row["flagged"] == 1
    assert row["hits"] == 1
    assert row["units"] == 3
    assert row["dark"] == 1
    assert row["random"] == 0.5


def test_dispatch_excludes_closed_dark_stations_from_dark_count():
    rows = []
    for m in (0, 1, 2):
        rows.append(snap(m, "open", docks=13, disabled=0))
        rows.append(snap(m, "dark_renting", docks=0, disabled=0, bikes=0,
                         is_renting=True))
        rows.append(snap(m, "dark_closed", docks=0, disabled=0, bikes=0,
                         is_renting=False))
    snaps = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    events = rentals.infer_events(snaps)

    out = backtest.score_dispatch(
        snaps, events, [pd.Timestamp(T0 + timedelta(minutes=2))])
    assert out["dark"].iloc[0] == 1


def test_dispatch_cannot_see_after_its_cutoff():
    rows = []
    for m in range(6):
        rows.append(snap(m, "broken", docks=7, disabled=3))
        rows.append(snap(m, "late", docks=7 if m >= 3 else 13,
                         disabled=2 if m >= 3 else 0))
    snaps = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    events = rentals.infer_events(snaps)
    cutoffs = [pd.Timestamp(T0 + timedelta(minutes=m)) for m in (2, 5)]

    out = backtest.score_dispatch(snaps, events, cutoffs)
    assert out["random"].tolist() == [0.5, 1.0]
    assert out["flagged"].tolist() == [1, 2]
    assert out["hits"].tolist() == [1, 2]
    assert out["units"].tolist() == [3, 5]


def test_alternative_orderings_keep_closed_stations_last():
    rows = []
    for m in (0, 10, 20):
        # Renting stations have small gaps; the closed station has a huge gap
        # so every naive score puts it first unless renting is respected.
        rows.append(snap(m, "open_a", docks=12, disabled=1))
        rows.append(snap(m, "open_b", docks=11, disabled=1))
        rows.append(snap(m, "closed", docks=1, disabled=0, is_renting=False))
    snaps = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    events = rentals.infer_events(snaps)
    ranked = detect.rank_stations(snaps, events, {}, weight_gap=1.0)

    for name, order in backtest.ORDERINGS.items():
        ordered = order(ranked)
        assert ordered["station_id"].iloc[-1] == "closed", (
            f"{name} did not keep the closed station last: "
            f"{ordered['station_id'].tolist()}"
        )


def bounce_rows(minutes=range(5)):
    """`held` is on the round and bouncing; `bouncer` bounces off the round
    with a disabled bike; `calm` is off the round and quiet."""
    rows = []
    for m in minutes:
        out = m == 1
        rows.append(snap(m, "held", docks=8 if out else 7, bikes=6 if out else 7,
                         disabled=3))
        rows.append(snap(m, "bouncer", docks=14 if out else 13,
                         bikes=6 if out else 7, disabled=1))
        rows.append(snap(m, "calm", docks=13, disabled=0))
    return rows


def score_bounce(rows, cutoff_min=4):
    snaps = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    return backtest.score_bounce(
        snaps, rentals.infer_events(snaps),
        [pd.Timestamp(T0 + timedelta(minutes=cutoff_min))])


def test_bounce_scorer_excludes_stations_on_the_round():
    out = score_bounce(bounce_rows())
    assert list(out.columns) == list(backtest.BOUNCE_COLUMNS)
    row = out.iloc[0]
    assert row["off_round"] == 1
    assert row["hits"] == 1
    assert row["random"] == 0.5


def test_bounce_scorer_cannot_see_after_its_cutoff():
    before = score_bounce(bounce_rows())
    later = bounce_rows()
    for m in (5, 6, 7):
        out = m == 6
        later.append(snap(m, "calm", docks=14 if out else 13,
                          bikes=6 if out else 7, disabled=0))
    after = score_bounce(later)
    for column in ("off_round", "hits", "random"):
        assert after[column].tolist() == before[column].tolist()


def test_rise_is_unknown_when_the_horizon_runs_past_the_data():
    out = score_bounce(bounce_rows())
    assert pd.isna(out.iloc[0]["rise_hits"])
    assert pd.isna(out.iloc[0]["rise_random"])


def outage_rows():
    """`quiet` holds bikes nobody rents and stops renting after the cut-off;
    `busy` rents every few minutes and stays open."""
    rows = []
    bikes = 18
    for m in range(0, 121, 2):
        if m % 4 == 0 and m <= 60:
            bikes -= 1
        rows.append(snap(m, "quiet", docks=13, disabled=0, is_renting=m <= 70))
        rows.append(snap(m, "busy", docks=20 - bikes, bikes=bikes, disabled=0))
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


def test_outage_scorer_counts_stale_stations_that_stop_renting():
    snaps = outage_rows()
    for rates in ("default", "kaspi"):
        out = backtest.score_outage(
            snaps, rentals.infer_events(snaps),
            [pd.Timestamp(T0 + timedelta(minutes=60))], k=1, rates=rates)
        assert list(out.columns) == list(backtest.OUTAGE_COLUMNS)
        row = out.iloc[0]
        assert (row["picked"], row["hits"], row["random"]) == (1, 1, 0.5), rates


# --- Every method, side by side ------------------------------------------------

def method_rows():
    """`broken` has a 3-dock gap and 3 disabled bikes; `ok` is fine; `closing`
    stops renting 30 minutes after the cut-off."""
    rows = []
    for m in range(0, 121, 10):
        rows.append(snap(m, "broken", docks=10, disabled=3))
        rows.append(snap(m, "ok", docks=13, disabled=0))
        rows.append(snap(m, "closing", docks=13, disabled=0, is_renting=m < 80))
    snaps = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    return snaps, rentals.infer_events(snaps)


def compare(k=1):
    snaps, events = method_rows()
    return backtest.compare_methods(
        snaps, events, [pd.Timestamp(T0 + timedelta(minutes=50))], k=k)


def test_every_method_is_scored_on_every_label():
    out = compare()
    assert list(out.columns) == list(backtest.METHOD_COLUMNS)
    pairs = set(zip(out["method"], out["label"]))
    assert pairs == {(m, lab) for m in backtest.METHODS for lab in backtest.LABELS}


def test_random_is_the_base_rate_of_each_labels_population():
    out = compare()
    random = out.groupby("label")["random"].first()
    assert random["disabled now"] == pytest.approx(1 / 3)
    assert random["out of service within 1 h"] == pytest.approx(1 / 3)


def test_the_gap_finds_the_disabled_station():
    out = compare().set_index(["method", "label"])
    row = out.loc[("gap only", "disabled now")]
    assert (row["picked"], row["hits"]) == (1, 1)


def test_methods_cannot_see_after_their_cutoff():
    snaps, events = method_rows()
    cutoff = pd.Timestamp(T0 + timedelta(minutes=50))
    later = snaps.copy()
    later.loc[later["ts"] > cutoff, "docks_free"] = 0
    a = backtest.compare_methods(snaps, events, [cutoff], k=1)
    b = backtest.compare_methods(later, rentals.infer_events(later), [cutoff], k=1)
    keep = a["label"] == "disabled now"
    pd.testing.assert_frame_equal(a[keep].reset_index(drop=True),
                                  b[keep].reset_index(drop=True))


def test_the_summary_pools_hits_over_picks_and_lifts_over_expected_hits():
    table = pd.DataFrame({
        "cutoff": [1, 2], "method": ["gap only"] * 2, "label": ["disabled now"] * 2,
        "picked": [10, 20], "hits": [5, 15], "random": [0.25, 0.5]})
    out = backtest.summarise_methods(table).set_index(["method", "label"])
    row = out.loc[("gap only", "disabled now")]
    assert row["precision"] == pytest.approx(20 / 30)
    assert row["lift"] == pytest.approx(20 / (2.5 + 10))
    assert row["ahead"] == 2 and row["checks"] == 2


def test_the_comparison_is_saved_with_the_report(tmp_path):
    snaps, events = method_rows()
    paths = backtest.save_report(snaps, events, directory=tmp_path,
                                 freq="30min", sweep_freq="30min",
                                 warmup=pd.Timedelta(minutes=30), k=1)
    assert paths["methods"].name == "backtest_methods.parquet"
    assert set(pd.read_parquet(paths["methods"])["method"]) == set(backtest.METHODS)


def test_the_summary_gives_a_95_percent_interval_on_lift():
    """Few hits mean a wide interval: the chart must show that 2 hits in 460
    is not the same evidence as 436 in 480. Exact Poisson interval on the hits,
    divided by the hits random would expect."""
    table = pd.DataFrame({
        "cutoff": [1, 1], "method": ["a", "b"], "label": ["x", "x"],
        "picked": [100, 100], "hits": [80, 2], "random": [0.4, 0.01]})
    out = backtest.summarise_methods(table).set_index("method")
    assert out.loc["a", "lift_low"] < out.loc["a", "lift"] < out.loc["a", "lift_high"]
    assert out.loc["a", "lift_high"] - out.loc["a", "lift_low"] < 1.0
    assert out.loc["b", "lift_low"] < 0.5 and out.loc["b", "lift_high"] > 5
    assert out.loc["b", "lift_low"] == pytest.approx(0.2422, abs=1e-3)
