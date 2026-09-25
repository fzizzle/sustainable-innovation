from velib.naming import normalize_name


def test_lowercases_and_strips():
    assert normalize_name("  Mairie du 12ème  ") == "mairie du 12eme"


def test_strips_accents():
    assert normalize_name("Hôpital Mondor") == "hopital mondor"
    assert normalize_name("Pyrénées - Ménilmontant") == "pyrenees - menilmontant"


def test_normalises_apostrophes():
    assert normalize_name("Hôtel de Ville d’Argenteuil") == \
        normalize_name("Hôtel de Ville d'Argenteuil")


def test_normalises_dash_spacing_and_kind():
    assert normalize_name("Benjamin Godard-Victor Hugo") == \
        normalize_name("Benjamin Godard - Victor Hugo")
    assert normalize_name("Gambetta – Tourelles") == "gambetta - tourelles"


def test_collapses_internal_whitespace():
    assert normalize_name("Gare  du   Nord") == "gare du nord"


def test_handles_none_and_empty():
    assert normalize_name(None) == ""
    assert normalize_name("") == ""


def test_is_idempotent():
    once = normalize_name("Saint-Mandé — Docteur Arnold Netter")
    assert normalize_name(once) == once
