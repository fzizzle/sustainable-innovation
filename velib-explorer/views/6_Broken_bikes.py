"""The morning round: which stations a mechanic should visit, and whether we
can prove the ranking is better than guessing."""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import detect, fieldwork, rentals, ui, validate  # noqa: E402

st.set_page_config(page_title="Broken bikes", page_icon="🔧", layout="wide")
ui.apply_theme()
ui.masthead("The morning round", kicker="Broken-bike detector",
            standfirst="Which stations a mechanic should visit — and whether the ranking actually beats guessing.")

ui.collection_panel()

cities = ui.snapshot_cities()
if not cities:
    st.error("No snapshots collected yet. Press **Start collecting** in the "
             "sidebar, or run `python3 -m velib.poller start`.")
    st.stop()

city = st.sidebar.selectbox("City", cities, index=cities.index("paris")
                            if "paris" in cities else 0)
weight_gap = st.sidebar.slider(
    "Weight on the dock gap (vs Kaspi staleness)", 0.0, 1.0, 1.0, 0.05)
min_bikes = st.sidebar.number_input("Minimum bikes at the station", 0, 20, 1)
top_k = st.sidebar.number_input("Stations on the round", 5, 100, 20, 5)

snapshots, events, rates = ui.load_snapshot_data(city, ui.snapshot_mtime(city))
if snapshots.empty:
    st.warning("No data for this city yet.")
    st.stop()

hours = (snapshots["ts"].max() - snapshots["ts"].min()).total_seconds() / 3600
cols = st.columns(4)
cols[0].metric("Stations", f"{snapshots['station_id'].nunique():,}")
cols[1].metric("Polls", f"{snapshots['ts'].nunique():,}")
cols[2].metric("Hours observed", f"{hours:.1f}")
clean = (events["kind"] == rentals.KIND_CLEAN).mean() * 100 if len(events) else 0
cols[3].metric("Usable intervals", f"{clean:.0f}%")

if clean < 20:
    st.warning(
        f"Only {clean:.0f}% of intervals are usable — the rest are rebalancing "
        "vans, capacity changes or stations that stopped renting. The staleness "
        "signal rests on the usable ones, so treat it cautiously and lean on the "
        "dock gap until more data accumulates."
    )

ranked = detect.rank_stations(snapshots, events, rates,
                              weight_gap=weight_gap, min_bikes=min_bikes)

# Out-of-service stations are not round stops; rank_stations already puts them
# last, and they are listed on their own below the round.
out_of_service = ranked["flags"].fillna("").str.contains("not_renting")
on_round = ranked[~out_of_service]

st.subheader(f"Top {top_k} stations to visit")
st.caption("Score counts suspect units: the docks unaccounted for, weighted by "
           "the slider, plus the bikes at a station that has gone suspiciously "
           "quiet (staleness × bikes at risk). By default all the weight is on the "
           "dock gap, so the round is ordered by how many docks are unaccounted "
           "for: on the Lyon backtest that beat the blend at every cut-off, and "
           "staleness scored below chance.")

table = on_round.head(top_k)[
    ["station_name", "bikes", "capacity", "gap", "idle_minutes", "staleness",
     "gap_score", "score", "flags"]].rename(columns={
        "station_name": "Station", "bikes": "Bikes", "capacity": "Capacity",
        "gap": "Dock gap", "idle_minutes": "Idle (min)",
        "staleness": "Staleness", "gap_score": "Gap score", "score": "Score",
        "flags": "Flags"})
st.dataframe(
    table.round(3), width="stretch", hide_index=True, height=440,
    column_config={
        "Idle (min)": st.column_config.NumberColumn("Idle (min)", format="%.0f"),
        "Staleness": ui.bar_column("Staleness", 1, "%.2f",
                                   color=ui.theme().caution),
        "Gap score": ui.bar_column("Gap score", 1, "%.2f",
                                   color=ui.theme().caution),
        "Score": ui.bar_column("Score", table["Score"].max(), "%.2f"),
    })

st.download_button("Download the round as CSV",
                   on_round.head(top_k).to_csv(index=False).encode(),
                   file_name=f"morning-round-{city}.csv", mime="text/csv")

if out_of_service.any():
    closed = ranked[out_of_service]
    with st.expander(f"Not renting ({len(closed)}): left off the round"):
        st.caption("These stations are out of service, so a gap there is the "
                   "operator's to explain, not a stop on the round. On Lyon they "
                   "rarely hold a disabled bike.")
        st.dataframe(
            closed[["station_name", "bikes", "capacity", "gap", "flags"]].rename(
                columns={"station_name": "Station", "bikes": "Bikes",
                         "capacity": "Capacity", "gap": "Dock gap",
                         "flags": "Flags"}),
            width="stretch", hide_index=True)

st.divider()
st.subheader("Field-walk pack")
st.caption(
    "Paris publishes no disabled counts, so the only ground truth is walking to "
    "a station and trying to rent the bikes. This builds a blind test: the top "
    "ranked stations mixed with random controls, shuffled, with no scores on the "
    "sheet. Keep the key closed until the results are entered."
)
pack = st.columns(3)
n_top = pack[0].number_input("Ranked stations", 3, 30, 10, key="walk_top")
n_control = pack[1].number_input("Random controls", 3, 30, 10, key="walk_control")
seed = pack[2].number_input("Seed", 0, 9999, 1, key="walk_seed")

sheet, key = fieldwork.build_walk(ranked, n_top=int(n_top),
                                  n_control=int(n_control), seed=int(seed))
if sheet.empty:
    st.info("No ranked stations yet.")
else:
    left, right = st.columns(2)
    left.download_button("Field sheet (take this)",
                         sheet.to_csv(index=False).encode(),
                         file_name=f"walk-sheet-{city}.csv", mime="text/csv")
    right.download_button("Key (do not open until after the walk)",
                          key.to_csv(index=False).encode(),
                          file_name=f"walk-key-{city}.csv", mime="text/csv")
    st.dataframe(sheet, width="stretch", hide_index=True, height=300)

    with st.expander("Enter results and score the walk"):
        uploaded = st.file_uploader("Completed field sheet (CSV)", type="csv")
        if uploaded is not None:
            outcome = fieldwork.score_walk(pd.read_csv(uploaded), key)
            cells = st.columns(3)
            cells[0].metric("Ranked, with a fault",
                            f"{outcome['top_hit_rate']:.0%}",
                            f"n={outcome['n_top']}",
                            delta_color="off", delta_arrow="off")
            cells[1].metric("Controls, with a fault",
                            f"{outcome['control_hit_rate']:.0%}",
                            f"n={outcome['n_control']}",
                            delta_color="off", delta_arrow="off")
            diff = outcome["difference"]
            cells[2].metric("Difference", f"{diff:+.0%}" if pd.notna(diff) else "n/a")
            if pd.isna(diff):
                st.warning("Not enough stations in one of the two groups were "
                           "visited to compare them.")
            elif diff <= 0:
                st.error("The ranking did no better than picking at random. "
                         "Report that.")

mappable = on_round.head(top_k).dropna(subset=["lat", "lon"]).copy()
if not mappable.empty:
    ceiling = max(float(mappable["score"].max()), 1e-6)
    share = (mappable["score"] / ceiling).clip(0, 1)
    mappable[["r", "g", "b"]] = ui.heat_columns(share)
    mappable["radius"] = 60 + 240 * share
    st.pydeck_chart(pdk.Deck(
        layers=[pdk.Layer("ScatterplotLayer", data=mappable,
                          get_position="[lon, lat]",
                          get_fill_color="[r, g, b, 200]", get_radius="radius",
                          pickable=True, radius_min_pixels=4,
                          stroked=True,
                          get_line_color=ui.rgba(ui.theme().ground, 220),
                          line_width_min_pixels=1)],
        initial_view_state=pdk.ViewState(
            latitude=float(mappable["lat"].mean()),
            longitude=float(mappable["lon"].mean()), zoom=12.4),
        tooltip={"text": "{station_name}\nscore {score}\ngap {gap}"},
        map_style=None))
    ui.heat_legend("lowest on the round", "highest", "score")

st.divider()
st.subheader("Does it beat guessing?")

if city != "lyon":
    st.info("Vélib' publishes no disabled-bike counts, so the ranking cannot be "
            "scored on Paris. Switch to Lyon, whose feed publishes "
            "`num_vehicles_disabled`, to see whether the method works at all — "
            "Lyon is the only place this method can be tested.")
else:
    table = validate.evaluate(snapshots, events, rates, k=int(top_k),
                              weight_gap=weight_gap, min_bikes=min_bikes)
    random_row = table.loc[table["method"] == "random", "precision_at_k"]
    base = (float(random_row.iloc[0]) * 100
            if len(random_row) and pd.notna(random_row.iloc[0]) else float("nan"))
    if pd.notna(base):
        st.caption(
            f"{base:.0f}% of the stations the detector can actually rank "
            f"(those with at least {min_bikes} bike, {top_k} picked at random "
            "from that same rankable pool) currently have a disabled vehicle, "
            f"so random already scores about {base/100:.2f} there. The "
            "detector has to beat that, not zero."
        )
    else:
        st.caption("Not enough rankable, labelled Lyon stations to compute a "
                   "random baseline.")
    st.dataframe(table.round(3), width="stretch", hide_index=True)

    fig = px.bar(table, x="method", y="precision_at_k", text_auto=".2f",
                 color="method", labels={"precision_at_k": f"precision@{top_k}",
                                         "method": ""})
    if pd.notna(base):
        fig.add_hline(y=base / 100, line_dash="dash",
                      annotation_text="random baseline (rankable pool)")
    fig.update_layout(height=380, showlegend=False)
    ui.chart(fig)

    combined = table.loc[table["method"] == "combined", "lift_over_random"]
    lift = (float(combined.iloc[0])
            if len(combined) and pd.notna(combined.iloc[0]) else None)
    if lift is None:
        st.warning("Not enough data to score the ranking yet — the rankable "
                   "population is too small, or has no known disabled-vehicle "
                   "labels.")
    elif lift < 1.2:
        st.error(f"Lift {lift:.2f}. The detector is not beating chance. "
                 "The honest finding is that the public feed is too coarse.")
    elif lift < 1.5:
        st.warning(f"Lift {lift:.2f}. Promising, but collect more data "
                   "before claiming anything.")
    else:
        st.success(f"Lift {lift:.2f} over random.")

st.divider()
st.caption(
    "Method: dock gap = capacity − bikes − free docks. Staleness = "
    "1 − exp(−μ·t), μ estimated per station and hour from observed rentals, "
    "shrunk toward the network mean (Kaspi, Raviv & Tzur 2016, *Omega* 65:10–16). "
    "Disabled counts are read only for scoring, never by the detector."
)
