"""End-to-end-Test von run() (sequenziell + parallel) mit Fake-DeepL — offline."""

import json

import deepl_i18n.core as core
from deepl_i18n.core import build_settings


class _Char:
    valid = True
    count = 100
    limit = 500_000


class _Usage:
    character = _Char()


class _Result:
    def __init__(self, text):
        self.text = text
        self.billed_characters = len(text)
        self.detected_source_lang = "DE"


class FakeTranslator:
    """Echot den (maskierten) Text zurueck -> Platzhalter bleiben erhalten."""

    def __init__(self, key=None):
        pass

    def translate_text(self, text, **kwargs):
        if isinstance(text, list):
            return [_Result(t) for t in text]
        return _Result(text)

    def get_usage(self):
        return _Usage()


def _setup(tmp_path, monkeypatch):
    (tmp_path / "en.json").write_text(json.dumps({"a": "Hi {{n}}", "b": "Bye"}), encoding="utf-8")
    monkeypatch.setattr(core, "load_api_key", lambda: "key")
    monkeypatch.setattr(core.deepl, "DeepLClient", FakeTranslator)
    monkeypatch.setattr(
        core,
        "load_supported_languages",
        lambda t, p: {"FR": {"supports_formality": True}, "ES": {"supports_formality": True}},
    )


def _run_and_read(tmp_path, parallel):
    s = build_settings({"source_lang": "DE", "output_languages": ["FR", "ES"]})
    rc = core.run(str(tmp_path / "en.json"), str(tmp_path), s, parallel=parallel)
    fr = json.loads((tmp_path / "fr.json").read_text(encoding="utf-8"))
    es = json.loads((tmp_path / "es.json").read_text(encoding="utf-8"))
    return rc, fr, es


def test_run_sequential(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    rc, fr, es = _run_and_read(tmp_path, parallel=1)
    assert rc == 0
    assert fr == {"a": "Hi {{n}}", "b": "Bye"}
    assert es == {"a": "Hi {{n}}", "b": "Bye"}


def test_run_parallel_same_result(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    rc, fr, es = _run_and_read(tmp_path, parallel=4)
    assert rc == 0
    assert fr == {"a": "Hi {{n}}", "b": "Bye"}
    assert es == {"a": "Hi {{n}}", "b": "Bye"}


def test_translate_target_structured(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    s = build_settings({"source_lang": "DE", "output_languages": ["FR"]})
    res = core.translate_target(str(tmp_path / "en.json"), str(tmp_path), s)
    assert res["total_billed"] > 0
    fr = res["languages"][0]
    assert fr["lang"] == "FR"
    assert fr["status"] == "translated"
    assert fr["count"] == 2
    # strukturierte Paare (key, quelle, uebersetzung)
    keys = {p[0] for p in fr["translated"]}
    assert keys == {"a", "b"}
    # Datei wurde geschrieben
    written = json.loads((tmp_path / "fr.json").read_text(encoding="utf-8"))
    assert written == {"a": "Hi {{n}}", "b": "Bye"}


# --- Fehlerpfad: die API antwortet gar nicht mehr --------------------------------
# Regression: Frueher wurde ein gescheiterter Key als LEERER STRING in die Zieldatei
# geschrieben, und run() meldete "All translations finished." mit Exit 0. Ein
# abgelaufener Key / aufgebrauchtes Kontingent / DeepL-Ausfall hat damit die
# vorhandenen, korrekten Uebersetzungen mit "" ueberschrieben — und CI blieb gruen.


class BrokenTranslator(FakeTranslator):
    """Jeder Uebersetzungs-Request scheitert — wie ein ungueltiger source_lang,
    ein abgelaufener Key oder ein DeepL-Ausfall."""

    def translate_text(self, text, **kwargs):
        raise RuntimeError("Bad request. Reason: Value for 'source_lang' not supported.")


def _setup_broken(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(core.deepl, "DeepLClient", BrokenTranslator)
    monkeypatch.setattr(core.time, "sleep", lambda s: None)  # Retry-Wartezeit ueberspringen


def test_failed_keys_do_not_overwrite_existing_translations(tmp_path, monkeypatch):
    _setup_broken(tmp_path, monkeypatch)
    # fr.json ist bereits korrekt uebersetzt; --override wuerde sie neu uebersetzen
    (tmp_path / "fr.json").write_text(json.dumps({"a": "Salut {{n}}", "b": "Au revoir"}), encoding="utf-8")

    s = build_settings({"source_lang": "DE", "output_languages": ["FR"]})
    rc = core.run(str(tmp_path / "en.json"), str(tmp_path), s, lang_filter="FR", override=True)

    fr = json.loads((tmp_path / "fr.json").read_text(encoding="utf-8"))
    assert fr == {"a": "Salut {{n}}", "b": "Au revoir"}, "gescheiterte Keys duerfen nichts ueberschreiben"
    assert rc != 0, "ein Lauf, in dem jeder Key scheitert, darf nicht mit 0 enden"


def test_failed_keys_are_not_written_as_empty_strings(tmp_path, monkeypatch):
    _setup_broken(tmp_path, monkeypatch)
    # Noch keine fr.json -> die Keys bleiben leer, duerfen aber nicht als "uebersetzt" gelten
    s = build_settings({"source_lang": "DE", "output_languages": ["FR"]})
    rc = core.run(str(tmp_path / "en.json"), str(tmp_path), s, lang_filter="FR")

    assert rc != 0
    fr = json.loads((tmp_path / "fr.json").read_text(encoding="utf-8"))
    assert fr == {"a": "", "b": ""}
    # ... und `check` muss sie als fehlend melden, nicht als fertig durchwinken
    assert core.check_translations(str(tmp_path / "en.json"), str(tmp_path), s, lang_filter="FR")


def test_parallel_run_also_fails_loudly(tmp_path, monkeypatch):
    _setup_broken(tmp_path, monkeypatch)
    s = build_settings({"source_lang": "DE", "output_languages": ["FR", "ES"]})
    rc = core.run(str(tmp_path / "en.json"), str(tmp_path), s, parallel=4)
    assert rc != 0


def test_translate_target_reports_failures(tmp_path, monkeypatch):
    _setup_broken(tmp_path, monkeypatch)
    s = build_settings({"source_lang": "DE", "output_languages": ["FR"]})
    res = core.translate_target(str(tmp_path / "en.json"), str(tmp_path), s)

    assert res["total_failures"] == 2
    fr = res["languages"][0]
    assert fr["failures"] and len(fr["failures"]) == 2
    # Gescheiterte Keys duerfen NICHT als leere Uebersetzung in der UI-Diff auftauchen
    assert fr["translated"] == []
    assert fr["count"] == 0
