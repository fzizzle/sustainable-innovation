import pytest

from velib.ui import default_min_obs


def test_floor_scales_with_the_length_of_the_dataset():
    assert default_min_obs(4227) == 1056   # Dec 2025: a quarter of 15 days
    assert default_min_obs(7866) == 1966   # 2020-21 archive


def test_short_dataset_keeps_a_usable_floor():
    """
    The live log had 4 snapshots. A fixed floor of 1000 left 0 of 1,440 stations
    visible, making the whole dataset look empty.
    """
    assert default_min_obs(4) == 1
    assert default_min_obs(40) == 10


def test_empty_dataset_does_not_crash():
    assert default_min_obs(0) == 0


def test_coverage_is_a_share_of_the_period():
    from velib.ui import coverage_pct
    assert coverage_pct(4227, 4227) == 100.0
    assert coverage_pct(1056, 4227) == pytest.approx(24.98, abs=0.01)
    assert coverage_pct(3, 4227) == pytest.approx(0.07, abs=0.01)


def test_coverage_handles_an_empty_dataset():
    import math
    from velib.ui import coverage_pct
    assert math.isnan(coverage_pct(0, 0))
