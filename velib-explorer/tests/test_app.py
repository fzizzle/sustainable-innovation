"""Smoke test for the entry point: the router resolves every page file it
declares, and the landing page renders whether or not the datasets are built."""

from streamlit.testing.v1 import AppTest

from velib import config


def test_the_router_runs_and_lands_on_the_index():
    app = AppTest.from_file(str(config.APP_ROOT / "app.py")).run(timeout=60)
    assert not app.exception
    assert any("Vélib′ Data Explorer" in block.value for block in app.markdown)
    assert [header.value for header in app.subheader] == ["The record", "The detector"]


def test_picking_a_theme_in_the_sidebar_saves_it():
    from velib import themes
    app = AppTest.from_file(str(config.APP_ROOT / "app.py")).run(timeout=60)
    picker = app.sidebar.radio[0]
    assert picker.label == "Theme"
    assert picker.options == [theme.name for theme in themes.THEMES.values()]
    picker.set_value("papier").run(timeout=60)
    assert not app.exception
    assert themes.load_choice(config.THEME_FILE).key == "papier"
