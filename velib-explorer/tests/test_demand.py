from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from velib import demand, rentals

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def events(rows, city="lyon"):
    """rows: (station, hour, minutes, rentals, bikes_start, kind), optionally
    followed by (ebike_rentals, ebike_start); the rest are mechanical."""
    recs = []
    for row in rows:
        station, hour, minutes, n, bikes, kind = row[:6]
        e_rent, e_start = row[6:8] if len(row) > 6 else (0, 0)
        start = T0.replace(hour=hour)
        recs.append({
            "station_id": station, "city": city,
            "t_start": pd.Timestamp(start),
            "t_end": pd.Timestamp(start + timedelta(minutes=minutes)),
            "minutes": float(minutes), "rentals": n, "returns": 0, "kind": kind,
            "bikes_start": bikes, "mechanical_start": bikes - e_start,
            "ebike_start": e_start,
            "rentals_mechanical": n - e_rent, "rentals_ebike": e_rent,
        })
    return pd.DataFrame(recs, columns=list(rentals.EVENT_COLUMNS))


def test_rate_is_rentals_per_hour_of_exposure():
    # 2 rentals over 60 minutes at station A hour 8 -> 2/hour
    rows = [("A", 8, 30, 1, 5, "clean"), ("A", 8, 30, 1, 5, "clean")]
    rates = demand.estimate_rates(events(rows), alpha=0.0)
    row = rates.set_index(["station_id", "hour"]).loc[("A", 8)]
    assert row["exposure_hours"] == pytest.approx(1.0)
    assert row["raw_rate"] == pytest.approx(2.0)


def test_exposure_excludes_intervals_with_no_bikes():
    """
    You cannot rent from an empty station, so an empty interval is not evidence
    of low demand. Counting it censors the rate downward exactly at the stations
    that run dry, which are the ones the detector cares about.
    """
    rows = [("A", 8, 60, 1, 5, "clean"), ("A", 8, 60, 0, 0, "clean")]
    rates = demand.estimate_rates(events(rows), alpha=0.0)
    row = rates.set_index(["station_id", "hour"]).loc[("A", 8)]
    assert row["exposure_hours"] == pytest.approx(1.0), "the empty hour is not exposure"
    assert row["raw_rate"] == pytest.approx(1.0)


def test_exposure_excludes_ambiguous_intervals():
    rows = [("A", 8, 60, 1, 5, "clean"), ("A", 8, 60, 0, 5, "ambiguous")]
    rates = demand.estimate_rates(events(rows), alpha=0.0)
    assert rates.set_index(["station_id", "hour"]).loc[("A", 8), "exposure_hours"] \
        == pytest.approx(1.0)


def test_exposure_excludes_stale_intervals():
    rows = [("A", 8, 60, 1, 5, "clean"), ("A", 8, 60, 0, 5, "stale")]
    rates = demand.estimate_rates(events(rows), alpha=0.0)
    assert rates.set_index(["station_id", "hour"]).loc[("A", 8), "exposure_hours"] \
        == pytest.approx(1.0)


def test_shrinkage_pulls_a_thin_estimate_toward_the_network_mean():
    """
    One rental in six minutes is 10/hour raw, which is noise, not demand.
    With shrinkage it must land far below the raw value.

    Note: the brief's literal Busy rate (10 rentals/60min = 10/hour) makes the
    network mean coincide exactly with Thin's own 10/hour raw rate, so the
    Gamma-Poisson posterior mean algebraically collapses to the raw rate for
    both stations (rate = raw when mean == raw, regardless of alpha) and the
    "must shrink" assertion can never hold. Busy's rate is changed to 2/hour
    here so the network mean differs from Thin's apparent rate, which is what
    the test is actually meant to exercise.
    """
    rows = [("Busy", 8, 60, 2, 5, "clean")] * 10 + [("Thin", 8, 6, 1, 5, "clean")]
    rates = demand.estimate_rates(events(rows), alpha=5.0).set_index(
        ["station_id", "hour"])
    thin = rates.loc[("Thin", 8)]
    assert thin["raw_rate"] == pytest.approx(10.0)
    assert thin["rate"] < 10.0
    busy = rates.loc[("Busy", 8)]
    assert abs(busy["rate"] - busy["raw_rate"]) < abs(thin["rate"] - thin["raw_rate"]), \
        "a well-observed station should barely move"


def test_alpha_zero_disables_shrinkage():
    rows = [("A", 8, 6, 1, 5, "clean")]
    rates = demand.estimate_rates(events(rows), alpha=0.0)
    assert rates.iloc[0]["rate"] == pytest.approx(rates.iloc[0]["raw_rate"])


def test_hours_are_kept_separate():
    rows = [("A", 8, 60, 6, 5, "clean"), ("A", 3, 60, 0, 5, "clean")]
    rates = demand.estimate_rates(events(rows), alpha=0.0).set_index(
        ["station_id", "hour"])
    assert rates.loc[("A", 8), "raw_rate"] == pytest.approx(6.0)
    assert rates.loc[("A", 3), "raw_rate"] == pytest.approx(0.0)


def test_global_rate_is_total_rentals_over_total_exposure():
    rows = [("A", 8, 60, 2, 5, "clean"), ("B", 8, 60, 4, 5, "clean")]
    assert demand.global_rate(events(rows)) == pytest.approx(3.0)


def test_global_rate_of_nothing_is_zero_not_nan():
    assert demand.global_rate(events([])) == 0.0


def test_lookup_returns_a_usable_default_for_unseen_station_hours():
    rows = [("A", 8, 60, 2, 5, "clean")]
    lookup = demand.rate_lookup(demand.estimate_rates(events(rows)))
    assert ("A", 8) in lookup
    assert lookup.get(("Z", 4), 0.0) == 0.0


def test_same_station_id_in_two_cities_is_not_merged():
    """
    Station ids are unique only within a city: 225 ids are shared between
    Paris and Lyon. Grouping on station_id alone would silently pool two
    unrelated stations' rentals into one row. A test that would pass against
    station_id-only grouping is not a regression test for this.
    """
    paris_rows = events([("42", 8, 60, 1, 5, "clean")], city="paris")
    lyon_rows = events([("42", 8, 60, 9, 5, "clean")], city="lyon")
    both = pd.concat([paris_rows, lyon_rows], ignore_index=True)

    rates = demand.estimate_rates(both, alpha=0.0)
    assert len(rates) == 2

    indexed = rates.set_index(["city", "station_id", "hour"])
    assert indexed.loc[("paris", "42", 8), "raw_rate"] == pytest.approx(1.0)
    assert indexed.loc[("lyon", "42", 8), "raw_rate"] == pytest.approx(9.0)


def test_rate_lookup_rejects_a_multi_city_table():
    paris_rows = events([("42", 8, 60, 1, 5, "clean")], city="paris")
    lyon_rows = events([("42", 8, 60, 9, 5, "clean")], city="lyon")
    both = pd.concat([paris_rows, lyon_rows], ignore_index=True)
    rates = demand.estimate_rates(both, alpha=0.0)

    with pytest.raises(ValueError):
        demand.rate_lookup(rates)


def test_a_stations_last_two_bikes_cannot_hold_its_rate_down():
    """K2. Renters take bikes at 6 an hour while the station holds at least 3;
    then its last two (broken) bikes sit unrented for as long again. Counting
    that spell as exposure halves the rate, which is the effect the detector
    looks for. Above the threshold, the rate is what it was while full."""
    rows = [("A", 8, 10, 1, 5, "clean")] * 6 + [("A", 8, 60, 0, 2, "clean")]
    everything = demand.estimate_rates(events(rows), alpha=0.0)
    above = demand.estimate_rates(events(rows), alpha=0.0, min_bikes=3)
    assert everything.set_index("station_id").loc["A", "rate"] < 6.0
    assert above.set_index("station_id").loc["A", "rate"] == pytest.approx(6.0)


def test_ebike_rate_counts_only_ebike_rentals_over_ebike_exposure():
    # 30 min with e-bikes on the dock and 1 e-bike rental; 30 min with none.
    rows = [("A", 8, 30, 2, 5, "clean", 1, 2), ("A", 8, 30, 1, 5, "clean", 0, 0)]
    rates = demand.estimate_rates(events(rows), alpha=0.0, bike_type="ebike")
    row = rates.set_index("station_id").loc["A"]
    assert row["exposure_hours"] == pytest.approx(0.5)
    assert row["rate"] == pytest.approx(2.0)


def test_thin_stations_shrink_toward_their_neighbours_not_the_network():
    """A station with little exposure borrows from stations within 400 m in the
    same hour, not from the whole network."""
    rows = ([("A", 8, 6, 0, 5, "clean")]
            + [("B", 8, 60, 10, 5, "clean")] * 4
            + [("C", 8, 60, 0, 5, "clean")] * 20)
    stations = pd.DataFrame({"station_id": ["A", "B", "C"],
                             "lat": [45.7600, 45.7620, 45.8100],
                             "lon": [4.8300, 4.8300, 4.8300]})
    network = demand.estimate_rates(events(rows), alpha=5.0)
    local = demand.estimate_rates(events(rows), alpha=5.0, stations=stations)
    a_network = network.set_index("station_id").loc["A", "rate"]
    a_local = local.set_index("station_id").loc["A", "rate"]
    assert a_local > a_network
    network_mean = 40 / (0.1 + 4 + 20)
    prior = (40 + 5.0 * network_mean) / (4 + 5.0)
    assert a_local == pytest.approx((0 + 5.0 * prior) / (0.1 + 5.0))


def test_a_station_with_no_neighbours_falls_back_to_the_network_mean():
    rows = [("A", 8, 6, 0, 5, "clean")] + [("C", 8, 60, 3, 5, "clean")]
    stations = pd.DataFrame({"station_id": ["A", "C"],
                             "lat": [45.76, 45.81], "lon": [4.83, 4.83]})
    plain = demand.estimate_rates(events(rows), alpha=5.0)
    local = demand.estimate_rates(events(rows), alpha=5.0, stations=stations)
    assert local.set_index("station_id").loc["A", "rate"] == pytest.approx(
        plain.set_index("station_id").loc["A", "rate"])


def test_a_neighbour_seen_for_a_minute_cannot_set_a_wild_prior():
    """The neighbour pool is itself shrunk toward the network mean, so two
    rentals in one minute next door do not make a 120-an-hour prior."""
    rows = ([("A", 8, 6, 0, 5, "clean"), ("B", 8, 1, 2, 5, "clean")]
            + [("C", 8, 60, 3, 5, "clean")] * 10)
    stations = pd.DataFrame({"station_id": ["A", "B", "C"],
                             "lat": [45.7600, 45.7620, 45.8100],
                             "lon": [4.83, 4.83, 4.83]})
    local = demand.estimate_rates(events(rows), alpha=5.0, stations=stations)
    assert local.set_index("station_id").loc["A", "rate"] < 10.0
