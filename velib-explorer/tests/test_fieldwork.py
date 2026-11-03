import pandas as pd
import pytest

from velib import fieldwork


def ranked(n=40):
    return pd.DataFrame({
        "station_id": [f"S{i:03d}" for i in range(n)],
        "city": "paris",
        "station_name": [f"Station {i}" for i in range(n)],
        "lat": [48.85 + i / 1000 for i in range(n)],
        "lon": [2.34 + i / 1000 for i in range(n)],
        "bikes": [10] * n,
        "capacity": [20] * n,
        "gap": list(range(n, 0, -1)),
        "idle_minutes": [30.0] * n,
        "staleness": [0.5] * n,
        "gap_score": [0.5] * n,
        "score": [float(n - i) for i in range(n)],
        "suspect_bikes": [10.0] * n,
        "flags": [""] * n,
    })


def test_walk_has_the_requested_number_of_each_group():
    sheet, key = fieldwork.build_walk(ranked(), n_top=10, n_control=10, seed=1)
    assert len(sheet) == 20
    assert (key["group"] == "top").sum() == 10
    assert (key["group"] == "control").sum() == 10


def test_the_field_sheet_does_not_reveal_the_group():
    """
    Blinding is the point. A walker who knows which stations are ranked will look
    harder at them and manufacture the result the test is meant to earn.
    """
    sheet, key = fieldwork.build_walk(ranked(), seed=1)
    leaks = {"group", "score", "gap", "staleness", "gap_score", "rank",
             "suspect_bikes", "idle_minutes"}
    assert not (leaks & set(sheet.columns)), f"sheet leaks: {leaks & set(sheet.columns)}"


def test_the_key_retains_the_pre_walk_values():
    """The vault protocol wants gap and score recorded before leaving; they live
    here rather than on the sheet."""
    sheet, key = fieldwork.build_walk(ranked(), seed=1)
    for column in ("walk_id", "station_id", "group", "score", "gap"):
        assert column in key.columns


def test_the_sheet_carries_the_vault_shared_sheet_columns():
    sheet, _ = fieldwork.build_walk(ranked(), seed=1)
    for column in ("station_code", "time", "bike_number", "type",
                   "saddle_reversed", "rentable", "fault_found",
                   "wheel_damage_front", "wheel_damage_rear", "photo_link"):
        assert column in sheet.columns


def test_controls_are_never_drawn_from_the_top_group():
    sheet, key = fieldwork.build_walk(ranked(), n_top=10, n_control=10, seed=3)
    top = set(key[key["group"] == "top"]["station_id"])
    control = set(key[key["group"] == "control"]["station_id"])
    assert not (top & control)


def test_the_top_group_really_is_the_highest_scoring():
    _, key = fieldwork.build_walk(ranked(), n_top=5, n_control=5, seed=1)
    top = key[key["group"] == "top"]
    assert set(top["station_id"]) == {f"S{i:03d}" for i in range(5)}


def test_the_sheet_order_is_shuffled_not_by_rank():
    """If the sheet is in score order the blinding is cosmetic."""
    sheet, key = fieldwork.build_walk(ranked(), n_top=10, n_control=10, seed=7)
    order = sheet["walk_id"].tolist()
    lookup = key.set_index("walk_id")["group"].to_dict()
    groups = [lookup[w] for w in order]
    assert groups != sorted(groups, key=lambda g: g != "top"), "still grouped by rank"


def test_zero_controls_produces_zero_controls():
    """A falsy `take` (0) must not fall through to "take the whole remainder"."""
    sheet, key = fieldwork.build_walk(ranked(), n_top=10, n_control=0, seed=1)
    assert (key["group"] == "control").sum() == 0
    assert (key["group"] == "top").sum() == 10
    assert len(sheet) == 10


def test_small_ranked_frame_does_not_raise():
    """Fewer stations than n_top + n_control should shrink the groups, not crash."""
    sheet, key = fieldwork.build_walk(ranked(n=8), n_top=10, n_control=10, seed=1)
    assert len(key) == 8
    assert (key["group"] == "top").sum() == 8
    assert (key["group"] == "control").sum() == 0
    assert len(sheet) == 8


def test_the_walk_is_reproducible_for_a_seed():
    a, _ = fieldwork.build_walk(ranked(), seed=42)
    b, _ = fieldwork.build_walk(ranked(), seed=42)
    pd.testing.assert_frame_equal(a, b)


def test_scoring_computes_hit_rate_per_group():
    _, key = fieldwork.build_walk(ranked(), n_top=2, n_control=2, seed=1)
    results = key[["walk_id"]].copy()
    groups = key.set_index("walk_id")["group"].to_dict()
    # both top stations faulty, neither control faulty
    results["fault_found"] = [1 if groups[w] == "top" else 0
                              for w in results["walk_id"]]
    out = fieldwork.score_walk(results, key)
    assert out["top_hit_rate"] == pytest.approx(1.0)
    assert out["control_hit_rate"] == pytest.approx(0.0)
    assert out["difference"] == pytest.approx(1.0)


def test_scoring_a_null_result_reports_no_difference():
    """The detector being useless must be expressible, not a crash."""
    _, key = fieldwork.build_walk(ranked(), n_top=4, n_control=4, seed=1)
    results = key[["walk_id"]].copy()
    results["fault_found"] = [1, 0, 1, 0, 1, 0, 1, 0]
    out = fieldwork.score_walk(results, key)
    assert out["difference"] == pytest.approx(
        out["top_hit_rate"] - out["control_hit_rate"])
    assert out["n_top"] == 4 and out["n_control"] == 4


def test_scoring_ignores_rows_with_no_verdict():
    _, key = fieldwork.build_walk(ranked(), n_top=2, n_control=2, seed=1)
    results = key[["walk_id"]].copy()
    results["fault_found"] = [1, None, 0, None]
    out = fieldwork.score_walk(results, key)
    assert out["n_top"] + out["n_control"] == 2, "unvisited stations are not zeros"


def test_the_walk_keeps_the_ranking_order_it_is_given():
    """rank_stations already orders the round (out-of-service stations last);
    re-sorting on score here would undo that."""
    frame = ranked(6)
    frame.loc[0, "score"] = -1.0             # first by ranking, lowest score
    _, key = fieldwork.build_walk(frame, n_top=1, n_control=0, seed=0)
    assert key.loc[key["group"] == "top", "station_id"].tolist() == ["S000"]
