"""Shared Streamlit helpers. No analysis logic lives here."""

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
def load_snapshot_data(city):
    """Snapshots, inferred events and demand rates for one city. Cached together
    because the three are always wanted at once and the middle two are derived."""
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
