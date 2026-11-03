"""Live broken-bike map — a focused proof of concept.

Highlights the Les Halles / Chatelet focus box as a dispatch tool: a station is
flagged only when it is renting, clears the sidebar confidence bar, and its dock
gap has persisted for several polls. Every renting station is coloured by its
suspicion likelihood, green to red; a flagged one is drawn large, sized by its
estimated unrentable units (a broken bike or a dead dock), with a pale ring.
Out-of-service stands are hollow grey rings. A time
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

from velib import config, detect, history, rentals, ui  # noqa: E402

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
    "Weight on the dock gap (vs Kaspi staleness)", 0.0, 1.0, 1.0, 0.05,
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
st.sidebar.caption(
    f"Auto-refreshes every {REFRESH_SECONDS}s. The feed itself only updates "
    "about once a minute, so that is as fresh as the data gets.")

FOCUS = (config.LIVE_FOCUS.min_lat, config.LIVE_FOCUS.max_lat,
         config.LIVE_FOCUS.min_lon, config.LIVE_FOCUS.max_lon)

MAP_KEY = "live_map"       # Streamlit keeps the map's selection under this key
# How far back a dock's silence is traced. The chart shows today; a bike that
# has sat since before then is reported as silent for at least this long.
SILENCE_WINDOW_DAYS = 3
LAYER_ID = "stations"


def selected_station():
    """The id of the station last clicked on the map, or None. Clicking it again,
    or clicking empty map, clears it."""
    state = st.session_state.get(MAP_KEY)
    if not state:
        return None
    objects = state["selection"]["objects"].get(LAYER_ID, [])
    return objects[0]["station_id"] if objects else None


def render_station_day(station, snaps, events, as_of):
    """The panel for the clicked station: where its docks were through the day."""
    as_of = pd.Timestamp(as_of)
    today = as_of.normalize()
    # The slots are laid out over the last few days so that a dock's silence and
    # a flagged dock's spell do not restart at midnight; the chart shows today.
    traced = history.dock_history(
        snaps, station["station_id"], as_of,
        start=today - pd.Timedelta(days=SILENCE_WINDOW_DAYS - 1))
    docks = traced[traced["ts"] >= today]
    moves = history.activity(events, station["station_id"], as_of)
    if docks.empty:
        st.info(f"No polls for {station['station_name']} on this day yet.")
        return
    traced_slots = history.slot_history(traced)
    slots = traced_slots.loc[:, traced_slots.columns >= today]
    first_poll = traced_slots.columns[0]
    silence = history.slot_silence(traced_slots, events, station["station_id"])
    seated = silence[silence["p_taken"].notna()].sort_values("minutes")
    longest = (None if seated.empty else
               (int(seated["minutes"].iloc[-1]), bool(seated["open_ended"].iloc[-1])))
    now = docks.iloc[-1]
    window = (f"{int(now['capacity'])} docks · {docks['ts'].iloc[0]:%d %b %H:%M}"
              f"–{docks['ts'].iloc[-1]:%H:%M} UTC · {len(docks)} polls")
    with st.container(border=True):
        st.markdown(ui.station_day_header_html(
            station["station_name"], station["tip_status"], station["tip_color"],
            window,
            [("Mechanical", now["mechanical"]), ("Electric", now["ebike"]),
             ("Free docks", now["free"]),
             (ui.UNACCOUNTED_LABEL.capitalize(), now["unaccounted"]),
             ("Rentals seen", moves["rentals"].sum()),
             ("Returns seen", moves["returns"].sum()),
             ("Sat all day, at most", history.sat_all_day(slots))]),
            unsafe_allow_html=True)
        # On a flagged station, its unaccounted docks are the flagged ones.
        flagged_since = (history.unaccounted_since(traced_slots)
                         if station["is_flagged"] else None)
        st.markdown(ui.flag_reasons_html(
            ui.flag_reasons(station, weight_gap, confidence, min_persist,
                            flagged_since, first_poll, as_of, longest),
            station["tip_color"]), unsafe_allow_html=True)
        ui.chart(ui.station_day_figure(slots, moves, flagged_since,
                                       silence=silence, first_poll=first_poll))
        uncounted = int(moves["uncounted"].sum())
        with st.popover("How to read this"):
            st.markdown(
                "- **Rows are slots, not numbered docks.** The feed gives counts "
                "per station, never which dock is which.\n"
                "- Counts are laid onto the rows so that as little as possible "
                "changes between polls; the bike that leaves is taken to be the "
                "latest arrival. A row holding a bike all day is the *most* that "
                "could have sat untouched.\n"
                "- **Red** is a flagged dock, for as long as it has been "
                f"{ui.UNACCOUNTED_LABEL}.\n"
                "- **The bar beside a row** is that dock's silence: how long it "
                "has held what it holds, traced back up to "
                f"{SILENCE_WINDOW_DAYS} days. For a bike its colour is the chance "
                "a working one would have been rented in that time, given the "
                "rentals that passed it over.\n"
                "- Rentals and returns are a floor: one of each inside the same "
                f"minute cancel out. {uncounted} ambiguous poll intervals today "
                "(a van, a capacity change, not renting) count nothing.")


@st.fragment(run_every=REFRESH_SECONDS)
def render_live():
    snaps, events, rates = ui.load_focus_data(CITY, FOCUS, ui.snapshot_mtime(CITY))
    if snaps.empty:
        st.info("No stations in the focus box yet.")
        return

    # The time control sits on the page, always visible: following the latest
    # poll by default, and a scrubber over every collected poll once that is
    # switched off. Options are the display strings themselves, since that is
    # what the URL binding stores; seconds keep them unique, as two polls can
    # share a minute.
    times = sorted(snaps["ts"].unique())
    stamps = {pd.Timestamp(t).strftime("%d %b %H:%M:%S UTC"): t for t in times}
    follow_col, time_col = st.columns([1, 4], vertical_alignment="bottom")
    follow_live = follow_col.toggle(
        "Follow live", value=True, key="live_follow", bind="query-params",
        help="On: the map shows the latest poll and moves with it. Off: drag "
             "the slider to replay any poll collected so far.")
    if follow_live or len(times) == 1:
        time_col.select_slider(
            "Latest poll — switch off Follow live to scrub back through the day",
            options=list(stamps), value=list(stamps)[-1], disabled=True)
        as_of = times[-1]
    else:
        picked = time_col.select_slider(
            "Replaying — drag to any poll collected so far",
            options=list(stamps), value=list(stamps)[-1],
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
    flagged_docks = int(flagged_df["broken_estimate"].sum())
    cols[0].metric("Flagged to visit", f"{len(flagged_df)}",
                   f"{ui.docks_label(flagged_docks)} · ≥{confidence:.0%} · "
                   f"held ≥{int(min_persist)} polls",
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

    # Every renting station is coloured by its likelihood, so a healthy one is
    # green and the legend under the map is true of every dot. Flagged = large
    # (size by unrentable count) with a pale ring so it lifts off the basemap;
    # renting but unflagged = a small dot, outlined in the page colour; out of
    # service = a hollow grey ring.
    share = cf["likelihood"].clip(0.0, 1.0)
    cf["pct"] = (share * 100).round(0).astype(int)
    cf["idle_min"] = cf["idle_minutes"].round(0).astype(int)
    cf[["r", "g", "b"]] = ui.heat_columns(share)
    cf["a"] = 215
    look = ui.theme()
    cf[["lr", "lg", "lb", "la"]] = ui.rgba(look.text, 235)
    cf["radius"] = 24 + 28 * cf["broken_estimate"].clip(upper=8)
    dim = (~out_of_service) & (~flagged)
    cf.loc[dim, "a"] = 200
    cf.loc[dim, ["lr", "lg", "lb", "la"]] = ui.rgba(look.ground, 230)
    cf.loc[dim, "radius"] = 14
    cf.loc[out_of_service, ["r", "g", "b", "a"]] = ui.rgba(look.muted, 25)
    cf.loc[out_of_service, ["lr", "lg", "lb", "la"]] = ui.rgba(look.muted, 220)
    cf.loc[out_of_service, "radius"] = 15
    # The clicked station wears the accent ring, whatever else it is.
    selected_id = selected_station()
    cf.loc[cf["station_id"] == selected_id, ["lr", "lg", "lb", "la"]] = ui.rgba(look.accent, 255)

    # The day's rentals go into the tooltip as text; the raw columns (one is a
    # timestamp) are dropped again so the map layer is not asked to serialise them.
    cf = cf.join(rentals.rentals_on_day(events, as_of), on="station_id")
    cf[list(ui.LIVE_TOOLTIP_FIELDS)] = cf.apply(ui.live_tooltip_fields, axis=1)
    cf = cf.drop(columns=list(rentals.DAY_COLUMNS))

    # Each flagged station carries the number of its docks that are flagged,
    # written on the disc in the page colour. The label layer is not pickable, so
    # hovering and clicking still reach the station underneath.
    labels = cf.loc[flagged, ["lon", "lat"]].assign(
        label=cf.loc[flagged, "broken_estimate"].astype(int).astype(str))
    deck = pdk.Deck(
        layers=[
            pdk.Layer(
                "ScatterplotLayer", id=LAYER_ID, data=cf,
                get_position="[lon, lat]",
                get_fill_color="[r, g, b, a]", get_radius="radius",
                stroked=True, get_line_color="[lr, lg, lb, la]",
                line_width_min_pixels=1.5,
                pickable=True, radius_min_pixels=4, radius_max_pixels=44),
            pdk.Layer(
                "TextLayer", id="flagged-docks", data=labels,
                get_position="[lon, lat]", get_text="label",
                get_color=ui.rgba(look.ground, 255), get_size=16,
                size_units="'pixels'", font_weight=700,
                get_text_anchor="'middle'",
                get_alignment_baseline="'center'", pickable=False),
        ],
        initial_view_state=pdk.ViewState(
            latitude=float(cf["lat"].mean()), longitude=float(cf["lon"].mean()),
            zoom=15.1, pitch=0),
        tooltip={"html": ui.live_tooltip_template(),
                 "style": ui.live_tooltip_style()},
        map_style=None)
    # The focus box is ~1.3 km square; a full-width map stretches it into a thin
    # strip and the cluster becomes unreadable. Keep the map in a near-square
    # column and give the rest of the row to the list a dispatcher reads off.
    map_col, queue_col = st.columns(2, gap="large")
    with map_col:
        st.pydeck_chart(deck, width="stretch", height=520, key=MAP_KEY,
                        on_select="rerun", selection_mode="single-object")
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
                             "broken_estimate": "Unaccounted docks"}),
            width="stretch", hide_index=True,
            column_config={
                "Suspicion": ui.bar_column("Suspicion", 100, "%d%%"),
                "Unaccounted docks": st.column_config.NumberColumn(
                    "Unaccounted docks", width="medium",
                    help="Docks the feed counts in the station's capacity but "
                         "reports as neither holding a rentable bike nor free: "
                         "a broken bike locked in the dock, or a dock that is "
                         "broken or not reporting."),
            })
    dead_n = int(out_of_service.sum())
    st.caption(
        f"Colour is suspicion, green to red. Large with a pale ring = flagged "
        f"({len(flagged_df)} ≥{confidence:.0%} with a gap held "
        f"≥{int(min_persist)} polls, sized by unrentable units); the number on "
        f"it is how many of its docks are flagged. Small = renting "
        f"but below the bar. Hollow grey = {dead_n} out of service.")

    chosen = cf[cf["station_id"] == selected_id]
    if chosen.empty:
        st.caption("Click a station on the map to see its docks through the day.")
    else:
        render_station_day(chosen.iloc[0], snaps, events, as_of)


render_live()

with st.expander("How this is calculated", expanded=True):
    st.markdown(
        "Two independent signals, blended into one **suspicion** score. Neither is "
        "proof alone — the *gap* can't tell a broken bike from a broken dock, and "
        "*silence* can't tell a fault from a quiet corner. The weight starts at the "
        "gap alone ($w = 1$): on the Lyon backtest the gap beat the blend at every "
        "cut-off, and silence scored below chance. Lower $w$ to blend silence back in.")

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
        "**On the map** — every renting station is coloured by its likelihood $L$, green "
        "to red. A station is **flagged** (drawn large with a pale ring, size by "
        "unrentable units $\\max(g,0)$ — a broken bike *or* a dead dock) only when it is "
        "renting, clears the confidence bar, and its gap has persisted for the set number "
        "of polls. Renting stations below the bar stay **small**; **out-of-service** "
        "(not renting) stands are **hollow grey rings** and never flagged — their gap is almost surely "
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
