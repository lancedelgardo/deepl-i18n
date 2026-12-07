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
    ApiError,
    ConfigError,
    api_call,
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
    arg = sub.add_argument("target", help="Target key from 'targets' in config.json")
    arg.completer = _target_completer  # wird ohne argcomplete ignoriert
    return arg


def _add_format_arg(sub):
    sub.add_argument(
        "--file-format",
        metavar="FMT",
        default=None,
        help="Force file format: json|yaml|properties|strings (otherwise by extension)",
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
        help="Path to config.json (default: ./config.json)",
    )
    return parent


def build_parser():
    globals_parent = _global_parser()
    parser = argparse.ArgumentParser(
        prog="deepl-i18n",
        description="DeepL-first translation of JSON localization files.",
    )
    parser.add_argument("--version", action="version", version=f"deepl-i18n {__version__}")
    parser.add_argument("--config", metavar="PATH", default=None, help="Path to config.json (default: ./config.json)")

    sub = parser.add_subparsers(dest="command", required=True)

    def add_cmd(name, **kwargs):
        return sub.add_parser(name, parents=[globals_parent], **kwargs)

    p_tr = add_cmd("translate", help="Translate missing keys via DeepL")
    _add_target_arg(p_tr)
    p_tr.add_argument("--lang", metavar="CODE", default=None, help="Only this target language")
    p_tr.add_argument("--dry-run", action="store_true", help="Only show, write/request nothing")
    p_tr.add_argument("--glossary", metavar="PATH", default=None, help="Glossary file (overrides config)")
    p_tr.add_argument(
        "--model-type",
        metavar="TYPE",
        default=None,
        help="DeepL model: quality_optimized|latency_optimized|prefer_quality_optimized",
    )
    p_tr.add_argument("--override", action="store_true", help="Re-translate existing translations")
    p_tr.add_argument("--backup", action="store_true", help="Create a .bak before overwriting")
    p_tr.add_argument(
        "--parallel",
        type=int,
        default=1,
        metavar="N",
        help="Translate N target languages at once (default 1)",
    )
    p_tr.add_argument("--json", action="store_true", help="Print result as JSON (for scripts/CI)")
    _add_format_arg(p_tr)

    p_ck = add_cmd("check", help="Check completeness + placeholders (exit!=0 on problems)")
    _add_target_arg(p_ck)
    p_ck.add_argument("--lang", metavar="CODE", default=None, help="Only this target language")
    p_ck.add_argument("--json", action="store_true", help="Print result as JSON")
    _add_format_arg(p_ck)

    add_cmd("usage", help="Show DeepL quota")

    p_srv = add_cmd("serve", help="Start the local web UI (dashboard + upload wizard)")
    p_srv.add_argument("--port", type=int, default=8765, help="Port (default 8765)")
    p_srv.add_argument("--host", default="127.0.0.1", help="Host (default 127.0.0.1 — local only)")
    p_srv.add_argument("--no-browser", action="store_true", help="Do not open the browser automatically")

    add_cmd("mcp", help="Run the MCP server over stdio (for Claude Desktop / Claude Code)")

    p_po = add_cmd("po", help="Translate gettext .po/.pot (fills empty msgstr via DeepL)")
    p_po.add_argument("path", help=".po file or directory containing .po files")
    p_po.add_argument("--source-lang", default=None, help="Language of the msgid (default: config source_lang or EN)")
    p_po.add_argument(
        "--target-lang", default=None, help="Target language (default: from .po header 'Language'/filename)"
    )
    p_po.add_argument("--glossary", metavar="PATH", default=None, help="Glossary file (overrides config)")
    p_po.add_argument("--override", action="store_true", help="Also re-translate existing msgstr")
    p_po.add_argument("--backup", action="store_true", help="Create a .bak before overwriting")

    p_lo = add_cmd(
        "local",
        aliases=["llm"],
        help="Translate missing keys via an OpenAI-compatible LLM (local or hosted)",
    )
    _add_target_arg(p_lo)
    p_lo.add_argument("--lang", metavar="CODE", default=None, help="Only this target language")
    p_lo.add_argument("--model", metavar="NAME", default=None, help="Model name")
    p_lo.add_argument(
        "--base-url",
        metavar="URL",
        default=None,
        help="OpenAI-compatible endpoint (default: LM Studio localhost; env LLM_BASE_URL)",
    )
    p_lo.add_argument(
        "--api-key", metavar="KEY", default=None, help="API key for hosted providers (OpenAI/Groq/...; env LLM_API_KEY)"
    )
    p_lo.add_argument("--single", action="store_true", help="Key by key instead of batch")
    p_lo.add_argument("--chunk-size", type=int, default=None, metavar="N", help="Keys per batch request")
    p_lo.add_argument("--dry-run", action="store_true", help="Only show, write/request nothing")
    p_lo.add_argument("--glossary", metavar="PATH", default=None, help="Glossary file (overrides config)")
    p_lo.add_argument("--override", action="store_true", help="Re-translate existing translations")
    p_lo.add_argument("--backup", action="store_true", help="Create a .bak before overwriting")
    _add_format_arg(p_lo)

    p_wa = add_cmd("watch", help="Watch the source file and translate via DeepL on change")
    _add_target_arg(p_wa)
    p_wa.add_argument("--lang", metavar="CODE", default=None, help="Only this target language")
    p_wa.add_argument("--interval", type=float, default=2.0, metavar="SEC", help="Poll interval in seconds (default 2)")
    p_wa.add_argument("--glossary", metavar="PATH", default=None, help="Glossary file (overrides config)")
    p_wa.add_argument("--override", action="store_true", help="Re-translate existing translations")
    p_wa.add_argument("--backup", action="store_true", help="Create a .bak before overwriting")
    p_wa.add_argument("--auto-commit", action="store_true", help="git commit the output files after every translation")
    _add_format_arg(p_wa)

    p_cmp = add_cmd("compare", help="Compare LLM vs. DeepL (display only)")
    _add_target_arg(p_cmp)
    p_cmp.add_argument("--lang", metavar="CODE", required=True, help="Target language")
    p_cmp.add_argument("--model", metavar="NAME", default=None, help="Model name")
    p_cmp.add_argument("--base-url", metavar="URL", default=None, help="OpenAI-compatible endpoint")
    p_cmp.add_argument("--api-key", metavar="KEY", default=None, help="API key for hosted providers")
    p_cmp.add_argument("--glossary", metavar="PATH", default=None, help="Glossary file (overrides config)")
    _add_format_arg(p_cmp)

    p_gl = add_cmd("glossary", help="Manage DeepL glossaries / validate the glossary file")
    gsub = p_gl.add_subparsers(dest="glossary_command", required=True)
    gsub.add_parser("list", help="List glossaries stored at DeepL")
    p_gdel = gsub.add_parser("delete", help="Delete glossary/glossaries at DeepL")
    p_gdel.add_argument("id", nargs="?", default=None, help="Glossary ID")
    p_gdel.add_argument("--all", action="store_true", help="Delete ALL glossaries")
    p_gck = gsub.add_parser(
        "check", parents=[globals_parent], help="Validate the glossary file + show entries per language"
    )
    _add_target_arg(p_gck)
    p_gck.add_argument("--glossary", metavar="PATH", default=None, help="Glossary file (overrides config)")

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
        console.msg("OK — no problems found.", "success")
        return 0
    console.msg(f"{len(issues)} problem(s) found:", "error")
    for issue in issues:
        console.msg(f"  - {issue}", "error")
    return 1


def _cmd_usage(args):
    print_usage()
    return 0


def _apply_llm_overrides(args, local_mod):
    if getattr(args, "base_url", None):
        # http(s)-only (SSRF-Schutz), gleiche Pruefung wie im Web-Pfad set_endpoint().
        local_mod.BASE_URL = local_mod.validate_base_url(args.base_url).rstrip("/")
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
            print("  Auto-commit created.")
        elif "nothing to commit" in (result.stdout + result.stderr):
            pass  # keine Aenderungen
        else:
            print(f"  Auto-commit skipped: {result.stderr.strip() or result.stdout.strip()}")
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"  Auto-commit not possible (Git?): {e}")


def _cmd_watch(args):
    import os
    import time

    _, settings, target = _load(args)
    lang = args.lang.upper() if args.lang else None
    input_path = target["input_path"]
    print(f"Watching {input_path} (interval {args.interval}s). Ctrl+C to stop.")
    last_mtime = None
    try:
        while True:
            try:
                mtime = os.path.getmtime(input_path)
            except OSError:
                mtime = None
            if mtime is not None and mtime != last_mtime:
                if last_mtime is not None:
                    print(f"\n--- Change detected: {input_path} ---")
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
                print("\nStill watching... (Ctrl+C to stop)")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0


def _cmd_po(args):
    import os

    from .gettext_po import run_po

    config = {}
    if args.config or os.path.exists("config.json"):
        try:
            config = load_config(args.config)
        except ConfigError as e:
            print(f"ERROR: {e}")
            return 1
    if args.glossary:
        config["glossary"] = args.glossary
    try:
        settings = build_settings(config)
    except ConfigError as e:
        print(f"ERROR: {e}")
        return 1
    source_lang = (args.source_lang or settings.source_lang or "EN").upper()
    target_lang = args.target_lang.upper() if args.target_lang else None
    try:
        return run_po(args.path, settings, source_lang, target_lang, args.override, args.backup)
    except ConfigError as e:
        print(f"ERROR: {e}")
        return 1


def _cmd_serve(args):
    try:
        from .web.app import serve
    except ImportError:
        raise SystemExit("The web UI requires Flask. Install it with: pip install deepl-i18n[ui]")
    serve(host=args.host, port=args.port, config_path=args.config, open_browser=not args.no_browser)
    return 0


def _cmd_mcp(args):
    """Startet den MCP-Server ueber stdio — dasselbe wie das `deepl-i18n-mcp`-Skript.

    Es gibt ihn zusaetzlich als Unterbefehl, weil das separate Skript zwei Probleme hat:
    Im Standalone-Binary existiert es gar nicht (dort gibt es nur diese eine .exe), und
    bei pip-Installationen liegt es oft in einem Scripts-Verzeichnis, das nicht im PATH
    des MCP-Clients steht — der Client startet den Prozess ohne aktiviertes venv und
    scheitert mit "Failed to reconnect". Mit dem Unterbefehl reicht ein absoluter Pfad
    auf die eine ausfuehrbare Datei, die man ohnehin schon hat.
    """
    try:
        from .mcp_server import main as mcp_main
    except ImportError:
        raise SystemExit("The MCP server requires the MCP SDK. Install it with: pip install deepl-i18n[mcp]")
    return mcp_main() or 0


def _cmd_glossary(args):
    import deepl

    from .core import build_glossary_entries, load_api_key

    # api_call: macht aus einer deepl-Exception einen ApiError mit lesbarer Meldung —
    # main() faengt ihn, statt dem Nutzer einen Traceback zu zeigen.
    if args.glossary_command == "list":
        translator = deepl.DeepLClient(load_api_key())
        glossaries = api_call(translator.list_glossaries)
        if not glossaries:
            print("No glossaries stored at DeepL.")
            return 0
        print(f"{len(glossaries)} glossary/glossaries:")
        for g in glossaries:
            print(f"  {g.glossary_id}  {g.name}  [{g.source_lang}->{g.target_lang}]  {g.entry_count} entries")
        return 0

    if args.glossary_command == "delete":
        translator = deepl.DeepLClient(load_api_key())
        if args.all:
            glossaries = api_call(translator.list_glossaries)
            for g in glossaries:
                api_call(translator.delete_glossary, g)
            print(f"{len(glossaries)} glossary/glossaries deleted.")
            return 0
        if not args.id:
            print("ERROR: Provide a glossary ID or use --all.")
            return 1
        api_call(translator.delete_glossary, args.id)
        print(f"Glossary {args.id} deleted.")
        return 0

    # check: Glossar-Datei validieren + Eintraege je Sprache zeigen (keine API-Aufrufe)
    _, settings, _ = _load(args)
    if not settings.glossary:
        print("No glossary configured (config 'glossary' or --glossary).")
        return 1
    dnt = settings.glossary.get("doNotTranslate", [])
    print(f"doNotTranslate: {len(dnt)} term(s){':' if dnt else ''} {', '.join(dnt)}")
    print(f"terms: {len(settings.glossary.get('terms', {}))} term(s)")
    rows = [(lang, len(build_glossary_entries(settings.glossary, lang))) for lang in settings.output_languages]
    console.print_table(["Language", "Entries"], rows, title="Entries per target language")
    return 0


_COMMANDS = {
    "translate": _cmd_translate,
    "check": _cmd_check,
    "usage": _cmd_usage,
    "serve": _cmd_serve,
    "mcp": _cmd_mcp,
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

    # Doppelklick im Explorer startet das Binary ohne Argumente. Statt einer argparse-
    # Fehlermeldung, die im kurz aufblitzenden Konsolenfenster niemand liest, ist das
    # sinnvollste Standardverhalten fuer eine .exe: die Web-UI hochfahren (oeffnet den
    # Browser). Nur im gepackten Binary — die pip-CLI behaelt das uebliche
    # "zeig die Hilfe, wenn kein Befehl kommt". `serve` bleibt weiter explizit aufrufbar.
    if getattr(sys, "frozen", False) and not (argv if argv is not None else sys.argv[1:]):
        argv = ["serve"]

    parser = build_parser()
    _maybe_argcomplete(parser)
    args = parser.parse_args(argv)
    handler = _COMMANDS[args.command]
    try:
        return handler(args) or 0
    except (ConfigError, ApiError) as e:
        print(f"ERROR: {e}")
        return 1
    except KeyboardInterrupt:
        # Abgebrochene Sprachen behalten ihre Datei; die laufende ist nicht geschrieben.
        print("\nAborted. Already translated languages have been saved.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
