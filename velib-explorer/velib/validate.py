"""
Score the detector against Lyon's published labels.

This is the only module permitted to read disabled_bikes / disabled_docks.

The bar is deliberately unkind. On live Lyon roughly 45% of stations have at
least one disabled vehicle, so picking 20 stations at random already scores about
0.45. A combined score of 0.5 is noise dressed as a result. Report the random
baseline next to every number so that cannot be glossed over.

Two things the random baseline must get right, or it quietly biases every
lift_over_random in the detector's favour:

1. It must be scored on the same population the ranked methods compete over.
   rank_stations drops stations below min_bikes, so evaluate() restricts the
   labelled population to those rankable stations before computing the
   baseline -- handing random the full labelled population, including
   stations the detector could never have picked, lets it draw from a pool
   with a different disabled rate and inflates every lift.
2. A null disabled_bikes reading is "unknown", not "zero" -- Velib' publishes
   only nulls, so collapsing null into 0 would label every unmeasured
   station fault-free and manufacture ground truth out of nothing. Unknown
   stations are excluded from the labelled population entirely, the same
   way detect.RateTable never confuses "no data" with "measured zero".
"""

import pandas as pd

from velib import detect


def label_stations(snapshots):
    """
    Ground truth per station, from its most recent snapshot.

    A null disabled_bikes reading means the field was never reported -- this
    is exactly what Velib' publishes, always -- not that nothing is broken.
    Those stations are dropped from the labelled population entirely rather
    than counted as "no disabled vehicle", so calling this on a feed with no
    real ground truth yields an empty (or partial) label set instead of a
    confident-looking validation built on nothing.
    """
    columns = ["station_id", "has_disabled", "disabled_bikes"]
    if snapshots.empty:
        return pd.DataFrame(columns=columns)
    latest = (snapshots.sort_values("ts")
              .drop_duplicates(subset=["city", "station_id"], keep="last")
              .reset_index(drop=True))
    known = latest[latest["disabled_bikes"].notna()]
    if known.empty:
        return pd.DataFrame(columns=columns)
    out = pd.DataFrame({
        "station_id": known["station_id"],
        "disabled_bikes": known["disabled_bikes"].astype(int),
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


def units_at_k(ranked, labels, k=20):
    """Disabled bikes at the top k ranked stations: what a round of k visits
    would reach, rather than whether each stop had at least one."""
    if ranked.empty:
        return 0
    counts = dict(zip(labels["station_id"], labels["disabled_bikes"]))
    return int(sum(counts.get(s, 0) for s in ranked["station_id"].head(k)))


def baseline_random(labels, k=20, seed=0, trials=200):
    """
    Expected precision@k from picking k stations at random, computed
    analytically rather than simulated.

    Drawing k stations without replacement from a population where a share p
    is faulty has expected precision exactly p, by linearity of expectation:
    each of the k draws is marginally a hit with probability p, independent
    of k or of the population size. There is nothing to sample, so a Monte
    Carlo estimate here is pure noise on the denominator of every lift
    (measured at the default trials=200: up to ~1% error on live Lyon data).
    `seed` and `trials` are accepted and ignored, kept only so existing
    callers and tests do not need to change.
    """
    if labels.empty:
        return float("nan")
    values = labels["has_disabled"].to_numpy(dtype=bool)
    if len(values) == 0:
        return float("nan")
    return float(values.mean())


def rank_by_gap(combined):
    """
    The `gap only` baseline: `combined` (already scored by rank_stations)
    re-sorted purely by `gap_score`, breaking ties on the raw `gap`.

    gap_score saturates at GAP_SATURATION, producing large tie blocks (on
    live Lyon data the top-20 boundary can fall inside a block of 15
    stations tied for 13 slots). The default quicksort is not stable and is
    not even order-preserving across calls with different input row orders,
    so precision@20 would depend on tie order alone and would not
    reproduce. Breaking ties on the raw gap is meaningful in its own right
    -- a station with 30 dead docks should outrank one with 7 even once
    both saturate -- and the stable sort makes the result depend only on
    the data, not on row order.
    """
    return combined.sort_values(["gap_score", "gap"], ascending=False,
                                kind="stable")


def evaluate(snapshots, events, rates, k=20, **kwargs):
    """
    Compare the combined detector with each single signal and with random.

    The random baseline is scored on the rankable population -- the station
    ids rank_stations actually returns -- not on every labelled station.
    rank_stations drops stations below min_bikes, so the full labelled
    population includes stations the ranked methods could never have picked;
    if those excluded stations have a different disabled rate (they do, on
    live Lyon), handing them to random inflates or deflates every
    lift_over_random relative to methods that were never allowed to pick them.
    """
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
    gap_only = rank_by_gap(combined)
    stale_only = combined.sort_values("staleness", ascending=False)

    rankable_labels = labels[labels["station_id"].isin(combined["station_id"])]
    random_precision = baseline_random(rankable_labels, k=k)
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
