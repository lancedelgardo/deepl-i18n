"""Status und Selbsttest des MCP-Servers fuer die Web-UI.

Wichtig zum Verstaendnis: Der MCP-Server ist ein stdio-Prozess. Gestartet wird er vom
CLIENT (Claude Desktop / Claude Code), der ueber stdin/stdout mit ihm spricht. Wuerde
die Web-UI ihn "starten", haenge an seinem stdin niemand — er liefe, taete nichts und
waere fuer Claude unerreichbar. Deshalb gibt es hier keinen Start-Button, sondern:

- Status: ist der Server installiert, wo liegt die ausfuehrbare Datei, welche Version.
- Selbsttest: Server kurz als Subprozess starten, initialize + tools/list ueber stdio
  fahren, Ergebnis zeigen, Prozess beenden. Das beweist "der Server ist ok, es liegt an
  der Client-Config".
- Config-Snippet mit ABSOLUTEM Pfad. Der blanke Befehlsname `deepl-i18n-mcp` scheitert
  beim Client, weil der das venv nicht im PATH hat.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import sysconfig

from .. import __version__
from ..mcp_server import _TOOLS

SELFTEST_TIMEOUT = 25

# translate_missing ist das einzige Tool, das schreibt und Kontingent kostet.
COSTLY_TOOLS = {"translate_missing"}


def sdk_installed():
    return importlib.util.find_spec("mcp") is not None


def _script_dirs():
    """Verzeichnisse, in denen der console-script liegen kann. sysconfig kennt auch
    das User-Scripts-Verzeichnis (pip install --user) — das steht oft nicht im PATH,
    und genau daher kommt der verwirrende Client-Fehler aus Befund 6."""
    dirs = [os.path.dirname(sys.executable)]
    for scheme in (None, "nt_user", "posix_user"):
        try:
            path = sysconfig.get_path("scripts") if scheme is None else sysconfig.get_path("scripts", scheme=scheme)
        except (KeyError, ValueError):
            continue
        if path:
            dirs.append(path)
    dirs.append(os.path.join(os.path.dirname(sys.executable), "Scripts"))
    return dirs


def executable():
    """Absoluter Pfad zu deepl-i18n-mcp, oder None."""
    found = shutil.which("deepl-i18n-mcp")
    if found:
        return os.path.abspath(found)
    for directory in _script_dirs():
        for name in ("deepl-i18n-mcp.exe", "deepl-i18n-mcp"):
            candidate = os.path.join(directory, name)
            if os.path.exists(candidate):
                return os.path.abspath(candidate)
    return None


def frozen():
    """Laeuft als PyInstaller-Binary? Dort gibt es nur EINE ausfuehrbare Datei — das
    separate `deepl-i18n-mcp`-Skript existiert nicht, und `sys.executable -m ...` waere
    ein Aufruf des Binaries mit einem Unterbefehl, den es nicht kennt."""
    return getattr(sys, "frozen", False)


def launch_command():
    """Kommando, mit dem der Server gestartet wird — als Liste (argv)."""
    if frozen():
        return [os.path.abspath(sys.executable), "mcp"]
    exe = executable()
    if exe:
        return [exe]
    return [os.path.abspath(sys.executable), "-m", "deepl_i18n.mcp_server"]


def client_snippet():
    """Fertiges Snippet fuer die Client-Config (claude_desktop_config.json / .mcp.json)."""
    argv = launch_command()
    entry: dict = {"command": argv[0]}
    if len(argv) > 1:
        entry["args"] = argv[1:]
    entry["cwd"] = os.path.abspath(os.getcwd())
    return json.dumps({"mcpServers": {"deepl-i18n": entry}}, indent=2, ensure_ascii=False)


def tools():
    """Die 4 Tools mit Beschreibung und Kosten-Kennzeichnung — aus mcp_server gelesen,
    damit die Seite nicht auseinanderlaeuft, wenn dort ein Tool dazukommt."""
    out = []
    for fn in _TOOLS:
        doc = (fn.__doc__ or "").strip().split("\n\n")[0]
        desc = " ".join(line.strip() for line in doc.splitlines() if line.strip())
        costly = fn.__name__ in COSTLY_TOOLS
        out.append(
            {
                "name": fn.__name__,
                "desc": desc,
                "costly": costly,
                "badge": "spends quota · writes files" if costly else "free",
            }
        )
    return out


def status():
    # Im Binary ist die ausfuehrbare Datei das Binary selbst (Unterbefehl `mcp`).
    exe = os.path.abspath(sys.executable) if frozen() else executable()
    return {
        "sdk_installed": sdk_installed(),
        "executable": exe,
        "command": launch_command(),
        "version": __version__,
        "cwd": os.path.abspath(os.getcwd()),
        "snippet": client_snippet(),
        "tools": tools(),
    }


def _rpc(method, msg_id=None, params=None):
    msg = {"jsonrpc": "2.0", "method": method}
    if msg_id is not None:
        msg["id"] = msg_id
    msg["params"] = params or {}
    return json.dumps(msg)


def selftest():
    """Startet den Server, faehrt initialize + tools/list ueber stdio und beendet ihn.

    Alle Nachrichten werden auf einmal geschrieben, dann wird stdin geschlossen — der
    stdio-Server beendet sich beim EOF von selbst. Das erspart nebenlaeufiges Lesen mit
    Timeout (unter Windows sonst frickelig).
    """
    if not sdk_installed():
        return {
            "ok": False,
            "steps": [],
            "error": "The MCP SDK is missing. Install it with: pip install deepl-i18n[mcp]",
        }

    payload = (
        "\n".join(
            [
                _rpc(
                    "initialize",
                    1,
                    {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "deepl-i18n-web", "version": __version__},
                    },
                ),
                _rpc("notifications/initialized"),
                _rpc("tools/list", 2),
            ]
        )
        + "\n"
    )

    try:
        proc = subprocess.run(
            launch_command(),
            input=payload,
            capture_output=True,
            text=True,
            timeout=SELFTEST_TIMEOUT,
            cwd=os.getcwd(),
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "steps": [], "error": f"Timed out after {SELFTEST_TIMEOUT}s."}
    except OSError as e:
        return {"ok": False, "steps": [], "error": f"The server could not be started: {e}"}

    responses = {}
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(msg, dict) and "id" in msg:
            responses[msg["id"]] = msg

    steps = []
    init = responses.get(1)
    if init and "result" in init:
        server_info = init["result"].get("serverInfo", {})
        steps.append({"ok": True, "text": f"initialize ✓ — {server_info.get('name', 'server')}"})
    else:
        stderr = (proc.stderr or "").strip().splitlines()
        detail = stderr[-1] if stderr else "no response"
        return {"ok": False, "steps": steps, "error": f"initialize failed: {detail}"}

    listed = responses.get(2)
    if listed and "result" in listed:
        names = [t.get("name") for t in listed["result"].get("tools", [])]
        steps.append({"ok": True, "text": f"tools/list ✓ — {len(names)} tools: {', '.join(names)}"})
    else:
        return {"ok": False, "steps": steps, "error": "tools/list returned no response."}

    return {"ok": True, "steps": steps, "error": None}
