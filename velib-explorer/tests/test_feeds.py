import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from velib import feeds

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 9, 29, 12, 0, tzinfo=timezone.utc)


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_schema_is_the_agreed_column_order():
    assert feeds.SNAPSHOT_COLUMNS[:4] == ("ts", "city", "station_id", "station_name")
    assert "disabled_bikes" in feeds.SNAPSHOT_COLUMNS
    assert "last_reported" in feeds.SNAPSHOT_COLUMNS


def test_paris_parses_to_the_common_schema():
    df = feeds.parse_paris(load("paris_information.json"),
                           load("paris_status.json"), NOW)
    assert list(df.columns) == list(feeds.SNAPSHOT_COLUMNS)
    assert (df["city"] == "paris").all()
    assert (df["ts"] == pd.Timestamp(NOW)).all()
    assert df["station_id"].map(type).eq(str).all(), "ids must be strings in both cities"
    assert len(df) > 0


def test_paris_has_no_disabled_labels():
    """Velib publishes none. They must be null, not zero, or Paris would look perfect."""
    df = feeds.parse_paris(load("paris_information.json"),
                           load("paris_status.json"), NOW)
    assert df["disabled_bikes"].isna().all()
    assert df["disabled_docks"].isna().all()


def test_paris_unpacks_the_type_split():
    df = feeds.parse_paris(load("paris_information.json"),
                           load("paris_status.json"), NOW)
    both = df[df["mechanical"].notna() & df["ebike"].notna()]
    assert len(both) > 0
    # the published total is authoritative, but where the split is present it agrees
    consistent = both[both["mechanical"] + both["ebike"] == both["bikes"]]
    assert len(consistent) > 0


def test_paris_converts_epoch_last_reported():
    df = feeds.parse_paris(load("paris_information.json"),
                           load("paris_status.json"), NOW)
    assert str(df["last_reported"].dtype).startswith("datetime64")
    assert df["last_reported"].dt.tz is not None


def test_lyon_parses_to_the_common_schema():
    df = feeds.parse_lyon(load("lyon_information.json"),
                          load("lyon_status.json"), NOW)
    assert list(df.columns) == list(feeds.SNAPSHOT_COLUMNS)
    assert (df["city"] == "lyon").all()
    assert len(df) > 0


def test_lyon_carries_the_disabled_labels():
    df = feeds.parse_lyon(load("lyon_information.json"),
                          load("lyon_status.json"), NOW)
    assert df["disabled_bikes"].notna().any(), "Lyon is the labelled set"
    assert (df["disabled_bikes"].dropna() >= 0).all()


def test_lyon_maps_electrical_to_ebike():
    """Lyon says 'electrical', Paris says 'ebike'. One name downstream."""
    df = feeds.parse_lyon(load("lyon_information.json"),
                          load("lyon_status.json"), NOW)
    assert "ebike" in df.columns
    assert df["ebike"].notna().any()


def test_lyon_flattens_the_localised_name():
    """Lyon names arrive as [{'text':..,'language':..}], not a string."""
    df = feeds.parse_lyon(load("lyon_information.json"),
                          load("lyon_status.json"), NOW)
    assert df["station_name"].map(type).eq(str).all()
    assert df["station_name"].str.len().gt(0).any()


def test_lyon_parses_iso_last_reported():
    df = feeds.parse_lyon(load("lyon_information.json"),
                          load("lyon_status.json"), NOW)
    assert str(df["last_reported"].dtype).startswith("datetime64")
    assert df["last_reported"].dt.tz is not None


def test_absurd_last_reported_becomes_null():
    """One Paris station reports a sentinel timestamp ~2.9M minutes old."""
    status = load("paris_status.json")
    status["data"]["stations"][0]["last_reported"] = 0
    df = feeds.parse_paris(load("paris_information.json"), status, NOW)
    assert df["last_reported"].isna().any()


def test_station_missing_from_information_is_dropped():
    info = load("paris_information.json")
    dropped = info["data"]["stations"].pop(0)
    df = feeds.parse_paris(info, load("paris_status.json"), NOW)
    code = str(dropped.get("stationCode"))
    assert code not in set(df["station_id"])


def test_both_cities_are_registered():
    assert set(feeds.CITIES) == {"paris", "lyon"}
