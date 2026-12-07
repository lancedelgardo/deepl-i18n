"""Was passiert, wenn die API weg ist: Kontingent leer, Key ungueltig, Netz weg.

Der teuerste Fehler waere hier NICHT der Absturz, sondern der stille Weiterlauf: ein
Lauf, der nach dem Kontingent-Ende noch fuer jeden Batch 50 Einzel-Requests hinterher
schickt, und das fuer jede Sprache erneut. Diese Tests zaehlen deshalb Requests.
"""

import json

import deepl
import pytest

from deepl_i18n import core
from deepl_i18n.core import DEEPL_BATCH_SIZE, ApiError, build_settings, translate_missing_batched


class _Result:
    def __init__(self, text):
        self.text = text
        self.billed_characters = len(text)
        self.detected_source_lang = "DE"


class DyingTranslator:
    """Uebersetzt die ersten `ok_batches` Batches und faellt dann hart aus."""

    def __init__(self, error, ok_batches=1):
        self.error = error
        self.ok_batches = ok_batches
        self.list_calls = 0
        self.single_calls = 0

    def translate_text(self, text, **kwargs):
        if isinstance(text, list):
            self.list_calls += 1
            if self.list_calls > self.ok_batches:
                raise self.error
            return [_Result(t) for t in text]
        self.single_calls += 1
        if self.list_calls > self.ok_batches:
            raise self.error
        return _Result(text)

    def get_usage(self):
        raise self.error

    def get_target_languages(self):
        raise self.error


def _settings():
    return build_settings({"source_lang": "DE", "output_languages": ["EN-US"]})


FATAL = [
    pytest.param(deepl.QuotaExceededException("quota"), "quota", id="quota"),
    pytest.param(deepl.AuthorizationException("bad key"), "key", id="auth"),
    pytest.param(deepl.ConnectionException("connection lost"), "connection", id="offline"),
]


@pytest.mark.parametrize("error, expected_word", FATAL)
def test_fatal_error_aborts_instead_of_retrying_every_key(error, expected_word):
    # 60 Texte = 2 Batches. Der erste geht durch, der zweite stirbt.
    t = DyingTranslator(error, ok_batches=1)
    missing = [(str(i), f"text {i}") for i in range(DEEPL_BATCH_SIZE + 10)]

    with pytest.raises(ApiError) as exc:
        translate_missing_batched(t, "EN-US", missing, True, _settings())

    assert expected_word in str(exc.value).lower()
    # Der Kern: KEIN Einzel-Fallback. Frueher waeren hier 10 weitere Requests
    # in denselben Fehler gelaufen — pro Batch, pro Sprache.
    assert t.single_calls == 0
    assert t.list_calls == 2  # der geplatzte Batch wird nicht wiederholt


def test_paid_translations_survive_the_abort():
    # Was vor dem Ausfall uebersetzt wurde, ist bezahlt — es darf nicht verfallen.
    t = DyingTranslator(deepl.QuotaExceededException("quota"), ok_batches=1)
    missing = [(str(i), f"text {i}") for i in range(DEEPL_BATCH_SIZE + 10)]

    with pytest.raises(ApiError) as exc:
        translate_missing_batched(t, "EN-US", missing, True, _settings())

    partial = exc.value.partial
    assert len(partial) == DEEPL_BATCH_SIZE
    assert partial["0"] == "text 0"
    assert "50" not in partial  # der zweite Batch kam nicht mehr durch


def test_failed_keys_are_reported_with_a_reason():
    t = DyingTranslator(deepl.ConnectionException("down"), ok_batches=1)
    missing = [(str(i), f"text {i}") for i in range(DEEPL_BATCH_SIZE + 10)]
    failures = []

    with pytest.raises(ApiError):
        translate_missing_batched(t, "EN-US", missing, True, _settings(), failures=failures)

    assert len(failures) == 10
    assert "aborted" in failures[0]


def test_rate_limit_gives_up_instead_of_flooding(monkeypatch):
    # Ein Rate-Limit, das die Retries ueberlebt, darf nicht in 50 Einzel-Requests
    # muenden — das war die Eskalation, die das Limit erst recht am Leben hielt.
    monkeypatch.setattr(core.time, "sleep", lambda s: None)
    t = DyingTranslator(deepl.TooManyRequestsException("429"), ok_batches=0)
    missing = [("a", "Hallo"), ("b", "Danke")]

    with pytest.raises(ApiError) as exc:
        translate_missing_batched(t, "EN-US", missing, True, _settings())

    assert "rate limit" in str(exc.value).lower()
    assert t.single_calls == 0
    assert t.list_calls == core.MAX_RETRIES  # 3 Versuche, dann Schluss


# --- Der ganze Lauf: Datei schreiben, dann abbrechen -------------------------


def _project(tmp_path):
    (tmp_path / "de.json").write_text(
        json.dumps({str(i): f"text {i}" for i in range(DEEPL_BATCH_SIZE + 10)}), encoding="utf-8"
    )
    return build_settings({"source_lang": "DE", "output_languages": ["EN-US", "FR"]})


def test_translate_target_saves_partial_and_skips_remaining_languages(tmp_path, monkeypatch):
    settings = _project(tmp_path)
    t = DyingTranslator(deepl.QuotaExceededException("quota"), ok_batches=1)
    monkeypatch.setattr(core, "load_api_key", lambda: "key")
    monkeypatch.setattr(core.deepl, "DeepLClient", lambda key: t)
    monkeypatch.setattr(
        core,
        "load_supported_languages",
        lambda tr, p: {"EN-US": {"supports_formality": True}, "FR": {"supports_formality": True}},
    )

    result = core.translate_target(str(tmp_path / "de.json"), str(tmp_path), settings)

    assert result["aborted"]
    assert "quota" in result["aborted"].lower()

    # Die bezahlten Keys stehen in der Datei ...
    written = json.loads((tmp_path / "en-us.json").read_text(encoding="utf-8"))
    assert written["0"] == "text 0"
    assert written["55"] == ""  # nicht uebersetzt -> nicht erfunden

    # ... und FR wurde gar nicht erst angefasst.
    assert [r["lang"] for r in result["languages"]] == ["EN-US"]
    assert not (tmp_path / "fr.json").exists()


def test_total_failure_writes_no_file_at_all(tmp_path, monkeypatch):
    # Sofortiger Ausfall (ok_batches=0): kein einziger Key uebersetzt. Wuerde jetzt
    # geschrieben, laege da eine nagelneue Datei mit 60 leeren Strings — die sieht aus
    # wie eine Uebersetzung, ist aber keine, und ueberschriebe beim naechsten Lauf nichts.
    settings = _project(tmp_path)
    t = DyingTranslator(deepl.ConnectionException("down"), ok_batches=0)
    monkeypatch.setattr(core, "load_api_key", lambda: "key")
    monkeypatch.setattr(core.deepl, "DeepLClient", lambda key: t)
    monkeypatch.setattr(
        core,
        "load_supported_languages",
        lambda tr, p: {"EN-US": {"supports_formality": True}, "FR": {"supports_formality": True}},
    )

    result = core.translate_target(str(tmp_path / "de.json"), str(tmp_path), settings)

    assert result["aborted"]
    assert not (tmp_path / "en-us.json").exists()


def test_total_failure_leaves_an_existing_file_untouched(tmp_path, monkeypatch):
    settings = _project(tmp_path)
    (tmp_path / "en-us.json").write_text(json.dumps({"0": "hand-written"}), encoding="utf-8")
    t = DyingTranslator(deepl.ConnectionException("down"), ok_batches=0)
    monkeypatch.setattr(core, "load_api_key", lambda: "key")
    monkeypatch.setattr(core.deepl, "DeepLClient", lambda key: t)
    monkeypatch.setattr(
        core,
        "load_supported_languages",
        lambda tr, p: {"EN-US": {"supports_formality": True}, "FR": {"supports_formality": True}},
    )

    core.translate_target(str(tmp_path / "de.json"), str(tmp_path), settings)

    # Kein Ausduennen, kein Leerschreiben — die Datei ist exakt so, wie sie war.
    assert json.loads((tmp_path / "en-us.json").read_text(encoding="utf-8")) == {"0": "hand-written"}


def test_run_reports_the_abort_and_exits_nonzero(tmp_path, monkeypatch, capsys):
    settings = _project(tmp_path)
    t = DyingTranslator(deepl.ConnectionException("network is down"), ok_batches=1)
    monkeypatch.setattr(core, "load_api_key", lambda: "key")
    monkeypatch.setattr(core.deepl, "DeepLClient", lambda key: t)
    monkeypatch.setattr(
        core,
        "load_supported_languages",
        lambda tr, p: {"EN-US": {"supports_formality": True}, "FR": {"supports_formality": True}},
    )

    code = core.run(str(tmp_path / "de.json"), str(tmp_path), settings)

    assert code == 1
    out = capsys.readouterr().out
    assert "ABORTED" in out.upper()
    assert "saved" in out.lower()  # der Nutzer muss wissen, dass die Arbeit da ist


def test_usage_failure_does_not_kill_a_finished_run(tmp_path, monkeypatch, capsys):
    # Ein Lauf, der fertig ist und geschrieben hat, darf nicht am kosmetischen
    # Kontingent-Abruf am Ende noch scheitern.
    (tmp_path / "de.json").write_text(json.dumps({"a": "Hallo"}), encoding="utf-8")
    settings = build_settings({"source_lang": "DE", "output_languages": ["EN-US"]})

    class OkButNoUsage:
        def translate_text(self, text, **kwargs):
            return [_Result(t) for t in text] if isinstance(text, list) else _Result(text)

        def get_usage(self):
            raise deepl.ConnectionException("down")

    monkeypatch.setattr(core, "load_api_key", lambda: "key")
    monkeypatch.setattr(core.deepl, "DeepLClient", lambda key: OkButNoUsage())
    monkeypatch.setattr(core, "load_supported_languages", lambda tr, p: {"EN-US": {"supports_formality": True}})

    code = core.run(str(tmp_path / "de.json"), str(tmp_path), settings)

    assert code == 0
    assert json.loads((tmp_path / "en-us.json").read_text(encoding="utf-8"))["a"] == "Hallo"


# --- Glossar-Cache -----------------------------------------------------------


def test_transient_glossary_error_is_not_cached(monkeypatch):
    # Ein einzelner Timeout darf das Glossar nicht fuer den Rest des Prozesses
    # abschalten — im Web-Server waere es sonst bis zum Neustart stumm, und
    # doNotTranslate-Begriffe wuerden ohne jede Meldung uebersetzt.
    monkeypatch.setattr(core, "_GLOSSARY_LANGS", None)

    class Flaky:
        def __init__(self):
            self.calls = 0

        def get_glossary_languages(self):
            self.calls += 1
            if self.calls == 1:
                raise deepl.ConnectionException("timeout")
            return [type("P", (), {"source_lang": "DE", "target_lang": "EN"})()]

    t = Flaky()
    with pytest.raises(deepl.DeepLException):
        core.glossary_supported(t, "DE", "EN-US")

    # Zweiter Versuch fragt wirklich neu nach — und findet das Glossar.
    assert core.glossary_supported(t, "DE", "EN-US") is True
    assert t.calls == 2


# --- Wie der Fehler beim Nutzer ankommt --------------------------------------


def test_web_shows_a_message_instead_of_a_500(tmp_path, monkeypatch):
    # Der haeufigste Fall: falscher Key im Wizard, oder der Rechner ist offline.
    # Frueher: Werkzeug-500 mit Traceback in der Konsole und nichts im Browser.
    flask = pytest.importorskip("flask")  # noqa: F841
    from deepl_i18n.web.app import create_app

    (tmp_path / "en.json").write_text(json.dumps({"a": "Hi"}), encoding="utf-8")
    cfg = {
        "source_lang": "EN",
        "output_languages": ["DE"],
        "targets": {"app": {"input_path": str(tmp_path / "en.json"), "output_dir": str(tmp_path)}},
    }
    (tmp_path / "config.json").write_text(json.dumps(cfg), encoding="utf-8")

    # Nichts weiter gemockt: der erste echte API-Kontakt ist die Sprachliste (kein Cache
    # im frischen Verzeichnis) — genau dort schlug frueher der ungefangene Fehler durch.
    monkeypatch.setattr(core, "load_api_key", lambda: "key")
    monkeypatch.setattr(core.deepl, "DeepLClient", lambda key: DyingTranslator(deepl.AuthorizationException("nope")))

    client = create_app(config_path=str(tmp_path / "config.json")).test_client()
    r = client.post("/translate", data={"target": "app"})

    assert r.status_code == 200  # kein 500
    body = r.data.decode()
    assert "not reachable" in body.lower()
    assert "key" in body.lower()


def test_cli_prints_a_message_instead_of_a_traceback(monkeypatch, capsys):
    from deepl_i18n import cli

    def boom(args):
        raise ApiError("DeepL quota exhausted — no characters left.")

    monkeypatch.setitem(cli._COMMANDS, "usage", boom)
    code = cli.main(["usage"])

    assert code == 1
    assert "quota exhausted" in capsys.readouterr().out.lower()
