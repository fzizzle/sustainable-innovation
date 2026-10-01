"""Vélib' Data Explorer — landing page."""

import streamlit as st

from velib import ui

st.set_page_config(page_title="Vélib' Explorer", page_icon="🚲", layout="wide")

ui.apply_theme()

ui.masthead(
    "Vélib′ Data Explorer",
    standfirst="Station availability for the Paris network across three very "
    "different eras — built for the ESILV Sustainable Innovation project on "
    "bike-sharing maintenance, and honest about what each source can and cannot say.")

built = ui.available_sources()
if not built:
    st.error("No data built yet. From `velib-explorer/`, run:\n\n"
             "```bash\npython3 -m velib.build\n```")
    st.stop()

cols = st.columns(len(built))
for col, source in zip(cols, built):
    station = ui.load_agg("station", source)
    timeline = ui.load_agg("timeline", source)
    obs = int(timeline["obs"].sum()) if not timeline.empty else 0
    with col:
        st.metric(ui.SOURCE_LABELS[source], f"{obs:,} obs",
                  f"{len(station):,} stations", delta_color="off")

st.divider()

left, right = st.columns([3, 2])
with left:
    st.markdown(
        "#### Where to look\n"
        "- **Overview** — what each dataset covers, and what it cannot tell you\n"
        "- **Time patterns** — empty and full rates by hour, weekday and date\n"
        "- **Stations** — which stations fail, and how often\n"
        "- **Map** — where they are, and whether height explains it\n"
        "- **Era comparison** — 2020-21 against Dec 2025 against now"
    )
with right:
    st.info(
        "**The gap.** Nobody archived Vélib' station status between April 2021 "
        "and December 2025. The upstream collector died when its host moved and "
        "nobody noticed. That hole is real and cannot be filled."
    )

ui.show_caveats(built)
