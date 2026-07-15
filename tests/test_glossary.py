import json

import pytest

from deepl_i18n.core import build_glossary_entries, load_glossary_file
from deepl_i18n.errors import ConfigError


def _write(tmp_path, data):
    p = tmp_path / "g.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return str(p)


def test_load_and_entries(tmp_path):
    path = _write(tmp_path, {"doNotTranslate": ["Brand"], "terms": {"Turnier": {"fr": "tournoi"}}})
    g = load_glossary_file(path)
    assert g["doNotTranslate"] == ["Brand"]
    assert build_glossary_entries(g, "FR") == {"Brand": "Brand", "Turnier": "tournoi"}
    assert build_glossary_entries(g, "DE") == {"Brand": "Brand"}


def test_base_lang_match(tmp_path):
    path = _write(tmp_path, {"terms": {"X": {"EN": "Y"}}})
    g = load_glossary_file(path)
    # EN-US soll den Basis-Code EN treffen
    assert build_glossary_entries(g, "EN-US") == {"X": "Y"}


def test_terms_override_do_not_translate(tmp_path):
    path = _write(tmp_path, {"doNotTranslate": ["X"], "terms": {"X": {"FR": "Y"}}})
    g = load_glossary_file(path)
    assert build_glossary_entries(g, "FR") == {"X": "Y"}


def test_bad_do_not_translate(tmp_path):
    path = _write(tmp_path, {"doNotTranslate": "nope"})
    with pytest.raises(ConfigError):
        load_glossary_file(path)


def test_bad_terms(tmp_path):
    path = _write(tmp_path, {"terms": {"X": "not-a-dict"}})
    with pytest.raises(ConfigError):
        load_glossary_file(path)


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError):
        load_glossary_file(str(tmp_path / "does-not-exist.json"))


def test_load_glossary_csv(tmp_path):
    p = tmp_path / "g.csv"
    p.write_text("term,FR,ES\nTurnier,tournoi,torneo\nBeerpongMe,,\n", encoding="utf-8")
    g = load_glossary_file(str(p))
    assert g["terms"] == {"Turnier": {"FR": "tournoi", "ES": "torneo"}}
    assert g["doNotTranslate"] == ["BeerpongMe"]  # leere Sprachzellen -> verbatim
    assert build_glossary_entries(g, "FR") == {"BeerpongMe": "BeerpongMe", "Turnier": "tournoi"}


def test_load_glossary_tsv(tmp_path):
    p = tmp_path / "g.tsv"
    p.write_text("term\tDE\nCup\tBecher\n", encoding="utf-8")
    g = load_glossary_file(str(p))
    assert g["terms"] == {"Cup": {"DE": "Becher"}}


def test_glossary_csv_bad_header(tmp_path):
    p = tmp_path / "g.csv"
    p.write_text("wrong,FR\nX,y\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_glossary_file(str(p))
