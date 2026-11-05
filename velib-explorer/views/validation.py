"""Detector validation: does the ranking find broken bikes better than chance?

Lyon publishes how many disabled bikes each station holds; Vélib' does not. So
the detector is replayed on Lyon at past moments, each using only the data known
then, and scored against those labels. The tables are built offline by
`python3 -m velib.backtest --save`. Paris can only be checked on foot, which the
field check at the bottom prepares.
"""

import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import backtest, config, detect, fieldwork, ui  # noqa: E402

K = 20
METHODS = {   # column in the report -> how the page names it
    "gap only": "Dock gap alone",
    "combined": "Gap and staleness, half each",
    "staleness only": "Staleness alone",
    "random": "Random stations",
}

st.set_page_config(page_title="Detector validation", layout="wide")
ui.apply_theme()


@st.cache_data(show_spinner=False)
def load_report(mtime):
    return {name: pd.read_parquet(config.DATA_DIR / f"backtest_{name}.parquet")
            for name in ("cutoffs", "orderings", "sweep")}


paths = [config.DATA_DIR / f"backtest_{name}.parquet"
         for name in ("cutoffs", "orderings", "sweep")]
if not all(path.is_file() for path in paths):
    ui.page_header("Detector validation")
    st.info("No backtest report yet. From `velib-explorer/`, run "
            "`python3 -m velib.backtest --save` (about a minute).")
    st.stop()

report = load_report(max(path.stat().st_mtime for path in paths))
cutoffs, orderings, sweep = report["cutoffs"], report["orderings"], report["sweep"]
look = ui.theme()
colours = {"gap only": look.fault, "combined": look.note,
           "staleness only": look.caution, "random": look.past}

# The headline and the methods table read the same series, so they agree.
precision = cutoffs["gap only"].mean()
random = cutoffs["random"].mean()
cutoffs = cutoffs.assign(cutoff=config.local(cutoffs["cutoff"]))
first, last = cutoffs["cutoff"].min(), cutoffs["cutoff"].max()
ui.page_header(
    "Detector validation",
    scope=f"Lyon, {len(cutoffs)} checks from {first:%d %b %H:%M} to "
          f"{last:%d %b %H:%M} (Paris time)",
    lede=(f"Ranked by its dock gap, the detector finds a disabled bike at "
          f"{precision:.0%} of its top {K} stations, against {random:.0%} for "
          "stations picked at random."))

st.caption(
    "Each check replays the detector at a past moment using only the data known "
    "then, ranks the stations, and counts how many of the top "
    f"{K} held a disabled bike according to Lyon's feed. Vélib' does not publish "
    "that count, so Paris cannot be scored this way.")

st.subheader("Precision at each check")
fig = go.Figure()
for column, label in METHODS.items():
    fig.add_trace(go.Scatter(
        x=cutoffs["cutoff"], y=cutoffs[column], name=label, mode="lines+markers",
        line=dict(color=colours[column], width=2.4 if column == "gap only" else 1.8,
                  dash="dot" if column == "random" else "solid")))
fig.update_layout(height=380, yaxis=dict(title=f"Share of top {K} with a disabled bike",
                                         tickformat=".0%", range=[0, 1.02]),
                  xaxis_title="Check (Paris time)", margin=dict(r=210))
ui.label_line_ends(fig, gap=0.06)
ui.chart(fig)
st.caption("The random line moves with the time of day: more Lyon stations hold "
           "a disabled bike in the afternoon. Read each method against it.")

st.subheader("Methods compared")
# Shares are written as percentages everywhere on the page.
methods = pd.DataFrame({
    "Method": [METHODS[c] for c in METHODS],
    "Mean precision": [100 * cutoffs[c].mean() for c in METHODS],
    "Times random": [(cutoffs[c] / cutoffs["random"]).mean() for c in METHODS],
    "Worst check": [100 * cutoffs[c].min() for c in METHODS],
    "Checks beating random": [f"{int((cutoffs[c] > cutoffs['random']).sum())} of {len(cutoffs)}"
                              if c != "random" else "" for c in METHODS],
})
st.dataframe(methods, width="stretch", hide_index=True, column_config={
    "Mean precision": ui.bar_column("Mean precision", 100, "%.0f%%", look.text),
    "Times random": st.column_config.NumberColumn(format="%.2f×"),
    "Worst check": st.column_config.NumberColumn(format="%.0f%%")})
st.caption("The dock gap alone is what the detector uses by default. Staleness "
           "on its own does worse than random, and blending it in lowers "
           "precision.")

left, right = st.columns(2, gap="large")
with left:
    st.subheader("Order of the round")
    order = (orderings.groupby("ordering")[["precision", "units"]].mean()
             .reindex(list(backtest.ORDERINGS)).reset_index()
             .assign(precision=lambda f: 100 * f["precision"]))
    st.dataframe(order.rename(columns={
        "ordering": "Ordered by", "precision": "Mean precision",
        "units": "Bikes reached"}),
        width="stretch", hide_index=True, column_config={
            "Ordered by": st.column_config.TextColumn(width="medium"),
            "Mean precision": st.column_config.NumberColumn(format="%.1f%%"),
            "Bikes reached": st.column_config.NumberColumn(
                format="%.1f", help=f"Disabled bikes at the top {K} stations, "
                                    "averaged over the checks.")})
    st.caption("Ordering by unaccounted docks reaches the most disabled bikes. It "
               "was chosen on 1–2 Oct and confirmed on 3–4 Oct. Each ordering is "
               "its own backtest run, so its precision differs a little from the "
               "table above.")
with right:
    st.subheader("Weight on the dock gap")
    mean = sweep.groupby("weight_gap")[["precision", "random"]].mean().reset_index()
    fig = go.Figure([
        go.Scatter(x=mean["weight_gap"], y=mean["precision"], name="Detector",
                   mode="lines+markers", line=dict(color=look.text)),
        go.Scatter(x=mean["weight_gap"], y=mean["random"], name="Random",
                   mode="lines", line=dict(color=look.past, dash="dot"))])
    fig.update_layout(height=300, xaxis_title="Weight on the dock gap (0 = staleness only)",
                      yaxis=dict(title="Mean precision", tickformat=".0%",
                                 range=[0, 1.02]),
                      margin=dict(r=90))
    ui.label_line_ends(fig, gap=0.08)
    ui.chart(fig)
    st.caption("Precision rises steadily toward the gap alone, with no peak in "
               "the middle: the two signals do not find different bikes.")

with st.expander("Limits of this test"):
    st.markdown(
        "- **Checks are not independent.** A bike that stays broken is counted "
        "at several checks.\n"
        "- **Lyon only.** Paris publishes no disabled-bike count, so the method "
        "cannot be scored there; the field check below is the only way.\n"
        "- **The gap and the label overlap.** Part of Lyon's dock gap is the "
        "disabled bikes themselves, so on Lyon the gap partly reconstructs what "
        "it is scored against (the two agree exactly at about 63% of stations).\n"
        "- **Four days of data**, 1–4 Oct 2026.\n\n"
        "The full record, including earlier readings and corrections, is in "
        "`docs/validation-log.md`.")

st.divider()
st.subheader("Field check (Paris)")
st.caption(
    "The only ground truth in Paris is walking to a station and trying the "
    "bikes. This builds a blind test: top-ranked stations mixed with random "
    "ones, shuffled, with no scores on the sheet. Keep the key closed until the "
    "results are entered.")


@st.cache_data(show_spinner=False)
def paris_ranking(mtime):
    snaps, events, rates = ui.load_snapshot_data("paris", mtime)
    return detect.rank_stations(snaps, events, rates, weight_gap=1.0)


if "paris" not in ui.snapshot_cities():
    st.info("No Paris snapshots on disk.")
else:
    ranked = paris_ranking(ui.snapshot_mtime("paris"))
    st.markdown(ui.freshness_badge_html(*ui.freshness(ui.latest_poll("paris")))
                + ' <span class="vhead-scope">Paris ranking used for the sheet</span>',
                unsafe_allow_html=True)
    pack = st.columns(3)
    n_top = pack[0].number_input("Ranked stations", 3, 30, 10, key="walk_top")
    n_control = pack[1].number_input("Random stations", 3, 30, 10, key="walk_control")
    seed = pack[2].number_input("Seed", 0, 9999, 1, key="walk_seed",
                                help="Change it to draw different random stations.")
    sheet, key = fieldwork.build_walk(ranked, n_top=int(n_top),
                                      n_control=int(n_control), seed=int(seed))
    if sheet.empty:
        st.info("No ranked stations.")
    else:
        buttons = st.columns(2)
        buttons[0].download_button("Download the field sheet",
                                   sheet.to_csv(index=False).encode(),
                                   file_name="field-sheet-paris.csv", mime="text/csv")
        buttons[1].download_button("Download the key",
                                   key.to_csv(index=False).encode(),
                                   file_name="field-key-paris.csv", mime="text/csv")
        st.dataframe(sheet, width="stretch", hide_index=True, height=280)
        uploaded = st.file_uploader("Completed field sheet (CSV), to score the walk",
                                    type="csv")
        if uploaded is not None:
            outcome = fieldwork.score_walk(pd.read_csv(uploaded), key)
            diff = outcome["difference"]
            st.dataframe(pd.DataFrame({
                "Group": ["Ranked stations", "Random stations"],
                "Visited": [outcome["n_top"], outcome["n_control"]],
                "Share with a fault": [100 * outcome["top_hit_rate"],
                                       100 * outcome["control_hit_rate"]]}),
                hide_index=True, column_config={
                    "Share with a fault": st.column_config.NumberColumn(format="%.0f%%")})
            if pd.isna(diff):
                st.warning("Too few stations were visited in one group to compare.")
            elif diff <= 0:
                st.error(f"The ranking did no better than random ({diff:+.0%}).")
            else:
                st.success(f"Ranked stations had a fault {diff:+.0%} more often.")
