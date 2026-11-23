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

from velib import backtest, config, demand, detect, fieldwork, floor, ui  # noqa: E402

K = 20
METHODS = {   # column in the report -> how the page names it
    "gap only": "Dock gap alone",
    "combined": "Gap and staleness, half each",
    "staleness only": "Staleness alone",
    "random": "Random stations",
}

st.set_page_config(page_title="Detector validation", page_icon=ui.PAGE_ICON, layout="wide")
ui.apply_theme()


REPORT_TABLES = ("cutoffs", "orderings", "sweep", "dispatch")


@st.cache_data(show_spinner=False)
def load_report(mtime):
    return {name: pd.read_parquet(config.DATA_DIR / f"backtest_{name}.parquet")
            for name in REPORT_TABLES}


paths = [config.DATA_DIR / f"backtest_{name}.parquet" for name in REPORT_TABLES]
if not all(path.is_file() for path in paths):
    ui.page_header("Detector validation")
    st.info("No backtest report yet. From `velib-explorer/`, run "
            "`python3 -m velib.backtest --save` (about five minutes).")
    st.stop()

report = load_report(max(path.stat().st_mtime for path in paths))
cutoffs, orderings, sweep, dispatch = (
    report["cutoffs"], report["orderings"], report["sweep"], report["dispatch"]
)
look = ui.theme()
colours = {"gap only": look.fault, "combined": look.note,
           "staleness only": look.caution, "random": look.past}

# The headline and the tables read the same series, so they agree.
top = cutoffs["gap only"].mean()
top_lift = (cutoffs["gap only"] / cutoffs["random"]).mean()
total_flagged = dispatch["flagged"].sum()
pooled = dispatch["hits"].sum() / total_flagged if total_flagged > 0 else float("nan")
expected_hits = (dispatch["flagged"] * dispatch["random"]).sum()
lift = dispatch["hits"].sum() / expected_hits if expected_hits > 0 else float("nan")
benchmark_sentence = (
    f"Ranked by dock gap alone, the top {K} reach {top:.0%} "
    f"({top_lift:.1f}× random)."
)
if pd.isna(pooled) or pd.isna(lift):
    round_sentence = (
        f"The round the app sends out flagged no station over "
        f"{len(dispatch)} checks."
    )
else:
    round_sentence = (
        f"On the round the app sends out, {pooled:.0%} of the stations on "
        f"the round held a disabled bike ({lift:.1f}× random), over "
        f"{len(dispatch)} checks."
    )
cutoffs = cutoffs.assign(cutoff=config.local(cutoffs["cutoff"]))
first, last = cutoffs["cutoff"].min(), cutoffs["cutoff"].max()
ui.page_header(
    "Detector validation",
    scope=f"Lyon, {len(cutoffs)} checks from {first:%d %b %H:%M} to "
          f"{last:%d %b %H:%M} (Paris time)",
    lede=f"{round_sentence} {benchmark_sentence}")

st.caption(
    "Each check replays the detector at a past moment using only the data known "
    "then, and counts how many of the stations it would send a mechanic to held "
    f"a disabled bike according to Lyon's feed. The top {K} by dock gap is "
    "scored the same way, as a benchmark. Vélib' does not publish that count, "
    "so Paris cannot be scored this way.")

st.subheader("The round as dispatched")
non_empty = dispatch[dispatch["flagged"] > 0]
mean_per_check = (
    (non_empty["hits"] / non_empty["flagged"]).mean()
    if not non_empty.empty else float("nan")
)
dispatched = pd.DataFrame([{
    "Checks": len(dispatch),
    "Stations per round (mean)": dispatch["flagged"].mean(),
    "Share with a disabled bike (pooled)": 100 * pooled,
    "Mean per check": 100 * mean_per_check,
    "Times random": lift,
    "Bikes reached per round": dispatch["units"].mean(),
    "Dark stations set aside per check": dispatch["dark"].mean(),
}])
st.dataframe(dispatched, width="stretch", hide_index=True, column_config={
    "Checks": st.column_config.NumberColumn(format="%d"),
    "Stations per round (mean)": st.column_config.NumberColumn(format="%.1f"),
    "Share with a disabled bike (pooled)": st.column_config.NumberColumn(format="%.1f%%"),
    "Mean per check": st.column_config.NumberColumn(format="%.1f%%"),
    "Times random": st.column_config.NumberColumn(format="%.2f×"),
    "Bikes reached per round": st.column_config.NumberColumn(format="%.1f"),
    "Dark stations set aside per check": st.column_config.NumberColumn(format="%.1f"),
})
st.caption(
    f"The rule: at least {detect.DEFAULT_MIN_DOCKS} unaccounted docks for "
    f"{detect.DEFAULT_MIN_PERSIST} polls, renting, and not dark. Rounds are "
    "small at night, so one check can swing a lot; the pooled share weighs "
    "every station once.")

st.subheader(f"Top {K} by dock gap, at each check (benchmark)")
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

st.subheader("Every method we tried")
METHOD_NAMES = {   # backtest.METHODS -> how the page names them
    "gap only": "Dock gap alone",
    "combined": "Gap and staleness, half each",
    "staleness": "Staleness (Kaspi §5.2)",
    "staleness (K2 rates)": "Staleness, demand from busy hours (K2)",
    "floor (K3)": "Floor (K3)",
    "bounce-backs": "Bounce-backs (Kaspi §5.3)",
}
LABEL_NAMES = {
    "disabled now": "Holds a disabled bike",
    "disabled off the round": "Holds a disabled bike, off the round",
    "out of service within 1 h": "Stops renting within the hour",
}
EXPLORATORY = {"staleness (K2 rates)", "floor (K3)"}
methods_path = config.DATA_DIR / "backtest_methods.parquet"
if not methods_path.is_file():
    st.info("No method comparison yet. From `velib-explorer/`, run "
            "`python3 -m velib.backtest --save`.")
else:
    summary = backtest.summarise_methods(pd.read_parquet(methods_path))
    summary = summary[summary["method"].isin(METHOD_NAMES)
                      & summary["label"].isin(LABEL_NAMES)]
if methods_path.is_file() and summary.empty:
    st.info("The method comparison is empty: the data window is too short "
            "for a check. Collect more, then run `python3 -m velib.backtest --save`.")
elif methods_path.is_file():
    st.caption(
        f"Each method picks its top {K} stations at every check, and is scored on "
        "three questions, each against random stations from the same pool. "
        "*Off the round* asks whether a method finds what the dispatched round "
        "misses. *Stops renting* is the fair test for staleness, which can only "
        "notice a station where nothing gets rented.")
    from plotly.subplots import make_subplots
    labels = [lab for lab in backtest.LABELS if lab in set(summary["label"])]
    order = [m for m in backtest.METHODS if m in set(summary["method"])]
    fig = make_subplots(rows=1, cols=len(labels), shared_yaxes=True,
                        horizontal_spacing=0.04,
                        subplot_titles=[LABEL_NAMES[lab] for lab in labels])
    for col, label in enumerate(labels, start=1):
        part = summary[summary["label"] == label].set_index("method").reindex(order)
        fig.add_trace(go.Bar(
            y=[METHOD_NAMES[m] for m in order], x=part["lift"], orientation="h",
            marker=dict(color=[look.fault if v >= 1 else look.past
                               for v in part["lift"].fillna(0)],
                        cornerradius=4),
            customdata=list(zip(100 * part["precision"], 100 * part["random"],
                                part["hits"], part["picked"])),
            hovertemplate=("%{y}<br>%{x:.2f}× random<br>"
                           "%{customdata[0]:.0f}% vs %{customdata[1]:.0f}% random"
                           "<br>%{customdata[2]} of %{customdata[3]} picks"
                           "<extra></extra>"),
            showlegend=False), row=1, col=col)
        fig.add_vline(x=1.0, line=dict(color=look.text, dash="dot", width=1),
                      row=1, col=col)
        fig.update_xaxes(title_text="× random", row=1, col=col, rangemode="tozero")
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(height=340, bargap=0.35, margin=dict(l=10, r=10, t=40))
    ui.chart(fig)
    st.caption("The dotted line is random. Red bars beat it; grey ones do not. "
               "Hover a bar for its precision and how many stations it picked.")
    table = pd.DataFrame({
        "Method": [METHOD_NAMES[m] for m in summary["method"]],
        "Label": [LABEL_NAMES[lab] for lab in summary["label"]],
        "Precision": 100 * summary["precision"],
        "Random": 100 * summary["random"],
        "Times random": summary["lift"],
        "Checks beating random": [f"{a} of {c}" for a, c in
                                  zip(summary["ahead"], summary["checks"])],
        "Stations picked": summary["picked"],
        "Status": ["Exploratory" if m in EXPLORATORY else "Tested"
                   for m in summary["method"]],
    })
    table["_m"] = [order.index(m) for m in summary["method"]]
    table["_l"] = [labels.index(lab) for lab in summary["label"]]
    table = table.sort_values(["_l", "_m"]).drop(columns=["_m", "_l"])
    st.dataframe(table, width="stretch", hide_index=True, column_config={
        "Precision": st.column_config.NumberColumn(format="%.1f%%"),
        "Random": st.column_config.NumberColumn(format="%.1f%%"),
        "Times random": st.column_config.NumberColumn(format="%.2f×"),
        "Label": st.column_config.TextColumn(width="medium")})
    st.caption(
        "Exploratory rows (K2, K3) were built after 1–4 Oct had already been used "
        "to choose and to confirm, so they can only be confirmed on days collected "
        "later. The Kaspi-type signals target broken bikes the feed still calls "
        "available, which Lyon's label cannot see; the blind field walk below is "
        "their real test.")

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
               "was chosen on 1–2 Oct and confirmed on 3–4 Oct.")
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
        "- **Dark stations were set aside after looking at 1–4 Oct.** None of "
        "the 27 dark flags held a disabled bike. The rule is confirmed only "
        "once it holds on days collected later.\n"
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
    if snaps.empty:
        return (pd.DataFrame(columns=list(detect.CERTAINTY_COLUMNS) + ["flagged"]),
                None, {})
    as_of = pd.Timestamp(snaps["ts"].max())
    cf = detect.certainty_frame(
        snaps, events, rates,
        weight_gap=1.0, persist_gap=detect.DEFAULT_MIN_DOCKS,
    )
    cf["flagged"] = detect.flagged(
        cf, detect.DEFAULT_MIN_PERSIST, min_docks=detect.DEFAULT_MIN_DOCKS,
    )
    ordered = (
        detect.round_candidates(cf)
        .sort_values("flagged", ascending=False, kind="stable")
        .reset_index(drop=True)
    )
    # K1: the Kaspi-type signals walk too, off the round, so the walk can see
    # broken bikes the feed still counts as available.
    open_ = detect.round_candidates(cf)
    stale = (open_.sort_values("station_id", kind="stable")
             .sort_values("staleness", ascending=False, kind="stable"))
    by_type = {kind: demand.kaspi_rates(events, snaps, bike_type=kind)
               for kind in floor.BIKE_TYPES}
    floors = floor.floor_scores(events, as_of, by_type)
    floors = floors[floors["expected_unusable"] > 0]
    floor_ranked = (open_.set_index("station_id")
                    .reindex([s for s in floors.index if s in set(open_["station_id"])])
                    .reset_index())
    return ordered, as_of, {"staleness": stale.reset_index(drop=True),
                            "floor": floor_ranked}


if "paris" not in ui.snapshot_cities():
    st.info("No Paris snapshots on disk.")
else:
    ranked, as_of, kaspi = paris_ranking(ui.snapshot_mtime("paris"))
    st.markdown(ui.freshness_badge_html(*ui.freshness(as_of))
                + ' <span class="vhead-scope">Paris ranking used for the sheet</span>',
                unsafe_allow_html=True)
    pack = st.columns(4)
    n_top = pack[0].number_input("Ranked stations", 3, 30, 10, key="walk_top")
    n_extra = pack[1].number_input(
        "Per Kaspi group", 0, 30, 5, key="walk_extra",
        help="Stations off the round picked by staleness, and by the floor "
             "signal. They test for broken bikes the app still shows.")
    n_control = pack[2].number_input("Random stations", 3, 30, 10, key="walk_control")
    seed = pack[3].number_input("Seed", 0, 9999, 1, key="walk_seed",
                                help="Change it to draw different random stations.")
    walk_id = (
        f"paris-{config.local(as_of):%Y%m%d-%H%M}-s{int(seed)}"
        if as_of is not None else ""
    )
    sheet, key = fieldwork.build_walk(
        ranked, n_top=int(n_top), n_control=int(n_control),
        seed=int(seed), walk=walk_id,
        extra=kaspi if int(n_extra) > 0 else None, n_extra=int(n_extra),
    )
    if sheet.empty:
        st.info("No ranked stations.")
    else:
        buttons = st.columns(2)
        buttons[0].download_button("Download the field sheet",
                                   sheet.to_csv(index=False).encode(),
                                   file_name=f"field-sheet-{walk_id}.csv",
                                   mime="text/csv")
        buttons[1].download_button("Download the key",
                                   key.to_csv(index=False).encode(),
                                   file_name=f"field-key-{walk_id}.csv",
                                   mime="text/csv")
        st.dataframe(sheet, width="stretch", hide_index=True, height=280)
        uploads = st.columns(2)
        uploaded_sheet = uploads[0].file_uploader(
            "Completed field sheet (CSV)", type="csv",
        )
        uploaded_key = uploads[1].file_uploader(
            "Its key (CSV)", type="csv",
        )
        st.caption(
            "Score against the key you downloaded with this sheet. "
            "A key built now would come from a different poll."
        )
        if uploaded_sheet is not None and uploaded_key is not None:
            try:
                outcome = fieldwork.score_walk(
                    pd.read_csv(uploaded_sheet, encoding="utf-8-sig", dtype=str),
                    pd.read_csv(uploaded_key, encoding="utf-8-sig", dtype=str),
                )
            except ValueError as err:
                st.error(str(err))
            else:
                diff = outcome["difference"]
                names = {"top": "Ranked stations (the round)",
                         "staleness": "Staleness (off the round)",
                         "floor": "Floor (off the round)",
                         "control": "Random stations"}
                groups = outcome["groups"]
                st.dataframe(pd.DataFrame({
                    "Group": [names.get(g, g) for g in groups],
                    "Visited": [v["n"] for v in groups.values()],
                    "Share with a fault": [100 * v["hit_rate"] for v in groups.values()],
                    "Times random": [v["lift"] for v in groups.values()],
                    "Broken bikes the app showed": [
                        v["blind_spot"] for v in groups.values()],
                }), hide_index=True, column_config={
                    "Share with a fault": st.column_config.NumberColumn(format="%.0f%%"),
                    "Times random": st.column_config.NumberColumn(format="%.2f×")})
                if outcome["blind_spot"] is not None:
                    st.caption(
                        f"{outcome['blind_spot']} broken bikes were still shown as "
                        "available: the blind spot neither Lyon's label nor the "
                        "dock gap can see.")
                if pd.isna(diff):
                    st.warning("Too few stations were visited in one group to compare.")
                elif diff <= 0:
                    st.error(f"The ranking did no better than random ({diff:+.0%}).")
                else:
                    st.success(f"Ranked stations had a fault {diff:+.0%} more often.")
