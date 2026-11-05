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


def test_the_pages_are_grouped_by_who_reads_them():
    import ast
    tree = ast.parse((config.APP_ROOT / "app.py").read_text())
    pages = next(node.value for node in ast.walk(tree)
                 if isinstance(node, ast.Assign) and node.targets[0].id == "PAGES")
    assert [key.value for key in pages.keys] == ["Operations", "Analysis"]
