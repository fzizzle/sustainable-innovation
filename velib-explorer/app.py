"""Vélib' Data Explorer — entry point. Declares the pages and their grouping."""

import streamlit as st

PAGES = {
    "": [
        st.Page("views/0_Home.py", title="Home", icon=":material/home:", default=True),
    ],
    "The record": [
        st.Page("views/1_Overview.py", title="Overview", icon=":material/inventory_2:"),
        st.Page("views/2_Time_patterns.py", title="Time patterns", icon=":material/schedule:"),
        st.Page("views/3_Stations.py", title="Stations", icon=":material/pedal_bike:"),
        st.Page("views/4_Map.py", title="Map", icon=":material/map:"),
        st.Page("views/5_Era_comparison.py", title="Era comparison", icon=":material/compare_arrows:"),
    ],
    "The detector": [
        st.Page("views/6_Broken_bikes.py", title="Broken bikes", icon=":material/build:"),
        st.Page("views/7_Live_map.py", title="Live map", icon=":material/radar:"),
    ],
}

st.navigation(PAGES).run()
