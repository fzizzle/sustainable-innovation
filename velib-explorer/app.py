"""Vélib' maintenance tool: entry point. Declares the pages, grouped by who
reads them, in reading order."""

import streamlit as st

# Operations is for the people sent out today; Analysis is the evidence behind it.
PAGES = {
    "Operations": [
        st.Page("views/detector.py", title="Broken bike detector",
                icon=":material/build:", default=True),
        st.Page("views/rebalancing.py", title="Rebalancing",
                icon=":material/swap_horiz:"),
    ],
    "Analysis": [
        st.Page("views/validation.py", title="Detector validation",
                icon=":material/fact_check:"),
        st.Page("views/historical.py", title="Historical analysis",
                icon=":material/history:"),
        st.Page("views/stations.py", title="Problem stations",
                icon=":material/location_on:"),
    ],
}

st.navigation(PAGES).run()
