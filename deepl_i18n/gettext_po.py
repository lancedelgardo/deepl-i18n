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
from dataclasses import replace

import deepl

from . import console
from .core import (
    ConfigError,
    _backup_if_requested,
    create_glossary_for_lang,
    load_api_key,
    load_supported_languages,
    print_usage,
    translate_missing_batched,
)


def _polib():
    try:
        import polib
    except ImportError:
        raise ConfigError("gettext .po support requires polib: pip install deepl-i18n[po]")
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

    # Lokale KOPIE mit der Quellsprache dieses Laufs, statt das uebergebene settings-Objekt
    # zu mutieren: der Aufrufer (und ein evtl. paralleler Nutzer desselben Objekts) sieht
    # sonst eine fremde source_lang. replace() erzeugt eine flache Kopie des Dataclass.
    settings = replace(settings, source_lang=source_lang)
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

    glossary_obj, _ = create_glossary_for_lang(translator, target_lang, settings)
    stats = {"billed": 0}
    warnings = []
    failures = []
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
            failures=failures,
        )
    finally:
        if glossary_obj is not None:
            try:
                translator.delete_glossary(glossary_obj)
            except Exception:
                pass

    # Gescheiterte Texte fehlen in tmap. Den Eintrag dann NICHT anfassen — ein leerer
    # msgstr waere schlimmer als der Ist-Zustand (gettext faellt sonst auf die msgid zurueck,
    # ein leerer msgstr gilt aber als "uebersetzt zu nichts").
    fuzzy_plurals = 0
    translated = 0
    for e in todo:
        if e.msgid_plural:
            if e.msgid not in tmap or e.msgid_plural not in tmap:
                continue
            forms = e.msgstr_plural or {0: "", 1: ""}
            singular = tmap[e.msgid]
            plural = tmap[e.msgid_plural]
            for i in sorted(forms.keys()):
                e.msgstr_plural[i] = singular if i == 0 else plural
            if len(forms) > 2:  # >2 Formen -> aus 2 Quellen nicht sicher ableitbar
                if "fuzzy" not in e.flags:
                    e.flags.append("fuzzy")
                fuzzy_plurals += 1
        else:
            if e.msgid not in tmap:
                continue
            e.msgstr = tmap[e.msgid]
        translated += 1

    _backup_if_requested(path, backup)
    po.save(path)
    result.update(
        status="translated",
        count=translated,
        billed=stats["billed"],
        warnings=warnings,
        failures=failures,
        fuzzy_plurals=fuzzy_plurals,
    )
    return result


def run_po(path, settings, source_lang, target_lang=None, override=False, backup=False):
    """CLI-Einstieg: eine .po-Datei oder ein Verzeichnis voller .po-Dateien uebersetzen."""
    polib = _polib()
    if not os.path.exists(path):
        print(f"ERROR: Path not found: {path}")
        return 1

    if os.path.isdir(path):
        files = sorted(os.path.join(root, nm) for root, _, names in os.walk(path) for nm in names if nm.endswith(".po"))
    else:
        files = [path]
    if not files:
        print("No .po files found.")
        return 0

    translator = deepl.DeepLClient(load_api_key())
    supported = load_supported_languages(translator, os.path.join(os.getcwd(), "supported_languages.json"))

    total_billed = 0
    all_warnings = []
    all_failures = []
    for f in files:
        name = os.path.basename(f)
        try:
            po = polib.pofile(f)
        except Exception as e:  # noqa: BLE001 — eine kaputte Datei darf nicht den Lauf killen
            # Konsistent mit dem sonstigen per-Eintrag-Failure-Handling: melden,
            # als Fehlschlag vermerken (Exit != 0), aber die restlichen Dateien laufen weiter.
            print(f"  {name}: could not be parsed — skipped ({e})")
            all_failures.append(f"{name}: parse error ({e})")
            continue
        tlang = _infer_target_lang(po, f, target_lang)
        res = translate_po_file(translator, po, f, source_lang, tlang, settings, supported, override, backup)

        if res["status"] == "unsupported":
            print(f"  {name} [{tlang}]: not supported by DeepL — skipped")
        elif res["status"] == "nothing":
            print(f"  {name} [{tlang}]: nothing to do")
        else:
            note = f", {res['fuzzy_plurals']} plural entries marked fuzzy" if res["fuzzy_plurals"] else ""
            failed = res.get("failures") or []
            fail_note = f", {len(failed)} FAILED (left unchanged)" if failed else ""
            print(f"  {name} [{tlang}]: {res['count']} entries translated{note}{fail_note}")
            total_billed += res["billed"]
            all_warnings.extend(res["warnings"])
            all_failures.extend(failed)

    print(f"\nDone. Billed for this run: {total_billed:,} characters.")
    if all_failures:
        console.msg(f"{len(all_failures)} entry/entries FAILED and were left unchanged:", "error")
        for f in all_failures[:20]:
            console.msg(f"  - {f}", "warn")
        if len(all_failures) > 20:
            console.msg(f"  ... and {len(all_failures) - 20} more", "warn")
    if all_warnings:
        print(f"{len(all_warnings)} placeholder warning(s):")
        for w in all_warnings[:20]:
            print(f"  - {w}")
        if len(all_warnings) > 20:
            print(f"  ... and {len(all_warnings) - 20} more")
    print_usage(translator)
    return 1 if all_failures else 0
