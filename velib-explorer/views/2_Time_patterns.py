"""R3 — empty and full rates by hour of day, weekday and calendar date."""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import ui  # noqa: E402

st.set_page_config(page_title="Time patterns", page_icon="🕐", layout="wide")
ui.apply_theme()
ui.masthead("Time patterns", kicker="When failures happen",
            standfirst="Empty and full rates by hour of day, weekday and calendar date.")
ui.arrondissement_filter()

sources = ui.source_picker("time_sources")
if not sources:
    st.info("Pick at least one dataset in the sidebar.")
    st.stop()

metric = st.sidebar.radio(
    "Metric", ["empty_pct", "full_pct"],
    format_func=lambda m: "Empty (no bikes)" if m == "empty_pct"
    else "Full (no free docks)")
tz = st.sidebar.selectbox("Timezone", ["Europe/Paris", "UTC"])

st.subheader("By hour of day")
st.caption(
    "Share of the time a station was unusable. Stations that are offline or "
    "have no docks are excluded rather than counted as failures."
)

frames = []
for source in sources:
    hourly = ui.load_agg("hourly", source)
    if hourly.empty:
        continue
    hour = hourly["hour"]
    if tz == "Europe/Paris":
        # Aggregates are binned on the UTC hour. Paris is UTC+1 in winter, which
        # is when every dataset here was collected; a live log running into
        # summer time will need local-hour binning in build_aggregates instead.
        hour = (hour + 1) % 24
    frames.append(hourly.assign(hour=hour, Dataset=ui.SOURCE_LABELS[source]))

if frames:
    combined = pd.concat(frames).sort_values("hour")
    fig = px.line(combined, x="hour", y=metric, color="Dataset", markers=True,
                  color_discrete_map=ui.source_color_map(),
                  labels={"hour": f"Hour ({tz})", metric: "% of the time"})
    fig.update_layout(hovermode="x unified", height=430,
                      legend=dict(orientation="h", y=-0.2))
    ui.chart(fig)
    if tz == "Europe/Paris":
        st.caption("Paris is UTC+1 for every period in these datasets.")

st.subheader("Over the calendar")
st.caption("Each dataset on its own axis. The gap between them is real: nobody "
           "archived Vélib' between April 2021 and December 2025.")

for source in sources:
    timeline = ui.load_agg("timeline", source)
    if timeline.empty:
        continue
    timeline = timeline.copy()
    timeline["ts"] = pd.to_datetime(timeline["ts"], utc=True).dt.tz_convert(tz)
    timeline["weight_e"] = timeline["empty_pct"] * timeline["obs"]
    timeline["weight_f"] = timeline["full_pct"] * timeline["obs"]
    daily = (timeline.set_index("ts")[["obs", "weight_e", "weight_f"]]
             .resample("1D").sum())
    daily = daily[daily["obs"] > 0]
    daily["empty_pct"] = daily["weight_e"] / daily["obs"]
    daily["full_pct"] = daily["weight_f"] / daily["obs"]
    daily = daily.reset_index()

    fig = go.Figure()
    fig.add_scatter(x=daily["ts"], y=daily["empty_pct"], name="Empty", mode="lines",
                    line=dict(color=ui.metric_colors()["empty_pct"]))
    fig.add_scatter(x=daily["ts"], y=daily["full_pct"], name="Full", mode="lines",
                    line=dict(color=ui.metric_colors()["full_pct"]))
    fig.update_layout(title=ui.SOURCE_LABELS[source], height=280,
                      yaxis_title="% of the time", hovermode="x unified",
                      margin=dict(t=40, b=20))
    ui.chart(fig)

st.subheader("Weekday against weekend")
weekday_rows = []
for source in sources:
    timeline = ui.load_agg("timeline", source)
    if timeline.empty:
        continue
    timeline = timeline.copy()
    timeline["ts"] = pd.to_datetime(timeline["ts"], utc=True).dt.tz_convert(tz)
    timeline["Kind"] = timeline["ts"].dt.dayofweek.map(
        lambda d: "Weekend" if d >= 5 else "Weekday")
    for kind, group in timeline.groupby("Kind"):
        weekday_rows.append({
            "Dataset": ui.SOURCE_LABELS[source], "Kind": kind,
            "Empty %": round(ui.weighted_rate(group, "empty_pct"), 2),
            "Full %": round(ui.weighted_rate(group, "full_pct"), 2),
        })
if weekday_rows:
    weekday = pd.DataFrame(weekday_rows)
    st.dataframe(weekday, width="stretch", hide_index=True, column_config=ui.rate_columns(weekday))

ui.show_caveats(sources)
