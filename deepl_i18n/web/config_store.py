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

# QUELL-Sprachen sind NICHT dieselbe Liste wie die Zielsprachen: DeepL akzeptiert als
# source_lang keine Regionsvarianten (EN-US, PT-BR, ZH-HANS sind nur Ziele). Wer die
# Zielliste im Quellfeld anbietet, produziert Configs, die DeepL mit
# "Value for 'source_lang' not supported" ablehnt.
FALLBACK_SOURCE_LANGUAGES = [
    "AR",
    "BG",
    "CS",
    "DA",
    "DE",
    "EL",
    "EN",
    "ES",
    "ET",
    "FI",
    "FR",
    "HE",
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
    "PT",
    "RO",
    "RU",
    "SK",
    "SL",
    "SV",
    "TH",
    "TR",
    "UK",
    "VI",
    "ZH",
]

SOURCE_CACHE_FILE = "supported_source_languages.json"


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
        return {}, f"config.json contains invalid JSON: {e}"
    except OSError as e:
        return {}, f"config.json is not readable: {e}"
    if not isinstance(data, dict):
        return {}, "config.json must be a JSON object."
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
        raise ConfigError("'targets' must be an object (name → {input_path, output_dir}).")
    for name in targets:
        if not name.strip():
            raise ConfigError("A target needs a name.")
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
            warnings.append(f"{name}: master file does not exist: {input_path}")
        if output_dir and not os.path.isdir(output_dir):
            warnings.append(f"{name}: output directory does not exist: {output_dir}")
        for label, value in (("input_path", input_path), ("output_dir", output_dir)):
            if value and os.path.isabs(value):
                warnings.append(
                    f"{name}: {label} is an absolute path — unreachable inside the Docker container. "
                    "Relative paths within the project are more portable."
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
        raise ConfigError("Invalid request: expected a JSON object.")

    existing, error = load_raw(path)
    if error:
        # Kaputtes JSON: nicht blind ueberschreiben — sonst ist die Datei weg, bevor
        # der Nutzer sie retten konnte. Er muss sie erst von Hand reparieren.
        raise ConfigError(f"{error} Please repair the file first — the UI will not overwrite it.")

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
            raise ConfigError(f"Backup ({path}.bak) failed — nothing was written: {e}")

    _atomic_write(path, json.dumps(merged, ensure_ascii=False, indent=2) + "\n")
    return source_lang_warnings(merged.get("source_lang")) + target_path_warnings(merged.get("targets", {}))


def source_lang_warnings(source_lang):
    """Warnt vor einer Quellsprache, die DeepL nur als ZIEL kennt (EN-US, PT-BR, ...).
    Bewusst nur eine Warnung, kein Fehler: die Liste kann veralten, und ein hart
    blockierendes Feld waere schlimmer als ein Hinweis."""
    if not isinstance(source_lang, str) or not source_lang.strip():
        return []
    code = source_lang.strip().upper()
    known, _ = known_source_languages()
    if code in known:
        return []
    base = code.split("-")[0]
    hint = f' Did you mean "{base}"?' if base in known else ""
    return [f"source_lang '{code}' is not one of DeepL's source languages — a run will fail.{hint}"]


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
        source = ".env" if from_env == from_file else "environment variable"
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
        raise ConfigError("No API key given.")
    if "\n" in key or "\r" in key:
        raise ConfigError("The API key must not contain line breaks.")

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
    # BEWUSST NICHT os.environ setzen: core.load_api_key() liest die .env bei jedem Aufruf
    # frisch, der Key greift also sofort. Wuerde man os.environ setzen, wuerde ein spaeter
    # von Hand geaenderter/geloeschter .env-Inhalt von diesem alten Wert ueberschattet —
    # die UI zeigte dann Muell, der nicht mehr auf der Platte steht.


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
            return sorted(data), "DeepL language list (cached)"

    return list(FALLBACK_LANGUAGES), "Default list (no DeepL cache yet)"


def known_source_languages():
    """(codes, quelle) fuer das QUELLSPRACHEN-Feld — bewusst NICHT known_languages().

    DeepLs Zielliste enthaelt EN-US/EN-GB/PT-BR, aber kein blankes EN; als source_lang
    sind genau die Varianten ungueltig. Wir holen die echte Quellliste einmal live und
    cachen sie; ohne Key gilt die eingebaute Liste."""
    path = os.path.join(os.getcwd(), SOURCE_CACHE_FILE)
    try:
        import deepl

        from ..core import load_api_key, load_source_languages

        codes = load_source_languages(deepl.DeepLClient(load_api_key()), path)
        if codes:
            return sorted(codes), "DeepL source languages (cached)"
    except Exception:
        pass  # kein Key / offline / API-Fehler -> eingebaute Liste, die Seite bleibt nutzbar

    return list(FALLBACK_SOURCE_LANGUAGES), "Built-in list (no DeepL cache yet)"


def known_languages_named(config):
    """[(code, name)] fuer die Zielsprachen-Vorschlaege — der Name kommt aus dem
    DeepL-Cache ({code: {name, ...}}). Ohne Cache: name = code."""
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
            return sorted((c, (v.get("name") if isinstance(v, dict) else c) or c) for c, v in data.items())
    return [(c, c) for c in FALLBACK_LANGUAGES]


def known_source_languages_named():
    """[(code, name)] fuer die Quellsprachen-Vorschlaege. Mit Key kommen die Namen live
    von DeepL (und werden gecacht); ohne Key nur die Codes aus der eingebauten Liste."""
    path = os.path.join(os.getcwd(), SOURCE_CACHE_FILE)
    try:
        import deepl

        from ..core import load_api_key, load_source_languages

        data = load_source_languages(deepl.DeepLClient(load_api_key()), path)
        if isinstance(data, dict) and data:
            return sorted(data.items())
    except Exception:
        pass
    return [(c, c) for c in FALLBACK_SOURCE_LANGUAGES]


def test_placeholder(pattern, text):
    """Testet das Platzhalter-Regex mit Pythons re — NICHT im Browser, denn die
    JS-Regex-Syntax weicht ab und wuerde ein falsches Bild geben."""
    try:
        compiled = re.compile(pattern or "")
    except re.error as e:
        return {"ok": False, "error": f"Invalid regular expression: {e}", "matches": []}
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
