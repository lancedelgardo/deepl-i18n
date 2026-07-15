"""Lokale/OpenAI-kompatible Engine: strukturierte Uebersetzung + Endpoint-Handling.
Komplett offline — call_local_model wird gemockt (echot den Batch zurueck)."""

import json

import deepl_i18n.local as local
from deepl_i18n.core import build_settings


def _echo_model(model, system_prompt, text):
    # Batch: text ist ein JSON-Objekt {"0": "...", ...}. Zurueckgeben = "Uebersetzung"
    # ist die Quelle selbst -> Platzhalter bleiben unversehrt.
    return text


def test_translate_target_local_structured(tmp_path, monkeypatch):
    (tmp_path / "en.json").write_text(json.dumps({"a": "Hi {{name}}", "b": "Bye"}), encoding="utf-8")
    monkeypatch.setattr(local, "call_local_model", _echo_model)
    s = build_settings({"source_lang": "EN", "output_languages": ["DE"]})

    res = local.translate_target_local(str(tmp_path / "en.json"), str(tmp_path), s, "some-model")

    assert "languages" in res and "tokens" in res  # dict-Form wie translate_target
    lang = res["languages"][0]
    assert lang["lang"] == "DE"
    assert lang["status"] == "translated"
    assert lang["count"] == 2
    assert lang["failures"] == []
    # Datei geschrieben, Platzhalter intakt
    de = json.loads((tmp_path / "de.json").read_text(encoding="utf-8"))
    assert de == {"a": "Hi {{name}}", "b": "Bye"}
    assert "tokens" in res


def test_translate_target_local_reports_failures(tmp_path, monkeypatch):
    (tmp_path / "en.json").write_text(json.dumps({"a": "Hi"}), encoding="utf-8")

    def dead(model, system_prompt, text):
        raise local.LocalModelError("server exploded")

    monkeypatch.setattr(local, "call_local_model", dead)
    monkeypatch.setattr(local.time, "sleep", lambda s: None)
    s = build_settings({"source_lang": "EN", "output_languages": ["DE"]})

    res = local.translate_target_local(str(tmp_path / "en.json"), str(tmp_path), s, "m")
    assert res["total_failures"] == 1
    assert res["languages"][0]["failures"]


def test_set_endpoint_overrides_and_probe(monkeypatch):
    local.set_endpoint("http://example.test:9999/", "secret")
    assert local.BASE_URL == "http://example.test:9999"  # trailing slash stripped
    assert local.API_KEY == "secret"

    # probe_server ohne erreichbaren Server -> (False, meldung), kein Print/Exception
    ok, msg = local.probe_server("m")
    assert ok is False
    assert "not reachable" in msg
