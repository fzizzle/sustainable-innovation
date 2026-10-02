"""Which arrondissement a point is in."""

import numpy as np
import pandas as pd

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
