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
   rank_stations drops stations below min_bikes and pushes not-renting stations
   to the bottom, so evaluate() restricts the labelled population to those
   renting rankable stations before computing the baseline -- handing random
   the full labelled population, including stations the detector would never
   pick, lets it draw from a pool with a different disabled rate and biases
   every lift.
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


def evaluate(snapshots, events, rates, k=20, **kwargs):
    """
    Compare the combined detector with each single signal and with random.

    The random baseline is scored on the renting rankable population -- the
    renting station ids rank_stations actually returns -- not on every labelled
    station. rank_stations drops stations below min_bikes and puts not-renting
    stations last, so the full labelled population includes stations the ranked
    methods would not pick; if those excluded stations have a different
    disabled rate (they do, on live Lyon), handing them to random inflates or
    deflates every lift_over_random relative to methods competing over renting
    stations.
    """
    labels = label_stations(snapshots)

    combined = detect.rank_stations(snapshots, events, rates,
                                    weight_gap=kwargs.pop("weight_gap", 0.5),
                                    **kwargs)
    gap_only = detect.rank_stations(snapshots, events, rates,
                                    weight_gap=1.0, **kwargs)

    # The staleness-only baseline ranks on the raw `staleness` column rather
    # than on rank_stations(weight_gap=0.0). That would not isolate staleness:
    # score = staleness * suspect_bikes, and suspect_bikes = bikes + gap_positive,
    # so gap magnitude leaks into the staleness-only ranking (measured
    # corr(gap_positive, suspect_bikes) = 0.27 on live Lyon data). A baseline
    # secretly carrying the other signal inflates itself and compresses the very
    # difference this comparison exists to measure.
    renting = ~detect._has_flag(combined, "not_renting")
    stale_only = (combined.assign(_renting=renting)
                  .sort_values("station_id", ascending=True, kind="stable")
                  .sort_values(["_renting", "staleness"], ascending=False,
                               kind="stable")
                  .drop(columns="_renting"))

    renting_ids = combined.loc[renting, "station_id"]
    rankable_labels = labels[labels["station_id"].isin(renting_ids)]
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


def disabled_rises(snapshots, cutoff, horizon):
    """
    Whether each station's disabled_bikes rose within `horizon` after `cutoff`:
    its maximum in (cutoff, cutoff + horizon] is above its last value at or
    before cutoff. The leading-indicator check for signals that may fire before
    the operator disables a bike. A station with no known reading on either
    side is left out: unknown is not "no rise".
    """
    columns = ["station_id", "rises"]
    if snapshots.empty:
        return pd.DataFrame(columns=columns)
    cutoff = pd.Timestamp(cutoff)
    ordered = snapshots.sort_values("ts")
    before = (ordered[ordered["ts"] <= cutoff]
              .drop_duplicates(subset=["station_id"], keep="last")
              .set_index("station_id")["disabled_bikes"].dropna())
    window = ordered[(ordered["ts"] > cutoff) & (ordered["ts"] <= cutoff + horizon)]
    after = (window.dropna(subset=["disabled_bikes"])
             .groupby("station_id")["disabled_bikes"].max())
    both = before.index.intersection(after.index)
    if both.empty:
        return pd.DataFrame(columns=columns)
    rises = after[both].astype(float) > before[both].astype(float)
    return pd.DataFrame({"station_id": list(both), "rises": rises.tolist()})[columns]


def goes_out_of_service(snapshots, cutoff, horizon=pd.Timedelta(hours=1)):
    """
    Whether each station stops renting or goes dark within `horizon` after
    `cutoff`: the label that is fair to staleness (K4). Kaspi's section 5.2
    add-on fires when nothing at a station gets rented, so what it can detect
    is a station that has stopped working, not one broken bike.

    The population is stations renting and not dark (zero bikes and zero free
    docks with positive capacity) at their last poll at or before `cutoff`.
    `goes_out` is True if any poll in (cutoff, cutoff + horizon] is not renting
    or dark. A station with no poll in the horizon is left out: unknown is not
    "stayed open". Reads only is_renting and the counts, never the disabled
    columns, but it reads the future, so it lives here with the other labels.
    """
    columns = ["station_id", "goes_out"]
    if snapshots.empty:
        return pd.DataFrame(columns=columns)
    cutoff = pd.Timestamp(cutoff)
    ordered = snapshots.sort_values("ts")

    def out_of_service(frame):
        dark = ((frame["bikes"].fillna(-1) == 0) & (frame["docks_free"].fillna(-1) == 0)
                & (frame["capacity"].fillna(0) > 0))
        return ~frame["is_renting"].fillna(False).astype(bool) | dark.astype(bool)

    before = ordered[ordered["ts"] <= cutoff].drop_duplicates("station_id", keep="last")
    open_ids = before.loc[~out_of_service(before), "station_id"]
    window = ordered[(ordered["ts"] > cutoff) & (ordered["ts"] <= cutoff + horizon)
                     & ordered["station_id"].isin(open_ids)]
    if window.empty:
        return pd.DataFrame(columns=columns)
    goes = window.assign(_out=out_of_service(window)).groupby("station_id")["_out"].any()
    return pd.DataFrame({"station_id": goes.index, "goes_out": goes.astype(bool).to_numpy()})
