from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from velib import config, feeds, geo, rebalance, rentals

T0 = datetime(2026, 10, 1, 6, 0, tzinfo=timezone.utc)      # 08:00 in Paris
# Inside the 3e arrondissement.
LAT, LON = 48.8630, 2.3590


def snap(offset_min, bikes, docks, station="1", capacity=10, renting=True,
         lat=LAT, lon=LON, name=None):
    ts = T0 + timedelta(minutes=offset_min)
    return {
        "ts": pd.Timestamp(ts), "city": "paris", "station_id": station,
        "station_name": name or f"Station {station}", "lat": lat, "lon": lon,
        "capacity": capacity, "mechanical": bikes, "ebike": 0,
        "bikes": bikes, "docks_free": docks,
        "disabled_bikes": 0, "disabled_docks": 0,
        "is_installed": True, "is_renting": renting, "is_returning": True,
        "last_reported": pd.Timestamp(ts),
    }


def frame(rows):
    out = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    for column in ("capacity", "mechanical", "ebike", "bikes", "docks_free",
                   "disabled_bikes", "disabled_docks"):
        out[column] = out[column].astype("Int32")
    return out


def series(states, station="1", start=0, **kwargs):
    """One poll a minute. 'e' empty, 'f' full, '.' neither, 'x' not renting."""
    rows = []
    for i, state in enumerate(states):
        bikes, docks = {"e": (0, 10), "f": (10, 0), ".": (5, 5), "x": (0, 10)}[state]
        rows.append(snap(start + i, bikes, docks, station=station,
                         renting=state != "x", **kwargs))
    return rows


# --------------------------------------------------------------- flags ---- #

def test_each_poll_counts_for_the_time_until_the_next_one():
    flagged = rebalance.flag(frame(series("..e")))
    assert list(flagged["minutes"]) == pytest.approx([1.0, 1.0, 1.0])


def test_a_long_silence_is_capped_not_credited_to_the_state_before_it():
    rows = series("e") + series(".", start=60)
    flagged = rebalance.flag(frame(rows))
    assert flagged["minutes"].iloc[0] == pytest.approx(config.MAX_POLL_MINUTES)


def test_a_station_not_renting_is_neither_empty_nor_full():
    flagged = rebalance.flag(frame(series("x")))
    assert not flagged["renting"].iloc[0]
    assert not flagged["empty"].iloc[0]
    assert not flagged["full"].iloc[0]


def test_empty_is_no_bikes_and_full_is_no_free_docks():
    flagged = rebalance.flag(frame(series("ef.")))
    assert list(flagged["empty"]) == [True, False, False]
    assert list(flagged["full"]) == [False, True, False]


# ------------------------------------------------------------- by hour ---- #

def test_hourly_shares_are_of_renting_time_only():
    rows = series("eeff....xx")   # 8 renting minutes: 2 empty, 2 full
    hourly = rebalance.by_hour(rebalance.flag(frame(rows)))
    row = hourly.loc[8]
    assert row["empty_pct"] == pytest.approx(25.0)
    assert row["full_pct"] == pytest.approx(25.0)
    assert row["minutes"] == pytest.approx(8.0)


def test_hours_without_data_are_absent():
    hourly = rebalance.by_hour(rebalance.flag(frame(series("...."))))
    assert list(hourly.index) == [8]


# -------------------------------------------------------------- spells ---- #

def test_a_spell_is_a_run_of_consecutive_polls_in_one_state():
    spells = rebalance.spells(rebalance.flag(frame(series(".eee..ff."))))
    assert list(spells["state"]) == ["empty", "full"]
    assert list(spells["minutes"]) == pytest.approx([3.0, 2.0])


def test_not_renting_breaks_a_spell():
    spells = rebalance.spells(rebalance.flag(frame(series("eexee"))))
    assert list(spells["minutes"]) == pytest.approx([2.0, 2.0])


def test_spells_do_not_run_across_stations():
    rows = series("ee", station="1") + series("ee", station="2")
    spells = rebalance.spells(rebalance.flag(frame(rows)))
    assert sorted(spells["station_id"]) == ["1", "2"]


def test_a_collection_break_ends_a_spell():
    rows = series("eee", start=0) + series("ee", start=360)
    spells = rebalance.spells(rebalance.flag(frame(rows)))
    first_spell = 1 + 1 + config.MAX_POLL_MINUTES
    assert list(spells["state"]) == [rebalance.EMPTY, rebalance.EMPTY]
    assert list(spells["minutes"]) == pytest.approx([first_spell, 2.0])
    assert spells["minutes"].max() < first_spell + 2.0


# ------------------------------------------------------------ stations ---- #

def test_station_table_ranks_by_time_empty_or_full():
    rows = (series("e.........", station="calm")
            + series("eeeeeff...", station="bad"))
    table = rebalance.station_table(rebalance.flag(frame(rows)))
    assert list(table["station_id"]) == ["bad", "calm"]
    bad = table.iloc[0]
    assert bad["empty_pct"] == pytest.approx(50.0)
    assert bad["full_pct"] == pytest.approx(20.0)
    assert bad["either_pct"] == pytest.approx(70.0)
    assert bad["empty_spell"] == pytest.approx(5.0)
    assert bad["full_spell"] == pytest.approx(2.0)
    assert bad["arrondissement"] == "3e"


def test_station_table_keeps_each_stations_longest_spell():
    """Two empty spells of 2 and 4 minutes: the mean is 3, the longest 4."""
    table = rebalance.station_table(rebalance.flag(frame(series("ee.eeee.ff."))))
    row = table.iloc[0]
    assert row["empty_spell"] == pytest.approx(3.0)
    assert row["longest_empty"] == pytest.approx(4.0)
    assert row["longest_full"] == pytest.approx(2.0)


def test_station_table_finds_the_hour_with_most_empty_and_full_minutes():
    rows = series("e" * 5, start=0) + series("e" * 20, start=60) + series("f" * 3, start=120)
    table = rebalance.station_table(rebalance.flag(frame(rows)))
    assert table.iloc[0]["empty_hour"] == 9
    assert table.iloc[0]["full_hour"] == 10


def test_a_station_never_full_has_no_full_hour_or_spell():
    table = rebalance.station_table(rebalance.flag(frame(series("ee.."))))
    assert pd.isna(table.iloc[0]["full_hour"])
    assert pd.isna(table.iloc[0]["full_spell"])


# ------------------------------------------------------------ net flow ---- #

def test_net_flow_is_returns_minus_rentals_by_arrondissement_and_hour():
    # 3e: two rentals at 08:0x. 11e: one return.
    rows = [snap(0, 5, 5), snap(1, 4, 6), snap(2, 3, 7),
            snap(0, 5, 5, station="b", lat=48.8590, lon=2.3790),
            snap(1, 6, 4, station="b", lat=48.8590, lon=2.3790)]
    snaps = frame(rows)
    events = rentals.infer_events(snaps)
    flow = rebalance.net_flow(events, snaps)
    assert flow.loc["3e", 8] == pytest.approx(-2.0)
    assert flow.loc["11e", 8] == pytest.approx(1.0)


def test_net_flow_is_a_daily_average_over_the_days_each_hour_was_seen():
    day = 24 * 60
    rows = [snap(0, 5, 5), snap(1, 4, 6),            # day 1: one rental
            snap(day, 5, 5), snap(day + 1, 5, 5)]    # day 2: none
    snaps = frame(rows)
    flow = rebalance.net_flow(rentals.infer_events(snaps), snaps)
    assert flow.loc["3e", 8] == pytest.approx(-0.5)


def test_net_flow_orders_arrondissements_by_number():
    rows = [snap(0, 5, 5, station="b", lat=48.8590, lon=2.3790),
            snap(1, 4, 6, station="b", lat=48.8590, lon=2.3790),
            snap(0, 5, 5), snap(1, 4, 6)]
    snaps = frame(rows)
    flow = rebalance.net_flow(rentals.infer_events(snaps), snaps)
    assert list(flow.index) == ["3e", "11e"]
    assert geo.arrondissement_of([LAT], [LON])[0] == 3


# ------------------------------------------------------------- summary ---- #

def test_summary_gives_overall_shares_and_the_worst_hour():
    rows = series("..........", start=0) + series("eeeee.....", station="2", start=60)
    flagged = rebalance.flag(frame(rows))
    summary = rebalance.summary(flagged, rebalance.by_hour(flagged))
    assert summary["empty_pct"] == pytest.approx(25.0)
    assert summary["full_pct"] == pytest.approx(0.0)
    assert summary["worst_hour"] == 9
    assert summary["worst_pct"] == pytest.approx(50.0)


# ---------------------------------------------------------------- page ---- #

def test_the_rebalancing_page_renders():
    app = AppTest.from_file(str(config.APP_ROOT / "views" / "rebalancing.py"))
    app.run(timeout=120)
    assert not app.exception
