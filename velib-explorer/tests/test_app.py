"""Smoke test for the entry point: the router resolves every page file it
declares and lands on the detector."""

from streamlit.testing.v1 import AppTest

from velib import config


def test_the_router_runs_and_lands_on_the_detector():
    app = AppTest.from_file(str(config.APP_ROOT / "app.py")).run(timeout=120)
    assert not app.exception
    assert any("Broken bike detector" in block.value for block in app.markdown)


def test_the_app_offers_no_theme_picker():
    app = AppTest.from_file(str(config.APP_ROOT / "app.py")).run(timeout=120)
    assert not [radio for radio in app.sidebar.radio if radio.label == "Theme"]
