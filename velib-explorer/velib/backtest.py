"""
Replay the detector at past moments, using only what was known at each one.

One reading of validate.evaluate is a single moment, and it moves by tenths
between runs. This scores a series of cut-offs instead. Successive cut-offs are
not independent trials: a broken bike can stay broken across several.

    python3 -m velib.backtest
    python3 -m velib.backtest --alpha 0.5 --freq 3h
    python3 -m velib.backtest --save      # the report the validation page reads
"""

import argparse
from pathlib import Path

import pandas as pd

from velib import config, demand, detect, poller, rentals, validate

COLUMNS = ("cutoff", "combined", "gap only", "staleness only", "random")
# Enough history before the first cut-off for rates to mean something.
WARMUP = pd.Timedelta(hours=12)


def rolling_backtest(snapshots, events, start, end, freq="6h",
                     alpha=demand.DEFAULT_ALPHA, k=20, **kwargs):
    """One row per cut-off: each method's precision@k as of that moment."""
    rows = []
    for cutoff in pd.date_range(start, end, freq=freq):
        seen = snapshots[snapshots["ts"] <= cutoff]
        if seen.empty:
            continue
        past = events[events["t_end"] <= cutoff]
        rates = demand.rate_lookup(demand.estimate_rates(past, alpha=alpha))
        table = validate.evaluate(seen, past, rates, k=k, **kwargs)
        scores = table.set_index("method")["precision_at_k"]
        rows.append({"cutoff": cutoff, **scores.to_dict()})
    return pd.DataFrame(rows, columns=list(COLUMNS))


ORDERING_COLUMNS = ("cutoff", "ordering", "precision", "units")
SWEEP_COLUMNS = ("cutoff", "weight_gap", "precision", "random")
DISPATCH_COLUMNS = ("cutoff", "flagged", "hits", "units", "random", "dark")
SWEEP_WEIGHTS = (0.0, 0.25, 0.5, 0.75, 0.9, 1.0)
CURRENT_ORDERING = "Unaccounted docks (current)"


def _by(column_of):
    def order(ranked):
        return (ranked.assign(_renting=~detect._has_flag(ranked, "not_renting"),
                              _key=column_of(ranked))
                .sort_values("station_id", ascending=True, kind="stable")
                .sort_values(["_renting", "_key"], ascending=False, kind="stable")
                .drop(columns=["_renting", "_key"]))
    return order


def _gap(ranked):
    return ranked["gap"].astype("Float64").fillna(0).clip(lower=0).astype(float)


# Ways to order the round, all on the dock gap alone (weight_gap = 1).
ORDERINGS = {
    CURRENT_ORDERING: lambda ranked: ranked,     # rank_stations' own order
    "Gap score x bikes at risk (previous)": _by(
        lambda r: r["gap_score"] * r["suspect_bikes"]),
    "Share of capacity": _by(
        lambda r: (_gap(r) / r["capacity"].astype(float).where(lambda c: c > 0)).fillna(0)),
}


def _cutoff_data(snapshots, events, cutoff, alpha):
    seen = snapshots[snapshots["ts"] <= cutoff]
    past = events[events["t_end"] <= cutoff]
    rates = demand.rate_lookup(demand.estimate_rates(past, alpha=alpha))
    return seen, past, rates


def compare_orderings(snapshots, events, cutoffs, k=20, alpha=demand.DEFAULT_ALPHA):
    """Precision@k and disabled bikes reached for each way of ordering the round."""
    rows = []
    for cutoff in cutoffs:
        seen, past, rates = _cutoff_data(snapshots, events, cutoff, alpha)
        if seen.empty:
            continue
        ranked = detect.rank_stations(seen, past, rates, weight_gap=1.0)
        labels = validate.label_stations(seen)
        for name, order in ORDERINGS.items():
            ordered = order(ranked)
            rows.append({"cutoff": cutoff, "ordering": name,
                         "precision": validate.precision_at_k(ordered, labels, k),
                         "units": validate.units_at_k(ordered, labels, k)})
    return pd.DataFrame(rows, columns=list(ORDERING_COLUMNS))


def sweep_over_time(snapshots, events, cutoffs, weights=SWEEP_WEIGHTS, k=20,
                    alpha=demand.DEFAULT_ALPHA):
    """The blend's precision@k at each weight and cut-off, beside random."""
    rows = []
    for cutoff in cutoffs:
        seen, past, rates = _cutoff_data(snapshots, events, cutoff, alpha)
        if seen.empty:
            continue
        for weight in weights:
            table = validate.evaluate(seen, past, rates, k=k, weight_gap=weight)
            scores = table.set_index("method")["precision_at_k"]
            rows.append({"cutoff": cutoff, "weight_gap": weight,
                         "precision": scores["combined"], "random": scores["random"]})
    return pd.DataFrame(rows, columns=list(SWEEP_COLUMNS))


def score_dispatch(snapshots, events, cutoffs,
                   min_docks=detect.DEFAULT_MIN_DOCKS,
                   min_persist=detect.DEFAULT_MIN_PERSIST,
                   alpha=demand.DEFAULT_ALPHA):
    """Score the round the app actually dispatches at each cut-off.

    Uses `weight_gap=1.0` and `persist_gap=min_docks`, and compares hits
    against `baseline_random` over the labelled `round_candidates` stations.
    Unlabelled stations in the round count as not-hits, matching
    `validate.precision_at_k`.
    """
    rows = []
    for cutoff in cutoffs:
        seen, past, rates = _cutoff_data(snapshots, events, cutoff, alpha)
        if seen.empty:
            continue
        frame = detect.certainty_frame(
            seen, past, rates, weight_gap=1.0, persist_gap=min_docks)
        round_df = detect.dispatch_round(
            frame, min_persist=min_persist, min_docks=min_docks)
        candidates = detect.round_candidates(frame)
        labels = validate.label_stations(seen)
        truth = dict(zip(labels["station_id"], labels["has_disabled"]))
        flagged_count = len(round_df)
        hits = sum(bool(truth.get(s, False)) for s in round_df["station_id"])
        units = validate.units_at_k(round_df, labels, k=flagged_count)
        cand_labels = labels[labels["station_id"].isin(candidates["station_id"])]
        random_rate = validate.baseline_random(cand_labels)
        dark = int(
            (detect.is_dark(frame) & ~detect._has_flag(frame, "not_renting")).sum()
        )
        rows.append({
            "cutoff": cutoff,
            "flagged": flagged_count,
            "hits": hits,
            "units": units,
            "random": random_rate,
            "dark": dark,
        })
    return pd.DataFrame(rows, columns=list(DISPATCH_COLUMNS))


def save_report(snapshots, events, directory=config.DATA_DIR, freq="3h",
                sweep_freq="6h", warmup=WARMUP, weights=SWEEP_WEIGHTS, k=20):
    """Write the four tables the validation page reads; return their paths."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    start, end = snapshots["ts"].min() + warmup, snapshots["ts"].max()
    grid = pd.date_range(start, end, freq=freq)
    tables = {
        "cutoffs": rolling_backtest(snapshots, events, start, end, freq=freq, k=k),
        "orderings": compare_orderings(snapshots, events, grid, k=k),
        "sweep": sweep_over_time(
            snapshots, events, pd.date_range(start, end, freq=sweep_freq),
            weights=weights, k=k),
        "dispatch": score_dispatch(snapshots, events, grid),
    }
    paths = {}
    for name, table in tables.items():
        paths[name] = directory / f"backtest_{name}.parquet"
        table.to_parquet(paths[name], index=False)
    return paths


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--alpha", type=float, default=demand.DEFAULT_ALPHA)
    parser.add_argument("--freq", default="6h")
    parser.add_argument("-k", type=int, default=20)
    parser.add_argument("--save", action="store_true",
                        help="write the report the validation page reads")
    args = parser.parse_args()

    snapshots = poller.load_snapshots("lyon")
    events = rentals.infer_events(snapshots)
    if args.save:
        for path in save_report(snapshots, events, k=args.k).values():
            print(f"wrote {path}")
        return
    out = rolling_backtest(snapshots, events, snapshots["ts"].min() + WARMUP,
                           snapshots["ts"].max(), args.freq, args.alpha, args.k)
    methods = list(COLUMNS[1:])
    print(out.round({m: 3 for m in methods}).to_string(index=False))
    print("\nmean precision@k\n", out[methods].mean().round(3).to_string())
    lift = out[methods].div(out["random"], axis=0)
    print("\nmean lift per cut-off\n", lift.mean().round(3).to_string())


if __name__ == "__main__":
    main()
