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
    monkeypatch.setattr(core.deepl, "Translator", FakeTranslator)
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
