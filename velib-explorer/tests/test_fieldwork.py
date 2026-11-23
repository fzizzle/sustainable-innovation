import io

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
        "flagged": [i < 10 for i in range(n)],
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


def test_controls_never_include_closed_or_dark_stations():
    frame = ranked(12)
    # Top 3 are S000..S002; after that only S003, S004, S005 are in service.
    frame.loc[6:7, "flags"] = "not_renting"
    frame.loc[8:9, "flags"] = "dark"
    frame.loc[10:11, "flags"] = "not_renting,dark"

    _, key = fieldwork.build_walk(frame, n_top=3, n_control=6, seed=1)
    controls = set(key.loc[key["group"] == "control", "station_id"])
    assert controls == {"S003", "S004", "S005"}


def test_both_files_carry_the_walk_id():
    assert fieldwork.SHEET_COLUMNS[0] == "walk"
    assert fieldwork.KEY_COLUMNS[0] == "walk"
    assert "flagged" in fieldwork.KEY_COLUMNS
    assert "flagged" not in fieldwork.SHEET_COLUMNS

    walk_id = "paris-20261122-1800-s1"
    sheet, key = fieldwork.build_walk(ranked(), n_top=5, n_control=5, seed=1, walk=walk_id)
    assert list(sheet.columns) == list(fieldwork.SHEET_COLUMNS)
    assert list(key.columns) == list(fieldwork.KEY_COLUMNS)
    assert (sheet["walk"] == walk_id).all()
    assert (key["walk"] == walk_id).all()


def test_scoring_refuses_a_key_from_another_walk():
    sheet_a, _ = fieldwork.build_walk(
        ranked(), n_top=3, n_control=3, seed=1, walk="paris-20261122-1800-s1",
    )
    _, key_b = fieldwork.build_walk(
        ranked(), n_top=3, n_control=3, seed=1, walk="paris-20261122-1805-s1",
    )
    sheet_a["fault_found"] = "1"
    with pytest.raises(ValueError, match="walk"):
        fieldwork.score_walk(sheet_a, key_b)

    # Missing required columns and unknown walk_ids are also rejected.
    with pytest.raises(ValueError, match="walk_id"):
        fieldwork.score_walk(sheet_a.drop(columns=["walk_id"]), key_b)
    with pytest.raises(ValueError, match="fault_found"):
        fieldwork.score_walk(sheet_a.drop(columns=["fault_found"]), key_b)

    bad_id = sheet_a.copy()
    bad_id["walk"] = "paris-20261122-1805-s1"
    bad_id.loc[0, "walk_id"] = "W99"
    with pytest.raises(ValueError, match="W99"):
        fieldwork.score_walk(bad_id, key_b)


def test_scoring_refuses_a_sheet_whose_stations_do_not_match_the_key():
    sheet, key = fieldwork.build_walk(ranked(), n_top=3, n_control=3, seed=1)
    sheet["fault_found"] = "1"
    sheet.loc[0, "station_code"] = "WRONG_STATION"
    with pytest.raises(ValueError, match="station"):
        fieldwork.score_walk(sheet, key)


def test_scoring_reads_spreadsheet_style_verdicts():
    sheet, key = fieldwork.build_walk(
        ranked(), n_top=3, n_control=2, seed=1, walk="paris-20261122-1800-s1",
    )
    sheet["fault_found"] = ["1.0", "TRUE", "oui", "no", ""]
    # Simulate Excel/LibreOffice round-trip with UTF-8 BOM on the header.
    bom_csv = b"\xef\xbb\xbf" + sheet.to_csv(index=False).encode("utf-8")
    reloaded_sheet = pd.read_csv(io.BytesIO(bom_csv), encoding="utf-8-sig", dtype=str)
    reloaded_key = pd.read_csv(
        io.BytesIO(key.to_csv(index=False).encode("utf-8")),
        encoding="utf-8-sig",
        dtype=str,
    )
    out = fieldwork.score_walk(reloaded_sheet, reloaded_key)
    assert out["n_top"] + out["n_control"] == 4
    expected_by_id = dict(zip(sheet["walk_id"], [1.0, 1.0, 1.0, 0.0, None]))
    groups = dict(zip(key["walk_id"], key["group"]))
    top_vals = [v for w, v in expected_by_id.items() if v is not None and groups[w] == "top"]
    ctrl_vals = [v for w, v in expected_by_id.items() if v is not None and groups[w] == "control"]
    assert out["n_top"] == len(top_vals)
    assert out["n_control"] == len(ctrl_vals)
    assert out["top_hit_rate"] == pytest.approx(sum(top_vals) / len(top_vals))
    assert out["control_hit_rate"] == pytest.approx(sum(ctrl_vals) / len(ctrl_vals))


def test_scoring_counts_a_station_once_however_many_bikes_were_logged():
    sheet, key = fieldwork.build_walk(ranked(), n_top=1, n_control=0, seed=1)
    assert sheet["walk_id"].tolist() == ["W01"]
    two_bikes = pd.concat([sheet, sheet], ignore_index=True)
    two_bikes["fault_found"] = [1, 0]
    out = fieldwork.score_walk(two_bikes, key)
    assert out["n_top"] == 1
    assert out["top_hit_rate"] == pytest.approx(1.0)


def test_scoring_refuses_an_unreadable_verdict():
    sheet, key = fieldwork.build_walk(ranked(), n_top=2, n_control=2, seed=1)
    sheet["fault_found"] = ["1", "maybe", "0", ""]
    with pytest.raises(ValueError, match="maybe"):
        fieldwork.score_walk(sheet, key)

    sheet["fault_found"] = ["1", "2", "0", ""]
    with pytest.raises(ValueError, match="'2'"):
        fieldwork.score_walk(sheet, key)


def test_a_short_round_is_topped_up_and_marked():
    frame = ranked(15)
    frame["flagged"] = [i < 3 for i in range(15)]
    _, key = fieldwork.build_walk(frame, n_top=5, n_control=5, seed=1)
    top = key[key["group"] == "top"]
    assert len(top) == 5
    assert int(top["flagged"].sum()) == 3
    assert set(top.loc[top["flagged"], "station_id"]) == {"S000", "S001", "S002"}
    assert set(top.loc[~top["flagged"], "station_id"]) == {"S003", "S004"}

    # If the flagged column is absent, build_walk defaults it to False.
    _, key_no_flag = fieldwork.build_walk(
        frame.drop(columns=["flagged"]), n_top=5, n_control=5, seed=1,
    )
    assert (~key_no_flag["flagged"]).all()


def test_scoring_allows_blank_station_code_only_on_extra_bike_rows():
    sheet, key = fieldwork.build_walk(ranked(), n_top=2, n_control=1, seed=1)
    sheet["fault_found"] = ["1", "0", "0"]

    # An extra bike row for W01 with a blank station_code passes when W01's
    # primary row carries the matching station_code.
    extra = sheet.iloc[[0]].copy()
    extra["station_code"] = ""
    extra["fault_found"] = "0"
    out = fieldwork.score_walk(pd.concat([sheet, extra], ignore_index=True), key)
    assert out["n_top"] == 2
    assert out["n_control"] == 1

    # A sole row with a blank station_code is rejected.
    one_blank = sheet.copy()
    one_blank.loc[0, "station_code"] = ""
    with pytest.raises(ValueError, match="station_code"):
        fieldwork.score_walk(one_blank, key)

    # An all-blank station_code column is rejected.
    all_blank = sheet.copy()
    all_blank["station_code"] = ""
    with pytest.raises(ValueError, match="station_code"):
        fieldwork.score_walk(all_blank, key)


def test_scoring_ignores_colliding_station_id_and_group_columns_in_sheet():
    sheet, key = fieldwork.build_walk(ranked(), n_top=2, n_control=2, seed=1)
    groups = dict(zip(key["walk_id"], key["group"]))
    sheet["fault_found"] = ["1" if groups[w] == "top" else "0" for w in sheet["walk_id"]]

    # An extra `station_id` column on the sheet must not shadow the key's
    # station_id and skip the station_code check.
    bad_station = sheet.copy()
    bad_station["station_id"] = "S999"
    bad_station.loc[0, "station_code"] = "WRONG_STATION"
    with pytest.raises(ValueError, match="station"):
        fieldwork.score_walk(bad_station, key)

    # An extra `group` column on the sheet must not cause a KeyError or override
    # the key's group assignments.
    with_group = sheet.copy()
    with_group["group"] = "control"
    out = fieldwork.score_walk(with_group, key)
    assert out["n_top"] == 2
    assert out["n_control"] == 2
    assert out["top_hit_rate"] == pytest.approx(1.0)
    assert out["control_hit_rate"] == pytest.approx(0.0)


def test_scoring_matches_float_string_station_codes_from_spreadsheets():
    frame = ranked(4)
    frame["station_id"] = ["2012", "6026", "10013", "01001"]
    sheet, key = fieldwork.build_walk(frame, n_top=2, n_control=2, seed=1)
    groups = dict(zip(key["walk_id"], key["group"]))
    sheet["fault_found"] = ["1" if groups[w] == "top" else "0" for w in sheet["walk_id"]]
    # Spreadsheets frequently export integer station codes as "2012.0" strings,
    # and the upload page reads CSVs with dtype=str.
    sheet["station_code"] = [
        f"{code}.0" if code == "2012" else f" {code}.00 " if code == "6026" else code
        for code in sheet["station_code"]
    ]
    reloaded_sheet = pd.read_csv(
        io.BytesIO(sheet.to_csv(index=False).encode("utf-8")), dtype=str,
    )
    reloaded_key = pd.read_csv(
        io.BytesIO(key.to_csv(index=False).encode("utf-8")), dtype=str,
    )
    out = fieldwork.score_walk(reloaded_sheet, reloaded_key)
    assert out["n_top"] == 2
    assert out["n_control"] == 2
    assert out["top_hit_rate"] == pytest.approx(1.0)
    assert out["control_hit_rate"] == pytest.approx(0.0)
    assert fieldwork._norm_id("2012.0") == "2012"
    assert fieldwork._norm_id("01001") == "01001"
    assert fieldwork._norm_id("2012.5") == "2012.5"


# --- K1: Kaspi-type signals on the blind walk --------------------------------

def kaspi_groups():
    base = ranked()
    # Staleness picks the bottom of the round first; floor overlaps the top.
    stale = base.iloc[::-1].reset_index(drop=True)
    floor = base.iloc[[0, 1, 20, 21, 22, 23, 24]].reset_index(drop=True)
    return {"staleness": stale, "floor": floor}


def test_extra_groups_take_their_own_top_stations_off_the_round():
    sheet, key = fieldwork.build_walk(ranked(), n_top=10, n_control=10, seed=1,
                                      extra=kaspi_groups(), n_extra=5)
    counts = key["group"].value_counts().to_dict()
    assert counts == {"top": 10, "staleness": 5, "floor": 5, "control": 10}
    assert key["station_id"].is_unique, "no station is walked twice"
    assert set(key.loc[key["group"] == "staleness", "station_id"]) == {
        "S039", "S038", "S037", "S036", "S035"}
    assert set(key.loc[key["group"] == "floor", "station_id"]) == {
        "S020", "S021", "S022", "S023", "S024"}
    assert len(sheet) == 30


def test_the_sheet_records_each_fault_and_whether_the_app_showed_the_bike():
    sheet, _ = fieldwork.build_walk(ranked(), seed=1, extra=kaspi_groups())
    assert {"fault_type", "shown_available"} <= set(sheet.columns)
    assert "group" not in sheet.columns


def test_each_group_is_scored_against_the_controls():
    _, key = fieldwork.build_walk(ranked(), n_top=2, n_control=2, seed=1,
                                  extra=kaspi_groups(), n_extra=2)
    groups = key.set_index("walk_id")["group"].to_dict()
    results = key[["walk_id"]].copy()
    hit = {"top": 1, "staleness": 1, "floor": 0, "control": 0}
    results["fault_found"] = [hit[groups[w]] for w in results["walk_id"]]
    out = fieldwork.score_walk(results, key)
    assert out["groups"]["staleness"]["hit_rate"] == pytest.approx(1.0)
    assert out["groups"]["floor"]["hit_rate"] == pytest.approx(0.0)
    assert out["groups"]["control"]["n"] == 2
    assert out["n_top"] == 2


def test_lift_is_against_the_control_rate():
    _, key = fieldwork.build_walk(ranked(), n_top=2, n_control=4, seed=1,
                                  extra=kaspi_groups(), n_extra=2)
    groups = key.set_index("walk_id")["group"].to_dict()
    seen = {"control": 0}
    rows = []
    for w in key["walk_id"]:
        g = groups[w]
        if g == "control":
            seen["control"] += 1
            rows.append(1 if seen["control"] == 1 else 0)   # 1 of 4 controls
        else:
            rows.append(1)
    results = key[["walk_id"]].assign(fault_found=rows)
    out = fieldwork.score_walk(results, key)
    assert out["groups"]["floor"]["lift"] == pytest.approx(4.0)


def test_broken_bikes_the_feed_still_showed_are_counted():
    """The blind spot: neither Lyon's label nor the dock gap can see a broken
    bike the feed still counts as available."""
    _, key = fieldwork.build_walk(ranked(), n_top=2, n_control=2, seed=1,
                                  extra=kaspi_groups(), n_extra=2)
    rows = []
    for w, g in zip(key["walk_id"], key["group"]):
        rows.append({"walk_id": w, "fault_found": "yes", "shown_available": "yes",
                     "_g": g})
        rows.append({"walk_id": w, "fault_found": "no", "shown_available": "yes",
                     "_g": g})
    rows.append({"walk_id": key["walk_id"].iloc[0], "fault_found": "yes",
                 "shown_available": "no", "_g": ""})
    out = fieldwork.score_walk(pd.DataFrame(rows).drop(columns="_g"), key)
    assert out["blind_spot"] == len(key)
    assert sum(g["blind_spot"] for g in out["groups"].values()) == len(key)


def test_kaspi_groups_never_take_a_station_on_the_round():
    """K1 tests the blind spot the gap misses, so a flagged station is never in
    a Kaspi group, even one past the top group."""
    _, key = fieldwork.build_walk(ranked(), n_top=5, n_control=5, seed=1,
                                  extra={"staleness": ranked()}, n_extra=3)
    assert set(key.loc[key["group"] == "staleness", "station_id"]) == {
        "S010", "S011", "S012"}
