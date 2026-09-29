"""The morning round: which stations a mechanic should visit, and whether we
can prove the ranking is better than guessing."""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import detect, rentals, ui, validate  # noqa: E402

st.set_page_config(page_title="Broken bikes", page_icon="🔧", layout="wide")
st.title("Broken bikes — the morning round")

cities = ui.snapshot_cities()
if not cities:
    st.error("No snapshots collected yet. Start the poller:\n\n"
             "`cd velib-explorer && ./run_poller.sh &`")
    st.stop()

city = st.sidebar.selectbox("City", cities, index=cities.index("paris")
                            if "paris" in cities else 0)
weight_gap = st.sidebar.slider(
    "Weight on the dock gap (vs Kaspi staleness)", 0.0, 1.0, 0.5, 0.05)
min_bikes = st.sidebar.number_input("Minimum bikes at the station", 0, 20, 1)
top_k = st.sidebar.number_input("Stations on the round", 5, 100, 20, 5)

snapshots, events, rates = ui.load_snapshot_data(city)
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

st.subheader(f"Top {top_k} stations to visit")
st.caption("Score blends the dock gap with the probability that a would-be renter "
           "arrived during the station's no-rental spell, times the bikes at risk.")

table = ranked.head(top_k)[
    ["station_name", "bikes", "capacity", "gap", "idle_minutes", "staleness",
     "gap_score", "score", "flags"]].rename(columns={
        "station_name": "Station", "bikes": "Bikes", "capacity": "Capacity",
        "gap": "Dock gap", "idle_minutes": "Idle (min)",
        "staleness": "Staleness", "gap_score": "Gap score", "score": "Score",
        "flags": "Flags"})
st.dataframe(table.round(3), width="stretch", hide_index=True, height=440)

st.download_button("Download the round as CSV",
                   ranked.head(top_k).to_csv(index=False).encode(),
                   file_name=f"morning-round-{city}.csv", mime="text/csv")

mappable = ranked.head(top_k).dropna(subset=["lat", "lon"]).copy()
if not mappable.empty:
    ceiling = max(float(mappable["score"].max()), 1e-6)
    share = (mappable["score"] / ceiling).clip(0, 1)
    mappable["r"] = (255 * share).astype(int)
    mappable["g"] = (180 * (1 - share)).astype(int)
    mappable["b"] = 60
    mappable["radius"] = 60 + 240 * share
    st.pydeck_chart(pdk.Deck(
        layers=[pdk.Layer("ScatterplotLayer", data=mappable,
                          get_position="[lon, lat]",
                          get_fill_color="[r, g, b, 190]", get_radius="radius",
                          pickable=True, radius_min_pixels=4)],
        initial_view_state=pdk.ViewState(
            latitude=float(mappable["lat"].mean()),
            longitude=float(mappable["lon"].mean()), zoom=11),
        tooltip={"text": "{station_name}\nscore {score}\ngap {gap}"},
        map_style=None))

st.divider()
st.subheader("Does it beat guessing?")

if city != "lyon":
    st.info("Vélib' publishes no disabled-bike counts, so the ranking cannot be "
            "scored on Paris. Switch to Lyon, whose feed publishes "
            "`num_vehicles_disabled`, to see whether the method works at all — "
            "Lyon is the only place this method can be tested.")
else:
    labels = validate.label_stations(snapshots)
    base = labels["has_disabled"].mean() * 100
    st.caption(
        f"{base:.0f}% of Lyon stations currently have at least one disabled "
        f"vehicle, so a random pick of {top_k} already scores about "
        f"{base/100:.2f}. The detector has to beat that, not zero."
    )
    table = validate.evaluate(snapshots, events, rates, k=int(top_k),
                              weight_gap=weight_gap, min_bikes=min_bikes)
    st.dataframe(table.round(3), width="stretch", hide_index=True)

    fig = px.bar(table, x="method", y="precision_at_k", text_auto=".2f",
                 color="method", labels={"precision_at_k": f"precision@{top_k}",
                                         "method": ""})
    fig.add_hline(y=base / 100, line_dash="dash",
                  annotation_text="random baseline")
    fig.update_layout(height=380, showlegend=False)
    st.plotly_chart(fig, width="stretch")

    combined = table.loc[table["method"] == "combined", "lift_over_random"]
    if len(combined) and pd.notna(combined.iloc[0]):
        lift = float(combined.iloc[0])
        if lift < 1.2:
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
