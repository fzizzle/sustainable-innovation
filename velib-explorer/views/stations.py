"""Problem stations: which stations are chronically empty or full, where they
are, and one station in detail."""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import pyarrow.parquet as pq
import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import config, metrics, ui  # noqa: E402

PROBLEM_SHARE = 25      # % of the time empty or full that makes a problem station
DETAIL_COLUMNS = ["ts", "station_key", "capacity", "bikes", "docks_free",
                  "operative"]

st.set_page_config(page_title="Problem stations", layout="wide")
ui.apply_theme()


def date_span(timeline):
    """The dataset's first and last day in plain words."""
    if timeline.empty:
        return None
    start, end = pd.to_datetime(timeline["ts"].min()), pd.to_datetime(timeline["ts"].max())
    if start.date() == end.date():
        return f"{end.day} {end:%b %Y}"
    first = f"{start.day} {start:%b}" if start.year == end.year else f"{start.day} {start:%b %Y}"
    return f"{first} to {end.day} {end:%b %Y}"


@st.cache_data(show_spinner=False)
def station_rows(source, key):
    """Every row for one station, read with a filter so the whole file is
    never loaded."""
    path = config.source_parquet(source)
    if not path.is_file():
        return None
    table = pq.read_table(path, columns=DETAIL_COLUMNS,
                          filters=[("station_key", "==", key)])
    return table.to_pandas()


sources = ui.available_sources()
if not sources:
    ui.page_header("Problem stations")
    st.error("No aggregates built yet. Run: python3 -m velib.build")
    st.stop()

source = st.sidebar.selectbox("Dataset", sources,
                              index=ui.default_source_index(sources),
                              format_func=lambda s: ui.SOURCE_LABELS[s],
                              key="problem_source")
min_obs = ui.min_obs_input(source, "problem_minobs")
ui.arrondissement_filter()

stations = ui.load_agg("station", source)
snapshots = ui.snapshot_count(source)
span = date_span(ui.load_agg("timeline", source))
label = ui.SOURCE_LABELS[source]

if stations.empty:
    ui.page_header("Problem stations", scope=", ".join(filter(None, [label, span])))
    st.warning("No station aggregate for this dataset. Run: python3 -m velib.build")
    st.stop()

shown = (stations[stations["obs"] >= min_obs]
         .assign(coverage=lambda f: ui.coverage_pct(f["obs"], snapshots))
         .sort_values("bad_pct", ascending=False)
         .reset_index(drop=True))
problems = int((shown["bad_pct"] > PROBLEM_SHARE).sum())

ui.page_header(
    "Problem stations",
    scope=", ".join(filter(None, [label, span, f"{len(shown):,} stations"])),
    lede=(f"{problems:,} of {len(shown):,} stations were empty or full more than "
          f"{PROBLEM_SHARE}% of the time." if len(shown) else None))

if shown.empty:
    st.info("No stations report often enough at this threshold. Lower the share "
            "of the period in the sidebar.")
    ui.show_caveats([source])
    st.stop()

# Map and ranking --------------------------------------------------------------

st.subheader("Where they are")

mapped = shown[shown["lat"].notna() & shown["lon"].notna()].copy()
# Colour capped at the 95th percentile so one outlier cannot wash the map out.
ceiling = max(float(mapped["bad_pct"].quantile(0.95)), 1e-6) if len(mapped) else 1.0
mapped[["r", "g", "b"]] = ui.heat_columns((mapped["bad_pct"] / ceiling).clip(0, 1))
mapped["radius"] = mapped["capacity"].fillna(20).astype(float) * 1.6 + 30
mapped["value"] = mapped["bad_pct"].round(1)
if mapped.empty:
    st.info("These stations have no coordinates to map.")
else:
    st.pydeck_chart(pdk.Deck(
        layers=[pdk.Layer(
            "ScatterplotLayer", data=mapped,
            get_position="[lon, lat]", get_fill_color="[r, g, b, 210]",
            get_radius="radius", pickable=True, radius_min_pixels=3,
            radius_max_pixels=40, stroked=True,
            get_line_color=ui.rgba(ui.theme().ground, 220),
            line_width_min_pixels=1)],
        initial_view_state=pdk.ViewState(
            latitude=float(mapped["lat"].mean()),
            longitude=float(mapped["lon"].mean()), zoom=12.6, pitch=0),
        tooltip={"text": "{station_name}\nEmpty or full {value}% of the time"},
        map_style=None,
    ), height=500)
    ui.heat_legend("0%", f"{ceiling:.0f}% or more", "share of time empty or full")
    st.caption("Circle size is station capacity.")

st.subheader("Worst stations")
table = (shown[["station_name", "bad_pct", "empty_pct", "full_pct", "coverage"]]
         .rename(columns={"station_name": "Station", "bad_pct": "Either %",
                          "empty_pct": "Empty %", "full_pct": "Full %",
                          "coverage": "Reported %"})
         .round(1))
st.dataframe(
    table, width="stretch", hide_index=True, height=430,
    column_config={
        "Station": st.column_config.TextColumn("Station", width="large"),
        **ui.rate_columns(table, ("Either %", "Empty %", "Full %"), "%.1f%%"),
        "Reported %": st.column_config.NumberColumn(
            "Reported %", format="%.0f%%",
            help="Share of the period the station reported for."),
    })
st.caption("Worst first. Either is the share of time empty or full.")

# One station ------------------------------------------------------------------

st.divider()
st.subheader("Station detail")

choice = st.selectbox("Station", shown["station_name"].tolist(),
                      key="problem_station",
                      help="Listed worst first. Type to search.")
row = shown.loc[shown["station_name"] == choice].iloc[0]
detail = station_rows(source, row["station_key"])

if detail is None:
    st.warning("Unified parquet missing. Run: python3 -m velib.build")
elif detail.empty:
    st.info("No rows found for that station.")
else:
    detail = metrics.add_flags(detail)
    rates = metrics.overall_rates(detail)
    capacity = detail["capacity"].max()
    facts = [f"Empty **{rates['empty_pct']:.1f}%** of the time",
             f"full **{rates['full_pct']:.1f}%**",
             f"reported for {ui.coverage_pct(rates['obs'], snapshots):.0f}% "
             "of the period"]
    if pd.notna(capacity):
        facts.append(f"{int(capacity)} docks")
    st.markdown(", ".join(facts) + ".")

    hourly = metrics.by_hour(detail).reset_index()
    if len(hourly) >= 2:
        hourly = hourly.rename(columns={"empty_pct": "Empty", "full_pct": "Full"})
        colours = ui.metric_colors()
        fig = px.line(hourly, x="hour", y=["Empty", "Full"], markers=True,
                      color_discrete_map={"Empty": colours.get("empty_pct"),
                                          "Full": colours.get("full_pct")},
                      labels={"value": "% of the time", "hour": "Hour (Paris time)",
                              "variable": ""})
        fig.update_layout(height=340, hovermode="x unified",
                          xaxis=dict(dtick=2, range=[-0.5, 23.5]))
        ui.chart(fig)
        st.caption(f"Hour-of-day profile, {rates['obs']:,} readings.")
    else:
        st.caption("Too few hours of data for an hour-of-day profile.")

    if detail["docks_free"].notna().any():
        gap = detail["dock_gap"].dropna()
        if not gap.empty:
            st.caption(
                f"Dock gap (capacity minus bikes minus free docks): median "
                f"{gap.median():.0f}, max {gap.max():.0f}. A positive gap is docks "
                "holding an unrentable bike, or broken docks.")

ui.show_caveats([source])
