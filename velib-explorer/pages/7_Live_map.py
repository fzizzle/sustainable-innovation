"""Live broken-bike map — a focused proof of concept.

Highlights every station in the Les Halles / Chatelet focus box by how strongly
the detector suspects a broken bike (colour) and how many look broken (size),
with a time scrubber to replay the history and a ~60 s auto-refresh. The
likelihood is a relative suspicion index, not a calibrated probability, and
cannot be validated on Paris — see the methodology panel.
"""

import sys
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import config, detect, ui  # noqa: E402

REFRESH_SECONDS = 60   # the Velib GBFS feed refreshes about once a minute
CITY = "paris"         # the focus box is in Paris; Lyon has no stations here

st.set_page_config(page_title="Live map", page_icon="📍", layout="wide")
st.title("Live broken-bike map — Les Halles")

if CITY not in ui.snapshot_cities():
    st.error("No Paris snapshots collected yet. Start the poller:\n\n"
             "`cd velib-explorer && ./run_poller.sh &`")
    st.stop()

weight_gap = st.sidebar.slider(
    "Weight on the dock gap (vs Kaspi staleness)", 0.0, 1.0, 0.5, 0.05,
    key="live_weight")
follow_live = st.sidebar.checkbox("Follow live (latest poll)", value=True,
                                  key="live_follow")
st.sidebar.caption(
    f"Auto-refreshes every {REFRESH_SECONDS}s. The feed itself only updates "
    "about once a minute, so that is as fresh as the data gets.")

FOCUS = (config.LIVE_FOCUS.min_lat, config.LIVE_FOCUS.max_lat,
         config.LIVE_FOCUS.min_lon, config.LIVE_FOCUS.max_lon)


@st.fragment(run_every=REFRESH_SECONDS)
def render_live():
    snaps, events, rates = ui.load_focus_data(CITY, FOCUS, ui.snapshot_mtime(CITY))
    if snaps.empty:
        st.info("No stations in the focus box yet.")
        return

    times = sorted(snaps["ts"].unique())
    if follow_live or len(times) == 1:
        as_of = times[-1]
    else:
        as_of = st.select_slider(
            "Time", options=times, value=times[-1],
            format_func=lambda t: pd.Timestamp(t).strftime("%d %b %H:%M UTC"),
            key="live_time")

    cf = detect.certainty_frame(snaps, events, rates,
                                weight_gap=weight_gap, as_of=as_of)
    cf = cf.dropna(subset=["lat", "lon"]).copy()
    if cf.empty:
        st.info("Nothing to show at this time.")
        return

    total_broken = int(cf["broken_estimate"].sum())
    worst = cf.loc[cf["likelihood"].idxmax()]
    cols = st.columns(4)
    cols[0].metric("Stations in view", f"{len(cf)}")
    cols[1].metric("Estimated broken bikes", f"{total_broken}")
    cols[2].metric("Most-suspect station",
                   f"{worst['likelihood']:.0%}", worst["station_name"],
                   delta_color="off")
    cols[3].metric("As of", pd.Timestamp(as_of).strftime("%d %b %H:%M UTC"))

    # Colour: faint green (unsuspicious) -> hot red (suspect), by likelihood.
    # Size: the estimated broken count, so a big red dot = many likely-broken bikes.
    share = cf["likelihood"].clip(0.0, 1.0)
    cf["r"] = (255 * share).astype(int)
    cf["g"] = (180 * (1 - share)).astype(int)
    cf["b"] = 70
    cf["a"] = (40 + 180 * share).astype(int)
    cf["radius"] = 40 + 45 * cf["broken_estimate"].clip(upper=8)
    cf["pct"] = (share * 100).round(0).astype(int)

    st.pydeck_chart(pdk.Deck(
        layers=[pdk.Layer(
            "ScatterplotLayer", data=cf, get_position="[lon, lat]",
            get_fill_color="[r, g, b, a]", get_radius="radius",
            pickable=True, radius_min_pixels=5, radius_max_pixels=60)],
        initial_view_state=pdk.ViewState(
            latitude=float(cf["lat"].mean()), longitude=float(cf["lon"].mean()),
            zoom=14, pitch=0),
        tooltip={"text": "{station_name}\nsuspicion {pct}%\n"
                         "~{broken_estimate} likely broken\n"
                         "{bikes} bikes / {capacity} docks"},
        map_style=None))


render_live()

with st.expander("How this is calculated"):
    st.markdown(
        "- **Dock gap** `g = capacity − bikes − free docks` — docks neither free "
        "nor holding a rentable bike, right now. It cannot tell a broken bike "
        "from a broken dock.\n"
        "- **Gap score** `= min(max(g,0) / 6, 1)` — saturates at 6; six dead "
        "docks is not twice as urgent as three.\n"
        "- **Staleness** `s = 1 − exp(−μ·t)` — the probability a would-be renter "
        "arrived during the station's no-rental spell (μ = rentals/hour for this "
        "station-hour, t = minutes idle).\n"
        "- **Likelihood (colour)** `L = w·gap_score + (1−w)·s`, where `w` is the "
        "sidebar weight. A **relative suspicion index in [0,1], not a calibrated "
        "probability** — and because Vélib' publishes no disabled-bike counts it "
        "**cannot be validated on Paris**. The Broken-bikes page scores the "
        "method on Lyon, the only city with ground-truth labels.\n"
        "- **Estimated broken bikes (size, and the area total)** `= max(g, 0)`.")

st.caption("Focus box: Les Halles / Châtelet / Sentier — the densest hub in the "
           "collected network. The poller still collects all of central Paris; "
           "this view is a proof of concept on one area.")
