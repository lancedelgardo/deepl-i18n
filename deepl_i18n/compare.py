"""Vergleicht lokale Modell-Uebersetzungen mit den bestehenden (DeepL-)Dateien.

Schreibt NICHTS. Zeigt pro Key: Quelle -> DeepL -> lokales Modell.
"""

import os

from . import formats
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
    fmt = formats.get_format_by_name(settings.file_format) if settings.file_format else formats.get_format_by_name("json")
    ext = fmt.extensions[0]

    src_name = settings.filename_overrides.get(settings.source_lang, settings.source_lang.lower())
    src_path = os.path.join(output_dir, f"{src_name}.{ext}")
    if not os.path.exists(src_path):
        print(f"FEHLER: Quell-Datei nicht gefunden: {src_path}")
        return 1
    source = flatten(fmt.load(src_path))

    ref_name = settings.filename_overrides.get(lang, lang.lower())
    ref_path = os.path.join(output_dir, f"{ref_name}.{ext}")
    ref = flatten(fmt.load(ref_path)) if os.path.exists(ref_path) else {}

    if not check_server(model):
        return 1

    print(f"\nVergleich {lang}  |  Modell: {model}\n" + "=" * 70)
    for key, src in source.items():
        loc, warn = translate_text_local(model, lang, src)
        print(f"\n[{key}]")
        print(f"  {settings.source_lang:6s}: {src}")
        print(f"  DeepL : {ref.get(key, '(fehlt)')}")
        print(f"  Lokal : {loc}")
        if warn:
            print(f"  !! WARN: {warn}")
    return 0
