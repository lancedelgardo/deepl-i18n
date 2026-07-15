import json

from deepl_i18n.core import build_settings, check_translations


def _write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def test_check_detects_missing_and_corruption(tmp_path):
    _write(tmp_path / "en.json", {"greet": "Hi {{n}}", "bye": "B", "extra": "E"})
    _write(tmp_path / "de.json", {"greet": "Hallo x{{n}}y", "bye": "T"})
    s = build_settings({"source_lang": "EN", "output_languages": ["DE"]})
    issues = check_translations(str(tmp_path / "en.json"), str(tmp_path), s)
    assert any("missing/empty" in i for i in issues)
    assert any("greet" in i for i in issues)


def test_check_clean(tmp_path):
    _write(tmp_path / "en.json", {"a": "Hi {{n}}"})
    _write(tmp_path / "de.json", {"a": "Hallo {{n}}"})
    s = build_settings({"source_lang": "EN", "output_languages": ["DE"]})
    assert check_translations(str(tmp_path / "en.json"), str(tmp_path), s) == []


def test_check_missing_file(tmp_path):
    _write(tmp_path / "en.json", {"a": "Hi"})
    s = build_settings({"source_lang": "EN", "output_languages": ["DE"]})
    issues = check_translations(str(tmp_path / "en.json"), str(tmp_path), s)
    assert any("file missing" in i for i in issues)
