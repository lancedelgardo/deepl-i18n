"""Web-UI (Flask) — Dashboard, Upload-Wizard, Einstellungen, MCP-Seite.
Laeuft offline mit gemocktem DeepL."""

import io
import json
import os
import re
import sys

import pytest

pytest.importorskip("flask")

import deepl_i18n.core as core  # noqa: E402
from deepl_i18n.errors import ConfigError  # noqa: E402
from deepl_i18n.web import config_store, docs, mcp_status  # noqa: E402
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
    monkeypatch.setattr(core.deepl, "DeepLClient", FakeTranslator)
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
    assert b"Missing keys" in r.data


def test_check(tmp_path):
    r = _client(tmp_path).get("/check?target=app")
    assert r.status_code == 200


def test_translate_writes_files(tmp_path, monkeypatch):
    _mock_deepl(monkeypatch)
    r = _client(tmp_path).post("/translate", data={"target": "app"})
    assert r.status_code == 200
    de = json.loads((tmp_path / "de.json").read_text(encoding="utf-8"))
    assert de == {"a": "Hallo", "b": "Bye", "c": "See"}


def _wait_done(client, token, tries=100):
    """Der Uebersetzungslauf laeuft im Hintergrund-Thread; auf 'done'/'error' warten."""
    import time as _t

    for _ in range(tries):
        s = client.get(f"/upload/status/{token}").get_json()
        if s["status"] in ("done", "error", "missing"):
            return s
        _t.sleep(0.02)
    raise AssertionError("job did not finish in time")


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

    # translate startet jetzt einen Hintergrund-Job und zeigt die Fortschrittsseite
    r2 = client.post("/upload/translate", data={"token": token})
    assert r2.status_code == 200
    assert b"Translating" in r2.data
    assert _wait_done(client, token)["status"] == "done"

    # Ergebnis ist am Token wieder aufrufbar (nicht nur als POST-Antwort)
    assert client.get(f"/upload/result/{token}").status_code == 200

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


@pytest.mark.parametrize("url", ["/", "/settings", "/mcp", "/upload", "/docs", "/changelog"])
def test_pages_render(project, url):
    assert create_app().test_client().get(url).status_code == 200


def test_settings_page_without_config(project):
    os.remove(project / "config.json")
    assert create_app().test_client().get("/settings").status_code == 200


def test_dashboard_actions_share_one_form_so_override_is_carried(project):
    # Regression: Preview/Check waren blosse <a>-Links neben dem override-Haken und haben
    # ihn nie mitgeschickt. Jetzt sind es Submit-Buttons EINES Formulars mit der Checkbox.
    (project / "locales" / "de.json").write_text(json.dumps({"a": "Hallo"}), encoding="utf-8")
    html = create_app().test_client().get("/").data.decode()
    assert 'name="override"' in html
    # Preview/Check in der Karte sind jetzt Submit-Buttons EINES Formulars (formaction),
    # damit override/lang mitgehen — keine losen Links mehr.
    assert 'formaction="/estimate"' in html and 'formaction="/check"' in html


def test_estimate_route_honours_override(project):
    # app-Ziel ist voll uebersetzt -> ohne override 0 Zeichen, mit override alle.
    (project / "locales" / "de.json").write_text(json.dumps({"a": "Hallo"}), encoding="utf-8")
    (project / "locales" / "fr.json").write_text(json.dumps({"a": "Salut"}), encoding="utf-8")
    (project / "config.json").write_text(json.dumps(dict(BASE_CONFIG, output_languages=["DE"])), encoding="utf-8")
    client = create_app().test_client()

    plain = client.get("/estimate?target=app").data.decode()
    over = client.get("/estimate?target=app&override=on").data.decode()

    assert "Missing keys" in plain  # Spaltenkopf ohne override
    assert "re-translating" in over  # Override-Hinweis nur mit override
    assert "Keys to translate" in over


def test_upload_language_suggestions_show_the_name(project):
    # Die Vorschlaege sollen "DE — German" zeigen, der Wert bleibt der Code.
    (project / "supported_languages.json").write_text(
        json.dumps(
            {"DE": {"name": "German", "supports_formality": True}, "FR": {"name": "French", "supports_formality": True}}
        ),
        encoding="utf-8",
    )
    named = config_store.known_languages_named({})
    assert ("DE", "German") in named
    html = create_app().test_client().get("/upload").data.decode()
    assert "DE — German" in html
    assert '<option value="DE">' in html  # Wert ist der reine Code


def test_translate_error_offers_back_to_upload(tmp_path, monkeypatch):
    # Kein DeepL-Key -> Fehlerseite. Sie muss zurueck zum Upload fuehren (mit Token,
    # damit Datei + Eingaben erhalten bleiben), nicht nur ins Dashboard.
    from deepl_i18n.web import app as appmod

    def _no_key():
        raise ConfigError("Kein DeepL API-Key gefunden.")

    monkeypatch.setattr(appmod.core, "load_api_key", _no_key)

    client = create_app().test_client()
    data = {"file": (io.BytesIO(b'{"a": "Hi"}'), "en.json"), "source_lang": "EN", "target_langs": "DE"}
    est = client.post("/upload/estimate", data=data, content_type="multipart/form-data")
    token = re.search(rb'name="token" value="([0-9a-f]+)"', est.data).group(1).decode()

    client.post("/upload/translate", data={"token": token})
    assert _wait_done(client, token)["status"] == "error"

    html = client.get(f"/upload/result/{token}").data.decode()
    assert "Back to the upload" in html
    assert f"/upload?token={token}" in html  # Token erhaelt Datei + Eingaben


def test_cancel_stops_the_run_and_keeps_partial(tmp_path, monkeypatch):
    # Ein Cancel am Batch-/Sprach-Rand stoppt den Lauf; das bis dahin Uebersetzte bleibt.
    import time as _t

    class SlowTranslator(FakeTranslator):
        # Genug Verzoegerung pro Sprache, dass das Cancel zuverlaessig mitten im Lauf landet.
        def translate_text(self, text, **kwargs):
            _t.sleep(0.15)
            return super().translate_text(text, **kwargs)

    monkeypatch.setattr(core, "load_api_key", lambda: "key")
    monkeypatch.setattr(core.deepl, "DeepLClient", SlowTranslator)
    monkeypatch.setattr(
        core, "load_supported_languages", lambda t, p: {c: {"supports_formality": True} for c in ("DE", "FR", "ES")}
    )

    client = create_app().test_client()
    data = {
        "file": (io.BytesIO(b'{"a": "One", "b": "Two"}'), "en.json"),
        "source_lang": "EN",
        "target_langs": "DE, FR, ES",
    }
    est = client.post("/upload/estimate", data=data, content_type="multipart/form-data")
    token = re.search(rb'name="token" value="([0-9a-f]+)"', est.data).group(1).decode()

    client.post("/upload/translate", data={"token": token})
    client.post(f"/upload/cancel/{token}")  # sofort abbrechen -> stoppt vor der 3. Sprache
    final = _wait_done(client, token)
    assert final["status"] == "done"  # sauber beendet, kein Fehler

    html = client.get(f"/upload/result/{token}").data.decode()
    assert "cancelled" in html.lower()  # als "Stopped/cancelled" gekennzeichnet
    # Nicht alle 3 Sprachen kamen dran (mindestens eine wurde uebersprungen)
    assert final["done"] < final["total"]


def test_count_missing_units_matches_unique_texts(tmp_path):
    from deepl_i18n.core import build_settings, count_missing_units

    # "OK" doppelt -> Translation-Memory zaehlt es EINMAL; das ist die on_advance-Zahl.
    (tmp_path / "en.json").write_text(json.dumps({"a": "Save", "b": "OK", "c": "OK", "d": "Cancel"}), encoding="utf-8")
    s = build_settings({"source_lang": "EN", "output_languages": ["DE"]})
    assert count_missing_units(str(tmp_path / "en.json"), str(tmp_path), s) == 3  # Save, OK, Cancel


def test_translate_job_reports_progress_and_is_revisitable(tmp_path, monkeypatch):
    # Der Balken zaehlt pro eindeutigem Text hoch, und das Ergebnis bleibt am Token abrufbar.
    _mock_deepl(monkeypatch)
    client = create_app().test_client()
    data = {
        "file": (io.BytesIO(b'{"a": "One", "b": "Two", "c": "Three"}'), "en.json"),
        "source_lang": "EN",
        "target_langs": "DE",
    }
    est = client.post("/upload/estimate", data=data, content_type="multipart/form-data")
    token = re.search(rb'name="token" value="([0-9a-f]+)"', est.data).group(1).decode()

    client.post("/upload/translate", data={"token": token})
    final = _wait_done(client, token)
    assert final["status"] == "done"
    assert final["total"] == 3 and final["done"] == 3  # 3 eindeutige Texte, alle gezaehlt

    # Zweimal aufrufbar (nichts geht durch Wegnavigieren verloren)
    assert client.get(f"/upload/result/{token}").status_code == 200
    assert client.get(f"/upload/result/{token}").status_code == 200


def test_running_job_shows_in_the_header_pill(tmp_path, monkeypatch):
    from deepl_i18n.web import app as appmod

    appmod._JOBS["hdrtok"] = {
        "status": "running",
        "done": 2,
        "total": 5,
        "result": None,
        "error": None,
        "title": "x.json",
        "engine": "deepl",
    }
    try:
        # Auf einer voellig anderen Seite (Settings) taucht die Pille auf.
        html = create_app().test_client().get("/settings").data.decode()
        assert "jobpill" in html
        assert "Translating 2 / 5" in html
        assert "/upload/result/hdrtok" in html
    finally:
        appmod._JOBS.pop("hdrtok", None)


def test_upload_form_remembers_inputs_via_token(project):
    # "Back to Upload" darf die Eingaben nicht verlieren: /upload?token= fuellt das
    # Formular aus der Session vor und nennt die bereits hochgeladene Datei.
    from deepl_i18n.web import app as appmod

    appmod._SESSIONS["tok1"] = {
        "dir": str(project),
        "src": str(project / "en.json"),
        "form": {"source_lang": "EN", "target_langs": "SV, KL", "context": "my ctx", "engine": "local"},
    }
    (project / "en.json").write_text('{"a": "Hi"}', encoding="utf-8")
    html = create_app().test_client().get("/upload?token=tok1").data.decode()
    assert "SV, KL" in html  # Zielsprachen zurueck
    assert "my ctx" in html  # Kontext zurueck
    assert "en.json" in html  # Datei-Hinweis
    appmod._SESSIONS.pop("tok1", None)


def test_upload_wizard_translates_with_local_engine(tmp_path, monkeypatch):
    # Der Wizard mit engine=local ruft NICHT DeepL, sondern die lokale Engine.
    from deepl_i18n.web import app as appmod

    # Kein DeepL-Key vorhanden — der local-Pfad darf trotzdem funktionieren.
    def _no_key():
        raise ConfigError("no key")

    monkeypatch.setattr(appmod.core, "load_api_key", _no_key)

    from deepl_i18n import local as localmod

    monkeypatch.setattr(localmod, "probe_server", lambda model: (True, ""))
    captured = {}

    def fake_local(src, out, settings, model, **kw):
        captured["model"] = model
        return {
            "languages": [
                {
                    "lang": "KL",
                    "status": "translated",
                    "output_path": "kl.json",
                    "count": 1,
                    "warnings": [],
                    "failures": [],
                    "translated": [("a", "Hi", "nuqneH")],
                }
            ],
            "total_failures": 0,
            "tokens": {"total": 42, "prompt": 30, "completion": 12, "reasoning": 0},
        }

    monkeypatch.setattr(localmod, "translate_target_local", fake_local)

    client = create_app().test_client()
    data = {
        "file": (io.BytesIO(b'{"a": "Hi"}'), "en.json"),
        "source_lang": "EN",
        "target_langs": "KL",  # Klingon: DeepL kennt es nicht, ein lokales Modell evtl. schon
        "engine": "local",
        "llm_base_url": "http://localhost:1234",
        "llm_model": "some-model",
    }
    est = client.post("/upload/estimate", data=data, content_type="multipart/form-data")
    assert est.status_code == 200
    assert b"local model" in est.data  # engine-abhaengige Vorschau
    token = re.search(rb'name="token" value="([0-9a-f]+)"', est.data).group(1).decode()

    res = client.post("/upload/translate", data={"token": token})
    assert res.status_code == 200
    assert b"Translating" in res.data  # Fortschrittsseite, Job laeuft im Hintergrund
    assert _wait_done(client, token)["status"] == "done"
    assert captured["model"] == "some-model"

    result = client.get(f"/upload/result/{token}")
    assert b"nuqneH" in result.data
    assert b"Tokens this run" in result.data  # Tokens statt "billed characters"


def test_no_config_dashboard_leads_with_the_upload_wizard(project):
    # Erststart (kein config.json, z.B. nach Doppelklick der .exe): der Nutzer soll den
    # Wizard als "einfach ausprobieren"-Weg sehen, keinen CLI-Fehlertext.
    os.remove(project / "config.json")
    html = create_app().test_client().get("/").data.decode()
    assert "Just try it" in html
    assert "Upload a file &amp; translate" in html
    assert 'href="/upload"' in html
    # kein CLI-Sprech im Browser
    assert "config.example.json" not in html
    assert "--config" not in html


def test_config_without_targets_is_not_a_dead_end(project):
    # config.json existiert, hat aber kein Target. Frueher zeigte das Dashboard nur eine
    # Ueberschrift und darunter nichts.
    (project / "config.json").write_text(
        json.dumps({"source_lang": "EN", "output_languages": ["DE"], "targets": {}}), encoding="utf-8"
    )
    html = create_app().test_client().get("/").data.decode()
    assert "No targets yet" in html
    assert 'href="/settings"' in html and 'href="/upload"' in html


def test_translate_page_shows_failed_keys(project, monkeypatch):
    # Ohne diesen Block stuende bei einem Totalausfall nur "0 keys translated" auf der
    # Seite — der Nutzer haette keinen Hinweis, dass DeepL gar nichts geliefert hat.
    def fake_translate_target(*a, **kw):
        return {
            "languages": [
                {
                    "lang": "DE",
                    "status": "translated",
                    "output_path": "de.json",
                    "count": 0,
                    "billed": 0,
                    "warnings": [],
                    "failures": ["DE / greet: Error: Bad request"],
                    "translated": [],
                }
            ],
            "total_billed": 0,
            "total_failures": 1,
        }

    monkeypatch.setattr(core, "translate_target", fake_translate_target)
    client = create_app().test_client()
    html = client.post("/translate", data={"target": "app"}).data.decode()

    assert "could not be translated" in html
    assert "left unchanged" in html
    assert "DE / greet" in html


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
    with pytest.raises(ConfigError, match="repair"):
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
    assert any("absolute path" in w for w in warnings)


def test_missing_paths_warn(project):
    warnings = config_store.target_path_warnings({"app": {"input_path": "weg.json", "output_dir": "weg"}})
    assert any("master file does not exist" in w for w in warnings)
    assert any("output directory does not exist" in w for w in warnings)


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


def test_write_api_key_does_not_pollute_os_environ(project, monkeypatch):
    # Regression: write_api_key setzte os.environ; ein spaeter von Hand geaenderter/
    # geloeschter .env-Inhalt wurde dann von diesem alten Wert ueberschattet, und die UI
    # zeigte Muell, der nicht mehr auf der Platte stand.
    monkeypatch.delenv("DEEPL_API_KEY", raising=False)
    config_store.write_api_key("saved-via-ui:fx")
    assert "DEEPL_API_KEY" not in os.environ  # kein Kleben im Prozess

    # Frisch nach dem Speichern: Status kommt aus der Datei.
    found, source, masked = config_store.key_status()
    assert (found, source) == (True, ".env")
    assert masked.endswith("i:fx")

    # Datei von Hand aendern -> Status folgt der Datei (nicht einem alten os.environ-Wert).
    (project / ".env").write_text("DEEPL_API_KEY=edited-on-disk:fx\n", encoding="utf-8")
    assert config_store.key_status()[2].endswith("k:fx")

    # Datei loeschen -> "not found".
    (project / ".env").unlink()
    assert config_store.key_status()[0] is False


def test_api_apikey_returns_fresh_status(project, monkeypatch):
    # Die Save-Route liefert den neuen Status zurueck, damit die Seite ihn ohne Reload zeigt.
    monkeypatch.delenv("DEEPL_API_KEY", raising=False)
    r = create_app().test_client().post("/api/apikey", json={"key": "brandnew:fx"})
    data = r.get_json()
    assert data["ok"] is True
    assert data["found"] is True and data["source"] == ".env"
    assert data["masked"].endswith("w:fx")


def test_key_status_says_env_file_when_values_match(project, monkeypatch):
    # Flask laedt die .env beim Start selbst nach os.environ — die Quelle darf dann
    # nicht faelschlich "environment variable" heissen.
    (project / ".env").write_text("DEEPL_API_KEY=abc-123:fx\n", encoding="utf-8")
    monkeypatch.setenv("DEEPL_API_KEY", "abc-123:fx")
    found, source, masked = config_store.key_status()
    assert (found, source) == (True, ".env")
    assert masked.endswith("3:fx") and "abc" not in masked


def test_key_status_says_environment_when_it_differs(project, monkeypatch):
    (project / ".env").write_text("DEEPL_API_KEY=aus-datei:fx\n", encoding="utf-8")
    monkeypatch.setenv("DEEPL_API_KEY", "aus-env:fx")
    assert config_store.key_status()[1] == "environment variable"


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
    assert "Invalid regular expression" in data["error"]


# --- Doku / Changelog ---------------------------------------------------------


def test_docs_page_renders_the_readme(project):
    # project chdir't nach tmp_path — die README wird also NICHT im cwd gefunden,
    # sondern neben dem Paket (Repo-Checkout). Genau der Pfad, der zaehlt.
    html = create_app().test_client().get("/docs").data.decode()
    assert "deepl-i18n" in html
    assert "<h2" in html  # Markdown wurde wirklich gerendert, nicht nur durchgereicht


def test_changelog_page_lists_versions(project):
    html = create_app().test_client().get("/changelog").data.decode()
    assert "1.0.0" in html


def test_docs_do_not_load_remote_images(project):
    # Die UI verspricht, dass nichts den Rechner verlaesst — die Badges im README
    # waeren ein Request an shields.io, ausgeloest von genau dieser Seite.
    html = create_app().test_client().get("/docs").data.decode()
    assert "<img" not in html


def test_mcp_launch_command_in_the_standalone_binary(monkeypatch):
    # Im PyInstaller-Binary gibt es nur EINE .exe — kein separates deepl-i18n-mcp-Skript.
    # Der alte Fallback (`sys.executable -m deepl_i18n.mcp_server`) rief das Binary mit
    # einem Unterbefehl auf, den es nicht kennt: "invalid choice: 'deepl_i18n.mcp_server'".
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\tools\deepl-i18n.exe", raising=False)

    exe = os.path.abspath(r"C:\tools\deepl-i18n.exe")
    assert mcp_status.launch_command() == [exe, "mcp"]
    assert "-m" not in mcp_status.launch_command()

    # Das Snippet, das der Nutzer in seinen Client kopiert, muss dasselbe Kommando zeigen
    entry = json.loads(mcp_status.client_snippet())["mcpServers"]["deepl-i18n"]
    assert entry["command"] == exe
    assert entry["args"] == ["mcp"]

    # ... und die Seite darf nicht "keine ausfuehrbare Datei gefunden" behaupten
    assert mcp_status.status()["executable"] == exe


def test_mcp_subcommand_is_registered():
    # Ohne den Eintrag in _COMMANDS wuerde `deepl-i18n mcp` mit einem KeyError sterben.
    from deepl_i18n import cli

    assert "mcp" in cli._COMMANDS
    args = cli.build_parser().parse_args(["mcp"])
    assert args.command == "mcp"


def test_source_language_list_is_not_the_target_language_list(project, monkeypatch):
    # DeepL nimmt als source_lang KEINE Regionsvarianten: EN-US/PT-BR sind nur Ziele.
    # Frueher wurde im Quellfeld die Zielliste angeboten — sie enthaelt EN-US, aber
    # kein blankes EN. Wer daraus waehlte, baute sich eine Config, die DeepL ablehnt.
    monkeypatch.setattr(config_store, "known_source_languages", lambda: (config_store.FALLBACK_SOURCE_LANGUAGES, "x"))
    codes, _ = config_store.known_source_languages()
    assert "EN" in codes
    assert "EN-US" not in codes and "PT-BR" not in codes


def test_saving_a_target_only_language_as_source_warns(project, monkeypatch):
    monkeypatch.setattr(config_store, "known_source_languages", lambda: (config_store.FALLBACK_SOURCE_LANGUAGES, "x"))
    warnings = config_store.source_lang_warnings("EN-US")
    assert warnings and "EN-US" in warnings[0]
    assert 'Did you mean "EN"' in warnings[0]
    assert config_store.source_lang_warnings("EN") == []


def test_links_between_readme_and_changelog_point_at_the_ui_routes():
    # Auf GitHub stimmt [README.md](README.md), in der UI waere es ein 404 — die
    # gerenderten Dokumente muessen aufeinander zeigen, nicht auf die Dateien.
    html, _, _ = docs.render("[a](README.md) [b](./CHANGELOG.md) [c](CHANGELOG.md#100) [d](other.md)")
    assert 'href="/docs"' in html
    assert 'href="/changelog"' in html
    assert 'href="/changelog#100"' in html
    assert 'href="other.md"' in html  # fremde Links bleiben unangetastet


def test_render_strips_active_html(monkeypatch):
    pytest.importorskip("markdown")
    # Python-Markdown sanitisiert nicht: rohes HTML im Quelltext (z.B. eine fremde
    # README im Startverzeichnis) darf nicht aktiv werden.
    src = (
        "# Doc\n\n"
        "<script>alert(1)</script>\n\n"
        '<img src="local.png" onerror="alert(2)">\n\n'
        '<a href="javascript:alert(3)">x</a>\n\n'
        '<iframe src="evil"></iframe>\n'
    )
    html, _, _ = docs.render(src)
    lowered = html.lower()
    assert "<script" not in lowered
    assert "onerror" not in lowered
    assert "javascript:" not in lowered
    assert "<iframe" not in lowered


def test_render_falls_back_to_plain_text_without_markdown(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_markdown(name, *args, **kwargs):
        if name == "markdown":
            raise ImportError("no markdown")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_markdown)
    html, toc, warning = docs.render("# Title\n\ntext")
    assert "# Title" in html and warning
    assert not toc


# --- MCP-Seite ---------------------------------------------------------------


def test_mcp_snippet_uses_absolute_paths(project):
    entry = json.loads(mcp_status.client_snippet())["mcpServers"]["deepl-i18n"]
    assert os.path.isabs(entry["command"])
    assert os.path.isabs(entry["cwd"])


def test_mcp_tools_flag_the_costly_one(project):
    tools = {t["name"]: t for t in mcp_status.tools()}
    assert tools["translate_missing"]["costly"] is True
    assert tools["dry_run_estimate"]["costly"] is False


# --- Host-Header / DNS-Rebinding ---------------------------------------------


def test_rejects_foreign_host_header():
    # Auf Loopback wird eine fremde Domain im Host-Header abgewiesen (DNS-Rebinding-Schutz).
    client = create_app().test_client()
    assert client.get("/", headers={"Host": "evil.example.com"}).status_code == 403
    assert client.get("/", headers={"Host": "127.0.0.1:8765"}).status_code == 200


def test_foreign_host_allowed_when_bound_non_loopback():
    # Bei bewusster Bindung an 0.0.0.0 greift der Host-Check nicht (LAN-Nutzung erlaubt).
    client = create_app(host="0.0.0.0").test_client()
    assert client.get("/", headers={"Host": "myhost.local"}).status_code == 200
