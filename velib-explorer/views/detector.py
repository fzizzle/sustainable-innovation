"""Broken bike detector: which stations to send a mechanic to, and why.

A station is flagged when it is renting and has at least so many unaccounted
docks for so many minutes (analysts can flag by the suspicion score instead).
The round lists flagged stations by how many docks are unaccounted for, or as a
walk, each drawn as its row of docks. Clicking a station, on the map or in the
round, opens it in place of the round, with its docks over the day below.
"""

import sys
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import config, detect, geo, history, rentals, ui  # noqa: E402

REFRESH_SECONDS = 60   # the Vélib' feed refreshes about once a minute
CITY = "paris"
MAP_KEY = "detector_map"
LAYER_ID = "stations"
ROUND_LENGTH = 12
SELECTED = "det_station"         # the open station, from the map or the round
# Older than this, the latest poll is not "live" enough to "follow".
FOLLOW_WITHIN_SECONDS = 600
ORDERS = ("Most unaccounted first", "Walking route")
# How far back a dock's silence is traced. The chart shows the selected day.
SILENCE_WINDOW_DAYS = 3

st.set_page_config(page_title="Broken bike detector", page_icon=ui.PAGE_ICON, layout="wide")
ui.apply_theme()

if CITY not in ui.snapshot_cities():
    ui.page_header("Broken bike detector")
    st.error("No Paris snapshots on disk. Run `python3 -m velib.poller start` "
             "from `velib-explorer/` to collect some.")
    st.stop()

with st.sidebar:
    st.subheader("Flagging rule")
    min_docks = st.number_input(
        "Flag a station with at least … unaccounted docks", 1, 30,
        detect.DEFAULT_MIN_DOCKS, 1,
        key="det_docks", bind="query-params",
        help="Docks counted in the station's capacity but reported neither as "
             "holding a rentable bike nor as free.")
    min_persist = st.number_input(
        "… held for at least (minutes)", 1, 60, detect.DEFAULT_MIN_PERSIST, 1,
        key="det_persist", bind="query-params",
        help="The feed is polled about once a minute. A gap must last this many "
             "polls in a row, so a rebalancing van or a one-poll error does not "
             "count.")
    with st.expander("Advanced (analysts)"):
        by_score = st.toggle(
            "Flag by the suspicion score instead", value=False, key="det_by_score",
            bind="query-params",
            help="Replaces the dock count with a 0–1 score that can blend in "
                 "staleness: how long a busy station has gone without a rental.")
        confidence = st.slider(
            "Suspicion flag line", 0.0, 1.0, 0.75, 0.05, format="%.2f",
            key="det_threshold", bind="query-params", disabled=not by_score,
            help="A station is flagged when its suspicion reaches this. With the "
                 "weight on the dock gap alone, suspicion is the number of "
                 "unaccounted docks divided by 6, capped at 1.")
        weight_gap = st.slider(
            "Weight on the dock gap", 0.0, 1.0, 1.0, 0.05, key="det_weight",
            bind="query-params", disabled=not by_score,
            help="1 uses the dock gap alone, the best performer on the Lyon "
                 "backtest. The two terms are on different scales, so a blend "
                 "is hard to read.")
        if not by_score:
            weight_gap, confidence = 1.0, None
    rule_text = (f"Flagged with suspicion of at least {confidence:.0%} for "
                 f"{int(min_persist)} min" if by_score else
                 f"Flagged with at least {int(min_docks)} unaccounted docks for "
                 f"{int(min_persist)} min")
    st.caption(rule_text + ", while renting.")


def select(station_id):
    st.session_state[SELECTED] = station_id


def on_map_select():
    """A click on the map opens that station; a click on empty map closes it."""
    state = st.session_state.get(MAP_KEY)
    objects = state["selection"]["objects"].get(LAYER_ID, []) if state else []
    select(objects[0]["station_id"] if objects else None)


def time_control(times):
    """Follow the latest poll, or replay any collected one. The slider shows
    only when replaying."""
    stamps = {config.local(t).strftime("%d %b %H:%M:%S"): t for t in times}
    age = ui.data_age_seconds(times[-1])
    following_live = age is not None and age <= FOLLOW_WITHIN_SECONDS
    follow_col, time_col = st.columns([3, 7], vertical_alignment="center")
    follow = follow_col.toggle(
        "Follow latest" if following_live else "Latest collected poll",
        value=True, key="det_follow", bind="query-params",
        help="On: show the newest poll collected. Off: pick any poll collected "
             "so far.")
    if follow or len(times) == 1:
        time_col.caption(f"Showing the poll of {config.local(times[-1]):%d %b %H:%M} "
                         "(Paris time).")
        return times[-1]
    picked = time_col.select_slider("Poll shown", options=list(stamps),
                                    value=list(stamps)[-1], key="det_time",
                                    bind="query-params")
    return stamps[picked]


def station_day(station, snaps, events, as_of):
    """Everything the panel draws for one station, or None with no polls."""
    as_of = pd.Timestamp(as_of)
    today = config.day_start(as_of)
    traced = history.dock_history(
        snaps, station["station_id"], as_of,
        start=today - pd.Timedelta(days=SILENCE_WINDOW_DAYS - 1))
    docks = traced[traced["ts"] >= today]
    if docks.empty:
        return None
    traced_slots = history.slot_history(traced)
    silence = history.slot_silence(traced_slots, events, station["station_id"])
    seated = silence[silence["p_taken"].notna()].sort_values("minutes")
    seen_ts = snaps.loc[
        (snaps["station_id"] == station["station_id"]) & (snaps["ts"] <= as_of), "ts"
    ]
    return {
        "docks": docks,
        "moves": history.activity(events, station["station_id"], as_of),
        "slots": traced_slots.loc[:, traced_slots.columns >= today],
        "first_poll": traced_slots.columns[0],
        "held_first_poll": seen_ts.min(),
        "silence": silence,
        "longest": (None if seated.empty else
                    (int(seated["minutes"].iloc[-1]), bool(seated["open_ended"].iloc[-1]))),
        "flagged_since": (history.unaccounted_since(traced_slots)
                          if station["is_flagged"] else None),
    }


def render_station_summary(station, day, as_of):
    """The open station, in the round's column: what it holds now and why it
    is, or is not, flagged."""
    st.button("← Back to the round", key="det_back", on_click=select, args=(None,))
    if day is None:
        st.info(f"No polls for {station['station_name']} on this day.")
        return
    docks, moves = day["docks"], day["moves"]
    now = docks.iloc[-1]
    window = (f"{int(now['capacity'])} docks · today "
              f"{config.local(docks['ts'].iloc[0]):%H:%M}"
              f" to {config.local(docks['ts'].iloc[-1]):%H:%M}")
    st.markdown(ui.station_day_header_html(
        station["station_name"], station["tip_status"], station["tip_color"],
        window,
        [("Mechanical", now["mechanical"]), ("Electric", now["ebike"]),
         ("Free docks", now["free"]),
         (ui.UNACCOUNTED_LABEL.capitalize(), now["unaccounted"]),
         ("Rentals seen", moves["rentals"].sum()),
         ("Returns seen", moves["returns"].sum())]),
        unsafe_allow_html=True)
    st.markdown(ui.flag_reasons_html(
        ui.flag_reasons(station, weight_gap, confidence, min_persist,
                        day["flagged_since"], day["first_poll"], as_of,
                        day["longest"], min_docks=None if by_score else min_docks,
                        held_first_poll=day["held_first_poll"]),
        station["tip_color"]), unsafe_allow_html=True)
    st.caption("Its docks over the day are below the map.")


def render_station_chart(station, day):
    """The open station's day, dock by dock, at full width under the map."""
    if day is None:
        return
    moves = day["moves"]
    with st.container(border=True, key="det_day"):
        st.markdown(f"**{station['station_name']}: its docks over the day**")
        ui.chart(ui.station_day_figure(day["slots"], moves, day["flagged_since"],
                                       silence=day["silence"],
                                       first_poll=day["first_poll"]))
        uncounted = int(moves["uncounted"].sum())
        with st.popover("How to read this chart"):
            st.markdown(
                "- **Rows are slots, not numbered docks.** The feed gives counts "
                "per station, never which dock is which.\n"
                "- Counts are laid onto the rows so that as little as possible "
                "changes between polls; the bike that leaves is taken to be the "
                "latest arrival.\n"
                "- **Solid red** is a flagged dock, for as long as it has been "
                f"{ui.UNACCOUNTED_LABEL}. **Pale amber** is a dock unaccounted "
                "for while the station was not flagged.\n"
                "- **The bar beside a row** is how long that dock has held what it "
                f"holds, traced back up to {SILENCE_WINDOW_DAYS} days. For a bike, "
                "its colour is the chance a working one would have been rented in "
                "that time.\n"
                "- Rentals and returns are a floor: a rental and a return in the "
                f"same minute cancel out. {uncounted} intervals today were "
                "ambiguous (a van, a capacity change, not renting) and count "
                "nothing.")


def render_round(round_rows, flagged_df, selected_id, as_of, badge,
                 is_replay=False):
    """The round: a key to the strips, then one clickable row per station."""
    if flagged_df.empty:
        st.subheader("Closest to the flag rule")
        st.caption("Nothing is flagged. These renting stations have the most "
                   "unaccounted docks." if not by_score else
                   "Nothing is flagged. These renting stations have the highest "
                   "suspicion.")
    else:
        st.subheader("Round")
    st.markdown(ui.DOCK_KEY_HTML, unsafe_allow_html=True)
    order = ORDERS[0]
    if not flagged_df.empty and len(round_rows) > 2:
        order_labels = {
            ORDERS[0]: "Highest suspicion first" if by_score else ORDERS[0],
            ORDERS[1]: ORDERS[1],
        }
        order = st.segmented_control(
            "Order", ORDERS, default=ORDERS[0], format_func=order_labels.get,
            key="det_order", label_visibility="collapsed")
        order = order or ORDERS[0]
    walking = order == ORDERS[1]
    ordered = geo.walking_order(round_rows) if walking else round_rows
    page_rows = ordered.head(ROUND_LENGTH)
    with st.container(key="round_list", gap=None):
        for n, row in enumerate(page_rows.itertuples(), start=1):
            with st.container(key=f"round_row_{n}", gap=None):
                st.markdown(
                    '<ol class="vround">'
                    + ui.round_row_html(n, row, row.station_id == selected_id,
                                        row.leg_m if walking else None)
                    + "</ol>", unsafe_allow_html=True)
                st.button(f"Open {row.station_name}", key=f"round_open_{row.station_id}",
                          on_click=select, args=(row.station_id,))
    if len(flagged_df) > ROUND_LENGTH:
        st.caption(f"{len(flagged_df) - ROUND_LENGTH} more on the printed sheet "
                   "and in the full ranking below.")
    if not flagged_df.empty:
        local_as_of = config.local(as_of)
        when = f"{local_as_of:%d %b %H:%M}"
        sheet_title = (f"Round, replay of the poll of {when} (Paris time)"
                       if is_replay else f"Round, poll of {when} (Paris time)")
        st.download_button(
            "Round sheet, to print or send",
            ui.round_sheet_html(
                ordered, sheet_title,
                f"{rule_text}. {badge[1]}. "
                + ("In walking order, nearest station next." if walking else
                   "Highest suspicion first." if by_score else
                   "Most unaccounted docks first."),
                "The feed cannot say what is wrong with a flagged dock: a broken "
                "bike, a broken dock, or one not reporting.").encode(),
            file_name=f"round-{local_as_of:%Y%m%d-%H%M}.html", mime="text/html",
            icon=":material/print:",
            help="A page with one line per station and boxes to tick. Open it "
                 "and print, or send it on.")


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
    is_replay = as_of != pd.Timestamp(times[-1])
    badge = ui.freshness(as_of)
    local_as_of = config.local(as_of)
    cf = detect.certainty_frame(
        snaps, events, rates, weight_gap=weight_gap, as_of=as_of,
        persist_gap=1 if by_score else int(min_docks))
    cf = cf.dropna(subset=["lat", "lon"]).copy()
    if cf.empty:
        header.info("Nothing to show at this poll.")
        return

    # What each station holds at this poll, for its dock strip.
    seen = snaps[snaps["ts"] <= as_of]
    latest = (seen.sort_values("ts").drop_duplicates("station_id", keep="last")
              .set_index("station_id")[["mechanical", "ebike", "docks_free"]])
    cf = cf.join(latest, on="station_id")

    out_of_service = detect.is_out_of_service(cf)
    flag_args = ({"confidence": confidence} if by_score
                 else {"min_docks": min_docks})
    flagged_df = detect.dispatch_round(cf, min_persist, **flag_args)
    flagged = cf["station_id"].isin(set(flagged_df["station_id"]))
    cf["is_flagged"] = flagged
    flagged_df = flagged_df.assign(is_flagged=True)
    candidates = detect.round_candidates(cf, by_score)
    flagged_docks = int(flagged_df["broken_estimate"].sum())

    poll_phrase = (f"replaying the poll of {local_as_of:%d %b %H:%M}"
                   if is_replay else f"poll of {local_as_of:%d %b %H:%M}")
    with header:
        ui.page_header(
            "Broken bike detector",
            scope=f"Paris central area, {len(cf)} stations, "
                  f"{poll_phrase} (Paris time)",
            badge=badge,
            lede=(f"{len(flagged_df)} stations to visit, with "
                  f"{flagged_docks} unaccounted docks between them."
                  if len(flagged_df) else
                  "No station meets the flagging rule at this poll."))

    share = cf["likelihood"].clip(0.0, 1.0)
    # The score is shown only to analysts who flag by it.
    cf["pct"] = (share * 100).round(0).astype(int) if by_score else None
    cf["idle_min"] = cf["idle_minutes"].round(0).astype(int)
    look = ui.theme()
    # Flagged: red with a dark ring (a cue that is not colour), sized by
    # unaccounted docks, with the count written on it. Renting and not flagged:
    # small grey. Out of service or dark: a hollow ring. The open station: a
    # thick blue ring.
    cf[["r", "g", "b", "a"]] = ui.rgba(look.muted, 150)
    cf[["lr", "lg", "lb", "la"]] = ui.rgba(look.surface, 255)
    cf["lw"] = 1.5
    cf["radius"] = 22
    cf.loc[flagged, ["r", "g", "b", "a"]] = ui.rgba(look.fault, 230)
    cf.loc[flagged, ["lr", "lg", "lb", "la"]] = ui.rgba(look.text, 255)
    cf.loc[flagged, "lw"] = 2.5
    cf.loc[flagged, "radius"] = 40 + 14 * cf.loc[flagged, "broken_estimate"].clip(upper=12)
    cf.loc[out_of_service, ["r", "g", "b", "a"]] = ui.rgba(look.surface, 0)
    cf.loc[out_of_service, ["lr", "lg", "lb", "la"]] = ui.rgba(look.muted, 230)
    selected_id = st.session_state.get(SELECTED)
    if selected_id not in set(cf["station_id"]):
        selected_id = None
    is_selected = cf["station_id"] == selected_id
    cf.loc[is_selected, ["lr", "lg", "lb", "la"]] = ui.rgba(look.note, 255)
    cf.loc[is_selected, "lw"] = 4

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
                get_line_color="[lr, lg, lb, la]", get_line_width="lw",
                line_width_units="'pixels'",
                pickable=True, radius_min_pixels=3, radius_max_pixels=30),
            pdk.Layer(
                "TextLayer", id="unaccounted", data=labels,
                get_position="[lon, lat]", get_text="label",
                get_color=ui.rgba(look.surface, 255), get_size=13,
                size_units="'pixels'", font_weight=700,
                get_text_anchor="'middle'", get_alignment_baseline="'center'",
                pickable=False),
        ],
        # Centred on every station ever polled, rounded, so it is the same on
        # every rerun: a view that changed would make the map jump after a click.
        initial_view_state=pdk.ViewState(
            latitude=round(float(snaps["lat"].mean()), 3),
            longitude=round(float(snaps["lon"].mean()), 3), zoom=12.9, pitch=0),
        tooltip={"html": ui.live_tooltip_template(),
                 "style": ui.live_tooltip_style()},
        map_style=None)

    chosen = cf[cf["station_id"] == selected_id]
    station = None if chosen.empty else chosen.iloc[0]
    day = None if station is None else station_day(station, snaps, events, as_of)
    with st.container(key="det_layout"):
        map_col, round_col = st.columns([3, 2], gap="large")
    with map_col:
        st.pydeck_chart(deck, width="stretch", height=600, key=MAP_KEY,
                        on_select=on_map_select, selection_mode="single-object")
        st.caption(f"Red with a dark ring: flagged, sized by unaccounted docks (the "
                   f"number on it). Grey: renting, not flagged. Hollow ring: out of "
                   f"service or dark ({int(out_of_service.sum())}). Click a station, "
                   f"here or in the round, to open it.")
    with round_col:
        if station is not None:
            render_station_summary(station, day, as_of)
        else:
            round_rows = flagged_df if not flagged_df.empty else candidates
            render_round(round_rows, flagged_df, selected_id, as_of, badge,
                         is_replay=is_replay)

    if station is not None:
        render_station_chart(station, day)

    with st.expander("Full ranking"):
        table = candidates[[
            "station_name", "bikes", "capacity", "gap", "persistence",
            "is_flagged", "idle_minutes", "staleness", "score", "flags",
        ]]
        st.dataframe(
            table.rename(columns={
                "station_name": "Station", "bikes": "Bikes", "capacity": "Docks",
                "gap": "Unaccounted", "persistence": "Held (min)",
                "is_flagged": "Flagged",
                "idle_minutes": "Minutes since a rental",
                "staleness": "Staleness", "score": "Score", "flags": "Notes"}),
            width="stretch", hide_index=True, height=420,
            column_config={
                "Minutes since a rental": st.column_config.NumberColumn(format="%.0f"),
                "Staleness": st.column_config.NumberColumn(format="%.2f"),
                "Score": st.column_config.NumberColumn(format="%.1f")})
        st.download_button("Download the ranking (CSV)",
                           table.to_csv(index=False).encode(),
                           file_name=f"ranking-{local_as_of:%Y%m%d-%H%M}.csv",
                           mime="text/csv")
        if out_of_service.any():
            outages = cf[out_of_service]
            not_renting = outages["flags"].fillna("").str.contains(
                r"(?:^|,)not_renting(?:,|$)", regex=True)
            outage_table = outages[["station_name", "capacity", "gap"]].assign(
                Reason=not_renting.map({True: "not renting", False: "dark"})
            ).rename(columns={
                "station_name": "Station", "capacity": "Docks",
                "gap": "Unaccounted"})
            st.markdown(f"**Out of service or dark ({len(outages)})**")
            st.caption("Not renting, or reporting no bikes and no free docks, so "
                       "not on the round. A gap here is the operator's to explain.")
            st.dataframe(outage_table, width="stretch", hide_index=True)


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
        "**The flagging rule.** A station is flagged when it is renting and at "
        "least the set number of docks have been unaccounted for, for the set "
        "number of minutes (polls) in a row; a break in collection of more than "
        "5 minutes restarts the count. Stations reporting no bikes and no free "
        "docks (dark stations) are treated as station outages rather than broken "
        "bikes and are kept off the round.\n\n"
        "**Suspicion (analysts).** $L = w \\cdot \\min(\\text{gap}/6, 1) + (1-w) \\cdot s$. "
        "Under *Advanced*, a station can be flagged when $L$ reaches a flag line "
        "instead of by the dock count.\n\n"
        "**Round order.** By unaccounted docks, or as a walk: from the worst "
        "station, always on to the nearest one not yet visited. Out-of-service "
        "and dark stations are listed separately.\n\n"
        "$L$ is a relative index, not a probability. Paris publishes no "
        "disabled-bike counts, so the method is tested on Lyon: see "
        "Detector validation.")
