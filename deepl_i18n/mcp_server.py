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
    ApiError,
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
    """Estimates (without API calls, without writing files) how many keys and
    characters are missing per language, and whether it fits the DeepL free tier.

    target: key from 'targets' in config.json.
    lang: optional target language code (estimate this language only).
    config: optional path to config.json (default: ./config.json).
    """
    try:
        settings, tgt = _resolve(target, config)
        return estimate(tgt["input_path"], tgt["output_dir"], settings, lang.upper() if lang else None)
    except ConfigError as e:
        return {"error": str(e)}


def check_integrity(target: str, lang: str | None = None, config: str | None = None) -> dict:
    """Checks the existing translations for completeness and placeholder
    integrity, without translating. Returns {ok, issues}.

    target: key from 'targets' in config.json.
    lang: optional target language code.
    config: optional path to config.json.
    """
    try:
        settings, tgt = _resolve(target, config)
        issues = check_translations(tgt["input_path"], tgt["output_dir"], settings, lang.upper() if lang else None)
        return {"ok": not issues, "issues": issues}
    except ConfigError as e:
        return {"error": str(e)}


def deepl_usage(config: str | None = None) -> dict:
    """Queries the DeepL quota (used/limit/remaining/percent)."""
    try:
        return get_usage_info()
    except (ConfigError, ApiError) as e:
        return {"error": str(e)}


def translate_missing(target: str, lang: str | None = None, config: str | None = None) -> dict:
    """Translates the missing keys of a target via DeepL and WRITES the files.
    Consumes DeepL quota. Returns {exit_code, log}.

    target: key from 'targets' in config.json.
    lang: optional target language code (this language only).
    config: optional path to config.json.
    """
    # run() druckt auf stdout — bei stdio-Transport der Protokollkanal. Umleiten.
    buf = io.StringIO()
    try:
        settings, tgt = _resolve(target, config)
        with contextlib.redirect_stdout(buf):
            code = run(
                tgt["input_path"],
                tgt["output_dir"],
                settings,
                dry_run=False,
                lang_filter=lang.upper() if lang else None,
            )
    except ConfigError as e:
        return {"error": str(e)}
    except ApiError as e:
        # Der Lauf bricht selbst sauber ab und schreibt Teilergebnisse; hier landet nur,
        # was schon den ERSTEN API-Kontakt zerlegt (Key falsch, offline). Das Log dazu
        # mitgeben — es sagt, wie weit er kam.
        return {"error": str(e), "log": buf.getvalue()}
    return {"exit_code": code, "log": buf.getvalue()}


_TOOLS = [dry_run_estimate, check_integrity, deepl_usage, translate_missing]


def build_server():
    """Baut den FastMCP-Server (mcp-SDK erforderlich)."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        raise SystemExit("The MCP SDK is missing. Install it with: pip install deepl-i18n[mcp]")
    server = FastMCP("deepl-i18n")
    for tool in _TOOLS:
        server.tool()(tool)
    return server


def main():
    build_server().run()


if __name__ == "__main__":
    main()
