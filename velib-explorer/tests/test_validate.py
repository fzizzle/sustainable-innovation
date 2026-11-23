from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from velib import detect, feeds, rentals, validate

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, station, bikes=7, docks=13, capacity=20, disabled=0,
         is_renting=True):
    ts = T0 + timedelta(minutes=offset_min)
    return {
        "ts": pd.Timestamp(ts), "city": "lyon", "station_id": station,
        "station_name": f"S{station}", "lat": 45.7, "lon": 4.8,
        "capacity": capacity, "mechanical": bikes, "ebike": 0, "bikes": bikes,
        "docks_free": docks, "disabled_bikes": disabled, "disabled_docks": 0,
        "is_installed": True, "is_renting": is_renting, "is_returning": True,
        "last_reported": pd.Timestamp(ts),
    }


def frame(rows):
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


def test_labels_mark_stations_with_a_disabled_vehicle():
    snaps = frame([snap(0, "a", disabled=2), snap(0, "b", disabled=0)])
    labels = validate.label_stations(snaps).set_index("station_id")
    assert bool(labels.loc["a", "has_disabled"]) is True
    assert bool(labels.loc["b", "has_disabled"]) is False


def test_labels_use_the_latest_snapshot_per_station():
    snaps = frame([snap(0, "a", disabled=0), snap(10, "a", disabled=3)])
    labels = validate.label_stations(snaps).set_index("station_id")
    assert labels.loc["a", "disabled_bikes"] == 3


def test_precision_at_k_counts_hits_in_the_top_k():
    ranked = pd.DataFrame({"station_id": ["a", "b", "c", "d"]})
    labels = pd.DataFrame({"station_id": list("abcd"),
                           "has_disabled": [True, False, True, False]})
    assert validate.precision_at_k(ranked, labels, k=2) == pytest.approx(0.5)
    assert validate.precision_at_k(ranked, labels, k=4) == pytest.approx(0.5)


def test_precision_at_k_handles_k_larger_than_the_ranking():
    ranked = pd.DataFrame({"station_id": ["a"]})
    labels = pd.DataFrame({"station_id": ["a", "b"], "has_disabled": [True, False]})
    assert validate.precision_at_k(ranked, labels, k=10) == pytest.approx(1.0)


def test_precision_of_an_empty_ranking_is_nan():
    import math
    labels = pd.DataFrame({"station_id": ["a"], "has_disabled": [True]})
    assert math.isnan(validate.precision_at_k(pd.DataFrame({"station_id": []}),
                                              labels, k=5))


def test_random_baseline_approximates_the_base_rate():
    """
    The base rate is the number that can quietly kill this idea: on live Lyon,
    ~45% of stations have a disabled vehicle, so random precision@20 is ~0.45 and
    a detector scoring 0.5 has demonstrated nothing.
    """
    labels = pd.DataFrame({
        "station_id": [str(i) for i in range(100)],
        "has_disabled": [i < 45 for i in range(100)],
    })
    assert validate.baseline_random(labels, k=20, trials=500) == pytest.approx(0.45, abs=0.06)


def test_evaluate_reports_every_baseline():
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, "hit", bikes=7, docks=10, disabled=3))
        rows.append(snap(m, "miss", bikes=7, docks=13, disabled=0))
    snaps = frame(rows)
    events = rentals.infer_events(snaps)
    rates = {("hit", 8): 6.0, ("miss", 8): 6.0}
    table = validate.evaluate(snaps, events, rates, k=1)
    methods = set(table["method"])
    assert {"combined", "gap only", "staleness only", "random"} <= methods
    assert "lift_over_random" in table.columns


def test_label_stations_excludes_unknown_disabled_counts():
    """
    A null disabled_bikes reading means the field was never reported (this is
    exactly what Velib' always publishes), not that nothing is broken.
    Collapsing null into 0 would label every unmeasured station fault-free
    and manufacture ground truth out of no data at all.
    """
    snaps = frame([snap(0, "known", disabled=2), snap(0, "unknown", disabled=None)])
    labels = validate.label_stations(snaps)
    assert set(labels["station_id"]) == {"known"}


def test_random_baseline_equals_the_population_proportion_exactly():
    """
    Expected precision@k from drawing k stations without replacement is
    exactly the population's faulty proportion, by linearity of expectation
    -- there is nothing to simulate, so this must hold with no tolerance
    band, unlike the older Monte-Carlo-era test above.
    """
    labels = pd.DataFrame({
        "station_id": [str(i) for i in range(40)],
        "has_disabled": [i < 16 for i in range(40)],
    })
    assert validate.baseline_random(labels, k=20) == 0.4


def test_evaluate_scores_random_baseline_only_on_rankable_stations():
    """
    rank_stations drops stations below min_bikes, so the ranked methods can
    never pick them. The random baseline must be scored on that same
    rankable population, not on every labelled station -- otherwise, if the
    excluded stations have a different disabled rate than the rankable ones
    (they do here, deliberately), random draws from an easier or harder pool
    than the methods it's being compared against, biasing every
    lift_over_random.
    """
    rows = []
    for m in (0, 10, 20):
        # 5 rankable stations (bikes=7 >= min_bikes): 3 of 5 disabled -> 0.6.
        for i in range(5):
            rows.append(snap(m, f"r{i}", bikes=7, docks=10,
                              disabled=(3 if i < 3 else 0)))
        # 5 stations with zero bikes: excluded from rank_stations by
        # min_bikes. All disabled, a starkly different rate from the
        # rankable set, so a leak is impossible to miss.
        for i in range(5):
            rows.append(snap(m, f"z{i}", bikes=0, docks=10, disabled=5))
    snaps = frame(rows)
    events = rentals.infer_events(snaps)

    table = validate.evaluate(snaps, events, {}, k=5)
    random_row = table[table["method"] == "random"].iloc[0]

    # k=5 equals the size of the rankable population (5 stations), so the
    # "random" draw is deterministic: it is exactly that population's rate.
    assert random_row["precision_at_k"] == pytest.approx(0.6)
    # The full labelled population (10 stations, 8 disabled) would give 0.8
    # -- confirming the bug this test guards against would actually fire.
    assert random_row["precision_at_k"] != pytest.approx(0.8)


def test_gap_only_equals_the_current_ordering():
    """
    `gap only` in evaluate() must equal `rank_stations(..., weight_gap=1.0)`,
    regardless of what `weight_gap` is passed to evaluate() and regardless of
    input row order. Previously `rank_by_gap(combined)` inherited the blended
    order's ties and ignored `not_renting`.
    """
    rows = []
    for m in range(0, 31, 10):
        # `a` and `b` tie on gap=4; `b` has much higher staleness so the
        # blended ranking (weight_gap=0.5) puts `b` ahead of `a`, whereas
        # rank_stations(weight_gap=1.0) breaks ties by station_id (`a` first).
        rows.append(snap(m, "a", bikes=7, docks=9, capacity=20, disabled=2))
        rows.append(snap(m, "b", bikes=7, docks=9, capacity=20, disabled=0))
        # `c` has a larger gap=10, but is not renting so it must stay last.
        rows.append(snap(m, "c", bikes=7, docks=3, capacity=20, disabled=0,
                         is_renting=False))
    snaps = frame(rows)
    events = rentals.infer_events(snaps)
    rates = {("a", 8): 0.0, ("b", 8): 12.0, ("c", 8): 0.0}
    labels = validate.label_stations(snaps)

    current = detect.rank_stations(snaps, events, rates, weight_gap=1.0)
    expected = validate.precision_at_k(current, labels, k=1)
    assert expected == pytest.approx(1.0)

    for weight in (0.5, 1.0):
        table = validate.evaluate(snaps, events, rates, k=1, weight_gap=weight)
        gap_only = table.loc[table["method"] == "gap only", "precision_at_k"].iloc[0]
        assert gap_only == pytest.approx(expected)

    # Reversing input row order must reproduce the same `gap only` precision.
    shuffled = frame(list(reversed(rows)))
    shuffled_events = rentals.infer_events(shuffled)
    shuffled_table = validate.evaluate(shuffled, shuffled_events, rates,
                                       k=1, weight_gap=0.5)
    shuffled_gap = shuffled_table.loc[
        shuffled_table["method"] == "gap only", "precision_at_k"].iloc[0]
    assert shuffled_gap == pytest.approx(expected)


def test_staleness_only_never_ranks_a_closed_station_first():
    rows = []
    for m in range(0, 31, 10):
        rows.append(snap(m, "open_a", bikes=7, docks=13, disabled=2))
        rows.append(snap(m, "open_b", bikes=7, docks=13, disabled=2))
        rows.append(snap(m, "closed", bikes=7, docks=13, disabled=0,
                         is_renting=False))
    snaps = frame(rows)
    events = rentals.infer_events(snaps)
    # `closed` has by far the highest demand rate, hence the highest staleness.
    rates = {("open_a", 8): 1.0, ("open_b", 8): 0.5, ("closed", 8): 20.0}

    table = validate.evaluate(snaps, events, rates, k=2)
    stale = table.loc[table["method"] == "staleness only", "precision_at_k"].iloc[0]
    assert stale == pytest.approx(1.0)


def test_random_baseline_excludes_closed_stations():
    rows = []
    for m in (0, 10, 20):
        rows.append(snap(m, "open_faulty", bikes=7, docks=10, disabled=2))
        rows.append(snap(m, "open_clean", bikes=7, docks=13, disabled=0))
        rows.append(snap(m, "closed_faulty", bikes=7, docks=10, disabled=2,
                         is_renting=False))
    snaps = frame(rows)
    events = rentals.infer_events(snaps)

    table = validate.evaluate(snaps, events, {}, k=2)
    random_row = table.loc[table["method"] == "random", "precision_at_k"].iloc[0]
    assert random_row == pytest.approx(0.5)


def test_evaluate_lift_is_relative_to_the_random_row():
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, "hit", bikes=7, docks=10, disabled=3))
        rows.append(snap(m, "miss", bikes=7, docks=13, disabled=0))
    snaps = frame(rows)
    table = validate.evaluate(snaps, rentals.infer_events(snaps),
                              {("hit", 8): 6.0, ("miss", 8): 6.0}, k=1)
    random_row = table[table["method"] == "random"].iloc[0]
    assert random_row["lift_over_random"] == pytest.approx(1.0)


def test_units_at_k_counts_the_disabled_bikes_the_round_reaches():
    ranked = pd.DataFrame({"station_id": ["a", "b", "c"]})
    labels = pd.DataFrame({"station_id": ["a", "b", "c"],
                           "disabled_bikes": [3, 0, 5],
                           "has_disabled": [True, False, True]})
    assert validate.units_at_k(ranked, labels, k=2) == 3
    assert validate.units_at_k(ranked, labels, k=3) == 8
    assert validate.units_at_k(ranked.iloc[:0], labels, k=2) == 0


def test_disabled_rises_sees_only_the_horizon():
    snaps = frame([snap(0, "a", disabled=0), snap(60, "a", disabled=0),
                   snap(180, "a", disabled=2)])
    cutoff = pd.Timestamp(T0)
    six = validate.disabled_rises(snaps, cutoff, pd.Timedelta(hours=6))
    two = validate.disabled_rises(snaps, cutoff, pd.Timedelta(hours=2))
    assert six.set_index("station_id").loc["a", "rises"]
    assert not two.set_index("station_id").loc["a", "rises"]


def test_disabled_rises_skips_unknown_stations():
    snaps = frame([snap(0, "a", disabled=None), snap(60, "a", disabled=2),
                   snap(0, "b", disabled=0), snap(60, "b", disabled=0)])
    out = validate.disabled_rises(snaps, pd.Timestamp(T0), pd.Timedelta(hours=6))
    assert out["station_id"].tolist() == ["b"]
    assert out["rises"].tolist() == [False]


def test_out_of_service_label_sees_stations_that_stop_renting_or_go_dark():
    """K4: the label fair to staleness. Among stations renting and not dark at
    the cut-off, which stop renting or go dark within the hour."""
    rows = []
    for m in (0, 30, 120):
        rows.append(snap(m, "ok"))
        rows.append(snap(m, "stops", is_renting=m == 0))
        rows.append(snap(m, "dark", bikes=0 if m else 7, docks=0 if m else 13))
        rows.append(snap(m, "closed", is_renting=False))
        rows.append(snap(m, "late", is_renting=m < 120))
    rows.append(snap(0, "gone"))
    out = validate.goes_out_of_service(frame(rows), cutoff=T0,
                                       horizon=pd.Timedelta(hours=1))
    got = dict(zip(out["station_id"], out["goes_out"]))
    assert got == {"ok": False, "stops": True, "dark": True, "late": False}
