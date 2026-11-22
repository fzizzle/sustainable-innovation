"""The Docktally logo: its files ship with the app, and each theme gets the
variant drawn for its ground."""

from pathlib import Path

from velib import themes, ui


def test_brand_files_exist():
    assert Path(ui.PAGE_ICON).is_file()
    for theme in themes.THEMES.values():
        for path in ui.brand_logo(theme):
            assert path.is_file(), path


def test_dark_themes_get_dark_variants():
    for theme in themes.THEMES.values():
        lockup, mark = ui.brand_logo(theme)
        dark = theme.base == "dark"
        assert lockup.stem.endswith("-dark") == dark
        assert mark.stem.endswith("-dark") == dark
