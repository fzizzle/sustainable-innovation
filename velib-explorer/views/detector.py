"""Broken bike detector: which stations to send a mechanic to, and why.

A station is flagged when it is renting, its suspicion clears the threshold and
its dock gap has held for several polls. The round lists flagged stations by
how many docks are unaccounted for, each drawn as its row of docks. The map
covers the whole study area; clicking a station opens its docks over the day.
"""

import sys
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import config, detect, history, rentals, ui  # noqa: E402

REFRESH_SECONDS = 60   # the Vélib' feed refreshes about once a minute
CITY = "paris"
MAP_KEY = "detector_map"
LAYER_ID = "stations"
ROUND_LENGTH = 12
# How far back a dock's silence is traced. The chart shows the selected day.
SILENCE_WINDOW_DAYS = 3

st.set_page_config(page_title="Broken bike detector", layout="wide")
ui.apply_theme()

if CITY not in ui.snapshot_cities():
    ui.page_header("Broken bike detector")
    st.error("No Paris snapshots on disk. Run `python3 -m velib.poller start` "
             "from `velib-explorer/` to collect some.")
    st.stop()

with st.sidebar:
    st.subheader("Flagging")
    confidence = st.slider(
        "Suspicion threshold", 0.0, 1.0, 0.75, 0.05, format="%.2f",
        key="det_threshold", bind="query-params",
        help="A station is flagged when its suspicion reaches this. With the "
             "weight on the dock gap alone, suspicion is the number of "
             "unaccounted docks divided by 6, capped at 1.")
    min_persist = st.number_input(
        "Gap held for at least (polls)", 1, 20, 3, 1, key="det_persist",
        bind="query-params",
        help="The gap must last this many consecutive polls (about a minute "
             "each), so a rebalancing van or a one-poll error does not count.")
    weight_gap = st.slider(
        "Weight on the dock gap", 0.0, 1.0, 1.0, 0.05, key="det_weight",
        bind="query-params",
        help="1 uses the dock gap alone, the best performer on the Lyon "
             "backtest. Lower values blend in staleness: how long a busy "
             "station has gone without a rental.")
    if weight_gap == 1.0:
        threshold_docks = next(n for n in range(0, 7) if n / 6 >= confidence - 1e-9)
        st.caption(f"At this weight a station is flagged with at least "
                   f"{threshold_docks} unaccounted docks.")


def selected_station():
    """The id of the station last clicked on the map, or None."""
    state = st.session_state.get(MAP_KEY)
    if not state:
        return None
    objects = state["selection"]["objects"].get(LAYER_ID, [])
    return objects[0]["station_id"] if objects else None


def time_control(times):
    """Follow the latest poll, or replay any collected one."""
    stamps = {config.local(t).strftime("%d %b %H:%M:%S"): t for t in times}
    follow_col, time_col = st.columns([1, 5], vertical_alignment="bottom")
    follow = follow_col.toggle(
        "Follow latest", value=True, key="det_follow", bind="query-params",
        help="On: show the latest poll. Off: pick any poll collected so far.")
    if follow or len(times) == 1:
        time_col.select_slider("Poll shown", options=list(stamps),
                               value=list(stamps)[-1], disabled=True)
        return times[-1]
    picked = time_col.select_slider("Poll shown", options=list(stamps),
                                    value=list(stamps)[-1], key="det_time",
                                    bind="query-params")
    return stamps[picked]


def render_station(station, snaps, events, as_of):
    """The selected station: its docks over the day and why it is or is not
    flagged."""
    as_of = pd.Timestamp(as_of)
    today = config.day_start(as_of)
    traced = history.dock_history(
        snaps, station["station_id"], as_of,
        start=today - pd.Timedelta(days=SILENCE_WINDOW_DAYS - 1))
    docks = traced[traced["ts"] >= today]
    moves = history.activity(events, station["station_id"], as_of)
    if docks.empty:
        st.info(f"No polls for {station['station_name']} on this day.")
        return
    traced_slots = history.slot_history(traced)
    slots = traced_slots.loc[:, traced_slots.columns >= today]
    first_poll = traced_slots.columns[0]
    silence = history.slot_silence(traced_slots, events, station["station_id"])
    seated = silence[silence["p_taken"].notna()].sort_values("minutes")
    longest = (None if seated.empty else
               (int(seated["minutes"].iloc[-1]), bool(seated["open_ended"].iloc[-1])))
    now = docks.iloc[-1]
    window = (f"{int(now['capacity'])} docks, "
              f"{config.local(docks['ts'].iloc[0]):%d %b %H:%M}"
              f" to {config.local(docks['ts'].iloc[-1]):%H:%M}, {len(docks)} polls")
    with st.container(border=True):
        st.markdown(ui.station_day_header_html(
            station["station_name"], station["tip_status"], station["tip_color"],
            window,
            [("Mechanical", now["mechanical"]), ("Electric", now["ebike"]),
             ("Free docks", now["free"]),
             (ui.UNACCOUNTED_LABEL.capitalize(), now["unaccounted"]),
             ("Rentals seen", moves["rentals"].sum()),
             ("Returns seen", moves["returns"].sum()),
             ("Held a bike all day, at most", history.sat_all_day(slots))]),
            unsafe_allow_html=True)
        flagged_since = (history.unaccounted_since(traced_slots)
                         if station["is_flagged"] else None)
        st.markdown(ui.flag_reasons_html(
            ui.flag_reasons(station, weight_gap, confidence, min_persist,
                            flagged_since, first_poll, as_of, longest),
            station["tip_color"]), unsafe_allow_html=True)
        ui.chart(ui.station_day_figure(slots, moves, flagged_since,
                                       silence=silence, first_poll=first_poll))
        uncounted = int(moves["uncounted"].sum())
        with st.popover("How to read this chart"):
            st.markdown(
                "- **Rows are slots, not numbered docks.** The feed gives counts "
                "per station, never which dock is which.\n"
                "- Counts are laid onto the rows so that as little as possible "
                "changes between polls; the bike that leaves is taken to be the "
                "latest arrival. A row holding a bike all day is the *most* that "
                "could have stayed untouched.\n"
                "- **Red** is a flagged dock, for as long as it has been "
                f"{ui.UNACCOUNTED_LABEL}.\n"
                "- **The bar beside a row** is how long that dock has held what it "
                f"holds, traced back up to {SILENCE_WINDOW_DAYS} days. For a bike, "
                "its colour is the chance a working one would have been rented in "
                "that time.\n"
                "- Rentals and returns are a floor: a rental and a return in the "
                f"same minute cancel out. {uncounted} intervals today were "
                "ambiguous (a van, a capacity change, not renting) and count "
                "nothing.")


@st.fragment(run_every=REFRESH_SECONDS)
def render():
    snaps, events, rates = ui.load_snapshot_data(CITY, ui.snapshot_mtime(CITY))
    if snaps.empty:
        st.info("No Paris snapshots on disk.")
        return
    times = sorted(snaps["ts"].unique())
    # The header sits above the time control but depends on the poll it picks,
    # so it is filled in afterwards.
    header = st.container()
    as_of = pd.Timestamp(time_control(times))
    cf = detect.certainty_frame(snaps, events, rates, weight_gap=weight_gap,
                                as_of=as_of)
    cf = cf.dropna(subset=["lat", "lon"]).copy()
    if cf.empty:
        header.info("Nothing to show at this poll.")
        return

    # What each station holds at this poll, for its dock strip.
    seen = snaps[snaps["ts"] <= as_of]
    latest = (seen.sort_values("ts").drop_duplicates("station_id", keep="last")
              .set_index("station_id")[["mechanical", "ebike", "docks_free"]])
    cf = cf.join(latest, on="station_id")

    out_of_service = cf["flags"].fillna("").str.contains("not_renting")
    flagged = ((~out_of_service)
               & (cf["likelihood"] >= confidence)
               & (cf["persistence"] >= min_persist))
    cf["is_flagged"] = flagged
    flagged_df = cf[flagged].sort_values(["broken_estimate", "likelihood"],
                                         ascending=False)
    flagged_docks = int(flagged_df["broken_estimate"].sum())

    with header:
        ui.page_header(
            "Broken bike detector",
            scope=f"Paris central area, {len(cf)} stations, "
                  f"poll of {config.local(as_of):%d %b %H:%M} (Paris time)",
            lede=(f"{len(flagged_df)} stations to visit, with "
                  f"{flagged_docks} unaccounted docks between them."
                  if len(flagged_df) else
                  "No station meets the flagging rule at this poll."))

    share = cf["likelihood"].clip(0.0, 1.0)
    cf["pct"] = (share * 100).round(0).astype(int)
    cf["idle_min"] = cf["idle_minutes"].round(0).astype(int)
    look = ui.theme()
    # Flagged: red, sized by unaccounted docks, with the count written on it.
    # Renting and not flagged: small grey. Out of service: a hollow ring.
    cf[["r", "g", "b", "a"]] = ui.rgba(look.muted, 150)
    cf[["lr", "lg", "lb", "la"]] = ui.rgba(look.surface, 255)
    cf["radius"] = 22
    cf.loc[flagged, ["r", "g", "b", "a"]] = ui.rgba(look.fault, 230)
    cf.loc[flagged, "radius"] = 40 + 14 * cf.loc[flagged, "broken_estimate"].clip(upper=12)
    cf.loc[out_of_service, ["r", "g", "b", "a"]] = ui.rgba(look.surface, 0)
    cf.loc[out_of_service, ["lr", "lg", "lb", "la"]] = ui.rgba(look.muted, 230)
    selected_id = selected_station()
    cf.loc[cf["station_id"] == selected_id, ["lr", "lg", "lb", "la"]] = ui.rgba(look.text, 255)

    cf = cf.join(rentals.rentals_on_day(events, as_of), on="station_id")
    cf[list(ui.LIVE_TOOLTIP_FIELDS)] = cf.apply(ui.live_tooltip_fields, axis=1)
    cf = cf.drop(columns=list(rentals.DAY_COLUMNS))

    labels = cf.loc[flagged, ["lon", "lat"]].assign(
        label=cf.loc[flagged, "broken_estimate"].astype(int).astype(str))
    deck = pdk.Deck(
        layers=[
            pdk.Layer(
                "ScatterplotLayer", id=LAYER_ID, data=cf,
                get_position="[lon, lat]", get_fill_color="[r, g, b, a]",
                get_radius="radius", stroked=True,
                get_line_color="[lr, lg, lb, la]", line_width_min_pixels=1.5,
                pickable=True, radius_min_pixels=3, radius_max_pixels=30),
            pdk.Layer(
                "TextLayer", id="unaccounted", data=labels,
                get_position="[lon, lat]", get_text="label",
                get_color=ui.rgba(look.surface, 255), get_size=13,
                size_units="'pixels'", font_weight=700,
                get_text_anchor="'middle'", get_alignment_baseline="'center'",
                pickable=False),
        ],
        initial_view_state=pdk.ViewState(
            latitude=float(cf["lat"].mean()), longitude=float(cf["lon"].mean()),
            zoom=12.9, pitch=0),
        tooltip={"html": ui.live_tooltip_template(),
                 "style": ui.live_tooltip_style()},
        map_style=None)

    map_col, round_col = st.columns([3, 2], gap="large")
    with map_col:
        st.pydeck_chart(deck, width="stretch", height=600, key=MAP_KEY,
                        on_select="rerun", selection_mode="single-object")
        st.caption(f"Red: flagged, sized by unaccounted docks (the number on it). "
                   f"Grey: renting, not flagged. Ring: out of service "
                   f"({int(out_of_service.sum())}). Click a station for its day.")
    with round_col:
        if flagged_df.empty:
            st.subheader("Closest to the threshold")
            st.caption("Nothing is flagged. These renting stations have the most "
                       "unaccounted docks.")
            shown = (cf[~out_of_service]
                     .sort_values(["broken_estimate", "likelihood"], ascending=False)
                     .head(ROUND_LENGTH))
        else:
            st.subheader("Round")
            st.caption("Flagged stations, most unaccounted docks first.")
            shown = flagged_df.head(ROUND_LENGTH)
        st.markdown(ui.round_list_html(shown), unsafe_allow_html=True)
        st.markdown(ui.DOCK_KEY_HTML, unsafe_allow_html=True)
        if len(flagged_df) > ROUND_LENGTH:
            st.caption(f"{len(flagged_df) - ROUND_LENGTH} more in the full ranking below.")

    chosen = cf[cf["station_id"] == selected_id]
    if not chosen.empty:
        render_station(chosen.iloc[0], snaps, events, as_of)

    with st.expander("Full ranking"):
        ranked = detect.rank_stations(snaps[snaps["ts"] <= as_of],
                                      events[events["t_end"] <= as_of], rates,
                                      weight_gap=weight_gap)
        closed = ranked["flags"].fillna("").str.contains("not_renting")
        table = ranked[~closed][["station_name", "bikes", "capacity", "gap",
                                 "idle_minutes", "staleness", "score", "flags"]]
        st.dataframe(
            table.rename(columns={
                "station_name": "Station", "bikes": "Bikes", "capacity": "Docks",
                "gap": "Unaccounted", "idle_minutes": "Minutes since a rental",
                "staleness": "Staleness", "score": "Score", "flags": "Notes"}),
            width="stretch", hide_index=True, height=420,
            column_config={
                "Minutes since a rental": st.column_config.NumberColumn(format="%.0f"),
                "Staleness": st.column_config.NumberColumn(format="%.2f"),
                "Score": st.column_config.NumberColumn(format="%.1f")})
        st.download_button("Download the ranking (CSV)",
                           ranked[~closed].to_csv(index=False).encode(),
                           file_name=f"ranking-{as_of:%Y%m%d-%H%M}.csv",
                           mime="text/csv")
        if closed.any():
            st.markdown(f"**Out of service ({int(closed.sum())})**")
            st.caption("Not renting, so not on the round. A gap here is the "
                       "operator's to explain.")
            st.dataframe(ranked[closed][["station_name", "capacity", "gap"]].rename(
                columns={"station_name": "Station", "capacity": "Docks",
                         "gap": "Unaccounted"}), width="stretch", hide_index=True)


render()

with st.expander("Method"):
    st.markdown(
        "**Dock gap.** Capacity minus bikes available minus free docks: docks "
        "the feed does not account for. It cannot tell a broken bike locked in a "
        "dock from a broken dock.\n\n"
        "**Staleness.** The chance that at least one rental was due during the "
        "station's current quiet spell, $s = 1 - e^{-\\mu t}$, with $\\mu$ the "
        "station's rentals per hour (shrunk toward the network mean) and $t$ the "
        "time since its last rental. After Kaspi, Raviv and Tzur (2016), "
        "*Detection of unusable bicycles in bike-sharing systems*, Omega 65:10–16, "
        "[doi:10.1016/j.omega.2015.12.001](https://doi.org/10.1016/j.omega.2015.12.001).\n\n"
        "**Suspicion.** $L = w \\cdot \\min(\\text{gap}/6, 1) + (1-w) \\cdot s$. "
        "A station is flagged when it is renting, $L$ reaches the threshold and the "
        "gap has held for the set number of polls.\n\n"
        "**Round order.** By unaccounted docks. Out-of-service stations are "
        "listed separately.\n\n"
        "$L$ is a relative index, not a probability. Paris publishes no "
        "disabled-bike counts, so the method is tested on Lyon: see "
        "Detector validation.")
