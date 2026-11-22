"""Historical analysis: the 2020-21 archive against the live log, on the same
metrics (empty and full_proxy rates over valid observations)."""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import ui  # noqa: E402

st.set_page_config(page_title="Historical analysis", page_icon=ui.PAGE_ICON, layout="wide")
ui.apply_theme()

TZ = "Europe/Paris"
SHORT = {"archive2021": "Archive", "kaggle2025": "Kaggle", "live": "Live log"}
RATES = {"empty_pct": "Empty", "full_pct": "Full"}

ui.arrondissement_filter()
sources = ui.available_sources()


def local_timeline(source):
    """The timeline for the chosen arrondissements, stamped in Paris time.
    Local time rather than UTC: the archive is all winter time and the live log
    starts in summer time, so a UTC hour means different things in each."""
    timeline = ui.load_agg("timeline", source)
    if timeline.empty:
        return timeline
    return timeline.assign(ts=pd.to_datetime(timeline["ts"], utc=True)
                           .dt.tz_convert(TZ))


def weighted(frame, keys):
    """Observation-weighted empty and full rates per group."""
    summed = frame.assign(e=frame["empty_pct"] * frame["obs"],
                          f=frame["full_pct"] * frame["obs"]
                          ).groupby(keys)[["obs", "e", "f"]].sum()
    summed = summed[summed["obs"] > 0]
    return pd.DataFrame({"obs": summed["obs"],
                         "empty_pct": summed["e"] / summed["obs"],
                         "full_pct": summed["f"] / summed["obs"]}).reset_index()


def years(start, end):
    if start.year == end.year:
        return str(start.year)
    return f"{start.year}–{str(end.year)[2:]}"


def day(ts):
    return f"{ts.day} {ts:%b %Y}"


def span_words(start, end):
    if (start.year, start.month) == (end.year, end.month):
        return f"{start.day} to {end.day} {end:%b %Y}"
    return f"{day(start)} to {day(end)}"


periods = {}
for source in sources:
    timeline = local_timeline(source)
    if timeline.empty:
        continue
    start, end = timeline["ts"].min(), timeline["ts"].max()
    periods[source] = {
        "label": f"{SHORT.get(source, source)}, {years(start, end)}",
        "timeline": timeline,
        "start": start,
        "end": end,
        "empty": ui.weighted_rate(timeline, "empty_pct"),
        "full": ui.weighted_rate(timeline, "full_pct"),
    }

if not periods:
    ui.page_header("Historical analysis")
    st.info("No datasets built yet. Run: python3 -m velib.build")
    st.stop()

palette = ui.source_color_map()
colours = {p["label"]: palette.get(ui.SOURCE_LABELS.get(s, s))
           for s, p in periods.items()}
order = [p["label"] for p in periods.values()]

scope = ", ".join(f"{p['label'].split(',')[0].lower()} {span_words(p['start'], p['end'])}"
                  for p in periods.values())
scope = scope[0].upper() + scope[1:]

first, last = list(periods.values())[0], list(periods.values())[-1]
if len(periods) >= 2:
    lede = (f"Stations were empty {first['empty']:.1f}% of the time in "
            f"{years(first['start'], first['end'])} and {last['empty']:.1f}% in "
            f"{years(last['start'], last['end'])}, and full {first['full']:.1f}% "
            f"and {last['full']:.1f}% of the time.")
else:
    lede = (f"Stations were empty {first['empty']:.1f}% and full "
            f"{first['full']:.1f}% of the time in "
            f"{years(first['start'], first['end'])}.")

badge = (ui.source_badge("live", periods["live"]["timeline"])
         if "live" in periods else None)
ui.page_header("Historical analysis", scope=scope, lede=lede, badge=badge)


def length_words(p):
    days = (p["end"] - p["start"]).total_seconds() / 86400
    return f"{days:.0f} days" if days >= 1.5 else f"{days * 24:.0f} hours"


if len(periods) >= 2:
    notes = []
    if "archive2021" in periods:
        notes.append(f"{years(periods['archive2021']['start'], periods['archive2021']['end'])}"
                     " was lockdown and curfew")
    notes += [f"{p['label'].split(',')[0].lower()} covers {length_words(p)}"
              for s, p in periods.items() if s != "archive2021"]
    st.caption(":material/warning: " + "; ".join(notes)
               + ". Read the shape of the curves, not their level.")

# --------------------------------------------------------------------------- #
st.subheader("Summary")
summary = pd.DataFrame([{
    "Period": p["label"],
    "From": day(p["start"]),
    "To": day(p["end"]),
    "Days": round((p["end"] - p["start"]).total_seconds() / 86400, 1),
    "Empty %": round(p["empty"], 2),
    "Full %": round(p["full"], 2),
} for p in periods.values()])
st.dataframe(summary, width="stretch", hide_index=True,
             column_config=ui.rate_columns(summary))
st.caption("Share of valid readings (station operating, capacity above zero). "
           "Full means bikes at or above capacity, the only measure both "
           "sources support.")

# --------------------------------------------------------------------------- #
st.subheader("By hour of day")
hourly = pd.concat(
    weighted(p["timeline"].assign(hour=p["timeline"]["ts"].dt.hour), "hour")
    .assign(Period=p["label"]) for p in periods.values())
columns = st.columns(2)
# One scale for both, so a taller curve is a larger share in either chart.
ceiling = 1.08 * float(hourly[list(RATES)].max().max())
for column, (rate, name) in zip(columns, RATES.items()):
    fig = px.line(hourly, x="hour", y=rate, color="Period", markers=True,
                  category_orders={"Period": order},
                  color_discrete_map=colours,
                  labels={"hour": "Hour (Paris time)", rate: "% of the time"})
    fig.update_layout(title=name, height=360, hovermode="x unified",
                      legend=dict(orientation="h", y=-0.25, title=None))
    fig.update_xaxes(dtick=3, range=[-0.5, 23.5])
    fig.update_yaxes(range=[0, ceiling])
    with column:
        ui.chart(fig)
st.caption("Both charts share one vertical scale.")

# --------------------------------------------------------------------------- #
st.subheader("Weekday vs weekend")
rows = []
for p in periods.values():
    timeline = p["timeline"]
    kind = timeline["ts"].dt.dayofweek.map(lambda d: "Weekend" if d >= 5 else "Weekday")
    for name, group in timeline.groupby(kind):
        rows.append({"Period": p["label"], "Day type": name,
                     "Empty %": round(ui.weighted_rate(group, "empty_pct"), 2),
                     "Full %": round(ui.weighted_rate(group, "full_pct"), 2)})
weekday = pd.DataFrame(rows)
st.dataframe(weekday, width="stretch", hide_index=True,
             column_config=ui.rate_columns(weekday))

# --------------------------------------------------------------------------- #
st.subheader("By date")
st.caption("Each period on its own axis. Periods shorter than two weeks are "
           "shown hour by hour, longer ones day by day.")
metric_colours = ui.metric_colors()
columns = st.columns(len(periods))
for column, p in zip(columns, periods.values()):
    short = (p["end"] - p["start"]) < pd.Timedelta(days=14)
    series = weighted(p["timeline"].assign(
        bin=p["timeline"]["ts"].dt.floor("1h" if short else "1D")), "bin")
    fig = go.Figure()
    for rate, name in RATES.items():
        fig.add_scatter(x=series["bin"], y=series[rate], name=name, mode="lines",
                        line=dict(color=metric_colours[rate]))
    fig.update_layout(title=p["label"], height=320, hovermode="x unified",
                      yaxis_title="% of the time",
                      legend=dict(orientation="h", y=-0.2))
    fig.update_yaxes(rangemode="tozero")
    with column:
        ui.chart(fig)

# --------------------------------------------------------------------------- #
with st.expander("Data sources"):
    for source, p in periods.items():
        timeline = p["timeline"]
        stations = ui.load_agg("station", source)
        snapshots = timeline["ts"].nunique()
        facts = (f"{day(p['start'])} to {day(p['end'])}, {snapshots:,} snapshots "
                 f"of {len(stations):,} stations")
        text = f"**{ui.SOURCE_LABELS.get(source, source)}.** {facts}."
        if ui.caveat(source):
            text += " " + ui.caveat(source)
        st.markdown(text)
    st.markdown("Nobody archived Vélib' between April 2021 and December 2025, "
                "so the gap between the periods cannot be filled. The periods "
                "differ in length, season and circumstances, so read a "
                "difference between them as a question for fieldwork, not a "
                "trend.")
