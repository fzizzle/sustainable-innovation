"""Which arrondissement a point is in."""

import numpy as np
import pandas as pd
import pytest

from velib import geo

LANDMARKS = {
    "Louvre pyramid": (48.8611, 2.3358, 1),
    "Bourse": (48.8687, 2.3413, 2),
    "Musée Picasso": (48.8598, 2.3625, 3),
    "Hôtel de Ville": (48.8566, 2.3522, 4),
    "Panthéon": (48.8462, 2.3461, 5),
    "Saint-Sulpice": (48.8511, 2.3348, 6),
    "Tour Eiffel": (48.8584, 2.2945, 7),
    "Opéra Garnier": (48.8720, 2.3316, 9),
    "Gare de l'Est": (48.8768, 2.3592, 10),
    "Père Lachaise": (48.8614, 2.3933, 20),
}


def test_landmarks_fall_in_their_arrondissements():
    for name, (lat, lon, expected) in LANDMARKS.items():
        assert geo.arrondissement_of([lat], [lon])[0] == expected, name


def test_a_point_outside_paris_or_without_coordinates_is_outside():
    found = geo.arrondissement_of([48.8049, np.nan, 48.79892], [2.1204, 2.35, 2.45375])
    assert found.tolist() == [geo.OUTSIDE, geo.OUTSIDE, geo.OUTSIDE]


def test_it_takes_columns_and_keeps_their_order():
    frame = pd.DataFrame({"lat": [48.8611, 48.8462, 48.8566],
                          "lon": [2.3358, 2.3461, 2.3522]})
    assert geo.arrondissement_of(frame["lat"], frame["lon"]).tolist() == [1, 5, 4]
    assert geo.arrondissement_of([], []).tolist() == []


def test_labels_read_the_french_way():
    assert [geo.label(n) for n in (1, 2, 11, 20)] == ["1er", "2e", "11e", "20e"]
    assert geo.label(geo.OUTSIDE) == "Outside Paris"


def test_all_twenty_arrondissements_are_shipped():
    assert sorted(geo.boundaries()) == list(range(1, 21))


def test_a_walking_order_starts_at_the_first_stop_and_goes_to_the_nearest_next():
    """Four stops on a line, listed out of order: the walk starts at the first
    listed and then takes the nearest unvisited stop each time."""
    stops = pd.DataFrame({"name": ["B", "D", "A", "C"],
                          "lat": [48.860, 48.880, 48.850, 48.870],
                          "lon": [2.35, 2.35, 2.35, 2.35]})
    walk = geo.walking_order(stops)
    assert walk["name"].tolist() == ["B", "A", "C", "D"]
    assert walk["leg_m"].iloc[0] == 0
    assert walk["leg_m"].iloc[1] == pytest.approx(1112, rel=0.01)   # 0.01° of latitude


def test_a_walking_order_of_nothing_or_one_stop_is_itself():
    empty = pd.DataFrame({"lat": [], "lon": []})
    assert geo.walking_order(empty).empty
    one = pd.DataFrame({"lat": [48.86], "lon": [2.35]})
    assert geo.walking_order(one)["leg_m"].tolist() == [0]


def test_metres_between_two_points_is_the_great_circle_distance():
    # Hôtel de Ville to the Panthéon, about 1.2 km
    assert geo.metres(48.8566, 2.3522, 48.8462, 2.3461) == pytest.approx(1260, rel=0.03)
