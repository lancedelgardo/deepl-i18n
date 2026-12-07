"""gettext .po Uebersetzung — offline mit gemocktem DeepL."""

import pytest

pytest.importorskip("polib")
import polib  # noqa: E402

import deepl_i18n.core as core  # noqa: E402
import deepl_i18n.gettext_po as gp  # noqa: E402
from deepl_i18n.core import build_settings  # noqa: E402


class _Char:
    valid = True
    count = 1
    limit = 500_000


class _Usage:
    character = _Char()


class _Result:
    def __init__(self, text):
        self.text = text
        self.billed_characters = len(text)
        self.detected_source_lang = "EN"


class FakeTranslator:
    def __init__(self, key=None):
        pass

    def translate_text(self, text, **kwargs):
        return [_Result(t) for t in text] if isinstance(text, list) else _Result(text)

    def get_usage(self):
        return _Usage()


def _mock(monkeypatch, langs=("DE",)):
    # gettext_po bindet die Namen per `from .core import ...` -> im gp-Modul patchen
    monkeypatch.setattr(gp, "load_api_key", lambda: "key")
    monkeypatch.setattr(gp, "load_supported_languages", lambda t, p: {c: {"supports_formality": True} for c in langs})
    monkeypatch.setattr(core.deepl, "DeepLClient", FakeTranslator)  # deepl-Modul wird geteilt


def _po(tmp_path, plural_forms=2):
    po = polib.POFile()
    po.metadata = {
        "Language": "de",
        "Content-Type": "text/plain; charset=utf-8",
        "Plural-Forms": f"nplurals={plural_forms}; plural=(n != 1);",
    }
    po.append(polib.POEntry(msgid="Open", msgstr=""))  # untranslated
    po.append(polib.POEntry(msgid="Save", msgstr="Speichern"))  # already done
    po.append(
        polib.POEntry(
            msgid="%d file",
            msgid_plural="%d files",
            msgstr_plural={i: "" for i in range(plural_forms)},
        )
    )
    p = tmp_path / "de.po"
    po.save(str(p))
    return str(p)


def test_po_fills_empty_msgstr(tmp_path, monkeypatch, capsys):
    _mock(monkeypatch)
    path = _po(tmp_path)
    rc = gp.run_po(path, build_settings({"source_lang": "EN"}), "EN", None)
    assert rc == 0
    by = {e.msgid: e for e in polib.pofile(path)}
    assert by["Open"].msgstr == "Open"  # leer -> gefuellt (Identity-Fake)
    assert by["Save"].msgstr == "Speichern"  # unveraendert (schon uebersetzt)
    plural = by["%d file"]
    assert plural.msgstr_plural[0] == "%d file"
    assert plural.msgstr_plural[1] == "%d files"
    assert "fuzzy" not in plural.flags  # 2 Formen -> nicht fuzzy


def test_po_marks_manyform_plural_fuzzy(tmp_path, monkeypatch, capsys):
    _mock(monkeypatch)
    path = _po(tmp_path, plural_forms=3)  # z.B. Polnisch
    gp.run_po(path, build_settings({"source_lang": "EN"}), "EN", None)
    plural = next(e for e in polib.pofile(path) if e.msgid == "%d file")
    assert len(plural.msgstr_plural) == 3
    assert "fuzzy" in plural.flags  # >2 Formen -> zur Kontrolle markiert


def test_po_target_inferred_from_header(tmp_path, monkeypatch, capsys):
    _mock(monkeypatch, langs=("DE",))
    path = _po(tmp_path)
    # keine --target-lang -> aus 'Language: de' -> DE
    rc = gp.run_po(path, build_settings({"source_lang": "EN"}), "EN", None)
    assert rc == 0
    assert next(e for e in polib.pofile(path) if e.msgid == "Open").msgstr == "Open"


def test_translate_po_does_not_mutate_settings(tmp_path):
    # Regression Q5: translate_po_file darf die source_lang des uebergebenen settings-Objekts
    # nicht ueberschreiben — es arbeitet auf einer Kopie.
    settings = build_settings({"source_lang": "EN", "output_languages": ["FR"]})
    po = polib.POFile()
    po.append(polib.POEntry(msgid="hi", msgstr="salut"))  # schon uebersetzt -> nichts zu tun
    supported = {"FR": {"supports_formality": False}}
    gp.translate_po_file(None, po, str(tmp_path / "fr.po"), "DE", "FR", settings, supported, False, False)
    assert settings.source_lang == "EN"  # nicht auf "DE" mutiert
