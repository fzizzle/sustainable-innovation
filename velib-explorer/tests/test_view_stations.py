"""Smoke test for the Problem stations page: it runs on the built datasets and
shows its sections."""

from streamlit.testing.v1 import AppTest

from velib import config, ui


def test_problem_stations_page_runs_and_shows_its_sections():
    app = AppTest.from_file(str(config.APP_ROOT / "views" / "stations.py"))
    app.run(timeout=120)
    assert not app.exception
    if not ui.available_sources():
        assert app.error
        return
    assert [h.value for h in app.subheader] == ["Where they are", "Worst stations", "Station detail"]
    assert any("Problem stations" in block.value for block in app.markdown)
