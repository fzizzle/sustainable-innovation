import math
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from velib import detect, feeds, rentals

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, bikes, docks, capacity=20, station="1",
         disabled=None, renting=True, reported_offset=None):
    ts = T0 + timedelta(minutes=offset_min)
    reported = ts if reported_offset is None else T0 + timedelta(minutes=reported_offset)
    return {
        "ts": pd.Timestamp(ts), "city": "lyon", "station_id": station,
        "station_name": f"S{station}", "lat": 45.7, "lon": 4.8,
        "capacity": capacity, "mechanical": bikes, "ebike": 0, "bikes": bikes,
        "docks_free": docks, "disabled_bikes": disabled, "disabled_docks": None,
        "is_installed": True, "is_renting": renting, "is_returning": True,
        "last_reported": pd.Timestamp(reported),
    }


def frame(rows):
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


def test_staleness_rises_with_idle_time():
    rates = {("1", 8): 6.0}    # 6 rentals/hour = one every 10 minutes
    low = detect.staleness_score(5, "1", 8, rates)
    high = detect.staleness_score(120, "1", 8, rates)
    assert 0 <= low < high <= 1


def test_staleness_matches_the_poisson_formula():
    """1 - exp(-mu * t). At 6/hour for 60 minutes: 1 - e^-6."""
    rates = {("1", 8): 6.0}
    assert detect.staleness_score(60, "1", 8, rates) == pytest.approx(1 - math.exp(-6))


def test_staleness_is_zero_where_there_is_no_demand():
    """A station nobody uses is not suspicious just because nobody used it."""
    assert detect.staleness_score(600, "1", 3, {("1", 3): 0.0}) == 0.0
    assert detect.staleness_score(600, "unknown", 8, {}) == 0.0


def test_missing_station_hour_falls_back_to_the_station_mean():
    """
    A missing station-hour means 'we have no data for this hour', not 'zero
    demand' -- it must fall back to something informative, not silently
    read as unsuspicious.
    """
    rates = {("a", 8): 6.0, ("a", 9): 2.0}   # station mean = 4.0
    naive_zero = detect.staleness_score(60, "a", 14, {})
    fallback = detect.staleness_score(60, "a", 14, rates)   # hour 14 unseen
    assert fallback > naive_zero
    assert fallback == pytest.approx(1 - math.exp(-4.0))


def test_missing_station_falls_back_to_the_global_rate():
    rates = {("a", 8): 6.0, ("b", 9): 3.0}   # global mean = 4.5
    fallback = detect.staleness_score(60, "unseen_station", 8, rates)
    assert fallback == pytest.approx(1 - math.exp(-4.5))


def test_empty_rates_table_yields_zero_without_raising():
    assert detect.staleness_score(600, "anything", 8, {}) == 0.0


def test_a_genuine_zero_rate_is_trusted_over_the_station_mean():
    """
    The fallback must distinguish 'unknown' from 'known to be zero': an exact
    hit of 0.0 is a real measurement and must not be overridden by the
    station's other, nonzero hours.
    """
    rates = {("a", 8): 0.0, ("a", 9): 6.0}   # station has demand at 9, none at 8
    assert detect.staleness_score(600, "a", 8, rates) == 0.0


def test_dock_gap_is_capacity_minus_bikes_minus_free_docks():
    gaps = detect.dock_gap(frame([snap(0, 7, 10, capacity=20)]))
    assert gaps.iloc[0] == 3


def test_negative_gap_is_preserved_for_flagging_not_clipped():
    gaps = detect.dock_gap(frame([snap(0, 15, 10, capacity=20)]))
    assert gaps.iloc[0] == -5


def test_spells_measure_time_since_the_last_rental():
    events = rentals.infer_events(frame([
        snap(0, 7, 13), snap(10, 6, 14),      # rental at t=10
        snap(20, 6, 14), snap(30, 6, 14),     # idle since
    ]))
    out = detect.spells(events).set_index("station_id")
    assert out.loc["1", "idle_minutes"] == pytest.approx(20.0)


def test_a_station_that_just_rented_has_no_spell():
    events = rentals.infer_events(frame([snap(0, 7, 13), snap(10, 6, 14)]))
    out = detect.spells(events).set_index("station_id")
    assert out.loc["1", "idle_minutes"] == pytest.approx(0.0)


def test_ranking_puts_the_idle_busy_station_above_the_quiet_one():
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, 7, 13, station="busy_idle"))   # never rents
        rows.append(snap(m, 7, 13, station="quiet"))       # also never rents
    snaps = frame(rows)
    events = rentals.infer_events(snaps)
    rates = {("busy_idle", 8): 12.0, ("quiet", 8): 0.05}
    ranked = detect.rank_stations(snaps, events, rates)
    assert ranked.iloc[0]["station_id"] == "busy_idle"


def test_ranking_never_reads_the_disabled_labels():
    """
    The labels are the test set. If the scorer touches them the whole validation
    is meaningless, so prove the ranking is identical with them removed.
    """
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, 7, 13, station="a", disabled=9))
        rows.append(snap(m, 5, 15, station="b", disabled=0))
    snaps = frame(rows)
    events = rentals.infer_events(snaps)
    rates = {("a", 8): 6.0, ("b", 8): 6.0}
    with_labels = detect.rank_stations(snaps, events, rates)

    blinded = snaps.copy()
    blinded["disabled_bikes"] = pd.NA
    blinded["disabled_docks"] = pd.NA
    without = detect.rank_stations(blinded, events, rates)

    pd.testing.assert_frame_equal(
        with_labels.drop(columns=["flags"]).reset_index(drop=True),
        without.drop(columns=["flags"]).reset_index(drop=True))


def test_stations_below_min_bikes_are_excluded():
    """An empty station cannot be hiding a broken bike."""
    rows = [snap(m, 0, 20, station="empty") for m in range(0, 61, 10)]
    snaps = frame(rows)
    ranked = detect.rank_stations(snaps, rentals.infer_events(snaps),
                                  {("empty", 8): 6.0}, min_bikes=1)
    assert "empty" not in set(ranked["station_id"])


def test_weight_shifts_the_ranking_between_the_two_signals():
    rows = []
    for m in range(0, 61, 10):
        # gap_only: big dock gap, but nobody wants a bike here
        rows.append(snap(m, 4, 6, capacity=20, station="gap_only"))
        # stale_only: no gap at all, but busy and idle
        rows.append(snap(m, 8, 12, capacity=20, station="stale_only"))
    snaps = frame(rows)
    events = rentals.infer_events(snaps)
    rates = {("gap_only", 8): 0.01, ("stale_only", 8): 12.0}
    gap_heavy = detect.rank_stations(snaps, events, rates, weight_gap=1.0)
    stale_heavy = detect.rank_stations(snaps, events, rates, weight_gap=0.0)
    assert gap_heavy.iloc[0]["station_id"] == "gap_only"
    assert stale_heavy.iloc[0]["station_id"] == "stale_only"


def test_negative_gap_is_flagged_as_a_data_error():
    rows = [snap(m, 15, 10, capacity=20, station="bad") for m in range(0, 31, 10)]
    snaps = frame(rows)
    ranked = detect.rank_stations(snaps, rentals.infer_events(snaps),
                                  {("bad", 8): 6.0})
    assert "negative_gap" in ranked.set_index("station_id").loc["bad", "flags"]


def test_empty_input_returns_the_ranking_schema():
    out = detect.rank_stations(frame([]), rentals.infer_events(frame([])), {})
    assert list(out.columns) == list(detect.RANKING_COLUMNS)


def test_rank_exposes_turnover_scale():
    """rate_per_hour is mu; expected_rentals = mu * idle_hours is the staleness
    exponent, so the idle spell can be read against how busy the station is."""
    # bikes constant -> no rentals inferred -> idle spans the whole 60-min window
    snaps = frame([snap(0, bikes=5, docks=10, capacity=20, station="1"),
                   snap(60, bikes=5, docks=10, capacity=20, station="1")])
    events = rentals.infer_events(snaps)
    ranked = detect.rank_stations(snaps, events, {("1", 8): 6.0}, min_bikes=0)
    row = ranked.iloc[0]
    assert row["idle_minutes"] == pytest.approx(60.0)
    assert row["rate_per_hour"] == pytest.approx(6.0)
    assert row["expected_rentals"] == pytest.approx(6.0)        # 6/hr over 1h
    assert row["staleness"] == pytest.approx(1 - math.exp(-6))  # 1 - exp(-expected)


def test_turnover_is_zero_without_demand_data():
    snaps = frame([snap(0, bikes=5, docks=10, capacity=20, station="1"),
                   snap(60, bikes=5, docks=10, capacity=20, station="1")])
    events = rentals.infer_events(snaps)
    row = detect.rank_stations(snaps, events, {}, min_bikes=0).iloc[0]
    assert row["rate_per_hour"] == pytest.approx(0.0)
    assert row["expected_rentals"] == pytest.approx(0.0)
    assert row["staleness"] == pytest.approx(0.0)


def test_rank_stations_refuses_a_multi_city_frame():
    """
    station_id is unique only within a city -- 225 ids are shared between
    Paris and Lyon -- so a two-city frame would either raise inside the
    station_id-keyed idle_minutes lookup, or (worse) silently map one
    station's idle spell onto a different city's station of the same id.
    Same contract, and same spirit of message, as demand.rate_lookup's guard.
    """
    rows = [snap(m, 7, 13, station="1") for m in range(0, 21, 10)]
    paris_rows = []
    for row in rows:
        row = dict(row)
        row["city"] = "paris"
        paris_rows.append(row)
    snaps = frame(rows + paris_rows)
    events = rentals.infer_events(snaps)
    with pytest.raises(ValueError, match="one city"):
        detect.rank_stations(snaps, events, {("1", 8): 6.0})


def _series_snaps():
    # one station, gap grows over time: offset 0 gap=5, offset 30 gap=9
    return frame([
        snap(0, bikes=5, docks=10, capacity=20, station="1"),
        snap(30, bikes=1, docks=10, capacity=20, station="1"),
    ])


def test_certainty_frame_has_likelihood_and_broken_estimate():
    snaps = frame([snap(0, bikes=4, docks=10, capacity=20, station="1")])
    events = rentals.infer_events(snaps)
    cf = detect.certainty_frame(snaps, events, {}, weight_gap=1.0)
    assert set(["likelihood", "broken_estimate"]).issubset(cf.columns)
    row = cf.iloc[0]
    # gap = 20 - 4 - 10 = 6 -> gap_score saturates at 1.0 -> likelihood 1.0 (w=1)
    assert row["likelihood"] == pytest.approx(1.0)
    assert row["broken_estimate"] == 6
    assert 0.0 <= cf["likelihood"].min() and cf["likelihood"].max() <= 1.0


def test_certainty_frame_includes_every_station_even_with_zero_bikes():
    snaps = frame([snap(0, bikes=0, docks=18, capacity=20, station="empty")])
    cf = detect.certainty_frame(snaps, rentals.infer_events(snaps), {})
    assert "empty" in set(cf["station_id"]), "min_bikes=0: all stations are plotted"


def test_certainty_frame_likelihood_follows_the_weight():
    # a station with both a gap and demand-driven staleness
    snaps = frame([snap(0, bikes=3, docks=10, capacity=20, station="1"),
                   snap(120, bikes=3, docks=10, capacity=20, station="1")])
    events = rentals.infer_events(snaps)
    rates = {("1", 8): 12.0}
    gap_only = detect.certainty_frame(snaps, events, rates, weight_gap=1.0).iloc[0]
    stale_only = detect.certainty_frame(snaps, events, rates, weight_gap=0.0).iloc[0]
    assert gap_only["likelihood"] == pytest.approx(gap_only["gap_score"])
    assert stale_only["likelihood"] == pytest.approx(stale_only["staleness"])


def test_certainty_frame_as_of_uses_only_earlier_state():
    snaps = _series_snaps()
    events = rentals.infer_events(snaps)
    early = detect.certainty_frame(snaps, events, {}, as_of=T0).iloc[0]
    late = detect.certainty_frame(snaps, events, {},
                                  as_of=T0 + timedelta(minutes=30)).iloc[0]
    assert early["broken_estimate"] == 5   # gap at offset 0
    assert late["broken_estimate"] == 9    # gap at offset 30


def test_certainty_frame_empty_input_has_the_columns():
    cf = detect.certainty_frame(frame([]), rentals.infer_events(frame([])), {})
    assert list(cf.columns) == list(detect.CERTAINTY_COLUMNS)
    assert cf.empty


def test_gap_persistence_counts_the_trailing_run():
    # oldest poll has no gap (20-5-15=0); the last two do (20-5-10=5)
    snaps = frame([snap(0, bikes=5, docks=15, capacity=20, station="1"),
                   snap(1, bikes=5, docks=10, capacity=20, station="1"),
                   snap(2, bikes=6, docks=9, capacity=20, station="1")])
    pers = detect.gap_persistence(snaps)
    assert pers["1"] == 2


def test_gap_persistence_is_zero_when_latest_poll_has_no_gap():
    snaps = frame([snap(0, bikes=5, docks=10, capacity=20, station="1"),   # gap 5
                   snap(1, bikes=5, docks=15, capacity=20, station="1")])  # gap 0
    assert detect.gap_persistence(snaps)["1"] == 0


def test_certainty_frame_carries_persistence():
    snaps = frame([snap(0, bikes=5, docks=10, capacity=20, station="1"),
                   snap(1, bikes=5, docks=10, capacity=20, station="1")])
    cf = detect.certainty_frame(snaps, rentals.infer_events(snaps), {})
    assert "persistence" in cf.columns
    assert int(cf.iloc[0]["persistence"]) == 2


def test_certainty_frame_persistence_respects_as_of():
    snaps = frame([snap(0, bikes=5, docks=10, capacity=20, station="1"),
                   snap(1, bikes=5, docks=10, capacity=20, station="1"),
                   snap(2, bikes=5, docks=10, capacity=20, station="1")])
    cf = detect.certainty_frame(snaps, rentals.infer_events(snaps), {}, as_of=T0)
    assert int(cf.iloc[0]["persistence"]) == 1   # only the first poll is <= T0


def test_the_round_orders_by_absolute_gap_not_by_bikes_at_risk():
    """A full station with a small gap must not outrank a near-empty one with a
    large gap. Under gap_score x suspect_bikes it did: Lyon's backtest found
    fewer disabled bikes on the round that way than ordering by the gap."""
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, 50, 6, capacity=60, station="full"))     # gap 4
        rows.append(snap(m, 3, 7, capacity=30, station="drained"))   # gap 20
    snaps = frame(rows)
    ranked = detect.rank_stations(snaps, rentals.infer_events(snaps), {},
                                  weight_gap=1.0)
    assert ranked["station_id"].tolist() == ["drained", "full"]
    assert ranked["score"].tolist() == [20.0, 4.0]


def test_out_of_service_stations_go_after_every_renting_one():
    """A station that is not renting is not a mechanic's round stop in the same
    sense, and on Lyon such stations rarely hold a disabled bike. It stays in
    the frame, flagged, but below the renting stations."""
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, 3, 7, capacity=30, station="closed", renting=False))
        rows.append(snap(m, 7, 11, capacity=20, station="open"))      # gap 2
    snaps = frame(rows)
    ranked = detect.rank_stations(snaps, rentals.infer_events(snaps), {},
                                  weight_gap=1.0)
    assert ranked["station_id"].tolist() == ["open", "closed"]
    assert "not_renting" in ranked.iloc[1]["flags"]


def _certain(**columns):
    base = {"flags": ["", "", "", "not_renting"], "broken_estimate": [5, 4, 6, 9],
            "likelihood": [0.83, 0.67, 1.0, 1.0], "persistence": [3, 9, 2, 9]}
    base.update(columns)
    return pd.DataFrame(base)


def test_the_plain_rule_flags_enough_unaccounted_docks_held_long_enough():
    """At least 5 docks for at least 3 polls, and renting."""
    flagged = detect.flagged(_certain(), min_persist=3, min_docks=5)
    assert flagged.tolist() == [True, False, False, False]


def test_the_analyst_rule_flags_on_suspicion_instead():
    flagged = detect.flagged(_certain(), min_persist=2, confidence=0.6)
    assert flagged.tolist() == [True, True, True, False]


def test_a_flag_rule_needs_docks_or_a_suspicion_line():
    with pytest.raises(ValueError):
        detect.flagged(_certain(), min_persist=3)


def test_a_one_poll_spike_is_not_held():
    """Gaps 1, 1, 5 across minutes 0, 1, 2: holding >= 5 docks is only 1 poll."""
    snaps = frame([
        snap(0, bikes=10, docks=9, capacity=20, station="1"),
        snap(1, bikes=10, docks=9, capacity=20, station="1"),
        snap(2, bikes=10, docks=5, capacity=20, station="1"),
    ])
    ev = rentals.infer_events(snaps)
    assert detect.gap_runs(snaps, min_gap=5).loc["1", "persistence"] == 1
    cf = detect.certainty_frame(snaps, ev, {}, persist_gap=5)
    assert not detect.flagged(cf, 3, min_docks=5).any()


def test_a_collection_break_ends_the_run():
    """A gap of more than MAX_POLL_MINUTES between polls breaks the run."""
    snaps = frame([
        snap(0, bikes=4, docks=10, capacity=20, station="1"),
        snap(1, bikes=4, docks=10, capacity=20, station="1"),
        snap(2, bikes=4, docks=10, capacity=20, station="1"),
        snap(120, bikes=4, docks=10, capacity=20, station="1"),
        snap(121, bikes=4, docks=10, capacity=20, station="1"),
    ])
    runs = detect.gap_runs(snaps, min_gap=5)
    assert runs.loc["1", "persistence"] == 2
    assert runs.loc["1", "held_since"] == pd.Timestamp(T0 + timedelta(minutes=120))


def test_held_since_is_the_first_poll_of_the_run():
    snaps = frame([
        snap(0, bikes=10, docks=10, capacity=20, station="1"),   # gap 0
        snap(1, bikes=10, docks=5, capacity=20, station="1"),    # gap 5
        snap(2, bikes=10, docks=5, capacity=20, station="1"),    # gap 5
        snap(3, bikes=10, docks=5, capacity=20, station="1"),    # gap 5
        snap(3, bikes=10, docks=10, capacity=20, station="2"),   # clean latest poll
    ])
    runs = detect.gap_runs(snaps, min_gap=5)
    assert runs.loc["1", "persistence"] == 3
    assert runs.loc["1", "held_since"] == pd.Timestamp(T0 + timedelta(minutes=1))
    assert runs.loc["2", "persistence"] == 0
    assert pd.isna(runs.loc["2", "held_since"])


def test_a_dark_station_is_marked_and_never_flagged():
    """A renting station reporting 0 bikes and 0 free docks with capacity > 0
    is marked dark and never flagged as broken bikes."""
    snaps = frame([
        snap(m, bikes=0, docks=0, capacity=20, station="dark", renting=True)
        for m in (0, 1, 2)
    ])
    cf = detect.certainty_frame(snaps, rentals.infer_events(snaps), {}, persist_gap=5)
    assert "dark" in cf.iloc[0]["flags"]
    assert bool(detect.is_dark(cf).iloc[0]) is True
    assert bool(detect.is_out_of_service(cf).iloc[0]) is True
    assert bool(detect.flagged(cf, 3, min_docks=5).iloc[0]) is False


def test_a_zero_bike_station_with_free_docks_can_be_flagged():
    """0 bikes with free docks is NOT dark: a drained station with dead docks
    still gets flagged."""
    snaps = frame([
        snap(m, bikes=0, docks=10, capacity=20, station="drained", renting=True)
        for m in (0, 1, 2)
    ])
    cf = detect.certainty_frame(snaps, rentals.infer_events(snaps), {}, persist_gap=5)
    assert bool(detect.is_dark(cf).iloc[0]) is False
    assert bool(detect.flagged(cf, 3, min_docks=5).iloc[0]) is True


def test_dispatch_round_orders_by_unaccounted_docks_then_likelihood():
    cf = pd.DataFrame({
        "station_id": [
            "s_tie_b", "s_tie_a", "s_6_low", "s_big", "s_low_docks",
            "s_dark", "s_closed", "s_short",
        ],
        "flags": ["", "", "", "", "", "dark", "not_renting", ""],
        "broken_estimate": [6, 6, 6, 10, 5, 20, 20, 15],
        "likelihood": [0.9, 0.9, 0.7, 0.5, 1.0, 1.0, 1.0, 1.0],
        "persistence": [4, 4, 4, 4, 4, 4, 4, 2],
    })
    out = detect.dispatch_round(cf, min_persist=3, min_docks=5)
    assert out["station_id"].tolist() == [
        "s_big", "s_tie_a", "s_tie_b", "s_6_low", "s_low_docks",
    ]


def test_dispatch_round_orders_by_likelihood_in_analyst_mode():
    cf = pd.DataFrame({
        "station_id": [
            "s_big_low", "s_small_high", "s_tie_b", "s_tie_a",
            "s_same_l_small", "s_dark", "s_below",
        ],
        "flags": ["", "", "", "", "", "dark", ""],
        "broken_estimate": [12, 5, 7, 7, 4, 20, 10],
        "likelihood": [0.7, 0.95, 0.85, 0.85, 0.85, 1.0, 0.5],
        "persistence": [4, 4, 4, 4, 4, 4, 4],
    })
    out = detect.dispatch_round(cf, min_persist=3, confidence=0.6)
    assert out["station_id"].tolist() == [
        "s_small_high", "s_tie_a", "s_tie_b", "s_same_l_small", "s_big_low",
    ]


def test_meets_absorbs_float_noise():
    assert detect.meets(0.5999999999999999, 0.6)
    assert not detect.meets(0.59, 0.6)


def test_ranking_ties_do_not_depend_on_row_order():
    rows = [
        snap(0, bikes=5, docks=10, capacity=20, station="b"),
        snap(0, bikes=5, docks=10, capacity=20, station="a"),
    ]
    forward = frame(rows)
    reversed_frame = frame(list(reversed(rows)))
    r_fwd = detect.rank_stations(forward, rentals.infer_events(forward), {}, weight_gap=1.0)
    r_rev = detect.rank_stations(reversed_frame, rentals.infer_events(reversed_frame), {}, weight_gap=1.0)
    assert r_fwd["station_id"].tolist() == ["a", "b"]
    assert r_rev["station_id"].tolist() == ["a", "b"]
