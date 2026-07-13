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

from . import __version__, console
from .core import (
    ConfigError,
    build_settings,
    check_translations,
    estimate,
    get_target,
    load_config,
    print_usage,
    run,
    translate_target,
)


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


def _target_completer(prefix, parsed_args, **kwargs):
    """Vervollstaendigt Target-Namen aus der config.json (fuer argcomplete)."""
    try:
        from .core import load_config, target_names

        config = load_config(getattr(parsed_args, "config", None))
        return [t for t in target_names(config) if t.startswith(prefix)]
    except Exception:
        return []


def _add_target_arg(sub):
    arg = sub.add_argument("target", help="Target-Schluessel aus 'targets' in der config.json")
    arg.completer = _target_completer  # wird ohne argcomplete ignoriert
    return arg


def _add_format_arg(sub):
    sub.add_argument(
        "--file-format",
        metavar="FMT",
        default=None,
        help="Dateiformat erzwingen: json|yaml|properties|strings (sonst per Endung)",
    )


def _global_parser():
    """Globale Flags, die vor UND nach dem Subcommand stehen duerfen.

    default=SUPPRESS ist entscheidend: ohne das wuerde der Subparser beim Parsen
    seinen eigenen Default (None) in die Namespace schreiben und damit ein
    `--config` ueberschreiben, das schon vor dem Subcommand gesetzt wurde.
    """
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--config",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help="Pfad zur config.json (Default: ./config.json)",
    )
    return parent


def build_parser():
    globals_parent = _global_parser()
    parser = argparse.ArgumentParser(
        prog="deepl-i18n",
        description="DeepL-first Uebersetzung von JSON-Lokalisierungsdateien.",
    )
    parser.add_argument("--version", action="version", version=f"deepl-i18n {__version__}")
    parser.add_argument("--config", metavar="PATH", default=None, help="Pfad zur config.json (Default: ./config.json)")

    sub = parser.add_subparsers(dest="command", required=True)

    def add_cmd(name, **kwargs):
        return sub.add_parser(name, parents=[globals_parent], **kwargs)

    p_tr = add_cmd("translate", help="Fehlende Keys via DeepL uebersetzen")
    _add_target_arg(p_tr)
    p_tr.add_argument("--lang", metavar="CODE", default=None, help="Nur diese Zielsprache")
    p_tr.add_argument("--dry-run", action="store_true", help="Nur anzeigen, nichts schreiben/anfragen")
    p_tr.add_argument("--glossary", metavar="PATH", default=None, help="Glossar-Datei (ueberschreibt config)")
    p_tr.add_argument(
        "--model-type",
        metavar="TYPE",
        default=None,
        help="DeepL-Modell: quality_optimized|latency_optimized|prefer_quality_optimized",
    )
    p_tr.add_argument("--override", action="store_true", help="Vorhandene Uebersetzungen neu uebersetzen")
    p_tr.add_argument("--backup", action="store_true", help="Vor dem Ueberschreiben .bak anlegen")
    p_tr.add_argument(
        "--parallel",
        type=int,
        default=1,
        metavar="N",
        help="N Zielsprachen gleichzeitig uebersetzen (Default 1)",
    )
    p_tr.add_argument("--json", action="store_true", help="Ergebnis als JSON ausgeben (fuer Skripte/CI)")
    _add_format_arg(p_tr)

    p_ck = add_cmd("check", help="Vollstaendigkeit + Platzhalter pruefen (Exit!=0 bei Problemen)")
    _add_target_arg(p_ck)
    p_ck.add_argument("--lang", metavar="CODE", default=None, help="Nur diese Zielsprache")
    p_ck.add_argument("--json", action="store_true", help="Ergebnis als JSON ausgeben")
    _add_format_arg(p_ck)

    add_cmd("usage", help="DeepL-Kontingent anzeigen")

    p_srv = add_cmd("serve", help="Lokale Web-UI starten (Dashboard + Upload-Wizard)")
    p_srv.add_argument("--port", type=int, default=8765, help="Port (Default 8765)")
    p_srv.add_argument("--host", default="127.0.0.1", help="Host (Default 127.0.0.1 — nur lokal)")
    p_srv.add_argument("--no-browser", action="store_true", help="Browser nicht automatisch oeffnen")

    p_po = add_cmd("po", help="gettext .po/.pot uebersetzen (fuellt leere msgstr via DeepL)")
    p_po.add_argument("path", help=".po-Datei oder Verzeichnis mit .po-Dateien")
    p_po.add_argument("--source-lang", default=None, help="Sprache der msgid (Default: config source_lang oder EN)")
    p_po.add_argument("--target-lang", default=None, help="Zielsprache (Default: aus .po-Header 'Language'/Dateiname)")
    p_po.add_argument("--glossary", metavar="PATH", default=None, help="Glossar-Datei (ueberschreibt config)")
    p_po.add_argument("--override", action="store_true", help="Auch vorhandene msgstr neu uebersetzen")
    p_po.add_argument("--backup", action="store_true", help="Vor dem Ueberschreiben .bak anlegen")

    p_lo = add_cmd(
        "local",
        aliases=["llm"],
        help="Fehlende Keys via OpenAI-kompatiblem LLM (lokal oder hosted) uebersetzen",
    )
    _add_target_arg(p_lo)
    p_lo.add_argument("--lang", metavar="CODE", default=None, help="Nur diese Zielsprache")
    p_lo.add_argument("--model", metavar="NAME", default=None, help="Modellname")
    p_lo.add_argument(
        "--base-url",
        metavar="URL",
        default=None,
        help="OpenAI-kompatibler Endpoint (Default: LM Studio localhost; env LLM_BASE_URL)",
    )
    p_lo.add_argument(
        "--api-key", metavar="KEY", default=None, help="API-Key fuer hosted Provider (OpenAI/Groq/...; env LLM_API_KEY)"
    )
    p_lo.add_argument("--single", action="store_true", help="Key-fuer-Key statt Batch")
    p_lo.add_argument("--chunk-size", type=int, default=None, metavar="N", help="Keys pro Batch-Request")
    p_lo.add_argument("--dry-run", action="store_true", help="Nur anzeigen, nichts schreiben/anfragen")
    p_lo.add_argument("--glossary", metavar="PATH", default=None, help="Glossar-Datei (ueberschreibt config)")
    p_lo.add_argument("--override", action="store_true", help="Vorhandene Uebersetzungen neu uebersetzen")
    p_lo.add_argument("--backup", action="store_true", help="Vor dem Ueberschreiben .bak anlegen")
    _add_format_arg(p_lo)

    p_wa = add_cmd("watch", help="Quelldatei beobachten und bei Aenderung via DeepL uebersetzen")
    _add_target_arg(p_wa)
    p_wa.add_argument("--lang", metavar="CODE", default=None, help="Nur diese Zielsprache")
    p_wa.add_argument(
        "--interval", type=float, default=2.0, metavar="SEC", help="Poll-Intervall in Sekunden (Default 2)"
    )
    p_wa.add_argument("--glossary", metavar="PATH", default=None, help="Glossar-Datei (ueberschreibt config)")
    p_wa.add_argument("--override", action="store_true", help="Vorhandene Uebersetzungen neu uebersetzen")
    p_wa.add_argument("--backup", action="store_true", help="Vor dem Ueberschreiben .bak anlegen")
    p_wa.add_argument(
        "--auto-commit", action="store_true", help="Nach jeder Uebersetzung git commit der Ausgabedateien"
    )
    _add_format_arg(p_wa)

    p_cmp = add_cmd("compare", help="LLM vs. DeepL vergleichen (nur Anzeige)")
    _add_target_arg(p_cmp)
    p_cmp.add_argument("--lang", metavar="CODE", required=True, help="Zielsprache")
    p_cmp.add_argument("--model", metavar="NAME", default=None, help="Modellname")
    p_cmp.add_argument("--base-url", metavar="URL", default=None, help="OpenAI-kompatibler Endpoint")
    p_cmp.add_argument("--api-key", metavar="KEY", default=None, help="API-Key fuer hosted Provider")
    p_cmp.add_argument("--glossary", metavar="PATH", default=None, help="Glossar-Datei (ueberschreibt config)")
    _add_format_arg(p_cmp)

    p_gl = add_cmd("glossary", help="DeepL-Glossare verwalten / Glossar-Datei pruefen")
    gsub = p_gl.add_subparsers(dest="glossary_command", required=True)
    gsub.add_parser("list", help="Auf DeepL gespeicherte Glossare auflisten")
    p_gdel = gsub.add_parser("delete", help="Glossar(e) auf DeepL loeschen")
    p_gdel.add_argument("id", nargs="?", default=None, help="Glossar-ID")
    p_gdel.add_argument("--all", action="store_true", help="ALLE Glossare loeschen")
    p_gck = gsub.add_parser(
        "check", parents=[globals_parent], help="Glossar-Datei validieren + Eintraege je Sprache zeigen"
    )
    _add_target_arg(p_gck)
    p_gck.add_argument("--glossary", metavar="PATH", default=None, help="Glossar-Datei (ueberschreibt config)")

    return parser


def _cmd_translate(args):
    import json

    _, settings, target = _load(args)
    lang = args.lang.upper() if args.lang else None
    if args.json:
        # Strukturierte JSON-Ausgabe: Dry-Run -> Schaetzung, sonst uebersetzen + Ergebnis
        if args.dry_run:
            data = estimate(target["input_path"], target["output_dir"], settings, lang_filter=lang)
        else:
            data = translate_target(
                target["input_path"],
                target["output_dir"],
                settings,
                lang_filter=lang,
                override=args.override,
                backup=args.backup,
            )
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    return run(
        target["input_path"],
        target["output_dir"],
        settings,
        dry_run=args.dry_run,
        lang_filter=lang,
        override=args.override,
        backup=args.backup,
        parallel=args.parallel,
    )


def _cmd_check(args):
    import json

    _, settings, target = _load(args)
    lang = args.lang.upper() if args.lang else None
    issues = check_translations(target["input_path"], target["output_dir"], settings, lang_filter=lang)
    if args.json:
        print(json.dumps({"ok": not issues, "issues": issues}, ensure_ascii=False, indent=2))
        return 0 if not issues else 1
    if not issues:
        console.msg("OK — keine Probleme gefunden.", "success")
        return 0
    console.msg(f"{len(issues)} Problem(e) gefunden:", "error")
    for issue in issues:
        console.msg(f"  - {issue}", "error")
    return 1


def _cmd_usage(args):
    print_usage()
    return 0


def _apply_llm_overrides(args, local_mod):
    if getattr(args, "base_url", None):
        local_mod.BASE_URL = args.base_url
    if getattr(args, "api_key", None):
        local_mod.API_KEY = args.api_key


def _cmd_local(args):
    from . import local as local_mod

    _apply_llm_overrides(args, local_mod)
    _, settings, target = _load(args)
    lang = args.lang.upper() if args.lang else None
    model = args.model or local_mod.DEFAULT_MODEL
    chunk_size = args.chunk_size if args.chunk_size else local_mod.BATCH_SIZE
    return local_mod.run_local(
        target["input_path"],
        target["output_dir"],
        settings,
        model,
        dry_run=args.dry_run,
        lang_filter=lang,
        single=args.single,
        chunk_size=chunk_size,
        override=args.override,
        backup=args.backup,
    )


def _cmd_compare(args):
    from . import local as local_mod
    from .compare import run_compare

    _apply_llm_overrides(args, local_mod)
    _, settings, target = _load(args)
    model = args.model or local_mod.DEFAULT_MODEL
    return run_compare(target["output_dir"], settings, args.lang.upper(), model=model)


def _git_commit(output_dir, message):
    """git add <output_dir> + commit. Best-effort: kein Git-Repo / nichts zu committen
    wird ruhig ignoriert."""
    import subprocess

    try:
        subprocess.run(["git", "add", output_dir], check=True, capture_output=True)
        result = subprocess.run(["git", "commit", "-m", message], capture_output=True, text=True)
        if result.returncode == 0:
            print("  Auto-Commit erstellt.")
        elif "nothing to commit" in (result.stdout + result.stderr):
            pass  # keine Aenderungen
        else:
            print(f"  Auto-Commit uebersprungen: {result.stderr.strip() or result.stdout.strip()}")
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"  Auto-Commit nicht moeglich (Git?): {e}")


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
                code = run(
                    target["input_path"],
                    target["output_dir"],
                    settings,
                    dry_run=False,
                    lang_filter=lang,
                    override=args.override,
                    backup=args.backup,
                )
                if args.auto_commit and code == 0:
                    _git_commit(target["output_dir"], "chore(i18n): update translations")
                print("\nBeobachte weiter... (Strg+C zum Beenden)")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nBeendet.")
        return 0


def _cmd_po(args):
    import os

    from .gettext_po import run_po

    config = {}
    if args.config or os.path.exists("config.json"):
        try:
            config = load_config(args.config)
        except ConfigError as e:
            print(f"FEHLER: {e}")
            return 1
    if args.glossary:
        config["glossary"] = args.glossary
    try:
        settings = build_settings(config)
    except ConfigError as e:
        print(f"FEHLER: {e}")
        return 1
    source_lang = (args.source_lang or settings.source_lang or "EN").upper()
    target_lang = args.target_lang.upper() if args.target_lang else None
    try:
        return run_po(args.path, settings, source_lang, target_lang, args.override, args.backup)
    except ConfigError as e:
        print(f"FEHLER: {e}")
        return 1


def _cmd_serve(args):
    try:
        from .web.app import serve
    except ImportError:
        raise SystemExit("Die Web-UI braucht Flask. Installiere: pip install deepl-i18n[ui]")
    serve(host=args.host, port=args.port, config_path=args.config, open_browser=not args.no_browser)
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
            print(f"  {g.glossary_id}  {g.name}  [{g.source_lang}->{g.target_lang}]  {g.entry_count} Eintraege")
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
    rows = [(lang, len(build_glossary_entries(settings.glossary, lang))) for lang in settings.output_languages]
    console.print_table(["Sprache", "Eintraege"], rows, title="Eintraege je Zielsprache")
    return 0


_COMMANDS = {
    "translate": _cmd_translate,
    "check": _cmd_check,
    "usage": _cmd_usage,
    "serve": _cmd_serve,
    "po": _cmd_po,
    "local": _cmd_local,
    "llm": _cmd_local,  # Alias fuer 'local'
    "compare": _cmd_compare,
    "watch": _cmd_watch,
    "glossary": _cmd_glossary,
}


def _maybe_argcomplete(parser):
    """Aktiviert Shell-Completion, wenn argcomplete installiert ist (sonst No-op)."""
    try:
        import argcomplete
    except ImportError:
        return
    argcomplete.autocomplete(parser)


def main(argv=None):
    _console_utf8()
    parser = build_parser()
    _maybe_argcomplete(parser)
    args = parser.parse_args(argv)
    handler = _COMMANDS[args.command]
    try:
        return handler(args) or 0
    except ConfigError as e:
        print(f"FEHLER: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
