"""R2 — per-source coverage, caveats and network churn."""

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import ui  # noqa: E402

st.set_page_config(page_title="Overview", page_icon="📋", layout="wide")
ui.apply_theme()
ui.masthead("Overview", kicker="Datasets",
            standfirst="What each source covers — and, just as important, what it cannot.")
ui.arrondissement_filter()

sources = ui.available_sources()
if not sources:
    st.error("No aggregates built yet. Run: python3 -m velib.build")
    st.stop()

rows = []
for source in sources:
    timeline = ui.load_agg("timeline", source)
    station = ui.load_agg("station", source)
    if timeline.empty:
        continue
    ts = pd.to_datetime(timeline["ts"], utc=True)
    gaps = ts.sort_values().diff().dropna().dt.total_seconds() / 60
    cadence = gaps.median() if not gaps.empty else float("nan")
    if cadence and cadence == cadence and cadence > 0:
        expected = (ts.max() - ts.min()).total_seconds() / 60 / cadence + 1
        completeness = f"{len(timeline) / expected * 100:.1f}%"
    else:
        completeness = "—"
    rows.append({
        "Dataset": ui.SOURCE_LABELS[source],
        "From": ts.min().strftime("%Y-%m-%d %H:%M"),
        "To": ts.max().strftime("%Y-%m-%d %H:%M"),
        "Days": (ts.max() - ts.min()).days,
        "Snapshots": len(timeline),
        "Stations": len(station),
        "Cadence (min)": round(cadence, 1) if cadence == cadence else None,
        "Complete": completeness,
        "Empty %": round(ui.weighted_rate(timeline, "empty_pct"), 2),
        "Full %": round(ui.weighted_rate(timeline, "full_pct"), 2),
    })

overview = pd.DataFrame(rows)
st.dataframe(overview, width="stretch", hide_index=True, column_config=ui.rate_columns(overview))

st.caption(
    "Empty and Full are the **share of the time** a station was unusable, across "
    "the whole network. Stations that are offline or have no docks are excluded "
    "rather than counted as failures. Full uses `bikes >= capacity`, the only "
    "definition all three sources support."
)

st.subheader("Network churn between eras")
st.caption(
    "Stations appear and disappear. Any cross-era comparison covers only the "
    "stations present in both, so the churn is shown rather than hidden."
)
keys = {s: set(ui.load_agg("station", s)["station_key"]) for s in sources}
churn = []
for i, a in enumerate(sources):
    for b in sources[i + 1:]:
        churn.append({
            "Pair": f"{ui.SOURCE_LABELS[a]} → {ui.SOURCE_LABELS[b]}",
            "In both": len(keys[a] & keys[b]),
            "Only in the earlier": len(keys[a] - keys[b]),
            "Only in the later": len(keys[b] - keys[a]),
        })
if churn:
    st.dataframe(pd.DataFrame(churn), width="stretch", hide_index=True)

if len(keys) >= 2:
    everywhere = set.intersection(*keys.values())
    st.metric("Stations present in every dataset", f"{len(everywhere):,}")
    st.caption("This is the panel the era comparison is built on.")

ui.show_caveats(sources)
