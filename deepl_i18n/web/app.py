"""Lokale Web-UI: Config-Dashboard (A) + Upload-Wizard (B).

Startet nur auf 127.0.0.1 (nicht im Netz erreichbar). API-Key und Dateien bleiben lokal.
Aufruf ueber das CLI: deepl-i18n serve
"""

import io
import os
import secrets
import shutil
import tempfile
import zipfile

from flask import Flask, render_template, request, send_file
from jinja2 import DictLoader
from werkzeug.utils import secure_filename

from .. import core
from ..core import ConfigError
from ..formats import available_formats

# Upload-Sessions: token -> Verzeichnis mit hochgeladener Quelldatei + Ausgaben
_SESSIONS = {}

BASE = """
<!doctype html>
<html lang="de">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>deepl-i18n</title>
<style>
  :root { color-scheme: light dark; }
  body { font-family: system-ui, sans-serif; max-width: 900px; margin: 0 auto; padding: 1.5rem; line-height: 1.5; }
  header { display: flex; gap: 1rem; align-items: baseline; border-bottom: 1px solid #8884; padding-bottom: .5rem; margin-bottom: 1.5rem; }
  header h1 { font-size: 1.2rem; margin: 0; }
  nav a { margin-right: 1rem; }
  .card { border: 1px solid #8884; border-radius: 8px; padding: 1rem; margin: 1rem 0; }
  .muted { color: #8888; }
  .ok { color: #1a7f37; } .warn { color: #b26a00; } .err { color: #b30000; }
  table { border-collapse: collapse; width: 100%; }
  th, td { border-bottom: 1px solid #8883; padding: .35rem .5rem; text-align: left; vertical-align: top; }
  code { background: #8882; padding: 0 .25rem; border-radius: 3px; }
  button, input[type=submit] { padding: .4rem .8rem; cursor: pointer; }
  label { display: inline-block; margin: .2rem .6rem .2rem 0; }
  input[type=text], textarea, select { padding: .3rem; }
  form.inline { display: inline; }
</style>
</head>
<body>
<header>
  <h1>🌍 deepl-i18n</h1>
  <nav><a href="{{ url_for('dashboard') }}">Dashboard</a><a href="{{ url_for('upload') }}">Upload</a></nav>
</header>
{% block content %}{% endblock %}
<p class="muted" style="margin-top:2rem">Laeuft lokal auf 127.0.0.1 — dein API-Key und deine Dateien bleiben auf diesem Rechner.</p>
</body></html>
"""

DASHBOARD = """
{% extends "base" %}{% block content %}
<h2>Config-Dashboard</h2>
{% if key_ok %}<p class="ok">✓ DeepL API-Key gefunden.</p>
{% else %}<p class="warn">⚠ Kein API-Key (DEEPL_API_KEY / .env). Vorschau &amp; Check gehen ohne Key; Uebersetzen braucht einen.</p>{% endif %}
{% if config_error %}
  <div class="card err">Keine Config geladen: {{ config_error }}<br><span class="muted">Lege eine config.json an oder nutze den <a href="{{ url_for('upload') }}">Upload-Wizard</a>.</span></div>
{% else %}
  {% for name, tgt in targets.items() %}
  <div class="card">
    <strong>{{ name }}</strong><br>
    <span class="muted">{{ tgt.input_path }} → {{ tgt.output_dir }}</span>
    <p>
      <a href="{{ url_for('estimate', target=name) }}"><button type="button">Vorschau (Kosten)</button></a>
      <a href="{{ url_for('check', target=name) }}"><button type="button">Check</button></a>
    </p>
    <form method="post" action="{{ url_for('translate') }}">
      <input type="hidden" name="target" value="{{ name }}">
      <label>Sprache:
        <select name="lang"><option value="">alle</option>{% for l in langs %}<option>{{ l }}</option>{% endfor %}</select>
      </label>
      <label><input type="checkbox" name="override"> override</label>
      <label><input type="checkbox" name="backup"> backup</label>
      <input type="submit" value="Uebersetzen">
    </form>
  </div>
  {% endfor %}
{% endif %}
{% endblock %}
"""

ESTIMATE = """
{% extends "base" %}{% block content %}
<h2>Vorschau — {{ title }}</h2>
<p>Master-Keys: {{ est.master_keys }} · Fehlende Keys gesamt: <strong>{{ est.total_missing_keys }}</strong>
   · Zeichen: <strong>{{ "{:,}".format(est.total_chars) }}</strong>
   · {% if est.fits_free_tier %}<span class="ok">passt ins Free-Abo</span>{% else %}<span class="warn">ueberschreitet Free-Abo</span>{% endif %}</p>
<table><tr><th>Sprache</th><th>Fehlende Keys</th><th>Zeichen</th></tr>
{% for lang, d in est.per_language.items() %}<tr><td>{{ lang }}</td><td>{{ d.missing_keys }}</td><td>{{ "{:,}".format(d.chars) }}</td></tr>{% endfor %}
</table>
<p class="muted">Keine API-Aufrufe, kein Kontingent verbraucht.</p>
{% endblock %}
"""

CHECK = """
{% extends "base" %}{% block content %}
<h2>Check — {{ title }}</h2>
{% if not issues %}<p class="ok">✓ Keine Probleme gefunden.</p>
{% else %}<p class="err">{{ issues|length }} Problem(e):</p><ul>{% for i in issues %}<li>{{ i }}</li>{% endfor %}</ul>{% endif %}
{% endblock %}
"""

TRANSLATE_RESULT = """
{% extends "base" %}{% block content %}
<h2>Uebersetzt — {{ title }}</h2>
<p>Diesen Lauf abgerechnet: <strong>{{ "{:,}".format(result.total_billed) }}</strong> Zeichen.</p>
{% for r in result.languages %}
  <div class="card">
    <strong>{{ r.lang }}</strong> —
    {% if r.status == 'translated' %}<span class="ok">{{ r.count }} Keys uebersetzt</span>
    {% elif r.status == 'nothing' %}<span class="muted">nichts zu tun</span>
    {% else %}<span class="warn">von DeepL nicht unterstuetzt</span>{% endif %}
    {% if r.warnings %}<p class="warn">{{ r.warnings|length }} Platzhalter-Warnung(en)</p>{% endif %}
    {% if r.translated %}
      <table><tr><th>Key</th><th>Quelle</th><th>Uebersetzung</th></tr>
      {% for key, src, tgt in r.translated[:50] %}<tr><td><code>{{ key }}</code></td><td>{{ src }}</td><td>{{ tgt }}</td></tr>{% endfor %}
      </table>
      {% if r.translated|length > 50 %}<p class="muted">… und {{ r.translated|length - 50 }} weitere.</p>{% endif %}
    {% endif %}
  </div>
{% endfor %}
{% if download_token %}<p><a href="{{ url_for('download', token=download_token) }}"><button type="button">⬇ Als ZIP herunterladen</button></a></p>{% endif %}
{% endblock %}
"""

UPLOAD = """
{% extends "base" %}{% block content %}
<h2>Upload-Wizard</h2>
<p class="muted">Quelldatei hochladen, Sprachen waehlen, Vorschau, uebersetzen, ZIP laden — ohne config.json.</p>
<form method="post" action="{{ url_for('upload_estimate') }}" enctype="multipart/form-data">
  <p><label>Quelldatei: <input type="file" name="file" required></label>
     <span class="muted">json, yaml, arb, strings, properties, xml, csv</span></p>
  <p><label>Quellsprache: <input type="text" name="source_lang" value="EN" size="6"></label>
     <label>Zielsprachen (komma-getrennt): <input type="text" name="target_langs" value="DE, FR, ES" size="30" required></label></p>
  <p><label>Formality:
     <select name="formality"><option value="default">default</option><option>less</option><option>more</option><option>prefer_less</option><option>prefer_more</option></select></label>
     <label>Format erzwingen:
     <select name="file_format"><option value="">auto</option>{% for f in formats %}<option>{{ f }}</option>{% endfor %}</select></label></p>
  <p><label>Kontext (optional):<br><textarea name="context" rows="2" cols="60"></textarea></label></p>
  <p><input type="submit" value="Vorschau"></p>
</form>
{% endblock %}
"""

UPLOAD_ESTIMATE = """
{% extends "base" %}{% block content %}
<h2>Vorschau — {{ filename }}</h2>
<p>Fehlende Keys: <strong>{{ est.total_missing_keys }}</strong> · Zeichen: <strong>{{ "{:,}".format(est.total_chars) }}</strong>
   · {% if est.fits_free_tier %}<span class="ok">passt ins Free-Abo</span>{% else %}<span class="warn">ueberschreitet Free-Abo</span>{% endif %}</p>
<table><tr><th>Sprache</th><th>Fehlende Keys</th><th>Zeichen</th></tr>
{% for lang, d in est.per_language.items() %}<tr><td>{{ lang }}</td><td>{{ d.missing_keys }}</td><td>{{ "{:,}".format(d.chars) }}</td></tr>{% endfor %}</table>
<form method="post" action="{{ url_for('upload_translate') }}">
  <input type="hidden" name="token" value="{{ token }}">
  <p><label>DeepL API-Key (falls nicht via env/.env): <input type="text" name="api_key" size="40"></label></p>
  <p><input type="submit" value="Jetzt uebersetzen"></p>
</form>
{% endblock %}
"""

ERROR = """
{% extends "base" %}{% block content %}
<div class="card err"><strong>Fehler:</strong> {{ message }}</div>
<p><a href="{{ url_for('dashboard') }}">Zurueck</a></p>
{% endblock %}
"""

TEMPLATES = {
    "base": BASE,
    "dashboard": DASHBOARD,
    "estimate": ESTIMATE,
    "check": CHECK,
    "translate_result": TRANSLATE_RESULT,
    "upload": UPLOAD,
    "upload_estimate": UPLOAD_ESTIMATE,
    "error": ERROR,
}


def _settings_for(config_path):
    """(config, settings, error_message) — laedt die lokale config.json fuer das Dashboard."""
    try:
        config = core.load_config(config_path)
        settings = core.build_settings(config)
        return config, settings, None
    except ConfigError as e:
        return None, None, str(e)


def create_app(config_path=None):
    app = Flask(__name__)
    app.jinja_loader = DictLoader(TEMPLATES)
    app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 8 MB Upload-Limit
    app.config["DEEPL_I18N_CONFIG"] = config_path

    def _cfg():
        return app.config["DEEPL_I18N_CONFIG"]

    def _key_ok():
        try:
            core.load_api_key()
            return True
        except ConfigError:
            return False

    @app.get("/")
    def dashboard():
        config, _, error = _settings_for(_cfg())
        targets = config.get("targets", {}) if config else {}
        langs = []
        if config:
            try:
                langs = core.build_settings(config).output_languages
            except ConfigError:
                langs = []
        return render_template("dashboard", targets=targets, langs=langs, key_ok=_key_ok(), config_error=error)

    @app.get("/estimate")
    def estimate():
        name = request.args.get("target", "")
        try:
            config, settings, _ = _settings_for(_cfg())
            tgt = core.get_target(config, name)
            est = core.estimate(tgt["input_path"], tgt["output_dir"], settings)
        except ConfigError as e:
            return render_template("error", message=str(e))
        return render_template("estimate", est=est, title=name)

    @app.get("/check")
    def check():
        name = request.args.get("target", "")
        try:
            config, settings, _ = _settings_for(_cfg())
            tgt = core.get_target(config, name)
            issues = core.check_translations(tgt["input_path"], tgt["output_dir"], settings)
        except ConfigError as e:
            return render_template("error", message=str(e))
        return render_template("check", issues=issues, title=name)

    @app.post("/translate")
    def translate():
        name = request.form.get("target", "")
        lang = request.form.get("lang") or None
        override = bool(request.form.get("override"))
        backup = bool(request.form.get("backup"))
        try:
            config, settings, _ = _settings_for(_cfg())
            tgt = core.get_target(config, name)
            result = core.translate_target(
                tgt["input_path"],
                tgt["output_dir"],
                settings,
                lang_filter=lang.upper() if lang else None,
                override=override,
                backup=backup,
            )
        except ConfigError as e:
            return render_template("error", message=str(e))
        return render_template("translate_result", result=result, title=name, download_token=None)

    # --- Upload-Wizard -----------------------------------------------------
    @app.get("/upload")
    def upload():
        return render_template("upload", formats=available_formats())

    @app.post("/upload/estimate")
    def upload_estimate():
        f = request.files.get("file")
        if not f or not f.filename:
            return render_template("error", message="Keine Datei hochgeladen.")
        # secure_filename entschaerft Pfad-Traversal (../, absolute Pfade, Separatoren).
        filename = secure_filename(f.filename) or "upload"
        token = secrets.token_hex(8)
        workdir = tempfile.mkdtemp(prefix="deepl-i18n-")
        src_path = os.path.join(workdir, filename)
        f.save(src_path)
        # Einstellungen fuer den Uebersetzungsschritt merken
        _SESSIONS[token] = {"dir": workdir, "src": src_path, "form": dict(request.form)}

        try:
            settings = _upload_settings(request.form)
            est = core.estimate(src_path, workdir, settings)
        except ConfigError as e:
            shutil.rmtree(workdir, ignore_errors=True)
            _SESSIONS.pop(token, None)
            return render_template("error", message=str(e))
        return render_template("upload_estimate", est=est, token=token, filename=filename)

    @app.post("/upload/translate")
    def upload_translate():
        token = request.form.get("token", "")
        sess = _SESSIONS.get(token)
        if not isinstance(sess, dict):
            return render_template("error", message="Sitzung abgelaufen — bitte Datei erneut hochladen.")
        # Key nur an DIESEN Aufruf reichen — nicht global in os.environ setzen,
        # sonst wuerde er in andere Requests/Sessions lecken.
        api_key = request.form.get("api_key", "").strip()
        try:
            settings = _upload_settings(sess["form"])
            result = core.translate_target(sess["src"], sess["dir"], settings, api_key=api_key or None)
        except ConfigError as e:
            return render_template("error", message=str(e))
        return render_template(
            "translate_result", result=result, title=os.path.basename(sess["src"]), download_token=token
        )

    @app.get("/download/<token>")
    def download(token):
        sess = _SESSIONS.get(token)
        if not isinstance(sess, dict):
            return render_template("error", message="Sitzung abgelaufen.")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for fname in os.listdir(sess["dir"]):
                path = os.path.join(sess["dir"], fname)
                if os.path.isfile(path) and path != sess["src"] and fname != "supported_languages.json":
                    zf.write(path, fname)
        buf.seek(0)
        return send_file(buf, mimetype="application/zip", as_attachment=True, download_name="translations.zip")

    return app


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
            "         Sie hat KEINE Authentifizierung und erlaubt Datei-Zugriff sowie DeepL-Nutzung.\n"
            "         Nur in vertrauenswuerdigen Netzen bzw. hinter einem Reverse-Proxy einsetzen."
        )
    url = f"http://{host}:{port}/"
    print(f"deepl-i18n Web-UI: {url}  (Strg+C zum Beenden)")
    if open_browser:
        import threading
        import webbrowser

        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=port)
