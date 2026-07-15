"""Lokale Web-UI: Dashboard, Upload-Wizard, Einstellungen, MCP-, Doku- und Changelog-Seite.

Startet nur auf 127.0.0.1 (nicht im Netz erreichbar). API-Key und Dateien bleiben lokal.
Aufruf ueber das CLI: deepl-i18n serve
"""

import atexit
import io
import os
import secrets
import shutil
import tempfile
import threading
import zipfile
from urllib.parse import urlparse

from flask import Flask, jsonify, render_template, request, send_file, url_for
from werkzeug.utils import secure_filename

from .. import __version__, core
from ..core import VALID_FORMALITY, VALID_MODEL_TYPES, ApiError, ConfigError
from ..formats import available_formats
from . import config_store, docs, mcp_status

# Upload-Sessions: token -> Verzeichnis mit hochgeladener Quelldatei + Ausgaben
_SESSIONS = {}

# Laufende/fertige Uebersetzungs-Jobs: token -> {status, done, total, result, error, ...}.
# Ein Uebersetzungslauf laeuft im Hintergrund-Thread, damit die Seite einen echten
# Fortschrittsbalken zeigen kann und ein langer (lokaler) Lauf keinen minutenlangen
# HTTP-Request offen haelt. Das Ergebnis bleibt am Token abrufbar -> wieder aufrufbar.
_JOBS = {}

# Der lokale/LLM-Pfad (local.py) konfiguriert Base-URL/Key ueber Modul-Globals. Damit
# zwei parallele Browser-Tabs sich nicht die Endpoints ueberschreiben, wird jede lokale
# Uebersetzung serialisiert. Fuer einen Einzelnutzer auf 127.0.0.1 genuegt das.
_LOCAL_LOCK = threading.Lock()

# Jeder Upload legt ein Temp-Verzeichnis (mkdtemp) mit der Quelldatei + Ausgaben an. Ohne
# Deckel wuerden _SESSIONS/_JOBS und die Temp-Verzeichnisse ueber die Serverlaufzeit
# unbegrenzt wachsen (Speicher + Platte + zurueckgebliebene hochgeladene Dateien). Wir
# halten deshalb nur die juengsten N Sessions und raeumen den Rest weg; beim Beenden
# wird alles entfernt.
_MAX_SESSIONS = 20


def _prune_sessions():
    """Aeltere Sessions ueber dem Limit entfernen (Temp-Verzeichnis loeschen). Eine
    Session mit noch LAUFENDEM Job wird uebersprungen, damit ein aktiver Lauf nicht unter
    sich weggeraeumt wird. dict-Reihenfolge = Einfuege-/Alter-Reihenfolge (aeltester zuerst)."""
    removable = [t for t in _SESSIONS if _JOBS.get(t, {}).get("status") != "running"]
    for token in removable:
        if len(_SESSIONS) <= _MAX_SESSIONS:
            break
        sess = _SESSIONS.pop(token, None)
        _JOBS.pop(token, None)
        if isinstance(sess, dict):
            shutil.rmtree(sess.get("dir", ""), ignore_errors=True)


@atexit.register
def _cleanup_sessions():
    """Beim Beenden alle Temp-Verzeichnisse entfernen — sonst bleiben hochgeladene
    Dateien und Uebersetzungen im System-Temp liegen."""
    for sess in list(_SESSIONS.values()):
        if isinstance(sess, dict):
            shutil.rmtree(sess.get("dir", ""), ignore_errors=True)


def _active_job():
    """(token, job) fuer die Header-Anzeige: der zuletzt LAUFENDE Job, oder ein gerade
    FERTIGER/fehlgeschlagener, den man noch nicht angesehen hat (damit man zurueckfindet,
    wenn er fertig wurde, waehrend man woanders war). Nach dem Ansehen verschwindet er."""
    for token, job in reversed(list(_JOBS.items())):
        if job.get("status") == "running":
            return token, job
        if job.get("status") in ("done", "error") and not job.get("viewed"):
            return token, job
    return None


# Steuert, welcher Nav-Eintrag in der Sidebar aktiv ist.
NAV_GROUP = {
    "dashboard": "dash",
    "estimate": "dash",
    "check": "dash",
    "result": "dash",
    "upload": "up",
    "upload_estimate": "up",
    "upload_translate": "up",
    "settings": "settings",
    "mcp": "mcp",
    "docs": "docs",
    "changelog": "changelog",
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


def _num(n):
    """Tausendertrennzeichen (1,234) — die UI ist durchgehend englisch."""
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return n


_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def create_app(config_path=None, host="127.0.0.1"):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 8 MB Upload-Limit
    app.config["DEEPL_I18N_CONFIG"] = config_path
    # Laeuft der Server auf Loopback, erzwingen wir unten einen passenden Host-Header
    # (DNS-Rebinding-Schutz). Bei bewusster Bindung an 0.0.0.0/ein LAN-Interface entfaellt das.
    app.config["DEEPL_I18N_LOOPBACK"] = host in _LOOPBACK_HOSTS
    app.jinja_env.filters["num"] = _num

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
        # Laeuft irgendwo ein Uebersetzungs-Job, zeigt der Header auf JEDER Seite eine
        # Pille mit Fortschritt + Link zurueck (falls man weggeklickt hat).
        active = _active_job()
        return render_template(
            template,
            page=page,
            nav_group=NAV_GROUP.get(page, ""),
            key_ok=_key_ok(),
            current_target=current_target,
            nav_target=_nav_target(current_target),
            active_job=({"token": active[0], **active[1]} if active else None),
            **kwargs,
        )

    def _error(message, heading=None, back_url=None, back_label=None):
        return _page("error", "error.html", message=message, heading=heading, back_url=back_url, back_label=back_label)

    @app.before_request
    def _block_foreign_host():
        """DNS-Rebinding-Schutz: laeuft der Server auf Loopback, darf der Host-Header nur
        localhost/127.0.0.1/::1 sein. Eine fremde Domain, die per Rebinding auf 127.0.0.1
        zeigt, traegt ihren EIGENEN Namen im Host-Header — den weisen wir ab, damit eine
        beliebige Webseite die lokale UI nicht ueber den Umweg fernsteuern kann. Bei
        bewusster Bindung an ein Nicht-Loopback-Interface (--host 0.0.0.0) greift das nicht."""
        if not app.config.get("DEEPL_I18N_LOOPBACK"):
            return None
        hostname = (urlparse("//" + request.host).hostname or "").lower()
        if hostname not in _LOOPBACK_HOSTS:
            return jsonify({"ok": False, "error": "Rejected: unexpected Host header."}), 403
        return None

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
            return jsonify({"ok": False, "error": "Cross-origin request rejected."}), 403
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
        return _page(
            "dashboard",
            "dashboard.html",
            targets=targets,
            langs=langs,
            config_error=error,
            config_path=config_store.config_path(_cfg()),
        )

    @app.get("/estimate")
    def estimate():
        name = request.args.get("target", "")
        lang = request.args.get("lang") or None
        override = bool(request.args.get("override"))
        try:
            config, settings, _ = _settings_for(_cfg())
            tgt = core.get_target(config, name)
            est = core.estimate(
                tgt["input_path"],
                tgt["output_dir"],
                settings,
                lang_filter=lang.upper() if lang else None,
                override=override,
            )
        except ConfigError as e:
            return _error(str(e))
        return _page("estimate", "estimate.html", est=est, title=name, current_target=name, override=override)

    @app.get("/check")
    def check():
        name = request.args.get("target", "")
        lang = request.args.get("lang") or None
        try:
            config, settings, _ = _settings_for(_cfg())
            tgt = core.get_target(config, name)
            issues = core.check_translations(
                tgt["input_path"], tgt["output_dir"], settings, lang_filter=lang.upper() if lang else None
            )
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
        except ApiError as e:
            # Kontingent leer, Key ungueltig, offline: eine Meldung, keine 500-Seite.
            return _error(str(e), heading="DeepL is not reachable")
        return _page(
            "result", "translate_result.html", result=result, title=name, current_target=name, download_token=None
        )

    # --- Upload-Wizard -----------------------------------------------------
    def _upload_form_defaults(token=None):
        """Vorbelegung des Upload-Formulars. Nach 'Back' aus der Vorschau kommen die
        zuletzt eingegebenen Werte aus der Session (Datei bleibt dort auch liegen)."""
        prior = {}
        filename = None
        sess = _SESSIONS.get(token) if token else None
        if isinstance(sess, dict):
            prior = {k: sess["form"].get(k, "") for k in _WIZARD_FORM_FIELDS}
            filename = os.path.basename(sess["src"])
        return prior, filename, token if filename else None

    @app.get("/upload")
    def upload():
        # Vorschlaege als (code, name)-Paare -> Anzeige "DE — German"; freie Eingaben
        # bleiben erlaubt (der Wert ist immer nur der Code).
        languages = config_store.known_languages_named(None)
        source_languages = config_store.known_source_languages_named()
        prior, filename, token = _upload_form_defaults(request.args.get("token"))
        return _page(
            "upload",
            "upload.html",
            formats=available_formats(),
            languages=languages,
            source_languages=source_languages,
            prior=prior,
            prior_filename=filename,
            prior_token=token,
            default_model=local_default_model(),
            default_base_url=local_default_base_url(),
        )

    @app.post("/upload/estimate")
    def upload_estimate():
        f = request.files.get("file")
        reuse_token = request.form.get("token", "")
        reuse = _SESSIONS.get(reuse_token) if reuse_token else None

        if f and f.filename:
            # secure_filename entschaerft Pfad-Traversal (../, absolute Pfade, Separatoren).
            filename = secure_filename(f.filename) or "upload"
            token = secrets.token_hex(8)
            workdir = tempfile.mkdtemp(prefix="deepl-i18n-")
            src_path = os.path.join(workdir, filename)
            f.save(src_path)
        elif isinstance(reuse, dict) and os.path.exists(reuse["src"]):
            # Kein neuer Upload, aber die Datei liegt noch aus einem frueheren Schritt vor.
            token, workdir, src_path = reuse_token, reuse["dir"], reuse["src"]
            filename = os.path.basename(src_path)
        else:
            return _error("No file uploaded.")

        _SESSIONS[token] = {"dir": workdir, "src": src_path, "form": dict(request.form)}
        _prune_sessions()  # aeltere Uploads wegraeumen, damit Temp/Speicher nicht unbegrenzt waechst
        engine = request.form.get("engine", "deepl")
        try:
            settings = _upload_settings(request.form)
            est = core.estimate(src_path, workdir, settings)
        except ConfigError as e:
            if not (isinstance(reuse, dict) and workdir == reuse["dir"]):
                shutil.rmtree(workdir, ignore_errors=True)
            _SESSIONS.pop(token, None)
            return _error(str(e))
        return _page(
            "upload_estimate",
            "upload_estimate.html",
            est=est,
            token=token,
            filename=filename,
            engine=engine,
            llm_model=request.form.get("llm_model") or local_default_model(),
            llm_base_url=request.form.get("llm_base_url") or local_default_base_url(),
        )

    @app.post("/upload/translate")
    def upload_translate():
        token = request.form.get("token", "")
        sess = _SESSIONS.get(token)
        if not isinstance(sess, dict):
            return _error("Session expired — please upload the file again.")
        engine = sess["form"].get("engine", "deepl")
        api_key = request.form.get("api_key", "").strip()  # jetzt lesen — im Thread gibt es keinen request

        back = url_for("upload", token=token)
        try:
            settings = _upload_settings(sess["form"])
            total = core.count_missing_units(sess["src"], sess["dir"], settings)
        except ConfigError as e:
            return _error(str(e), back_url=back, back_label="← Back to the upload")

        job = {
            "status": "running",
            "done": 0,
            "total": total,
            "result": None,
            "error": None,
            "cancel": False,
            "title": os.path.basename(sess["src"]),
            "engine": engine,
        }
        _JOBS[token] = job

        def on_advance():
            job["done"] += 1

        def cancel_check():
            return job.get("cancel", False)

        def work():
            # Laeuft im Hintergrund-Thread: nur core/local, kein request/render.
            try:
                if engine == "local":
                    result = _translate_local(sess, settings, api_key, on_advance=on_advance, cancel_check=cancel_check)
                else:
                    result = core.translate_target(
                        sess["src"],
                        sess["dir"],
                        settings,
                        api_key=api_key or None,
                        on_advance=on_advance,
                        cancel_check=cancel_check,
                    )
                job["result"] = result
                job["status"] = "done"
            except (ConfigError, ApiError) as e:
                job["error"] = str(e)
                job["status"] = "error"
            except Exception as e:  # noqa: BLE001 — sonst stirbt der Thread stumm
                job["error"] = f"Unexpected error: {e}"
                job["status"] = "error"

        threading.Thread(target=work, daemon=True).start()
        return _page(
            "upload_translate", "translating.html", token=token, total=total, engine=engine, title=job["title"]
        )

    @app.get("/upload/status/<token>")
    def upload_status(token):
        job = _JOBS.get(token)
        if not isinstance(job, dict):
            return jsonify({"status": "missing"})
        return jsonify({k: job[k] for k in ("status", "done", "total", "error")})

    @app.post("/upload/cancel/<token>")
    def upload_cancel(token):
        # Kooperativer Abbruch: das Flag setzen; der Lauf stoppt am naechsten Batch/Sprach-
        # Rand, speichert das bis dahin Uebersetzte und endet als "Stopped".
        job = _JOBS.get(token)
        if isinstance(job, dict) and job.get("status") == "running":
            job["cancel"] = True
            return jsonify({"ok": True})
        return jsonify({"ok": False})

    @app.get("/upload/result/<token>")
    def upload_result(token):
        job = _JOBS.get(token)
        if not isinstance(job, dict):
            return _error("Session expired — please upload the file again.")
        if job["status"] == "running":
            # Noch nicht fertig -> wieder die Fortschrittsseite (revisitable).
            return _page(
                "upload_translate",
                "translating.html",
                token=token,
                total=job["total"],
                engine=job["engine"],
                title=job["title"],
            )
        job["viewed"] = True  # angesehen -> aus der Header-Pille nehmen
        if job["status"] == "error":
            heading = (
                "The local model server is not reachable" if job["engine"] == "local" else "DeepL is not reachable"
            )
            # Zurueck zum Upload (mit Token) statt nur ins Dashboard: Datei + Eingaben
            # bleiben erhalten, man kann z.B. den fehlenden Key ergaenzen und neu starten.
            return _error(
                job["error"],
                heading=heading,
                back_url=url_for("upload", token=token),
                back_label="← Back to the upload",
            )
        return _page(
            "result",
            "translate_result.html",
            result=job["result"],
            title=job["title"],
            download_token=token,
            engine=job["engine"],
        )

    @app.get("/download/<token>")
    def download(token):
        sess = _SESSIONS.get(token)
        if not isinstance(sess, dict):
            return _error("Session expired.")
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
        # Quellsprachen sind eine EIGENE Liste — die Zielliste kennt kein blankes "EN".
        source_languages, source_languages_source = config_store.known_source_languages()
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
            # Als dict uebergeben und im Template mit |tojson serialisieren: Flasks tojson
            # escaped < > & ' (als \uXXXX), sodass ein Config-Wert mit "</script>" nicht aus
            # dem <script>-Tag ausbrechen kann. json.dumps allein tut das NICHT.
            state=state,
            config_file=path,
            config_exists=os.path.exists(path),
            config_error=config_error,
            languages=languages,
            languages_source=languages_source,
            source_languages=source_languages,
            source_languages_source=source_languages_source,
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
            return jsonify({"ok": False, "error": f"Write failed: {e}"})
        return jsonify({"ok": True, "warnings": warnings})

    @app.post("/api/apikey")
    def api_apikey():
        payload = request.get_json(silent=True) or {}
        try:
            config_store.write_api_key(payload.get("key", ""))
        except ConfigError as e:
            return jsonify({"ok": False, "error": str(e)})
        except OSError as e:
            return jsonify({"ok": False, "error": f"Writing the .env failed: {e}"})
        # Neuen Status zurueckgeben, damit die Seite ihn OHNE Reload aktualisieren kann.
        found, source, masked = config_store.key_status()
        return jsonify({"ok": True, "found": found, "source": source, "masked": masked})

    @app.post("/api/usage")
    def api_usage():
        try:
            info = core.get_usage_info()
        except ConfigError as e:
            return jsonify({"ok": False, "error": str(e)})
        except Exception as e:
            return jsonify({"ok": False, "error": f"DeepL request failed: {e}"})
        if not info.get("valid"):
            return jsonify({"ok": False, "error": "DeepL reports no character usage for this key."})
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

    # --- Doku / Changelog ---------------------------------------------------
    def _markdown_page(page, template, filename, metadata_fallback=False, **kwargs):
        text, source, error = docs.load_markdown(filename, allow_metadata_fallback=metadata_fallback)
        if error:
            return _page(page, template, html="", toc="", source=None, warning=None, error=error, **kwargs)
        html, toc, warning = docs.render(text)
        return _page(page, template, html=html, toc=toc, source=source, warning=warning, error=None, **kwargs)

    # endpoint="docs" explizit: die Funktion darf nicht `docs` heissen, das ist das Modul.
    @app.get("/docs", endpoint="docs")
    def docs_page():
        # README als Metadata-Fallback: im Wheel liegt die Datei nicht mehr daneben,
        # ihr Text aber als Long-Description in den Paket-Metadaten.
        return _markdown_page("docs", "docs.html", "README.md", metadata_fallback=True)

    @app.get("/changelog")
    def changelog():
        return _markdown_page("changelog", "changelog.html", "CHANGELOG.md", version=__version__)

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


# Felder, die der Wizard sich ueber die Session merkt (fuers Prefill nach "Back"). Der
# API-Key wird bewusst NICHT gemerkt — er wird pro Uebersetzung neu eingegeben.
_WIZARD_FORM_FIELDS = (
    "source_lang",
    "target_langs",
    "formality",
    "file_format",
    "context",
    "engine",
    "llm_base_url",
    "llm_model",
)


def local_default_base_url():
    from .. import local

    return local.BASE_URL


def local_default_model():
    from .. import local

    return local.DEFAULT_MODEL


def _translate_local(sess, settings, api_key, on_advance=None, cancel_check=None):
    """Uebersetzt die Wizard-Datei mit dem lokalen/OpenAI-kompatiblen Modell.

    Der Endpoint (base_url/api_key) wird pro Aufruf gesetzt; local.py haelt ihn in
    Modul-Globals, deshalb serialisiert die Lock parallele Tabs. api_key wird vom Aufrufer
    uebergeben (im Hintergrund-Thread gibt es keinen request-Kontext mehr)."""
    from .. import local

    base_url = sess["form"].get("llm_base_url") or local.BASE_URL
    model = sess["form"].get("llm_model") or local.DEFAULT_MODEL

    with _LOCAL_LOCK:
        local.set_endpoint(base_url, api_key)
        ok, msg = local.probe_server(model)
        if not ok:
            raise ApiError(msg)
        result = local.translate_target_local(
            sess["src"], sess["dir"], settings, model, on_advance=on_advance, cancel_check=cancel_check
        )
    result["engine"] = "local"
    result["model"] = model
    result["server_note"] = msg  # z.B. "Modell noch nicht geladen" — Hinweis, kein Fehler
    return result


def serve(host="127.0.0.1", port=8765, config_path=None, open_browser=True):
    app = create_app(config_path, host=host)
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(
            f"WARNING: The web UI binds to {host} and is therefore reachable over the network.\n"
            "         It has NO authentication, can read AND write files\n"
            "         (config.json, .env, translations) and can spend DeepL quota.\n"
            "         Only use it on trusted networks or behind a reverse proxy."
        )
    url = f"http://{host}:{port}/"
    print(f"deepl-i18n web UI: {url}  (Ctrl+C to stop)")
    if open_browser:
        import threading
        import webbrowser

        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=port)
