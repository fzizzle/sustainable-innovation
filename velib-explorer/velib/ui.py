"""Shared Streamlit helpers. No analysis logic lives here."""

from datetime import datetime, timezone

import numpy as np
import pandas as pd
import streamlit as st

from velib import config

SOURCE_LABELS = {
    "archive2021": "2020-21 archive (lovasoa)",
    "kaggle2025": "Dec 2025 (Kaggle)",
    "live": "Live log (ours)",
}

CAVEATS = {
    "archive2021": (
        "Collected 26 Nov 2020 to 9 Apr 2021, which spans France's second "
        "lockdown, the winter curfews and the start of the third lockdown. "
        "Only 61% of the expected 15-minute snapshots are present. Not a "
        "normal-demand baseline."
    ),
    "kaggle2025": (
        "15 days only (2-16 Dec 2025), at 5-minute resolution and 99.9% "
        "complete. In 25 of the 4,227 snapshots the mechanical/electric split is "
        "missing and has been nulled; the bike totals are unaffected. Weather "
        "columns exist but precipitation never exceeds 1.9 mm across the whole "
        "period, so they cannot support rain conclusions. Provenance is "
        "undocumented by the uploader."
    ),
    "live": (
        "Our own collector, started 25 Sep 2026. Short series — treat rates as "
        "provisional until it has a few weeks in it. The only source with a "
        "free-dock count, so the only one that can measure the dock gap."
    ),
}


def available_sources():
    """Sources whose aggregates have actually been built."""
    return [s for s in config.SOURCES if config.agg_path("station", s).is_file()]


def caveat(source):
    return CAVEATS.get(source)


@st.cache_data(show_spinner=False)
def load_agg(kind, source):
    path = config.agg_path(kind, source)
    if not path.is_file():
        return pd.DataFrame()
    return pd.read_parquet(path)


@st.cache_data(show_spinner=False)
def load_elevation():
    if not config.ELEVATION_PARQUET.is_file():
        return pd.DataFrame(columns=["station_key", "elevation_m"])
    return pd.read_parquet(config.ELEVATION_PARQUET)


def coverage_pct(obs, snapshots):
    """
    Share of the dataset's snapshots in which this station actually reported.

    This is what the raw observation count was standing in for. 4,227 readings
    means nothing on its own; "reported for 100% of the period" is the real
    signal, and it is the thing that stops a station installed two days before
    the end from topping the worst-station chart.
    """
    if not snapshots:
        return float("nan")
    return obs / snapshots * 100


def default_min_obs(snapshots):
    """
    A reliability floor scaled to how long the dataset actually ran.

    A fixed floor cannot serve datasets three orders of magnitude apart: 1,000
    observations is a quarter of the Dec 2025 period but more than the live log
    will hold for ten days, so a fixed 1,000 renders the live dataset empty.
    Require a station to have been seen for a quarter of the period instead.
    """
    if not snapshots:
        return 0
    return max(1, int(snapshots * 0.25))


def snapshot_count(source):
    timeline = load_agg("timeline", source)
    return len(timeline)


def min_obs_input(source, key, default_share=25):
    """
    Sidebar reliability floor, expressed as a share of the period.

    Asked as a percentage rather than a raw reading count: "reported for at least
    a quarter of the period" means the same thing whether the dataset ran for 134
    days or one afternoon, and a raw count does not.
    """
    snapshots = snapshot_count(source)
    share = st.sidebar.slider(
        "Only stations reporting for at least this share of the period",
        0, 100, default_share, 5, format="%d%%", key=key)
    st.sidebar.caption(
        f"{SOURCE_LABELS.get(source, source)} covers {snapshots:,} snapshots."
    )
    return snapshots * share / 100


def weighted_rate(frame, column):
    """Observation-weighted mean of a percentage column."""
    obs = frame["obs"].sum()
    if not obs:
        return float("nan")
    return (frame[column] * frame["obs"]).sum() / obs


def source_picker(key, default_all=True):
    options = available_sources()
    if not options:
        st.error("No aggregates built yet. Run: python3 -m velib.build")
        st.stop()
    default = options if default_all else options[:1]
    return st.sidebar.multiselect(
        "Datasets", options, default=default,
        format_func=lambda s: SOURCE_LABELS.get(s, s), key=key)


def show_caveats(sources):
    if not sources:
        return
    with st.expander("What you can and cannot say with these datasets", expanded=False):
        for source in sources:
            text = caveat(source)
            if text:
                st.markdown(f"**{SOURCE_LABELS.get(source, source)}** — {text}")


@st.cache_data(show_spinner=False)
def load_snapshot_data(city, freshness=None):
    """Snapshots, inferred events and demand rates for one city. Cached together
    because the three are always wanted at once and the middle two are derived.
    `freshness` (snapshot_mtime) is only a cache key, so a new poll reloads."""
    from velib import demand, poller, rentals
    snapshots = poller.load_snapshots(city)
    if snapshots.empty:
        return snapshots, rentals.infer_events(snapshots), {}
    events = rentals.infer_events(snapshots)
    rates = demand.rate_lookup(demand.estimate_rates(events))
    return snapshots, events, rates


def snapshot_cities():
    """Cities that actually have collected data on disk."""
    from velib import poller
    directory = poller.SNAPSHOT_DIR
    if not directory.is_dir():
        return []
    return sorted(p.name for p in directory.iterdir()
                  if p.is_dir() and any(p.glob("*.parquet")))


def snapshot_mtime(city):
    """Freshness token: the newest snapshot-file mtime for a city, or 0.0.

    Passed into load_focus_data as a cache key so that a new poll (a rewritten
    day file) invalidates the cached load without any manual cache clearing.
    """
    from velib import poller
    directory = poller.SNAPSHOT_DIR / city
    if not directory.is_dir():
        return 0.0
    return max((f.stat().st_mtime for f in directory.glob("*.parquet")),
               default=0.0)


def _load_focus_data(city, focus):
    """Snapshots clipped to the focus box, plus inferred events and demand rates.

    `focus` is a (min_lat, max_lat, min_lon, max_lon) tuple. Inferring events and
    rates on the clipped subset (not the whole city) keeps the live map cheap
    enough to recompute on every scrub and refresh.
    """
    from velib import config, demand, poller, rentals
    snapshots = poller.load_snapshots(city)
    if not snapshots.empty:
        region = config.Region("focus", *focus)
        snapshots = region.clip(snapshots).reset_index(drop=True)
    if snapshots.empty:
        return snapshots, rentals.infer_events(snapshots), {}
    events = rentals.infer_events(snapshots)
    rates = demand.rate_lookup(demand.estimate_rates(events))
    return snapshots, events, rates


@st.cache_data(show_spinner=False)
def load_focus_data(city, focus, freshness):
    """Cached wrapper. `freshness` (snapshot_mtime) is part of the cache key, so
    a new poll reloads; it is otherwise unused inside."""
    return _load_focus_data(city, focus)


# --------------------------------------------------------------------------- #
# Collector status. The collector is a separate background process (see
# velib.poller); the app only reports on it and switches it on and off.
# --------------------------------------------------------------------------- #

PANEL_REFRESH_SECONDS = 15
# Alive but no successful poll for this long means something is wrong (feed
# down, disk full) even though the process is still there.
STALLED_AFTER_SECONDS = 300


def _ago(seconds):
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds} s ago"
    if seconds < 90 * 60:
        return f"{round(seconds / 60)} min ago"
    if seconds < 36 * 3600:
        return f"{round(seconds / 3600)} h ago"
    return f"{round(seconds / 86400)} days ago"


def describe_collection(status, now):
    """(state, headline, detail) for a poller.collection_status() dict.

    state is "on", "stalled" or "off"."""
    last = status["last_poll"]
    age = None if last is None else (now - last).total_seconds()
    if status["running"]:
        if last is None:
            state, headline = "on", "Collecting · waiting for the first poll"
        elif age > STALLED_AFTER_SECONDS:
            state, headline = "stalled", f"Running, but the last poll was {_ago(age)}"
        else:
            state, headline = "on", f"Collecting · last poll {_ago(age)}"
    elif last is None:
        state, headline = "off", "Stopped · nothing collected yet"
    else:
        state, headline = "off", f"Stopped · last poll {_ago(age)}"
    detail = ""
    if last is not None:
        detail = (f"{status['polls_latest_day']:,} polls on "
                  f"{status['latest_day']:%d %b} (UTC) · on disk since "
                  f"{status['since']:%d %b}")
    return state, headline, detail


@st.fragment(run_every=PANEL_REFRESH_SECONDS)
def _collection_panel():
    from velib import poller
    status = poller.collection_status()
    state, headline, detail = describe_collection(status, datetime.now(timezone.utc))
    st.markdown(
        f'<div class="vcollect vcollect-{state}"><span>Data collection</span>'
        f'<b>{headline}</b><small>{detail}</small></div>',
        unsafe_allow_html=True)
    if status["running"]:
        st.button("Stop collecting", key="collector_stop", on_click=poller.stop,
                  width="stretch",
                  help="Ends the background collector. Data already collected "
                       "stays on disk.")
    else:
        st.button("Start collecting", key="collector_start", on_click=poller.start,
                  width="stretch",
                  help="Starts a background collector that keeps polling after "
                       "you refresh, close this tab or restart the app — until "
                       "you stop it here or with `python3 -m velib.poller stop`.")


def collection_panel():
    """Sidebar status and on/off switch for the background collector."""
    with st.sidebar:
        _collection_panel()


# --------------------------------------------------------------------------- #
# Look and feel — the "Nocturne field-monitor" theme.
#
# A dark ink-green control room: humanist serif headlines (Fraunces) against
# instrument-grade monospace numerals (IBM Plex Mono), with one semantic signal
# carried everywhere — mint = healthy/available/live, amber = caution, red =
# fault/suspect (the hot end of the broken-bike map). apply_theme() injects the
# CSS and a matching Plotly template; masthead() renders the one consistent page
# header. Every colour a page needs is named here, so no page hard-codes a hex.
# --------------------------------------------------------------------------- #

MINT, MINT_DIM = "#40E0A0", "#2B9E73"
AMBER, RED = "#E7B53F", "#F2614F"
SKY, SAGE = "#6FB4FF", "#93A09A"
PAPER = "#EAEDE8"

# Datasets fade with age: the lockdown archive is sage, Dec 2025 sky, live mint.
SOURCE_COLORS = {"archive2021": SAGE, "kaggle2025": SKY, "live": MINT}

# Both failure modes are faults, so neither gets mint. Empty = amber (no bike),
# full = sky (no dock), either = red.
METRIC_COLORS = {"empty_pct": AMBER, "full_pct": SKY, "bad_pct": RED}

# The one heat ramp: healthy mint -> caution amber -> fault red. Maps, Plotly
# continuous scales and the legend bar all read from these three stops.
HEAT_STOPS = (MINT_DIM, AMBER, RED)
HEAT_SCALE = [[0.0, HEAT_STOPS[0]], [0.5, HEAT_STOPS[1]], [1.0, HEAT_STOPS[2]]]


def source_color_map():
    """Plotly color_discrete_map keyed by the dataset labels the charts show."""
    return {SOURCE_LABELS[s]: colour for s, colour in SOURCE_COLORS.items()}


def _hex_rgb(colour):
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def heat_columns(share):
    """r/g/b integer columns for a 0..1 share, on the mint -> amber -> red ramp.

    Out-of-range shares clamp and missing ones read as 0, so a station with no
    score is drawn healthy rather than crashing the map layer.
    """
    clean = pd.to_numeric(share, errors="coerce").fillna(0.0).clip(0.0, 1.0)
    stops = [_hex_rgb(colour) for colour in HEAT_STOPS]
    return pd.DataFrame(
        {channel: np.interp(clean, [0.0, 0.5, 1.0], [stop[i] for stop in stops])
         .round().astype(int)
         for i, channel in enumerate("rgb")},
        index=clean.index)


def heat_legend_html(low, high, title=""):
    """The legend bar for the heat ramp: a gradient strip over three mono labels."""
    gradient = ", ".join(HEAT_STOPS)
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

LIVE_TOOLTIP_STYLE = {
    "backgroundColor": "#141C1A", "color": "#EAEDE8", "border": "1px solid #28332F",
    "borderRadius": "10px", "padding": "11px 13px 12px",
    "fontFamily": "'IBM Plex Sans', system-ui, sans-serif", "fontSize": "12.5px",
    "lineHeight": "1.5", "boxShadow": "0 8px 24px rgba(0,0,0,.45)",
}

_TIP_MONO = "font-family:'IBM Plex Mono',monospace"
_TIP_SECTION = (f'<div style="{_TIP_MONO};font-size:9.5px;letter-spacing:.16em;'
                f'text-transform:uppercase;color:{SAGE};border-top:1px solid #28332F;'
                'margin-top:9px;padding-top:8px;margin-bottom:3px">%s</div>')
_TIP_NUM = (f'<td style="{_TIP_MONO};text-align:right;padding-right:9px;'
            'font-variant-numeric:tabular-nums;color:%s">%s</td>')
_TIP_LABEL = f'<td style="color:{SAGE};padding-right:14px">%s</td>'
_TIP_TEXT = f'<td style="color:{PAPER}">%s</td>'
_TIP_TABLE = '<table style="border-collapse:collapse">%s</table>'

# Streamlit inserts this template as HTML but HTML-escapes every {value} it
# substitutes into it, so all markup must live here and each placeholder must
# be a plain-text column (see live_tooltip_fields). Sections that only some
# stations have are switched with a display:{...} value, not by omitting HTML.
LIVE_TOOLTIP_TEMPLATE = "".join([
    '<div style="font-weight:600;font-size:13.5px">{station_name}</div>',
    f'<div style="{_TIP_MONO};font-size:10.5px;letter-spacing:.08em;'
    'text-transform:uppercase;color:{tip_color}">{tip_status}</div>',
    _TIP_SECTION % "{capacity} docks",
    _TIP_TABLE % "".join([
        "<tr>", _TIP_NUM % (PAPER, "{bikes}"), _TIP_TEXT % "bikes available", "</tr>",
        "<tr>", _TIP_NUM % (PAPER, "{tip_free}"), _TIP_TEXT % "free docks", "</tr>",
        "<tr>", _TIP_NUM % ("{tip_gap_color}", "{tip_unaccounted}"),
        _TIP_TEXT % (f'{UNACCOUNTED_LABEL} <span style="color:{SAGE}">'
                     f'— {UNACCOUNTED_NOTE}</span>'), "</tr>",
    ]),
    f'<div style="display:{{tip_over_display}};color:{SAGE};font-size:11px">'
    'The feed reports more than its capacity here.</div>',
    '<div style="display:{tip_signals_display}">',
    _TIP_SECTION % "Signals",
    _TIP_TABLE % "".join([
        "<tr>", _TIP_LABEL % "Gap held for", _TIP_TEXT % "{tip_held}", "</tr>",
        "<tr>", _TIP_LABEL % "Last rental", _TIP_TEXT % "{tip_idle}", "</tr>",
        "<tr>", _TIP_LABEL % "Since then", _TIP_TEXT % "{tip_since}", "</tr>",
    ]),
    '</div>',
])

LIVE_TOOLTIP_FIELDS = (
    "tip_status", "tip_color", "tip_free", "tip_unaccounted", "tip_gap_color",
    "tip_over_display", "tip_signals_display", "tip_held", "tip_idle", "tip_since")


def live_tooltip_fields(row):
    """The plain-text values LIVE_TOOLTIP_TEMPLATE needs for one live-map
    station (a certainty_frame row plus the page's is_flagged / pct / idle_min).
    Returned as a Series so DataFrame.apply expands it into columns."""
    flags = row["flags"] or ""
    out_of_service = "not_renting" in flags
    if out_of_service:
        status, color = "Out of service · not renting", SAGE
    elif row["is_flagged"]:
        status, color = f"Flagged · suspicion {row['pct']}%", RED
    else:
        status, color = f"Below the bar · suspicion {row['pct']}%", SAGE
    unaccounted = int(row["broken_estimate"])
    gap = row["gap"]
    free = "–" if pd.isna(gap) else str(int(row["capacity"]) - int(row["bikes"]) - int(gap))
    return pd.Series({
        "tip_status": status,
        "tip_color": color,
        "tip_free": free,
        "tip_unaccounted": str(unaccounted),
        "tip_gap_color": AMBER if unaccounted else PAPER,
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
                  LIVE_TOOLTIP_TEMPLATE)


# Table bars follow the same code as the charts; anything else that measures a
# fault (a score, a suspicion, a chronic-failure share) is red.
_RATE_COLORS = {"Empty %": AMBER, "Full %": SKY}


def bar_column(label, ceiling, fmt="%.1f%%", color=RED, width=None):
    """A table column drawn as a bar from 0 to `ceiling`."""
    if not ceiling > 0:
        ceiling = 1.0
    return st.column_config.ProgressColumn(
        label, format=fmt, min_value=0, max_value=float(ceiling), color=color,
        width=width)


def rate_columns(frame, names=("Empty %", "Full %"), fmt="%.2f%%"):
    """Bar columns for failure rates, all on one scale.

    Scaled to the largest value on show rather than 100: failure rates sit in
    the single digits, and against a 0-100 axis every bar is a sliver. Shared
    across the columns so a bar is the same share of the time in each.
    """
    worst = frame[list(names)].max().max()
    return {name: bar_column(name, worst, fmt, _RATE_COLORS.get(name, RED))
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


_THEME_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,400;0,9..144,600;1,9..144,500&family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600&display=swap');

:root {
  --ink:    #0E1413;
  --ink-2:  #141C1A;
  --ink-3:  #1C2623;
  --line:   #28332F;
  --paper:  #EAEDE8;
  --muted:  #93A09A;
  --mint:   #40E0A0;
  --mint-dim:#2B9E73;
  --amber:  #E7B53F;
  --red:    #F2614F;
  --sky:    #6FB4FF;
  --sans: 'IBM Plex Sans', ui-sans-serif, system-ui, sans-serif;
  --serif: 'Fraunces', Georgia, serif;
  --mono: 'IBM Plex Mono', ui-monospace, monospace;
}

/* Atmosphere: ink base + two faint mint glows + a fine grain overlay. */
.stApp {
  background:
    radial-gradient(1100px 620px at 12% -8%, rgba(64,224,160,0.07), transparent 60%),
    radial-gradient(900px 600px at 108% 8%, rgba(64,224,160,0.05), transparent 55%),
    var(--ink);
}
.stApp::before {
  content:""; position:fixed; inset:0; z-index:0; pointer-events:none; opacity:0.035;
  mix-blend-mode:overlay;
  background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='120' height='120'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E");
}

html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] li { font-family: var(--sans); color: var(--paper); }
[data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li { line-height: 1.6; }

h1,h2,h3,h4 { font-family: var(--serif) !important; font-weight:600; letter-spacing:-.01em; color:var(--paper); }
h2 { font-size:1.5rem; margin-top:.4rem; }
h3 { font-size:1.18rem; color:var(--paper); }

[data-testid="stMainBlockContainer"], .block-container { padding-top: 2.4rem; }
[data-testid="stHeader"] { background: transparent; }

/* Numbers read as instruments: paper-white mono on an ink card, mint only on
   the edge, so a row of four stays calm and the colour stays meaningful. */
[data-testid="stMetric"] {
  background: var(--ink-2); border:1px solid var(--line); border-radius:12px;
  padding: .85rem 1rem .9rem; position:relative; overflow:hidden;
  animation: vrise .55s ease both;
}
[data-testid="stMetric"]::before {
  content:""; position:absolute; left:0; top:0; bottom:0; width:3px; background:var(--mint-dim); opacity:.8;
}
[data-testid="stMetricLabel"], [data-testid="stMetricLabel"] p {
  font-family: var(--mono) !important; font-size:.68rem !important; letter-spacing:.16em;
  text-transform:uppercase; color:var(--muted) !important;
}
[data-testid="stMetricValue"], [data-testid="stMetricValue"] p {
  font-family: var(--mono) !important; font-weight:600; color:var(--paper);
  font-size:1.9rem; font-variant-numeric: tabular-nums; letter-spacing:-.02em;
}
[data-testid="stMetricDelta"], [data-testid="stMetricDelta"] * {
  font-family: var(--mono) !important; font-size:.76rem !important; color:var(--muted) !important;
}

/* Sidebar. The wordmark is drawn in the sidebar header, above the page nav. */
[data-testid="stSidebar"] { background: var(--ink-2); border-right:1px solid var(--line); }
[data-testid="stSidebar"] .block-container { padding-top: 1.2rem; }
[data-testid="stSidebarHeader"] { justify-content:flex-start; align-items:baseline; }
[data-testid="stSidebarHeader"]::before, [data-testid="stSidebarHeader"]::after {
  font-family:var(--serif); font-weight:600; font-size:1.45rem; line-height:1; }
[data-testid="stSidebarHeader"]::before { content:"Vélib"; order:0; color:var(--paper); }
[data-testid="stSidebarHeader"]::after { content:"."; order:1; color:var(--mint); }
[data-testid="stLogoSpacer"] { order:2; flex:1; }
[data-testid="stSidebarCollapseButton"] { order:3; }
[data-testid="stNavSectionHeader"], [data-testid="stNavSectionHeader"] * {
  font-family:var(--mono) !important; font-size:.62rem !important; letter-spacing:.26em;
  text-transform:uppercase; color:var(--muted) !important; }
[data-testid="stSidebarNavLink"] { border-radius:8px; transition:background .15s ease; }
[data-testid="stSidebarNavLink"][aria-current="page"] {
  background: rgba(64,224,160,.09); box-shadow: inset 2px 0 0 var(--mint); }
[data-testid="stSidebarNavLink"][aria-current="page"] span { color:var(--paper); }

/* Collector status panel. */
.vcollect { border:1px solid var(--line); border-left:3px solid var(--muted); border-radius:10px;
  background:var(--ink); padding:.6rem .75rem .65rem; margin:0 0 .5rem; }
.vcollect span, .vcollect small { display:block; font-family:var(--mono); color:var(--muted); }
.vcollect span { font-size:.62rem; letter-spacing:.2em; text-transform:uppercase; }
.vcollect b { display:block; font-family:var(--sans); font-weight:500; font-size:.9rem;
  color:var(--paper); margin:.3rem 0 .2rem; line-height:1.3; }
.vcollect small { font-size:.68rem; line-height:1.45; }
.vcollect-on { border-left-color:var(--mint); }
.vcollect-on b { color:var(--mint); }
.vcollect-stalled { border-left-color:var(--amber); }
.vcollect-stalled b { color:var(--amber); }

/* Masthead. */
.vmast { margin:.1rem 0 1.5rem; animation: vrise .5s ease both; }
.vmast-kicker { display:flex; justify-content:space-between; align-items:center;
  font-family:var(--mono); font-size:.7rem; letter-spacing:.24em; text-transform:uppercase;
  color:var(--muted); border-bottom:1px solid var(--line); padding-bottom:.55rem; margin-bottom:.8rem; }
.vmast-live { color:var(--mint); display:inline-flex; align-items:center; gap:.45rem; }
.vmast-live::before { content:""; width:7px; height:7px; border-radius:50%; background:var(--mint);
  box-shadow:0 0 0 0 rgba(64,224,160,.6); animation: vpulse 2s infinite; }
.vmast-title { font-family:var(--serif); font-weight:600; font-size:clamp(1.95rem,3.4vw,3rem);
  line-height:1.02; letter-spacing:-.015em; color:var(--paper); margin:0; }
[data-testid="stMarkdownContainer"] p.vmast-standfirst { font-family:var(--serif); font-style:italic;
  font-weight:400; color:var(--muted); font-size:1.1rem; line-height:1.45; margin:.55rem 0 0; max-width:64ch; }

/* Heat-ramp legend, and the landing page's index cards. */
.vlegend { margin:.35rem 0 .9rem; }
.vlegend-bar { height:10px; border-radius:6px; box-shadow:inset 0 0 0 1px var(--line); }
.vlegend-ends { display:flex; justify-content:space-between; font-family:var(--mono);
  font-size:.66rem; letter-spacing:.14em; text-transform:uppercase; color:var(--muted); margin-top:.35rem; }
.vcard-num { font-family:var(--mono); font-size:.66rem; letter-spacing:.24em; color:var(--mint-dim); }
[data-testid="stMain"] [data-testid="stPageLink-NavLink"] { padding-left:0; }
[data-testid="stMain"] [data-testid="stPageLink-NavLink"] p {
  font-family:var(--serif); font-weight:600; font-size:1.2rem; color:var(--paper); }
[data-testid="stMain"] [data-testid="stPageLink-NavLink"]:hover { background:transparent; }
[data-testid="stMain"] [data-testid="stPageLink-NavLink"]:hover p { color:var(--mint); }

/* Rules, links, captions, selection. */
hr, [data-testid="stDivider"] hr { border-color: var(--line); }
[data-testid="stMarkdownContainer"] a { color:var(--mint); text-decoration-color:rgba(64,224,160,.4);
  text-underline-offset:3px; }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {
  color:var(--muted) !important; font-size:.82rem; }
::selection { background: rgba(64,224,160,.28); }

/* Inputs / expanders / tables / maps — cohesive dark surfaces. */
[data-testid="stExpander"] { border:1px solid var(--line); border-radius:12px; background:var(--ink-2); }
[data-testid="stExpander"] summary { font-family:var(--sans); font-weight:500; }
[data-testid="stExpander"] summary:hover { color:var(--mint); }
[data-testid="stDataFrame"] { border:1px solid var(--line); border-radius:12px; }
[data-testid="stDeckGlJsonChart"] { border:1px solid var(--line); border-radius:12px; overflow:hidden; }
[data-baseweb="select"] > div, [data-testid="stNumberInput"] input, [data-testid="stTextInput"] input {
  background: var(--ink-2) !important; border-color: var(--line) !important; font-family:var(--mono); }

/* Alerts carry their severity on the edge: sky = note, amber = caution,
   red = fault, mint = good. The fill is a whisper of the same colour. */
[data-testid="stAlertContainer"] { border:1px solid var(--line); border-left:3px solid var(--sky);
  border-radius:10px; background: color-mix(in srgb, var(--sky) 6%, var(--ink-2)) !important; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {
  border-left-color:var(--amber); background: color-mix(in srgb, var(--amber) 7%, var(--ink-2)) !important; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) {
  border-left-color:var(--red); background: color-mix(in srgb, var(--red) 8%, var(--ink-2)) !important; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) {
  border-left-color:var(--mint); background: color-mix(in srgb, var(--mint) 6%, var(--ink-2)) !important; }
[data-testid="stAlertContainer"] p, [data-testid="stAlertContainer"] li { color:var(--paper); }

/* Buttons. */
.stButton > button, [data-testid="stDownloadButton"] > button {
  font-family:var(--mono); font-size:.78rem; letter-spacing:.06em; text-transform:uppercase;
  background:var(--ink-2); color:var(--paper); border:1px solid var(--line); border-radius:9px;
  transition:all .15s ease; }
.stButton > button:hover, [data-testid="stDownloadButton"] > button:hover {
  border-color:var(--mint); color:var(--mint); }

/* Scrollbar. */
::-webkit-scrollbar { width:11px; height:11px; }
::-webkit-scrollbar-track { background: var(--ink); }
::-webkit-scrollbar-thumb { background: var(--ink-3); border-radius:6px; border:2px solid var(--ink); }
::-webkit-scrollbar-thumb:hover { background: var(--line); }

@keyframes vrise { from { opacity:0; transform:translateY(9px); } to { opacity:1; transform:none; } }
@keyframes vpulse { 0%{box-shadow:0 0 0 0 rgba(64,224,160,.55);} 70%{box-shadow:0 0 0 7px rgba(64,224,160,0);} 100%{box-shadow:0 0 0 0 rgba(64,224,160,0);} }
@media (prefers-reduced-motion: reduce) {
  [data-testid="stMetric"], .vmast, .vmast-live::before { animation:none; }
}
</style>
"""

def _plotly_template():
    import plotly.graph_objects as go
    return go.layout.Template(
        data=dict(
            scatter=[go.Scatter(line=dict(width=2.2), marker=dict(size=6))],
            bar=[go.Bar(marker=dict(line=dict(width=0)))]),
        layout=dict(
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font=dict(family="IBM Plex Sans, sans-serif", color="#C7CEC8", size=13),
            title=dict(font=dict(family="Fraunces, serif", color="#EAEDE8", size=20), x=0.01),
            colorway=[SKY, AMBER, MINT, "#C792EA", RED, SAGE],
            colorscale=dict(sequential=HEAT_SCALE),
            barcornerradius=4,
            legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(size=12)),
            hoverlabel=dict(font=dict(family="IBM Plex Mono, monospace", size=12),
                            bgcolor="#141C1A", bordercolor="#28332F"),
            xaxis=dict(gridcolor="#1F2A26", zerolinecolor="#28332F", linecolor="#28332F",
                       title=dict(font=dict(size=12, color="#93A09A"))),
            yaxis=dict(gridcolor="#1F2A26", zerolinecolor="#28332F", linecolor="#28332F",
                       title=dict(font=dict(size=12, color="#93A09A"))),
            margin=dict(t=52, r=18, b=46, l=58),
        ))


def apply_theme():
    """Inject the Nocturne theme: CSS and the Plotly default template. Call once
    at the top of every page, right after set_page_config."""
    import plotly.io as pio
    pio.templates["velib"] = _plotly_template()
    pio.templates.default = "plotly_dark+velib"
    st.markdown(_THEME_CSS, unsafe_allow_html=True)


def masthead(title, kicker="Vélib′ · field monitor", standfirst=None, live=None):
    """One consistent page header: a mono kicker (with an optional live pill), a
    Fraunces title, and an optional italic standfirst. Replaces st.title."""
    live_html = f'<span class="vmast-live">{live}</span>' if live else ""
    parts = [
        '<div class="vmast">',
        f'<div class="vmast-kicker"><span>{kicker}</span>{live_html}</div>',
        f'<h1 class="vmast-title">{title}</h1>',
    ]
    if standfirst:
        parts.append(f'<p class="vmast-standfirst">{standfirst}</p>')
    parts.append('</div>')
    st.markdown("\n".join(parts), unsafe_allow_html=True)
