from datetime import timedelta

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from velib import config, feeds, poller, ui

DETECTOR_PAGE = str(config.APP_ROOT / "views" / "detector.py")


def _snap_row(ts, station_id, name, lat, lon, capacity, bikes, docks_free,
              renting=True):
    return {
        "ts": pd.Timestamp(ts),
        "city": "paris",
        "station_id": station_id,
        "station_name": name,
        "lat": lat,
        "lon": lon,
        "capacity": capacity,
        "mechanical": bikes,
        "ebike": 0,
        "bikes": bikes,
        "docks_free": docks_free,
        "disabled_bikes": None,
        "disabled_docks": None,
        "is_installed": True,
        "is_renting": renting,
        "is_returning": True,
        "last_reported": pd.Timestamp(ts),
    }


def _write_paris_snapshots(tmp_path, monkeypatch, rows):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    frame = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    for col in ("capacity", "mechanical", "ebike", "bikes", "docks_free",
                "disabled_bikes", "disabled_docks"):
        frame[col] = frame[col].astype("Int32")
    for col in ("is_installed", "is_renting", "is_returning"):
        frame[col] = frame[col].astype(bool)
    poller.append_snapshot(frame)


@pytest.fixture
def synthetic_paris(tmp_path, monkeypatch):
    """Five Paris stations across an earlier poll (24h ago) plus four 1-minute
    polls ending now:
      - A: renting, gap 6 for 4 polls (held -> flagged)
      - B: renting, gap 0, 1, 1, then 6 (not held at threshold 5 -> not flagged)
      - C: renting and dark (0 bikes, 0 free docks -> outage)
      - D: not renting and dark (0 bikes, 0 free docks -> outage, listed once)
      - E: renting, bikes 0, free docks 10, gap 10 for 4 polls (held -> flagged)
    """
    now = pd.Timestamp.now(tz="UTC").floor("min")
    old = now - timedelta(hours=24)
    recent = [now - timedelta(minutes=m) for m in (3, 2, 1, 0)]
    times = [old, *recent]

    b_docks_free = [10, 10, 9, 9, 4]  # gaps: 0 (old), then 0, 1, 1, 6
    rows = []
    for ts, b_free in zip(times, b_docks_free):
        rows.extend([
            _snap_row(ts, "A", "Station A", 48.8630, 2.3500, 20, 10, 4, renting=True),
            _snap_row(ts, "B", "Station B", 48.8640, 2.3510, 20, 10, b_free, renting=True),
            _snap_row(ts, "C", "Station C", 48.8650, 2.3520, 12, 0, 0, renting=True),
            _snap_row(ts, "D", "Station D", 48.8660, 2.3530, 12, 0, 0, renting=False),
            _snap_row(ts, "E", "Station E", 48.8670, 2.3540, 20, 0, 10, renting=True),
        ])
    _write_paris_snapshots(tmp_path, monkeypatch, rows)
    st.cache_data.clear()
    return times


def _run_detector(query_params=None, session_state=None):
    st.cache_data.clear()
    app = AppTest.from_file(DETECTOR_PAGE)
    if query_params:
        for key, value in query_params.items():
            app.query_params[key] = value
    if session_state:
        for key, value in session_state.items():
            app.session_state[key] = value
    app.run(timeout=120)
    assert not app.exception
    return app


def _full_ranking_expander(app):
    return next(exp for exp in app.expander if exp.label == "Full ranking")


def test_the_round_lists_only_held_non_dark_stations(synthetic_paris):
    app = _run_detector()
    markdowns = [block.value for block in app.markdown]
    assert any("2 stations to visit" in text for text in markdowns)
    round_buttons = [b.label for b in app.button if b.label.startswith("Open ")]
    assert round_buttons == ["Open Station E", "Open Station A"]
    captions = [cap.value for cap in app.caption]
    assert any("Hollow ring: out of service or dark (2)" in cap for cap in captions)


def test_dark_and_closed_stations_are_listed_once_as_outages(synthetic_paris):
    app = _run_detector()
    ranking = _full_ranking_expander(app)
    assert any("Out of service or dark (2)" in m.value for m in ranking.markdown)
    assert len(ranking.dataframe) == 2
    outages = ranking.dataframe[1].value
    assert sorted(outages["Station"].tolist()) == ["Station C", "Station D"]
    assert len(outages) == 2
    reasons = dict(zip(outages["Station"], outages["Reason"]))
    assert reasons == {"Station C": "dark", "Station D": "not renting"}

    # Review Focus #2: opening a station that is both not renting and dark
    # explains it as out of service (not flagged).
    opened = _run_detector(session_state={"det_station": "D"})
    assert any("Out of service" in m.value and "not renting" in m.value
               for m in opened.markdown)


def test_the_full_ranking_keeps_zero_bike_stations(synthetic_paris):
    app = _run_detector()
    ranking = _full_ranking_expander(app)
    main_table = ranking.dataframe[0].value
    assert "Station E" in main_table["Station"].tolist()
    assert "Held (min)" in main_table.columns
    assert "Flagged" in main_table.columns
    flagged_by_name = dict(zip(main_table["Station"], main_table["Flagged"]))
    assert flagged_by_name == {"Station E": True, "Station A": True, "Station B": False}


def test_a_replay_says_so_and_shows_its_own_age(synthetic_paris):
    times = synthetic_paris
    first_label = config.local(times[0]).strftime("%d %b %H:%M:%S")
    app = _run_detector(query_params={"det_follow": "false", "det_time": first_label})

    assert app.toggle(key="det_follow").value is False
    assert app.select_slider(key="det_time").value == first_label
    header = next(
        block.value for block in app.markdown
        if '<span class="vhead-scope">' in block.value
    )
    assert "replaying the poll of" in header
    expected_first_badge = ui.freshness(times[0])[1]
    latest_badge = ui.freshness(times[-1])[1]
    assert expected_first_badge != latest_badge
    assert expected_first_badge in header
    assert latest_badge not in header


def test_the_printed_sheet_labels_replays_and_uses_paris_filenames(
    tmp_path, monkeypatch
):
    now = pd.Timestamp.now(tz="UTC").floor("min")
    yesterday_polls = [now - timedelta(hours=24, minutes=m) for m in (2, 1, 0)]
    today_polls = [now - timedelta(minutes=m) for m in (2, 1, 0)]
    rows = [
        _snap_row(ts, "A", "Station A", 48.8630, 2.3500, 20, 10, 4, renting=True)
        for ts in (*yesterday_polls, *today_polls)
    ]
    _write_paris_snapshots(tmp_path, monkeypatch, rows)

    captured_sheets = []
    real_round_sheet = ui.round_sheet_html

    def spy_sheet(sheet_rows, title, subtitle, legend_note=""):
        html = real_round_sheet(sheet_rows, title, subtitle, legend_note)
        captured_sheets.append((len(sheet_rows), title, subtitle, html))
        return html

    captured_downloads = {}
    real_download = st.download_button

    def spy_download(label, data, file_name=None, *args, **kwargs):
        captured_downloads[label] = (file_name, data)
        return real_download(label, data, file_name=file_name, *args, **kwargs)

    monkeypatch.setattr(ui, "round_sheet_html", spy_sheet)
    monkeypatch.setattr(st, "download_button", spy_download)
    replay_ts = yesterday_polls[-1]
    replay_label = config.local(replay_ts).strftime("%d %b %H:%M:%S")
    _run_detector(query_params={"det_follow": "false", "det_time": replay_label})

    assert len(captured_sheets) == 1
    count, title, subtitle, _ = captured_sheets[0]
    assert count == 1
    local_replay = config.local(replay_ts)
    assert title == f"Round, replay of the poll of {local_replay:%d %b %H:%M} (Paris time)"
    assert ui.freshness(replay_ts)[1] in subtitle

    # Download filenames use Paris local time (config.local(as_of)).
    expected_stamp = f"{local_replay:%Y%m%d-%H%M}"
    assert captured_downloads["Round sheet, to print or send"][0] == (
        f"round-{expected_stamp}.html"
    )
    csv_name, csv_bytes = captured_downloads["Download the ranking (CSV)"]
    assert csv_name == f"ranking-{expected_stamp}.csv"
    csv_header = csv_bytes.decode().splitlines()[0].split(",")
    assert "persistence" in csv_header and "is_flagged" in csv_header


def test_a_long_round_truncates_on_page_but_prints_every_stop(
    tmp_path, monkeypatch
):
    now = pd.Timestamp.now(tz="UTC").floor("min")
    times = [now - timedelta(minutes=m) for m in (3, 2, 1, 0)]
    rows = [
        _snap_row(
            ts, f"S{i:02d}", f"Station {i:02d}",
            48.860 + i * 0.0005, 2.345 + i * 0.0005,
            20, 8, 5, renting=True,  # gap = 7 >= 5 for 4 polls
        )
        for ts in times
        for i in range(1, 15)  # 14 flagged stations (> ROUND_LENGTH = 12)
    ]
    _write_paris_snapshots(tmp_path, monkeypatch, rows)

    captured_rows = []
    real_round_sheet = ui.round_sheet_html

    def spy_sheet(sheet_rows, title, subtitle, legend_note=""):
        captured_rows.append((len(sheet_rows), "leg_m" in sheet_rows.columns))
        return real_round_sheet(sheet_rows, title, subtitle, legend_note)

    monkeypatch.setattr(ui, "round_sheet_html", spy_sheet)
    app = _run_detector()

    round_buttons = [b for b in app.button if b.label.startswith("Open Station ")]
    assert len(round_buttons) == 12
    assert captured_rows == [(14, False)]
    assert any(
        "2 more on the printed sheet and in the full ranking below." in cap.value
        for cap in app.caption
    )
    method = next(exp for exp in app.expander if exp.label == "Method")
    method_text = "\n".join(m.value for m in method.markdown)
    assert "dark" in method_text.lower()
    assert "5 minutes" in method_text

    # Switching to walking order computes the walk over the whole round and
    # still puts all 14 stops on the printed sheet.
    captured_rows.clear()
    walking_app = _run_detector(session_state={"det_order": "Walking route"})
    walking_buttons = [
        b for b in walking_app.button if b.label.startswith("Open Station ")
    ]
    assert len(walking_buttons) == 12
    assert captured_rows == [(14, True)]


def test_fault_open_since_collection_start_beyond_trace_window_says_at_least(
    tmp_path, monkeypatch
):
    start = pd.Timestamp("2026-10-01T21:55+02:00").tz_convert("UTC")
    end = pd.Timestamp("2026-10-04T00:15+02:00").tz_convert("UTC")
    times = pd.date_range(start, end, freq="5min")
    rows = []
    for idx, ts in enumerate(times):
        rows.append(_snap_row(ts, "OPEN", "Station Open", 48.8630, 2.3500, 20, 10, 4))
        bounded_free = 10 if idx == 0 else 4  # clean on first poll, then gap 6
        rows.append(_snap_row(ts, "BOUNDED", "Station Bounded", 48.8640, 2.3510, 20, 10, bounded_free))
    _write_paris_snapshots(tmp_path, monkeypatch, rows)

    open_app = _run_detector(session_state={"det_station": "OPEN"})
    open_md = "\n".join(m.value for m in open_app.markdown)
    assert "since at least 01 Oct" in open_md
    assert "since 01 Oct 21:55" not in open_md

    bounded_app = _run_detector(session_state={"det_station": "BOUNDED"})
    bounded_md = "\n".join(m.value for m in bounded_app.markdown)
    assert "since 01 Oct 22:00" in bounded_md
    assert "since at least 01 Oct" not in bounded_md


def test_analyst_mode_labels_the_order_control_by_suspicion(tmp_path, monkeypatch):
    now = pd.Timestamp.now(tz="UTC").floor("min")
    times = [now - timedelta(minutes=m) for m in (3, 2, 1, 0)]
    rows = [
        _snap_row(
            ts, f"S{i}", f"Station {i}",
            48.860 + i * 0.001, 2.345 + i * 0.001,
            20, 8, 5, renting=True,  # gap = 7 >= 5 for 4 polls
        )
        for ts in times
        for i in range(1, 4)  # 3 flagged stations -> order control shown
    ]
    _write_paris_snapshots(tmp_path, monkeypatch, rows)

    plain_app = _run_detector()
    assert plain_app.button_group(key="det_order").options == [
        "Most unaccounted first", "Walking route",
    ]

    analyst_app = _run_detector(query_params={"det_by_score": "true"})
    assert analyst_app.toggle(key="det_by_score").value is True
    assert analyst_app.button_group(key="det_order").options == [
        "Highest suspicion first", "Walking route",
    ]

    walking_analyst = _run_detector(
        query_params={"det_by_score": "true"},
        session_state={"det_order": "Walking route"},
    )
    assert walking_analyst.button_group(key="det_order").value == "Walking route"
