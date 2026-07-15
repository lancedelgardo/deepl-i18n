"""Rendert die Projekt-Dokumentation (README.md) und den Changelog (CHANGELOG.md)
fuer die Web-UI.

Zwei Dinge sind hier bewusst so geloest:

- Die Dateien liegen NEBEN dem Paket (Repo-Wurzel), nicht darin. Bei einer Installation
  aus dem Wheel gibt es sie deshalb nicht mehr. Fuer das README rettet uns die
  Paket-Metadata (pyproject setzt `readme = "README.md"`, der Text landet als
  Long-Description im Wheel); fuer den Changelog bleibt ein ehrlicher Hinweis mit Link.
- Externe Bilder (die Badges im README) werden aus dem gerenderten HTML entfernt. Die UI
  verspricht, dass nichts den Rechner verlaesst — ein Badge von shields.io waere ein
  stiller Netzwerk-Request von genau dieser Seite aus.
"""

import os
import re

REPO_URL = "https://github.com/lancedelgardo/deepl-i18n"

MARKDOWN_EXTENSIONS = ["fenced_code", "tables", "sane_lists", "toc"]


def _package_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_doc(filename):
    """Absoluter Pfad zur Markdown-Datei, oder None."""
    candidates = [
        os.path.join(os.path.dirname(_package_root()), filename),  # Repo/editable install
        os.path.join(os.getcwd(), filename),  # aus dem Projektordner gestartet
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def _readme_from_metadata():
    """Long-Description der installierten Distribution — das ist das README, auch wenn
    die Datei selbst nicht mit ausgeliefert wurde."""
    try:
        from importlib.metadata import metadata

        meta = metadata("deepl-i18n")
    except Exception:
        return None
    content_type = (meta.get("Description-Content-Type") or "").lower()
    if "markdown" not in content_type:
        return None
    text = meta.get_payload() if hasattr(meta, "get_payload") else None
    text = text or meta.get("Description")
    return text.strip() or None if isinstance(text, str) else None


def load_markdown(filename, allow_metadata_fallback=False):
    """(text, quelle, fehler). `quelle` ist der Dateipfad oder eine kurze Herkunftsangabe."""
    path = find_doc(filename)
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                return f.read(), path, None
        except OSError as e:
            return None, None, f"{filename} could not be read: {e}"

    if allow_metadata_fallback:
        text = _readme_from_metadata()
        if text:
            return text, "package metadata", None

    return (
        None,
        None,
        (
            f"{filename} was not found. It lives in the project repository and is not shipped "
            f"inside the installed package — read it at {REPO_URL}."
        ),
    )


def render(text):
    """(html, toc, warnung). Ohne das `markdown`-Paket wird der Rohtext gezeigt statt
    einer Fehlerseite: die Doku ist auch unformatiert lesbar."""
    try:
        import markdown as md
    except ImportError:
        from markupsafe import escape

        return (
            f"<pre class='md-raw'>{escape(text)}</pre>",
            "",
            "Rendered as plain text — install the 'markdown' package (pip install deepl-i18n[ui]) "
            "for formatted documentation.",
        )

    converter = md.Markdown(extensions=MARKDOWN_EXTENSIONS, output_format="html")
    html = converter.convert(text)
    toc = getattr(converter, "toc", "") or ""
    # Python-Markdown sanitisiert NICHT — rohes HTML im Quelltext geht 1:1 durch. Wird das
    # Tool in einem Verzeichnis mit fremder README/CHANGELOG gestartet, waere ein
    # <script>/onload= darin sonst aktiv. Vor den uebrigen Transforms entschaerfen.
    html = _sanitize(_strip_unloadable_images(_external_links_new_tab(_local_doc_links(html))))
    return html, _sanitize(toc), None


# Nicht vollstaendig (regexbasiert, kein DOM-Parser) — aber deckt die ueblichen
# aktiven Vektoren ab: Skript-/Einbettungs-Tags, Inline-Event-Handler, javascript:-URLs.
_ACTIVE_TAGS = re.compile(r"<\s*/?\s*(script|iframe|object|embed|link|meta|base|form)\b[^>]*>", re.IGNORECASE)
_EVENT_HANDLER = re.compile(r"""\son[a-z]+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""", re.IGNORECASE)
_JS_URI = re.compile(r"""((?:href|src)\s*=\s*)("|')\s*javascript:[^"']*(\2)""", re.IGNORECASE)


def _sanitize(html):
    html = _ACTIVE_TAGS.sub("", html)
    html = _EVENT_HANDLER.sub("", html)
    html = _JS_URI.sub(r"\1\2#\2", html)
    return html


# README.md <-> CHANGELOG.md verlinken sich gegenseitig. Auf GitHub stimmen diese Pfade,
# in der UI waeren es 404er — hier zeigen die Dokumente unter /docs bzw. /changelog.
_DOC_ROUTES = {"readme.md": "/docs", "changelog.md": "/changelog"}


def _local_doc_links(html):
    def repl(m):
        target = _DOC_ROUTES.get(m.group("file").lower())
        return f'<a href="{target}{m.group("anchor") or ""}"' if target else m.group(0)

    return re.sub(
        r'<a href="(?:\./)?(?P<file>README\.md|CHANGELOG\.md)(?P<anchor>#[^"]*)?"',
        repl,
        html,
        flags=re.IGNORECASE,
    )


def _strip_unloadable_images(html):
    """Bilder entfernen, die die Web-UI nicht anzeigen kann: externe Badges (waeren ein
    Netzwerk-Request — die UI bleibt offline) und lokale Pfade wie `docs/screenshots/...`
    (es gibt dafuer keine Static-Route, sie waeren ein 404/kaputtes Bild). Auf GitHub
    werden beide normal gerendert, das README bleibt dort unveraendert nuetzlich."""
    return re.sub(r"<img\b[^>]*>", "", html, flags=re.IGNORECASE)


def _external_links_new_tab(html):
    return re.sub(
        r'<a href="(https?://[^"]+)"',
        r'<a href="\1" target="_blank" rel="noopener noreferrer"',
        html,
        flags=re.IGNORECASE,
    )
