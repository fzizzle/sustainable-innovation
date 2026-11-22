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
        key="zinc", name="Zinc",
        blurb="Light working surface. Colour only where it means something.",
        base="light",
        ground="#E8ECEB", surface="#FFFFFF", raised="#DCE2E1", line="#C5CDCF",
        text="#1C2B33", muted="#56656C",
        accent="#1C2B33", ok="#3C8D4E", calm="#5E9C6C", caution="#B07A0E",
        fault="#C7372F", note="#2F74B5", past="#7A858A",
        display=("IBM Plex Sans", "sans-serif"), body=("IBM Plex Sans", "sans-serif"),
        mono=("IBM Plex Mono", "monospace"),
        display_weight=600, display_case="none", display_tracking="-.01em",
        title_size="1.75rem", standfirst_style="normal",
        radius="4px", atmosphere=False),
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

DEFAULT = "zinc"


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


def ink(colour: str, theme) -> str:
    """A text-legible shade of `colour` on both ground and surface (WCAG AA 4.5:1).

    Returns `colour` unchanged when it already passes; otherwise mixes it
    towards `theme.text` in steps of 0.05 until both surfaces pass.
    """
    surfaces = (theme.ground, theme.surface)
    if all(contrast(colour, surface) >= 4.5 for surface in surfaces):
        return colour
    src, dst = rgb(colour), rgb(theme.text)
    for step in range(1, 21):
        t = step * 0.05
        mixed = "#{:02X}{:02X}{:02X}".format(
            *(round(a + (b - a) * t) for a, b in zip(src, dst)))
        if all(contrast(mixed, surface) >= 4.5 for surface in surfaces):
            return mixed
    return theme.text


# Machado, Oliveira and Fernandes (2009), severity 1.0, applied to linear RGB.
COLOUR_BLINDNESS = {
    "deuteranopia": ((0.367322, 0.860646, -0.227968),
                     (0.280085, 0.672501, 0.047413),
                     (-0.011820, 0.042940, 0.968881)),
    "protanopia": ((0.152286, 1.052583, -0.204868),
                   (0.114503, 0.786281, 0.099216),
                   (-0.003882, -0.048116, 1.051998)),
}


def _linear(channel):
    channel /= 255
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4


def _lab(linear_rgb):
    """CIE L*a*b* (D65) of a linear-RGB triple."""
    r, g, b = (min(max(c, 0.0), 1.0) for c in linear_rgb)
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def seen_as(colour, deficiency=None):
    """L*a*b* of a "#RRGGBB" colour, as a viewer with this colour-vision
    deficiency would see it (None: normal vision)."""
    linear = [_linear(c) for c in rgb(colour)]
    if deficiency:
        matrix = COLOUR_BLINDNESS[deficiency]
        linear = [sum(m * c for m, c in zip(row, linear)) for row in matrix]
    return _lab(linear)


def colour_difference(a, b, deficiency=None):
    """CIE76 ΔE between two colours, optionally under simulated colour
    blindness. About 2 is just noticeable; above 15 is easy to tell apart."""
    return sum((p - q) ** 2 for p, q in zip(seen_as(a, deficiency),
                                            seen_as(b, deficiency))) ** 0.5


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
        "caution-ink": ink(theme.caution, theme),
        "fault-ink": ink(theme.fault, theme),
        "note-ink": ink(theme.note, theme),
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

html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] li { font-family: var(--body); color: var(--text); }
[data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li { line-height: 1.55; }
[data-testid="stMarkdownContainer"] p { max-width: 80ch; }
body, .stApp { font-variant-numeric: tabular-nums; }

h1,h2,h3,h4 { font-family: var(--display) !important; font-weight:var(--display-weight) !important;
  letter-spacing:var(--display-tracking); text-transform:var(--display-case); color:var(--text); }
[data-testid="stMain"] h2 { font-size:1.25rem !important; margin-top:.4rem; }
[data-testid="stMain"] h3 { font-size:1.15rem !important; padding-top:1rem !important; }
[data-testid="stSidebar"] h3 { font-size:1rem !important; }
h4 { font-size:1rem; }

[data-testid="stMainBlockContainer"], .block-container { padding-top: 2rem; max-width: 1400px; }
[data-testid="stHeader"] { background: transparent; }

/* Figures: label above, value below, no card. Colour is kept for meaning. */
[data-testid="stMetricLabel"], [data-testid="stMetricLabel"] p {
  font-size:.82rem !important; color:var(--muted) !important; }
[data-testid="stMetricValue"], [data-testid="stMetricValue"] p {
  font-weight:600; color:var(--text); font-size:1.55rem; }
[data-testid="stMetricDelta"], [data-testid="stMetricDelta"] * {
  font-size:.8rem !important; color:var(--muted) !important; }

/* Sidebar: the product name above the page links. */
[data-testid="stSidebar"] { background: var(--surface); border-right:1px solid var(--line); }
[data-testid="stSidebar"] .block-container { padding-top: 1.2rem; }
[data-testid="stSidebarHeader"] { justify-content:flex-start; align-items:baseline; }
[data-testid="stSidebarHeader"]::before { content:"Vélib′ maintenance"; order:0; color:var(--text);
  font-family:var(--display); font-weight:var(--display-weight); font-size:1.05rem; }
[data-testid="stLogoSpacer"] { order:2; flex:1; }
[data-testid="stSidebarCollapseButton"] { order:3; }
[data-testid="stSidebarNavLink"] { border-radius:var(--radius); }
[data-testid="stSidebarNavLink"][aria-current="page"] {
  background: var(--raised); box-shadow: inset 3px 0 0 var(--accent); }
[data-testid="stSidebarNavLink"][aria-current="page"] span { color:var(--text); font-weight:600; }

/* Page header: what the page is on the left, what data it shows on the right. */
.vhead { display:flex; flex-wrap:wrap; justify-content:space-between; align-items:baseline;
  gap:.3rem 2rem; border-bottom:1px solid var(--line); padding-bottom:.7rem; margin:0 0 1.1rem; }
h1.vhead-title { font-size:var(--title-size); line-height:1.15; margin:0; padding:0; }
.vhead-scope { color:var(--muted); font-size:.88rem; }
[data-testid="stMarkdownContainer"] p.vhead-lede { color:var(--text); font-size:1rem; margin:-.3rem 0 1rem; }

/* The dock strip: one cell per dock, as the station stands. */
.vstrip { display:flex; flex-wrap:wrap; gap:2px; margin:.25rem 0 0; max-width:100%; }
.vstrip i { width:9px; height:14px; border-radius:1px; display:block; }
.vstrip i.m { background:var(--ok); }
.vstrip i.e { background:var(--note); }
.vstrip i.f { box-shadow:inset 0 0 0 1px var(--line); }
.vstrip i.u { background:repeating-linear-gradient(135deg, var(--fault) 0 3px, color-mix(in srgb, var(--fault) 35%, var(--surface)) 3px 5px); }
.vround { list-style:none; margin:0; padding:0; border-top:1px solid var(--line); }
.vround li { display:grid; grid-template-columns:2rem 1fr auto; gap:.1rem .6rem;
  padding:.55rem 0 .6rem; border-bottom:1px solid var(--line); align-items:baseline; }
.vround .n { color:var(--muted); font-size:.85rem; }
.vround .name { font-weight:600; font-size:.95rem; }
.vround .gap { font-weight:600; font-size:1.1rem; color:var(--fault-ink); text-align:right; }
.vround .name small.leg { display:block; font-weight:400; font-size:.75rem; color:var(--muted); }
.vround .gap small { display:block; font-weight:400; font-size:.75rem; color:var(--muted); }
.vround .strip { grid-column:2 / 4; }
.vkeyrow { display:flex; flex-wrap:wrap; gap:.2rem 1.1rem; font-size:.8rem; color:var(--muted);
  margin:.5rem 0 .2rem; }
.vkeyrow i { display:inline-block; width:9px; height:12px; border-radius:1px; margin-right:.35rem;
  vertical-align:-1px; }
.vkeyrow i.m { background:var(--ok); } .vkeyrow i.e { background:var(--note); }
.vkeyrow i.f { box-shadow:inset 0 0 0 1px var(--line); } .vkeyrow i.u { background:repeating-linear-gradient(135deg, var(--fault) 0 3px, color-mix(in srgb, var(--fault) 35%, var(--surface)) 3px 5px); }

/* The round's rows open their station: an invisible button covers each row. */
[class*="st-key-round_row_"] { position:relative; gap:0; }
.st-key-round_list { gap:0; border-top:1px solid var(--line); }
[class*="st-key-round_row_"] .vround { border-top:none; }
[class*="st-key-round_row_"] .stElementContainer:has(.stButton) {
  position:absolute; inset:0; width:auto; height:auto; z-index:1; }
[class*="st-key-round_row_"] .stButton, [class*="st-key-round_row_"] .stButton button {
  width:100%; height:100%; }
[class*="st-key-round_row_"] .stButton button { opacity:0; cursor:pointer; }
[class*="st-key-round_row_"]:hover .vround li { background:var(--raised); }
[class*="st-key-round_row_"]:has(button:focus-visible) { outline:2px solid var(--note); outline-offset:1px; }
.vround li.sel { background:var(--raised); box-shadow:inset 3px 0 0 var(--text); }
.vround li { padding-left:.25rem; padding-right:.25rem; }

/* How old the data is, beside the page title. */
.vfresh { display:inline-flex; align-items:center; gap:.4rem; font-size:.82rem; font-weight:600;
  padding:.12rem .55rem; border-radius:var(--radius); border:1px solid var(--line);
  background:var(--surface); color:var(--text); white-space:nowrap; }
.vfresh::before { content:""; width:.55rem; height:.55rem; border-radius:50%; background:var(--muted); }
.vfresh-live::before { background:var(--ok); }
.vfresh-delayed::before { background:var(--caution); }
.vfresh-stale { border-color:var(--fault); }
.vfresh-stale::before { background:var(--fault); border-radius:1px; }
.vhead-right { display:flex; flex-wrap:wrap; align-items:baseline; gap:.3rem .9rem; }

/* Phones: on the detector, the round comes before the map. */
@media (max-width: 640px) {
  .st-key-det_layout [data-testid="stHorizontalBlock"] { flex-direction:column-reverse; }
}

/* Heat-ramp legend. */
.vlegend { margin:.35rem 0 .9rem; }
.vlegend-bar { height:8px; border-radius:var(--radius); box-shadow:inset 0 0 0 1px var(--line); }
.vlegend-ends { display:flex; justify-content:space-between; font-size:.78rem; color:var(--muted);
  margin-top:.3rem; }

/* Station panel under the map. */
.vday-name { font-family:var(--display); font-weight:var(--display-weight); font-size:1.25rem;
  line-height:1.2; color:var(--text); }
.vday-status { font-size:.85rem; color:var(--muted); margin-top:.25rem; }
.vstats { display:flex; flex-wrap:wrap; gap:.5rem 2.2rem; margin:.8rem 0 .1rem; padding-top:.7rem;
  border-top:1px solid var(--line); }
.vstats b { display:block; font-weight:600; font-size:1.25rem; color:var(--text); }
.vstats span { font-size:.78rem; color:var(--muted); }

/* Why a station is, or is not, flagged. */
.vwhy { border-top:1px solid var(--line); margin-top:.8rem; padding-top:.7rem; }
.vwhy-title { font-weight:600; font-size:.9rem; }
.vwhy-label { font-size:.8rem; color:var(--muted); }
.vwhy-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(15rem, 1fr)); gap:.8rem;
  margin-top:.6rem; }
.vwhy-card { background:var(--ground); border:1px solid var(--line); border-radius:var(--radius);
  padding:.7rem .85rem .75rem; }
.vwhy-big { font-weight:600; font-size:1.4rem; line-height:1.15; color:var(--text); margin:.15rem 0 .5rem; }
.vwhy-big small { font-weight:400; font-size:.78rem; color:var(--muted); }
[data-testid="stMarkdownContainer"] .vwhy p { color:var(--muted); font-size:.82rem; line-height:1.45;
  margin:.6rem 0 0; }
.vwhy .vwhy-met { color:var(--text); }
.vwhy .vwhy-unmet { color:var(--muted); }
.vwhy-since { font-size:.86rem; color:var(--text); margin-top:.7rem; }
.vdocks { display:flex; flex-wrap:wrap; gap:2px; }
.vdock { width:9px; height:14px; border-radius:1px; }
.vdock-key { display:flex; flex-wrap:wrap; gap:.2rem .9rem; margin-top:.45rem; font-size:.78rem;
  color:var(--muted); }
.vkey { display:inline-block; width:8px; height:12px; vertical-align:-1px; border-radius:1px; margin-right:.35rem; }
.vdock-bike { background:var(--ok); }
.vdock-gap { background:repeating-linear-gradient(135deg, var(--caution) 0 3px, color-mix(in srgb, var(--caution) 35%, var(--surface)) 3px 5px); }
.vdock-flag { background:repeating-linear-gradient(135deg, var(--fault) 0 3px, color-mix(in srgb, var(--fault) 35%, var(--surface)) 3px 5px); }
.vdock-free { box-shadow:inset 0 0 0 1px var(--line); }
.vmeter { position:relative; display:flex; height:10px; border-radius:var(--radius);
  background:var(--raised); }
.vmeter i { height:100%; }
.vmeter i:first-child { border-radius:var(--radius) 0 0 var(--radius); }
.vmeter b { position:absolute; top:-4px; bottom:-4px; width:2px; background:var(--text); }
i.vmeter-gap { background:var(--caution); }
i.vmeter-silence { background:var(--note); }
.vmeter-key { display:flex; gap:1rem; font-size:.78rem; margin-top:.35rem; }
span.vmeter-gap { color:var(--caution-ink); }
span.vmeter-silence { color:var(--note-ink); }

/* Rules, links, captions, selection. */
hr, [data-testid="stDivider"] hr { border-color: var(--line); }
[data-testid="stMarkdownContainer"] a { color:var(--note-ink); text-underline-offset:3px; }
/* Streamlit fades captions to 60%, which takes muted text below WCAG AA; the
   muted token is already the lightest legible grey. */
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {
  color:var(--muted) !important; font-size:.84rem; opacity:1 !important; }
::selection { background: color-mix(in srgb, var(--note) 25%, transparent); }

/* Inputs, expanders, tables and maps: one family of surfaces. */
[data-testid="stExpander"] { border:1px solid var(--line); border-radius:var(--radius); background:var(--surface); }
[data-testid="stExpander"] summary { font-family:var(--body); font-weight:600; }
[data-testid="stDataFrame"] { border:1px solid var(--line); border-radius:var(--radius); }
[data-testid="stDeckGlJsonChart"] { border:1px solid var(--line); border-radius:var(--radius); }
[data-testid="stDeckGlJsonChart"] canvas, [data-testid="stDeckGlJsonChart"] .maplibregl-map,
[data-testid="stDeckGlJsonChart"] .mapboxgl-map { border-radius:var(--radius); }
[data-baseweb="select"] > div, [data-testid="stNumberInput"] input, [data-testid="stTextInput"] input {
  background: var(--surface) !important; border-color: var(--line) !important; }
[data-testid="stCode"], code { font-family:var(--mono); }
:focus-visible { outline:2px solid var(--note) !important; outline-offset:2px; }

/* Alerts carry their severity on the edge. */
[data-testid="stAlertContainer"] { border:1px solid var(--line); border-left:3px solid var(--note);
  border-radius:var(--radius); background: var(--surface) !important; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) { border-left-color:var(--caution); }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) { border-left-color:var(--fault); }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) { border-left-color:var(--ok); }
[data-testid="stAlertContainer"] p, [data-testid="stAlertContainer"] li { color:var(--text); }

.stButton > button, [data-testid="stDownloadButton"] > button {
  font-family:var(--body); font-weight:500; background:var(--surface); color:var(--text);
  border:1px solid var(--line); border-radius:var(--radius); }
.stButton > button:hover, [data-testid="stDownloadButton"] > button:hover { border-color:var(--text); }
"""


def css(theme):
    """The whole <style> block for a theme."""
    return ("<style>\n" + font_faces_css(theme) + "\n" + variables_css(theme)
            + STYLESHEET + "</style>")
