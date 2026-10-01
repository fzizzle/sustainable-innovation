"""Live broken-bike map — a focused proof of concept.

Highlights every station in the Les Halles / Chatelet focus box by how strongly
the detector suspects a broken bike (colour) and how many units look unrentable —
a broken bike or a broken dock (size) — with a time scrubber to replay the
history and a ~60 s auto-refresh. Out-of-service (not renting) stations are
greyed and excluded from the totals. The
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
ui.apply_theme()
ui.masthead("Live broken-bike map", kicker="Les Halles · live",
            standfirst="Suspicion by colour, likely-broken count by size — "
            "refreshed every minute from the live Vélib' feed.")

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

    # A station that is not renting is out of service: its dock gap is far more
    # likely dead docks than broken bikes, and its "staleness" is just emptiness,
    # not evidence. Separate it out, grey it on the map, and keep it out of the
    # suspicion totals — mirroring rank_stations, which drops such stations too.
    out_of_service = cf["flags"].fillna("").str.contains("not_renting")
    live = cf[~out_of_service]
    dead_n = int(out_of_service.sum())

    total_unrentable = int(live["broken_estimate"].sum())
    cols = st.columns(4)
    cols[0].metric("Stations renting", f"{len(live)}",
                   f"{dead_n} out of service" if dead_n else None,
                   delta_color="off")
    cols[1].metric("Est. unrentable units (bike or dock)", f"{total_unrentable}")
    if not live.empty:
        worst = live.loc[live["likelihood"].idxmax()]
        cols[2].metric("Most-suspect station", f"{worst['likelihood']:.0%}",
                       worst["station_name"], delta_color="off")
    else:
        cols[2].metric("Most-suspect station", "—", "no renting stations",
                       delta_color="off")
    cols[3].metric("As of", pd.Timestamp(as_of).strftime("%d %b %H:%M UTC"))

    # Colour: faint green (unsuspicious) -> hot red (suspect), by likelihood.
    # Size: the estimated unrentable-unit count. Out-of-service stations are grey.
    share = cf["likelihood"].clip(0.0, 1.0)
    cf["pct"] = (share * 100).round(0).astype(int)
    cf["idle_min"] = cf["idle_minutes"].round(0).astype(int)
    cf["r"] = (255 * share).astype(int)
    cf["g"] = (180 * (1 - share)).astype(int)
    cf["b"] = 70
    cf["a"] = (40 + 180 * share).astype(int)
    cf["radius"] = 24 + 28 * cf["broken_estimate"].clip(upper=8)
    cf.loc[out_of_service, ["r", "g", "b", "a"]] = [130, 130, 130, 110]
    cf.loc[out_of_service, "radius"] = 18

    def _tip(row):
        if "not_renting" in (row["flags"] or ""):
            return (f"{row['station_name']}\nOUT OF SERVICE (not renting)\n"
                    f"~{row['broken_estimate']} unrentable docks\n"
                    f"{row['bikes']} bikes / {row['capacity']} docks")
        extra = f"\n⚑ {row['flags']}" if row["flags"] else ""
        return (f"{row['station_name']}\nsuspicion {row['pct']}%\n"
                f"~{row['broken_estimate']} unrentable (broken bike or dock)\n"
                f"idle {row['idle_min']} min · turnover ≈{row['rate_per_hour']:.1f}/hr\n"
                f"→ ≈{row['expected_rentals']:.1f} rentals expected in that gap, 0 seen\n"
                f"{row['bikes']} bikes / {row['capacity']} docks{extra}")

    cf["tip"] = cf.apply(_tip, axis=1)

    deck = pdk.Deck(
        layers=[pdk.Layer(
            "ScatterplotLayer", data=cf, get_position="[lon, lat]",
            get_fill_color="[r, g, b, a]", get_radius="radius",
            pickable=True, radius_min_pixels=4, radius_max_pixels=44)],
        initial_view_state=pdk.ViewState(
            latitude=float(cf["lat"].mean()), longitude=float(cf["lon"].mean()),
            zoom=15.1, pitch=0),
        tooltip={"text": "{tip}"},
        map_style=None)
    # The focus box is ~1.3 km square; a full-width map stretches it into a thin
    # strip and the cluster becomes unreadable. Keep the map in a centred,
    # near-square column and zoom in so the box fills it.
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        st.pydeck_chart(deck, use_container_width=True, height=620)
    if dead_n:
        st.caption(f"Grey = {dead_n} station(s) not renting (out of service), "
                   "excluded from the suspicion totals.")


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
        "- **Turnover (puts the idle spell to scale)** — the tooltip shows μ "
        "(`rentals/hr`) and the **expected rentals** `μ·t` during the idle gap. "
        "A 30-minute idle at a station that normally turns over ~1 bike/hr is only "
        "~0.5 expected rentals — probably just *unused*, not stale; the same idle "
        "where ~6 rentals were expected is the suspicious case. Staleness is "
        "exactly `1 − exp(−expected)`.\n"
        "- **Likelihood (colour)** `L = w·gap_score + (1−w)·s`, where `w` is the "
        "sidebar weight. A **relative suspicion index in [0,1], not a calibrated "
        "probability** — and because Vélib' publishes no disabled-bike counts it "
        "**cannot be validated on Paris**. The Broken-bikes page scores the "
        "method on Lyon, the only city with ground-truth labels.\n"
        "- **Estimated unrentable units (size, and the area total)** `= max(g, 0)` "
        "— a broken bike **or** a broken/offline dock; the gap cannot tell them "
        "apart, so this is *not* a count of broken bikes.\n"
        "- **Out-of-service stations** (not renting) are shown in **grey** and "
        "excluded from the totals: their gap is almost certainly dead docks, and "
        "their staleness is just emptiness (nothing to rent), not evidence of a "
        "broken bike — the same reason the ranking drops them.")

st.caption("Focus box: Les Halles / Châtelet / Sentier — the densest hub in the "
           "collected network. The poller still collects all of central Paris; "
           "this view is a proof of concept on one area.")
