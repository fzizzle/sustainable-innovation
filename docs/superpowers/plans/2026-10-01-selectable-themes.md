# Selectable Themes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Offer four distinct, complete looks for the app, switchable from the sidebar, and make the fonts load reliably.

**Architecture:** A theme is a frozen dataclass in a new pure module, `velib/themes.py`, that names colours by role (`ok`, `caution`, `fault`, `note`, `accent`…) rather than hue. `velib/ui.py` turns the active theme into three things: a CSS block (font faces + `:root` tokens + one shared, token-only stylesheet), a Plotly template, and Streamlit's own `theme.*` options set at runtime (the only way to restyle canvas-drawn tables, widget colours and the basemap). The choice is saved to `data/theme.txt`. Fonts are shipped in `static/fonts` and served by Streamlit.

**Tech Stack:** Python 3.14, Streamlit 1.64, Plotly 7.1, pydeck 0.9, pandas 3.0, pytest 9.

**Status (2026-10-01):** Implemented in the working tree on top of `4dbecf6` and verified (`1 failed, 236 passed`, the failure being the known raw-data test). Committed 2026-10-01. Do not re-apply; the diffs below are against `4dbecf6`.

**Decision (2026-10-01):** the user chose **Graphite** as the default and asked to keep the other three in reserve. After this plan was written, `DEFAULT` in `velib/themes.py` became `"graphite"` (listed first in the picker), `.streamlit/config.toml` took Graphite's first-paint values, and the heat-ramp tests in `tests/test_ui.py` stopped assuming Nocturne's colours. The code blocks below still show Nocturne as the default.

---

## Why

A screenshot from the user's browser showed the whole app — headline, body, navigation — in one monospace face. That is not the design (Fraunces headlines, IBM Plex Sans body), and it is most of why the page read as amateurish. The fonts were loaded from Google Fonts by three different mechanisms (`@import` in injected CSS and three `name:url` options in `config.toml`); the same server rendered correctly in a clean Firefox profile, so the cause is on the browser side and could not be reproduced here. Serving the fonts from the app removes every third-party dependency from that path. If a browser is set to ignore page fonts entirely, no theme can fix that.

Separately, the user asked for a choice of looks.

## The four themes

| Theme | Base | Idea | Display / body / mono | Accent |
|---|---|---|---|---|
| **Nocturne** | dark | The existing ink-green control room, repaired | Fraunces / IBM Plex Sans / IBM Plex Mono | mint `#40E0A0` |
| **Graphite** | dark | Neutral and quiet; one typeface, no decoration | Geist / Geist / Geist Mono | ice blue `#7DB9FF` |
| **Signal** | dark | Depot signage: condensed capitals, square corners | Barlow Condensed / Barlow / JetBrains Mono | hazard yellow `#FFD21F` |
| **Papier** | light | Warm paper for the printed report | Instrument Serif / Instrument Sans / JetBrains Mono | bottle green `#0F6B50` |

Rules every theme obeys, enforced by `tests/test_themes.py`: body text ≥ 7:1 and muted text ≥ 4.5:1 on both surfaces; every signal colour ≥ 3:1 on a card; `ok`, `caution`, `fault` and `note` never share a colour; every font is shipped; the shared stylesheet contains no literal colour.

Two layout fixes ride along because they showed in the same screenshot: the page is capped at 1360px (on a very wide screen each metric card was a long empty strip), and metric cards share a minimum height.

## Before you start

- All commands run from `velib-explorer/` with the venv active.
- Baseline at `4dbecf6`: `python -m pytest -q` → `1 failed, 198 passed` (`test_raw_inputs_that_must_already_exist` needs raw data that is not in the repo).
- **Restart Streamlit after this change**: `server.enableStaticServing` is only read at start-up, and a running server keeps the old `velib.ui`. Stop it by PID (`ss -ltnp | grep :8501`), not `pkill -f`.
- **Check `git log` before copying files around.** Other sessions commit to this branch; build on the current HEAD.

## File structure

| File | Change | Responsibility |
|---|---|---|
| `static/fonts/*.woff2`, `static/fonts/README.md` | create | The typefaces, and their licence notice |
| `velib/themes.py` | create | Theme definitions, the shared stylesheet, pure helpers. No Streamlit. |
| `velib/config.py` | modify | `THEME_FILE` |
| `velib/ui.py` | modify | Reads the active theme; picker; runtime Streamlit theme; themed tooltip |
| `.streamlit/config.toml` | modify | Static serving; first-paint values of the default theme |
| `views/2…7_*.py` | modify | Ask `ui` for colours instead of naming constants |
| `tests/test_themes.py` | create | Every theme is complete, legible, self-contained |
| `tests/conftest.py`, `tests/test_ui.py`, `tests/test_app.py` | modify | Default-theme fixture; theme-aware helpers; the picker |
| `README.md` | modify | How themes work and how to add one |

---

### Task 1: Ship the fonts with the app

**Files:**
- Create: `static/fonts/` (16 `.woff2` files), `static/fonts/README.md`

- [ ] **Step 1: Download the latin subsets**

Run this once from `velib-explorer/` (it is a one-off; do not commit the script):

```python
"""Download latin woff2 subsets from Google Fonts and print a manifest."""
import json, re, sys, urllib.request, urllib.parse
out = sys.argv[1]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
SPECS = [
    ("Fraunces", ["ital,opsz,wght@0,9..144,400..600;1,9..144,400..600"]),
    ("IBM Plex Sans", ["wght@400..600", "wght@400;500;600"]),
    ("IBM Plex Mono", ["wght@400;500;600"]),
    ("Geist", ["wght@400..700"]),
    ("Geist Mono", ["wght@400..600"]),
    ("Barlow", ["wght@400;500;600"]),
    ("Barlow Condensed", ["wght@600"]),
    ("JetBrains Mono", ["wght@400..600"]),
    ("Instrument Serif", ["ital@0;1"]),
    ("Instrument Sans", ["wght@400..600"]),
]
def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30).read()
manifest = {}
for family, axes in SPECS:
    css = None
    for ax in axes:
        try:
            css = get("https://fonts.googleapis.com/css2?family=%s:%s&display=swap" % (family.replace(" ", "+"), ax)).decode(); break
        except Exception as e:
            print("  retry", family, ax, e, file=sys.stderr)
    faces = []
    for block in re.findall(r"/\* latin \*/\s*@font-face\s*{(.*?)}", css, re.S):
        style = re.search(r"font-style:\s*(\w+)", block).group(1)
        weight = re.search(r"font-weight:\s*([\d ]+)", block).group(1).strip()
        url = re.search(r"url\((https://[^)]+\.woff2)\)", block).group(1)
        name = "%s-%s-%s.woff2" % (family.lower().replace(" ", "-"), style, weight.replace(" ", "_"))
        data = get(url); open(f"{out}/{name}", "wb").write(data)
        faces.append({"file": name, "weight": weight, "style": style, "kb": round(len(data) / 1024)})
    manifest[family] = faces
print(json.dumps(manifest, indent=1))
```

```bash
mkdir -p static/fonts && python3 get_fonts.py static/fonts
```

Expected: 16 files, about 500 KB in total. The printed manifest must match `FONT_FACES` in Task 2 (file names encode family, style and weight or weight range).

- [ ] **Step 2: Add the licence notice**

Create `static/fonts/README.md`:

```markdown
# Fonts

Latin subsets (woff2) of the typefaces the app's themes use, served by Streamlit's
static file serving so that no page depends on a third-party font host. Which
theme uses which family is declared in `velib/themes.py` (`FONT_FACES`).

All are from Google Fonts and licensed under the SIL Open Font License 1.1
(https://openfontlicense.org), which permits redistribution with this notice.

| Family | Copyright |
|---|---|
| Fraunces | The Fraunces Project Authors |
| IBM Plex Sans, IBM Plex Mono | IBM Corp. |
| Geist, Geist Mono | The Geist Project Authors (Vercel) |
| Barlow, Barlow Condensed | The Barlow Project Authors |
| JetBrains Mono | The JetBrains Mono Project Authors |
| Instrument Serif, Instrument Sans | The Instrument Serif / Instrument Sans Project Authors |
```

- [ ] **Step 3: Commit**

```bash
git add static/fonts
git commit -m "feat(ui): ship the theme fonts with the app"
```

---

### Task 2: Theme definitions

**Files:**
- Create: `velib/themes.py`
- Create: `tests/test_themes.py`
- Modify: `.streamlit/config.toml`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_themes.py`:

```python
"""Every selectable theme must be complete, legible and self-contained."""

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
```

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest tests/test_themes.py -q`
Expected: collection error — `ImportError: cannot import name 'themes' from 'velib'`.

- [ ] **Step 3: Create `velib/themes.py`**

```python
"""The app's selectable looks.

Pure data and pure functions — no Streamlit in here, so every theme can be
checked by a test. A Theme names colours by the job they do (ground, text,
accent, ok / caution / fault ...), never by hue, so a page written against one
theme is correct in all of them. velib.ui turns the active Theme into CSS, a
Plotly template and Streamlit's own theme options.
"""

from dataclasses import dataclass

FONT_URL = "./app/static/fonts"

# Latin subsets, served by the app itself (static/fonts) so no page depends on a
# third-party font host. family -> ((file, weight or weight range, style), ...)
FONT_FACES = {
    "Fraunces": (("fraunces-normal-400_600.woff2", "400 600", "normal"),
                 ("fraunces-italic-400_600.woff2", "400 600", "italic")),
    "IBM Plex Sans": (("ibm-plex-sans-normal-400_600.woff2", "400 600", "normal"),),
    "IBM Plex Mono": (("ibm-plex-mono-normal-400.woff2", "400", "normal"),
                      ("ibm-plex-mono-normal-500.woff2", "500", "normal"),
                      ("ibm-plex-mono-normal-600.woff2", "600", "normal")),
    "Geist": (("geist-normal-400_700.woff2", "400 700", "normal"),),
    "Geist Mono": (("geist-mono-normal-400_600.woff2", "400 600", "normal"),),
    "Barlow": (("barlow-normal-400.woff2", "400", "normal"),
               ("barlow-normal-500.woff2", "500", "normal"),
               ("barlow-normal-600.woff2", "600", "normal")),
    "Barlow Condensed": (("barlow-condensed-normal-600.woff2", "600", "normal"),),
    "JetBrains Mono": (("jetbrains-mono-normal-400_600.woff2", "400 600", "normal"),),
    "Instrument Serif": (("instrument-serif-normal-400.woff2", "400", "normal"),
                         ("instrument-serif-italic-400.woff2", "400", "italic")),
    "Instrument Sans": (("instrument-sans-normal-400_600.woff2", "400 600", "normal"),),
}


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    blurb: str
    base: str               # "dark" or "light": Streamlit's base, and the basemap

    # Surfaces, back to front.
    ground: str             # the page
    surface: str            # cards, sidebar, table headers
    raised: str             # hover and scrollbar
    line: str               # borders and rules
    text: str
    muted: str              # captions, labels, context dots on the maps

    # Signals. `accent` is the brand: links, selection, the active page. The
    # rest carry meaning and must stay distinguishable from one another.
    accent: str
    ok: str                 # healthy, live, collecting
    calm: str               # the low end of the heat ramp
    caution: str            # also the "empty" rate
    fault: str              # also the "either" rate, scores, suspicion
    note: str               # informational; also the "full" rate
    past: str               # the oldest dataset

    # Type. Each is a font family from FONT_FACES plus its generic fallback.
    display: tuple          # ("Fraunces", "serif")
    body: tuple
    mono: tuple
    display_weight: int
    display_case: str       # CSS text-transform for headings
    display_tracking: str   # CSS letter-spacing for headings
    title_size: str         # CSS font-size of the masthead title
    standfirst_style: str   # "italic" or "normal"

    radius: str             # corner radius of cards, tables and maps
    atmosphere: bool        # the soft accent glow and film grain behind the page


THEMES = {theme.key: theme for theme in (
    Theme(
        key="nocturne", name="Nocturne",
        blurb="Ink-green control room. Serif headlines, mint signal.",
        base="dark",
        ground="#0E1413", surface="#141C1A", raised="#1C2623", line="#28332F",
        text="#EAEDE8", muted="#93A09A",
        accent="#40E0A0", ok="#40E0A0", calm="#2B9E73", caution="#E7B53F",
        fault="#F2614F", note="#6FB4FF", past="#93A09A",
        display=("Fraunces", "serif"), body=("IBM Plex Sans", "sans-serif"),
        mono=("IBM Plex Mono", "monospace"),
        display_weight=600, display_case="none", display_tracking="-.015em",
        title_size="clamp(1.95rem, 3.4vw, 3rem)", standfirst_style="italic",
        radius="12px", atmosphere=True),
    Theme(
        key="graphite", name="Graphite",
        blurb="Neutral and quiet. One typeface, no decoration.",
        base="dark",
        ground="#0C0D0F", surface="#15171B", raised="#1E2126", line="#272B32",
        text="#ECEEF0", muted="#8D939D",
        accent="#7DB9FF", ok="#4FD08A", calm="#2F9E6B", caution="#F0B54A",
        fault="#F0685C", note="#A9A4FF", past="#7B818B",
        display=("Geist", "sans-serif"), body=("Geist", "sans-serif"),
        mono=("Geist Mono", "monospace"),
        display_weight=600, display_case="none", display_tracking="-.035em",
        title_size="clamp(1.8rem, 2.8vw, 2.5rem)", standfirst_style="normal",
        radius="10px", atmosphere=False),
    Theme(
        key="signal", name="Signal",
        blurb="Depot signage. Condensed capitals, hazard yellow, square corners.",
        base="dark",
        ground="#0F0F0E", surface="#191918", raised="#232321", line="#34342F",
        text="#F3F1E7", muted="#A19F93",
        accent="#FFD21F", ok="#5FD37A", calm="#3FA45B", caution="#FF9F2E",
        fault="#FF5240", note="#6FB7E8", past="#8C8A7F",
        display=("Barlow Condensed", "sans-serif"), body=("Barlow", "sans-serif"),
        mono=("JetBrains Mono", "monospace"),
        display_weight=600, display_case="uppercase", display_tracking=".01em",
        title_size="clamp(2.3rem, 4.2vw, 3.7rem)", standfirst_style="normal",
        radius="2px", atmosphere=False),
    Theme(
        key="papier", name="Papier",
        blurb="Light, for the printed report. Warm paper, bottle-green ink.",
        base="light",
        ground="#F4F1EA", surface="#FBF9F4", raised="#E9E4D8", line="#D8D2C4",
        text="#1C1B18", muted="#6B665C",
        accent="#0F6B50", ok="#1F8259", calm="#3C9A70", caution="#B8791A",
        fault="#C4432B", note="#3566B8", past="#8A8474",
        display=("Instrument Serif", "serif"), body=("Instrument Sans", "sans-serif"),
        mono=("JetBrains Mono", "monospace"),
        display_weight=400, display_case="none", display_tracking="-.01em",
        title_size="clamp(2.4rem, 4.2vw, 3.7rem)", standfirst_style="italic",
        radius="4px", atmosphere=False),
)}

DEFAULT = "nocturne"


def get(key):
    """The theme for a key; anything unknown is the default."""
    return THEMES.get(key, THEMES[DEFAULT])


def load_choice(path):
    """The saved theme, or the default if nothing valid has been saved."""
    try:
        return get(path.read_text(encoding="utf-8").strip())
    except OSError:
        return THEMES[DEFAULT]


def save_choice(path, key):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(get(key).key, encoding="utf-8")


def rgb(colour):
    """(r, g, b) integers for a "#RRGGBB" colour."""
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def contrast(a, b):
    """WCAG contrast ratio between two "#RRGGBB" colours (1 to 21)."""
    def luminance(colour):
        channels = [c / 255 for c in rgb(colour)]
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
                  for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def heat_stops(theme):
    """The heat ramp, low to high: calm -> caution -> fault."""
    return (theme.calm, theme.caution, theme.fault)


def metric_colors(theme):
    """Both failure modes are faults, so neither gets the "ok" colour."""
    return {"empty_pct": theme.caution, "full_pct": theme.note,
            "bad_pct": theme.fault}


def source_colors(theme):
    """Datasets fade with age: the lockdown archive is the past, the live log is
    the live colour."""
    return {"archive2021": theme.past, "kaggle2025": theme.note, "live": theme.ok}


def font_stack(font):
    family, fallback = font
    return f"'{family}', {fallback}"


def native(theme):
    """Streamlit's own theme options. These reach what CSS cannot: the
    canvas-drawn tables, the widget colours and the basemap."""
    return {
        "theme.base": theme.base,
        "theme.primaryColor": theme.accent,
        "theme.backgroundColor": theme.ground,
        "theme.secondaryBackgroundColor": theme.surface,
        "theme.textColor": theme.text,
        "theme.linkColor": theme.accent,
        "theme.borderColor": theme.line,
        "theme.dataframeHeaderBackgroundColor": theme.surface,
        "theme.baseRadius": theme.radius,
        "theme.font": font_stack(theme.body),
        "theme.headingFont": font_stack(theme.display),
        "theme.codeFont": font_stack(theme.mono),
    }


def font_faces_css(theme):
    """@font-face rules for the families this theme uses, and no others."""
    rules = []
    for family in dict.fromkeys((theme.display[0], theme.body[0], theme.mono[0])):
        for file, weight, style in FONT_FACES[family]:
            rules.append(
                f"@font-face {{ font-family:'{family}'; font-style:{style}; "
                f"font-weight:{weight}; font-display:swap; "
                f"src:url('{FONT_URL}/{file}') format('woff2'); }}")
    return "\n".join(rules)


def variables_css(theme):
    """The :root block: every token the stylesheet reads."""
    atmosphere = (
        "radial-gradient(1100px 620px at 12% -8%, "
        "color-mix(in srgb, var(--accent) 7%, transparent), transparent 60%), "
        "radial-gradient(900px 600px at 108% 8%, "
        "color-mix(in srgb, var(--accent) 5%, transparent), transparent 55%)"
        if theme.atmosphere else "none")
    tokens = {
        "ground": theme.ground, "surface": theme.surface, "raised": theme.raised,
        "line": theme.line, "text": theme.text, "muted": theme.muted,
        "accent": theme.accent, "ok": theme.ok, "caution": theme.caution,
        "fault": theme.fault, "note": theme.note,
        "display": font_stack(theme.display), "body": font_stack(theme.body),
        "mono": font_stack(theme.mono),
        "display-weight": theme.display_weight,
        "display-case": theme.display_case,
        "display-tracking": theme.display_tracking,
        "title-size": theme.title_size,
        "standfirst-style": theme.standfirst_style,
        # An italic standfirst is set in the display face; an upright one reads
        # better in the body face (a condensed display face has no light weight).
        "standfirst-font": font_stack(
            theme.display if theme.standfirst_style == "italic" else theme.body),
        "radius": theme.radius,
        "atmosphere": atmosphere,
        "grain": "0.035" if theme.atmosphere else "0",
    }
    body = "\n".join(f"  --{name}: {value};" for name, value in tokens.items())
    return ":root {\n" + body + "\n}"


# Everything below reads tokens only: no colour, font or radius is written out.
STYLESHEET = """
.stApp { background: var(--atmosphere), var(--ground); }
.stApp::before {
  content:""; position:fixed; inset:0; z-index:0; pointer-events:none; opacity:var(--grain);
  mix-blend-mode:overlay;
  background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='120' height='120'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E");
}

html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] li { font-family: var(--body); color: var(--text); }
[data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li { line-height: 1.6; }

h1,h2,h3,h4 { font-family: var(--display) !important; font-weight:var(--display-weight) !important;
  letter-spacing:var(--display-tracking); text-transform:var(--display-case); color:var(--text); }
h2 { font-size:1.5rem; margin-top:.4rem; }
h3 { font-size:1.3rem; }
h4 { font-size:1.15rem; }

/* One readable measure. On a very wide screen an unbounded page turns every
   card into a long empty strip with a small number at one end. */
[data-testid="stMainBlockContainer"], .block-container { padding-top: 2.4rem; max-width: 1360px; }
[data-testid="stHeader"] { background: transparent; }

/* Numbers read as instruments: text-coloured mono on a card, the accent only on
   the edge, so a row of four stays calm and colour stays meaningful. */
[data-testid="stMetric"] {
  background: var(--surface); border:1px solid var(--line); border-radius:var(--radius);
  padding: .85rem 1rem .9rem; position:relative; overflow:hidden; min-height:7.4rem;
  animation: vrise .55s ease both;
}
[data-testid="stMetric"]::before {
  content:""; position:absolute; left:0; top:0; bottom:0; width:3px;
  background: color-mix(in srgb, var(--accent) 70%, var(--ground));
}
[data-testid="stMetricLabel"], [data-testid="stMetricLabel"] p {
  font-family: var(--mono) !important; font-size:.68rem !important; letter-spacing:.16em;
  text-transform:uppercase; color:var(--muted) !important;
}
[data-testid="stMetricValue"], [data-testid="stMetricValue"] p {
  font-family: var(--mono) !important; font-weight:600; color:var(--text);
  font-size:1.9rem; font-variant-numeric: tabular-nums; letter-spacing:-.02em;
}
[data-testid="stMetricDelta"], [data-testid="stMetricDelta"] * {
  font-family: var(--mono) !important; font-size:.76rem !important; color:var(--muted) !important;
}

/* Sidebar. The wordmark is drawn in the sidebar header, above the page nav. */
[data-testid="stSidebar"] { background: var(--surface); border-right:1px solid var(--line); }
[data-testid="stSidebar"] .block-container { padding-top: 1.2rem; }
[data-testid="stSidebarHeader"] { justify-content:flex-start; align-items:baseline; }
[data-testid="stSidebarHeader"]::before, [data-testid="stSidebarHeader"]::after {
  font-family:var(--display); font-weight:var(--display-weight); font-size:1.5rem; line-height:1;
  text-transform:var(--display-case); }
[data-testid="stSidebarHeader"]::before { content:"Vélib"; order:0; color:var(--text); }
[data-testid="stSidebarHeader"]::after { content:"."; order:1; color:var(--accent); }
[data-testid="stLogoSpacer"] { order:2; flex:1; }
[data-testid="stSidebarCollapseButton"] { order:3; }
[data-testid="stNavSectionHeader"], [data-testid="stNavSectionHeader"] * {
  font-family:var(--mono) !important; font-size:.62rem !important; letter-spacing:.26em;
  text-transform:uppercase; color:var(--muted) !important; }
[data-testid="stSidebarNavLink"] { border-radius:var(--radius); transition:background .15s ease; }
[data-testid="stSidebarNavLink"][aria-current="page"] {
  background: color-mix(in srgb, var(--accent) 10%, transparent); box-shadow: inset 2px 0 0 var(--accent); }
[data-testid="stSidebarNavLink"][aria-current="page"] span { color:var(--text); }

/* Theme picker: a labelled row of names, not a form control. */
[data-testid="stSidebar"] [data-testid="stRadio"] > label p {
  font-family:var(--mono); font-size:.62rem; letter-spacing:.26em; text-transform:uppercase;
  color:var(--muted); }
[data-testid="stSidebar"] [data-testid="stRadio"] [role="radiogroup"] {
  display:grid; grid-template-columns:1fr 1fr; gap:.15rem .5rem; }

/* Collector status panel. */
.vcollect { border:1px solid var(--line); border-left:3px solid var(--muted); border-radius:var(--radius);
  background:var(--ground); padding:.6rem .75rem .65rem; margin:0 0 .5rem; }
.vcollect span, .vcollect small { display:block; font-family:var(--mono); color:var(--muted); }
.vcollect span { font-size:.62rem; letter-spacing:.2em; text-transform:uppercase; }
.vcollect b { display:block; font-family:var(--body); font-weight:500; font-size:.9rem;
  color:var(--text); margin:.3rem 0 .2rem; line-height:1.3; }
.vcollect small { font-size:.68rem; line-height:1.45; }
.vcollect-on { border-left-color:var(--ok); }
.vcollect-on b { color:var(--ok); }
.vcollect-stalled { border-left-color:var(--caution); }
.vcollect-stalled b { color:var(--caution); }

/* Masthead. */
.vmast { margin:.1rem 0 1.5rem; animation: vrise .5s ease both; }
.vmast-kicker { display:flex; justify-content:space-between; align-items:center;
  font-family:var(--mono); font-size:.7rem; letter-spacing:.24em; text-transform:uppercase;
  color:var(--muted); border-bottom:1px solid var(--line); padding-bottom:.55rem; margin-bottom:.8rem; }
.vmast-live { color:var(--ok); display:inline-flex; align-items:center; gap:.45rem; }
.vmast-live::before { content:""; width:7px; height:7px; border-radius:50%; background:var(--ok);
  animation: vpulse 2s infinite; }
h1.vmast-title { font-size:var(--title-size); line-height:1.02; margin:0; padding:0; }
[data-testid="stMarkdownContainer"] p.vmast-standfirst { font-family:var(--standfirst-font);
  font-style:var(--standfirst-style); font-weight:400; text-transform:none; letter-spacing:0;
  color:var(--muted); font-size:1.1rem; line-height:1.45; margin:.6rem 0 0; max-width:64ch; }

/* Heat-ramp legend, and the landing page's index cards. */
.vlegend { margin:.35rem 0 .9rem; }
.vlegend-bar { height:10px; border-radius:var(--radius); box-shadow:inset 0 0 0 1px var(--line); }
.vlegend-ends { display:flex; justify-content:space-between; font-family:var(--mono);
  font-size:.66rem; letter-spacing:.14em; text-transform:uppercase; color:var(--muted); margin-top:.35rem; }
.vcard-num { font-family:var(--mono); font-size:.66rem; letter-spacing:.24em;
  color: color-mix(in srgb, var(--accent) 70%, var(--muted)); }
[data-testid="stMain"] [data-testid="stPageLink-NavLink"] { padding-left:0; }
[data-testid="stMain"] [data-testid="stPageLink-NavLink"] p {
  font-family:var(--display); font-weight:var(--display-weight); font-size:1.25rem;
  text-transform:var(--display-case); color:var(--text); }
[data-testid="stMain"] [data-testid="stPageLink-NavLink"]:hover { background:transparent; }
[data-testid="stMain"] [data-testid="stPageLink-NavLink"]:hover p { color:var(--accent); }

/* Rules, links, captions, selection. */
hr, [data-testid="stDivider"] hr { border-color: var(--line); }
[data-testid="stMarkdownContainer"] a { color:var(--accent);
  text-decoration-color: color-mix(in srgb, var(--accent) 40%, transparent); text-underline-offset:3px; }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {
  color:var(--muted) !important; font-size:.82rem; }
::selection { background: color-mix(in srgb, var(--accent) 28%, transparent); }

/* Inputs / expanders / tables / maps — one family of surfaces. */
[data-testid="stExpander"] { border:1px solid var(--line); border-radius:var(--radius); background:var(--surface); }
[data-testid="stExpander"] summary { font-family:var(--body); font-weight:500; }
[data-testid="stExpander"] summary:hover { color:var(--accent); }
[data-testid="stDataFrame"] { border:1px solid var(--line); border-radius:var(--radius); }
[data-testid="stDeckGlJsonChart"] { border:1px solid var(--line); border-radius:var(--radius); overflow:hidden; }
[data-baseweb="select"] > div, [data-testid="stNumberInput"] input, [data-testid="stTextInput"] input {
  background: var(--surface) !important; border-color: var(--line) !important; font-family:var(--mono); }

/* Alerts carry their severity on the edge: note, caution, fault, ok. The fill
   is a whisper of the same colour. */
[data-testid="stAlertContainer"] { border:1px solid var(--line); border-left:3px solid var(--note);
  border-radius:var(--radius); background: color-mix(in srgb, var(--note) 6%, var(--surface)) !important; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {
  border-left-color:var(--caution); background: color-mix(in srgb, var(--caution) 7%, var(--surface)) !important; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) {
  border-left-color:var(--fault); background: color-mix(in srgb, var(--fault) 8%, var(--surface)) !important; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) {
  border-left-color:var(--ok); background: color-mix(in srgb, var(--ok) 6%, var(--surface)) !important; }
[data-testid="stAlertContainer"] p, [data-testid="stAlertContainer"] li { color:var(--text); }

/* Buttons. */
.stButton > button, [data-testid="stDownloadButton"] > button {
  font-family:var(--mono); font-size:.78rem; letter-spacing:.06em; text-transform:uppercase;
  background:var(--surface); color:var(--text); border:1px solid var(--line); border-radius:var(--radius);
  transition:all .15s ease; }
.stButton > button:hover, [data-testid="stDownloadButton"] > button:hover {
  border-color:var(--accent); color:var(--accent); }

/* Scrollbar. */
::-webkit-scrollbar { width:11px; height:11px; }
::-webkit-scrollbar-track { background: var(--ground); }
::-webkit-scrollbar-thumb { background: var(--raised); border-radius:6px; border:2px solid var(--ground); }
::-webkit-scrollbar-thumb:hover { background: var(--line); }

@keyframes vrise { from { opacity:0; transform:translateY(9px); } to { opacity:1; transform:none; } }
@keyframes vpulse {
  0% { box-shadow:0 0 0 0 color-mix(in srgb, var(--ok) 55%, transparent); }
  70% { box-shadow:0 0 0 7px transparent; }
  100% { box-shadow:0 0 0 0 transparent; } }
@media (prefers-reduced-motion: reduce) {
  [data-testid="stMetric"], .vmast, .vmast-live::before { animation:none; }
}
"""


def css(theme):
    """The whole <style> block for a theme."""
    return ("<style>\n" + font_faces_css(theme) + "\n" + variables_css(theme)
            + STYLESHEET + "</style>")
```

- [ ] **Step 4: Replace `.streamlit/config.toml`**

```toml
# Fonts are served by the app itself, from static/fonts, so no page depends on a
# third-party font host.
[server]
enableStaticServing = true

# The first paint. These are the default theme's values (velib.themes, "nocturne")
# and a test keeps the two in step; picking another theme in the sidebar
# overrides them at runtime (velib.ui.apply_theme).
[theme]
base = "dark"
primaryColor = "#40E0A0"
backgroundColor = "#0E1413"
secondaryBackgroundColor = "#141C1A"
textColor = "#EAEDE8"
linkColor = "#40E0A0"
borderColor = "#28332F"
dataframeHeaderBackgroundColor = "#141C1A"
baseRadius = "12px"
font = "'IBM Plex Sans', sans-serif"
headingFont = "'Fraunces', serif"
codeFont = "'IBM Plex Mono', monospace"
```

- [ ] **Step 5: Run the tests**

Run: `python -m pytest tests/test_themes.py -q`
Expected: `35 passed`.

- [ ] **Step 6: Commit**

```bash
git add velib/themes.py tests/test_themes.py .streamlit/config.toml
git commit -m "feat(ui): four themes defined by role, with legibility tests"
```

---

### Task 3: The app reads the active theme, and the sidebar picks it

**Files:**
- Modify: `velib/config.py`, `velib/ui.py`
- Modify: `views/2_Time_patterns.py`, `views/3_Stations.py`, `views/4_Map.py`, `views/5_Era_comparison.py`, `views/6_Broken_bikes.py`, `views/7_Live_map.py`
- Test: `tests/conftest.py`, `tests/test_ui.py`, `tests/test_app.py`

The module-level colour constants in `ui.py` (`MINT`, `AMBER`, `RED`, `SKY`, `SAGE`, `PAPER`, `SOURCE_COLORS`, `METRIC_COLORS`, `HEAT_STOPS`, `HEAT_SCALE`, `LIVE_TOOLTIP_STYLE`, `LIVE_TOOLTIP_TEMPLATE`) become functions that read the active theme, because a constant is fixed at import and a theme is not. The whole stylesheet moves out of `ui.py` into `themes.py`.

- [ ] **Step 1: Update the tests first**

```diff
diff --git a/velib-explorer/tests/conftest.py b/velib-explorer/tests/conftest.py
index 5801bea..147ea98 100644
--- a/velib-explorer/tests/conftest.py
+++ b/velib-explorer/tests/conftest.py
@@ -2,3 +2,12 @@ import sys
 from pathlib import Path
 
 sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
+
+import pytest
+
+
+@pytest.fixture(autouse=True)
+def default_theme(tmp_path, monkeypatch):
+    """Tests see the default theme, not whichever was last picked in the app."""
+    from velib import config
+    monkeypatch.setattr(config, "THEME_FILE", tmp_path / "theme.txt")
diff --git a/velib-explorer/tests/test_app.py b/velib-explorer/tests/test_app.py
index 3c86d18..8f37a5e 100644
--- a/velib-explorer/tests/test_app.py
+++ b/velib-explorer/tests/test_app.py
@@ -11,3 +11,14 @@ def test_the_router_runs_and_lands_on_the_index():
     assert not app.exception
     assert any("Vélib′ Data Explorer" in block.value for block in app.markdown)
     assert [header.value for header in app.subheader] == ["The record", "The detector"]
+
+
+def test_picking_a_theme_in_the_sidebar_saves_it():
+    from velib import themes
+    app = AppTest.from_file(str(config.APP_ROOT / "app.py")).run(timeout=60)
+    picker = app.sidebar.radio[0]
+    assert picker.label == "Theme"
+    assert picker.options == [theme.name for theme in themes.THEMES.values()]
+    picker.set_value("papier").run(timeout=60)
+    assert not app.exception
+    assert themes.load_choice(config.THEME_FILE).key == "papier"
diff --git a/velib-explorer/tests/test_ui.py b/velib-explorer/tests/test_ui.py
index c9085c5..15cd95b 100644
--- a/velib-explorer/tests/test_ui.py
+++ b/velib-explorer/tests/test_ui.py
@@ -36,7 +36,7 @@ def test_coverage_handles_an_empty_dataset():
 
 import pandas as pd
 
-from velib import feeds, poller, ui
+from velib import config, feeds, poller, themes, ui
 
 
 def _snap_row(ts, station_id, lat, lon):
@@ -124,9 +124,9 @@ def test_a_just_started_collector_is_waiting_for_its_first_poll():
 
 def test_heat_ramp_runs_mint_to_amber_to_red():
     colours = ui.heat_columns(pd.Series([0.0, 0.5, 1.0]))
-    assert colours.loc[0].tolist() == [43, 158, 115]     # MINT_DIM
-    assert colours.loc[1].tolist() == [231, 181, 63]     # AMBER
-    assert colours.loc[2].tolist() == [242, 97, 79]      # RED
+    assert colours.loc[0].tolist() == [43, 158, 115]     # nocturne calm
+    assert colours.loc[1].tolist() == [231, 181, 63]     # nocturne caution
+    assert colours.loc[2].tolist() == [242, 97, 79]      # nocturne fault
 
 
 def test_heat_ramp_clamps_and_draws_a_missing_score_as_healthy():
@@ -145,9 +145,10 @@ def test_heat_columns_assign_straight_onto_a_frame():
 
 
 def test_charts_and_legend_use_the_same_ramp_as_the_maps():
-    assert [colour for _, colour in ui.HEAT_SCALE] == list(ui.HEAT_STOPS)
+    stops = themes.heat_stops(ui.theme())
+    assert [colour for _, colour in ui.heat_scale()] == list(stops)
     html = ui.heat_legend_html("0%", "17.5% or worse", "empty rate")
-    for stop in ui.HEAT_STOPS:
+    for stop in stops:
         assert stop in html
     for label in ("0%", "17.5% or worse", "empty rate"):
         assert label in html
@@ -162,8 +163,8 @@ def test_rate_columns_share_one_scale_and_follow_the_chart_colours():
     columns = ui.rate_columns(frame)
     assert columns["Empty %"]["type_config"]["max_value"] == 8.5
     assert columns["Full %"]["type_config"]["max_value"] == 8.5
-    assert columns["Empty %"]["type_config"]["color"] == ui.AMBER
-    assert columns["Full %"]["type_config"]["color"] == ui.SKY
+    assert columns["Empty %"]["type_config"]["color"] == ui.theme().caution
+    assert columns["Full %"]["type_config"]["color"] == ui.theme().note
 
 
 def test_bar_column_keeps_a_usable_scale_for_an_empty_or_all_zero_column():
@@ -187,7 +188,7 @@ def test_tooltip_accounts_for_every_dock_and_names_the_missing_ones():
     assert "16 docks" in html
     for count, label in ((12, "bikes available"), (0, "free docks"),
                          (4, "unaccounted")):
-        assert f">{count}</td><td style=\"color:{ui.PAPER}\">{label}" in html
+        assert f">{count}</td><td style=\"color:{ui.theme().text}\">{label}" in html
     assert "broken or not reporting" in html
     assert "Flagged" in html and "81%" in html
 
@@ -217,8 +218,8 @@ def test_tooltip_does_not_invent_free_docks_when_the_feed_over_counts():
     for, and the free-dock figure is what the feed implies, not clamped."""
     html = ui.live_tooltip_html(_tip_row(bikes=10, capacity=16, gap=-2,
                                          broken_estimate=0, flags="negative_gap"))
-    assert f'>8</td><td style="color:{ui.PAPER}">free docks' in html
-    assert f'>0</td><td style="color:{ui.PAPER}">unaccounted' in html
+    assert f'>8</td><td style="color:{ui.theme().text}">free docks' in html
+    assert f'>0</td><td style="color:{ui.theme().text}">unaccounted' in html
     assert '<div style="display:block;' in html      # the over-capacity note
 
 
@@ -236,7 +237,7 @@ def test_tooltip_values_are_plain_text_and_the_template_knows_them_all():
     assert list(fields.index) == list(ui.LIVE_TOOLTIP_FIELDS)
     for name, value in fields.items():
         assert isinstance(value, str) and "<" not in value and ">" not in value, name
-    placeholders = set(re.findall(r"{(.*?)}", ui.LIVE_TOOLTIP_TEMPLATE))
+    placeholders = set(re.findall(r"{(.*?)}", ui.live_tooltip_template()))
     assert placeholders == set(ui.LIVE_TOOLTIP_FIELDS) | {"station_name", "capacity", "bikes"}
 
 
@@ -245,3 +246,29 @@ def test_tooltip_hides_rather_than_omits_the_optional_sections():
     assert (renting["tip_signals_display"], renting["tip_over_display"]) == ("block", "none")
     closed = ui.live_tooltip_fields(_tip_row(flags="not_renting", is_flagged=False))
     assert closed["tip_signals_display"] == "none"
+
+
+def test_the_picked_theme_drives_every_colour_helper():
+    assert ui.theme().key == themes.DEFAULT
+    themes.save_choice(config.THEME_FILE, "papier")
+    papier = themes.THEMES["papier"]
+    assert ui.theme() is papier
+    hot = ui.heat_columns(pd.Series([1.0])).loc[0].tolist()
+    assert hot == list(themes.rgb(papier.fault))
+    assert ui.heat_scale()[-1] == [1.0, papier.fault]
+    assert ui.metric_colors()["empty_pct"] == papier.caution
+    assert ui.source_color_map()[ui.SOURCE_LABELS["live"]] == papier.ok
+    assert ui.bar_column("Score", 5)["type_config"]["color"] == papier.fault
+    assert ui.rgba(papier.ground, 220) == [244, 241, 234, 220]
+
+
+def test_the_tooltip_card_follows_the_picked_theme():
+    """deck.gl draws the tooltip outside the page stylesheet, so its colours are
+    written into the markup and must come from the active theme."""
+    themes.save_choice(config.THEME_FILE, "papier")
+    papier = themes.THEMES["papier"]
+    style = ui.live_tooltip_style()
+    assert (style["backgroundColor"], style["color"]) == (papier.surface, papier.text)
+    assert ui.live_tooltip_fields(_tip_row())["tip_color"] == papier.fault
+    html = ui.live_tooltip_html(_tip_row())
+    assert papier.muted in html and "#EAEDE8" not in html
```

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest tests/test_ui.py tests/test_app.py -q`
Expected: failures with `AttributeError: module 'velib.config' has no attribute 'THEME_FILE'` (from the new fixture).

- [ ] **Step 3: Add `THEME_FILE` to `velib/config.py`**

```diff
diff --git a/velib-explorer/velib/config.py b/velib-explorer/velib/config.py
index bb2d664..d9f9c00 100644
--- a/velib-explorer/velib/config.py
+++ b/velib-explorer/velib/config.py
@@ -17,6 +17,9 @@ KAGGLE_PARQUET = RAW_DIR / "kaggle_velib_dec2025.parquet"
 LIVE_CSV = RAW_DIR / "velib_extended.csv"
 
 ELEVATION_PARQUET = DATA_DIR / "station_elevation.parquet"
+# The look picked in the sidebar. A file, not session state, so it survives a
+# browser refresh and an app restart.
+THEME_FILE = DATA_DIR / "theme.txt"
 
 SOURCES = ("archive2021", "kaggle2025", "live")
 
```

- [ ] **Step 4: Rewrite the look section of `velib/ui.py`**

Change the import near the top of the file from `from velib import config` to `from velib import config, themes`.

Then replace everything from the `# Look and feel` banner down to (not including) `def masthead(` — the palette constants, the helpers, the tooltip block, `_THEME_CSS`, `_plotly_template()` and `apply_theme()` — with the following. `masthead()` and everything above the banner stay as they are.

```python
# --------------------------------------------------------------------------- #
# Look and feel.
#
# The looks themselves live in velib.themes: each names its colours by the job
# they do (ok / caution / fault / note ...), never by hue. Everything here reads
# the active theme, so no page hard-codes a colour and every page is correct in
# every theme. apply_theme() injects the CSS, a matching Plotly template and the
# sidebar picker; masthead() renders the one consistent page header.
# --------------------------------------------------------------------------- #

def theme():
    """The active theme: whichever was last picked in the sidebar."""
    return themes.load_choice(config.THEME_FILE)


def metric_colors():
    """Chart colours keyed by metric column: empty_pct, full_pct, bad_pct."""
    return themes.metric_colors(theme())


def source_color_map():
    """Plotly color_discrete_map keyed by the dataset labels the charts show."""
    return {SOURCE_LABELS[source]: colour
            for source, colour in themes.source_colors(theme()).items()}


def heat_scale():
    """The heat ramp as a Plotly continuous colour scale."""
    low, mid, high = themes.heat_stops(theme())
    return [[0.0, low], [0.5, mid], [1.0, high]]


def heat_columns(share):
    """r/g/b integer columns for a 0..1 share, on the active theme's heat ramp.

    Out-of-range shares clamp and missing ones read as 0, so a station with no
    score is drawn healthy rather than crashing the map layer.
    """
    clean = pd.to_numeric(share, errors="coerce").fillna(0.0).clip(0.0, 1.0)
    stops = [themes.rgb(colour) for colour in themes.heat_stops(theme())]
    return pd.DataFrame(
        {channel: np.interp(clean, [0.0, 0.5, 1.0], [stop[i] for stop in stops])
         .round().astype(int)
         for i, channel in enumerate("rgb")},
        index=clean.index)


def rgba(colour, alpha):
    """[r, g, b, a] for a map layer, from a theme colour and a 0-255 alpha."""
    return [*themes.rgb(colour), alpha]


def heat_legend_html(low, high, title=""):
    """The legend bar for the heat ramp: a gradient strip over three mono labels."""
    gradient = ", ".join(themes.heat_stops(theme()))
    return (
        '<div class="vlegend">'
        f'<div class="vlegend-bar" style="background:linear-gradient(90deg, {gradient})"></div>'
        f'<div class="vlegend-ends"><span>{low}</span><span>{title}</span>'
        f'<span>{high}</span></div></div>')


def heat_legend(low, high, title=""):
    st.markdown(heat_legend_html(low, high, title), unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# Live-map tooltip. A card in three parts — who and how suspect, where every
# dock is, and why it is suspect — instead of one run-on block of text.
# --------------------------------------------------------------------------- #

# What the dock gap is called everywhere a person reads it. The feed says how
# many docks hold a rentable bike and how many are free; the rest it does not
# account for, and it cannot say whether that is a broken bike locked in a
# dock or a dock that is dead or not reporting.
UNACCOUNTED_LABEL = "unaccounted"
UNACCOUNTED_NOTE = "broken or not reporting"

LIVE_TOOLTIP_FIELDS = (
    "tip_status", "tip_color", "tip_free", "tip_unaccounted", "tip_gap_color",
    "tip_over_display", "tip_signals_display", "tip_held", "tip_idle", "tip_since")


def live_tooltip_style():
    """The card's own box, in the active theme. deck.gl draws the tooltip
    outside the page's stylesheet, so it cannot use the CSS tokens."""
    active = theme()
    return {
        "backgroundColor": active.surface, "color": active.text,
        "border": f"1px solid {active.line}", "borderRadius": active.radius,
        "padding": "11px 13px 12px",
        "fontFamily": themes.font_stack(active.body), "fontSize": "12.5px",
        "lineHeight": "1.5", "boxShadow": "0 8px 24px rgba(0,0,0,.45)",
    }


def live_tooltip_template():
    """The card's markup, in the active theme.

    Streamlit inserts this template as HTML but HTML-escapes every {value} it
    substitutes into it, so all markup must live here and each placeholder must
    be a plain-text column (see live_tooltip_fields). Sections that only some
    stations have are switched with a display:{...} value, not by omitting HTML.
    """
    active = theme()
    mono = f"font-family:{themes.font_stack(active.mono)}"
    section = (f'<div style="{mono};font-size:9.5px;letter-spacing:.16em;'
               f'text-transform:uppercase;color:{active.muted};'
               f'border-top:1px solid {active.line};'
               'margin-top:9px;padding-top:8px;margin-bottom:3px">%s</div>')
    num = (f'<td style="{mono};text-align:right;padding-right:9px;'
           'font-variant-numeric:tabular-nums;color:%s">%s</td>')
    label = f'<td style="color:{active.muted};padding-right:14px">%s</td>'
    text = f'<td style="color:{active.text}">%s</td>'
    table = '<table style="border-collapse:collapse">%s</table>'
    return "".join([
        '<div style="font-weight:600;font-size:13.5px">{station_name}</div>',
        f'<div style="{mono};font-size:10.5px;letter-spacing:.08em;'
        'text-transform:uppercase;color:{tip_color}">{tip_status}</div>',
        section % "{capacity} docks",
        table % "".join([
            "<tr>", num % (active.text, "{bikes}"), text % "bikes available", "</tr>",
            "<tr>", num % (active.text, "{tip_free}"), text % "free docks", "</tr>",
            "<tr>", num % ("{tip_gap_color}", "{tip_unaccounted}"),
            text % (f'{UNACCOUNTED_LABEL} <span style="color:{active.muted}">'
                    f'— {UNACCOUNTED_NOTE}</span>'), "</tr>",
        ]),
        f'<div style="display:{{tip_over_display}};color:{active.muted};font-size:11px">'
        'The feed reports more than its capacity here.</div>',
        '<div style="display:{tip_signals_display}">',
        section % "Signals",
        table % "".join([
            "<tr>", label % "Gap held for", text % "{tip_held}", "</tr>",
            "<tr>", label % "Last rental", text % "{tip_idle}", "</tr>",
            "<tr>", label % "Since then", text % "{tip_since}", "</tr>",
        ]),
        '</div>',
    ])


def live_tooltip_fields(row):
    """The plain-text values live_tooltip_template() needs for one live-map
    station (a certainty_frame row plus the page's is_flagged / pct / idle_min).
    Returned as a Series so DataFrame.apply expands it into columns."""
    active = theme()
    flags = row["flags"] or ""
    out_of_service = "not_renting" in flags
    if out_of_service:
        status, color = "Out of service · not renting", active.muted
    elif row["is_flagged"]:
        status, color = f"Flagged · suspicion {row['pct']}%", active.fault
    else:
        status, color = f"Below the bar · suspicion {row['pct']}%", active.muted
    unaccounted = int(row["broken_estimate"])
    gap = row["gap"]
    free = "–" if pd.isna(gap) else str(int(row["capacity"]) - int(row["bikes"]) - int(gap))
    return pd.Series({
        "tip_status": status,
        "tip_color": color,
        "tip_free": free,
        "tip_unaccounted": str(unaccounted),
        "tip_gap_color": active.caution if unaccounted else active.text,
        "tip_over_display": "block" if "negative_gap" in flags else "none",
        "tip_signals_display": "none" if out_of_service else "block",
        "tip_held": f"{int(row['persistence'])} polls",
        "tip_idle": f"{row['idle_min']} min ago",
        "tip_since": (f"{row['expected_rentals']:.1f} expected at "
                      f"{row['rate_per_hour']:.1f}/hr, none seen"),
    })


def live_tooltip_html(row):
    """The card as the browser will build it: the template with each {value}
    HTML-escaped and substituted, exactly as Streamlit's deck.gl component does.
    For tests and previews; the page hands Streamlit the template and columns."""
    import re
    from html import escape
    values = {**dict(row), **live_tooltip_fields(row)}
    return re.sub(r"{(.*?)}", lambda m: escape(str(values[m.group(1)])),
                  live_tooltip_template())


def bar_column(label, ceiling, fmt="%.1f%%", color=None, width=None):
    """A table column drawn as a bar from 0 to `ceiling`. The bar is the fault
    colour unless told otherwise: most things worth a bar measure a failure."""
    if not ceiling > 0:
        ceiling = 1.0
    return st.column_config.ProgressColumn(
        label, format=fmt, min_value=0, max_value=float(ceiling),
        color=color or theme().fault, width=width)


def rate_columns(frame, names=("Empty %", "Full %"), fmt="%.2f%%"):
    """Bar columns for failure rates, all on one scale.

    Scaled to the largest value on show rather than 100: failure rates sit in
    the single digits, and against a 0-100 axis every bar is a sliver. Shared
    across the columns so a bar is the same share of the time in each. Empty and
    full take the same colours as on the charts.
    """
    active = theme()
    colours = {"Empty %": active.caution, "Full %": active.note}
    worst = frame[list(names)].max().max()
    return {name: bar_column(name, worst, fmt, colours.get(name))
            for name in names}


def chart(fig):
    """Render a Plotly figure with our template in charge. Streamlit's own chart
    theme (the default) would repaint the fonts and colours we set."""
    st.plotly_chart(fig, width="stretch", theme=None)


def index_card(number, page, label, blurb):
    """One entry on the landing page's index: a numbered, linked card."""
    with st.container(border=True, height="stretch"):
        st.markdown(f'<div class="vcard-num">{number}</div>', unsafe_allow_html=True)
        st.page_link(page, label=label)
        st.caption(blurb)


def _plotly_template(active):
    import plotly.graph_objects as go
    axis = dict(gridcolor=active.line, zerolinecolor=active.line,
                linecolor=active.line,
                title=dict(font=dict(size=12, color=active.muted)))
    return go.layout.Template(
        data=dict(
            scatter=[go.Scatter(line=dict(width=2.2), marker=dict(size=6))],
            bar=[go.Bar(marker=dict(line=dict(width=0)))]),
        layout=dict(
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font=dict(family=themes.font_stack(active.body), color=active.text,
                      size=13),
            title=dict(font=dict(family=themes.font_stack(active.display),
                                 color=active.text, size=20), x=0.01),
            colorway=[active.note, active.caution, active.ok, active.fault,
                      active.past],
            colorscale=dict(sequential=heat_scale()),
            barcornerradius=4,
            legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(size=12)),
            hoverlabel=dict(font=dict(family=themes.font_stack(active.mono),
                                      size=12, color=active.text),
                            bgcolor=active.surface, bordercolor=active.line),
            xaxis=axis, yaxis=axis,
            margin=dict(t=52, r=18, b=46, l=58),
        ))


def _sync_native_theme(active):
    """Point Streamlit's own theme options at the active theme; True if any
    changed. They reach what CSS cannot — the canvas-drawn tables, the widget
    colours, the basemap — and Streamlit only reads them at the start of a run,
    so a change needs one rerun. They are server-wide: this is a single-user
    local app, and the theme is a setting of the app, not of a browser tab.
    """
    from streamlit import config as st_config
    changed = False
    for option, value in themes.native(active).items():
        if st_config.get_option(option) != value:
            st_config.set_option(option, value)
            changed = True
    return changed


def _theme_picker(active):
    keys = list(themes.THEMES)

    def save():
        themes.save_choice(config.THEME_FILE, st.session_state["theme_choice"])

    with st.sidebar:
        st.radio("Theme", keys, index=keys.index(active.key), horizontal=True,
                 format_func=lambda key: themes.THEMES[key].name,
                 key="theme_choice", on_change=save)
        st.caption(active.blurb)


def apply_theme():
    """Apply the active theme: Streamlit's own options, the CSS, the Plotly
    default template and the sidebar picker. Call once at the top of every page,
    right after set_page_config."""
    import plotly.io as pio
    active = theme()
    if _sync_native_theme(active):
        st.rerun()
    pio.templates["velib"] = _plotly_template(active)
    base = "plotly_dark" if active.base == "dark" else "plotly_white"
    pio.templates.default = f"{base}+velib"
    st.markdown(themes.css(active), unsafe_allow_html=True)
    _theme_picker(active)
```

- [ ] **Step 5: Point the views at the helpers**

```diff
diff --git a/velib-explorer/views/2_Time_patterns.py b/velib-explorer/views/2_Time_patterns.py
index bad6630..62c918f 100644
--- a/velib-explorer/views/2_Time_patterns.py
+++ b/velib-explorer/views/2_Time_patterns.py
@@ -79,9 +79,9 @@ for source in sources:
 
     fig = go.Figure()
     fig.add_scatter(x=daily["ts"], y=daily["empty_pct"], name="Empty", mode="lines",
-                    line=dict(color=ui.METRIC_COLORS["empty_pct"]))
+                    line=dict(color=ui.metric_colors()["empty_pct"]))
     fig.add_scatter(x=daily["ts"], y=daily["full_pct"], name="Full", mode="lines",
-                    line=dict(color=ui.METRIC_COLORS["full_pct"]))
+                    line=dict(color=ui.metric_colors()["full_pct"]))
     fig.update_layout(title=ui.SOURCE_LABELS[source], height=280,
                       yaxis_title="% of the time", hovermode="x unified",
                       margin=dict(t=40, b=20))
diff --git a/velib-explorer/views/3_Stations.py b/velib-explorer/views/3_Stations.py
index d1a3f09..68eabf7 100644
--- a/velib-explorer/views/3_Stations.py
+++ b/velib-explorer/views/3_Stations.py
@@ -64,14 +64,14 @@ st.dataframe(
     column_config={
         **ui.rate_columns(table, ("Empty %", "Full %", "Either %"), "%.1f%%"),
         "Reported for %": ui.bar_column("Reported for %", 100, "%.0f%%",
-                                        color=ui.MINT),
+                                        color=ui.theme().ok),
     })
 
 st.subheader("Top 20")
 top = filtered.head(20)
 if not top.empty:
     fig = px.bar(top, x=mode, y="station_name", orientation="h",
-                 color=mode, color_continuous_scale=ui.HEAT_SCALE,
+                 color=mode, color_continuous_scale=ui.heat_scale(),
                  labels={mode: "% of the time", "station_name": ""},
                  hover_data=["coverage", "empty_pct", "full_pct"])
     fig.update_layout(height=620, yaxis=dict(autorange="reversed"),
@@ -115,7 +115,7 @@ if choice:
 
             hourly = metrics.by_hour(detail).reset_index()
             fig = px.line(hourly, x="hour", y=["empty_pct", "full_pct"],
-                          markers=True, color_discrete_map=ui.METRIC_COLORS,
+                          markers=True, color_discrete_map=ui.metric_colors(),
                           labels={"value": "% of the time",
                                   "hour": "Hour (UTC)", "variable": ""})
             fig.update_layout(height=340, title=f"{choice} — hour-of-day profile",
diff --git a/velib-explorer/views/4_Map.py b/velib-explorer/views/4_Map.py
index 2ca0aa3..09c2205 100644
--- a/velib-explorer/views/4_Map.py
+++ b/velib-explorer/views/4_Map.py
@@ -58,8 +58,10 @@ st.pydeck_chart(pdk.Deck(
         get_position="[lon, lat]", get_fill_color="[r, g, b, 200]",
         get_radius="radius", pickable=True, radius_min_pixels=3,
         radius_max_pixels=40,
-        # An ink outline keeps overlapping stations readable as separate dots.
-        stroked=True, get_line_color=[14, 20, 19, 220], line_width_min_pixels=1)],
+        # An outline in the page colour keeps overlapping stations readable
+        # as separate dots.
+        stroked=True, get_line_color=ui.rgba(ui.theme().ground, 220),
+        line_width_min_pixels=1)],
     initial_view_state=pdk.ViewState(latitude=float(stations["lat"].mean()),
                                      longitude=float(stations["lon"].mean()),
                                      zoom=12.4, pitch=0),
@@ -104,7 +106,7 @@ else:
         fig = px.scatter(
             joined, x="elevation_m", y=metric, hover_name="station_name",
             size="capacity", trendline="ols", color=metric,
-            color_continuous_scale=ui.HEAT_SCALE,
+            color_continuous_scale=ui.heat_scale(),
             labels={"elevation_m": "Elevation (m)",
                     metric: "% of the time"})
         fig.update_layout(height=440, coloraxis_showscale=False)
diff --git a/velib-explorer/views/5_Era_comparison.py b/velib-explorer/views/5_Era_comparison.py
index a13ba23..345a8e4 100644
--- a/velib-explorer/views/5_Era_comparison.py
+++ b/velib-explorer/views/5_Era_comparison.py
@@ -69,8 +69,8 @@ melted = headline.melt(id_vars="Dataset", value_vars=["Empty %", "Full %"],
                        var_name="Metric", value_name="Percent")
 fig = px.bar(melted, x="Dataset", y="Percent", color="Metric", barmode="group",
              text_auto=".2f",
-             color_discrete_map={"Empty %": ui.METRIC_COLORS["empty_pct"],
-                                 "Full %": ui.METRIC_COLORS["full_pct"]})
+             color_discrete_map={"Empty %": ui.metric_colors()["empty_pct"],
+                                 "Full %": ui.metric_colors()["full_pct"]})
 fig.update_layout(height=400, yaxis_title="% of the time")
 ui.chart(fig)
 
diff --git a/velib-explorer/views/6_Broken_bikes.py b/velib-explorer/views/6_Broken_bikes.py
index d7e666f..e70be59 100644
--- a/velib-explorer/views/6_Broken_bikes.py
+++ b/velib-explorer/views/6_Broken_bikes.py
@@ -72,8 +72,10 @@ st.dataframe(
     table.round(3), width="stretch", hide_index=True, height=440,
     column_config={
         "Idle (min)": st.column_config.NumberColumn("Idle (min)", format="%.0f"),
-        "Staleness": ui.bar_column("Staleness", 1, "%.2f", color=ui.AMBER),
-        "Gap score": ui.bar_column("Gap score", 1, "%.2f", color=ui.AMBER),
+        "Staleness": ui.bar_column("Staleness", 1, "%.2f",
+                                   color=ui.theme().caution),
+        "Gap score": ui.bar_column("Gap score", 1, "%.2f",
+                                   color=ui.theme().caution),
         "Score": ui.bar_column("Score", table["Score"].max(), "%.2f"),
     })
 
@@ -141,7 +143,8 @@ if not mappable.empty:
                           get_position="[lon, lat]",
                           get_fill_color="[r, g, b, 200]", get_radius="radius",
                           pickable=True, radius_min_pixels=4,
-                          stroked=True, get_line_color=[14, 20, 19, 220],
+                          stroked=True,
+                          get_line_color=ui.rgba(ui.theme().ground, 220),
                           line_width_min_pixels=1)],
         initial_view_state=pdk.ViewState(
             latitude=float(mappable["lat"].mean()),
diff --git a/velib-explorer/views/7_Live_map.py b/velib-explorer/views/7_Live_map.py
index a5f33c2..64ad7c6 100644
--- a/velib-explorer/views/7_Live_map.py
+++ b/velib-explorer/views/7_Live_map.py
@@ -138,14 +138,15 @@ def render_live():
     cf["idle_min"] = cf["idle_minutes"].round(0).astype(int)
     cf[["r", "g", "b"]] = ui.heat_columns(share)
     cf["a"] = 215
-    cf[["lr", "lg", "lb", "la"]] = [234, 237, 232, 235]
+    look = ui.theme()
+    cf[["lr", "lg", "lb", "la"]] = ui.rgba(look.text, 235)
     cf["radius"] = 24 + 28 * cf["broken_estimate"].clip(upper=8)
     dim = (~out_of_service) & (~flagged)
-    cf.loc[dim, ["r", "g", "b", "a"]] = [86, 112, 104, 120]
-    cf.loc[dim, ["lr", "lg", "lb", "la"]] = [147, 160, 154, 190]
+    cf.loc[dim, ["r", "g", "b", "a"]] = ui.rgba(look.muted, 110)
+    cf.loc[dim, ["lr", "lg", "lb", "la"]] = ui.rgba(look.muted, 220)
     cf.loc[dim, "radius"] = 14
-    cf.loc[out_of_service, ["r", "g", "b", "a"]] = [130, 130, 130, 35]
-    cf.loc[out_of_service, ["lr", "lg", "lb", "la"]] = [147, 160, 154, 210]
+    cf.loc[out_of_service, ["r", "g", "b", "a"]] = ui.rgba(look.muted, 25)
+    cf.loc[out_of_service, ["lr", "lg", "lb", "la"]] = ui.rgba(look.muted, 220)
     cf.loc[out_of_service, "radius"] = 15
 
     cf[list(ui.LIVE_TOOLTIP_FIELDS)] = cf.apply(ui.live_tooltip_fields, axis=1)
@@ -160,8 +161,8 @@ def render_live():
         initial_view_state=pdk.ViewState(
             latitude=float(cf["lat"].mean()), longitude=float(cf["lon"].mean()),
             zoom=15.1, pitch=0),
-        tooltip={"html": ui.LIVE_TOOLTIP_TEMPLATE,
-                 "style": ui.LIVE_TOOLTIP_STYLE},
+        tooltip={"html": ui.live_tooltip_template(),
+                 "style": ui.live_tooltip_style()},
         map_style=None)
     # The focus box is ~1.3 km square; a full-width map stretches it into a thin
     # strip and the cluster becomes unreadable. Keep the map in a near-square
```

- [ ] **Step 6: Run the tests**

Run: `python -m pytest -q`
Expected: `1 failed, 236 passed`.

Run: `grep -rnE "ui\.(MINT|AMBER|RED|SKY|SAGE|PAPER|METRIC_COLORS|HEAT_SCALE|HEAT_STOPS|SOURCE_COLORS|LIVE_TOOLTIP_STYLE|LIVE_TOOLTIP_TEMPLATE)" views tests velib`
Expected: no output.

- [ ] **Step 7: Look at it**

Restart Streamlit and open `http://localhost:8501/Live_map`. Under the navigation there is a **Theme** group with four names in a 2×2 grid and a one-line description of the active one. For each theme check:

- The page, the sidebar, the table, the sliders and the basemap all change together (Papier gives a light basemap and light tables).
- The title is in the theme's display face — Signal's is in condensed capitals.
- Hover a station on the map: the tooltip card is in the theme's colours.
- Refresh the browser: the theme is still the one you picked.
- Open another page from the sidebar: same theme, picker shows it selected.

- [ ] **Step 8: Commit**

```bash
git add velib/config.py velib/ui.py views tests/conftest.py tests/test_ui.py tests/test_app.py
git commit -m "feat(ui): pick a theme from the sidebar; every colour comes from the active theme"
```

---

### Task 4: Document it

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Replace the `## Look and feel` section**

Replace the section (up to, not including, `## Known limitation: colliding station names`) with:

```markdown
## Look and feel

The app has four looks, picked from **Theme** in the sidebar: **Nocturne**
(ink-green, serif headlines), **Graphite** (neutral, one typeface), **Signal**
(condensed capitals, hazard yellow) and **Papier** (light, for the printed
report). The choice is saved to `data/theme.txt`, so it survives a refresh and a
restart. It is a setting of the app, not of a browser tab: Streamlit's own theme
options are server-wide, so everyone looking at the same server sees the same
theme.

A theme is one entry in `velib/themes.py`. It names its colours by the job they
do — `ok`, `caution`, `fault`, `note`, `accent` … — never by hue, and
`tests/test_themes.py` checks every theme for legibility and completeness. To add
a look, add a `Theme(...)` there; nothing else needs to change. Views never
hard-code a colour; they use:

- **Heat ramp** — `ui.heat_columns(share)` for map dots, `ui.heat_scale()` for
  Plotly continuous colour, `ui.heat_legend(low, high, title)` for the bar under
  a map. Calm → caution → fault.
- **Metrics** — `ui.metric_colors()`: empty is the caution colour, full the note
  colour, either the fault colour.
- **Datasets** — `ui.source_color_map()`: the archive is the "past" colour, the
  live log the "ok" colour.
- **Tables** — `ui.rate_columns(frame)` and `ui.bar_column(label, ceiling)`.
- **Charts** — `ui.chart(fig)`, never `st.plotly_chart` directly: Streamlit's
  default chart theme would repaint the template.
- **Anything else** — `ui.theme()` for the active theme, `ui.rgba(colour, alpha)`
  for a map layer.

Fonts are shipped in `static/fonts` and served by the app itself
(`server.enableStaticServing`), so the pages do not depend on a third-party font
host. Restart Streamlit after changing `.streamlit/config.toml`.

Views live in `views/` and are registered, grouped and titled in `app.py`. The
directory is deliberately not called `pages/`: with that name Streamlit serves a
deep link on a freshly started server without running `app.py`, and the grouped
navigation disappears.
```

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "docs: the themes, and how to add one"
```

---

## Out of scope

- Per-browser themes. Streamlit's theme options are server-wide; a per-tab theme would lose the tables, widgets and basemap, which only those options can restyle.
- A custom basemap. Each theme uses Streamlit's stock dark or light tiles.
- Removing the themes that are not chosen. Once one is picked as the keeper, the others are one `Theme(...)` entry each (plus their font files) to delete.
