"""
Sweep the blend weight to find where the two signals help each other.

Read the shape, not the peak. With a few days of data the best single weight is
mostly noise; what matters is whether the middle of the curve beats both ends,
because that is what says the gap and staleness carry different information.
"""

import pandas as pd

from velib import validate

COLUMNS = ["weight_gap", "precision_at_k", "lift_over_random"]
DEFAULT_WEIGHTS = (0.0, 0.1, 0.25, 0.4, 0.5, 0.6, 0.75, 0.9, 1.0)


def sweep_weights(snapshots, events, rates, weights=None, k=20, **kwargs):
    """
    Sweep `weight_gap` and report each weight's `combined` precision@k and
    lift, both read straight off `validate.evaluate`'s own table.

    Previously this computed its own `random_precision` from
    `validate.label_stations(snapshots)` -- the full labelled population --
    while `evaluate` scores lift against the rankable population only (the
    station ids `rank_stations` actually returns, which excludes stations
    below `min_bikes`). The two populations have different base rates on
    live Lyon data (0.4065 vs 0.4160), so this table's lift column was not
    comparable to the lift column `evaluate` prints for the same weight --
    identical precision could show two different lift numbers depending on
    which table you read. Pulling both figures from `evaluate`'s own table
    guarantees they use the same denominator as everything printed beside it.
    """
    if snapshots.empty:
        return pd.DataFrame(columns=COLUMNS)
    weights = list(DEFAULT_WEIGHTS if weights is None else weights)
    rows = []
    for weight in weights:
        table = validate.evaluate(snapshots, events, rates, k=k,
                                  weight_gap=weight, **kwargs)
        combined_row = table.loc[table["method"] == "combined"].iloc[0]
        rows.append({"weight_gap": weight,
                     "precision_at_k": float(combined_row["precision_at_k"]),
                     "lift_over_random": float(combined_row["lift_over_random"])})
    return pd.DataFrame(rows, columns=COLUMNS)
