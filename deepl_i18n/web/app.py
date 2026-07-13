"""Lokale Web-UI: Dashboard, Upload-Wizard, Einstellungen, MCP-Seite.

Startet nur auf 127.0.0.1 (nicht im Netz erreichbar). API-Key und Dateien bleiben lokal.
Aufruf ueber das CLI: deepl-i18n serve
"""

import io
import json
import os
import secrets
import shutil
import tempfile
import zipfile
from urllib.parse import urlparse

from flask import Flask, jsonify, render_template, request, send_file
from werkzeug.utils import secure_filename

from .. import core
from ..core import VALID_FORMALITY, VALID_MODEL_TYPES, ConfigError
from ..formats import available_formats
from . import config_store, mcp_status

# Upload-Sessions: token -> Verzeichnis mit hochgeladener Quelldatei + Ausgaben
_SESSIONS = {}

# Steuert, welcher Nav-Eintrag in der Sidebar aktiv ist.
NAV_GROUP = {
    "dashboard": "dash",
    "estimate": "dash",
    "check": "dash",
    "result": "dash",
    "upload": "up",
    "upload_estimate": "up",
    "settings": "settings",
    "mcp": "mcp",
}

FORMALITIES = ["default", *sorted(VALID_FORMALITY)]


def _settings_for(config_path):
    """(config, settings, error_message) — laedt die lokale config.json fuers Dashboard."""
    try:
        config = core.load_config(config_path)
        settings = core.build_settings(config)
        return config, settings, None
    except ConfigError as e:
        return None, None, str(e)


def _de(n):
    """Deutsche Tausenderpunkte — die UI ist durchgehend deutsch."""
    try:
        return f"{int(n):,}".replace(",", ".")
    except (TypeError, ValueError):
        return n


def create_app(config_path=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 8 MB Upload-Limit
    app.config["DEEPL_I18N_CONFIG"] = config_path
    app.jinja_env.filters["de"] = _de

    def _cfg():
        return app.config["DEEPL_I18N_CONFIG"]

    def _key_ok():
        try:
            core.load_api_key()
            return True
        except ConfigError:
            return False

    def _nav_target(current):
        """Target, auf das die Workflow-Links in der Sidebar zeigen: das gerade offene,
        sonst das erste aus der config.json. None -> die Links sind ausgegraut, weil sie
        ohne Target nirgendwo hinfuehren."""
        if current:
            return current
        config, _ = config_store.load_raw(config_store.config_path(_cfg()))
        names = core.target_names(config)
        return names[0] if names else None

    def _page(page, template, **kwargs):
        current_target = kwargs.pop("current_target", None)
        return render_template(
            template,
            page=page,
            nav_group=NAV_GROUP.get(page, ""),
            key_ok=_key_ok(),
            current_target=current_target,
            nav_target=_nav_target(current_target),
            **kwargs,
        )

    def _error(message, heading=None):
        return _page("error", "error.html", message=message, heading=heading)

    @app.before_request
    def _block_cross_origin():
        """Die UI schreibt config.json und .env und gibt Kontingent aus. Ein beliebiger
        Tab im selben Browser darf sie deshalb nicht per Formular-POST fernsteuern:
        POSTs mit fremdem Origin werden abgewiesen (der Origin-Header laesst sich von
        einer Seite nicht faelschen)."""
        if request.method not in ("POST", "PUT", "DELETE"):
            return None
        origin = request.headers.get("Origin")
        if origin and urlparse(origin).netloc != request.host:
            return jsonify({"ok": False, "error": "Cross-Origin-Anfrage abgelehnt."}), 403
        return None

    # --- Dashboard ---------------------------------------------------------
    @app.get("/")
    def dashboard():
        config, settings, error = _settings_for(_cfg())
        targets = []
        langs = []
        if config and settings:
            langs = settings.output_languages
            for name, tgt in config.get("targets", {}).items():
                targets.append(
                    {
                        "name": name,
                        "input_path": tgt.get("input_path", ""),
                        "output_dir": tgt.get("output_dir", ""),
                        # NICHT "keys" nennen: in Jinja gewinnt bei t.keys die dict-Methode.
                        "key_count": _master_key_count(tgt.get("input_path", ""), settings),
                    }
                )
        return _page("dashboard", "dashboard.html", targets=targets, langs=langs, config_error=error)

    @app.get("/estimate")
    def estimate():
        name = request.args.get("target", "")
        try:
            config, settings, _ = _settings_for(_cfg())
            tgt = core.get_target(config, name)
            est = core.estimate(tgt["input_path"], tgt["output_dir"], settings)
        except ConfigError as e:
            return _error(str(e))
        return _page("estimate", "estimate.html", est=est, title=name, current_target=name)

    @app.get("/check")
    def check():
        name = request.args.get("target", "")
        try:
            config, settings, _ = _settings_for(_cfg())
            tgt = core.get_target(config, name)
            issues = core.check_translations(tgt["input_path"], tgt["output_dir"], settings)
        except ConfigError as e:
            return _error(str(e))
        return _page("check", "check.html", issues=issues, title=name, current_target=name)

    @app.post("/translate")
    def translate():
        name = request.form.get("target", "")
        lang = request.form.get("lang") or None
        try:
            config, settings, _ = _settings_for(_cfg())
            tgt = core.get_target(config, name)
            result = core.translate_target(
                tgt["input_path"],
                tgt["output_dir"],
                settings,
                lang_filter=lang.upper() if lang else None,
                override=bool(request.form.get("override")),
                backup=bool(request.form.get("backup")),
            )
        except ConfigError as e:
            return _error(str(e))
        return _page(
            "result", "translate_result.html", result=result, title=name, current_target=name, download_token=None
        )

    # --- Upload-Wizard -----------------------------------------------------
    @app.get("/upload")
    def upload():
        return _page("upload", "upload.html", formats=available_formats())

    @app.post("/upload/estimate")
    def upload_estimate():
        f = request.files.get("file")
        if not f or not f.filename:
            return _error("Keine Datei hochgeladen.")
        # secure_filename entschaerft Pfad-Traversal (../, absolute Pfade, Separatoren).
        filename = secure_filename(f.filename) or "upload"
        token = secrets.token_hex(8)
        workdir = tempfile.mkdtemp(prefix="deepl-i18n-")
        src_path = os.path.join(workdir, filename)
        f.save(src_path)
        _SESSIONS[token] = {"dir": workdir, "src": src_path, "form": dict(request.form)}

        try:
            settings = _upload_settings(request.form)
            est = core.estimate(src_path, workdir, settings)
        except ConfigError as e:
            shutil.rmtree(workdir, ignore_errors=True)
            _SESSIONS.pop(token, None)
            return _error(str(e))
        return _page("upload_estimate", "upload_estimate.html", est=est, token=token, filename=filename)

    @app.post("/upload/translate")
    def upload_translate():
        token = request.form.get("token", "")
        sess = _SESSIONS.get(token)
        if not isinstance(sess, dict):
            return _error("Sitzung abgelaufen — bitte die Datei erneut hochladen.")
        # Key nur an DIESEN Aufruf reichen — nicht global in os.environ setzen,
        # sonst wuerde er in andere Requests/Sessions lecken.
        api_key = request.form.get("api_key", "").strip()
        try:
            settings = _upload_settings(sess["form"])
            result = core.translate_target(sess["src"], sess["dir"], settings, api_key=api_key or None)
        except ConfigError as e:
            return _error(str(e))
        return _page(
            "result",
            "translate_result.html",
            result=result,
            title=os.path.basename(sess["src"]),
            download_token=token,
        )

    @app.get("/download/<token>")
    def download(token):
        sess = _SESSIONS.get(token)
        if not isinstance(sess, dict):
            return _error("Sitzung abgelaufen.")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for fname in os.listdir(sess["dir"]):
                path = os.path.join(sess["dir"], fname)
                if os.path.isfile(path) and path != sess["src"] and fname != "supported_languages.json":
                    zf.write(path, fname)
        buf.seek(0)
        return send_file(buf, mimetype="application/zip", as_attachment=True, download_name="translations.zip")

    # --- Einstellungen -----------------------------------------------------
    @app.get("/settings")
    def settings():
        path = config_store.config_path(_cfg())
        config, config_error = config_store.load_raw(path)
        languages, languages_source = config_store.known_languages(config)
        key_found, key_source, key_masked = config_store.key_status()
        glossary_path, glossary_entries, glossary_error = config_store.glossary_info(config)

        view = {
            "source_lang": config.get("source_lang", core.DEFAULT_SOURCE_LANG),
            "output_languages": config.get("output_languages", list(core.DEFAULT_OUTPUT_LANGUAGES)),
            "formality": config.get("formality"),
            "model_type": config.get("model_type") or "",
            "file_format": config.get("file_format") or "",
            "context": config.get("context", ""),
            "placeholder_pattern": config.get("placeholder_pattern", core.DEFAULT_PLACEHOLDER_PATTERN),
            "glossary": config.get("glossary"),
            "filename_overrides": config.get("filename_overrides", {}),
            "targets": config.get("targets", {}),
        }
        state = {"config": view, "languages": languages, "formalities": FORMALITIES}

        return _page(
            "settings",
            "settings.html",
            cfg=view,
            state_json=json.dumps(state, ensure_ascii=False),
            config_file=path,
            config_exists=os.path.exists(path),
            config_error=config_error,
            languages=languages,
            languages_source=languages_source,
            formalities=FORMALITIES,
            model_types=sorted(VALID_MODEL_TYPES),
            formats=available_formats(),
            key_found=key_found,
            key_source=key_source,
            key_masked=key_masked,
            glossary_path=glossary_path,
            glossary_entries=glossary_entries,
            glossary_error=glossary_error,
        )

    @app.post("/api/settings")
    def api_settings():
        payload = request.get_json(silent=True) or {}
        try:
            warnings = config_store.save_config(config_store.config_path(_cfg()), payload.get("config"))
        except ConfigError as e:
            return jsonify({"ok": False, "error": str(e)})
        except OSError as e:
            return jsonify({"ok": False, "error": f"Schreiben fehlgeschlagen: {e}"})
        return jsonify({"ok": True, "warnings": warnings})

    @app.post("/api/apikey")
    def api_apikey():
        payload = request.get_json(silent=True) or {}
        try:
            config_store.write_api_key(payload.get("key", ""))
        except ConfigError as e:
            return jsonify({"ok": False, "error": str(e)})
        except OSError as e:
            return jsonify({"ok": False, "error": f"Schreiben der .env fehlgeschlagen: {e}"})
        return jsonify({"ok": True})

    @app.post("/api/usage")
    def api_usage():
        try:
            info = core.get_usage_info()
        except ConfigError as e:
            return jsonify({"ok": False, "error": str(e)})
        except Exception as e:
            return jsonify({"ok": False, "error": f"DeepL-Abfrage fehlgeschlagen: {e}"})
        if not info.get("valid"):
            return jsonify({"ok": False, "error": "DeepL liefert keinen Zeichenverbrauch für diesen Key."})
        return jsonify({"ok": True, **info})

    @app.post("/api/placeholder-test")
    def api_placeholder_test():
        payload = request.get_json(silent=True) or {}
        return jsonify(config_store.test_placeholder(payload.get("pattern", ""), payload.get("text", "")))

    # --- MCP ---------------------------------------------------------------
    @app.get("/mcp")
    def mcp():
        return _page("mcp", "mcp.html", st=mcp_status.status())

    @app.post("/api/mcp/selftest")
    def api_mcp_selftest():
        return jsonify(mcp_status.selftest())

    return app


def _master_key_count(input_path, settings):
    """String-Keys der Master-Datei — None, wenn sie fehlt oder nicht lesbar ist."""
    if not input_path or not os.path.exists(input_path):
        return None
    try:
        from .. import formats

        fmt, _ = formats.detect(input_path, settings.file_format)
        return core.count_string_keys(fmt.load(input_path))
    except (ConfigError, OSError):
        return None


def _upload_settings(form):
    target_langs = [c.strip() for c in form.get("target_langs", "").replace(";", ",").split(",") if c.strip()]
    config = {
        "source_lang": form.get("source_lang", "EN") or "EN",
        "output_languages": target_langs or ["DE"],
        "formality": form.get("formality", "default"),
        "context": form.get("context", ""),
    }
    if form.get("file_format"):
        config["file_format"] = form["file_format"]
    return core.build_settings(config)


def serve(host="127.0.0.1", port=8765, config_path=None, open_browser=True):
    app = create_app(config_path)
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(
            f"WARNUNG: Die Web-UI bindet auf {host} und ist damit ueber das Netzwerk erreichbar.\n"
            "         Sie hat KEINE Authentifizierung, kann Dateien lesen UND schreiben\n"
            "         (config.json, .env, Uebersetzungen) und DeepL-Kontingent verbrauchen.\n"
            "         Nur in vertrauenswuerdigen Netzen bzw. hinter einem Reverse-Proxy einsetzen."
        )
    url = f"http://{host}:{port}/"
    print(f"deepl-i18n Web-UI: {url}  (Strg+C zum Beenden)")
    if open_browser:
        import threading
        import webbrowser

        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=port)
