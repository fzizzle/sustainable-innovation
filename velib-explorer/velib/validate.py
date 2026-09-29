"""
Score the detector against Lyon's published labels.

This is the only module permitted to read disabled_bikes / disabled_docks.

The bar is deliberately unkind. On live Lyon roughly 45% of stations have at
least one disabled vehicle, so picking 20 stations at random already scores about
0.45. A combined score of 0.5 is noise dressed as a result. Report the random
baseline next to every number so that cannot be glossed over.
"""

import numpy as np
import pandas as pd

from velib import detect


def label_stations(snapshots):
    """Ground truth per station, from its most recent snapshot."""
    columns = ["station_id", "has_disabled", "disabled_bikes"]
    if snapshots.empty:
        return pd.DataFrame(columns=columns)
    latest = (snapshots.sort_values("ts")
              .drop_duplicates(subset=["city", "station_id"], keep="last")
              .reset_index(drop=True))
    out = pd.DataFrame({
        "station_id": latest["station_id"],
        "disabled_bikes": latest["disabled_bikes"].fillna(0).astype(int),
    })
    out["has_disabled"] = out["disabled_bikes"] > 0
    return out[columns]


def precision_at_k(ranked, labels, k=20):
    """Share of the top k ranked stations that really have a disabled vehicle."""
    if ranked.empty:
        return float("nan")
    truth = dict(zip(labels["station_id"], labels["has_disabled"]))
    top = ranked["station_id"].head(k).tolist()
    if not top:
        return float("nan")
    return sum(bool(truth.get(s, False)) for s in top) / len(top)


def baseline_random(labels, k=20, seed=0, trials=200):
    """Expected precision@k from picking k stations at random."""
    if labels.empty:
        return float("nan")
    values = labels["has_disabled"].to_numpy(dtype=bool)
    if len(values) == 0:
        return float("nan")
    size = min(k, len(values))
    rng = np.random.default_rng(seed)
    return float(np.mean([
        values[rng.choice(len(values), size=size, replace=False)].mean()
        for _ in range(trials)
    ]))


def evaluate(snapshots, events, rates, k=20, **kwargs):
    """Compare the combined detector with each single signal and with random."""
    labels = label_stations(snapshots)

    combined = detect.rank_stations(snapshots, events, rates,
                                    weight_gap=kwargs.pop("weight_gap", 0.5),
                                    **kwargs)

    # The single-signal baselines rank on the raw component columns rather than
    # on rank_stations(weight_gap=1.0 / 0.0). Those would not isolate anything:
    # score = blended * suspect_bikes, and suspect_bikes = bikes + gap_positive,
    # so gap magnitude leaks into the staleness-only ranking (measured
    # corr(gap_positive, suspect_bikes) = 0.27 on live Lyon data). A baseline
    # secretly carrying the other signal inflates itself and compresses the very
    # difference this comparison exists to measure.
    gap_only = combined.sort_values("gap_score", ascending=False)
    stale_only = combined.sort_values("staleness", ascending=False)

    random_precision = baseline_random(labels, k=k)
    rows = [
        ("combined", precision_at_k(combined, labels, k)),
        ("gap only", precision_at_k(gap_only, labels, k)),
        ("staleness only", precision_at_k(stale_only, labels, k)),
        ("random", random_precision),
    ]
    table = pd.DataFrame(rows, columns=["method", "precision_at_k"])
    table["lift_over_random"] = table["precision_at_k"] / random_precision \
        if random_precision else float("nan")
    return table
