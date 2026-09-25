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
