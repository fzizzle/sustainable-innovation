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

from velib import bounce, config, demand, detect, floor, poller, rentals, validate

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


BOUNCE_COLUMNS = ("cutoff", "off_round", "hits", "random", "rise_hits",
                  "rise_random")
RISE_HORIZON = pd.Timedelta(hours=6)


def score_bounce(snapshots, events, cutoffs, k=20,
                 window_min=bounce.DEFAULT_WINDOW_MIN,
                 lookback=bounce.DEFAULT_LOOKBACK, horizon=RISE_HORIZON,
                 min_docks=detect.DEFAULT_MIN_DOCKS,
                 min_persist=detect.DEFAULT_MIN_PERSIST,
                 alpha=demand.DEFAULT_ALPHA):
    """Score the bounce-back ranking on the stations the round leaves out.

    At each cut-off: the dispatched round is built as `score_dispatch` builds
    it, and the bounce top-k is drawn from the round candidates not on it with
    at least one bounce. `hits` counts those holding a disabled bike, against
    `random` over the labelled off-round candidates. `rise_hits` counts those
    whose disabled count rises within `horizon` (validate.disabled_rises),
    against `rise_random`, the rising share of off-round candidates; both are NA
    when the horizon runs past the data, since a cut-short horizon reads as no
    rise. Only validate reads labels, and only it sees rows after the cut-off.
    """
    last_ts = snapshots["ts"].max() if not snapshots.empty else None
    rows = []
    for cutoff in cutoffs:
        seen, past, rates = _cutoff_data(snapshots, events, cutoff, alpha)
        if seen.empty:
            continue
        frame = detect.certainty_frame(
            seen, past, rates, weight_gap=1.0, persist_gap=min_docks)
        on_round = set(detect.dispatch_round(
            frame, min_persist=min_persist, min_docks=min_docks)["station_id"])
        off_ids = set(detect.round_candidates(frame)["station_id"]) - on_round
        scores = bounce.bounce_scores(seen, cutoff, lookback=lookback,
                                      window_min=window_min)
        top = scores[scores.index.isin(off_ids)
                     & (scores["bounces"] >= 1)].head(k).index.tolist()

        labels = validate.label_stations(seen)
        truth = dict(zip(labels["station_id"], labels["has_disabled"]))
        off_labels = labels[labels["station_id"].isin(off_ids)]

        rise_hits = rise_random = pd.NA
        if cutoff + horizon <= last_ts:
            rises = validate.disabled_rises(snapshots, cutoff, horizon)
            rises = rises[rises["station_id"].isin(off_ids)]
            rose = dict(zip(rises["station_id"], rises["rises"]))
            rise_hits = sum(bool(rose.get(s, False)) for s in top)
            rise_random = (float(rises["rises"].astype(bool).mean())
                           if not rises.empty else pd.NA)
        rows.append({
            "cutoff": cutoff,
            "off_round": len(top),
            "hits": sum(bool(truth.get(s, False)) for s in top),
            "random": validate.baseline_random(off_labels),
            "rise_hits": rise_hits,
            "rise_random": rise_random,
        })
    return pd.DataFrame(rows, columns=list(BOUNCE_COLUMNS))


OUTAGE_COLUMNS = ("cutoff", "picked", "hits", "random")
OUTAGE_HORIZON = pd.Timedelta(hours=1)


def _rates_at(seen, past, rates, alpha):
    """The staleness rate lookup as of a cut-off: "default" is the shipped
    estimate, "kaspi" the K2 one (>= 3 bikes, neighbour prior)."""
    if rates == "kaspi":
        return demand.kaspi_rates(past, seen, alpha=alpha)
    if rates == "default":
        return demand.rate_lookup(demand.estimate_rates(past, alpha=alpha))
    raise ValueError("rates must be 'default' or 'kaspi'")


def _open_by_staleness(ranked):
    """Renting, not dark stations ordered by staleness, ties by station_id."""
    open_rows = ranked[~detect.is_out_of_service(ranked)]
    return (open_rows.sort_values("station_id", kind="stable")
            .sort_values("staleness", ascending=False, kind="stable"))


def score_outage(snapshots, events, cutoffs, k=20, rates="default",
                 horizon=OUTAGE_HORIZON, alpha=demand.DEFAULT_ALPHA):
    """K4: the top k open stations by staleness, scored on whether they stop
    renting or go dark within `horizon` (validate.goes_out_of_service), against
    the share of all labelled open stations that do. A cut-off whose horizon
    runs past the data is skipped."""
    last_ts = snapshots["ts"].max() if not snapshots.empty else None
    rows = []
    for cutoff in cutoffs:
        if last_ts is None or cutoff + horizon > last_ts:
            continue
        seen = snapshots[snapshots["ts"] <= cutoff]
        if seen.empty:
            continue
        past = events[events["t_end"] <= cutoff]
        lookup = _rates_at(seen, past, rates, alpha)
        ranked = detect.rank_stations(seen, past, lookup, weight_gap=0.0)
        label = validate.goes_out_of_service(snapshots, cutoff, horizon)
        truth = dict(zip(label["station_id"], label["goes_out"]))
        ordered = _open_by_staleness(ranked)
        ordered = ordered[ordered["station_id"].isin(truth)]
        top = ordered["station_id"].head(k).tolist()
        population = label[label["station_id"].isin(ordered["station_id"])]
        rows.append({
            "cutoff": cutoff, "picked": len(top),
            "hits": sum(bool(truth[s]) for s in top),
            "random": (float(population["goes_out"].mean())
                       if not population.empty else float("nan")),
        })
    return pd.DataFrame(rows, columns=list(OUTAGE_COLUMNS))


METHOD_COLUMNS = ("cutoff", "method", "label", "picked", "hits", "random")
# Every way of choosing stations this project has tried, in the order the page
# shows them. The K2 and K3 rows are exploratory: 1-4 Oct chose and confirmed
# three things before they existed.
METHODS = (
    "gap only", "combined", "staleness", "staleness (K2 rates)",
    "floor (K3)", "bounce-backs",
)
LABELS = ("disabled now", "disabled off the round", "out of service within 1 h")


def _order(frame, column):
    return (frame.sort_values("station_id", kind="stable")
            .sort_values(column, ascending=False, kind="stable")["station_id"]
            .tolist())


def _method_orders(seen, past, cutoff, alpha):
    """Each method's stations as of `cutoff`, best first, plus the certainty
    frame the round is built from. Nothing here reads a label."""
    lookup = demand.rate_lookup(demand.estimate_rates(past, alpha=alpha))
    ranked = detect.rank_stations(seen, past, lookup, weight_gap=0.5)
    ranked = ranked.assign(
        _gap=_gap(ranked),
        _combined=0.5 * _gap(ranked) + 0.5 * ranked["staleness"] * ranked["suspect_bikes"])
    kaspi = detect.rank_stations(seen, past, demand.kaspi_rates(past, seen, alpha=alpha),
                                 weight_gap=0.0)
    by_type = {kind: demand.kaspi_rates(past, seen, bike_type=kind, alpha=alpha)
               for kind in floor.BIKE_TYPES}
    floors = floor.floor_scores(past, cutoff, by_type)
    bounces = bounce.bounce_scores(seen, cutoff, lookback=bounce.DEFAULT_LOOKBACK,
                                   window_min=bounce.DEFAULT_WINDOW_MIN)
    orders = {
        "gap only": _order(ranked, "_gap"),
        "combined": _order(ranked, "_combined"),
        "staleness": _order(ranked, "staleness"),
        "staleness (K2 rates)": _order(kaspi, "staleness"),
        "floor (K3)": floors.index[floors["expected_unusable"] > 0].tolist(),
        "bounce-backs": bounces.index[bounces["bounces"] >= 1].tolist(),
    }
    frame = detect.certainty_frame(seen, past, lookup, weight_gap=1.0,
                                   persist_gap=detect.DEFAULT_MIN_DOCKS)
    return orders, frame


def compare_methods(snapshots, events, cutoffs, k=20, horizon=OUTAGE_HORIZON,
                    alpha=demand.DEFAULT_ALPHA):
    """
    Every method on every label, one row per (cut-off, method, label).

    Each method picks its top k among the label's population, and `random` is
    that population's base rate, so a method and random always compete over
    the same stations:
      - "disabled now": open (renting, not dark) stations with a known
        disabled count at the cut-off;
      - "disabled off the round": the same, among round candidates that the
        dispatched round leaves out, which is where a second signal must earn
        its place;
      - "out of service within 1 h": open stations that stop renting or go dark
        within `horizon` (validate.goes_out_of_service); skipped at a cut-off
        whose horizon runs past the data.
    A method with fewer than k eligible stations (floor, bounce-backs) picks
    what it has; `picked` says how many.
    """
    last_ts = snapshots["ts"].max() if not snapshots.empty else None
    rows = []
    for cutoff in cutoffs:
        seen = snapshots[snapshots["ts"] <= cutoff]
        past = events[events["t_end"] <= cutoff]
        if seen.empty:
            continue
        orders, frame = _method_orders(seen, past, cutoff, alpha)
        open_ids = set(frame.loc[~detect.is_out_of_service(frame), "station_id"])
        on_round = set(detect.dispatch_round(
            frame, min_persist=detect.DEFAULT_MIN_PERSIST,
            min_docks=detect.DEFAULT_MIN_DOCKS)["station_id"])
        off_ids = set(detect.round_candidates(frame)["station_id"]) - on_round

        disabled = validate.label_stations(seen)
        disabled = dict(zip(disabled["station_id"], disabled["has_disabled"]))
        truths = {
            "disabled now": {s: v for s, v in disabled.items() if s in open_ids},
            "disabled off the round": {s: v for s, v in disabled.items()
                                       if s in off_ids},
        }
        if cutoff + horizon <= last_ts:
            out = validate.goes_out_of_service(snapshots, cutoff, horizon)
            truths["out of service within 1 h"] = dict(
                zip(out["station_id"], out["goes_out"]))
        for label in LABELS:
            truth = truths.get(label)
            if not truth:
                continue
            base = sum(bool(v) for v in truth.values()) / len(truth)
            for method in METHODS:
                top = [s for s in orders[method] if s in truth][:k]
                rows.append({"cutoff": cutoff, "method": method, "label": label,
                             "picked": len(top),
                             "hits": sum(bool(truth[s]) for s in top),
                             "random": base})
    return pd.DataFrame(rows, columns=list(METHOD_COLUMNS))


SUMMARY_COLUMNS = ("method", "label", "picked", "hits", "precision", "random",
                   "lift", "lift_low", "lift_high", "ahead", "checks")


def _poisson_interval(hits, level=0.95):
    """Exact (Garwood) interval on a Poisson count."""
    from scipy.stats import chi2

    tail = (1 - level) / 2
    low = 0.0 if hits == 0 else chi2.ppf(tail, 2 * hits) / 2
    return float(low), float(chi2.ppf(1 - tail, 2 * hits + 2) / 2)


def summarise_methods(table):
    """Pool each (method, label) over cut-offs: precision is pooled hits over
    pooled picks, random the picks-weighted base rate, and lift the hits over
    the hits random would expect from the same picks. `ahead` counts cut-offs
    where the method beat random; `checks` those where it picked anything.
    `lift_low`/`lift_high` are a 95% interval: the exact Poisson interval on
    the hits over the expected hits. Checks are not independent (a broken bike
    stays broken across several), so it is narrower than the truth."""
    rows = []
    for (method, label), group in table.groupby(["method", "label"], sort=False):
        used = group[group["picked"] > 0]
        picked, hits = int(used["picked"].sum()), int(used["hits"].sum())
        expected = float((used["picked"] * used["random"]).sum())
        low, high = _poisson_interval(hits)
        rows.append({
            "method": method, "label": label, "picked": picked, "hits": hits,
            "precision": hits / picked if picked else float("nan"),
            "random": expected / picked if picked else float("nan"),
            "lift": hits / expected if expected > 0 else float("nan"),
            "lift_low": low / expected if expected > 0 else float("nan"),
            "lift_high": high / expected if expected > 0 else float("nan"),
            "ahead": int((used["hits"] / used["picked"] > used["random"]).sum()),
            "checks": int(len(used)),
        })
    return pd.DataFrame(rows, columns=list(SUMMARY_COLUMNS))


def save_report(snapshots, events, directory=config.DATA_DIR, freq="3h",
                sweep_freq="6h", warmup=WARMUP, weights=SWEEP_WEIGHTS, k=20):
    """Write the tables the validation page reads; return their paths."""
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
        "methods": compare_methods(snapshots, events, grid, k=k),
    }
    paths = {}
    for name, table in tables.items():
        paths[name] = directory / f"backtest_{name}.parquet"
        table.to_parquet(paths[name], index=False)
    return paths


def _utc(value, default):
    if value is None:
        return default
    stamp = pd.Timestamp(value)
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp


def print_bounce(snapshots, events, args):
    """The bounce table for one configuration, with its pooled lifts."""
    first = snapshots["ts"].min() + WARMUP
    start = max(_utc(args.start, first), first)
    end = _utc(args.end, snapshots["ts"].max())
    out = score_bounce(snapshots, events, pd.date_range(start, end, freq="3h"),
                       k=args.k, window_min=args.window,
                       lookback=pd.Timedelta(args.lookback))
    print(out.to_string(index=False))
    picked = out["off_round"].sum()
    if not picked:
        print("\nno off-round station bounced")
        return
    precision = out["hits"].sum() / picked
    print(f"\npooled off-round: {out['hits'].sum()}/{picked} = {precision:.3f}"
          f" vs random {out['random'].mean():.3f}"
          f" -> lift {precision / out['random'].mean():.2f}")
    ahead = (out["hits"] / out["off_round"].where(out["off_round"] > 0)
             > out["random"]).sum()
    print(f"ahead of random at {ahead} of {len(out)} cut-offs")
    known = out.dropna(subset=["rise_hits", "rise_random"])
    if known["off_round"].sum():
        rate = known["rise_hits"].sum() / known["off_round"].sum()
        base = known["rise_random"].astype(float).mean()
        print(f"pooled rise: {known['rise_hits'].sum()}/{known['off_round'].sum()}"
              f" = {rate:.3f} vs random {base:.3f} -> lift {rate / base:.2f}"
              f" ({len(known)} cut-offs with a full horizon)")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--alpha", type=float, default=demand.DEFAULT_ALPHA)
    parser.add_argument("--freq", default="6h")
    parser.add_argument("-k", type=int, default=20)
    parser.add_argument("--save", action="store_true",
                        help="write the report the validation page reads")
    parser.add_argument("--bounce", action="store_true",
                        help="score bounce-backs off the dispatched round")
    parser.add_argument("--window", type=float, default=bounce.DEFAULT_WINDOW_MIN,
                        help="bounce window in minutes")
    parser.add_argument("--lookback", default="24h", help="e.g. 6h, 24h")
    parser.add_argument("--from", dest="start", help="first cut-off (ISO, UTC)")
    parser.add_argument("--to", dest="end", help="last cut-off (ISO, UTC)")
    args = parser.parse_args()

    snapshots = poller.load_snapshots("lyon")
    events = rentals.infer_events(snapshots)
    if args.bounce:
        print_bounce(snapshots, events, args)
        return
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
