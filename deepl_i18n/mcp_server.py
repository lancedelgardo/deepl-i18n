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
import os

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


def _within_root(path):
    """True, wenn `path` (aufgeloest) im Arbeitsverzeichnis des Servers liegt."""
    root = os.path.realpath(os.getcwd())
    full = os.path.realpath(path)
    return full == root or full.startswith(root + os.sep)


def _resolve(target, config):
    # Containment: Der MCP-Server wird von einem KI-Agenten gesteuert (prompt-injizierbar).
    # Deshalb fasst er nur Dateien im eigenen Arbeitsverzeichnis an — weder der config-Pfad
    # noch die darin referenzierten input_path/output_dir duerfen dort hinausfuehren. Sonst
    # koennte "uebersetzen" zu einem Schreibzugriff in ein beliebiges Verzeichnis werden.
    if config is not None and not _within_root(config):
        raise ConfigError("For safety, the MCP server only accepts a config path inside its working directory.")
    cfg = load_config(config)
    settings = build_settings(cfg)
    tgt = get_target(cfg, target)
    for key in ("input_path", "output_dir"):
        if not _within_root(tgt[key]):
            raise ConfigError(
                f"For safety, the MCP server only touches files inside its working directory — "
                f"{key} points outside it: {tgt[key]}"
            )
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
    except Exception as e:  # noqa: BLE001 — dem Client die saubere {"error"}-Form geben, keinen rohen Traceback
        return {"error": f"Estimate failed: {e}"}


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
    except Exception as e:  # noqa: BLE001 — saubere {"error"}-Form statt rohem Traceback
        return {"error": f"Check failed: {e}"}


def deepl_usage() -> dict:
    """Queries the DeepL quota (used/limit/remaining/percent).

    Note: the DeepL key comes from the DEEPL_API_KEY env var / .env in the server's
    working directory — it is NOT stored in config.json, so this tool takes no config
    path (a config argument would have no effect on which key is used).
    """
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
    except Exception as e:  # noqa: BLE001 — z.B. OSError beim Schreiben: das Teil-Log NICHT verwerfen
        return {"error": f"Translation failed: {e}", "log": buf.getvalue()}
    return {"exit_code": code, "log": buf.getvalue()}


_TOOLS = [dry_run_estimate, check_integrity, deepl_usage, translate_missing]


def _server_class():
    """Liefert die Server-Klasse des installierten mcp-SDK: ``MCPServer`` (mcp 2.x) oder
    ``FastMCP`` (mcp 1.x). Beide haben fuer unsere Zwecke dieselbe API (tool(), run())."""
    try:
        from mcp.server.mcpserver import MCPServer

        return MCPServer
    except ImportError:
        pass
    try:
        from mcp.server.fastmcp import FastMCP

        return FastMCP
    except ImportError:
        pass
    try:
        from importlib.metadata import PackageNotFoundError, version

        installed = version("mcp")
    except PackageNotFoundError:
        installed = None
    if installed:
        raise SystemExit(
            f"Unsupported MCP SDK version {installed} (deepl-i18n supports mcp 1.x and 2.x). "
            'Fix it with: pip install "mcp>=1.2,<3"'
        )
    raise SystemExit("The MCP SDK is missing. Install it with: pip install deepl-i18n[mcp]")


def build_server():
    """Baut den MCP-Server (mcp-SDK 1.x oder 2.x erforderlich)."""
    server = _server_class()("deepl-i18n")
    for tool in _TOOLS:
        server.tool()(tool)
    return server


def main():
    build_server().run()


if __name__ == "__main__":
    main()
