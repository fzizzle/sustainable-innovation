"""Smoke test for the historical analysis page: it renders with the datasets
that are built and shows its sections in order."""

from streamlit.testing.v1 import AppTest

from velib import config, ui


def test_the_historical_page_renders_its_sections():
    app = AppTest.from_file(str(config.APP_ROOT / "views" / "historical.py")).run(timeout=60)
    assert not app.exception
    headers = [header.value for header in app.subheader]
    if ui.available_sources():
        assert headers == ["Summary", "By hour of day", "Weekday vs weekend", "By date"]
        assert any("Historical analysis" in block.value for block in app.markdown)
        assert app.expander[0].label == "Data sources"
    else:
        assert headers == []
