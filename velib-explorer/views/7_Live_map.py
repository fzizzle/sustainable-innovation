"""Live broken-bike map — a focused proof of concept.

Highlights the Les Halles / Chatelet focus box as a dispatch tool: a station is
flagged (hot) only when it is renting, clears the sidebar confidence bar, and its
dock gap has persisted for several polls; everything else is dimmed to context
and out-of-service stands are greyed. Colour is the suspicion likelihood, circle
size the estimated unrentable units (a broken bike or a dead dock). A time
scrubber replays the history; it auto-refreshes about once a minute. The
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

ui.collection_panel()

if CITY not in ui.snapshot_cities():
    st.error("No Paris snapshots collected yet. Press **Start collecting** in "
             "the sidebar, or run `python3 -m velib.poller start`.")
    st.stop()

# Every control is bound to the URL, so a browser refresh (which starts a new
# Streamlit session) or a shared link restores the same view instead of
# snapping back to the defaults.
weight_gap = st.sidebar.slider(
    "Weight on the dock gap (vs Kaspi staleness)", 0.0, 1.0, 0.5, 0.05,
    key="live_weight", bind="query-params")
confidence = st.sidebar.slider(
    "Confidence to flag a station", 0.0, 1.0, 0.75, 0.05, format="%.2f",
    key="live_tau", bind="query-params",
    help="Only stations at least this suspicious are flagged to visit and "
         "counted. L is a relative suspicion index, not a probability, so this "
         "is a tuning knob — raise it until the flagged set is worth a trip.")
min_persist = st.sidebar.number_input(
    "...and the gap held for at least (polls)", 1, 20, 3, 1, key="live_persist",
    bind="query-params",
    help="A dock gap must survive this many consecutive polls (~1 min each) "
         "before a station is flagged, so rebalancing vans and one-off "
         "mis-reports don't trigger it.")
follow_live = st.sidebar.checkbox("Follow live (latest poll)", value=True,
                                  key="live_follow", bind="query-params")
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
        # Options are the display strings themselves, since that is what the URL
        # binding stores. Seconds keep them unique: two polls can share a minute.
        stamps = {pd.Timestamp(t).strftime("%d %b %H:%M:%S UTC"): t for t in times}
        picked = st.select_slider(
            "Time", options=list(stamps), value=list(stamps)[-1],
            key="live_time", bind="query-params")
        as_of = stamps[picked]

    cf = detect.certainty_frame(snaps, events, rates,
                                weight_gap=weight_gap, as_of=as_of)
    cf = cf.dropna(subset=["lat", "lon"]).copy()
    if cf.empty:
        st.info("Nothing to show at this time.")
        return

    # Out of service (not renting): the dock gap is near-certainly dead docks and
    # the staleness is just emptiness, not evidence. Greyed, and never flagged.
    out_of_service = cf["flags"].fillna("").str.contains("not_renting")

    # Flag only what is actionable: renting, confident enough (likelihood >= the
    # confidence bar), and persistent (a gap held for >= min_persist polls, so a
    # rebalancing van or a one-poll blip does not count).
    flagged = ((~out_of_service)
               & (cf["likelihood"] >= confidence)
               & (cf["persistence"] >= min_persist))
    cf["is_flagged"] = flagged
    flagged_df = cf[flagged]

    # Honest headline: discount each station by its own confidence, so a
    # 64%-likely gap of 4 counts as ~2.6 expected broken units, not 4.
    expected_broken = int(round(
        (flagged_df["likelihood"] * flagged_df["broken_estimate"]).sum()))

    cols = st.columns(4)
    cols[0].metric("Flagged to visit", f"{len(flagged_df)}",
                   f"≥{confidence:.0%} · held ≥{int(min_persist)} polls",
                   delta_color="off", delta_arrow="off")
    cols[1].metric(
        "Weighted units", f"{expected_broken}",
        help="Σ likelihood × unrentable units over the flagged stations — each "
             "discounted by its own suspicion. L is not a calibrated probability, "
             "so this is a weighted count, not a true expectation.")
    if not flagged_df.empty:
        worst = flagged_df.loc[flagged_df["likelihood"].idxmax()]
        cols[2].metric("Top suspect", f"{worst['likelihood']:.0%}",
                       worst["station_name"], delta_color="off",
                       delta_arrow="off")
    else:
        cols[2].metric("Top suspect", "—", "none above the bar",
                       delta_color="off", delta_arrow="off")
    cols[3].metric("As of", pd.Timestamp(as_of).strftime("%H:%M"),
                   pd.Timestamp(as_of).strftime("%d %b · UTC"),
                   delta_color="off", delta_arrow="off")

    # Flagged = hot (colour by likelihood, size by unrentable count, a pale ring
    # so it lifts off the basemap); renting but unflagged = dim context; out of
    # service = a hollow grey ring.
    share = cf["likelihood"].clip(0.0, 1.0)
    cf["pct"] = (share * 100).round(0).astype(int)
    cf["idle_min"] = cf["idle_minutes"].round(0).astype(int)
    cf[["r", "g", "b"]] = ui.heat_columns(share)
    cf["a"] = 215
    cf[["lr", "lg", "lb", "la"]] = [234, 237, 232, 235]
    cf["radius"] = 24 + 28 * cf["broken_estimate"].clip(upper=8)
    dim = (~out_of_service) & (~flagged)
    cf.loc[dim, ["r", "g", "b", "a"]] = [86, 112, 104, 120]
    cf.loc[dim, ["lr", "lg", "lb", "la"]] = [147, 160, 154, 190]
    cf.loc[dim, "radius"] = 14
    cf.loc[out_of_service, ["r", "g", "b", "a"]] = [130, 130, 130, 35]
    cf.loc[out_of_service, ["lr", "lg", "lb", "la"]] = [147, 160, 154, 210]
    cf.loc[out_of_service, "radius"] = 15

    def _tip(row):
        if "not_renting" in (row["flags"] or ""):
            return (f"{row['station_name']}\nOUT OF SERVICE (not renting)\n"
                    f"~{row['broken_estimate']} unrentable docks\n"
                    f"{row['bikes']} bikes / {row['capacity']} docks")
        head = "● FLAGGED" if row["is_flagged"] else "· below the bar"
        extra = f"\n⚑ {row['flags']}" if row["flags"] else ""
        return (f"{row['station_name']}  [{head}]\nsuspicion {row['pct']}%\n"
                f"~{row['broken_estimate']} unrentable (broken bike or dock)\n"
                f"held {int(row['persistence'])} polls · idle {row['idle_min']} min\n"
                f"turnover ≈{row['rate_per_hour']:.1f}/hr → "
                f"≈{row['expected_rentals']:.1f} expected, 0 seen\n"
                f"{row['bikes']} bikes / {row['capacity']} docks{extra}")

    cf["tip"] = cf.apply(_tip, axis=1)

    deck = pdk.Deck(
        layers=[pdk.Layer(
            "ScatterplotLayer", data=cf, get_position="[lon, lat]",
            get_fill_color="[r, g, b, a]", get_radius="radius",
            stroked=True, get_line_color="[lr, lg, lb, la]",
            line_width_min_pixels=1.5,
            pickable=True, radius_min_pixels=4, radius_max_pixels=44)],
        initial_view_state=pdk.ViewState(
            latitude=float(cf["lat"].mean()), longitude=float(cf["lon"].mean()),
            zoom=15.1, pitch=0),
        tooltip={"text": "{tip}"},
        map_style=None)
    # The focus box is ~1.3 km square; a full-width map stretches it into a thin
    # strip and the cluster becomes unreadable. Keep the map in a near-square
    # column and give the rest of the row to the list a dispatcher reads off.
    map_col, queue_col = st.columns(2, gap="large")
    with map_col:
        st.pydeck_chart(deck, width="stretch", height=520)
        ui.heat_legend("0 · healthy", "suspect · 1", "suspicion L")
    with queue_col:
        if flagged_df.empty:
            st.markdown("#### Watch list")
            st.caption("Nothing clears the bar right now. These are the renting "
                       "stations closest to it — not flagged, not counted.")
            queue = cf[~out_of_service]
        else:
            st.markdown("#### Dispatch queue")
            st.caption("Flagged stations, most suspect first.")
            queue = cf[flagged]
        queue = queue.sort_values("likelihood", ascending=False).head(10)
        st.dataframe(
            queue[["station_name", "pct", "broken_estimate"]]
            .rename(columns={"station_name": "Station", "pct": "Suspicion",
                             "broken_estimate": "Units"}),
            width="stretch", hide_index=True,
            column_config={
                "Suspicion": ui.bar_column("Suspicion", 100, "%d%%"),
                "Units": st.column_config.NumberColumn(
                    "Units", width="small",
                    help="Estimated unrentable units: a broken bike or a "
                         "dead dock."),
            })
    dead_n = int(out_of_service.sum())
    st.caption(
        f"● Hot = flagged ({len(flagged_df)} ≥{confidence:.0%} with a gap held "
        f"≥{int(min_persist)} polls, sized by unrentable units). · Dim = renting "
        f"but below the bar. Grey = {dead_n} out of service.")


render_live()

with st.expander("How this is calculated", expanded=True):
    st.markdown(
        "Two independent signals, blended into one **suspicion** score. Neither is "
        "proof alone — the *gap* can't tell a broken bike from a broken dock, and "
        "*silence* can't tell a fault from a quiet corner — so we read them together.")

    sig_gap, sig_stale = st.columns(2, gap="large")
    with sig_gap:
        with st.container(border=True):
            st.markdown("**◧ Dock gap** — unrentable slots, right now")
            st.latex(r"g = \text{capacity} - \text{bikes} - \text{free docks}")
            st.latex(r"\text{gap score} = \min\!\left(\frac{\max(g,0)}{6},\; 1\right)")
            st.caption("Saturates at 6 — six dead docks isn't twice as urgent as "
                       "three. Can't separate a broken bike from a broken dock.")
    with sig_stale:
        with st.container(border=True):
            st.markdown("**◷ Staleness** — how surprising the silence is")
            st.latex(r"s = 1 - e^{-\mu t}")
            st.markdown(r"turnover $\mu$ (rentals/hr), idle time $t$ — i.e. with "
                        r"$\mathbb{E}[\text{rentals}]=\mu t$ expected in the gap, "
                        r"$s = 1 - e^{-\mathbb{E}[\text{rentals}]}$.")
            st.caption("A long idle at a quiet stand is unremarkable; the same "
                       "idle at a busy one is a red flag.")

    st.markdown("**Blended suspicion** — the dock-gap weight $w$ is the sidebar slider:")
    st.latex(r"L \;=\; w \cdot \text{gap score} \;+\; (1-w)\cdot s "
             r"\qquad\qquad L \in [0,\,1]")
    ui.heat_legend("0 · healthy", "suspect · 1", "colour = likelihood L")
    st.markdown(
        "**On the map** — a station is **flagged** (hot, colour by likelihood $L$, size by "
        "unrentable units $\\max(g,0)$ — a broken bike *or* a dead dock) only when it is "
        "renting, clears the confidence bar, and its gap has persisted for the set number "
        "of polls. Renting stations below the bar are **dimmed** to context; **out-of-service** "
        "(not renting) stands are **greyed** and never flagged — their gap is almost surely "
        "dead docks and their silence just emptiness. The headline "
        "*confidence-weighted units* discounts each flagged station by its own "
        "likelihood — a weighted count, not a calibrated expectation.")

    with st.container(border=True):
        st.markdown(
            r"**Worked example** &nbsp;·&nbsp; idle $t = 30$ min  "
            "\n"
            r"- quiet stand $\mu \approx 1/\text{hr}$ → $\mu t = 0.5$ expected → "
            r"$s = 1 - e^{-0.5} \approx 0.39$ — barely stale, probably just *unused*  "
            "\n"
            r"- busy stand $\mu \approx 12/\text{hr}$ → $\mu t = 6$ expected → "
            r"$s = 1 - e^{-6} \approx 0.998$ — **that's the red case**")

    st.markdown("**Where the method comes from**")
    st.markdown(
        "- **Staleness** $s=1-e^{-\\mu t}$ is the probability of at least one "
        "arrival in a [Poisson process]"
        "(https://en.wikipedia.org/wiki/Poisson_point_process) of rate $\\mu$ "
        "over time $t$ — equivalently the CDF of the [exponential distribution]"
        "(https://en.wikipedia.org/wiki/Exponential_distribution). Applied to "
        "spotting unusable shared bikes by Kaspi, Raviv & Tzur (2016), *Detection "
        "of unusable bicycles in bike-sharing systems*, Omega 65:10–16 "
        "([doi:10.1016/j.omega.2015.12.001]"
        "(https://doi.org/10.1016/j.omega.2015.12.001)).\n"
        "- **Turnover** $\\mu$ is an [empirical-Bayes]"
        "(https://en.wikipedia.org/wiki/Empirical_Bayes_method) estimate, each "
        "station-hour shrunk toward the network mean "
        "$\\mu=\\tfrac{r+\\alpha\\bar\\mu}{h+\\alpha}$ (rentals $r$, exposure "
        "hours $h$, prior weight $\\alpha$) — a [shrinkage estimator]"
        "(https://en.wikipedia.org/wiki/Shrinkage_%28statistics%29).\n"
        "- **Validation** uses [precision@k]"
        "(https://en.wikipedia.org/wiki/Evaluation_measures_%28information_retrieval%29) "
        "against Lyon's published disabled-bike counts, read as lift over a random "
        "baseline.\n"
        "- **Dock gap**, the **blend weight** $w$, and the **persistence** filter "
        "are our own heuristics — no external source, and on Paris no way to "
        "validate them.")
    st.caption("L is a relative suspicion index, not a calibrated probability, and "
               "cannot be validated on Paris (Vélib' publishes no disabled-bike "
               "counts). The Broken-bikes page scores the method on Lyon, the only "
               "city with ground-truth labels.")

st.caption("Focus box: Les Halles / Châtelet / Sentier — the densest hub in the "
           "collected network. The poller still collects all of central Paris; "
           "this view is a proof of concept on one area.")
