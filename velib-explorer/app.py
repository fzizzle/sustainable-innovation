"""Vélib' maintenance tool: entry point. Declares the pages, in reading order."""

import streamlit as st

PAGES = [
    st.Page("views/detector.py", title="Broken bike detector",
            icon=":material/build:", default=True),
    st.Page("views/validation.py", title="Detector validation",
            icon=":material/fact_check:"),
    st.Page("views/historical.py", title="Historical analysis",
            icon=":material/history:"),
    st.Page("views/stations.py", title="Problem stations",
            icon=":material/location_on:"),
    st.Page("views/rebalancing.py", title="Rebalancing",
            icon=":material/swap_horiz:"),
]

st.navigation(PAGES).run()
