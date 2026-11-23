from datetime import timedelta
import io

import pandas as pd
import pytest
import streamlit as st
from streamlit.delta_generator import DeltaGenerator
from streamlit.testing.v1 import AppTest

from tests import test_backtest
from velib import backtest, config, feeds, poller, rentals

VALIDATION_PAGE = str(config.APP_ROOT / "views" / "validation.py")

EXPECTED_DISPATCH_COLUMNS = [
    "Checks",
    "Stations per round (mean)",
    "Share with a disabled bike (pooled)",
    "Mean per check",
    "Times random",
    "Bikes reached per round",
    "Dark stations set aside per check",
]


def _run_validation(report_dir, snapshot_dir, monkeypatch):
    st.cache_data.clear()
    monkeypatch.setattr(config, "DATA_DIR", report_dir)
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", snapshot_dir)
    app = AppTest.from_file(VALIDATION_PAGE)
    app.run(timeout=120)
    return app


def test_the_validation_page_renders(tmp_path, monkeypatch):
    report_dir = tmp_path / "data"
    snaps, events = test_backtest.build()
    backtest.save_report(
        snaps, events, report_dir, freq="30min", sweep_freq="30min",
        warmup=pd.Timedelta(0), weights=(0.0, 1.0), k=1,
    )

    app = _run_validation(report_dir, tmp_path / "empty_snapshots", monkeypatch)
    assert not app.exception

    markdowns = [block.value for block in app.markdown]
    assert any(
        "The round the app sends out flagged no station over 3 checks." in text
        for text in markdowns
    )
    assert not any("nan%" in text.lower() or "nan×" in text.lower() for text in markdowns)

    subheaders = [sub.value for sub in app.subheader]
    assert "The round as dispatched" in subheaders
    assert "Top 20 by dock gap, at each check (benchmark)" in subheaders
    assert "Precision at each check" not in subheaders

    dispatch_table = app.dataframe[0].value
    assert list(dispatch_table.columns) == EXPECTED_DISPATCH_COLUMNS
    assert len(dispatch_table) == 1

    captions = [cap.value for cap in app.caption]
    assert any(
        "The rule: at least 5 unaccounted docks for 3 polls, renting, and not dark."
        in cap for cap in captions
    )
    assert any(
        cap == ("Ordering by unaccounted docks reaches the most disabled bikes. "
                "It was chosen on 1–2 Oct and confirmed on 3–4 Oct.")
        for cap in captions
    )
    assert not any("Each ordering is its own backtest run" in cap for cap in captions)

    limits = next(exp for exp in app.expander if exp.label == "Limits of this test")
    limits_text = "\n".join(m.value for m in limits.markdown)
    assert (
        "**Dark stations were set aside after looking at 1–4 Oct.** "
        "None of the 27 dark flags held a disabled bike. "
        "The rule is confirmed only once it holds on days collected later."
    ) in limits_text

    assert any("No Paris snapshots on disk." in info.value for info in app.info)


def test_validation_page_prompts_rerun_when_dispatch_report_is_missing(
    tmp_path, monkeypatch
):
    report_dir = tmp_path / "data"
    snaps, events = test_backtest.build()
    paths = backtest.save_report(
        snaps, events, report_dir, freq="30min", sweep_freq="30min",
        warmup=pd.Timedelta(0), weights=(0.0, 1.0), k=1,
    )
    paths["dispatch"].unlink()

    app = _run_validation(report_dir, tmp_path / "empty_snapshots", monkeypatch)
    assert not app.exception
    assert any("--save" in info.value for info in app.info)


def test_validation_page_reports_pooled_precision_and_lift_for_dispatched_round(
    tmp_path, monkeypatch
):
    rows = []
    for m in (0, 1, 2):
        rows.append(test_backtest.snap(m, "held", docks=7, disabled=3))
        rows.append(test_backtest.snap(m, "brief", docks=7 if m == 2 else 13, disabled=0))
        rows.append(test_backtest.snap(m, "dark", docks=0, disabled=0, bikes=0))
    snaps = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    events = rentals.infer_events(snaps)

    report_dir = tmp_path / "data"
    backtest.save_report(
        snaps, events, report_dir, freq="2min", sweep_freq="2min",
        warmup=pd.Timedelta(minutes=2), weights=(0.0, 1.0), k=1,
    )

    app = _run_validation(report_dir, tmp_path / "empty_snapshots", monkeypatch)
    assert not app.exception

    # At m=2 both "brief" and "held" have gap=6, so top-1 by dock gap alone
    # breaks the tie alphabetically onto "brief" (0%), whereas the dispatched
    # round requires persistence >= 3 and picks only "held" (100%, 2.0x random).
    markdowns = [block.value for block in app.markdown]
    expected_lede = (
        "On the round the app sends out, 100% of the stations on the round "
        "held a disabled bike (2.0× random), over 1 checks. "
        "Ranked by dock gap alone, the top 20 reach 0% (0.0× random)."
    )
    assert any(expected_lede in text for text in markdowns)

    captions = [cap.value for cap in app.caption]
    expected_caption = (
        "Each check replays the detector at a past moment using only the data known "
        "then, and counts how many of the stations it would send a mechanic to held "
        "a disabled bike according to Lyon's feed. The top 20 by dock gap is scored "
        "the same way, as a benchmark. Vélib' does not publish that count, so Paris "
        "cannot be scored this way."
    )
    assert expected_caption in captions
    assert not any("counts how many of the top 20 held a disabled bike" in cap for cap in captions)

    row = app.dataframe[0].value.iloc[0]
    assert row["Checks"] == 1
    assert row["Stations per round (mean)"] == pytest.approx(1.0)
    assert row["Share with a disabled bike (pooled)"] == pytest.approx(100.0)
    assert row["Mean per check"] == pytest.approx(100.0)
    assert row["Times random"] == pytest.approx(2.0)
    assert row["Bikes reached per round"] == pytest.approx(3.0)
    assert row["Dark stations set aside per check"] == pytest.approx(1.0)


def test_validation_page_lede_handles_empty_dispatched_round(tmp_path, monkeypatch):
    # One station with a 1-dock gap (below DEFAULT_MIN_DOCKS=5) and a disabled bike,
    # plus one healthy station: dispatched round flags 0 stations, while top-1 by
    # dock gap hits 100% (2.0x random).
    rows = []
    for m in (0, 1, 2):
        rows.append(test_backtest.snap(m, "small", docks=12, disabled=1))  # gap=1
        rows.append(test_backtest.snap(m, "clean", docks=13, disabled=0))  # gap=0
    snaps = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    events = rentals.infer_events(snaps)

    report_dir = tmp_path / "data"
    backtest.save_report(
        snaps, events, report_dir, freq="2min", sweep_freq="2min",
        warmup=pd.Timedelta(minutes=2), weights=(0.0, 1.0), k=1,
    )

    app = _run_validation(report_dir, tmp_path / "empty_snapshots", monkeypatch)
    assert not app.exception

    markdowns = [block.value for block in app.markdown]
    expected_lede = (
        "The round the app sends out flagged no station over 1 checks. "
        "Ranked by dock gap alone, the top 20 reach 100% (2.0× random)."
    )
    assert any(expected_lede in text for text in markdowns)
    assert not any("nan%" in text.lower() or "nan×" in text.lower() for text in markdowns)


def _paris_snap_row(ts, station_id, name, lat, lon, capacity, bikes, docks_free,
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


def _write_paris_snapshots(snapshot_dir, monkeypatch, rows):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", snapshot_dir)
    frame = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    for col in ("capacity", "mechanical", "ebike", "bikes", "docks_free",
                "disabled_bikes", "disabled_docks"):
        frame[col] = frame[col].astype("Int32")
    for col in ("is_installed", "is_renting", "is_returning"):
        frame[col] = frame[col].astype(bool)
    poller.append_snapshot(frame)


def test_uploading_a_sheet_needs_its_key(tmp_path, monkeypatch):
    report_dir = tmp_path / "data"
    snaps, events = test_backtest.build()
    backtest.save_report(
        snaps, events, report_dir, freq="30min", sweep_freq="30min",
        warmup=pd.Timedelta(0), weights=(0.0, 1.0), k=1,
    )

    now = pd.Timestamp("2026-11-22 17:00:00+00:00")
    times = [now - timedelta(minutes=m) for m in (3, 2, 1, 0)]
    paris_rows = []
    for ts in times:
        # 2 flagged stations (gap >= 5 for 4 polls, renting, not dark)
        paris_rows.append(_paris_snap_row(ts, "F1", "Flagged 1", 48.861, 2.341, 20, 8, 5))
        paris_rows.append(_paris_snap_row(ts, "F2", "Flagged 2", 48.862, 2.342, 20, 0, 12))
        # 12 healthy renting stations (unflagged candidates / controls)
        for i in range(12):
            paris_rows.append(
                _paris_snap_row(ts, f"C{i:02d}", f"Control {i:02d}",
                                48.863 + i * 0.0005, 2.343, 20, 10, 10)
            )
        # 1 dark station and 1 closed station (must never appear in the walk)
        paris_rows.append(_paris_snap_row(ts, "DARK", "Dark St", 48.870, 2.350, 15, 0, 0))
        paris_rows.append(
            _paris_snap_row(ts, "CLOSED", "Closed St", 48.871, 2.351, 15, 5, 5, renting=False)
        )

    snapshot_dir = tmp_path / "snapshots"
    _write_paris_snapshots(snapshot_dir, monkeypatch, paris_rows)

    captured_downloads = {}
    real_download = DeltaGenerator.download_button

    def spy_download(self, label, data, file_name=None, *args, **kwargs):
        captured_downloads[label] = (file_name, data)
        return real_download(self, label, data, file_name=file_name, *args, **kwargs)

    monkeypatch.setattr(DeltaGenerator, "download_button", spy_download)

    app = _run_validation(report_dir, snapshot_dir, monkeypatch)
    assert not app.exception

    uploaders = list(app.file_uploader)
    assert [u.label for u in uploaders] == [
        "Completed field sheet (CSV)",
        "Its key (CSV)",
    ]
    captions = [cap.value for cap in app.caption]
    assert (
        "Score against the key you downloaded with this sheet. "
        "A key built now would come from a different poll."
    ) in captions

    expected_walk = f"paris-{config.local(now):%Y%m%d-%H%M}-s1"
    sheet_name, sheet_bytes = captured_downloads["Download the field sheet"]
    key_name, key_bytes = captured_downloads["Download the key"]
    assert expected_walk in sheet_name
    assert expected_walk in key_name

    sheet_df = pd.read_csv(io.BytesIO(sheet_bytes), dtype=str)
    key_df = pd.read_csv(io.BytesIO(key_bytes), dtype=str)
    assert (sheet_df["walk"] == expected_walk).all()
    assert (key_df["walk"] == expected_walk).all()
    assert not ({"DARK", "CLOSED"} & set(key_df["station_id"]))
    assert set(key_df.loc[key_df["flagged"] == "True", "station_id"]) == {"F1", "F2"}
    # K1: staleness walks too, off the round, and the sheet never says so.
    assert "staleness" in set(key_df["group"])
    assert not (set(key_df.loc[key_df["group"] == "staleness", "station_id"])
                & set(key_df.loc[key_df["group"] == "top", "station_id"]))
    assert "group" not in sheet_df.columns

    # Uploading only the sheet must not score anything.
    filled = sheet_df.copy()
    verdicts = ["1.0", "TRUE", "oui", "no", "0.0", "non", "yes", ""]
    filled["fault_found"] = [verdicts[i % len(verdicts)] for i in range(len(filled))]
    bom_sheet_bytes = b"\xef\xbb\xbf" + filled.to_csv(index=False).encode("utf-8")

    df_count_before = len(app.dataframe)
    app.file_uploader[0].upload("sheet.csv", bom_sheet_bytes, "text/csv")
    app.run(timeout=120)
    assert not app.exception
    assert len(app.dataframe) == df_count_before
    assert not app.success and not app.error and not app.warning

    # Uploading its key scores the BOM sheet with spreadsheet verdicts.
    app.file_uploader[1].upload("key.csv", key_bytes, "text/csv")
    app.run(timeout=120)
    assert not app.exception
    assert any(
        "Share with a fault" in df.value.columns for df in app.dataframe
    )

    # Uploading a key from another walk surfaces ValueError via st.error.
    wrong_key = key_df.copy()
    wrong_key["walk"] = "paris-20261122-1900-s9"
    app.file_uploader[1].set_value(
        ("wrong_key.csv", wrong_key.to_csv(index=False).encode("utf-8"), "text/csv")
    )
    app.run(timeout=120)
    assert not app.exception
    assert len(app.error) == 1
    assert "walk" in app.error[0].value.lower()


def test_the_page_compares_every_method_on_every_label(tmp_path, monkeypatch):
    report_dir = tmp_path / "data"
    snaps, events = test_backtest.method_rows()
    backtest.save_report(snaps, events, report_dir, freq="30min",
                         sweep_freq="30min", warmup=pd.Timedelta(minutes=30), k=1)
    app = _run_validation(report_dir, tmp_path / "empty_snapshots", monkeypatch)
    assert not app.exception
    assert "Every method we tried" in [s.value for s in app.subheader]
    table = next(df.value for df in app.dataframe if "Label" in df.value.columns)
    assert set(table["Method"]) >= {"Dock gap alone", "Floor (K3)", "Bounce-backs (Kaspi §5.3)"}
    assert "Times random" in table.columns


def test_the_page_renders_without_the_method_comparison(tmp_path, monkeypatch):
    report_dir = tmp_path / "data"
    snaps, events = test_backtest.build()
    paths = backtest.save_report(snaps, events, report_dir, freq="30min",
                                 sweep_freq="30min", warmup=pd.Timedelta(0),
                                 weights=(0.0, 1.0), k=1)
    paths["methods"].unlink()
    app = _run_validation(report_dir, tmp_path / "empty_snapshots", monkeypatch)
    assert not app.exception
    assert "Every method we tried" in [s.value for s in app.subheader]
    assert any("backtest --save" in i.value for i in app.info)


def test_the_page_survives_an_empty_method_comparison(tmp_path, monkeypatch):
    report_dir = tmp_path / "data"
    snaps, events = test_backtest.build()
    paths = backtest.save_report(snaps, events, report_dir, freq="30min",
                                 sweep_freq="30min", warmup=pd.Timedelta(0),
                                 weights=(0.0, 1.0), k=1)
    pd.DataFrame(columns=list(backtest.METHOD_COLUMNS)).to_parquet(paths["methods"])
    app = _run_validation(report_dir, tmp_path / "empty_snapshots", monkeypatch)
    assert not app.exception
