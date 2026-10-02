"""R7 — 2020-21 against Dec 2025 against now, on identical metrics."""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import ui  # noqa: E402

st.set_page_config(page_title="Era comparison", page_icon="⚖️", layout="wide")
ui.apply_theme()
ui.masthead("Era comparison", kicker="Then vs now",
            standfirst="2020-21 lockdown against December 2025 against the live log, on identical metrics.")
ui.arrondissement_filter()

st.warning(
    "**These windows are not like for like.** The 2020-21 archive is 134 "
    "lockdown days at 15-minute resolution and 61% complete; Dec 2025 is 15 "
    "ordinary days at 5-minute resolution and 99.9% complete; the live log is "
    "days old. Differences below are a hypothesis to test in the field, not a "
    "proven trend."
)

sources = ui.available_sources()
if len(sources) < 2:
    st.info("Build at least two datasets to compare. Run: python3 -m velib.build")
    st.stop()

# An absolute observation floor is meaningless across datasets of wildly
# different length: 1,000 observations is a quarter of Dec 2025 but more than the
# live log will hold for ten days. Filter on share of each period instead.
coverage = st.sidebar.slider(
    "Require each station to be present for at least this share of its dataset",
    0, 100, 25, 5, format="%d%%", key="era_coverage") / 100
st.sidebar.caption(
    "Applied per dataset, so the same standard means the same thing whether the "
    "period is 134 days or one afternoon."
)


def keep_well_covered(source):
    """Stations seen for at least `coverage` of that source's own snapshots."""
    station = ui.load_agg("station", source)
    floor = ui.snapshot_count(source) * coverage
    return station[station["obs"] >= floor]


st.subheader("Headline rates")
rows = []
for source in sources:
    timeline = ui.load_agg("timeline", source)
    if timeline.empty:
        continue
    kept = keep_well_covered(source)
    rows.append({
        "Dataset": ui.SOURCE_LABELS[source],
        "Empty %": round(ui.weighted_rate(timeline, "empty_pct"), 2),
        "Full %": round(ui.weighted_rate(timeline, "full_pct"), 2),
        "Stations": len(kept),
        "Bad >25%": int((kept["bad_pct"] > 25).sum()),
    })
headline = pd.DataFrame(rows)
st.dataframe(headline, width="stretch", hide_index=True, column_config=ui.rate_columns(headline))

melted = headline.melt(id_vars="Dataset", value_vars=["Empty %", "Full %"],
                       var_name="Metric", value_name="Percent")
fig = px.bar(melted, x="Dataset", y="Percent", color="Metric", barmode="group",
             text_auto=".2f",
             color_discrete_map={"Empty %": ui.metric_colors()["empty_pct"],
                                 "Full %": ui.metric_colors()["full_pct"]})
fig.update_layout(height=400, yaxis_title="% of the time")
ui.chart(fig)

# Which rate moved is read off the data on screen, earliest dataset to latest,
# rather than asserted: it depends on which datasets are built.
if len(headline) >= 2:
    first, last = headline.iloc[0], headline.iloc[-1]
    change = {rate: last[rate] - first[rate] for rate in ("Empty %", "Full %")}
    moved = max(change, key=lambda rate: abs(change[rate]))
    other = "Full %" if moved == "Empty %" else "Empty %"
    st.info(
        f"**The larger move is in {moved}** ({first[moved]:.2f} → {last[moved]:.2f}), "
        f"not {other} ({first[other]:.2f} → {last[other]:.2f}). 'I cannot find a "
        "bike' (empty) and 'I cannot park it' (full) are different problems, so "
        "which one moved changes the problem statement and therefore the concept."
    )

st.subheader("Hour of day, overlaid")
frames = []
for source in sources:
    hourly = ui.load_agg("hourly", source)
    if not hourly.empty:
        frames.append(hourly.assign(Dataset=ui.SOURCE_LABELS[source]))
if frames:
    combined = pd.concat(frames)
    metric = st.radio("Metric", ["empty_pct", "full_pct"], horizontal=True,
                      format_func={"empty_pct": "Empty",
                                   "full_pct": "Full"}.get, key="era_metric")
    fig = px.line(combined.sort_values("hour"), x="hour", y=metric,
                  color="Dataset", markers=True,
                  color_discrete_map=ui.source_color_map(),
                  labels={"hour": "Hour (UTC)", metric: "% of the time"})
    fig.update_layout(height=430, hovermode="x unified",
                      legend=dict(orientation="h", y=-0.2))
    ui.chart(fig)

st.subheader("Stations that are chronically bad in every era")
st.caption(
    "Stations present in all datasets, ranked by their worst share. A station "
    "broken in 2021 and still broken now is the strongest possible target for "
    "fieldwork."
)

tables = {}
for source in sources:
    station = keep_well_covered(source)
    if not station.empty:
        tables[source] = station.set_index("station_key")

if len(tables) >= 2:
    shared = set.intersection(*(set(t.index) for t in tables.values()))
    st.caption(f"{len(shared):,} stations appear in all {len(tables)} datasets.")
    first = next(iter(tables.values()))
    records = []
    for key in shared:
        row = {"Station": first.loc[key, "station_name"]}
        worst = 0.0
        for source, table in tables.items():
            value = float(table.loc[key, "bad_pct"])
            row[ui.SOURCE_LABELS[source]] = round(value, 1)
            worst = max(worst, value)
        row["_worst"] = worst
        records.append(row)
    if records:
        chronic = (pd.DataFrame(records)
                   .sort_values("_worst", ascending=False)
                   .drop(columns="_worst")
                   .head(25))
        eras = [ui.SOURCE_LABELS[source] for source in tables]
        st.dataframe(chronic, width="stretch", hide_index=True,
                     column_config=ui.rate_columns(chronic, eras, "%.1f%%"))

ui.show_caveats(sources)
