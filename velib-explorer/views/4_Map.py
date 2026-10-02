"""R5 + R6 — where the failures are, and whether height explains them."""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import elevation as elev_mod  # noqa: E402
from velib import ui  # noqa: E402

st.set_page_config(page_title="Map", page_icon="🗺️", layout="wide")
ui.apply_theme()
ui.masthead("Map", kicker="Where failures cluster",
            standfirst="Where the failures are — and whether height explains them.")
ui.arrondissement_filter()

sources = ui.available_sources()
if not sources:
    st.error("No aggregates built yet. Run: python3 -m velib.build")
    st.stop()

source = st.sidebar.selectbox("Dataset", sources,
                              index=ui.default_source_index(sources),
                              format_func=lambda s: ui.SOURCE_LABELS[s],
                              key="map_source")
metric = st.sidebar.radio("Colour by", ["empty_pct", "full_pct", "bad_pct"],
                          format_func={"empty_pct": "Empty", "full_pct": "Full",
                                       "bad_pct": "Either"}.get, key="map_metric")
min_obs = ui.min_obs_input(source, "map_minobs")

stations = ui.load_agg("station", source)
stations = stations[(stations["obs"] >= min_obs)
                    & stations["lat"].notna() & stations["lon"].notna()].copy()
if stations.empty:
    st.warning("Nothing to map at that threshold.")
    st.stop()

# Colour scaled to the 95th percentile so one outlier cannot wash the map out.
ceiling = max(float(stations[metric].quantile(0.95)), 1e-6)
share = (stations[metric] / ceiling).clip(0, 1)
stations[["r", "g", "b"]] = ui.heat_columns(share)
stations["radius"] = stations["capacity"].fillna(20).astype(float) * 1.6 + 30
stations["label"] = stations["station_name"]
stations["value"] = stations[metric].round(2)

rate = {"empty_pct": "empty", "full_pct": "full", "bad_pct": "empty-or-full"}[metric]
st.caption(
    f"Colour is the {rate} rate, capped at the 95th percentile so one outlier "
    "cannot wash the map out. Circle size is station capacity."
)

st.pydeck_chart(pdk.Deck(
    layers=[pdk.Layer(
        "ScatterplotLayer", data=stations,
        get_position="[lon, lat]", get_fill_color="[r, g, b, 200]",
        get_radius="radius", pickable=True, radius_min_pixels=3,
        radius_max_pixels=40,
        # An outline in the page colour keeps overlapping stations readable
        # as separate dots.
        stroked=True, get_line_color=ui.rgba(ui.theme().ground, 220),
        line_width_min_pixels=1)],
    initial_view_state=pdk.ViewState(latitude=float(stations["lat"].mean()),
                                     longitude=float(stations["lon"].mean()),
                                     zoom=12.4, pitch=0),
    tooltip={"text": "{label}\n{value}%  ({obs} obs)"},
    map_style=None,
), height=560)
ui.heat_legend("0%", f"{ceiling:.1f}% or worse", f"{rate} rate")

st.divider()
st.subheader("Does height explain it?")
st.caption(
    "Vélib' pays bonus minutes for returning bikes to about 130 uphill "
    "'altitude' stations. If the uphill drain is real, elevation and the empty "
    "rate move together."
)

elevations = ui.load_elevation()
if elevations.empty:
    st.info("Elevations not fetched yet.")
    if st.button("Fetch station elevations (Open-Meteo, one time)"):
        with st.spinner("Fetching elevations, about 30 seconds..."):
            elev_mod.load_or_fetch(stations[["station_key", "lat", "lon"]])
        st.cache_data.clear()
        st.rerun()
else:
    joined = stations.merge(elevations[["station_key", "elevation_m"]],
                            on="station_key", how="inner")
    joined = joined[joined["elevation_m"].notna()]
    if joined.empty:
        st.info("No elevation rows match these stations yet.")
    else:
        r_empty = joined["elevation_m"].corr(joined["empty_pct"])
        r_full = joined["elevation_m"].corr(joined["full_pct"])

        cells = st.columns(3)
        cells[0].metric("Correlation: height vs empty", f"{r_empty:+.3f}")
        cells[1].metric("Correlation: height vs full", f"{r_full:+.3f}")
        cells[2].metric("Elevation range",
                        f"{joined['elevation_m'].min():.0f}–"
                        f"{joined['elevation_m'].max():.0f} m")

        fig = px.scatter(
            joined, x="elevation_m", y=metric, hover_name="station_name",
            size="capacity", trendline="ols", color=metric,
            color_continuous_scale=ui.heat_scale(),
            labels={"elevation_m": "Elevation (m)",
                    metric: "% of the time"})
        fig.update_layout(height=440, coloraxis_showscale=False)
        ui.chart(fig)

        st.markdown("**By elevation quartile**")
        quartiles = joined.assign(
            band=pd.qcut(joined["elevation_m"], 4, duplicates="drop"))
        summary = (quartiles.groupby("band", observed=True)
                   .agg(stations=("station_key", "size"),
                        mean_elevation=("elevation_m", "mean"),
                        empty_pct=("empty_pct", "mean"),
                        full_pct=("full_pct", "mean"))
                   .round(2).reset_index())
        summary["band"] = summary["band"].astype(str)
        summary = summary.rename(columns={
            "band": "Elevation band (m)", "stations": "Stations",
            "mean_elevation": "Mean elevation (m)",
            "empty_pct": "Empty %", "full_pct": "Full %"})
        st.dataframe(summary, width="stretch", hide_index=True, column_config=ui.rate_columns(summary))

        st.markdown("**3D — bar height is real ground elevation, colour is failure rate**")
        joined["elev_scaled"] = joined["elevation_m"] * 12
        st.pydeck_chart(pdk.Deck(
            layers=[pdk.Layer(
                "ColumnLayer", data=joined, get_position="[lon, lat]",
                get_elevation="elev_scaled", elevation_scale=1, radius=60,
                get_fill_color="[r, g, b, 200]", pickable=True, extruded=True)],
            initial_view_state=pdk.ViewState(latitude=float(joined["lat"].mean()),
                                             longitude=float(joined["lon"].mean()),
                                             zoom=12, pitch=50, bearing=15),
            tooltip={"text": "{label}\n{value}%  {elevation_m} m"},
            map_style=None,
        ))

ui.show_caveats([source])
