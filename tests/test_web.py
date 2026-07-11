"""Web-UI (Flask) — Dashboard + Upload-Wizard, offline mit gemocktem DeepL."""

import io
import json
import re

import pytest

pytest.importorskip("flask")

import deepl_i18n.core as core  # noqa: E402
from deepl_i18n.web.app import create_app  # noqa: E402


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
    def __init__(self, key=None):
        pass

    def translate_text(self, text, **kwargs):
        return [_Result(t) for t in text] if isinstance(text, list) else _Result(text)

    def get_usage(self):
        return _Usage()


def _mock_deepl(monkeypatch, langs=("DE",)):
    monkeypatch.setattr(core, "load_api_key", lambda: "key")
    monkeypatch.setattr(core.deepl, "Translator", FakeTranslator)
    monkeypatch.setattr(
        core,
        "load_supported_languages",
        lambda t, p: {code: {"supports_formality": True} for code in langs},
    )


def _config(tmp_path):
    (tmp_path / "en.json").write_text(json.dumps({"a": "Hi", "b": "Bye", "c": "See"}), encoding="utf-8")
    (tmp_path / "de.json").write_text(json.dumps({"a": "Hallo"}), encoding="utf-8")
    cfg = {
        "source_lang": "EN",
        "output_languages": ["DE"],
        "targets": {"app": {"input_path": str(tmp_path / "en.json"), "output_dir": str(tmp_path)}},
    }
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    return str(p)


def _client(tmp_path):
    return create_app(config_path=_config(tmp_path)).test_client()


def test_dashboard_lists_targets(tmp_path):
    r = _client(tmp_path).get("/")
    assert r.status_code == 200
    assert b"app" in r.data


def test_estimate_keyless(tmp_path):
    r = _client(tmp_path).get("/estimate?target=app")
    assert r.status_code == 200
    assert b"Fehlende Keys" in r.data


def test_check(tmp_path):
    r = _client(tmp_path).get("/check?target=app")
    assert r.status_code == 200


def test_translate_writes_files(tmp_path, monkeypatch):
    _mock_deepl(monkeypatch)
    r = _client(tmp_path).post("/translate", data={"target": "app"})
    assert r.status_code == 200
    de = json.loads((tmp_path / "de.json").read_text(encoding="utf-8"))
    assert de == {"a": "Hallo", "b": "Bye", "c": "See"}


def test_upload_wizard_flow(tmp_path, monkeypatch):
    _mock_deepl(monkeypatch)
    client = create_app().test_client()
    assert client.get("/upload").status_code == 200

    data = {
        "file": (io.BytesIO(b'{"x": "Hello"}'), "en.json"),
        "source_lang": "EN",
        "target_langs": "DE",
        "formality": "default",
    }
    r = client.post("/upload/estimate", data=data, content_type="multipart/form-data")
    assert r.status_code == 200
    m = re.search(rb'name="token" value="([0-9a-f]+)"', r.data)
    assert m, "Token nicht in der Vorschau gefunden"
    token = m.group(1).decode()

    r2 = client.post("/upload/translate", data={"token": token})
    assert r2.status_code == 200

    r3 = client.get(f"/download/{token}")
    assert r3.status_code == 200
    assert r3.headers["Content-Type"].startswith("application/zip")
