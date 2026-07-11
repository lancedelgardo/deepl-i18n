"""gettext .po/.pot Uebersetzung — eigener Pfad (nicht das generische Format-Interface).

Bei gettext ist der Quelltext die `msgid` (der Schluessel), nicht der Wert — deshalb passt
es nicht in die master-datei-+-zieldateien-Pipeline. Hier fuellen wir leere `msgstr`
in-place aus dem `msgid` via DeepL, wobei die restliche Maschinerie (Batch, Dedup, Glossar,
Platzhalter-Integritaet) aus core.py wiederverwendet wird.

Plurale (msgid_plural / msgstr[0..n]): Singularform aus msgid, weitere Formen aus
msgid_plural. Bei Sprachen mit mehr als 2 Pluralformen (z.B. Polnisch, Arabisch) laesst sich
das nicht korrekt aus 2 englischen Formen ableiten — solche Eintraege werden `fuzzy`
markiert (zur menschlichen Nachkontrolle).

Optionales Extra: pip install deepl-i18n[po]  (polib).
"""

import os

import deepl

from .core import (
    ConfigError,
    _backup_if_requested,
    _create_glossary_for_lang,
    load_api_key,
    load_supported_languages,
    print_usage,
    translate_missing_batched,
)


def _polib():
    try:
        import polib
    except ImportError:
        raise ConfigError("gettext-.po-Unterstuetzung braucht polib: pip install deepl-i18n[po]")
    return polib


def _infer_target_lang(po, path, explicit):
    """Zielsprache bestimmen: explizit > .po-Header 'Language' > Dateiname."""
    if explicit:
        return explicit.upper()
    lang = (po.metadata or {}).get("Language", "").strip()
    if lang:
        return lang.upper().replace("_", "-")
    stem = os.path.splitext(os.path.basename(path))[0]
    return stem.upper().replace("_", "-")


def _entry_needs(entry, override):
    """True, wenn der Eintrag (noch) uebersetzt werden muss."""
    if entry.obsolete or entry.msgid == "":
        return False
    if entry.msgid_plural:
        forms = entry.msgstr_plural or {}
        return override or not forms or any(not (forms.get(i) or "").strip() for i in forms)
    return override or not (entry.msgstr or "").strip()


def translate_po_file(translator, po, path, source_lang, target_lang, settings, supported, override, backup):
    """Uebersetzt eine bereits geladene .po (polib.POFile) in-place. Rueckgabe: Ergebnis-dict."""
    result = {"path": path, "target_lang": target_lang}
    if target_lang not in supported:
        result["status"] = "unsupported"
        return result

    settings.source_lang = source_lang  # fuer den DeepL-Call
    supports_formality = supported[target_lang]["supports_formality"]

    todo = [e for e in po if _entry_needs(e, override)]
    if not todo:
        result.update(status="nothing", count=0, billed=0, warnings=[], fuzzy_plurals=0)
        return result

    # Eindeutige Quelltexte (msgid + msgid_plural) einsammeln
    source_texts = []
    for e in todo:
        source_texts.append(e.msgid)
        if e.msgid_plural:
            source_texts.append(e.msgid_plural)
    missing = [(t, t) for t in dict.fromkeys(source_texts)]

    glossary_obj, _ = _create_glossary_for_lang(translator, target_lang, settings)
    stats = {"billed": 0}
    warnings = []
    try:
        tmap = translate_missing_batched(
            translator,
            target_lang,
            missing,
            supports_formality,
            settings,
            warnings=warnings,
            glossary=glossary_obj,
            stats=stats,
        )
    finally:
        if glossary_obj is not None:
            try:
                translator.delete_glossary(glossary_obj)
            except Exception:
                pass

    fuzzy_plurals = 0
    for e in todo:
        if e.msgid_plural:
            forms = e.msgstr_plural or {0: "", 1: ""}
            singular = tmap.get(e.msgid, "")
            plural = tmap.get(e.msgid_plural, "")
            for i in sorted(forms.keys()):
                e.msgstr_plural[i] = singular if i == 0 else plural
            if len(forms) > 2:  # >2 Formen -> aus 2 Quellen nicht sicher ableitbar
                if "fuzzy" not in e.flags:
                    e.flags.append("fuzzy")
                fuzzy_plurals += 1
        else:
            e.msgstr = tmap.get(e.msgid, "")

    _backup_if_requested(path, backup)
    po.save(path)
    result.update(
        status="translated", count=len(todo), billed=stats["billed"], warnings=warnings, fuzzy_plurals=fuzzy_plurals
    )
    return result


def run_po(path, settings, source_lang, target_lang=None, override=False, backup=False):
    """CLI-Einstieg: eine .po-Datei oder ein Verzeichnis voller .po-Dateien uebersetzen."""
    polib = _polib()
    if not os.path.exists(path):
        print(f"FEHLER: Pfad nicht gefunden: {path}")
        return 1

    if os.path.isdir(path):
        files = sorted(os.path.join(root, nm) for root, _, names in os.walk(path) for nm in names if nm.endswith(".po"))
    else:
        files = [path]
    if not files:
        print("Keine .po-Dateien gefunden.")
        return 0

    translator = deepl.Translator(load_api_key())
    supported = load_supported_languages(translator, os.path.join(os.getcwd(), "supported_languages.json"))

    total_billed = 0
    all_warnings = []
    for f in files:
        po = polib.pofile(f)
        tlang = _infer_target_lang(po, f, target_lang)
        res = translate_po_file(translator, po, f, source_lang, tlang, settings, supported, override, backup)

        name = os.path.basename(f)
        if res["status"] == "unsupported":
            print(f"  {name} [{tlang}]: von DeepL nicht unterstuetzt — uebersprungen")
        elif res["status"] == "nothing":
            print(f"  {name} [{tlang}]: nichts zu tun")
        else:
            note = f", {res['fuzzy_plurals']} Plural-Eintraege als fuzzy markiert" if res["fuzzy_plurals"] else ""
            print(f"  {name} [{tlang}]: {res['count']} Eintraege uebersetzt{note}")
            total_billed += res["billed"]
            all_warnings.extend(res["warnings"])

    print(f"\nFertig. Diesen Lauf abgerechnet: {total_billed:,} Zeichen.")
    if all_warnings:
        print(f"{len(all_warnings)} Platzhalter-Warnung(en):")
        for w in all_warnings[:20]:
            print(f"  - {w}")
        if len(all_warnings) > 20:
            print(f"  ... und {len(all_warnings) - 20} weitere")
    print_usage(translator)
    return 0
