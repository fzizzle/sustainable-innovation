"""Rebalancing: where and when vans need to move bikes.

Built on the collector's minute-apart polls of central Paris: how much of the
time renting stations sit empty or full, by hour and by station, and where bikes
drain away or pile up through the day.
"""

import sys
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import config, rebalance, ui  # noqa: E402

CITY = "paris"

st.set_page_config(page_title="Rebalancing", page_icon=ui.PAGE_ICON, layout="wide")
ui.apply_theme()

if CITY not in ui.snapshot_cities():
    ui.page_header("Rebalancing")
    st.error("No Paris snapshots on disk. Run `python3 -m velib.poller start` "
             "from `velib-explorer/` to collect some.")
    st.stop()


@st.cache_data(show_spinner="Reading the polls…")
def compute(freshness):
    """Everything the page shows, from one pass over the snapshots."""
    snapshots, events, _ = ui.load_snapshot_data(CITY, freshness)
    flagged = rebalance.flag(snapshots)
    hourly = rebalance.by_hour(flagged)
    return {
        "hourly": hourly,
        "summary": rebalance.summary(flagged, hourly),
        "stations": rebalance.station_table(flagged),
        "flow": rebalance.net_flow(events, snapshots),
        "n_stations": snapshots["station_id"].nunique(),
        "first": snapshots["ts"].min(),
        "last": snapshots["ts"].max(),
    }


def hour_label(hour):
    return "" if hour is None or hour != hour else f"{int(hour):02d}:00"


def minutes_label(value):
    return "" if value != value else ui.span(value)


def date_span(first, last):
    if first.date() == last.date():
        return f"{first:%-d %b %Y}"
    if (first.year, first.month) == (last.year, last.month):
        return f"{first:%-d}–{last:%-d %b %Y}"
    return f"{first:%-d %b} – {last:%-d %b %Y}"


data = compute(ui.snapshot_mtime(CITY))
summary = data["summary"]
colours = ui.metric_colors()
active = ui.theme()

ui.page_header(
    "Rebalancing",
    scope=f"Paris central area, {data['n_stations']} stations, "
          f"{date_span(config.local(data['first']), config.local(data['last']))} (Paris time)",
    badge=ui.freshness(data["last"]),
    lede=(f"Renting stations were empty {summary['empty_pct']:.1f}% of the time "
          f"and full {summary['full_pct']:.1f}%; the worst hour is "
          f"{hour_label(summary['worst_hour'])}, when "
          f"{summary['worst_pct']:.1f}% of station-time was one or the other."))

# ------------------------------------------------------------------------- #
st.subheader("Empty and full by hour")
hourly = data["hourly"]
fig = go.Figure()
for column, name in (("empty_pct", "Empty"), ("full_pct", "Full")):
    fig.add_trace(go.Scatter(
        x=hourly.index, y=hourly[column], name=name, mode="lines+markers",
        line=dict(color=colours[column]), marker=dict(color=colours[column]),
        hovertemplate=f"{name}: %{{y:.1f}}%<extra>%{{x:02d}}:00</extra>"))
worst = summary["worst_hour"]
if worst is not None and worst == worst:
    fig.add_vline(x=int(worst), line=dict(color=active.muted, width=1, dash="dot"),
                  annotation=dict(text=f"worst hour, {hour_label(worst)}",
                                  font=dict(color=active.muted, size=12),
                                  xanchor="left", yanchor="top"),
                  annotation_position="top right")
fig.update_layout(
    height=340, margin=dict(t=20, r=18, b=46, l=58),
    legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
    hovermode="x unified")
fig.update_xaxes(title_text="Hour of day (Paris time)", tickmode="array",
                 tickvals=list(range(0, 24, 2)),
                 ticktext=[f"{h:02d}:00" for h in range(0, 24, 2)],
                 range=[-0.5, 23.5])
fig.update_yaxes(title_text="Share of renting station-time", ticksuffix="%",
                 rangemode="tozero")
ui.chart(fig)

# ------------------------------------------------------------------------- #
st.subheader("Stations that need a van")
st.caption("All stations, most time empty or full first. Hours are when each "
           "state adds up to the most minutes over the period.")
table = data["stations"].assign(
    empty_hour=lambda f: f["empty_hour"].map(hour_label),
    full_hour=lambda f: f["full_hour"].map(hour_label),
    capacity=lambda f: f["capacity"].round().astype("Int64"),
    longest_empty=lambda f: f["longest_empty"].map(minutes_label),
    longest_full=lambda f: f["longest_full"].map(minutes_label),
)[["station_name", "arrondissement", "capacity", "either_pct", "empty_pct",
   "full_pct", "empty_hour", "full_hour", "longest_empty", "longest_full"]]
ceiling = float(table["either_pct"].max())
st.dataframe(
    table, hide_index=True, width="stretch", height=480,
    column_config={
        "station_name": st.column_config.TextColumn("Station", width="medium"),
        "arrondissement": st.column_config.TextColumn("Area", width="small"),
        "capacity": st.column_config.NumberColumn("Docks", width="small"),
        "either_pct": ui.bar_column(
            "Either", ceiling, width="small",
            help="Share of renting time the station was empty or full."),
        "empty_pct": ui.bar_column("Empty", ceiling, color=colours["empty_pct"],
                                  width="small"),
        "full_pct": ui.bar_column("Full", ceiling, color=colours["full_pct"],
                                 width="small"),
        "empty_hour": st.column_config.TextColumn(
            "Empty most at", help="Hour of day (Paris time) with the most empty minutes."),
        "full_hour": st.column_config.TextColumn(
            "Full most at", help="Hour of day (Paris time) with the most full minutes."),
        "longest_empty": st.column_config.TextColumn(
            "Longest empty", help="The longest unbroken spell with no bike."),
        "longest_full": st.column_config.TextColumn(
            "Longest full", help="The longest unbroken spell with no free dock."),
    })

# ------------------------------------------------------------------------- #
st.subheader("Net flow by area and hour")
flow = data["flow"]
if flow.empty:
    st.info("Not enough consecutive polls to count rentals and returns.")
else:
    st.caption("Returns minus rentals per day, averaged over the days each hour "
               "was seen. Negative: bikes drain away. Positive: they pile up.")
    reach = float(flow.abs().max().max()) or 1.0
    heat = go.Figure(go.Heatmap(
        z=flow.values, x=[f"{h:02d}:00" for h in flow.columns], y=list(flow.index),
        zmin=-reach, zmax=reach, zmid=0,
        colorscale=[[0.0, active.caution], [0.5, active.surface], [1.0, active.note]],
        xgap=1, ygap=1,
        colorbar=dict(title=dict(text="Bikes a day", side="right"),
                      thickness=12, outlinewidth=0),
        hovertemplate="%{y}, %{x}<br>Net %{z:+.0f} bikes a day<extra></extra>"))
    heat.update_layout(height=60 + 30 * len(flow), margin=dict(t=10, r=18, b=46, l=58))
    heat.update_xaxes(title_text="Hour of day (Paris time)", showgrid=False,
                      tickangle=0, tickmode="array",
                      tickvals=[f"{h:02d}:00" for h in flow.columns if h % 2 == 0])
    heat.update_yaxes(title_text="Arrondissement", autorange="reversed",
                      showgrid=False, type="category")
    ui.chart(heat)

# ------------------------------------------------------------------------- #
with st.expander("How this is measured"):
    st.markdown(
        f"""
- **Empty** means no bikes at all; **full** means no free docks. A station
  whose docks are all out of order can be both.
- Only stations that are installed and renting count. A station out of service
  is a maintenance problem, not a rebalancing one.
- Each poll stands for the time until the station's next poll, about a minute,
  capped at {config.MAX_POLL_MINUTES:.0f} minutes so a gap in collection is
  not counted as empty or full time. A spell is an unbroken run of polls in one
  state; spells at the start and end of the period are cut short.
- Rentals and returns are inferred from consecutive polls and are a floor, not
  a count of trips (see README, Metrics): a rental and a return in the same
  minute cancel out, and intervals where a van moved bikes are left out. So
  the net flow is what riders do, the imbalance vans have to undo.
- All times are Paris time, and a day runs from midnight to midnight in Paris.
""")
