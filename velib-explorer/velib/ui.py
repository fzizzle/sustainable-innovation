"""Shared Streamlit helpers. No analysis logic lives here."""

from datetime import datetime, timezone

import numpy as np
import pandas as pd
import streamlit as st

from velib import config, geo, history, themes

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
        "Our own collector's log. Short series — treat rates as "
        "provisional until it has a few weeks in it. The only source with a "
        "free-dock count, so the only one that can measure the dock gap."
    ),
}


def available_sources():
    """Sources whose aggregates have actually been built."""
    return [s for s in config.SOURCES if config.agg_path("station", s).is_file()]


DEFAULT_SOURCE = "live"


def default_source_index(sources):
    """Where the default dataset sits in a list of built sources: the live log
    when it is there, otherwise the first."""
    return sources.index(DEFAULT_SOURCE) if DEFAULT_SOURCE in sources else 0


def caveat(source):
    return CAVEATS.get(source)


@st.cache_data(show_spinner=False)
def _read_agg(kind, source):
    path = config.agg_path(kind, source)
    if not path.is_file():
        return pd.DataFrame()
    return pd.read_parquet(path)


def collapse_arrondissements(frame, kind, arrs):
    """An aggregate table for the chosen arrondissements (all of them if none
    are chosen), in the shape the views read: one row per timestamp or hour for
    the whole selection, each arrondissement weighted by its readings. Station
    tables are filtered, not collapsed. A table built before the split has no
    `arr` column and is returned as it is."""
    if frame.empty or "arr" not in frame.columns:
        return frame
    if arrs:
        frame = frame[frame["arr"].isin(arrs)]
    if kind == "station":
        return frame
    key = "ts" if kind == "timeline" else "hour"
    summed = frame.assign(
        empty=frame["empty_pct"] * frame["obs"],
        full=frame["full_pct"] * frame["obs"],
    ).groupby(key)[["obs", "empty", "full"]].sum()
    return pd.DataFrame({
        "obs": summed["obs"],
        "empty_pct": summed["empty"] / summed["obs"],
        "full_pct": summed["full"] / summed["obs"],
    }).reset_index()


@st.cache_data(show_spinner=False)
def _load_agg(kind, source, arrs):
    return collapse_arrondissements(_read_agg(kind, source), kind, arrs)


def selected_arrondissements():
    """The arrondissements picked in the sidebar filter; empty means all."""
    return tuple(st.session_state.get("arr_choice", ()))


def load_agg(kind, source, arrs=None):
    """An aggregate table, for the arrondissements picked in the sidebar unless
    told otherwise (`arrs=()` is the whole study area)."""
    if arrs is None:
        arrs = selected_arrondissements()
    return _load_agg(kind, source, tuple(sorted(arrs)))


def arrondissement_filter():
    """The sidebar's arrondissement filter, shared by the record pages: the
    choice follows you from page to page. Returns the chosen numbers; empty
    means all. Call it before loading any aggregate."""
    present = set()
    for source in available_sources():
        stations = _load_agg("station", source, ())
        if "arr" in stations.columns:
            present |= set(stations["arr"].astype(int))
    options = sorted(present)
    if len(options) < 2:
        st.session_state["arr_choice"] = ()
        return ()

    def save():
        st.session_state["arr_choice"] = tuple(st.session_state["arr_filter"])

    chosen = st.sidebar.multiselect(
        "Arrondissements", options,
        default=[n for n in selected_arrondissements() if n in options],
        format_func=geo.label, key="arr_filter", on_change=save,
        placeholder="All arrondissements",
        help="Leave empty for the whole study area. Applies to every page of "
             "The record.")
    st.session_state["arr_choice"] = tuple(chosen)
    if chosen:
        st.caption("Filtered to the " + ", ".join(geo.label(n) for n in chosen)
                   + (" arrondissement." if len(chosen) == 1 else " arrondissements."))
    return tuple(chosen)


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
# Look and feel.
#
# The looks themselves live in velib.themes: each names its colours by the job
# they do (ok / caution / fault / note ...), never by hue. Everything here reads
# the active theme, so no page hard-codes a colour and every page is correct in
# every theme. apply_theme() injects the CSS, a matching Plotly template and the
# sidebar picker; masthead() renders the one consistent page header.
# --------------------------------------------------------------------------- #

def theme():
    """The active theme. The app has one look; the others stay in velib.themes
    but are not offered."""
    return themes.THEMES[themes.DEFAULT]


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
    "tip_over_display", "tip_today", "tip_today_note", "tip_signals_display",
    "tip_held", "tip_idle", "tip_since")


def docks_label(count):
    """"1 dock", "4 docks": how many of a flagged station's docks are flagged —
    the ones the feed does not account for."""
    count = int(count)
    return f"{count} dock" if count == 1 else f"{count} docks"


def live_tooltip_style():
    """The card's own box, in the active theme. deck.gl draws the tooltip
    outside the page's stylesheet, so it cannot use the CSS tokens."""
    active = theme()
    return {
        "backgroundColor": active.surface, "color": active.text,
        "border": f"1px solid {active.line}", "borderRadius": active.radius,
        "padding": "11px 13px 12px",
        "fontFamily": themes.font_stack(active.body), "fontSize": "12.5px",
        "lineHeight": "1.5", "boxShadow": "0 4px 14px rgba(28,43,51,.18)",
    }


def live_tooltip_template():
    """The card's markup, in the active theme.

    Streamlit inserts this template as HTML but HTML-escapes every {value} it
    substitutes into it, so all markup must live here and each placeholder must
    be a plain-text column (see live_tooltip_fields). Sections that only some
    stations have are switched with a display:{...} value, not by omitting HTML.
    """
    active = theme()
    section = (f'<div style="font-size:11px;font-weight:600;color:{active.muted};'
               f'border-top:1px solid {active.line};'
               'margin-top:9px;padding-top:8px;margin-bottom:3px">%s</div>')
    num = ('<td style="text-align:right;padding-right:9px;font-weight:600;'
           'font-variant-numeric:tabular-nums;color:%s">%s</td>')
    label = f'<td style="color:{active.muted};padding-right:14px">%s</td>'
    text = f'<td style="color:{active.text}">%s</td>'
    table = '<table style="border-collapse:collapse">%s</table>'
    return "".join([
        '<div style="font-weight:600;font-size:13.5px">{station_name}</div>',
        '<div style="font-size:12px;color:{tip_color}">{tip_status}</div>',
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
        section % "Rentals",
        table % "".join([
            "<tr>", num % (active.text, "{tip_today}"),
            text % (f'rentals seen <span style="color:{active.muted}">'
                    '— {tip_today_note}</span>'), "</tr>",
        ]),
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
    station (a certainty_frame row plus the page's is_flagged / pct / idle_min,
    and rentals.rentals_on_day's day_rentals / day_since where it has them).
    Returned as a Series so DataFrame.apply expands it into columns."""
    active = theme()
    flags = row["flags"] or ""
    out_of_service = "not_renting" in flags
    unaccounted = int(row["broken_estimate"])
    if out_of_service:
        status, color = "Out of service (not renting)", active.muted
    elif row["is_flagged"]:
        status = f"Flagged: {docks_label(unaccounted)} unaccounted, suspicion {row['pct']}%"
        color = active.fault
    else:
        status, color = f"Not flagged, suspicion {row['pct']}%", active.muted
    gap = row["gap"]
    free = "–" if pd.isna(gap) else str(int(row["capacity"]) - int(row["bikes"]) - int(gap))
    # The day's total always comes with its window: the collector may only have
    # been running since noon, and "0" for a station nobody watched would be a lie.
    since = row.get("day_since")
    if since is None or pd.isna(since):
        today, today_note = "–", "no usable polls yet today"
    else:
        today = str(int(row["day_rentals"]))
        today_note = f"since {config.local(since):%H:%M}"
    return pd.Series({
        "tip_status": status,
        "tip_color": color,
        "tip_free": free,
        "tip_unaccounted": str(unaccounted),
        "tip_gap_color": active.fault if unaccounted else active.text,
        "tip_over_display": "block" if "negative_gap" in flags else "none",
        "tip_today": today,
        "tip_today_note": today_note,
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


# --------------------------------------------------------------------------- #
# Station day. The panel under the live map for the station that was clicked:
# who it is, where its docks are now, and where they were through the day.
# --------------------------------------------------------------------------- #

def _tint(colour, alpha):
    """A theme colour as a translucent CSS colour, for chart fills."""
    r, g, b = themes.rgb(colour)
    return f"rgba({r},{g},{b},{alpha})"


def station_day_header_html(name, status, status_colour, window, stats):
    """The panel's header: the station, its status line, the window the history
    covers, and a row of (label, value) figures. Every value is escaped."""
    from html import escape
    cells = "".join(f"<div><b>{escape(str(value))}</b><span>{escape(label)}</span></div>"
                    for label, value in stats)
    return (
        '<div class="vday">'
        f'<div class="vday-name">{escape(name)}</div>'
        f'<div class="vday-status"><span style="color:{status_colour}">'
        f'{escape(status)}</span> · {escape(window)}</div>'
        f'<div class="vstats">{cells}</div></div>')


def _since(began, first_poll=None, now=None):
    """"since 17:03", or "since at least 00:00" for a spell already under way at
    the first poll the panel can see: it began some unknown time before. A spell
    that began on an earlier day than `now` carries its date."""
    began = config.local(began)
    now = None if now is None else config.local(now)
    first_poll = None if first_poll is None else config.local(first_poll)
    earlier_day = now is not None and began.date() != now.date()
    when = f"{began:%d %b %H:%M}" if earlier_day else f"{began:%H:%M}"
    return f"since {'at least ' if began == first_poll else ''}{when}"


def span(minutes):
    """A length of time the way people say it: 48 min, 6 h 35, 2 d 3 h."""
    minutes = int(round(minutes))
    if minutes < 90:
        return f"{minutes} min"
    if minutes < 48 * 60:
        return f"{minutes // 60} h {minutes % 60:02d}"
    return f"{minutes // 1440} d {minutes % 1440 // 60} h"


def flag_reasons(station, weight_gap, confidence, min_persist, flagged_since=None,
                 first_poll=None, now=None, longest=None):
    """Why the live map did, or did not, flag a station — the rule's own
    arithmetic in plain words, from a certainty_frame row plus the page's
    is_flagged. Returns the title, a list of (label, text, met) checks where met
    is True, False or None (context, not a condition), a line saying since when
    each flagged dock has been unaccounted for, and what the feed cannot say.
    """
    polls = lambda count: f"{int(count)} poll" if int(count) == 1 else f"{int(count)} polls"
    flagged = bool(station["is_flagged"])
    title = "Why it is flagged" if flagged else "Why it is not flagged"
    caveat = ("The feed cannot say what is wrong with a flagged dock: a broken "
              "bike, a broken dock, or one not reporting.")
    if "not_renting" in (station["flags"] or ""):
        return {"title": title, "docks": None, "caveat": caveat, "figures": None,
                "checks": [
            ("Out of service",
             "The station is not renting, so it is never flagged: its gap is "
             "almost surely dead docks and its silence just emptiness.", False)]}

    suspicion = float(station["likelihood"])
    held = int(station["persistence"])
    checks = [
        ("Unaccounted docks",
         f"{int(station['broken_estimate'])} of {int(station['capacity'])} docks "
         f"{'is' if int(station['broken_estimate']) == 1 else 'are'} counted in "
         "the capacity but reported neither as holding a rentable "
         f"bike nor as free: gap score {station['gap_score']:.2f}.", None),
        ("Silence",
         f"No rental seen for {round(station['idle_minutes'])} min, at a station "
         f"that rents about {station['rate_per_hour']:.1f} an hour at this time "
         f"of day, so {station['expected_rentals']:.1f} were expected: "
         f"staleness {station['staleness']:.2f}.", None),
        ("Suspicion",
         f"{weight_gap:.0%} × {station['gap_score']:.2f} + {1 - weight_gap:.0%} × "
         f"{station['staleness']:.2f} = {suspicion:.0%}, "
         + (f"at or above the {confidence:.0%} bar." if suspicion >= confidence
            else f"below the {confidence:.0%} bar."), suspicion >= confidence),
        ("Persistence",
         f"The gap has held for {polls(held)} in a row; {int(min_persist)} "
         f"{'is' if int(min_persist) == 1 else 'are'} needed.",
         held >= min_persist),
    ]
    docks = None
    if flagged and flagged_since:
        began = {}
        for moment in flagged_since.values():
            began[moment] = began.get(moment, 0) + 1
        spells = [f"{count} {_since(moment, first_poll, now)}"
                  for moment, count in sorted(began.items())]
        docks = spells[0].replace(" since", " unaccounted for since", 1)
        docks = " · ".join([docks, *spells[1:]])
    unaccounted, capacity = int(station["broken_estimate"]), int(station["capacity"])
    bikes = int(station["bikes"])
    figures = {
        "flagged": flagged, "unaccounted": unaccounted, "capacity": capacity,
        "bikes": bikes, "free": max(capacity - bikes - unaccounted, 0),
        "gap_score": float(station["gap_score"]),
        "idle_min": round(station["idle_minutes"]),
        "staleness": float(station["staleness"]),
        "rate_per_hour": float(station["rate_per_hour"]),
        "expected_rentals": float(station["expected_rentals"]),
        "weight_gap": float(weight_gap), "suspicion": suspicion,
        "confidence": float(confidence),
        "held": held, "min_persist": int(min_persist),
        # (minutes, open_ended) of the longest-seated bike, from slot_silence.
        "longest": longest,
    }
    return {"title": title, "checks": checks, "docks": docks, "caveat": caveat,
            "figures": figures}


def flag_reasons_html(why, colour):
    """flag_reasons as the evidence block of the station panel: three cards —
    the docks as they are now, one square each; the silence; and a gauge of how
    the two add up against the bar. Every text is escaped."""
    from html import escape
    texts = {label: (text, met) for label, text, met in why["checks"]}
    figures = why.get("figures")
    head = (f'<div class="vwhy-title" style="color:{colour}">'
            f'{escape(why["title"])}</div>')
    foot = f'<p class="vwhy-caveat">{escape(why["caveat"])}</p></div>'
    if not figures:                               # out of service: nothing to weigh
        notes = "".join(f"<p>{escape(text)}</p>" for text, _ in texts.values())
        return f'<div class="vwhy">{head}<div class="vwhy-card">{notes}</div>{foot}'

    def card(label, big, small, visual, note):
        return (f'<div class="vwhy-card"><span class="vwhy-label">{escape(label)}</span>'
                f'<div class="vwhy-big">{escape(big)}<small>{escape(small)}</small></div>'
                f'{visual}<p>{note}</p></div>')

    def percent(share):
        return f"{max(0.0, min(1.0, share)) * 100:.1f}%"

    gap_kind = "vdock-flag" if figures["flagged"] else "vdock-gap"
    squares = "".join(
        f'<i class="vdock {kind}"></i>' * int(count)
        for kind, count in (("vdock-bike", figures["bikes"]),
                            (gap_kind, figures["unaccounted"]),
                            ("vdock-free", figures["free"])))
    key = "".join(
        f'<span><i class="vkey {kind}"></i>{name} {int(count)}</span>'
        for kind, name, count in (
            (gap_kind, "flagged" if figures["flagged"] else UNACCOUNTED_LABEL,
             figures["unaccounted"]),
            ("vdock-bike", "bikes", figures["bikes"]),
            ("vdock-free", "free", figures["free"])))
    docks = card("Unaccounted docks", str(figures["unaccounted"]),
                 f" of {figures['capacity']}",
                 f'<div class="vdocks">{squares}</div><div class="vdock-key">{key}</div>',
                 f"gap score {figures['gap_score']:.2f}")

    silence = card(
        "Silence", str(figures["idle_min"]), " min since a rental",
        '<div class="vmeter"><i class="vmeter-silence" '
        f'style="width:{percent(figures["staleness"])}"></i></div>'
        + ('<div class="vdock-key">longest a bike may have sat: '
           f'{span(figures["longest"][0])}{"+" if figures["longest"][1] else ""}</div>'
           if figures.get("longest") else ""),
        f"{figures['expected_rentals']:.1f} expected at "
        f"{figures['rate_per_hour']:.1f}/hr · staleness {figures['staleness']:.2f}")

    from_gap = figures["weight_gap"] * figures["gap_score"]
    from_silence = (1 - figures["weight_gap"]) * figures["staleness"]
    cleared = figures["suspicion"] >= figures["confidence"]
    held_met = figures["held"] >= figures["min_persist"]
    held = f"{figures['held']} poll" + ("" if figures["held"] == 1 else "s")
    verdict = card(
        "Suspicion", f"{figures['suspicion']:.0%}",
        f" · bar {figures['confidence']:.0%}",
        '<div class="vmeter">'
        f'<i class="vmeter-gap" style="width:{percent(from_gap)}"></i>'
        f'<i class="vmeter-silence" style="width:{percent(from_silence)}"></i>'
        f'<b style="left:{percent(figures["confidence"])}"></b></div>'
        '<div class="vmeter-key"><span class="vmeter-gap">docks '
        f'{from_gap:.0%}</span><span class="vmeter-silence">silence '
        f'{from_silence:.0%}</span></div>',
        f'<span class="{"vwhy-met" if cleared else "vwhy-unmet"}">'
        f'{"✓ clears" if cleared else "✗ below"} the {figures["confidence"]:.0%} '
        'bar</span><br>'
        f'<span class="{"vwhy-met" if held_met else "vwhy-unmet"}">'
        f'{"✓" if held_met else "✗"} held {held} · needs '
        f'{figures["min_persist"]}</span>')

    since = (f'<div class="vwhy-since"><span class="vwhy-label">Flagged docks</span> '
             f'{escape(why["docks"])}</div>' if why["docks"] else "")
    return (f'<div class="vwhy">{head}<div class="vwhy-grid">{docks}{silence}'
            f'{verdict}</div>{since}{foot}')


SLOT_FLAGGED = 5        # a display state: an unaccounted dock on a flagged station


def flag_labels(flagged_since, first_poll=None, now=None):
    """(row, text) labels for the flagged docks of history.unaccounted_since.
    Neighbouring slots whose spells began at the same poll share one label,
    centred on the group: the rows are too thin to carry a line of text each."""
    groups = []
    for slot, began in sorted(flagged_since.items()):
        if groups and groups[-1][0][-1] == slot - 1 and groups[-1][1] == began:
            groups[-1][0].append(slot)
        else:
            groups.append(([slot], began))
    return [(sum(members) / len(members) if len(members) > 1 else members[0],
             f"◀ flagged {_since(began, first_poll, now)}" if len(members) == 1 else
             f"◀ {len(members)} docks flagged {_since(began, first_poll, now)}")
            for members, began in groups]


def station_day_figure(slots, moves, flagged_since=None, bucket_minutes=10,
                       silence=None, first_poll=None):
    """One station's day as two aligned charts (history.slot_history and
    history.activity). Above, one row per dock slot, coloured by what the slot
    held at each poll. Below, rentals up and returns down per bucket.

    flagged_since is history.unaccounted_since(slots) when the station is
    flagged, and nothing otherwise. Each of those docks has its current
    unaccounted spell redrawn in the fault colour and is labelled at the end of
    its row with when the spell began; earlier spells that closed stay as they
    were.

    silence is history.slot_silence. Given, each occupied dock gets a bar beside
    its row for how long it has held what it holds, coloured for a bike by the
    chance a working one would have been rented in that time. first_poll is the
    first poll that silence and flagged_since could see, when that is earlier
    than the chart's own first column."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    active = theme()
    clear = "rgba(0,0,0,0)"
    states = ((history.SLOT_NONE, "no dock", clear),
              (history.SLOT_MECHANICAL, "Mechanical bike", _tint(active.ok, 0.85)),
              (history.SLOT_EBIKE, "Electric bike", _tint(active.note, 0.85)),
              (history.SLOT_UNACCOUNTED,
               f"{UNACCOUNTED_LABEL.capitalize()} · {UNACCOUNTED_NOTE}",
               _tint(active.caution, 0.9)),
              (history.SLOT_FREE, "Free dock", _tint(active.muted, 0.14)),
              (SLOT_FLAGGED, "Flagged dock", _tint(active.fault, 0.95)))
    names = {code: name for code, name, _ in states}
    flagged_since = flagged_since or {}
    first_poll = slots.columns[0] if first_poll is None else first_poll
    now = slots.columns[-1]
    grid = slots.copy()
    for slot, began in flagged_since.items():
        spell = (grid.columns >= began) & (grid.loc[slot] == history.SLOT_UNACCOUNTED)
        grid.loc[slot, spell] = SLOT_FLAGGED       # breaks in collection stay blank
    # What a cell says on hover: its state, and for a flagged dock the reason.
    cells = grid.map(names.get)
    for slot, began in flagged_since.items():
        cells.loc[slot] = cells.loc[slot].replace(
            "Flagged dock",
            f"Flagged dock · unaccounted for {_since(began, first_poll, now)}")
    # A stepped colour scale: state k owns the band k/6 .. (k+1)/6, and with the
    # z range set half a step wide of the codes each code lands mid-band.
    scale = [[edge / len(states), colour] for code, _, colour in states
             for edge in (code, code + 1)]

    # The two charts are sized in pixels, with room between them for the lower
    # one's legend: the legends carry the explanation, so there is no caption.
    strip = min(max(12 * len(slots), 170), 680)
    bars, between = 110, 64
    plot = strip + bars + between
    beside = silence is not None and not silence.empty
    if beside:
        fig = make_subplots(
            rows=2, cols=2, shared_xaxes="columns", shared_yaxes=True,
            row_heights=[strip, bars], column_widths=[0.86, 0.14],
            vertical_spacing=between / plot, horizontal_spacing=0.012,
            specs=[[{}, {}], [{}, None]])
    else:
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True,
                            row_heights=[strip, bars],
                            vertical_spacing=between / plot)
    # Each cell runs from its own poll to the next, so the x values are edges:
    # one more than there are columns.
    # Drawn in Paris time: plotly shows a timestamp's own wall-clock time.
    edges = list(config.local(pd.DatetimeIndex(
        [*slots.columns, slots.columns[-1] + pd.Timedelta(minutes=1)])))
    fig.add_trace(go.Heatmap(
        x=edges, y=list(grid.index), z=grid.to_numpy(), text=cells.to_numpy(),
        zmin=-0.5, zmax=len(states) - 0.5, colorscale=scale, showscale=False,
        ygap=1, hoverongaps=False,
        hovertemplate="%{x|%H:%M} · slot %{y} · %{text}<extra></extra>"),
        row=1, col=1)
    swatches = list(states[1:])                    # legend swatches only
    if (slots == history.SLOT_NONE).all(axis=0).any():
        swatches.append((None, "No data · collector off", clear))
    for code, name, colour in swatches:
        if code == SLOT_FLAGGED and not flagged_since:
            continue
        fig.add_trace(go.Scatter(
            x=[None], y=[None], mode="markers", name=name,
            marker=dict(symbol="square", size=11, color=colour,
                        line=dict(width=1, color=active.line))), row=1, col=1)
    if beside:
        # Free docks are left out: an empty dock has nothing to be silent about.
        quiet = silence[silence["state"] != history.SLOT_FREE]
        odds = heat_columns(quiet["p_taken"])
        colours, notes = [], []
        for slot, dock in quiet.iterrows():
            note = (f"slot {slot} · {names[dock['state']]} · silent "
                    f"{span(dock['minutes'])}{'+' if dock['open_ended'] else ''}")
            if pd.notna(dock["p_taken"]):
                colours.append("rgb({},{},{})".format(*odds.loc[slot]))
                note += (f" · passed over by {int(dock['passed_over'])} rentals · "
                         f"{dock['p_taken']:.0%} chance a working bike would have gone")
            else:
                colours.append(active.fault if slot in flagged_since
                               else active.caution)
            notes.append(note)
        fig.add_trace(go.Bar(
            x=quiet["minutes"] / 60, y=list(quiet.index), orientation="h",
            marker=dict(color=colours), customdata=notes, showlegend=False,
            hovertemplate="%{customdata}<extra></extra>"), row=1, col=2)
    middle = config.local(moves["bucket"] + pd.Timedelta(minutes=bucket_minutes) / 2)
    width = bucket_minutes * 60_000 * 0.8          # bar width is in milliseconds
    fig.add_trace(go.Bar(
        x=middle, y=moves["rentals"], name="Rentals ↑", width=width,
        marker_color=active.accent, legend="legend2",
        hovertemplate="%{y} rentals<extra></extra>"), row=2, col=1)
    fig.add_trace(go.Bar(
        x=middle, y=-moves["returns"], name="Returns ↓", width=width,
        marker_color=active.past, customdata=moves["returns"], legend="legend2",
        hovertemplate="%{customdata} returns<extra></extra>"), row=2, col=1)
    heading = dict(font=dict(family=themes.font_stack(active.mono), size=11,
                             color=active.muted))
    fig.update_layout(
        height=plot + 62 + 34, barmode="relative", hovermode="closest",
        legend=dict(orientation="h", x=0, y=1.0, yanchor="bottom",
                    traceorder="normal",
                    title=dict(text="Each row is one dock slot, not a numbered "
                                    "dock   ", **heading)),
        legend2=dict(orientation="h", x=0, y=bars / plot + 0.012,
                     yanchor="bottom", traceorder="normal",
                     title=dict(text=f"Seen per {bucket_minutes} min, at least   ",
                                **heading)),
        margin=dict(t=62, r=260 if flagged_since else 12, b=34, l=54))
    # Pinned to the plot's right edge rather than to a time, so the labels do
    # not stretch the time axis out past the last poll.
    for row, text in flag_labels(flagged_since, first_poll, now):
        fig.add_annotation(
            x=1, y=row, xref="x2 domain" if beside else "x domain", yref="y",
            xanchor="left", xshift=6,
            text=text, showarrow=False,
            font=dict(family=themes.font_stack(active.mono), size=11,
                      color=active.fault))
    lines = dict(gridcolor=active.line, zerolinecolor=active.line,
                 linecolor=active.line)
    fig.update_xaxes(**lines)
    fig.update_yaxes(title_text="dock slot", showgrid=False, row=1, col=1,
                     linecolor=active.line)
    fig.update_yaxes(title_text="bikes", row=2, col=1, **lines)
    if beside:
        fig.update_xaxes(
            row=1, col=2, rangemode="tozero", nticks=3, ticksuffix=" h",
            showticklabels=True,
            tickfont=dict(size=10, color=active.muted),
            title=dict(text="silent for, at most", standoff=2,
                       font=dict(family=themes.font_stack(active.mono), size=10,
                                 color=active.muted)))
        fig.update_yaxes(row=1, col=2, showgrid=False, linecolor=active.line)
    return fig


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


def apply_theme():
    """Apply the theme: Streamlit's own options, the CSS and the Plotly default
    template. Call once at the top of every page, right after set_page_config."""
    import plotly.io as pio
    active = theme()
    if _sync_native_theme(active):
        st.rerun()
    pio.templates["velib"] = _plotly_template(active)
    base = "plotly_dark" if active.base == "dark" else "plotly_white"
    pio.templates.default = f"{base}+velib"
    st.markdown(themes.css(active), unsafe_allow_html=True)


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


def page_header(title, scope=None, lede=None):
    """The page header: its title, the data it shows, and optionally the one
    sentence a reader should take away."""
    scope_html = f'<span class="vhead-scope">{scope}</span>' if scope else ""
    st.markdown(f'<div class="vhead"><h1 class="vhead-title">{title}</h1>'
                f'{scope_html}</div>', unsafe_allow_html=True)
    if lede:
        st.markdown(f'<p class="vhead-lede">{lede}</p>', unsafe_allow_html=True)


def _count(value):
    return 0 if pd.isna(value) else max(int(value), 0)


def dock_strip_html(mechanical, ebike, free, unaccounted):
    """One cell per dock: mechanical bikes, electric bikes, free docks, then the
    docks the feed does not account for."""
    cells = (['<i class="m"></i>'] * _count(mechanical)
             + ['<i class="e"></i>'] * _count(ebike)
             + ['<i class="f"></i>'] * _count(free)
             + ['<i class="u"></i>'] * _count(unaccounted))
    return f'<div class="vstrip">{"".join(cells)}</div>'


DOCK_KEY_HTML = ('<div class="vkeyrow"><span><i class="m"></i>Mechanical bike</span>'
                 '<span><i class="e"></i>Electric bike</span>'
                 '<span><i class="f"></i>Free dock</span>'
                 f'<span><i class="u"></i>Unaccounted ({UNACCOUNTED_NOTE})</span></div>')


def round_list_html(rows):
    """The round as a numbered list, each station with its dock strip. `rows`
    holds station_name, mechanical, ebike, docks_free, gap and capacity."""
    items = []
    for n, row in enumerate(rows.itertuples(), start=1):
        gap = _count(row.gap)
        items.append(
            f'<li><span class="n">{n}</span><span class="name">{row.station_name}</span>'
            f'<span class="gap">{gap}<small>of {int(row.capacity)} docks</small></span>'
            f'<div class="strip">{dock_strip_html(row.mechanical, row.ebike, row.docks_free, gap)}'
            '</div></li>')
    return f'<ol class="vround">{"".join(items)}</ol>'
