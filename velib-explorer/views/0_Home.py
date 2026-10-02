"""Landing page — what is here, and where to look."""

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import ui  # noqa: E402

st.set_page_config(page_title="Vélib' Explorer", page_icon="🚲", layout="wide")
ui.apply_theme()
ui.masthead(
    "Vélib′ Data Explorer",
    standfirst="Station availability for the Paris network across three very "
    "different eras — built for the ESILV Sustainable Innovation project on "
    "bike-sharing maintenance, and honest about what each source can and cannot say.")

built = ui.available_sources()
if built:
    cols = st.columns(len(built))
    for col, source in zip(cols, built):
        station = ui.load_agg("station", source, arrs=())
        timeline = ui.load_agg("timeline", source, arrs=())
        obs = int(timeline["obs"].sum()) if not timeline.empty else 0
        with col:
            st.metric(ui.SOURCE_LABELS[source], f"{obs:,} obs",
                      f"{len(station):,} stations", delta_color="off",
                      delta_arrow="off")
else:
    st.warning("**The historical datasets are not built yet**, so the pages under "
               "*The record* are empty. From `velib-explorer/`, run "
               "`python3 -m velib.build`. The detector pages read the live poller "
               "and work without it.")

st.subheader("The record")
st.caption("Three archives of station availability, read side by side.")
RECORD = [
    ("views/1_Overview.py", "Overview",
     "What each dataset covers, and what it cannot tell you."),
    ("views/2_Time_patterns.py", "Time patterns",
     "Empty and full rates by hour, weekday and date."),
    ("views/3_Stations.py", "Stations",
     "Which stations fail, and how often."),
    ("views/4_Map.py", "Map",
     "Where they are, and whether height explains it."),
    ("views/5_Era_comparison.py", "Era comparison",
     "2020-21 against Dec 2025 against now."),
]
cells = st.columns(3) + st.columns(3)
for i, (cell, (page, label, blurb)) in enumerate(zip(cells, RECORD), start=1):
    with cell:
        ui.index_card(f"{i:02d}", page, label, blurb)
with cells[5]:
    st.info(
        "**The gap.** Nobody archived Vélib' station status between April 2021 "
        "and December 2025. The upstream collector died when its host moved and "
        "nobody noticed. That hole is real and cannot be filled."
    )

st.subheader("The detector")
st.caption("Our own poller, turned into a list of stations worth a mechanic's trip.")
DETECTOR = [
    ("views/6_Broken_bikes.py", "Broken bikes",
     "The ranked round, a blind field-walk pack, and whether it beats guessing."),
    ("views/7_Live_map.py", "Live map",
     "Les Halles, minute by minute: which stands are flagged right now."),
]
for i, (cell, (page, label, blurb)) in enumerate(zip(st.columns(3), DETECTOR), start=6):
    with cell:
        ui.index_card(f"{i:02d}", page, label, blurb)

ui.show_caveats(built)
