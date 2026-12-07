"""Kern-Logik: Config/Settings, DeepL-Uebersetzung, Platzhalter-Integritaet.

Nutzer-Dateien (config.json, .env) werden relativ zum aktuellen Arbeitsverzeichnis
aufgeloest, damit das installierte CLI in beliebigen Projekten funktioniert. Ein
expliziter config-Pfad kann via --config uebergeben werden.
"""

import csv
import html
import json
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass, field

import deepl

from . import console, formats
from .errors import ApiError, ConfigError

MAX_RETRIES = 3
RETRY_WAIT_SECONDS = 5
CACHE_MAX_AGE_DAYS = 30

# Fehler, nach denen jeder weitere Request identisch scheitert. Die deepl-SDK hat bei
# Verbindungsproblemen intern bereits 5x mit exponentiellem Backoff wiederholt — wer
# hier noch ankommt, ist nicht "kurz gestolpert", sondern hart raus.
FATAL_API_ERRORS = (
    deepl.QuotaExceededException,
    deepl.AuthorizationException,
    deepl.ConnectionException,
)

# --- Defaults ----------------------------------------------------------------
# Diese Werte greifen nur, wenn die config.json den jeweiligen Schluessel NICHT
# setzt. Projekt-spezifische Werte (Sprachen, Kontext, Platzhalter-Format) gehoeren
# in die config.json, nicht hierher — so bleibt das Tool generisch.
DEFAULT_SOURCE_LANG = "EN"
DEFAULT_OUTPUT_LANGUAGES = ["DE", "FR", "ES", "IT"]
DEFAULT_FILENAME_OVERRIDES = {}
DEFAULT_FORMALITY = None  # None/"default" -> Formality nicht an DeepL senden
DEFAULT_CONTEXT = ""
# i18next/Angular/Vue-Stil: {{ variable }}. Ueber config.json ueberschreibbar,
# z.B. r"%\d*\$?[sd@]" (printf) oder r"\{\d+\}" (MessageFormat).
DEFAULT_PLACEHOLDER_PATTERN = r"{{\s*\w+\s*}}"

VALID_FORMALITY = {"less", "more", "prefer_less", "prefer_more"}
VALID_MODEL_TYPES = {"quality_optimized", "latency_optimized", "prefer_quality_optimized"}

# Standard-Platzhalter-Regex als kompiliertes Muster (Fallback fuer Aufrufer, die
# keins uebergeben — v.a. die Integritaets-Helfer, die auch extern genutzt werden).
PLACEHOLDER_PATTERN = re.compile(DEFAULT_PLACEHOLDER_PATTERN)


def _cwd_path(name):
    return os.path.join(os.getcwd(), name)


@dataclass
class Settings:
    """Projekt-Einstellungen, aus der config.json aufgebaut."""

    source_lang: str
    output_languages: list
    filename_overrides: dict
    formality: str | dict | None  # global (str) oder pro Sprache ({Code: Level})
    context: str
    placeholder_pattern: re.Pattern = field(default=PLACEHOLDER_PATTERN)
    glossary: dict | None = None  # geparste Glossar-Datei (doNotTranslate + terms) oder None
    file_format: str | None = None  # Format-Override (sonst Auto-Erkennung per Endung)
    model_type: str | None = None  # DeepL-Modell: quality_optimized|latency_optimized|prefer_quality_optimized


def load_config(config_path=None):
    path = config_path or _cwd_path("config.json")
    if not os.path.exists(path):
        raise ConfigError(
            f"Config file not found: {path}\n"
            "Copy config.example.json to config.json and adjust it, "
            "or pass the path with --config."
        )
    with open(path, encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError as e:
            raise ConfigError(f"Config file contains invalid JSON ({path}): {e}")


def build_settings(config):
    """Baut ein validiertes Settings-Objekt aus der geladenen Config."""
    source_lang = config.get("source_lang", DEFAULT_SOURCE_LANG)
    if not isinstance(source_lang, str) or not source_lang.strip():
        raise ConfigError("config: 'source_lang' must be a non-empty string (e.g. \"EN\").")

    output_languages = config.get("output_languages", DEFAULT_OUTPUT_LANGUAGES)
    if not isinstance(output_languages, list) or not output_languages:
        raise ConfigError("config: 'output_languages' must be a non-empty list of language codes.")
    if not all(isinstance(code, str) and code.strip() for code in output_languages):
        raise ConfigError("config: 'output_languages' must contain only non-empty language code strings.")

    filename_overrides = config.get("filename_overrides", DEFAULT_FILENAME_OVERRIDES)
    if not isinstance(filename_overrides, dict):
        raise ConfigError("config: 'filename_overrides' must be an object (language code -> filename).")
    filename_overrides = {k.upper(): v for k, v in filename_overrides.items()}

    formality = config.get("formality", DEFAULT_FORMALITY)
    if isinstance(formality, dict):
        # Pro-Sprache: {Sprachcode: Level}. Ungueltige/"default"-Level werden weggelassen.
        normalized = {}
        for code, level in formality.items():
            if level in (None, "", "default"):
                continue
            if level not in VALID_FORMALITY:
                raise ConfigError(
                    f"config: 'formality.{code}' is invalid: {level!r}. "
                    f"Allowed: {', '.join(sorted(VALID_FORMALITY))}, default."
                )
            normalized[code.strip().upper()] = level
        formality = normalized
    elif formality in (None, "", "default"):
        formality = None
    elif formality not in VALID_FORMALITY:
        raise ConfigError(
            f"config: 'formality' is invalid: {formality!r}. Allowed: {', '.join(sorted(VALID_FORMALITY))}, default."
        )

    context = config.get("context", DEFAULT_CONTEXT) or ""
    if not isinstance(context, str):
        raise ConfigError("config: 'context' must be a string.")

    pattern_str = config.get("placeholder_pattern", DEFAULT_PLACEHOLDER_PATTERN)
    if not isinstance(pattern_str, str):
        raise ConfigError("config: 'placeholder_pattern' must be a regex string.")
    try:
        placeholder_pattern = re.compile(pattern_str)
    except re.error as e:
        raise ConfigError(f"config: 'placeholder_pattern' is not a valid regex: {e}")

    glossary_path = config.get("glossary")
    glossary = load_glossary_file(glossary_path) if glossary_path else None

    file_format = config.get("file_format")
    if file_format is not None:
        if not isinstance(file_format, str):
            raise ConfigError('config: \'file_format\' must be a string (e.g. "json", "yaml").')
        # frueh validieren, damit ein Tippfehler sofort auffaellt
        formats.get_format_by_name(file_format)

    model_type = config.get("model_type")
    if model_type in (None, "", "default"):
        model_type = None
    elif model_type not in VALID_MODEL_TYPES:
        raise ConfigError(
            f"config: 'model_type' is invalid: {model_type!r}. "
            f"Allowed: {', '.join(sorted(VALID_MODEL_TYPES))}, default."
        )

    return Settings(
        source_lang=source_lang.strip().upper(),
        output_languages=[code.strip().upper() for code in output_languages],
        filename_overrides=filename_overrides,
        formality=formality,
        context=context,
        placeholder_pattern=placeholder_pattern,
        glossary=glossary,
        file_format=file_format,
        model_type=model_type,
    )


def _base_lang(code):
    """DeepL-Glossare nutzen Basis-Sprachcodes: EN-US -> EN, PT-PT -> PT."""
    return code.split("-")[0].strip().upper()


def load_glossary_file(path):
    """Laedt + validiert die Glossar-Datei. Unterstuetzt JSON und CSV/TSV.

    JSON:
        {
          "doNotTranslate": ["BeerpongMe", "Rerack"],
          "terms": { "Bracket": { "FR": "Bracket", "ES": "Cuadro" } }
        }

    CSV/TSV (spreadsheet-freundlich): Kopfzeile `term,FR,ES,...`; je Zeile ein Begriff
    mit fester Uebersetzung pro Sprachspalte. Eine Zeile mit leeren Sprachzellen wird
    zu doNotTranslate (Begriff bleibt ueberall unveraendert).

    doNotTranslate: Begriffe, die in JEDER Zielsprache unveraendert bleiben.
    terms: pro Begriff eine Zuordnung Sprachcode -> feste Uebersetzung.
    """
    resolved = path if os.path.isabs(path) else _cwd_path(path)
    if not os.path.exists(resolved):
        raise ConfigError(f"Glossary file not found: {resolved}")
    ext = os.path.splitext(resolved)[1].lower()
    if ext in (".csv", ".tsv"):
        return _load_glossary_table(resolved, delimiter="\t" if ext == ".tsv" else ",")
    return _load_glossary_json(resolved)


def _load_glossary_json(resolved):
    with open(resolved, encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as e:
            raise ConfigError(f"Glossary file contains invalid JSON ({resolved}): {e}")

    dnt = data.get("doNotTranslate", [])
    if not isinstance(dnt, list) or not all(isinstance(t, str) for t in dnt):
        raise ConfigError("glossary: 'doNotTranslate' must be a list of strings.")

    terms = data.get("terms", {})
    if not isinstance(terms, dict):
        raise ConfigError("glossary: 'terms' must be an object.")
    normalized_terms = {}
    for term, mapping in terms.items():
        if not isinstance(mapping, dict) or not all(isinstance(v, str) for v in mapping.values()):
            raise ConfigError(f"glossary: 'terms.{term}' must be an object mapping language code -> string.")
        # Sprachcodes gross normalisieren, damit sie zu output_languages passen
        normalized_terms[term] = {k.strip().upper(): v for k, v in mapping.items()}

    return {"doNotTranslate": [t for t in dnt if t.strip()], "terms": normalized_terms}


def _load_glossary_table(resolved, delimiter):
    with open(resolved, encoding="utf-8", newline="") as f:
        rows = [r for r in csv.reader(f, delimiter=delimiter) if r and any(c.strip() for c in r)]
    if not rows:
        return {"doNotTranslate": [], "terms": {}}

    header = rows[0]
    if not header or header[0].strip().lower() not in ("term", "key", "source"):
        raise ConfigError(
            "glossary CSV/TSV: the first header column must be named 'term' (or 'key'/'source'), "
            "followed by language code columns."
        )
    langs = [c.strip().upper() for c in header[1:]]

    dnt = []
    terms = {}
    for row in rows[1:]:
        term = row[0].strip()
        if not term:
            continue
        mapping = {}
        for i, lang in enumerate(langs, start=1):
            if i < len(row) and row[i].strip():
                mapping[lang] = row[i].strip()
        if mapping:
            terms[term] = mapping
        else:
            dnt.append(term)
    return {"doNotTranslate": dnt, "terms": terms}


def build_glossary_entries(glossary, target_lang):
    """Baut fuer eine Zielsprache das dict {Quellbegriff: Zielbegriff}.
    doNotTranslate -> Begriff auf sich selbst; terms -> feste Uebersetzung (exakter
    Code zuerst, sonst Basis-Code)."""
    entries = {}
    for term in glossary.get("doNotTranslate", []):
        entries[term] = term
    base = _base_lang(target_lang)
    for term, mapping in glossary.get("terms", {}).items():
        value = mapping.get(target_lang.upper()) or mapping.get(base)
        if value:
            entries[term] = value  # terms ueberschreiben doNotTranslate bei Konflikt
    return entries


def get_target(config, name):
    """Liefert das validierte Target-Objekt (input_path/output_dir)."""
    targets = config.get("targets")
    if not isinstance(targets, dict) or not targets:
        raise ConfigError("config: 'targets' is missing or empty.")
    if name not in targets:
        raise ConfigError(f"config: target '{name}' not found. Available: {', '.join(targets)}")
    target = targets[name]
    if not isinstance(target, dict) or "input_path" not in target or "output_dir" not in target:
        raise ConfigError(f"config: target '{name}' needs the fields 'input_path' and 'output_dir'.")
    return target


def target_names(config):
    targets = config.get("targets")
    return list(targets) if isinstance(targets, dict) else []


def load_api_key():
    """DeepL API-Key aus der DEEPL_API_KEY env-var oder einer .env im aktuellen
    Arbeitsverzeichnis (Zeile `DEEPL_API_KEY=...`)."""
    key = os.environ.get("DEEPL_API_KEY")
    if key and key.strip():
        return key.strip()

    env_path = _cwd_path(".env")
    if os.path.exists(env_path):
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                name, _, value = line.partition("=")
                if name.strip() == "DEEPL_API_KEY":
                    value = value.strip().strip('"').strip("'")
                    if value:
                        return value

    raise ConfigError(
        "No DeepL API key found. Set the DEEPL_API_KEY environment variable, "
        "or create a .env file containing DEEPL_API_KEY=... in the working directory."
    )


def wrap_placeholders_with_tags(text, pattern=PLACEHOLDER_PATTERN):
    # XML-escape vor dem Wrappen: rohe `&`, `<`, `>` im Quelltext (z.B. „Ligen & Turniere")
    # zerschießen sonst DeepLs tag_handling=xml-Parser. Die `<x>...</x>`-Tags fügen wir
    # NACH dem Escapen ein, damit sie nicht mit-escaped werden.
    escaped = html.escape(text, quote=False)
    return pattern.sub(lambda m: f"<x>{m.group(0)}</x>", escaped)


def unmask_translated_placeholders(text):
    # Erst die `<x>...</x>`-Tags abziehen (DeepL liefert sie 1:1 zurück), dann die XML-
    # Entities (`&amp;`, `&lt;`, `&gt;` …) wieder dekodieren.
    unwrapped = re.sub(r"<x>(.*?)</x>", r"\1", text)
    return html.unescape(unwrapped)


# --- Platzhalter-Integritaet -------------------------------------------------
# Erkennt zwei Fehlerklassen in Uebersetzungen:
#   1. Token veraendert/verloren  ({{value1}} fehlt oder heisst anders)
#   2. Platzhalter klebt an einem Wort-Zeichen  (z.B. "costs yo{{value1}}s",
#      "d{{value1}}ových", "Kód{{code}}") — der Token selbst ist intakt, aber das
#      Modell hat angrenzende Buchstaben gefressen/dupliziert. Die reine
#      Token-Pruefung uebersieht das, weil das Multiset gleich bleibt.


def placeholder_multiset(text, pattern=PLACEHOLDER_PATTERN):
    """Sortiertes Multiset der Platzhalter (Leerzeichen normalisiert)."""
    return sorted(m.group(0).replace(" ", "") for m in pattern.finditer(text))


def count_glued_placeholders(text, pattern=PLACEHOLDER_PATTERN):
    """Zaehlt Platzhalter, die direkt an einem Buchstaben/einer Ziffer kleben."""
    n = 0
    for m in pattern.finditer(text):
        before = text[m.start() - 1] if m.start() > 0 else ""
        after = text[m.end()] if m.end() < len(text) else ""
        if (before and (before.isalpha() or before.isdigit())) or (after and (after.isalpha() or after.isdigit())):
            n += 1
    return n


def check_placeholder_integrity(source_text, translated_text, pattern=PLACEHOLDER_PATTERN):
    """Gibt eine Fehlermeldung zurueck, wenn die Uebersetzung die Platzhalter
    beschaedigt hat, sonst None. Deckt Token-Aenderung UND neu entstandenes
    Ankleben an Wort-Zeichen ab (Korruption wie 'costs yo{{value1}}s')."""
    src = placeholder_multiset(source_text, pattern)
    tgt = placeholder_multiset(translated_text, pattern)
    if src != tgt:
        return f"Placeholder changed (source {src} -> target {tgt})"
    if count_glued_placeholders(translated_text, pattern) > count_glued_placeholders(source_text, pattern):
        return f"Placeholder glued to a word character (possible corruption): {translated_text!r}"
    return None


def remove_obsolete_keys(master, target):
    if not isinstance(master, dict) or not isinstance(target, dict):
        return target
    return {k: remove_obsolete_keys(master[k], target[k]) for k in target if k in master}


def api_error_message(e):
    """Uebersetzt eine deepl-Exception in einen Satz, den ein Mensch lesen kann."""
    if isinstance(e, deepl.QuotaExceededException):
        return "DeepL quota exhausted — no characters left. Check it with 'deepl-i18n usage'."
    if isinstance(e, deepl.AuthorizationException):
        return "DeepL rejected the API key — it is invalid or has been revoked."
    if isinstance(e, deepl.ConnectionException):
        # Der Originaltext ist die komplette urllib3/requests-Kette — mehrere Zeilen
        # Rauschen, in denen die eine nuetzliche Information (Host/Proxy) untergeht.
        return f"No connection to DeepL — the network seems to be down. ({_short(e)})"
    if isinstance(e, deepl.TooManyRequestsException):
        return "DeepL rate limit still active after several retries — please try again later."
    return f"DeepL request failed: {_short(e)}"


def _short(e, limit=120):
    text = " ".join(str(e).split())
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def api_call(fn, *args, **kwargs):
    """Fuehrt einen DeepL-Aufruf aus und macht aus jedem API-Fehler einen ApiError mit
    lesbarer Meldung. Ohne das schlaegt eine deepl-Exception als roher Traceback durch —
    im CLI als Stacktrace, in der Web-UI als nackte 500-Seite."""
    try:
        return fn(*args, **kwargs)
    except deepl.DeepLException as e:
        raise ApiError(api_error_message(e)) from e


def load_supported_languages(translator, supported_lang_path):
    if os.path.exists(supported_lang_path):
        age_days = (time.time() - os.path.getmtime(supported_lang_path)) / 86400
        if age_days < CACHE_MAX_AGE_DAYS:
            with open(supported_lang_path, encoding="utf-8") as f:
                return json.load(f)
        else:
            print(f"  Language cache is {int(age_days)} days old — refreshing...")

    langs = api_call(translator.get_target_languages)
    result = {lang.code: {"name": lang.name, "supports_formality": lang.supports_formality} for lang in langs}
    with open(supported_lang_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    return result


def load_source_languages(translator, path):
    """Die QUELL-Sprachen von DeepL als {code: name} — eine ANDERE Liste als die Zielsprachen.

    Ziele kennen Regionsvarianten (EN-US, EN-GB, PT-BR), Quellen nicht: als source_lang
    akzeptiert DeepL nur "EN"/"PT". Wer die Zielliste fuer das Quellfeld anbietet, fuehrt
    direkt in "Value for 'source_lang' not supported". Der Name (z.B. "German") kommt aus
    der API und wird fuer die Anzeige "DE — German" genutzt. Gecacht wie die Zielliste."""
    if os.path.exists(path):
        age_days = (time.time() - os.path.getmtime(path)) / 86400
        if age_days < CACHE_MAX_AGE_DAYS:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data:  # aktuelles Format {code: name}
                return data
            # alter Cache (nur Codes) -> ignorieren und neu holen (mit Namen)

    result = {lang.code.upper(): lang.name for lang in api_call(translator.get_source_languages)}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    return result


def count_string_keys(data):
    """Zaehlt alle String-Keys in einem verschachtelten dict."""
    count = 0
    for value in data.values():
        if isinstance(value, dict):
            count += count_string_keys(value)
        elif isinstance(value, str):
            count += 1
    return count


def collect_missing_keys(master, target, prefix="", override=False):
    """Sammelt alle Keys die uebersetzt werden muessen und zaehlt Zeichen.
    override=True: ALLE String-Keys gelten als zu uebersetzen (Neu-Uebersetzung)."""
    if not isinstance(target, dict):
        target = {}

    missing = []
    for key, master_value in master.items():
        full_key = f"{prefix}.{key}" if prefix else key
        if isinstance(master_value, dict):
            target_value = target.get(key) if isinstance(target.get(key), dict) else {}
            missing.extend(collect_missing_keys(master_value, target_value, full_key, override))
        elif isinstance(master_value, str):
            target_value = target.get(key)
            if override or not (isinstance(target_value, str) and target_value.strip()):
                missing.append((full_key, master_value))
    return missing


def collect_translated_pairs(master, target, prefix=""):
    """Sammelt (full_key, master_str, target_str) fuer alle String-Keys, die in
    BEIDEN vorhanden und im Ziel nicht leer sind — Basis fuer die Integritaetspruefung."""
    if not isinstance(target, dict):
        return []
    pairs = []
    for key, master_value in master.items():
        full_key = f"{prefix}.{key}" if prefix else key
        if isinstance(master_value, dict):
            target_value = target.get(key) if isinstance(target.get(key), dict) else {}
            pairs.extend(collect_translated_pairs(master_value, target_value, full_key))
        elif isinstance(master_value, str):
            target_value = target.get(key)
            if isinstance(target_value, str) and target_value.strip():
                pairs.append((full_key, master_value, target_value))
    return pairs


# DeepL akzeptiert bis zu 50 Texte pro translate_text-Request. Statt einen Call
# pro Key zu machen, buendeln wir die fehlenden Keys — deutlich weniger Overhead.
DEEPL_BATCH_SIZE = 50


def _formality_for(settings, lang):
    """Formality-Level fuer diese Zielsprache (oder None). Unterstuetzt global (str)
    und pro Sprache ({Code: Level}, exakter Code zuerst, sonst Basis-Code)."""
    f = settings.formality
    if isinstance(f, dict):
        return f.get(lang) or f.get(_base_lang(lang))
    return f


def _build_translate_args(lang, supports_formality, settings, glossary=None):
    args = {
        "source_lang": settings.source_lang,
        "target_lang": lang,
        "tag_handling": "xml",
        "ignore_tags": ["x"],
    }
    if settings.context:
        args["context"] = settings.context
    formality = _formality_for(settings, lang)
    if supports_formality and formality:
        args["formality"] = formality
    if settings.model_type:
        args["model_type"] = settings.model_type
    if glossary is not None:
        args["glossary"] = glossary
    return args


# Cache der von DeepL unterstuetzten Glossar-Sprachpaare (Basis-Codes)
_GLOSSARY_LANGS = None


def glossary_supported(translator, source_lang, target_lang):
    """Prueft, ob DeepL fuer dieses Sprachpaar (Basis-Codes) Glossare unterstuetzt.
    Wirft deepl.DeepLException weiter, wenn die Liste nicht abrufbar ist.

    Gecacht wird NUR das Ergebnis eines erfolgreichen Abrufs: wuerde ein Timeout als
    leere Menge im Cache landen, waere das Glossar fuer den Rest des Prozesses stumm
    abgeschaltet — im langlebigen Web-Server bis zum Neustart. doNotTranslate-Begriffe
    wuerden dann uebersetzt, ohne dass irgendwo ein Fehler auftaucht."""
    global _GLOSSARY_LANGS
    if _GLOSSARY_LANGS is None:
        pairs = translator.get_glossary_languages()
        _GLOSSARY_LANGS = {(p.source_lang.upper(), p.target_lang.upper()) for p in pairs}
    return (_base_lang(source_lang), _base_lang(target_lang)) in _GLOSSARY_LANGS


def create_glossary_for_lang(translator, lang, settings):
    """Erstellt ein ephemeres DeepL-Glossar fuer diese Zielsprache.
    Gibt (glossary_obj_oder_None, hinweis_oder_None) zurueck; der Aufrufer loescht es."""
    if not settings.glossary:
        return None, None
    entries = build_glossary_entries(settings.glossary, lang)
    if not entries:
        return None, None
    try:
        if not glossary_supported(translator, settings.source_lang, lang):
            return None, (
                f"  Note: DeepL does not support a glossary for "
                f"{_base_lang(settings.source_lang)}->{_base_lang(lang)} — skipped."
            )
        glossary_obj = translator.create_glossary(
            f"deepl-i18n {_base_lang(settings.source_lang)}-{_base_lang(lang)}",
            source_lang=_base_lang(settings.source_lang),
            target_lang=_base_lang(lang),
            entries=entries,
        )
    except FATAL_API_ERRORS as e:
        # Kontingent leer / Key ungueltig / offline: nicht als "Glossar halt ohne" durchwinken —
        # der Lauf wuerde erfolgreich aussehen, obwohl er gleich an jedem Key scheitert.
        raise ApiError(api_error_message(e)) from e
    except Exception as e:
        # Alles andere: ohne Glossar weiter, aber sichtbar. Der Lauf liefert dann
        # uebersetzte doNotTranslate-Begriffe — das muss der Nutzer erfahren.
        return None, f"  Warning: could not create glossary ({e}) — protected terms MAY BE TRANSLATED."
    return glossary_obj, f"  Glossary active: {len(entries)} entries"


def _batch_request(translator, wrapped_texts, base_args):
    """Uebersetzt eine Liste (bis 50) Texte in EINEM Request. Gibt
    (Liste maskierter Ergebnis-Strings, abgerechnete Zeichen) zurueck, oder
    (None, 0) bei Totalausfall — dann versucht der Aufrufer die Texte einzeln.

    Wirft ApiError, wenn ein Einzel-Fallback zwecklos waere (Kontingent, Key, Verbindung,
    dauerhaftes Rate-Limit). Der Aufrufer bricht dann ab, statt 50 weitere Requests in
    denselben Fehler zu schicken."""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            results = translator.translate_text(wrapped_texts, **base_args)
        except deepl.TooManyRequestsException as e:
            if attempt == MAX_RETRIES:
                raise ApiError(api_error_message(e)) from e
            # Exponentiell (5s/10s), nicht linear — ein Rate-Limit wird nicht dadurch
            # besser, dass man gleichmaessig weiterklopft.
            wait = RETRY_WAIT_SECONDS * 2 ** (attempt - 1)
            print(f"\n  Rate limit — waiting {wait}s (attempt {attempt}/{MAX_RETRIES})...")
            time.sleep(wait)
            continue
        except FATAL_API_ERRORS as e:
            raise ApiError(api_error_message(e)) from e
        except Exception as e:
            print(f"\n  Batch translation failed: {e}")
            return None, 0
        # Bei Listen-Input liefert deepl eine Liste zurueck.
        billed = sum(getattr(r, "billed_characters", 0) or 0 for r in results)
        return [r.text for r in results], billed
    return None, 0


def _translate_one(translator, source_text, base_args, settings):
    """Uebersetzt einen einzelnen Text (Fallback fuer im Batch beschaedigte Keys).
    Gibt (text, warnung_oder_None, abgerechnete_zeichen) zurueck.

    text ist None, wenn die Uebersetzung FEHLGESCHLAGEN ist (API-Fehler). Wichtig:
    nicht "" — ein leerer String waere eine gueltige Uebersetzung und wuerde die
    vorhandene Uebersetzung in der Zieldatei ueberschreiben.

    Wirft ApiError bei Fehlern, die auch jeden weiteren Key treffen wuerden."""
    wrapped = wrap_placeholders_with_tags(source_text, settings.placeholder_pattern)
    warn = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            result = translator.translate_text(wrapped, **base_args)
            candidate = unmask_translated_placeholders(result.text)
            billed = getattr(result, "billed_characters", 0) or 0
        except deepl.TooManyRequestsException as e:
            if attempt == MAX_RETRIES:
                raise ApiError(api_error_message(e)) from e
            time.sleep(RETRY_WAIT_SECONDS * 2 ** (attempt - 1))
            continue
        except FATAL_API_ERRORS as e:
            raise ApiError(api_error_message(e)) from e
        except Exception as e:
            return None, f"Error: {e}", 0
        warn = check_placeholder_integrity(source_text, candidate, settings.placeholder_pattern)
        if warn is None:
            return candidate, None, billed
        if attempt < MAX_RETRIES:
            continue
        return candidate, warn, billed  # letzten Versuch mit Warnung behalten
    return None, warn, 0


def translate_missing_batched(
    translator,
    lang,
    missing,
    supports_formality,
    settings,
    warnings=None,
    glossary=None,
    stats=None,
    on_advance=None,
    failures=None,
    cancel_check=None,
):
    """Uebersetzt alle fehlenden Keys in Batches (bis 50 pro Request).

    Gleiche Quelltexte werden nur EINMAL uebersetzt (Translation-Memory pro Lauf) und
    dann auf alle Keys verteilt — spart Kontingent bei wiederholten Strings. Keys, deren
    Platzhalter im Batch beschaedigt wurden, werden einzeln nachuebersetzt.

    missing: Liste von (full_key, source_text).
    stats: optionales dict; 'billed' wird um die abgerechneten Zeichen erhoeht.
    on_advance: optionaler Callback, wird pro eindeutigem Text einmal aufgerufen (Fortschritt).
    failures: optionale Liste; gescheiterte Keys werden als "lang / key: Grund" angehaengt.

    Rueckgabe: dict full_key -> uebersetzter Text — NUR fuer erfolgreich uebersetzte Keys.
    Gescheiterte Keys fehlen im dict. apply_translations() faellt fuer sie auf den
    vorhandenen Wert der Zieldatei zurueck, statt ihn mit "" zu ueberschreiben.

    Wirft ApiError, wenn die API hart ausfaellt (Kontingent, Key, Verbindung). Die bis
    dahin uebersetzten Keys haengen als .partial am Fehler — sie sind bezahlt, der
    Aufrufer schreibt sie noch, bevor er abbricht.
    """
    base_args = _build_translate_args(lang, supports_formality, settings, glossary)

    # Eindeutige Quelltexte (Reihenfolge erhalten) — nur diese kosten Kontingent
    unique_texts = list(dict.fromkeys(text for _, text in missing))

    text_translation = {}
    text_warning = {}
    aborted = None

    try:
        for i in range(0, len(unique_texts), DEEPL_BATCH_SIZE):
            # Kooperativer Abbruch am Batch-Rand (ein laufender Request wird nicht
            # unterbrochen). Reuse der Abbruch-Maschinerie: partial wird gespeichert.
            if cancel_check and cancel_check():
                raise ApiError("You cancelled the run — everything translated so far was saved.")
            chunk = unique_texts[i : i + DEEPL_BATCH_SIZE]
            wrapped = [wrap_placeholders_with_tags(t, settings.placeholder_pattern) for t in chunk]
            raw, billed = _batch_request(translator, wrapped, base_args)
            if stats is not None:
                stats["billed"] = stats.get("billed", 0) + billed

            for source_text, masked in zip(chunk, raw or [None] * len(chunk), strict=False):
                if masked is None:
                    # ganzer Batch fehlgeschlagen -> Text einzeln versuchen
                    text, warn, one_billed = _translate_one(translator, source_text, base_args, settings)
                    if stats is not None:
                        stats["billed"] = stats.get("billed", 0) + one_billed
                else:
                    candidate = unmask_translated_placeholders(masked)
                    warn = check_placeholder_integrity(source_text, candidate, settings.placeholder_pattern)
                    if warn is None:
                        text = candidate
                    else:
                        # im Batch beschaedigt -> Text einzeln nachuebersetzen
                        text, warn, one_billed = _translate_one(translator, source_text, base_args, settings)
                        if stats is not None:
                            stats["billed"] = stats.get("billed", 0) + one_billed

                text_translation[source_text] = text  # None = fehlgeschlagen
                text_warning[source_text] = warn

                if on_advance:
                    on_advance()
    except ApiError as e:
        # Nicht sofort durchreichen: erst unten die schon uebersetzten Keys einsammeln,
        # damit die bezahlten Zeichen nicht verloren gehen.
        aborted = e

    # Uebersetzungen auf ALLE Keys verteilen; Warnungen/Fehler pro betroffenem Key
    translations = {}
    for full_key, source_text in missing:
        text = text_translation.get(source_text)
        warn = text_warning.get(source_text)
        if text is None:
            # Fehlgeschlagen: Key NICHT ins dict -> die Zieldatei behaelt ihren Wert.
            if failures is not None:
                reason = warn or ("not reached — run aborted" if aborted else "translation failed")
                failures.append(f"{lang} / {full_key}: {reason}")
            continue
        translations[full_key] = text
        if warn and warnings is not None:
            warnings.append(f"{lang} / {full_key}: {warn}")

    if aborted is not None:
        aborted.partial = translations
        raise aborted

    return translations


def apply_translations(master, target, translations, prefix="", override=False):
    """Baut die Zielstruktur ohne API-Aufrufe: vorhandene Uebersetzungen bleiben,
    fehlende/leere String-Keys werden aus `translations` (full_key -> text) gefuellt.
    override=True: auch vorhandene Uebersetzungen werden ueberschrieben."""
    if not isinstance(target, dict):
        target = {}

    merged = {}
    for key, master_value in master.items():
        full_key = f"{prefix}.{key}" if prefix else key
        if isinstance(master_value, dict):
            target_value = target.get(key) if isinstance(target.get(key), dict) else {}
            merged[key] = apply_translations(master_value, target_value, translations, full_key, override)
        elif isinstance(master_value, str):
            target_value = target.get(key)
            if not override and isinstance(target_value, str) and target_value.strip():
                merged[key] = target_value
            else:
                fallback = target_value if isinstance(target_value, str) else ""
                merged[key] = translations.get(full_key, fallback)
        else:
            merged[key] = master_value
    return merged


def print_usage(translator=None):
    if translator is None:
        translator = deepl.DeepLClient(load_api_key())
    try:
        api_usage = translator.get_usage()
    except deepl.DeepLException as e:
        raise ApiError(api_error_message(e)) from e

    print("\n=== DeepL API usage (live) ===\n")

    if api_usage.character.valid:
        used = api_usage.character.count
        limit = api_usage.character.limit
        remaining = limit - used
        percent = (used / limit) * 100 if limit > 0 else 0

        print(f"Used:        {used:,} characters")
        print(f"Limit:       {limit:,} characters")
        print(f"Remaining:   {remaining:,} characters")
        print(f"Utilization: {percent:.1f}%")

        bar_len = 30
        filled = int(bar_len * used / limit) if limit > 0 else 0
        bar = "#" * filled + "-" * (bar_len - filled)
        print(f"             [{bar}]")
    else:
        print("Could not retrieve character usage.")


def _output_path(output_dir, lang, settings, ext):
    base = settings.filename_overrides.get(lang, lang.lower())
    return os.path.join(output_dir, f"{base}.{ext}")


def _backup_if_requested(path, backup):
    """Legt <path>.bak an, bevor eine bestehende Datei ueberschrieben wird."""
    if backup and os.path.exists(path):
        try:
            shutil.copy2(path, path + ".bak")
        except OSError as e:
            print(f"  Warning: backup failed ({path}.bak): {e}")


def check_translations(input_path, output_dir, settings, lang_filter=None):
    """Prueft Vollstaendigkeit + Platzhalter-Integritaet der bestehenden Dateien,
    OHNE etwas zu uebersetzen oder zu schreiben. Gibt eine Liste von Problem-Strings
    zurueck (leer = alles ok)."""
    issues = []

    if not os.path.exists(input_path):
        return [f"Master file not found: {input_path}"]
    fmt, ext = formats.detect(input_path, settings.file_format)
    try:
        master_data = fmt.load(input_path)
    except ConfigError as e:
        return [f"Master file: {e}"]
    if not os.path.isdir(output_dir):
        return [f"Output directory not found: {output_dir}"]

    languages = settings.output_languages
    if lang_filter:
        if lang_filter not in settings.output_languages:
            return [f"Language '{lang_filter}' is not in the language list."]
        languages = [lang_filter]

    for lang in languages:
        output_path = _output_path(output_dir, lang, settings, ext)
        if not os.path.exists(output_path):
            issues.append(f"{lang}: file missing ({os.path.basename(output_path)})")
            continue
        try:
            existing = fmt.load(output_path)
        except ConfigError as e:
            issues.append(f"{lang}: {e}")
            continue

        missing = collect_missing_keys(master_data, existing)
        if missing:
            issues.append(f"{lang}: {len(missing)} missing/empty keys")

        for full_key, src, tgt in collect_translated_pairs(master_data, existing):
            problem = check_placeholder_integrity(src, tgt, settings.placeholder_pattern)
            if problem:
                issues.append(f"{lang} / {full_key}: {problem}")

    return issues


def estimate(input_path, output_dir, settings, lang_filter=None, override=False):
    """Reine Schaetzung (KEINE API-Aufrufe, kein Schreiben): wie viele Keys/Zeichen
    fehlen je Sprache und passt es ins DeepL-Free-Kontingent. Fuer MCP/Skripte.

    override=True schaetzt eine NEU-Uebersetzung: alle Keys zaehlen, nicht nur die
    fehlenden — sonst zeigt die Vorschau nicht die Kosten des Laufs, den man vorhat."""
    if not os.path.exists(input_path):
        raise ConfigError(f"Master file not found: {input_path}")
    fmt, ext = formats.detect(input_path, settings.file_format)
    master_data = fmt.load(input_path)
    if not os.path.isdir(output_dir):
        raise ConfigError(f"Output directory not found: {output_dir}")

    languages = settings.output_languages
    if lang_filter:
        if lang_filter not in settings.output_languages:
            raise ConfigError(f"Language '{lang_filter}' is not in the language list.")
        languages = [lang_filter]

    per_language = {}
    total_missing = 0
    total_chars = 0
    for lang in languages:
        output_path = _output_path(output_dir, lang, settings, ext)
        existing = {}
        if os.path.exists(output_path):
            try:
                existing = fmt.load(output_path)
            except ConfigError:
                existing = {}
        cleaned = remove_obsolete_keys(master_data, existing)
        missing = collect_missing_keys(master_data, cleaned, override=override)
        chars = sum(len(t) for _, t in missing)
        per_language[lang] = {"missing_keys": len(missing), "chars": chars}
        total_missing += len(missing)
        total_chars += chars

    return {
        "master_keys": count_string_keys(master_data),
        "languages": languages,
        "total_missing_keys": total_missing,
        "total_chars": total_chars,
        "fits_free_tier": total_chars <= 500_000,
        "per_language": per_language,
    }


def count_missing_units(input_path, output_dir, settings, lang_filter=None, override=False):
    """Anzahl der on_advance-Aufrufe, die eine Uebersetzung ausloesen wird = Summe der
    EINDEUTIGEN fehlenden Texte je Sprache (Translation-Memory dedupliziert). Damit kennt
    der Fortschrittsbalken sein Maximum, bevor der Lauf startet. 0 -> nichts zu tun."""
    if not os.path.exists(input_path) or not os.path.isdir(output_dir):
        return 0
    fmt, ext = formats.detect(input_path, settings.file_format)
    master_data = fmt.load(input_path)
    languages = [lang_filter] if lang_filter else settings.output_languages

    total = 0
    for lang in languages:
        output_path = _output_path(output_dir, lang, settings, ext)
        existing = {}
        if os.path.exists(output_path):
            try:
                existing = fmt.load(output_path)
            except ConfigError:
                existing = {}
        cleaned = remove_obsolete_keys(master_data, existing)
        missing = collect_missing_keys(master_data, cleaned, override=override)
        total += len({text for _, text in missing})  # eindeutige Texte
    return total


def get_usage_info(translator=None):
    """DeepL-Kontingent als strukturiertes dict (fuer MCP/Skripte). Kann ApiError werfen."""
    if translator is None:
        translator = deepl.DeepLClient(load_api_key())
    try:
        usage = translator.get_usage()
    except deepl.DeepLException as e:
        raise ApiError(api_error_message(e)) from e
    if not usage.character.valid:
        return {"valid": False}
    used = usage.character.count
    limit = usage.character.limit
    return {
        "valid": True,
        "used": used,
        "limit": limit,
        "remaining": limit - used,
        "percent": round(used / limit * 100, 2) if limit else 0.0,
    }


def _print_dry_run(input_path, output_dir, settings, lang_filter=None, override=False):
    """Dry-Run-Ausgabe OHNE API/Key: fehlende Keys/Zeichen je Sprache + ob es ins
    DeepL-Free-Kontingent passt. So kann man vor dem Besorgen eines Keys schaetzen."""
    print("=== DRY RUN — no API calls, no API key needed, nothing is written ===\n")

    if not os.path.exists(input_path):
        print(f"ERROR: Master file not found: {input_path}")
        return 1
    fmt, ext = formats.detect(input_path, settings.file_format)
    try:
        master_data = fmt.load(input_path)
    except ConfigError as e:
        print(f"ERROR: Master file: {e}")
        return 1
    if not os.path.isdir(output_dir):
        print(f"ERROR: Output directory not found: {output_dir}")
        return 1

    languages = settings.output_languages
    if lang_filter:
        if lang_filter not in settings.output_languages:
            print(
                f"ERROR: Language '{lang_filter}' is not in the language list. "
                f"Available: {', '.join(settings.output_languages)}"
            )
            return 1
        languages = [lang_filter]
        print(f"Language only: {lang_filter}\n")

    total_chars = 0
    total_keys = 0
    total_master_keys = count_string_keys(master_data)
    errors = []

    for lang in languages:
        output_path = _output_path(output_dir, lang, settings, ext)
        existing_data = {}
        if os.path.exists(output_path):
            try:
                existing_data = fmt.load(output_path)
            except ConfigError as e:
                errors.append(f"{output_path}: {e} — ignored.")
        cleaned = remove_obsolete_keys(master_data, existing_data)
        missing = collect_missing_keys(master_data, cleaned, override=override)
        lang_chars = sum(len(text) for _, text in missing)
        lang_keys = len(missing)
        total_chars += lang_chars
        total_keys += lang_keys

        status = (
            "nothing to do" if lang_keys == 0 else f"{lang_keys}/{total_master_keys} keys, {lang_chars:,} characters"
        )
        print(f"  {lang:6s}  {status}")
        if 0 < lang_keys <= 10:
            for full_key, text in missing:
                preview = text[:60] + "..." if len(text) > 60 else text
                print(f'           - {full_key}: "{preview}"')

    print("\n--- Summary ---")
    print(f"Languages:        {len(languages)}")
    print(f"Master keys:      {total_master_keys}")
    print(f"Missing keys:     {total_keys} (across all languages)")
    print(f"Characters total: {total_chars:,}")
    print("Free tier:        500,000 characters/month")
    if total_chars <= 500_000:
        console.msg(f"Result:           Fits the free tier ({500_000 - total_chars:,} characters left)", "success")
    else:
        console.msg(
            f"Result:           Exceeds the free tier by {total_chars - 500_000:,} characters — Pro required", "warn"
        )
    if errors:
        console.msg("\nErrors/warnings:", "warn")
        for err in errors:
            console.msg(f"  - {err}", "warn")
    return 0


def _translate_language(
    translator,
    lang,
    master_data,
    output_dir,
    ext,
    fmt,
    settings,
    supports_formality,
    override,
    backup,
    show_progress,
    prog,
):
    """Uebersetzt EINE Sprache und schreibt die Datei. Gibt (ausgabezeilen, abgerechnete_zeichen,
    fehler, abbruchgrund_oder_None) zurueck. show_progress=True druckt sofort (mit Live-Balken);
    False puffert die Zeilen (fuer den parallelen Modus, damit Ausgaben nicht ineinander laufen).

    Ein Abbruchgrund heisst: die API ist hart ausgefallen, das Teilergebnis dieser Sprache ist
    geschrieben, und der Aufrufer darf keine weitere Sprache mehr starten."""
    out = []

    def emit(line=""):
        if show_progress:
            print(line)
        else:
            out.append(line)

    output_path = _output_path(output_dir, lang, settings, ext)
    existing_data = {}
    if os.path.exists(output_path):
        try:
            existing_data = fmt.load(output_path)
        except ConfigError as e:
            emit(f"  Warning: {output_path}: {e} — ignored.")

    cleaned = remove_obsolete_keys(master_data, existing_data)
    missing = collect_missing_keys(master_data, cleaned, override=override)
    missing_count = len(missing)

    if missing_count == 0:
        emit(f"\n{lang}: nothing to do")
        _backup_if_requested(output_path, backup)
        fmt.dump(cleaned, output_path, lang=lang)
        return out, 0, [], None

    n_unique = len({text for _, text in missing})
    if n_unique < missing_count:
        emit(f"\n{lang}: {missing_count} keys ({n_unique} unique texts) to translate...")
    else:
        emit(f"\n{lang}: {missing_count} keys to translate...")

    stats = {"billed": 0}
    lang_warnings = []
    lang_failures = []
    abort_reason = None
    glossary_obj = None
    translations = {}
    try:
        glossary_obj, note = create_glossary_for_lang(translator, lang, settings)
        if note:
            emit(note)

        with prog.bar(lang, n_unique) as bar:
            translations = translate_missing_batched(
                translator,
                lang,
                missing,
                supports_formality,
                settings,
                warnings=lang_warnings,
                glossary=glossary_obj,
                stats=stats,
                on_advance=bar.advance,
                failures=lang_failures,
            )
    except ApiError as e:
        # Harter API-Ausfall: die schon uebersetzten Keys sind bezahlt und werden unten
        # ganz normal geschrieben. Nur weitermachen darf der Lauf nicht.
        translations = e.partial
        abort_reason = str(e)
    finally:
        if glossary_obj is not None:
            try:
                translator.delete_glossary(glossary_obj)
            except Exception:
                pass

    if abort_reason and not translations:
        # Nichts gewonnen, also nichts anfassen. Wuerde hier geschrieben, entstuende eine
        # brandneue Datei voller leerer Strings — schlimmer als gar keine.
        emit(f"\n  ABORTED: {abort_reason}")
        emit(f"  {output_path} was not written — no key could be translated.")
        return out, stats["billed"], lang_failures, abort_reason

    translated_data = apply_translations(master_data, cleaned, translations, override=override)
    _backup_if_requested(output_path, backup)
    fmt.dump(translated_data, output_path, lang=lang)

    if abort_reason:
        emit(f"\n  ABORTED: {abort_reason}")
        emit(f"  Saved: {output_path} ({len(translations)} of {missing_count} keys — the rest is unchanged)")
    elif lang_failures:
        # Die gescheiterten Keys stehen NICHT in der Datei — der vorhandene Wert bleibt.
        emit(f"  Saved: {output_path} ({len(translations)} of {missing_count} keys)")
        emit(f"  {len(lang_failures)} key(s) FAILED and were left unchanged:")
        for f in lang_failures[:20]:
            emit(f"    - {f}")
        if len(lang_failures) > 20:
            emit(f"    ... and {len(lang_failures) - 20} more")
    else:
        emit(f"  Saved: {output_path}")
    if lang_warnings:
        emit(f"  {len(lang_warnings)} placeholder warning(s):")
        for w in lang_warnings[:20]:
            emit(f"    - {w}")
        if len(lang_warnings) > 20:
            emit(f"    ... and {len(lang_warnings) - 20} more")

    return out, stats["billed"], lang_failures, abort_reason


def run(input_path, output_dir, settings, dry_run=False, lang_filter=None, override=False, backup=False, parallel=1):
    # Dry-Run laeuft komplett ohne API/Key ueber die reine Schaetz-Logik.
    if dry_run:
        return _print_dry_run(input_path, output_dir, settings, lang_filter, override)

    key = load_api_key()
    translator = deepl.DeepLClient(key)
    supported_lang_path = os.path.join(output_dir, "supported_languages.json")

    if not os.path.exists(input_path):
        print(f"ERROR: Master file not found: {input_path}")
        return 1

    fmt, ext = formats.detect(input_path, settings.file_format)
    try:
        master_data = fmt.load(input_path)
    except ConfigError as e:
        print(f"ERROR: Master file: {e}")
        return 1

    if not os.path.isdir(output_dir):
        print(f"ERROR: Output directory not found: {output_dir}")
        return 1

    supported_languages = load_supported_languages(translator, supported_lang_path)

    languages = settings.output_languages
    if lang_filter:
        if lang_filter not in settings.output_languages:
            print(
                f"ERROR: Language '{lang_filter}' is not in the language list. "
                f"Available: {', '.join(settings.output_languages)}"
            )
            return 1
        languages = [lang_filter]
        print(f"Language only: {lang_filter}\n")

    errors = []
    failures = []  # einzelne Keys, die an der API gescheitert sind
    todo = []
    for lang in languages:
        if lang not in supported_languages:
            errors.append(f"Language {lang} is not supported by DeepL.")
        else:
            todo.append(lang)

    if settings.model_type:
        print(f"DeepL model: {settings.model_type}\n")

    total_billed = 0
    workers = min(parallel, len(todo)) if parallel > 1 else 1

    abort_reason = None

    if workers > 1:
        # Glossar-Sprachliste einmal vorwaermen, damit der Cache nicht im Rennen steht
        if settings.glossary:
            try:
                glossary_supported(translator, settings.source_lang, todo[0])
            except Exception:
                pass  # nicht schlimm: jeder Thread fragt dann selbst nach
        console.msg(f"Parallel: {workers} languages at once\n", "muted")
        from concurrent.futures import ThreadPoolExecutor

        # Faellt die API hart aus, brauchen die noch nicht gestarteten Sprachen es gar nicht
        # erst zu versuchen. Bereits laufende bemerken denselben Fehler selbst und speichern
        # ihr Teilergebnis.
        abort_event = threading.Event()
        parallel_mode = "parallel" if console.USE_RICH else "off"
        with console.Progress(parallel_mode) as prog:

            def work(lang):
                if abort_event.is_set():
                    return [f"\n{lang}: skipped — run aborted"], 0, [], None
                try:
                    # eigener Translator pro Thread (eigene HTTP-Session)
                    t = deepl.DeepLClient(key)
                    sf = supported_languages[lang]["supports_formality"]
                    lines, billed, lang_failures, reason = _translate_language(
                        t,
                        lang,
                        master_data,
                        output_dir,
                        ext,
                        fmt,
                        settings,
                        sf,
                        override,
                        backup,
                        show_progress=False,
                        prog=prog,
                    )
                    if reason:
                        abort_event.set()
                    return lines, billed, lang_failures, reason
                except Exception as e:
                    return [f"\n{lang}: ERROR: {e}"], 0, [f"{lang}: {e}"], None

            with ThreadPoolExecutor(max_workers=workers) as ex:
                results = list(ex.map(work, todo))  # Reihenfolge bleibt = todo
        for lines, billed, lang_failures, reason in results:
            for line in lines:
                print(line)
            total_billed += billed
            failures.extend(lang_failures)
            abort_reason = abort_reason or reason
    else:
        with console.Progress("seq") as prog:
            for lang in todo:
                sf = supported_languages[lang]["supports_formality"]
                _, billed, lang_failures, reason = _translate_language(
                    translator,
                    lang,
                    master_data,
                    output_dir,
                    ext,
                    fmt,
                    settings,
                    sf,
                    override,
                    backup,
                    show_progress=True,
                    prog=prog,
                )
                total_billed += billed
                failures.extend(lang_failures)
                if reason:
                    abort_reason = reason
                    break  # jede weitere Sprache wuerde am selben Fehler scheitern

    # Ein Lauf, in dem Keys gescheitert sind, ist KEIN Erfolg — sonst laeuft er in CI
    # gruen durch, obwohl Uebersetzungen fehlen.
    if abort_reason:
        console.msg(f"\nRUN ABORTED: {abort_reason}", "error")
        console.msg("Everything translated up to that point was saved — rerun to continue.", "warn")
    elif failures:
        console.msg(f"\nFinished with {len(failures)} FAILED key(s).", "error")
        console.msg("The affected keys were left unchanged — nothing was overwritten.", "warn")
    else:
        console.msg("\nAll translations finished.", "success")
    if total_billed:
        console.msg(f"Billed for this run: {total_billed:,} characters")
    if errors:
        console.msg("\nErrors/warnings:", "warn")
        for err in errors:
            console.msg(f"  - {err}", "warn")

    # Rein informativ — ein Netzwerkfehler hier darf einen ansonsten erfolgreichen Lauf
    # (Dateien sind laengst geschrieben) nicht in einen Absturz verwandeln.
    try:
        print_usage(translator)
    except ApiError as e:
        console.msg(f"(Could not read the usage: {e})", "muted")

    return 1 if (abort_reason or failures or errors) else 0


def translate_target(
    input_path,
    output_dir,
    settings,
    lang_filter=None,
    override=False,
    backup=False,
    api_key=None,
    on_advance=None,
    cancel_check=None,
):
    """Strukturierte Uebersetzung fuer UI/programmatische Nutzung: schreibt die Dateien und
    gibt ein Ergebnis-dict zurueck (KEIN Print, kein Live-Balken). Reihenfolge wie run(),
    aber sequentiell und ohne Konsolenausgabe.

    on_advance: optionaler Callback, einmal pro eindeutigem Text aufgerufen — fuer den
    Fortschrittsbalken der Web-UI. Die Gesamtzahl liefert count_missing_units().

    Rueckgabe:
        {
          "languages": [
            {"lang", "status": "translated|nothing|unsupported",
             "output_path", "count", "billed", "warnings": [...], "failures": [...],
             "translated": [(full_key, source, translation), ...]}  # nur bei "translated"
          ],
          "total_billed": int,
          "total_failures": int,   # Keys, die an der API gescheitert sind
          "aborted": str | None,   # gesetzt, wenn die API hart ausfiel (Kontingent/Key/Netz)
        }

    Gescheiterte Keys werden NICHT geschrieben (die Zieldatei behaelt ihren Wert) und
    tauchen nicht in "translated" auf — sie stehen in "failures".
    api_key: optionaler DeepL-Key. Wird er uebergeben, gilt er NUR fuer diesen Aufruf
    (kein Schreiben in os.environ) — so leckt ein per Request eingegebener Key nicht in
    andere Aufrufe. Ohne api_key wird load_api_key() (env/.env) genutzt.

    Kann ConfigError werfen (fehlende Datei/Verzeichnis/Key) und ApiError, wenn schon der
    erste API-Kontakt scheitert (falscher Key, offline) — danach gibt es nichts zu retten."""
    if not os.path.exists(input_path):
        raise ConfigError(f"Master file not found: {input_path}")
    if not os.path.isdir(output_dir):
        raise ConfigError(f"Output directory not found: {output_dir}")

    translator = deepl.DeepLClient(api_key.strip() if api_key and api_key.strip() else load_api_key())
    fmt, ext = formats.detect(input_path, settings.file_format)
    master_data = fmt.load(input_path)
    supported = load_supported_languages(translator, os.path.join(output_dir, "supported_languages.json"))

    languages = settings.output_languages
    if lang_filter:
        if lang_filter not in settings.output_languages:
            raise ConfigError(f"Language '{lang_filter}' is not in the language list.")
        languages = [lang_filter]

    results = []
    total_billed = 0
    total_failures = 0
    abort_reason = None
    for lang in languages:
        if lang not in supported:
            results.append({"lang": lang, "status": "unsupported"})
            continue

        supports_formality = supported[lang]["supports_formality"]
        output_path = _output_path(output_dir, lang, settings, ext)
        existing = {}
        if os.path.exists(output_path):
            try:
                existing = fmt.load(output_path)
            except ConfigError:
                existing = {}
        cleaned = remove_obsolete_keys(master_data, existing)
        missing = collect_missing_keys(master_data, cleaned, override=override)

        if not missing:
            _backup_if_requested(output_path, backup)
            fmt.dump(cleaned, output_path, lang=lang)
            results.append(
                {
                    "lang": lang,
                    "status": "nothing",
                    "output_path": output_path,
                    "count": 0,
                    "billed": 0,
                    "warnings": [],
                    "failures": [],
                    "translated": [],
                }
            )
            continue

        stats = {"billed": 0}
        warnings = []
        lang_failures = []
        glossary_obj = None
        translations = {}
        try:
            glossary_obj, _ = create_glossary_for_lang(translator, lang, settings)
            translations = translate_missing_batched(
                translator,
                lang,
                missing,
                supports_formality,
                settings,
                warnings=warnings,
                glossary=glossary_obj,
                stats=stats,
                failures=lang_failures,
                on_advance=on_advance,
                cancel_check=cancel_check,
            )
        except ApiError as e:
            # Bezahlte Uebersetzungen noch schreiben, dann abbrechen (auch bei Cancel).
            translations = e.partial
            abort_reason = str(e)
        finally:
            if glossary_obj is not None:
                try:
                    translator.delete_glossary(glossary_obj)
                except Exception:
                    pass

        # Abbruch ohne einen einzigen uebersetzten Key: nichts schreiben. Sonst entstuende
        # eine neue Datei voller leerer Strings — schlimmer als gar keine.
        if not (abort_reason and not translations):
            translated_data = apply_translations(master_data, cleaned, translations, override=override)
            _backup_if_requested(output_path, backup)
            fmt.dump(translated_data, output_path, lang=lang)

        # Gescheiterte Keys stehen nicht im dict -> nicht als leere Uebersetzung anzeigen.
        pairs = [(fk, src, translations[fk]) for fk, src in missing if fk in translations]
        total_billed += stats["billed"]
        total_failures += len(lang_failures)
        results.append(
            {
                "lang": lang,
                "status": "translated",
                "output_path": output_path,
                "count": len(pairs),
                "billed": stats["billed"],
                "warnings": warnings,
                "failures": lang_failures,
                "translated": pairs,
            }
        )

        if abort_reason:
            break  # jede weitere Sprache wuerde am selben Fehler scheitern

    return {
        "languages": results,
        "total_billed": total_billed,
        "total_failures": total_failures,
        # Gesetzt, wenn der Lauf hart abgebrochen wurde. Die Dateien der bis dahin
        # uebersetzten Sprachen sind geschrieben; die UI muss das sichtbar machen,
        # sonst sieht ein halber Lauf aus wie ein fertiger.
        "aborted": abort_reason,
    }
