"""Every selectable theme must be complete, legible and self-contained."""

import dataclasses
import re
import tomllib

import pytest

from velib import config, themes

ALL = list(themes.THEMES.values())
COLOURS = ("ground", "surface", "raised", "line", "text", "muted", "accent",
           "ok", "calm", "caution", "fault", "note", "past")
SIGNALS = ("accent", "ok", "calm", "caution", "fault", "note", "past")


def test_contrast_matches_the_wcag_reference_values():
    assert themes.contrast("#000000", "#FFFFFF") == pytest.approx(21.0)
    assert themes.contrast("#FFFFFF", "#000000") == pytest.approx(21.0)
    assert themes.contrast("#777777", "#777777") == pytest.approx(1.0)


def test_themes_are_keyed_by_their_own_key_and_the_default_exists():
    assert all(key == theme.key for key, theme in themes.THEMES.items())
    assert themes.DEFAULT in themes.THEMES
    assert len({theme.name for theme in ALL}) == len(ALL)


@pytest.mark.parametrize("theme", ALL, ids=lambda t: t.key)
def test_every_colour_is_a_six_digit_hex(theme):
    """rgb() and Streamlit's theme options both need the long form."""
    for name in COLOURS:
        assert re.fullmatch(r"#[0-9A-Fa-f]{6}", getattr(theme, name)), name
    assert theme.base in ("dark", "light")


@pytest.mark.parametrize("theme", ALL, ids=lambda t: t.key)
def test_text_is_legible_on_every_surface(theme):
    for surface in (theme.ground, theme.surface):
        assert themes.contrast(theme.text, surface) >= 7       # WCAG AAA body
        assert themes.contrast(theme.muted, surface) >= 4.5    # WCAG AA body


@pytest.mark.parametrize("theme", ALL, ids=lambda t: t.key)
def test_signal_colours_stand_out_from_the_cards_they_sit_on(theme):
    """Bars, chart lines and map dots are graphics: WCAG asks for 3:1."""
    for name in SIGNALS:
        assert themes.contrast(getattr(theme, name), theme.surface) >= 3, name


@pytest.mark.parametrize("theme", ALL, ids=lambda t: t.key)
def test_the_meanings_never_share_a_colour(theme):
    """Empty (caution), full (note) and either (fault) sit side by side on the
    charts, and ok must never be mistaken for any of them."""
    meanings = [theme.ok, theme.caution, theme.fault, theme.note]
    assert len(set(meanings)) == len(meanings)
    assert themes.metric_colors(theme) == {
        "empty_pct": theme.caution, "full_pct": theme.note, "bad_pct": theme.fault}
    assert themes.heat_stops(theme) == (theme.calm, theme.caution, theme.fault)


@pytest.mark.parametrize("theme", ALL, ids=lambda t: t.key)
def test_every_font_a_theme_uses_is_shipped_with_the_app(theme):
    for family, _fallback in (theme.display, theme.body, theme.mono):
        assert family in themes.FONT_FACES, family
        for file, _weight, _style in themes.FONT_FACES[family]:
            assert (config.APP_ROOT / "static" / "fonts" / file).is_file(), file


@pytest.mark.parametrize("theme", ALL, ids=lambda t: t.key)
def test_css_loads_only_the_themes_own_fonts_from_the_app(theme):
    css = themes.css(theme)
    used = {theme.display[0], theme.body[0], theme.mono[0]}
    for family in themes.FONT_FACES:
        assert (f"font-family:'{family}'" in css) == (family in used), family
    assert "fonts.googleapis.com" not in css
    assert "http" not in css.replace("http://www.w3.org/2000/svg", "")


def test_the_stylesheet_reads_tokens_and_never_hard_codes_a_colour():
    """A hex or rgb() in the shared stylesheet would be right in one theme and
    wrong in the rest."""
    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b", themes.STYLESHEET)
    assert "rgb(" not in themes.STYLESHEET and "rgba(" not in themes.STYLESHEET


@pytest.mark.parametrize("theme", ALL, ids=lambda t: t.key)
def test_every_token_the_stylesheet_reads_is_defined(theme):
    defined = set(re.findall(r"--([a-z-]+):", themes.variables_css(theme)))
    read = set(re.findall(r"var\(--([a-z-]+)\)", themes.STYLESHEET))
    assert read <= defined, read - defined


def test_an_unsaved_or_unreadable_choice_is_the_default(tmp_path):
    assert themes.load_choice(tmp_path / "missing.txt").key == themes.DEFAULT
    garbage = tmp_path / "theme.txt"
    garbage.write_text("no-such-theme\n")
    assert themes.load_choice(garbage).key == themes.DEFAULT


def test_a_saved_choice_is_read_back(tmp_path):
    path = tmp_path / "nested" / "theme.txt"
    themes.save_choice(path, "papier")
    assert themes.load_choice(path).key == "papier"


def test_saving_an_unknown_key_stores_the_default(tmp_path):
    path = tmp_path / "theme.txt"
    themes.save_choice(path, "no-such-theme")
    assert path.read_text() == themes.DEFAULT


def test_config_toml_paints_the_default_theme_first():
    """If these drift, the app flashes one theme then reruns into another."""
    with open(config.APP_ROOT / ".streamlit" / "config.toml", "rb") as handle:
        settings = tomllib.load(handle)
    native = themes.native(themes.THEMES[themes.DEFAULT])
    assert {f"theme.{key}": value for key, value in settings["theme"].items()} == native
    assert settings["server"]["enableStaticServing"] is True
    assert settings["client"]["toolbarMode"] == "viewer"     # no Deploy button


def test_the_hosted_copy_of_the_config_matches_the_local_one():
    """Streamlit reads .streamlit/config.toml from the directory it is started
    in. Locally that is velib-explorer/; on Streamlit Community Cloud it is the
    repository root. Without the root copy the hosted app would not serve its
    own fonts."""
    local = (config.APP_ROOT / ".streamlit" / "config.toml").read_text()
    hosted = (config.PROJECT_ROOT / ".streamlit" / "config.toml").read_text()
    assert hosted == local


def test_colour_difference_is_zero_for_one_colour_and_large_for_black_and_white():
    assert themes.colour_difference("#3C8D4E", "#3C8D4E") == pytest.approx(0)
    assert themes.colour_difference("#000000", "#FFFFFF") == pytest.approx(100, abs=0.5)


def test_red_and_green_collapse_under_simulated_deuteranopia():
    """The simulation does what it should: pure red and green look far closer
    to a deuteranope than to everyone else."""
    normal = themes.colour_difference("#FF0000", "#00FF00")
    assert themes.colour_difference("#FF0000", "#00FF00", "deuteranopia") < normal / 2


@pytest.mark.parametrize("deficiency", list(themes.COLOUR_BLINDNESS))
@pytest.mark.parametrize("theme", ALL, ids=lambda t: t.key)
def test_a_bike_and_an_unaccounted_dock_stay_apart_for_colour_blind_viewers(theme, deficiency):
    """The dock strip, the map and the day chart set ok (a bike) beside fault
    (an unaccounted dock). Hue alone may not carry it, so the strip also hatches
    the fault cells; this keeps the colours themselves from collapsing."""
    assert themes.colour_difference(theme.ok, theme.fault, deficiency) >= 15


def test_unaccounted_docks_carry_a_cue_that_is_not_colour():
    """A hatch, so the fault cells read without telling red from green."""
    css = themes.STYLESHEET
    for selector in (".vstrip i.u", ".vkeyrow i.u", ".vdock-flag", ".vdock-gap"):
        rule = css[css.index(selector + " {"):]
        assert "repeating-linear-gradient" in rule[:rule.index("}")], selector


def test_captions_are_not_faded_below_the_muted_token():
    """Streamlit draws captions at 60% opacity, which took muted text below
    4.5:1. The stylesheet puts them back at full strength."""
    css = themes.STYLESHEET
    rule = css[css.index('[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {'):]
    assert "opacity:1 !important" in rule[:rule.index("}")]


@pytest.mark.parametrize("theme", ALL, ids=lambda t: t.key)
def test_signal_text_is_legible_on_every_surface(theme):
    """Signal colours used as text must meet WCAG AA (4.5:1) on ground and surface."""
    css = themes.css(theme)
    for name in ("caution", "note", "fault"):
        colour = themes.ink(getattr(theme, name), theme)
        assert re.fullmatch(r"#[0-9A-Fa-f]{6}", colour), name
        for surface in (theme.ground, theme.surface):
            assert themes.contrast(colour, surface) >= 4.5, (name, colour, surface)
        assert f"--{name}-ink: {colour};" in css
        assert not re.search(rf"(?<![a-z-])color\s*:\s*var\(--{name}\)", css), name


def test_ink_returns_passing_colour_unchanged_and_terminates():
    zinc = themes.THEMES["zinc"]
    assert themes.ink(zinc.text, zinc) == zinc.text
    impossible = dataclasses.replace(zinc, text=zinc.ground)
    assert themes.ink(zinc.caution, impossible) == impossible.text
