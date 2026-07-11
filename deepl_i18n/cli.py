"""Einheitliche Kommandozeile fuer deepl-i18n.

    deepl-i18n translate <target> [--lang L] [--dry-run]
    deepl-i18n check <target> [--lang L]          # CI-Gate: Exit!=0 bei Problemen
    deepl-i18n usage
    deepl-i18n local <target> [--model M] [--single] [--chunk-size N] [--dry-run]
    deepl-i18n compare <target> --lang L [--model M]

<target> ist ein Schluessel aus 'targets' in der config.json. config.json,
config.json/.env werden im aktuellen Arbeitsverzeichnis gesucht (config auch via --config).
"""

import argparse
import sys

from . import __version__
from .core import ConfigError, build_settings, check_translations, get_target, load_config, print_usage, run


def _console_utf8():
    # Windows-Konsole auf UTF-8 zwingen, sonst crasht die Ausgabe nicht-lateinischer Zeichen
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def _load(args):
    """Config laden + Settings + Target aufloesen. Bricht bei ConfigError sauber ab.
    Ein `--glossary`-Argument ueberschreibt den Glossar-Pfad aus der config.json."""
    config = load_config(args.config)
    if getattr(args, "glossary", None):
        config["glossary"] = args.glossary
    if getattr(args, "file_format", None):
        config["file_format"] = args.file_format
    if getattr(args, "model_type", None):
        config["model_type"] = args.model_type
    settings = build_settings(config)
    target = get_target(config, args.target)
    return config, settings, target


def _add_target_arg(sub):
    sub.add_argument("target", help="Target-Schluessel aus 'targets' in der config.json")


def _add_format_arg(sub):
    sub.add_argument("--file-format", metavar="FMT", default=None,
                     help="Dateiformat erzwingen: json|yaml|properties|strings (sonst per Endung)")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="deepl-i18n",
        description="DeepL-first Uebersetzung von JSON-Lokalisierungsdateien.",
    )
    parser.add_argument("--version", action="version", version=f"deepl-i18n {__version__}")
    parser.add_argument("--config", metavar="PATH", default=None,
                        help="Pfad zur config.json (Default: ./config.json)")

    sub = parser.add_subparsers(dest="command", required=True)

    p_tr = sub.add_parser("translate", help="Fehlende Keys via DeepL uebersetzen")
    _add_target_arg(p_tr)
    p_tr.add_argument("--lang", metavar="CODE", default=None, help="Nur diese Zielsprache")
    p_tr.add_argument("--dry-run", action="store_true", help="Nur anzeigen, nichts schreiben/anfragen")
    p_tr.add_argument("--glossary", metavar="PATH", default=None, help="Glossar-Datei (ueberschreibt config)")
    p_tr.add_argument("--model-type", metavar="TYPE", default=None,
                      help="DeepL-Modell: quality_optimized|latency_optimized|prefer_quality_optimized")
    p_tr.add_argument("--override", action="store_true", help="Vorhandene Uebersetzungen neu uebersetzen")
    p_tr.add_argument("--backup", action="store_true", help="Vor dem Ueberschreiben .bak anlegen")
    _add_format_arg(p_tr)

    p_ck = sub.add_parser("check", help="Vollstaendigkeit + Platzhalter pruefen (Exit!=0 bei Problemen)")
    _add_target_arg(p_ck)
    p_ck.add_argument("--lang", metavar="CODE", default=None, help="Nur diese Zielsprache")
    _add_format_arg(p_ck)

    sub.add_parser("usage", help="DeepL-Kontingent anzeigen")

    p_lo = sub.add_parser("local", help="Fehlende Keys via lokalem LLM (LM Studio) uebersetzen")
    _add_target_arg(p_lo)
    p_lo.add_argument("--lang", metavar="CODE", default=None, help="Nur diese Zielsprache")
    p_lo.add_argument("--model", metavar="NAME", default=None, help="LM-Studio-Modell")
    p_lo.add_argument("--single", action="store_true", help="Key-fuer-Key statt Batch")
    p_lo.add_argument("--chunk-size", type=int, default=None, metavar="N", help="Keys pro Batch-Request")
    p_lo.add_argument("--dry-run", action="store_true", help="Nur anzeigen, nichts schreiben/anfragen")
    p_lo.add_argument("--glossary", metavar="PATH", default=None, help="Glossar-Datei (ueberschreibt config)")
    p_lo.add_argument("--override", action="store_true", help="Vorhandene Uebersetzungen neu uebersetzen")
    p_lo.add_argument("--backup", action="store_true", help="Vor dem Ueberschreiben .bak anlegen")
    _add_format_arg(p_lo)

    p_wa = sub.add_parser("watch", help="Quelldatei beobachten und bei Aenderung via DeepL uebersetzen")
    _add_target_arg(p_wa)
    p_wa.add_argument("--lang", metavar="CODE", default=None, help="Nur diese Zielsprache")
    p_wa.add_argument("--interval", type=float, default=2.0, metavar="SEC",
                      help="Poll-Intervall in Sekunden (Default 2)")
    p_wa.add_argument("--glossary", metavar="PATH", default=None, help="Glossar-Datei (ueberschreibt config)")
    p_wa.add_argument("--override", action="store_true", help="Vorhandene Uebersetzungen neu uebersetzen")
    p_wa.add_argument("--backup", action="store_true", help="Vor dem Ueberschreiben .bak anlegen")
    _add_format_arg(p_wa)

    p_cmp = sub.add_parser("compare", help="Lokales Modell vs. DeepL vergleichen (nur Anzeige)")
    _add_target_arg(p_cmp)
    p_cmp.add_argument("--lang", metavar="CODE", required=True, help="Zielsprache")
    p_cmp.add_argument("--model", metavar="NAME", default=None, help="LM-Studio-Modell")
    p_cmp.add_argument("--glossary", metavar="PATH", default=None, help="Glossar-Datei (ueberschreibt config)")
    _add_format_arg(p_cmp)

    p_gl = sub.add_parser("glossary", help="DeepL-Glossare verwalten / Glossar-Datei pruefen")
    gsub = p_gl.add_subparsers(dest="glossary_command", required=True)
    gsub.add_parser("list", help="Auf DeepL gespeicherte Glossare auflisten")
    p_gdel = gsub.add_parser("delete", help="Glossar(e) auf DeepL loeschen")
    p_gdel.add_argument("id", nargs="?", default=None, help="Glossar-ID")
    p_gdel.add_argument("--all", action="store_true", help="ALLE Glossare loeschen")
    p_gck = gsub.add_parser("check", help="Glossar-Datei validieren + Eintraege je Sprache zeigen")
    _add_target_arg(p_gck)
    p_gck.add_argument("--glossary", metavar="PATH", default=None, help="Glossar-Datei (ueberschreibt config)")

    return parser


def _cmd_translate(args):
    _, settings, target = _load(args)
    lang = args.lang.upper() if args.lang else None
    return run(target["input_path"], target["output_dir"], settings,
               dry_run=args.dry_run, lang_filter=lang,
               override=args.override, backup=args.backup)


def _cmd_check(args):
    _, settings, target = _load(args)
    lang = args.lang.upper() if args.lang else None
    issues = check_translations(target["input_path"], target["output_dir"], settings, lang_filter=lang)
    if not issues:
        print("OK — keine Probleme gefunden.")
        return 0
    print(f"{len(issues)} Problem(e) gefunden:")
    for issue in issues:
        print(f"  - {issue}")
    return 1


def _cmd_usage(args):
    print_usage()
    return 0


def _cmd_local(args):
    from . import local as local_mod
    _, settings, target = _load(args)
    lang = args.lang.upper() if args.lang else None
    model = args.model or local_mod.DEFAULT_MODEL
    chunk_size = args.chunk_size if args.chunk_size else local_mod.BATCH_SIZE
    return local_mod.run_local(
        target["input_path"], target["output_dir"], settings, model,
        dry_run=args.dry_run, lang_filter=lang, single=args.single, chunk_size=chunk_size,
        override=args.override, backup=args.backup,
    )


def _cmd_compare(args):
    from . import local as local_mod
    from .compare import run_compare
    _, settings, target = _load(args)
    model = args.model or local_mod.DEFAULT_MODEL
    return run_compare(target["output_dir"], settings, args.lang.upper(), model=model)


def _cmd_watch(args):
    import os
    import time
    _, settings, target = _load(args)
    lang = args.lang.upper() if args.lang else None
    input_path = target["input_path"]
    print(f"Beobachte {input_path} (Intervall {args.interval}s). Strg+C zum Beenden.")
    last_mtime = None
    try:
        while True:
            try:
                mtime = os.path.getmtime(input_path)
            except OSError:
                mtime = None
            if mtime is not None and mtime != last_mtime:
                if last_mtime is not None:
                    print(f"\n--- Aenderung erkannt: {input_path} ---")
                last_mtime = mtime
                run(target["input_path"], target["output_dir"], settings,
                    dry_run=False, lang_filter=lang,
                    override=args.override, backup=args.backup)
                print("\nBeobachte weiter... (Strg+C zum Beenden)")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nBeendet.")
        return 0


def _cmd_glossary(args):
    import deepl
    from .core import build_glossary_entries, load_api_key

    if args.glossary_command == "list":
        translator = deepl.Translator(load_api_key())
        glossaries = translator.list_glossaries()
        if not glossaries:
            print("Keine Glossare auf DeepL gespeichert.")
            return 0
        print(f"{len(glossaries)} Glossar(e):")
        for g in glossaries:
            print(f"  {g.glossary_id}  {g.name}  [{g.source_lang}->{g.target_lang}]  "
                  f"{g.entry_count} Eintraege")
        return 0

    if args.glossary_command == "delete":
        translator = deepl.Translator(load_api_key())
        if args.all:
            glossaries = translator.list_glossaries()
            for g in glossaries:
                translator.delete_glossary(g)
            print(f"{len(glossaries)} Glossar(e) geloescht.")
            return 0
        if not args.id:
            print("FEHLER: Glossar-ID angeben oder --all verwenden.")
            return 1
        translator.delete_glossary(args.id)
        print(f"Glossar {args.id} geloescht.")
        return 0

    # check: Glossar-Datei validieren + Eintraege je Sprache zeigen (keine API-Aufrufe)
    _, settings, _ = _load(args)
    if not settings.glossary:
        print("Kein Glossar konfiguriert (config 'glossary' oder --glossary).")
        return 1
    dnt = settings.glossary.get("doNotTranslate", [])
    print(f"doNotTranslate: {len(dnt)} Begriff(e){':' if dnt else ''} {', '.join(dnt)}")
    print(f"terms: {len(settings.glossary.get('terms', {}))} Begriff(e)")
    print("\nEintraege je Zielsprache:")
    for lang in settings.output_languages:
        entries = build_glossary_entries(settings.glossary, lang)
        print(f"  {lang:6s}  {len(entries)} Eintraege")
    return 0


_COMMANDS = {
    "translate": _cmd_translate,
    "check": _cmd_check,
    "usage": _cmd_usage,
    "local": _cmd_local,
    "compare": _cmd_compare,
    "watch": _cmd_watch,
    "glossary": _cmd_glossary,
}


def main(argv=None):
    _console_utf8()
    args = build_parser().parse_args(argv)
    handler = _COMMANDS[args.command]
    try:
        return handler(args) or 0
    except ConfigError as e:
        print(f"FEHLER: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
