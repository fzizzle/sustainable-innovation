"""
Replay the detector at past moments, using only what was known at each one.

One reading of validate.evaluate is a single moment, and it moves by tenths
between runs. This scores a series of cut-offs instead. Successive cut-offs are
not independent trials: a broken bike can stay broken across several.

    python3 -m velib.backtest
    python3 -m velib.backtest --alpha 0.5 --freq 3h
"""

import argparse

import pandas as pd

from velib import demand, poller, rentals, validate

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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--alpha", type=float, default=demand.DEFAULT_ALPHA)
    parser.add_argument("--freq", default="6h")
    parser.add_argument("-k", type=int, default=20)
    args = parser.parse_args()

    snapshots = poller.load_snapshots("lyon")
    events = rentals.infer_events(snapshots)
    out = rolling_backtest(snapshots, events, snapshots["ts"].min() + WARMUP,
                           snapshots["ts"].max(), args.freq, args.alpha, args.k)
    methods = list(COLUMNS[1:])
    print(out.round({m: 3 for m in methods}).to_string(index=False))
    print("\nmean precision@k\n", out[methods].mean().round(3).to_string())
    lift = out[methods].div(out["random"], axis=0)
    print("\nmean lift per cut-off\n", lift.mean().round(3).to_string())


if __name__ == "__main__":
    main()
