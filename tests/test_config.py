import pytest

from deepl_i18n.core import (
    _backup_if_requested,
    apply_translations,
    build_settings,
    collect_missing_keys,
    get_target,
    remove_obsolete_keys,
)
from deepl_i18n.errors import ConfigError


def test_backup_creates_bak_only_when_requested(tmp_path):
    p = tmp_path / "de.json"
    p.write_text("{}", encoding="utf-8")
    _backup_if_requested(str(p), backup=True)
    assert (tmp_path / "de.json.bak").exists()

    p2 = tmp_path / "fr.json"
    p2.write_text("{}", encoding="utf-8")
    _backup_if_requested(str(p2), backup=False)
    assert not (tmp_path / "fr.json.bak").exists()


def test_defaults():
    s = build_settings({})
    assert s.source_lang == "EN"
    assert s.formality is None
    assert s.model_type is None
    assert s.glossary is None


def test_uppercases_langs():
    s = build_settings({"output_languages": ["de", "fr-x "]})
    assert s.output_languages == ["DE", "FR-X"]


def test_bad_output_languages():
    with pytest.raises(ConfigError):
        build_settings({"output_languages": []})


def test_bad_formality():
    with pytest.raises(ConfigError):
        build_settings({"formality": "super"})


def test_formality_per_language():
    from deepl_i18n.core import _formality_for

    s = build_settings({"formality": {"fr": "more", "de": "less"}})
    assert _formality_for(s, "FR") == "more"
    assert _formality_for(s, "DE") == "less"
    assert _formality_for(s, "IT") is None  # nicht angegeben


def test_formality_per_language_base_match():
    from deepl_i18n.core import _formality_for

    s = build_settings({"formality": {"EN": "more"}})
    assert _formality_for(s, "EN-US") == "more"  # Basis-Code trifft regionalen Code


def test_formality_global_still_works():
    from deepl_i18n.core import _formality_for

    s = build_settings({"formality": "less"})
    assert _formality_for(s, "FR") == "less"


def test_bad_formality_in_dict():
    with pytest.raises(ConfigError):
        build_settings({"formality": {"FR": "super"}})


def test_bad_regex():
    with pytest.raises(ConfigError):
        build_settings({"placeholder_pattern": "([a-z"})


def test_bad_model_type():
    with pytest.raises(ConfigError):
        build_settings({"model_type": "turbo"})


def test_bad_file_format():
    with pytest.raises(ConfigError):
        build_settings({"file_format": "bogus"})


def test_get_target_missing():
    with pytest.raises(ConfigError):
        get_target({"targets": {"a": {"input_path": "x", "output_dir": "y"}}}, "b")


def test_get_target_incomplete():
    with pytest.raises(ConfigError):
        get_target({"targets": {"a": {"input_path": "x"}}}, "a")


def test_remove_obsolete_keys():
    master = {"a": "x", "nested": {"b": "y"}}
    target = {"a": "A", "obsolete": "Z", "nested": {"b": "B", "gone": "Q"}}
    assert remove_obsolete_keys(master, target) == {"a": "A", "nested": {"b": "B"}}


def test_collect_missing_keys():
    master = {"a": "x", "b": "y", "nested": {"c": "z"}}
    target = {"a": "A", "nested": {}}
    missing = collect_missing_keys(master, target)
    keys = {k for k, _ in missing}
    assert keys == {"b", "nested.c"}


def test_collect_missing_keys_override():
    master = {"a": "x", "b": "y"}
    target = {"a": "A", "b": "B"}
    assert collect_missing_keys(master, target) == []
    over = {k for k, _ in collect_missing_keys(master, target, override=True)}
    assert over == {"a", "b"}


def test_apply_translations_keeps_existing_by_default():
    master = {"a": "x", "b": "y"}
    target = {"a": "A", "b": "B"}
    assert apply_translations(master, target, {"a": "NEW"}) == {"a": "A", "b": "B"}


def test_apply_translations_override():
    master = {"a": "x", "b": "y"}
    target = {"a": "A", "b": "B"}
    # override: uebersetzte Keys ueberschreiben, sonst Fallback auf Bestehendes
    assert apply_translations(master, target, {"a": "NEW"}, override=True) == {"a": "NEW", "b": "B"}
