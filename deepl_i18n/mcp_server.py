"""MCP-Server: exponiert deepl-i18n als Tools fuer MCP-Clients (Claude Desktop,
Claude Code, ...).

Tools:
- dry_run_estimate : Umfang/Kosten schaetzen (keine API, kein Schreiben)
- check_integrity  : Vollstaendigkeit + Platzhalter pruefen
- deepl_usage      : DeepL-Kontingent abfragen
- translate_missing: fehlende Keys via DeepL uebersetzen (schreibt Dateien, nutzt Kontingent)

config.json/.env werden im Arbeitsverzeichnis des Servers gesucht; jeder Tool-Aufruf
kann alternativ einen expliziten config-Pfad mitgeben.

Start (via console script): deepl-i18n-mcp
"""

import contextlib
import io

from .core import (
    ConfigError,
    build_settings,
    check_translations,
    estimate,
    get_target,
    get_usage_info,
    load_config,
    run,
)


def _resolve(target, config):
    cfg = load_config(config)
    settings = build_settings(cfg)
    tgt = get_target(cfg, target)
    return settings, tgt


def dry_run_estimate(target: str, lang: str | None = None, config: str | None = None) -> dict:
    """Schaetzt (ohne API-Aufrufe, ohne Dateien zu schreiben), wie viele Keys und
    Zeichen je Sprache fehlen und ob es ins DeepL-Free-Kontingent passt.

    target: Schluessel aus 'targets' in der config.json.
    lang: optionaler Zielsprachcode (nur diese Sprache schaetzen).
    config: optionaler Pfad zur config.json (Default: ./config.json).
    """
    try:
        settings, tgt = _resolve(target, config)
        return estimate(tgt["input_path"], tgt["output_dir"], settings,
                        lang.upper() if lang else None)
    except ConfigError as e:
        return {"error": str(e)}


def check_integrity(target: str, lang: str | None = None, config: str | None = None) -> dict:
    """Prueft die bestehenden Uebersetzungen auf Vollstaendigkeit und Platzhalter-
    Integritaet, ohne zu uebersetzen. Gibt {ok, issues} zurueck.

    target: Schluessel aus 'targets' in der config.json.
    lang: optionaler Zielsprachcode.
    config: optionaler Pfad zur config.json.
    """
    try:
        settings, tgt = _resolve(target, config)
        issues = check_translations(tgt["input_path"], tgt["output_dir"], settings,
                                    lang.upper() if lang else None)
        return {"ok": not issues, "issues": issues}
    except ConfigError as e:
        return {"error": str(e)}


def deepl_usage(config: str | None = None) -> dict:
    """Fragt das DeepL-Kontingent ab (verbraucht/limit/verbleibend/Prozent)."""
    try:
        return get_usage_info()
    except ConfigError as e:
        return {"error": str(e)}


def translate_missing(target: str, lang: str | None = None, config: str | None = None) -> dict:
    """Uebersetzt die fehlenden Keys eines Targets via DeepL und SCHREIBT die Dateien.
    Verbraucht DeepL-Kontingent. Gibt {exit_code, log} zurueck.

    target: Schluessel aus 'targets' in der config.json.
    lang: optionaler Zielsprachcode (nur diese Sprache).
    config: optionaler Pfad zur config.json.
    """
    try:
        settings, tgt = _resolve(target, config)
    except ConfigError as e:
        return {"error": str(e)}
    # run() druckt auf stdout — bei stdio-Transport der Protokollkanal. Umleiten.
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = run(tgt["input_path"], tgt["output_dir"], settings,
                   dry_run=False, lang_filter=lang.upper() if lang else None)
    return {"exit_code": code, "log": buf.getvalue()}


_TOOLS = [dry_run_estimate, check_integrity, deepl_usage, translate_missing]


def build_server():
    """Baut den FastMCP-Server (mcp-SDK erforderlich)."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        raise SystemExit(
            "Das MCP-SDK fehlt. Installiere es mit: pip install deepl-i18n[mcp]"
        )
    server = FastMCP("deepl-i18n")
    for tool in _TOOLS:
        server.tool()(tool)
    return server


def main():
    build_server().run()


if __name__ == "__main__":
    main()
