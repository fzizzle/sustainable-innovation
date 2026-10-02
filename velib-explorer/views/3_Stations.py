"""R4 — station ranking with a per-station drill-down."""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import pyarrow.parquet as pq
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import config, metrics, ui  # noqa: E402

st.set_page_config(page_title="Stations", page_icon="📍", layout="wide")
ui.apply_theme()
ui.masthead("Stations", kicker="Who fails",
            standfirst="Which stations fail, how often, and how reliably they report.")
ui.arrondissement_filter()

sources = ui.available_sources()
if not sources:
    st.error("No aggregates built yet. Run: python3 -m velib.build")
    st.stop()

source = st.sidebar.selectbox("Dataset", sources,
                              index=ui.default_source_index(sources),
                              format_func=lambda s: ui.SOURCE_LABELS[s])
min_obs = ui.min_obs_input(source, "stations_minobs")
mode = st.sidebar.radio("Rank by", ["bad_pct", "empty_pct", "full_pct"],
                        format_func={"bad_pct": "Empty or full",
                                     "empty_pct": "Empty only",
                                     "full_pct": "Full only"}.get)

stations = ui.load_agg("station", source)
if stations.empty:
    st.warning("No station aggregate for this source. Run: python3 -m velib.build")
    st.stop()

snapshots = ui.snapshot_count(source)
stations = stations.assign(
    coverage=ui.coverage_pct(stations["obs"], snapshots))
filtered = stations[stations["obs"] >= min_obs].sort_values(mode, ascending=False)

cols = st.columns(4)
cols[0].metric("Stations shown", f"{len(filtered):,}")
cols[1].metric("Bad >25% of time",
               f"{int((filtered['bad_pct'] > 25).sum()):,}")
cols[2].metric("Mean empty", f"{filtered['empty_pct'].mean():.2f}%")
cols[3].metric("Mean full", f"{filtered['full_pct'].mean():.2f}%")

search = st.text_input("Filter by name", "")
if search:
    filtered = filtered[filtered["station_name"].str.contains(search, case=False,
                                                              na=False)]

table = (filtered[["station_name", "empty_pct", "full_pct", "bad_pct",
                   "capacity", "coverage"]]
         .rename(columns={"station_name": "Station",
                          "empty_pct": "Empty %", "full_pct": "Full %",
                          "bad_pct": "Either %", "capacity": "Capacity",
                          "coverage": "Reported for %"})
         .round(2))
st.dataframe(
    table, width="stretch", hide_index=True, height=400,
    column_config={
        **ui.rate_columns(table, ("Empty %", "Full %", "Either %"), "%.1f%%"),
        "Reported for %": ui.bar_column("Reported for %", 100, "%.0f%%",
                                        color=ui.theme().ok),
    })

st.subheader("Top 20")
top = filtered.head(20)
if not top.empty:
    fig = px.bar(top, x=mode, y="station_name", orientation="h",
                 color=mode, color_continuous_scale=ui.heat_scale(),
                 labels={mode: "% of the time", "station_name": ""},
                 hover_data=["coverage", "empty_pct", "full_pct"])
    fig.update_layout(height=620, yaxis=dict(autorange="reversed"),
                      coloraxis_showscale=False)
    ui.chart(fig)

st.divider()
st.subheader("One station in detail")
st.caption("Reads the full rows for just this station, so it stays fast.")

if filtered.empty:
    st.info("No stations match those filters.")
    st.stop()

choice = st.selectbox("Station", filtered["station_name"].tolist())
if choice:
    key = filtered.loc[filtered["station_name"] == choice, "station_key"].iloc[0]
    path = config.source_parquet(source)
    if not path.is_file():
        st.warning("Unified parquet missing. Run: python3 -m velib.build")
    else:
        parquet = pq.ParquetFile(path)
        parts = []
        for i in range(parquet.num_row_groups):
            chunk = parquet.read_row_group(i).to_pandas()
            hit = chunk[chunk["station_key"] == key]
            if not hit.empty:
                parts.append(hit)
        if not parts:
            st.info("No rows found for that station.")
        else:
            detail = metrics.add_flags(pd.concat(parts, ignore_index=True))
            rates = metrics.overall_rates(detail)
            cells = st.columns(4)
            cells[0].metric("Reported for",
                            f"{ui.coverage_pct(rates['obs'], snapshots):.0f}% "
                            f"of the period")
            cells[1].metric("Empty", f"{rates['empty_pct']:.1f}%")
            cells[2].metric("Full", f"{rates['full_pct']:.1f}%")
            cells[3].metric("Capacity", f"{int(detail['capacity'].max())}")

            hourly = metrics.by_hour(detail).reset_index()
            fig = px.line(hourly, x="hour", y=["empty_pct", "full_pct"],
                          markers=True, color_discrete_map=ui.metric_colors(),
                          labels={"value": "% of the time",
                                  "hour": "Hour (UTC)", "variable": ""})
            fig.update_layout(height=340, title=f"{choice} — hour-of-day profile",
                              hovermode="x unified")
            ui.chart(fig)

            if detail["docks_free"].notna().any():
                gap = detail["dock_gap"].dropna()
                st.caption(
                    f"Dock gap (capacity − bikes − free docks): median "
                    f"{gap.median():.0f}, max {gap.max():.0f}. A positive gap is "
                    f"docks holding an unrentable bike, or broken docks."
                )

ui.show_caveats([source])
