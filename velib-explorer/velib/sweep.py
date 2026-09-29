"""
Sweep the blend weight to find where the two signals help each other.

Read the shape, not the peak. With a few days of data the best single weight is
mostly noise; what matters is whether the middle of the curve beats both ends,
because that is what says the gap and staleness carry different information.
"""

import numpy as np
import pandas as pd

from velib import validate

COLUMNS = ["weight_gap", "precision_at_k", "lift_over_random"]
DEFAULT_WEIGHTS = (0.0, 0.1, 0.25, 0.4, 0.5, 0.6, 0.75, 0.9, 1.0)


def sweep_weights(snapshots, events, rates, weights=None, k=20, **kwargs):
    if snapshots.empty:
        return pd.DataFrame(columns=COLUMNS)
    weights = list(DEFAULT_WEIGHTS if weights is None else weights)
    labels = validate.label_stations(snapshots)
    random_precision = validate.baseline_random(labels, k=k)
    rows = []
    for weight in weights:
        table = validate.evaluate(snapshots, events, rates, k=k,
                                  weight_gap=weight, **kwargs)
        precision = float(
            table.loc[table["method"] == "combined", "precision_at_k"].iloc[0])
        lift = precision / random_precision if random_precision else np.nan
        rows.append({"weight_gap": weight, "precision_at_k": precision,
                     "lift_over_random": lift})
    return pd.DataFrame(rows, columns=COLUMNS)
