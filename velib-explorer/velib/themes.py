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

DEFAULT = "graphite"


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

/* Station-day panel under the live map. */
.vday-name { font-family:var(--display); font-weight:var(--display-weight); font-size:1.6rem;
  line-height:1.1; letter-spacing:var(--display-tracking); text-transform:var(--display-case);
  color:var(--text); }
.vday-status { font-family:var(--mono); font-size:.68rem; letter-spacing:.14em;
  text-transform:uppercase; color:var(--muted); margin-top:.4rem; }
.vstats { display:flex; flex-wrap:wrap; gap:.5rem 2.4rem; margin:.9rem 0 .1rem; padding-top:.8rem;
  border-top:1px solid var(--line); }
.vstats b { display:block; font-family:var(--mono); font-weight:600; font-size:1.4rem;
  color:var(--text); font-variant-numeric:tabular-nums; }
.vstats span { font-family:var(--mono); font-size:.62rem; letter-spacing:.16em;
  text-transform:uppercase; color:var(--muted); }

/* Why a station is, or is not, flagged: three evidence cards. */
.vwhy { border-top:1px solid var(--line); margin-top:.9rem; padding-top:.8rem; }
.vwhy-title, .vwhy-label { font-family:var(--mono); font-size:.66rem; letter-spacing:.16em;
  text-transform:uppercase; }
.vwhy-label { color:var(--muted); }
.vwhy-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(15rem, 1fr)); gap:.8rem;
  margin-top:.6rem; }
.vwhy-card { background:var(--ground); border:1px solid var(--line); border-radius:var(--radius);
  padding:.75rem .9rem .8rem; }
.vwhy-big { font-family:var(--mono); font-weight:600; font-size:1.7rem; line-height:1.15;
  color:var(--text); font-variant-numeric:tabular-nums; margin:.15rem 0 .55rem; }
.vwhy-big small { font-weight:400; font-size:.78rem; color:var(--muted); }
[data-testid="stMarkdownContainer"] .vwhy p { color:var(--muted); font-size:.8rem; line-height:1.45;
  margin:.6rem 0 0; }
.vwhy .vwhy-met { color:var(--text); }
.vwhy .vwhy-unmet { color:var(--muted); }
.vwhy-since { font-size:.86rem; color:var(--text); margin-top:.7rem; }
/* One square per dock, as the station stands now. */
.vdocks { display:flex; flex-wrap:wrap; gap:3px; }
.vdock { width:11px; height:11px; border-radius:2px; }
.vdock-key { display:flex; flex-wrap:wrap; gap:.2rem .9rem; margin-top:.45rem;
  font-family:var(--mono); font-size:.66rem; color:var(--muted); }
.vkey { display:inline-block; width:8px; height:8px; border-radius:2px; margin-right:.35rem; }
.vdock-bike { background:var(--ok); }
.vdock-gap { background:var(--caution); }
.vdock-flag { background:var(--fault); }
.vdock-free { box-shadow:inset 0 0 0 1px var(--muted); opacity:.55; }
/* A 0-to-1 meter; the mark is the confidence bar. */
.vmeter { position:relative; display:flex; height:11px; border-radius:var(--radius);
  background:var(--raised); }
.vmeter i { height:100%; }
.vmeter i:first-child { border-radius:var(--radius) 0 0 var(--radius); }
.vmeter b { position:absolute; top:-4px; bottom:-4px; width:2px; background:var(--text); }
i.vmeter-gap { background:var(--caution); }
i.vmeter-silence { background:var(--note); }
.vmeter-key { display:flex; gap:1rem; font-family:var(--mono); font-size:.66rem; margin-top:.35rem; }
span.vmeter-gap { color:var(--caution); }
span.vmeter-silence { color:var(--note); }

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
/* The map's corners are rounded on its layers, not by clipping the container:
   the hover card is drawn inside it and must be free to overhang the edge. */
[data-testid="stDeckGlJsonChart"] { border:1px solid var(--line); border-radius:var(--radius); }
[data-testid="stDeckGlJsonChart"] canvas, [data-testid="stDeckGlJsonChart"] .maplibregl-map,
[data-testid="stDeckGlJsonChart"] .mapboxgl-map { border-radius:var(--radius); }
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
