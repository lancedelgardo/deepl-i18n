"""Lesen und Schreiben von config.json / .env aus der Web-UI.

Die Schreibpfade sind bewusst konservativ:

- Validiert wird mit core.build_settings — derselben Funktion, die CLI und MCP nutzen.
  Eine ungueltige Config wird nie gespeichert.
- Geschrieben wird in eine Temp-Datei im Zielverzeichnis und dann per os.replace
  atomar umbenannt. Ein Absturz mitten im Schreiben kann die Config nicht zerreissen,
  und ein parallel laufender `watch` sieht immer eine vollstaendige Datei.
- Felder, die die UI nicht verwaltet (Kommentare gibt es in JSON nicht, aber
  Zusatzfelder schon), bleiben erhalten: das geladene dict wird mutiert, nicht
  neu aufgebaut. Die Key-Reihenfolge bleibt damit stabil (git-freundlich).
- Der API-Key landet NIE in der config.json — die liegt oft im Repo. Er geht in die
  .env, und zwar zeilenweise: andere Variablen (LLM_BASE_URL, ...) bleiben stehen.
"""

import contextlib
import json
import os
import re
import shutil
import tempfile

from ..core import build_settings, get_target
from ..errors import ConfigError

# Von der Einstellungen-Seite verwaltete Felder. Alles andere in der config.json
# wird beim Speichern unangetastet durchgereicht.
MANAGED_FIELDS = (
    "source_lang",
    "output_languages",
    "formality",
    "model_type",
    "file_format",
    "context",
    "placeholder_pattern",
    "glossary",
    "filename_overrides",
    "targets",
)

# Fallback, wenn noch kein supported_languages.json gecacht ist (der Cache entsteht
# erst nach dem ersten DeepL-Aufruf). Reines Komfort-Dropdown — Freitext bleibt erlaubt.
FALLBACK_LANGUAGES = [
    "AR",
    "BG",
    "CS",
    "DA",
    "DE",
    "EL",
    "EN-GB",
    "EN-US",
    "ES",
    "ET",
    "FI",
    "FR",
    "HU",
    "ID",
    "IT",
    "JA",
    "KO",
    "LT",
    "LV",
    "NB",
    "NL",
    "PL",
    "PT-BR",
    "PT-PT",
    "RO",
    "RU",
    "SK",
    "SL",
    "SV",
    "TR",
    "UK",
    "ZH",
]


def config_path(explicit=None):
    """Pfad zur config.json — auch dann, wenn die Datei noch gar nicht existiert."""
    return explicit or os.path.join(os.getcwd(), "config.json")


def env_path():
    return os.path.join(os.getcwd(), ".env")


def load_raw(path):
    """(config_dict, fehler_oder_None). Fehlende Datei ist KEIN Fehler — dann {}:
    die Einstellungen-Seite muss auch ohne config.json bedienbar sein und legt beim
    Speichern eine neue an."""
    if not os.path.exists(path):
        return {}, None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        return {}, f"config.json enthält ungültiges JSON: {e}"
    except OSError as e:
        return {}, f"config.json nicht lesbar: {e}"
    if not isinstance(data, dict):
        return {}, "config.json muss ein JSON-Objekt sein."
    return data, None


def _atomic_write(path, text):
    """Temp-Datei im Zielverzeichnis + os.replace — auf jedem Dateisystem atomar,
    weil nicht ueber Laufwerksgrenzen verschoben wird."""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _validate_targets(targets):
    if not isinstance(targets, dict):
        raise ConfigError("'targets' muss ein Objekt sein (Name → {input_path, output_dir}).")
    for name in targets:
        if not name.strip():
            raise ConfigError("Ein Target braucht einen Namen.")
        get_target({"targets": targets}, name)  # prueft input_path/output_dir


def target_path_warnings(targets):
    """Nicht-blockierende Hinweise: fehlende Pfade und absolute Pfade (Docker!)."""
    warnings = []
    if not isinstance(targets, dict):
        return warnings
    for name, tgt in targets.items():
        if not isinstance(tgt, dict):
            continue
        input_path = tgt.get("input_path", "")
        output_dir = tgt.get("output_dir", "")
        if input_path and not os.path.exists(input_path):
            warnings.append(f"{name}: Master-Datei existiert nicht: {input_path}")
        if output_dir and not os.path.isdir(output_dir):
            warnings.append(f"{name}: Output-Verzeichnis existiert nicht: {output_dir}")
        for label, value in (("input_path", input_path), ("output_dir", output_dir)):
            if value and os.path.isabs(value):
                warnings.append(
                    f"{name}: {label} ist ein absoluter Pfad — im Docker-Container nicht erreichbar. "
                    "Relative Pfade innerhalb des Projekts sind portabler."
                )
    return warnings


def save_config(path, incoming, backup=True):
    """Merged `incoming` (nur MANAGED_FIELDS) in die bestehende config.json, validiert
    das Ergebnis und schreibt es atomar. Wirft ConfigError, wenn etwas nicht stimmt —
    dann bleibt die Datei auf der Platte unveraendert.

    Ein Feld mit Wert None wird aus der Config ENTFERNT (z.B. Glossar abgewaehlt).
    Rueckgabe: Liste nicht-blockierender Warnungen.
    """
    if not isinstance(incoming, dict):
        raise ConfigError("Ungültige Anfrage: erwartet wurde ein JSON-Objekt.")

    existing, error = load_raw(path)
    if error:
        # Kaputtes JSON: nicht blind ueberschreiben — sonst ist die Datei weg, bevor
        # der Nutzer sie retten konnte. Er muss sie erst von Hand reparieren.
        raise ConfigError(f"{error} Bitte die Datei erst reparieren — die UI überschreibt sie nicht.")

    merged = dict(existing)
    for key in MANAGED_FIELDS:
        if key not in incoming:
            continue
        value = incoming[key]
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value

    _validate_targets(merged.get("targets", {}))
    build_settings(merged)  # wirft ConfigError bei ungueltigen Feldern

    if backup and os.path.exists(path):
        try:
            shutil.copy2(path, path + ".bak")
        except OSError as e:
            raise ConfigError(f"Backup ({path}.bak) fehlgeschlagen — nichts geschrieben: {e}")

    _atomic_write(path, json.dumps(merged, ensure_ascii=False, indent=2) + "\n")
    return target_path_warnings(merged.get("targets", {}))


# --- API-Key / .env ----------------------------------------------------------


def mask_key(key):
    """Nur die letzten 4 Zeichen zeigen — genug zum Wiedererkennen, nutzlos zum Klauen."""
    if not key:
        return ""
    tail = key[-4:]
    return "·" * max(len(key) - 4, 4) + tail


def key_status():
    """(gefunden, quelle, maskiert) — Quelle ist 'Umgebungsvariable' oder '.env'.

    Reihenfolge wie in core.load_api_key: os.environ schlaegt .env. Steht in beiden
    derselbe Wert, nennen wir die .env als Quelle — Flask laedt sie beim Start selbst
    in os.environ, und "Umgebungsvariable" waere dann irrefuehrend.
    """
    from_env = os.environ.get("DEEPL_API_KEY", "").strip()
    from_file = _env_file_key()
    if from_env:
        source = ".env" if from_env == from_file else "Umgebungsvariable"
        return True, source, mask_key(from_env)
    if from_file:
        return True, ".env", mask_key(from_file)
    return False, None, ""


def _env_file_key():
    """DEEPL_API_KEY aus der .env-Datei, oder ''."""
    for line in _env_lines(env_path()):
        name, sep, value = line.partition("=")
        if sep and name.strip() == "DEEPL_API_KEY":
            return value.strip().strip('"').strip("'")
    return ""


def _env_lines(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError:
        return []


def write_api_key(key):
    """Setzt DEEPL_API_KEY in der .env. Andere Zeilen bleiben unveraendert — die .env
    haelt oft auch LLM_BASE_URL/LLM_MODEL, die duerfen nicht verschwinden."""
    key = (key or "").strip()
    if not key:
        raise ConfigError("Kein API-Key angegeben.")
    if "\n" in key or "\r" in key:
        raise ConfigError("Der API-Key darf keine Zeilenumbrüche enthalten.")

    path = env_path()
    lines = _env_lines(path)
    replaced = False
    for i, line in enumerate(lines):
        name, sep, _ = line.partition("=")
        if sep and name.strip() == "DEEPL_API_KEY":
            lines[i] = f"DEEPL_API_KEY={key}"
            replaced = True
            break
    if not replaced:
        lines.append(f"DEEPL_API_KEY={key}")

    _atomic_write(path, "\n".join(lines).rstrip("\n") + "\n")
    # Damit der Key sofort greift, ohne die UI neu zu starten.
    os.environ["DEEPL_API_KEY"] = key


# --- Hilfen fuer die Einstellungen-Seite -------------------------------------


def known_languages(config):
    """(codes, quelle). DeepL cached supported_languages.json nach dem ersten API-Aufruf
    in jedes Output-Verzeichnis — von dort lesen wir, statt selbst die API zu fragen."""
    candidates = [os.path.join(os.getcwd(), "supported_languages.json")]
    targets = config.get("targets") if isinstance(config, dict) else None
    if isinstance(targets, dict):
        for tgt in targets.values():
            if isinstance(tgt, dict) and tgt.get("output_dir"):
                candidates.append(os.path.join(tgt["output_dir"], "supported_languages.json"))

    for path in candidates:
        if not os.path.exists(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data:
            return sorted(data), "DeepL-Sprachliste (Cache)"

    return list(FALLBACK_LANGUAGES), "Standardliste (noch kein DeepL-Cache)"


def test_placeholder(pattern, text):
    """Testet das Platzhalter-Regex mit Pythons re — NICHT im Browser, denn die
    JS-Regex-Syntax weicht ab und wuerde ein falsches Bild geben."""
    try:
        compiled = re.compile(pattern or "")
    except re.error as e:
        return {"ok": False, "error": f"Ungültiger regulärer Ausdruck: {e}", "matches": []}
    matches = list(dict.fromkeys(m.group(0) for m in compiled.finditer(text or "")))
    return {"ok": True, "error": None, "matches": matches}


def glossary_info(config):
    """(pfad, eintraege_gesamt, fehler) fuer die Anzeige — laedt die Datei nur lesend."""
    path = config.get("glossary") if isinstance(config, dict) else None
    if not path:
        return None, 0, None
    from ..core import load_glossary_file

    try:
        glossary = load_glossary_file(path)
    except ConfigError as e:
        return path, 0, str(e)
    return path, len(glossary.get("doNotTranslate", [])) + len(glossary.get("terms", {})), None
