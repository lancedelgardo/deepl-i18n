"""Web-UI (Flask) — Dashboard, Upload-Wizard, Einstellungen, MCP-Seite.
Laeuft offline mit gemocktem DeepL."""

import io
import json
import os
import re

import pytest

pytest.importorskip("flask")

import deepl_i18n.core as core  # noqa: E402
from deepl_i18n.errors import ConfigError  # noqa: E402
from deepl_i18n.web import config_store, mcp_status  # noqa: E402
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


# --- Einstellungen: Seite + Schreibpfad --------------------------------------

BASE_CONFIG = {
    "source_lang": "EN",
    "output_languages": ["DE", "FR"],
    "targets": {"app": {"input_path": "locales/en.json", "output_dir": "locales"}},
}


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Mini-Projekt (config.json + locales/en.json) als Arbeitsverzeichnis."""
    (tmp_path / "locales").mkdir()
    (tmp_path / "locales" / "en.json").write_text(json.dumps({"a": "Hi"}), encoding="utf-8")
    (tmp_path / "config.json").write_text(json.dumps(BASE_CONFIG), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEEPL_API_KEY", raising=False)
    return tmp_path


@pytest.mark.parametrize("url", ["/", "/settings", "/mcp", "/upload"])
def test_pages_render(project, url):
    assert create_app().test_client().get(url).status_code == 200


def test_settings_page_without_config(project):
    os.remove(project / "config.json")
    assert create_app().test_client().get("/settings").status_code == 200


def test_cross_origin_post_is_rejected(project):
    client = create_app().test_client()
    r = client.post("/api/settings", json={"config": {}}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


def test_save_preserves_unknown_fields_and_backs_up(project):
    raw = dict(BASE_CONFIG, mein_feld="bleibt")
    (project / "config.json").write_text(json.dumps(raw), encoding="utf-8")
    path = str(project / "config.json")

    config_store.save_config(path, dict(BASE_CONFIG, output_languages=["DE", "FR", "ES"]))

    saved = json.loads((project / "config.json").read_text(encoding="utf-8"))
    assert saved["mein_feld"] == "bleibt"
    assert saved["output_languages"] == ["DE", "FR", "ES"]
    assert (project / "config.json.bak").exists()


def test_save_with_none_removes_field(project):
    path = str(project / "config.json")
    config_store.save_config(path, dict(BASE_CONFIG, glossary=None, model_type=None))
    saved = json.loads((project / "config.json").read_text(encoding="utf-8"))
    assert "glossary" not in saved and "model_type" not in saved


@pytest.mark.parametrize(
    "bad",
    [
        {"formality": "sehr-hoeflich"},
        {"placeholder_pattern": "{{["},
        {"output_languages": []},
        {"targets": {"kaputt": {"input_path": "x.json"}}},  # output_dir fehlt
    ],
)
def test_invalid_config_rejected_file_untouched(project, bad):
    path = str(project / "config.json")
    before = (project / "config.json").read_text(encoding="utf-8")
    with pytest.raises(ConfigError):
        config_store.save_config(path, dict(BASE_CONFIG, **bad))
    assert (project / "config.json").read_text(encoding="utf-8") == before


def test_broken_json_is_not_overwritten(project):
    (project / "config.json").write_text("{ kaputt", encoding="utf-8")
    with pytest.raises(ConfigError, match="reparieren"):
        config_store.save_config(str(project / "config.json"), BASE_CONFIG)
    assert (project / "config.json").read_text(encoding="utf-8") == "{ kaputt"


def test_save_creates_config_when_missing(project):
    os.remove(project / "config.json")
    config_store.save_config(str(project / "config.json"), BASE_CONFIG)
    assert (project / "config.json").exists()


def test_api_key_never_lands_in_config(project):
    config_store.save_config(str(project / "config.json"), dict(BASE_CONFIG, api_key="geheim"))
    saved = json.loads((project / "config.json").read_text(encoding="utf-8"))
    assert "api_key" not in saved


def test_absolute_paths_warn_about_docker(project):
    warnings = config_store.target_path_warnings(
        {"app": {"input_path": str(project / "locales" / "en.json"), "output_dir": str(project / "locales")}}
    )
    assert any("absoluter Pfad" in w for w in warnings)


def test_missing_paths_warn(project):
    warnings = config_store.target_path_warnings({"app": {"input_path": "weg.json", "output_dir": "weg"}})
    assert any("Master-Datei existiert nicht" in w for w in warnings)
    assert any("Output-Verzeichnis existiert nicht" in w for w in warnings)


# --- .env / API-Key ----------------------------------------------------------


def test_write_api_key_keeps_other_variables(project):
    (project / ".env").write_text("LLM_BASE_URL=http://localhost:1234\n", encoding="utf-8")
    config_store.write_api_key("abc-123:fx")
    content = (project / ".env").read_text(encoding="utf-8")
    assert "LLM_BASE_URL=http://localhost:1234" in content
    assert "DEEPL_API_KEY=abc-123:fx" in content


def test_write_api_key_replaces_existing_line(project):
    (project / ".env").write_text("DEEPL_API_KEY=alt\nOTHER=x\n", encoding="utf-8")
    config_store.write_api_key("neu:fx")
    assert (project / ".env").read_text(encoding="utf-8").splitlines() == ["DEEPL_API_KEY=neu:fx", "OTHER=x"]


def test_key_status_says_env_file_when_values_match(project, monkeypatch):
    # Flask laedt die .env beim Start selbst nach os.environ — die Quelle darf dann
    # nicht faelschlich "Umgebungsvariable" heissen.
    (project / ".env").write_text("DEEPL_API_KEY=abc-123:fx\n", encoding="utf-8")
    monkeypatch.setenv("DEEPL_API_KEY", "abc-123:fx")
    found, source, masked = config_store.key_status()
    assert (found, source) == (True, ".env")
    assert masked.endswith("3:fx") and "abc" not in masked


def test_key_status_says_environment_when_it_differs(project, monkeypatch):
    (project / ".env").write_text("DEEPL_API_KEY=aus-datei:fx\n", encoding="utf-8")
    monkeypatch.setenv("DEEPL_API_KEY", "aus-env:fx")
    assert config_store.key_status()[1] == "Umgebungsvariable"


# --- Platzhalter-Test (Python-Regex, nicht JS) --------------------------------


def test_placeholder_test_matches(project):
    client = create_app().test_client()
    data = client.post(
        "/api/placeholder-test", json={"pattern": r"{{\s*\w+\s*}}", "text": "Hi {{ name }} und {{count}}"}
    ).get_json()
    assert data["ok"] is True
    assert data["matches"] == ["{{ name }}", "{{count}}"]


def test_placeholder_test_reports_broken_regex(project):
    data = create_app().test_client().post("/api/placeholder-test", json={"pattern": "{{[", "text": "x"}).get_json()
    assert data["ok"] is False
    assert "ltiger" in data["error"]  # "Ungueltiger/Ungültiger"


# --- MCP-Seite ---------------------------------------------------------------


def test_mcp_snippet_uses_absolute_paths(project):
    entry = json.loads(mcp_status.client_snippet())["mcpServers"]["deepl-i18n"]
    assert os.path.isabs(entry["command"])
    assert os.path.isabs(entry["cwd"])


def test_mcp_tools_flag_the_costly_one(project):
    tools = {t["name"]: t for t in mcp_status.tools()}
    assert tools["translate_missing"]["costly"] is True
    assert tools["dry_run_estimate"]["costly"] is False
