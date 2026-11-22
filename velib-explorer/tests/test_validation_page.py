import pandas as pd
import pytest
import streamlit as st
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
    assert any("of the stations on the round" in text for text in markdowns)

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
        "Ranked by dock gap alone, the top 20 reach 0%."
    )
    assert any(expected_lede in text for text in markdowns)

    row = app.dataframe[0].value.iloc[0]
    assert row["Checks"] == 1
    assert row["Stations per round (mean)"] == pytest.approx(1.0)
    assert row["Share with a disabled bike (pooled)"] == pytest.approx(100.0)
    assert row["Mean per check"] == pytest.approx(100.0)
    assert row["Times random"] == pytest.approx(2.0)
    assert row["Bikes reached per round"] == pytest.approx(3.0)
    assert row["Dark stations set aside per check"] == pytest.approx(1.0)
