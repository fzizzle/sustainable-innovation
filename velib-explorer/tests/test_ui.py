import pytest

from velib.ui import default_min_obs


def test_floor_scales_with_the_length_of_the_dataset():
    assert default_min_obs(4227) == 1056   # Dec 2025: a quarter of 15 days
    assert default_min_obs(7866) == 1966   # 2020-21 archive


def test_short_dataset_keeps_a_usable_floor():
    """
    The live log had 4 snapshots. A fixed floor of 1000 left 0 of 1,440 stations
    visible, making the whole dataset look empty.
    """
    assert default_min_obs(4) == 1
    assert default_min_obs(40) == 10


def test_empty_dataset_does_not_crash():
    assert default_min_obs(0) == 0


def test_coverage_is_a_share_of_the_period():
    from velib.ui import coverage_pct
    assert coverage_pct(4227, 4227) == 100.0
    assert coverage_pct(1056, 4227) == pytest.approx(24.98, abs=0.01)
    assert coverage_pct(3, 4227) == pytest.approx(0.07, abs=0.01)


def test_coverage_handles_an_empty_dataset():
    import math
    from velib.ui import coverage_pct
    assert math.isnan(coverage_pct(0, 0))


import pandas as pd

from velib import config, feeds, poller, themes, ui


def _snap_row(ts, station_id, lat, lon):
    return {
        "ts": pd.Timestamp(ts), "city": "paris", "station_id": station_id,
        "station_name": f"S{station_id}", "lat": lat, "lon": lon,
        "capacity": 20, "mechanical": 5, "ebike": 0, "bikes": 5, "docks_free": 10,
        "disabled_bikes": None, "disabled_docks": None,
        "is_installed": True, "is_renting": True, "is_returning": True,
        "last_reported": pd.Timestamp(ts),
    }


def test_snapshot_mtime_is_zero_for_a_missing_city(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    assert ui.snapshot_mtime("paris") == 0.0


def test_snapshot_mtime_reflects_written_files(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    frame = pd.DataFrame([_snap_row("2026-10-01T08:00+02:00", "1", 48.863, 2.343)],
                         columns=list(feeds.SNAPSHOT_COLUMNS))
    poller.append_snapshot(frame)
    assert ui.snapshot_mtime("paris") > 0.0


def test_load_focus_data_clips_to_the_box(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    frame = pd.DataFrame([
        _snap_row("2026-10-01T08:00+02:00", "inside", 48.8636, 2.3426),   # Les Halles
        _snap_row("2026-10-01T08:00+02:00", "outside", 48.847, 2.33),     # south, out
    ], columns=list(feeds.SNAPSHOT_COLUMNS))
    poller.append_snapshot(frame)
    focus = (48.860, 48.872, 2.338, 2.356)
    snaps, events, rates = ui._load_focus_data("paris", focus)
    assert set(snaps["station_id"]) == {"inside"}


from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)


def _fresh(seconds):
    return ui.freshness(pd.Timestamp(NOW - timedelta(seconds=seconds)), NOW)


def test_data_polled_a_moment_ago_is_live():
    assert _fresh(40) == ("live", "Live · 40 s ago")


def test_data_a_few_minutes_late_is_delayed():
    assert _fresh(12 * 60) == ("delayed", "Delayed · last poll 12 min ago")


def test_old_data_says_it_is_not_live_and_how_old_it_is():
    """The review's case: a poll of 4 Oct read on 5 Nov."""
    state, text = ui.freshness(pd.Timestamp("2026-10-04 19:10", tz="UTC"),
                               pd.Timestamp("2026-11-05 10:00", tz="UTC"))
    assert state == "stale"
    assert text == "Not live · last poll 32 days ago"


def test_no_data_is_not_live():
    assert ui.freshness(None, NOW) == ("stale", "Not live · nothing collected")


def test_the_badge_is_escaped_and_carries_its_state():
    html = ui.freshness_badge_html("stale", "Not live <now>")
    assert 'class="vfresh vfresh-stale"' in html and "&lt;now&gt;" in html


def test_the_page_header_can_carry_the_badge():
    html = ui.page_header_html("Rebalancing", scope="Paris", badge=("live", "Live · 5 s ago"))
    assert "vfresh-live" in html and "Paris" in html and "Rebalancing" in html


def _ramp():
    """The active theme's heat stops as [r, g, b] lists: calm, caution, fault."""
    return [list(themes.rgb(colour)) for colour in themes.heat_stops(ui.theme())]


def test_heat_ramp_runs_calm_to_caution_to_fault():
    calm, caution, fault = _ramp()
    colours = ui.heat_columns(pd.Series([0.0, 0.5, 1.0]))
    assert colours.loc[0].tolist() == calm
    assert colours.loc[1].tolist() == caution
    assert colours.loc[2].tolist() == fault


def test_heat_ramp_blends_between_its_stops():
    """Checked against the app's theme, so the arithmetic meets real numbers."""
    colours = ui.heat_columns(pd.Series([0.0, 0.25, 1.0]))
    assert colours.loc[0].tolist() == [94, 156, 108]
    assert colours.loc[1].tolist() == [135, 139, 61]     # halfway calm -> caution
    assert colours.loc[2].tolist() == [199, 55, 47]


def test_heat_ramp_clamps_and_draws_a_missing_score_as_healthy():
    """A NaN share used to crash the map layer's int cast."""
    colours = ui.heat_columns(
        pd.Series([-1.0, 2.0, float("nan")], index=["low", "high", "none"]))
    calm, _caution, fault = _ramp()
    assert colours.loc["low"].tolist() == calm
    assert colours.loc["high"].tolist() == fault
    assert colours.loc["none"].tolist() == calm


def test_heat_columns_assign_straight_onto_a_frame():
    frame = pd.DataFrame({"share": [0.0, 1.0]}, index=[7, 9])
    frame[["r", "g", "b"]] = ui.heat_columns(frame["share"])
    assert frame.loc[9, ["r", "g", "b"]].tolist() == _ramp()[2]


def test_charts_and_legend_use_the_same_ramp_as_the_maps():
    stops = themes.heat_stops(ui.theme())
    assert [colour for _, colour in ui.heat_scale()] == list(stops)
    html = ui.heat_legend_html("0%", "17.5% or worse", "empty rate")
    for stop in stops:
        assert stop in html
    for label in ("0%", "17.5% or worse", "empty rate"):
        assert label in html


def test_every_dataset_has_a_colour_keyed_by_its_chart_label():
    assert set(ui.source_color_map()) == set(ui.SOURCE_LABELS.values())


def test_rate_columns_share_one_scale_and_follow_the_chart_colours():
    frame = pd.DataFrame({"Empty %": [2.0, 6.0], "Full %": [8.5, 1.0]})
    columns = ui.rate_columns(frame)
    assert columns["Empty %"]["type_config"]["max_value"] == 8.5
    assert columns["Full %"]["type_config"]["max_value"] == 8.5
    assert columns["Empty %"]["type_config"]["color"] == ui.theme().caution
    assert columns["Full %"]["type_config"]["color"] == ui.theme().note


def test_bar_column_keeps_a_usable_scale_for_an_empty_or_all_zero_column():
    assert ui.bar_column("Score", float("nan"))["type_config"]["max_value"] == 1.0
    assert ui.bar_column("Score", 0)["type_config"]["max_value"] == 1.0


def _tip_row(**over):
    row = {"station_name": "Montmartre - Etienne Marcel", "flags": "",
           "is_flagged": True, "pct": 81, "bikes": 12, "capacity": 16, "gap": 4,
           "broken_estimate": 4, "persistence": 119, "idle_min": 33,
           "rate_per_hour": 5.3, "expected_rentals": 2.9,
           "day_rentals": 37,
           "day_since": pd.Timestamp("2026-10-01T08:02+02:00")}
    row.update(over)
    return row


def test_tooltip_accounts_for_every_dock_and_names_the_missing_ones():
    """16 docks = 12 bikes + 0 free + 4 the feed does not account for. The
    last line must say what those 4 are, not just 'unrentable'."""
    html = ui.live_tooltip_html(_tip_row())
    assert "16 docks" in html
    for count, label in ((12, "bikes available"), (0, "free docks"),
                         (4, "unaccounted")):
        assert f">{count}</td><td style=\"color:{ui.theme().text}\">{label}" in html
    assert "broken or not reporting" in html
    assert "Flagged" in html and "81%" in html


def test_tooltip_explains_the_suspicion_in_labelled_rows():
    html = ui.live_tooltip_html(_tip_row())
    assert "119 polls" in html
    assert "33 min ago" in html
    assert "2.9 expected" in html and "5.3/hr" in html


def test_tooltip_for_a_station_below_the_bar_is_not_called_flagged():
    html = ui.live_tooltip_html(_tip_row(is_flagged=False, pct=40))
    assert "Flagged" not in html
    assert "Not flagged" in html


def test_tooltip_for_an_out_of_service_station_drops_the_suspicion_rows():
    html = ui.live_tooltip_html(_tip_row(flags="not_renting", is_flagged=False))
    assert "Out of service" in html
    assert '<div style="display:none">' in html      # the signals section
    assert "unaccounted" in html


def test_a_dark_station_reads_as_out_of_service_on_hover():
    fields = ui.live_tooltip_fields(
        _tip_row(flags="dark", is_flagged=False, bikes=0, gap=16, broken_estimate=16))
    assert fields["tip_status"] == "Out of service (station dark)"
    assert fields["tip_color"] == ui.theme().muted
    assert fields["tip_signals_display"] == "none"


def test_a_closed_dark_station_reads_as_not_renting():
    fields = ui.live_tooltip_fields(
        _tip_row(flags="not_renting,dark", is_flagged=False, bikes=0, gap=16,
                 broken_estimate=16))
    assert fields["tip_status"] == "Out of service (not renting)"
    assert fields["tip_color"] == ui.theme().muted
    assert fields["tip_signals_display"] == "none"


def test_tooltip_does_not_invent_free_docks_when_the_feed_over_counts():
    """bikes + free docks > capacity (a negative gap): nothing is unaccounted
    for, and the free-dock figure is what the feed implies, not clamped."""
    html = ui.live_tooltip_html(_tip_row(bikes=10, capacity=16, gap=-2,
                                         broken_estimate=0, flags="negative_gap"))
    assert f'>8</td><td style="color:{ui.theme().text}">free docks' in html
    assert f'>0</td><td style="color:{ui.theme().text}">unaccounted' in html
    assert '<div style="display:block;' in html      # the over-capacity note


def test_tooltip_escapes_the_station_name():
    html = ui.live_tooltip_html(_tip_row(station_name="A <b> & B"))
    assert "A &lt;b&gt; &amp; B" in html


def test_tooltip_values_are_plain_text_and_the_template_knows_them_all():
    """Streamlit HTML-escapes every value it substitutes into the tooltip
    template, so markup in a value shows up as literal tags on the map. All
    markup belongs in the template; every placeholder must be a known column."""
    import re
    fields = ui.live_tooltip_fields(_tip_row())
    assert list(fields.index) == list(ui.LIVE_TOOLTIP_FIELDS)
    for name, value in fields.items():
        assert isinstance(value, str) and "<" not in value and ">" not in value, name
    placeholders = set(re.findall(r"{(.*?)}", ui.live_tooltip_template()))
    assert placeholders == set(ui.LIVE_TOOLTIP_FIELDS) | {"station_name", "capacity", "bikes"}


def test_tooltip_hides_rather_than_omits_the_optional_sections():
    renting = ui.live_tooltip_fields(_tip_row())
    assert (renting["tip_signals_display"], renting["tip_over_display"]) == ("block", "none")
    closed = ui.live_tooltip_fields(_tip_row(flags="not_renting", is_flagged=False))
    assert closed["tip_signals_display"] == "none"


def test_the_app_theme_drives_every_colour_helper():
    """The app has one look, whatever was once saved as a choice."""
    themes.save_choice(config.THEME_FILE, "nocturne")
    papier = themes.THEMES[themes.DEFAULT]
    assert ui.theme() is papier
    hot = ui.heat_columns(pd.Series([1.0])).loc[0].tolist()
    assert hot == list(themes.rgb(papier.fault))
    assert ui.heat_scale()[-1] == [1.0, papier.fault]
    assert ui.metric_colors()["empty_pct"] == papier.caution
    assert ui.source_color_map()[ui.SOURCE_LABELS["live"]] == papier.ok
    assert ui.bar_column("Score", 5)["type_config"]["color"] == papier.fault
    assert ui.rgba(papier.ground, 220) == [232, 236, 235, 220]


def test_the_tooltip_card_follows_the_app_theme():
    """deck.gl draws the tooltip outside the page stylesheet, so its colours are
    written into the markup and must come from the active theme."""
    papier = themes.THEMES[themes.DEFAULT]
    style = ui.live_tooltip_style()
    assert (style["backgroundColor"], style["color"]) == (papier.surface, papier.text)
    assert ui.live_tooltip_fields(_tip_row())["tip_color"] == themes.ink(papier.fault, papier)
    html = ui.live_tooltip_html(_tip_row())
    assert papier.muted in html and "#EAEDE8" not in html


def test_tooltip_shows_the_days_rentals_and_since_when_they_were_counted():
    """A total means little without its window: the collector may have started
    at noon."""
    html = ui.live_tooltip_html(_tip_row())
    assert f'>37</td><td style="color:{ui.theme().text}">rentals seen' in html
    assert "since 08:02" in html


def test_tooltip_says_so_when_no_rentals_could_be_counted_that_day():
    for missing in ({"day_rentals": float("nan"), "day_since": pd.NaT}, None):
        row = _tip_row(**missing) if missing else {
            k: v for k, v in _tip_row().items() if not k.startswith("day_")}
        fields = ui.live_tooltip_fields(row)
        assert fields["tip_today"] == "–"
        assert fields["tip_today_note"] == "no usable polls yet today"


def test_tooltip_keeps_the_days_rentals_for_an_out_of_service_station():
    """It may have rented all morning before it closed."""
    html = ui.live_tooltip_html(_tip_row(flags="not_renting", is_flagged=False))
    assert ">37</td>" in html
    assert html.index("rentals seen") < html.index('<div style="display:none">')


def _station_day():
    """Six docks over three polls: one rental, then one return."""
    from velib import history
    docks = pd.DataFrame({
        "ts": pd.to_datetime(["2026-10-01T08:00+02:00", "2026-10-01T08:01+02:00",
                              "2026-10-01T08:02+02:00"]),
        "mechanical": [2, 1, 2], "ebike": [1, 1, 1], "free": [2, 3, 2],
        "unaccounted": [1, 1, 1], "capacity": [6, 6, 6],
        "is_renting": [True, True, True],
    }, columns=list(history.DOCK_COLUMNS))
    moves = pd.DataFrame({
        "bucket": pd.to_datetime(["2026-10-01T08:00+02:00"]),
        "rentals": [3], "returns": [2], "uncounted": [0],
    }, columns=list(history.ACTIVITY_COLUMNS))
    return history.slot_history(docks), moves


def test_station_day_chart_has_one_row_per_dock_slot_and_one_cell_per_poll():
    slots, moves = _station_day()
    strip = ui.station_day_figure(slots, moves).data[0]
    assert strip.type == "heatmap"
    assert list(strip.y) == [1, 2, 3, 4, 5, 6]
    assert strip.z.shape == (6, 3)
    assert len(strip.x) == 4                    # cell edges: one more than polls
    assert strip.text[0][0] == "Mechanical bike"
    assert strip.text[1][1] == "Free dock"      # slot 2's bike was rented at 08:01


def test_station_day_chart_gives_each_state_its_own_band_of_the_colour_scale():
    """Six states, so state k must own k/6..(k+1)/6 and land in the middle."""
    papier = themes.THEMES[themes.DEFAULT]
    strip = ui.station_day_figure(*_station_day()).data[0]
    assert (strip.zmin, strip.zmax) == (-0.5, 5.5)
    bands = {round(edge * 6): colour for edge, colour in strip.colorscale[::2]}
    r, g, b = themes.rgb(papier.ok)
    assert bands[1] == f"rgba({r},{g},{b},0.85)"             # mechanical
    r, g, b = themes.rgb(papier.caution)
    assert bands[3] == f"rgba({r},{g},{b},0.4)"              # unaccounted, pale
    assert bands[0] == "rgba(0,0,0,0)"                       # no dock: clear


def test_station_day_chart_draws_returns_below_the_line_but_reads_them_true():
    fig = ui.station_day_figure(*_station_day())
    bars = {trace.name: trace for trace in fig.data if trace.type == "bar"}
    assert list(bars["Rentals ↑"].y) == [3]
    assert list(bars["Returns ↓"].y) == [-2]
    assert list(bars["Returns ↓"].customdata) == [2]     # what the hover shows


def test_station_day_header_escapes_what_it_is_given():
    html = ui.station_day_header_html(
        "A <b> & B", "Flagged · suspicion 81%", "#F0685C", "20 docks",
        [("Free docks", 5), ("Rentals seen", 12)])
    assert "A &lt;b&gt; &amp; B" in html
    assert "<b>5</b><span>Free docks</span>" in html
    assert "<b>12</b><span>Rentals seen</span>" in html
    assert 'style="color:#F0685C"' in html


def test_docks_label_counts_in_plain_words():
    assert ui.docks_label(1) == "1 dock"
    assert ui.docks_label(4) == "4 docks"
    assert ui.docks_label(0) == "0 docks"


def test_a_flagged_stations_tooltip_says_how_many_docks_are_flagged():
    fields = ui.live_tooltip_fields(_tip_row())               # 4 unaccounted
    assert fields["tip_status"] == "Flagged: 4 docks unaccounted, suspicion 81%"
    one = ui.live_tooltip_fields(_tip_row(broken_estimate=1, gap=1))
    assert one["tip_status"] == "Flagged: 1 dock unaccounted, suspicion 81%"


def test_a_station_below_the_bar_has_no_flagged_docks_to_report():
    fields = ui.live_tooltip_fields(_tip_row(is_flagged=False, pct=40))
    assert "dock" not in fields["tip_status"]


def test_station_day_chart_marks_the_flagged_docks_and_says_since_when():
    """Slot 4 is unaccounted for from the first poll. Flagged, its whole run is
    drawn as a flagged dock and labelled at the row's end."""
    from velib import history
    slots, moves = _station_day()
    since = history.unaccounted_since(slots)
    assert list(since) == [4]
    fig = ui.station_day_figure(slots, moves, flagged_since=since)
    strip = fig.data[0]
    assert all(cell.startswith("Flagged dock") for cell in strip.text[3])   # slot 4
    assert not any(cell.startswith("Flagged dock")
                   for row in strip.text[:3] for cell in row)
    labels = [note for note in fig.layout.annotations if "flagged" in note.text]
    assert [(note.y, note.text) for note in labels] == [
        (4, "◀ flagged since at least 08:00")]
    assert "Flagged dock" in [trace.name for trace in fig.data]


def test_station_day_chart_flags_nothing_on_a_station_that_is_not_flagged():
    fig = ui.station_day_figure(*_station_day())
    assert "Flagged dock" not in {name for row in fig.data[0].text for name in row}
    assert not fig.layout.annotations
    assert "Flagged dock" not in [trace.name for trace in fig.data]


def test_neighbouring_flagged_docks_that_began_together_share_one_label():
    """Four rows nine pixels apart cannot each carry a line of text."""
    ten, five = pd.Timestamp("2026-10-01T10:00+02:00"), pd.Timestamp("2026-10-01T17:03+02:00")
    labels = ui.flag_labels({7: ten, 8: ten, 9: ten, 10: ten, 15: five, 2: ten})
    assert labels == [(2, "◀ flagged since 10:00"),
                      (8.5, "◀ 4 docks flagged since 10:00"),
                      (15, "◀ flagged since 17:03")]
    assert ui.flag_labels({}) == []


def _why_row(**over):
    row = {**_tip_row(), "likelihood": 0.81, "gap_score": 0.67, "staleness": 0.95,
           "idle_minutes": 33.4,
           "held_since": pd.Timestamp("2026-10-01T10:00+02:00")}
    row.update(over)
    return pd.Series(row)


def test_a_flagged_station_is_explained_by_the_rule_that_flagged_it():
    ten, five = pd.Timestamp("2026-10-01T10:00+02:00"), pd.Timestamp("2026-10-01T17:03+02:00")
    why = ui.flag_reasons(_why_row(), weight_gap=0.5, confidence=0.75, min_persist=3,
                          flagged_since={7: ten, 8: ten, 9: ten, 15: five})
    assert why["title"] == "Why it is flagged"
    checks = {label: (text, met) for label, text, met in why["checks"]}
    assert "4 of 16 docks" in checks["Unaccounted docks"][0]
    assert "gap score 0.67" in checks["Unaccounted docks"][0]
    assert "33 min" in checks["Silence"][0] and "2.9 were expected" in checks["Silence"][0]
    assert "5.3" in checks["Silence"][0] and "staleness 0.95" in checks["Silence"][0]
    assert checks["Suspicion"] == (
        "50% × 0.67 + 50% × 0.95 = 81%, at or above the 75% flag line.", True)
    assert checks["Persistence"] == (
        "The gap has held for 119 polls in a row; 3 are needed.", True)
    assert why["docks"] == "3 unaccounted for since 10:00 · 1 since 17:03"
    assert "broken bike" in why["caveat"] and "not reporting" in why["caveat"]


def test_an_unflagged_station_is_told_which_condition_it_failed():
    why = ui.flag_reasons(
        _why_row(is_flagged=False, likelihood=0.52, pct=52, persistence=1),
        weight_gap=0.5, confidence=0.75, min_persist=3)
    assert why["title"] == "Why it is not flagged"
    checks = {label: (text, met) for label, text, met in why["checks"]}
    assert checks["Suspicion"][1] is False and "below the 75% flag line" in checks["Suspicion"][0]
    assert checks["Persistence"] == (
        "The gap has held for 1 poll in a row; 3 are needed.", False)
    assert why["docks"] is None


def test_an_out_of_service_station_is_explained_as_never_flagged():
    why = ui.flag_reasons(_why_row(flags="not_renting", is_flagged=False),
                          weight_gap=0.5, confidence=0.75, min_persist=3)
    assert why["title"] == "Why it is not flagged"
    assert [label for label, _, _ in why["checks"]] == ["Out of service"]
    assert why["checks"][0][2] is False


def _why(**over):
    ten = pd.Timestamp("2026-10-01T10:00+02:00")
    return ui.flag_reasons(_why_row(**over), weight_gap=0.5, confidence=0.75,
                           min_persist=3, flagged_since={7: ten, 8: ten})


def test_the_evidence_draws_one_square_per_dock_as_the_station_stands():
    """16 docks: 12 bikes, 4 unaccounted for (red, the station being flagged),
    0 free."""
    html = ui.flag_reasons_html(_why(), "#F0685C")
    assert html.count('class="vdock ') == 16
    assert html.count('class="vdock vdock-bike"') == 12
    assert html.count('class="vdock vdock-flag"') == 4 and "vdock-gap" not in html
    assert ">4<small> of 16</small>" in html
    # ...and a key beside them, instead of a sentence
    for entry in ("flagged 4", "bikes 12", "free 0"):
        assert entry in html


def test_an_unflagged_stations_unaccounted_docks_are_not_drawn_as_flagged():
    html = ui.flag_reasons_html(
        _why(is_flagged=False, likelihood=0.52, persistence=1), "#8D939D")
    assert html.count('class="vdock vdock-gap"') == 4 and "vdock-flag" not in html
    assert "unaccounted 4" in html
    assert html.count("vwhy-unmet") == 2             # below the bar, and too brief
    assert "✗ below the 75% flag line" in html and "✗ held 1 min · needs 3 min" in html


def test_the_gauge_shows_what_each_signal_adds_and_where_the_bar_is():
    """50% of gap score 0.67 and 50% of staleness 0.95, against a 75% bar."""
    html = ui.flag_reasons_html(_why(), "#F0685C")
    assert 'class="vmeter-gap" style="width:33.5%"' in html
    assert 'class="vmeter-silence" style="width:47.5%"' in html
    assert '<b style="left:75.0%"></b>' in html
    assert ">81%<small> · flag line 75%</small>" in html
    assert "from the docks 34%" in html and "from the silence 48%" in html
    assert html.count("vwhy-met") == 2               # clears the bar, and has held
    assert "✓ clears the 75% flag line" in html
    assert "✓ unaccounted since 10:00 · needs 3 min" in html
    assert "polls" not in html
    assert "2.9 expected at 5.3/hr · staleness 0.95" in html


def test_the_evidence_names_the_flagged_docks_spells_and_the_feeds_limit():
    html = ui.flag_reasons_html(_why(), "#F0685C")
    assert "2 unaccounted for since 10:00" in html
    assert "broken bike" in html
    assert 'style="color:#F0685C">Why it is flagged' in html


def test_the_evidence_for_an_out_of_service_station_is_one_plain_note():
    html = ui.flag_reasons_html(
        _why(flags="not_renting", is_flagged=False), "#8D939D")
    assert "never flagged" in html
    assert "vdock" not in html and "vmeter" not in html


def test_the_evidence_escapes_what_it_is_given():
    why = _why()
    why["caveat"] = "a <caveat> & more"
    assert "a &lt;caveat&gt; &amp; more" in ui.flag_reasons_html(why, "#F0685C")


def test_flagged_cells_say_since_when_on_hover():
    from velib import history
    slots, moves = _station_day()
    strip = ui.station_day_figure(slots, moves, history.unaccounted_since(slots)).data[0]
    assert set(strip.text[3]) == {
        "Flagged dock · unaccounted for since at least 08:00"}


def test_a_spell_that_began_before_the_days_first_poll_is_since_at_least():
    """The panel only looks at one UTC day. A dock unaccounted for at the first
    poll has been so for an unknown time before it; say so instead of implying
    it started at midnight."""
    first, later = pd.Timestamp("2026-10-02T00:00+02:00"), pd.Timestamp("2026-10-02T03:01+02:00")
    since = {2: first, 3: first, 9: later}
    assert ui.flag_labels(since, first) == [
        (2.5, "◀ 2 docks flagged since at least 00:00"),
        (9, "◀ flagged since 03:01")]
    why = ui.flag_reasons(_why_row(), 0.5, 0.75, 3, since, first)
    assert why["docks"] == "2 unaccounted for since at least 00:00 · 1 since 03:01"


def test_station_day_chart_knows_its_own_first_poll():
    from velib import history
    slots, moves = _station_day()                 # slot 4 unaccounted from 08:00
    fig = ui.station_day_figure(slots, moves, history.unaccounted_since(slots))
    assert set(fig.data[0].text[3]) == {
        "Flagged dock · unaccounted for since at least 08:00"}
    assert [note.text for note in fig.layout.annotations] == [
        "◀ flagged since at least 08:00"]


def test_one_unaccounted_dock_is_singular():
    why = ui.flag_reasons(_why_row(broken_estimate=1), 0.5, 0.75, 3)
    assert why["checks"][0][1].startswith("1 of 16 docks is counted")


def test_the_evidence_cards_carry_figures_not_sentences():
    """The panel was drowning in prose. No card note may run past a short line."""
    import re
    html = ui.flag_reasons_html(_why(), "#F0685C")
    notes = [line for note in re.findall(r"<p>(.*?)</p>", html)
             for line in note.split("<br>")]
    assert notes and all(len(re.sub(r"<[^>]+>", "", note)) <= 60 for note in notes)


def test_the_chart_explains_itself_in_its_legends():
    fig = ui.station_day_figure(*_station_day())
    names = [trace.name for trace in fig.data if trace.name]
    assert "Unaccounted · broken or not reporting" in names
    assert "Free dock" in names and "Rentals ↑" in names and "Returns ↓" in names
    assert "not a numbered dock" in fig.layout.legend.title.text
    assert "10 min" in fig.layout.legend2.title.text
    assert {trace.legend for trace in fig.data if trace.type == "bar"} == {"legend2"}
    assert "No data" not in names                  # no break in collection here


def test_a_break_in_collection_gets_a_legend_entry():
    from velib import history
    slots, moves = _station_day()
    slots.insert(1, pd.Timestamp("2026-10-01T08:00:30+02:00"), history.SLOT_NONE)
    names = [trace.name for trace in ui.station_day_figure(slots, moves).data]
    assert "No data · collector off" in names


def _split_timeline():
    """One poll: the 1er has 10 station-readings, all empty; the 5e has 30, none."""
    return pd.DataFrame({
        "ts": pd.to_datetime(["2026-01-01T08:00+02:00"] * 2), "arr": [1, 5],
        "obs": [10, 30], "empty_pct": [100.0, 0.0], "full_pct": [0.0, 10.0]})


def test_all_arrondissements_together_weigh_each_by_its_readings():
    whole = ui.collapse_arrondissements(_split_timeline(), "timeline", ())
    assert list(whole.columns) == ["ts", "obs", "empty_pct", "full_pct"]
    assert len(whole) == 1 and whole.iloc[0]["obs"] == 40
    assert whole.iloc[0]["empty_pct"] == pytest.approx(25.0)     # 10 of 40
    assert whole.iloc[0]["full_pct"] == pytest.approx(7.5)       # 3 of 40


def test_filtering_to_an_arrondissement_keeps_only_its_readings():
    first = ui.collapse_arrondissements(_split_timeline(), "timeline", (1,))
    assert first.iloc[0]["obs"] == 10 and first.iloc[0]["empty_pct"] == pytest.approx(100.0)
    assert ui.collapse_arrondissements(_split_timeline(), "timeline", (9,)).empty


def test_hourly_tables_collapse_the_same_way():
    hourly = _split_timeline().drop(columns="ts").assign(hour=8)
    out = ui.collapse_arrondissements(hourly, "hourly", (1, 5))
    assert list(out.columns) == ["hour", "obs", "empty_pct", "full_pct"]
    assert out.iloc[0]["empty_pct"] == pytest.approx(25.0)


def test_station_tables_are_filtered_not_collapsed():
    stations = pd.DataFrame({"station_key": ["a", "b"], "arr": [1, 5], "obs": [5, 5]})
    assert ui.collapse_arrondissements(stations, "station", (5,))["station_key"].tolist() == ["b"]
    assert len(ui.collapse_arrondissements(stations, "station", ())) == 2


def test_tables_built_before_the_split_pass_through_untouched():
    old = pd.DataFrame({"ts": pd.to_datetime(["2026-01-01T08:00+02:00"]), "obs": [4],
                        "empty_pct": [1.0], "full_pct": [2.0]})
    assert ui.collapse_arrondissements(old, "timeline", (1,)).equals(old)


def test_the_live_log_is_the_default_dataset_when_it_is_built():
    assert ui.default_source_index(["archive2021", "kaggle2025", "live"]) == 2
    assert ui.default_source_index(["archive2021", "live"]) == 1
    assert ui.default_source_index(["archive2021", "kaggle2025"]) == 0
    assert ui.default_source_index([]) == 0


def test_spans_are_written_the_way_people_say_them():
    assert [ui.span(m) for m in (0, 48, 89, 90, 395, 2879, 2880, 3075)] == [
        "0 min", "48 min", "89 min", "1 h 30", "6 h 35", "47 h 59", "2 d 0 h", "2 d 3 h"]


def _station_day_with_silence():
    from velib import history
    slots, moves = _station_day()
    silence = pd.DataFrame({
        "state": [history.SLOT_MECHANICAL, history.SLOT_FREE, history.SLOT_EBIKE,
                  history.SLOT_UNACCOUNTED, history.SLOT_FREE, history.SLOT_FREE],
        "since": pd.to_datetime(["2026-09-30T20:00+02:00"] + ["2026-10-01T08:00+02:00"] * 5),
        "minutes": [722, 1, 2, 2, 2, 2],
        "open_ended": [True, False, False, False, False, False],
        "passed_over": [40, 0, 1, 0, 0, 0],
        "p_taken": [0.97, float("nan"), 0.25, float("nan"), float("nan"), float("nan")],
    }, index=pd.RangeIndex(1, 7, name="slot"), columns=list(history.SILENCE_COLUMNS))
    return slots, moves, silence


def test_the_chart_draws_each_docks_silence_beside_its_row():
    slots, moves, silence = _station_day_with_silence()
    fig = ui.station_day_figure(slots, moves, silence=silence)
    bars = [t for t in fig.data if t.type == "bar" and t.orientation == "h"]
    assert len(bars) == 1
    quiet = bars[0]
    assert list(quiet.y) == [1, 3, 4]                       # free docks get no bar
    assert list(quiet.x) == [pytest.approx(722 / 60), pytest.approx(2 / 60),
                             pytest.approx(2 / 60)]
    assert quiet.yaxis == fig.data[0].yaxis or fig.layout.yaxis2.matches == "y"
    assert "silent 12 h 02+" in quiet.customdata[0]         # still going at the first poll
    assert "passed over by 40 rentals" in quiet.customdata[0]
    assert "97% chance a working bike would have gone" in quiet.customdata[0]
    assert "passed over" not in quiet.customdata[2]         # an unaccounted dock


def test_silence_bars_run_from_calm_to_fault_with_the_odds():
    slots, moves, silence = _station_day_with_silence()
    quiet = [t for t in ui.station_day_figure(slots, moves, silence=silence).data
             if t.type == "bar" and t.orientation == "h"][0]
    active = ui.theme()
    hot = ui.heat_columns(pd.Series([0.97])).iloc[0].tolist()
    assert quiet.marker.color[0] == "rgb({},{},{})".format(*hot)
    assert quiet.marker.color[2] == active.caution          # unaccounted, not flagged


def test_without_silence_the_chart_is_as_it_was():
    fig = ui.station_day_figure(*_station_day())
    assert not [t for t in fig.data if t.type == "bar" and t.orientation == "h"]


def test_a_spell_from_an_earlier_day_is_dated():
    yesterday = pd.Timestamp("2026-09-30T17:03+02:00")
    now = pd.Timestamp("2026-10-01T08:02+02:00")
    assert ui.flag_labels({4: yesterday}, None, now) == [
        (4, "◀ flagged since 30 Sep 17:03")]
    assert ui.flag_labels({4: yesterday}, yesterday, now) == [
        (4, "◀ flagged since at least 30 Sep 17:03")]
    assert ui.flag_labels({4: pd.Timestamp("2026-10-01T07:00+02:00")}, None, now) == [
        (4, "◀ flagged since 07:00")]


def test_the_silence_card_says_how_long_a_bike_may_have_sat():
    why = ui.flag_reasons(_why_row(), 0.5, 0.75, 3, longest=(395, False))
    html = ui.flag_reasons_html(why, "#F0685C")
    assert "longest a bike may have sat: 6 h 35" in html
    open_ended = ui.flag_reasons(_why_row(), 0.5, 0.75, 3, longest=(4000, True))
    assert "longest a bike may have sat: 2 d 18 h+" in ui.flag_reasons_html(
        open_ended, "#F0685C")
    assert "may have sat" not in ui.flag_reasons_html(_why(), "#F0685C")


def _plain(**over):
    """The rule as the page states it: at least 5 unaccounted docks for 3 min."""
    first = pd.Timestamp("2026-10-02T00:00+02:00")
    flagged_since = {7: first, 8: first, 9: first, 10: first, 11: first}
    over = {"broken_estimate": 5, "gap": 5, "bikes": 11, "held_since": first, **over}
    row = _why_row(**over)
    return ui.flag_reasons(row, weight_gap=1.0, confidence=None, min_persist=3,
                           flagged_since=flagged_since if row["is_flagged"] else None,
                           first_poll=first,
                           now=pd.Timestamp("2026-10-04T21:10+02:00"), min_docks=5)


def test_the_plain_rule_is_explained_without_the_suspicion_score():
    why = _plain()
    labels = [label for label, _, _ in why["checks"]]
    assert "Suspicion" not in labels
    checks = {label: (text, met) for label, text, met in why["checks"]}
    assert checks["Unaccounted docks"][1] is True
    assert "at least 5 are needed" in checks["Unaccounted docks"][0]


def test_the_plain_rules_card_says_since_when_not_how_many_polls():
    """The review's case: unaccounted since before the first poll, days ago."""
    html = ui.flag_reasons_html(_plain(), "#C7372F")
    assert "Unaccounted for" in html
    assert "since at least 02 Oct" in html and "needs 3 min" in html
    assert "✓ 5 unaccounted · needs 5" in html
    assert "polls" not in html and "Suspicion" not in html and "bar" not in html


def test_the_plain_rules_card_says_which_condition_failed():
    html = ui.flag_reasons_html(
        _plain(is_flagged=False, broken_estimate=3, gap=3, persistence=1), "#56656C")
    assert "✗ 3 unaccounted · needs 5" in html
    assert "✗ held 1 min · needs 3 min" in html


def test_since_is_when_the_threshold_was_reached():
    first = pd.Timestamp("2026-10-02T00:00+02:00")
    now = pd.Timestamp("2026-10-04T21:10+02:00")
    held_since = now - pd.Timedelta(minutes=10)
    why = ui.flag_reasons(
        _why_row(broken_estimate=5, gap=5, bikes=11, held_since=held_since),
        weight_gap=1.0, confidence=None, min_persist=3,
        flagged_since={7: first, 8: held_since, 9: held_since,
                       10: held_since, 11: held_since},
        first_poll=first, now=now, min_docks=5)
    assert why["figures"]["since"] == "since 21:00"
    assert "since at least" not in why["figures"]["since"]
    assert "since at least 02 Oct 00:00" in why["docks"]
    no_since = ui.flag_reasons(
        _why_row(broken_estimate=5, gap=5, bikes=11, held_since=pd.NaT),
        weight_gap=1.0, confidence=None, min_persist=3,
        flagged_since={7: first}, first_poll=first, now=now, min_docks=5)
    assert no_since["figures"]["since"] is None


def test_the_unaccounted_card_does_not_repeat_itself():
    why = _plain()
    since = why["figures"]["since"]
    assert since is not None
    html = ui.flag_reasons_html(why, "#C7372F")
    assert html.count(since) == 1
    assert "✓ held 119 min · needs 3 min" in html


def test_a_dark_station_explains_itself():
    why = ui.flag_reasons(
        _why_row(flags="dark", is_flagged=False, bikes=0, broken_estimate=16, gap=16),
        weight_gap=0.5, confidence=0.75, min_persist=3)
    assert why["title"] == "Why it is not flagged"
    assert len(why["checks"]) == 1
    label, text, met = why["checks"][0]
    assert label == "Station dark"
    assert "no bikes and no free docks" in text
    assert met is False
    both = ui.flag_reasons(
        _why_row(flags="not_renting,dark", is_flagged=False, bikes=0,
                 broken_estimate=16, gap=16),
        weight_gap=0.5, confidence=0.75, min_persist=3)
    assert [lbl for lbl, _, _ in both["checks"]] == ["Out of service"]


def test_suspicion_at_the_line_reads_as_met():
    why = ui.flag_reasons(
        _why_row(likelihood=0.5999999999999999, pct=60),
        weight_gap=0.5, confidence=0.6, min_persist=3)
    checks = {label: (text, met) for label, text, met in why["checks"]}
    text, met = checks["Suspicion"]
    assert met is True
    assert "at or above" in text
    html = ui.flag_reasons_html(why, "#F0685C")
    assert "✓ clears the 60% flag line" in html


def _round_rows():
    return pd.DataFrame({
        "station_id": ["a", "b"], "station_name": ["Choiseul <4 Sept>", "Bourse"],
        "mechanical": [3, 10], "ebike": [1, 0], "docks_free": [2, 4],
        "gap": [6, 5], "capacity": [12, 19], "leg_m": [0, 430]})


def test_the_round_marks_the_selected_station():
    html = ui.round_list_html(_round_rows(), selected_id="b")
    assert html.count('class="sel"') == 1
    assert html.index('class="sel"') > html.index("Choiseul")
    assert "Choiseul &lt;4 Sept&gt;" in html


def test_a_round_stop_in_walking_order_says_how_far_the_last_stop_is():
    row = next(_round_rows().itertuples())
    assert "430 m from 1" in ui.round_row_html(2, row._replace(leg_m=430), leg_m=430)
    assert "from" not in ui.round_row_html(1, row, leg_m=0)


def test_the_round_sheet_lists_every_stop_with_a_box_to_tick():
    html = ui.round_sheet_html(_round_rows(), "Round, 04 Oct 21:10", "9 stations")
    assert html.startswith("<!doctype html>")
    assert html.count("<tr><td>") == 2 and html.count("☐ fixed") == 2
    assert "Choiseul &lt;4 Sept&gt;" in html and "430 m" in html


def test_the_tooltip_leaves_out_the_suspicion_score_when_the_page_does():
    html = ui.live_tooltip_html(_tip_row(pct=None))
    assert "Flagged: 4 docks unaccounted" in html and "suspicion" not in html


def test_end_labels_keep_apart_when_their_lines_end_close_together():
    placed = ui.spread_labels([0.90, 0.91, 0.30], gap=0.05)
    assert placed[2] == pytest.approx(0.30)
    assert abs(placed[0] - placed[1]) >= 0.05 - 1e-9
    assert placed[1] > placed[0]                       # order kept


def test_a_chart_labelled_at_its_line_ends_has_no_legend():
    import plotly.graph_objects as go
    fig = go.Figure([go.Scatter(x=[1, 2], y=[0.2, 0.4], name="A", line=dict(color="#000000")),
                     go.Scatter(x=[1, 2], y=[0.5, 0.41], name="B", line=dict(color="#111111"))])
    ui.label_line_ends(fig, gap=0.05)
    assert fig.layout.showlegend is False
    texts = [a.text for a in fig.layout.annotations]
    assert texts == ["A", "B"]
    ys = [a.y for a in fig.layout.annotations]
    assert abs(ys[0] - ys[1]) >= 0.05 - 1e-9


def test_held_since_uses_its_own_first_poll_for_open_endedness():
    collection_start = pd.Timestamp("2026-10-01T12:00+02:00")
    trace_start = pd.Timestamp("2026-10-02T00:00+02:00")
    now = pd.Timestamp("2026-10-04T21:10+02:00")

    open_row = _why_row(broken_estimate=5, gap=5, bikes=11, held_since=collection_start)
    open_why = ui.flag_reasons(
        open_row, weight_gap=1.0, confidence=None, min_persist=3,
        flagged_since={7: trace_start}, first_poll=trace_start, now=now,
        min_docks=5, held_first_poll=collection_start)
    assert open_why["figures"]["since"] == "since at least 01 Oct"
    assert open_why["docks"] == "1 unaccounted for since at least 02 Oct 00:00"

    after_start = pd.Timestamp("2026-10-01T14:30+02:00")
    bounded_row = _why_row(broken_estimate=5, gap=5, bikes=11, held_since=after_start)
    bounded_why = ui.flag_reasons(
        bounded_row, weight_gap=1.0, confidence=None, min_persist=3,
        flagged_since={7: trace_start}, first_poll=trace_start, now=now,
        min_docks=5, held_first_poll=collection_start)
    assert bounded_why["figures"]["since"] == "since 01 Oct 14:30"
    assert "at least" not in bounded_why["figures"]["since"]


def test_flagged_text_colours_meet_wcag_aa_on_ground_and_surface():
    from velib import history
    active = ui.theme()
    fields = ui.live_tooltip_fields(_tip_row())
    assert themes.contrast(fields["tip_color"], active.ground) >= 4.5
    assert themes.contrast(fields["tip_color"], active.surface) >= 4.5
    assert themes.contrast(fields["tip_gap_color"], active.ground) >= 4.5
    assert fields["tip_color"] == themes.ink(active.fault, active)

    slots, moves = _station_day()
    fig = ui.station_day_figure(slots, moves, flagged_since=history.unaccounted_since(slots))
    ann = fig.layout.annotations[0]
    assert themes.contrast(ann.font.color, active.ground) >= 4.5
    assert ann.font.color == themes.ink(active.fault, active)
