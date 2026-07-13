"""Vergleicht lokale Modell-Uebersetzungen mit DeepL.

Schreibt NICHTS. Zeigt pro Key: Quelle -> DeepL (live) -> lokales Modell, und
zusaetzlich den Inhalt der vorhandenen Zieldatei, falls es eine gibt.

DeepL wird echt aufgerufen und verbraucht Kontingent — vorher wird angezeigt,
wie viele Zeichen gesendet werden. Frueher stand in der DeepL-Spalte einfach der
Inhalt der Zieldatei; hat vorher `local` diese Datei geschrieben, verglich sich
das Modell also mit sich selbst.
"""

import os

import deepl

from . import core, formats
from . import local as local_mod
from .local import DEFAULT_MODEL, check_server, translate_text_local


def flatten(obj, prefix=""):
    out = {}
    for k, v in obj.items():
        nk = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out.update(flatten(v, nk))
        elif isinstance(v, str):
            out[nk] = v
    return out


def run_compare(output_dir, settings, lang, model=DEFAULT_MODEL):
    local_mod.SETTINGS = settings  # Kontext + Platzhalter-Regex fuers lokale Modell

    # compare hat keinen input_path -> Format aus settings.file_format (Default json)
    fmt = formats.get_format_by_name(settings.file_format or "json")
    ext = fmt.extensions[0]

    src_name = settings.filename_overrides.get(settings.source_lang, settings.source_lang.lower())
    src_path = os.path.join(output_dir, f"{src_name}.{ext}")
    if not os.path.exists(src_path):
        print(f"FEHLER: Quell-Datei nicht gefunden: {src_path}")
        return 1
    source = flatten(fmt.load(src_path))
    if not source:
        print(f"FEHLER: Quell-Datei enthaelt keine Strings: {src_path}")
        return 1

    ref_name = settings.filename_overrides.get(lang, lang.lower())
    ref_path = os.path.join(output_dir, f"{ref_name}.{ext}")
    ref = flatten(fmt.load(ref_path)) if os.path.exists(ref_path) else {}

    translator = deepl.Translator(core.load_api_key())
    supported = core.load_supported_languages(translator, os.path.join(output_dir, "supported_languages.json"))
    if lang not in supported:
        print(f"FEHLER: Sprache {lang} wird von DeepL nicht unterstuetzt.")
        return 1

    chars = sum(len(t) for t in source.values())
    print(f"DeepL live: {len(source)} Keys, {chars:,} Zeichen — wird vom Kontingent abgezogen.")

    if not check_server(model):
        return 1

    glossary_obj, note = core.create_glossary_for_lang(translator, lang, settings)
    if note:
        print(note)
    stats = {"billed": 0}
    try:
        deepl_texts = core.translate_missing_batched(
            translator,
            lang,
            list(source.items()),
            supported[lang]["supports_formality"],
            settings,
            glossary=glossary_obj,
            stats=stats,
        )
    finally:
        if glossary_obj is not None:
            try:
                translator.delete_glossary(glossary_obj)
            except Exception:
                pass

    print(f"\nVergleich {lang}  |  Modell: {model}\n" + "=" * 70)
    for key, src in source.items():
        loc, warn = translate_text_local(model, lang, src)
        print(f"\n[{key}]")
        print(f"  {settings.source_lang:6s}: {src}")
        print(f"  DeepL : {deepl_texts.get(key, '(fehlt)')}")
        print(f"  Lokal : {loc}")
        if ref:
            print(f"  Datei : {ref.get(key, '(fehlt)')}  ({os.path.basename(ref_path)})")
        if warn:
            print(f"  !! WARN: {warn}")

    print(f"\nDiesen Lauf bei DeepL abgerechnet: {stats['billed']:,} Zeichen.")
    return 0
