"""Uebersetzung ueber ein OpenAI-kompatibles LLM statt DeepL.

Funktioniert mit lokalen Servern (LM Studio, Ollama; Standard http://localhost:1234)
UND hosted Providern (OpenAI, Groq, Together, Azure ...) — alles ueber die
Chat-Completions-API. Base-URL/API-Key/Modell via Umgebungsvariablen (LLM_BASE_URL,
LLM_API_KEY, LLM_MODEL) oder CLI-Flags (--base-url/--api-key/--model). Die Key-Logik
(fehlende Keys finden, obsolete entfernen, JSON-Struktur) wird aus core.py wiederverwendet.

Standard ist der Batch-Modus: mehrere Keys werden in einem Request gebuendelt
(weniger Overhead, konsistentere Terminologie). Keys, die der Batch nicht/kaputt
liefert, werden automatisch einzeln nachuebersetzt.
"""

import json
import os
import re
import time
import urllib.error
import urllib.request

from . import console, formats
from .core import (
    PLACEHOLDER_PATTERN,
    _backup_if_requested,
    _output_path,
    apply_translations,
    build_glossary_entries,
    check_placeholder_integrity,
    collect_missing_keys,
    count_string_keys,
    remove_obsolete_keys,
)
from .errors import ConfigError

# Wird vom CLI aus der Config gesetzt; von build_system_prompt und den
# Platzhalter-Pruefungen gelesen (Kontext + Platzhalter-Regex).
SETTINGS = None


def _pattern():
    return SETTINGS.placeholder_pattern if SETTINGS else PLACEHOLDER_PATTERN


def _glossary_prompt(lang):
    """Baut den Glossar-Teil des System-Prompts fuers lokale Modell (oder '')."""
    if not (SETTINGS and SETTINGS.glossary):
        return ""
    lines = []
    dnt = SETTINGS.glossary.get("doNotTranslate", [])
    if dnt:
        lines.append("- Diese Begriffe NICHT uebersetzen, exakt beibehalten: " + ", ".join(dnt) + ".")
    entries = build_glossary_entries(SETTINGS.glossary, lang)
    # nur die 'terms'-Zuordnungen (doNotTranslate sind schon oben abgedeckt)
    forced = {k: v for k, v in entries.items() if k not in dnt}
    if forced:
        pairs = "; ".join(f"'{src}' -> '{tgt}'" for src, tgt in forced.items())
        lines.append(f"- Diese Begriffe genau so uebersetzen: {pairs}.")
    if not lines:
        return ""
    return "GLOSSAR (zwingend beachten):\n" + "\n".join(lines) + "\n\n"


# --- OpenAI-kompatibler LLM-Endpoint ---------------------------------------
# Funktioniert lokal (LM Studio, Ollama) und hosted (OpenAI, Groq, Together, Azure ...)
# — alles ueber die Chat-Completions-API. Base-URL/Key/Modell via env oder CLI.
# LMSTUDIO_* bleiben als Aliase erhalten (Abwaertskompatibilitaet).
BASE_URL = os.environ.get("LLM_BASE_URL") or os.environ.get("LMSTUDIO_URL") or "http://localhost:1234"
API_KEY = os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
DEFAULT_MODEL = os.environ.get("LLM_MODEL") or os.environ.get("LMSTUDIO_MODEL") or "openai/gpt-oss-20b"
REQUEST_TIMEOUT = 120
MAX_RETRIES = 3
RETRY_WAIT_SECONDS = 3
BATCH_SIZE = 30  # Keys pro Batch-Request (via --chunk-size ueberschreibbar)


def _headers():
    headers = {"Content-Type": "application/json"}
    if API_KEY:
        headers["Authorization"] = f"Bearer {API_KEY}"
    return headers


# DeepL-Sprachcodes -> Klartext-Namen fuer den Prompt (Fallback: Code selbst)
LANGUAGE_NAMES = {
    "EN-US": "English (US)",
    "CS": "Czech (Cestina)",
    "FR": "French (Francais)",
    "PT-PT": "Portuguese (Portugal)",
    "PL": "Polish (Polski)",
    "RU": "Russian (Russkij)",
    "IT": "Italian (Italiano)",
    "ES": "Spanish (Espanol)",
    "SL": "Slovenian (Slovenscina)",
}

# Token-Verbrauch ueber einen Lauf (LM Studio liefert usage pro Request)
TOKEN_USAGE = {"prompt": 0, "completion": 0, "reasoning": 0, "total": 0, "requests": 0}


def reset_token_usage():
    for k in TOKEN_USAGE:
        TOKEN_USAGE[k] = 0


def _record_usage(body):
    u = body.get("usage") or {}
    TOKEN_USAGE["prompt"] += u.get("prompt_tokens", 0)
    TOKEN_USAGE["completion"] += u.get("completion_tokens", 0)
    TOKEN_USAGE["total"] += u.get("total_tokens", 0)
    details = u.get("completion_tokens_details") or {}
    TOKEN_USAGE["reasoning"] += details.get("reasoning_tokens", 0)
    TOKEN_USAGE["requests"] += 1


def print_token_usage():
    u = TOKEN_USAGE
    print("\n=== Token usage (local) ===")
    print(f"Requests:        {u['requests']:,}")
    print(f"Prompt tokens:   {u['prompt']:,}")
    print(f"Completion:      {u['completion']:,}  (of which reasoning: {u['reasoning']:,})")
    print(f"Total:           {u['total']:,}")


def build_system_prompt(lang, batch=False):
    lang_name = LANGUAGE_NAMES.get(lang, lang)
    common_rules = (
        "- Platzhalter der Form {{ name }} bleiben UNVERAENDERT erhalten (gleiche "
        "Schreibweise, nicht uebersetzen, nicht verschieben falls es der Satzbau "
        "der Zielsprache erlaubt).\n"
        "- Klebe NIEMALS Buchstaben oder Ziffern direkt an einen Platzhalter. "
        "Es muss ein Leerzeichen oder ein Satzzeichen zwischen Wort und {{ name }} "
        "stehen — also 'mindestens {{value1}} Zeichen', NIEMALS 'mindesten{{value1}}s'.\n"
        "- Nutzer werden geduzt (informelle Anrede), niemals gesiezt.\n"
        "- Behalte fuehrende/abschliessende Leerzeichen und Zeilenumbrueche bei."
    )
    context = SETTINGS.context if SETTINGS else ""
    intro = (
        f"Du bist ein professioneller Lokalisierungs-Uebersetzer. "
        f"Uebersetze aus dem Deutschen nach {lang_name}.\n\n"
        + (f"{context}\n\n" if context else "")
        + _glossary_prompt(lang)
    )
    if batch:
        return (
            intro + "Der Nutzer schickt ein JSON-Objekt (Key -> deutscher Text).\n\n"
            "WICHTIGE REGELN:\n"
            "- Antworte mit GENAU EINEM JSON-Objekt mit DENSELBEN Keys, Werte sind die "
            "Uebersetzungen. Kein Markdown, keine Code-Fences, keine Erklaerung.\n"
            "- Uebersetze jeden Wert einzeln und vollstaendig; fuege keine Keys hinzu "
            "und lasse keine weg.\n" + common_rules
        )
    return (
        intro + "WICHTIGE REGELN:\n"
        "- Gib AUSSCHLIESSLICH die Uebersetzung zurueck. Keine Erklaerung, keine "
        "Anfuehrungszeichen, kein Markdown, keine Notizen.\n" + common_rules
    )


class LocalModelError(Exception):
    """Der lokale Server hat geantwortet, aber nicht so, wie er soll (kein JSON, andere
    Struktur, leerer Body). Als Exception statt als KeyError/IndexError, damit die
    Retry-Schleifen sie wie einen Netzwerkfehler behandeln koennen — sonst reisst eine
    einzige krumme Antwort den ganzen Lauf mit Traceback ab."""


def call_local_model(model, system_prompt, text):
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": text},
        ],
        "temperature": 0,
        "stream": False,
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}/v1/chat/completions",
        data=data,
        headers=_headers(),
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    try:
        body = json.loads(raw)
    except ValueError as e:
        raise LocalModelError(f"no valid JSON from {BASE_URL}: {e}") from e
    _record_usage(body)
    try:
        return body["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        # z.B. ein 200er mit Error-Objekt im Body, oder ein Server mit anderem Schema.
        raise LocalModelError(f"unexpected response from {BASE_URL}: {raw[:200]}") from e


def translate_text_local(model, lang, source_text):
    """Uebersetzt einen String. Gibt (text, warnung_oder_None) zurueck."""
    system_prompt = build_system_prompt(lang)

    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            result = call_local_model(model, system_prompt, source_text)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, LocalModelError) as e:
            last_error = str(e)
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_WAIT_SECONDS * attempt)
            continue

        problem = check_placeholder_integrity(source_text, result, _pattern())
        if problem is None:
            return result, None
        last_error = problem
        if attempt < MAX_RETRIES:
            continue
        return result, last_error

    return None, last_error


def merge_and_translate_local(master, target, lang, model, progress=None, warnings=None):
    if not isinstance(target, dict):
        target = {}

    merged = {}
    for key, master_value in master.items():
        if isinstance(master_value, dict):
            target_value = target.get(key) if isinstance(target.get(key), dict) else {}
            merged[key] = merge_and_translate_local(master_value, target_value, lang, model, progress, warnings)
        elif isinstance(master_value, str):
            target_value = target.get(key)
            if isinstance(target_value, str) and target_value.strip():
                merged[key] = target_value
            else:
                translated, warn = translate_text_local(model, lang, master_value)
                merged[key] = translated if translated is not None else ""
                if warn and warnings is not None:
                    warnings.append(f"{lang} / {key}: {warn}")

                if progress is not None:
                    progress["done"] += 1
                    pct = int(progress["done"] / progress["total"] * 100)
                    print(f"\r  [{progress['done']}/{progress['total']}] {pct}%", end="", flush=True)
        else:
            merged[key] = master_value
    return merged


def _parse_json_lenient(content):
    """Extrahiert ein JSON-Objekt aus der Modellantwort. None bei Fehlschlag."""
    if not content:
        return None
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def translate_batch_local(model, lang, items):
    """Uebersetzt mehrere Strings in einem Request.

    items: Liste von (full_key, source_text).
    Rueckgabe: dict full_key -> (translated|None, warning|None). None signalisiert,
    dass der Aufrufer diesen Key einzeln nachuebersetzen muss.
    """
    system_prompt = build_system_prompt(lang, batch=True)
    index_map = {str(i): text for i, (_, text) in enumerate(items)}
    user_payload = json.dumps(index_map, ensure_ascii=False)

    parsed = None
    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            raw = call_local_model(model, system_prompt, user_payload)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, LocalModelError) as e:
            last_error = str(e)
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_WAIT_SECONDS * attempt)
            continue
        parsed = _parse_json_lenient(raw)
        if parsed is not None:
            break
        last_error = "response was not valid JSON"
        if attempt < MAX_RETRIES:
            continue

    result = {}
    for i, (full_key, source_text) in enumerate(items):
        if parsed is None:
            result[full_key] = (None, last_error)
            continue
        value = parsed.get(str(i))
        if not isinstance(value, str):
            result[full_key] = (None, "key missing in batch response")
        elif (problem := check_placeholder_integrity(source_text, value, _pattern())) is not None:
            result[full_key] = (None, problem)
        else:
            result[full_key] = (value, None)
    return result


def translate_missing_batched(
    model, lang, missing, chunk_size, warnings=None, failures=None, on_advance=None, cancel_check=None
):
    """Uebersetzt alle fehlenden Keys in Chunks; einzeln nachuebersetzen wenn noetig.
    Gleiche Quelltexte werden nur einmal uebersetzt (Translation-Memory pro Lauf).

    on_advance: optionaler Callback, einmal pro eindeutigem Text (fuer den Web-Fortschritt).
    cancel_check: optionaler Callback; liefert er True, wird am Chunk-Rand gestoppt.
    Rueckgabe: dict full_key -> Text — NUR fuer erfolgreiche Keys. Gescheiterte fehlen,
    damit apply_translations() den vorhandenen Wert behaelt statt ihn mit "" zu killen."""
    # Eindeutige Quelltexte (Reihenfolge erhalten); full_key = Text selbst
    unique_items = [(t, t) for t in dict.fromkeys(text for _, text in missing)]

    text_translation = {}
    text_warning = {}
    chunks = [unique_items[i : i + chunk_size] for i in range(0, len(unique_items), chunk_size)]
    for ci, chunk in enumerate(chunks, 1):
        if cancel_check and cancel_check():
            break  # Abbruch: das bis hier Uebersetzte wird unten normal verteilt
        print(f"\r  Chunk {ci}/{len(chunks)} ({len(chunk)} texts)...", end="", flush=True)
        batch_result = translate_batch_local(model, lang, chunk)
        for source_text, _ in chunk:
            text, warn = batch_result[source_text]
            if text is None:
                text, warn = translate_text_local(model, lang, source_text)
            text_translation[source_text] = text  # None = fehlgeschlagen
            text_warning[source_text] = warn
            if on_advance:
                on_advance()
    print()

    # Uebersetzungen auf ALLE Keys verteilen; Warnungen/Fehler pro betroffenem Key
    translations = {}
    for full_key, source_text in missing:
        text = text_translation.get(source_text)
        warn = text_warning.get(source_text)
        if text is None:
            if failures is not None:
                failures.append(f"{lang} / {full_key}: {warn or 'translation failed'}")
            continue
        translations[full_key] = text
        if warn and warnings is not None:
            warnings.append(f"{lang} / {full_key}: {warn}")
    return translations


def validate_base_url(url):
    """Nur http/https zulassen. Sonst koennte eine base_url wie file:///... oder gopher://
    urllib dazu bringen, lokale Dateien/andere Protokolle anzusprechen (SSRF) — relevant,
    sobald die Web-UI nicht nur auf 127.0.0.1 laeuft. Gibt die URL zurueck oder wirft."""
    if not re.match(r"^https?://", (url or "").strip(), re.IGNORECASE):
        raise ConfigError(f"LLM base URL must start with http:// or https:// — got: {url!r}")
    return url


def set_endpoint(base_url=None, api_key=None):
    """Ueberschreibt Base-URL/API-Key des LLM-Endpoints zur Laufzeit.

    Die CLI liest sie beim Import aus env; die Web-UI reicht sie pro Uebersetzung durch
    (der Nutzer tippt sie im Wizard ein). Weil es Modul-Globals sind, MUSS der Aufrufer
    im langlebigen Webserver serialisieren — dafuer haelt die app eine Lock. Fuer einen
    lokalen Einzelnutzer ist das ausreichend."""
    global BASE_URL, API_KEY
    if base_url:
        BASE_URL = validate_base_url(base_url).rstrip("/")
    API_KEY = (api_key or "").strip()


def probe_server(model):
    """(ok, meldung) — prueft den LLM-Server, OHNE zu drucken (fuer die Web-UI).
    ok=False heisst nicht erreichbar; ok=True mit Meldung heisst erreichbar, aber das
    Modell ist (noch) nicht geladen — das ist nur ein Hinweis, kein Fehler."""
    try:
        req = urllib.request.Request(f"{BASE_URL}/v1/models", headers=_headers())
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        return False, f"LLM server at {BASE_URL} not reachable: {e}"

    available = [m["id"] for m in body.get("data", [])]
    if model not in available:
        return True, f"Model '{model}' is not loaded yet (available: {', '.join(available) or 'none'})."
    return True, ""


def check_server(model):
    """CLI-Variante: druckt und gibt nur bool zurueck."""
    ok, msg = probe_server(model)
    if not ok:
        print(f"ERROR: {msg}")
        print("Is the server (LM Studio/Ollama) running, and are --base-url/--api-key correct?")
        return False
    if msg:
        print(f"WARNING: {msg}")
        print("LM Studio may load the model automatically on the first request.\n")
    return True


def translate_target_local(
    input_path,
    output_dir,
    settings,
    model,
    lang_filter=None,
    override=False,
    backup=False,
    on_advance=None,
    cancel_check=None,
):
    """Strukturierte Uebersetzung ueber das lokale/OpenAI-kompatible Modell — das
    Gegenstueck zu core.translate_target(), aber ohne DeepL. Schreibt die Dateien und
    gibt ein dict in DERSELBEN Form zurueck (damit die Web-UI dieselben Templates nutzt),
    plus einen 'tokens'-Block statt 'total_billed'. Kein Print, kein Live-Balken.

    cancel_check: liefert er True, wird am Batch-/Sprach-Rand gestoppt; das bis dahin
    Uebersetzte wird geschrieben und im Ergebnis als 'aborted' vermerkt.
    Der Aufrufer muss vorher set_endpoint() aufrufen und probe_server() pruefen.
    Kann ConfigError werfen (fehlende Datei/Verzeichnis)."""
    global SETTINGS
    SETTINGS = settings  # build_system_prompt + Platzhalter-Pruefungen lesen das
    reset_token_usage()

    if not os.path.exists(input_path):
        raise ConfigError(f"Master file not found: {input_path}")
    if not os.path.isdir(output_dir):
        raise ConfigError(f"Output directory not found: {output_dir}")

    fmt, ext = formats.detect(input_path, settings.file_format)
    master_data = fmt.load(input_path)

    languages = settings.output_languages
    if lang_filter:
        if lang_filter not in settings.output_languages:
            raise ConfigError(f"Language '{lang_filter}' is not in the language list.")
        languages = [lang_filter]

    results = []
    total_failures = 0
    aborted = None
    for lang in languages:
        if cancel_check and cancel_check():
            aborted = "You cancelled the run — everything translated so far was saved."
            break
        output_path = _output_path(output_dir, lang, settings, ext)
        existing = {}
        if os.path.exists(output_path):
            try:
                existing = fmt.load(output_path)
            except ConfigError:
                existing = {}
        cleaned = remove_obsolete_keys(master_data, existing)
        base_existing = {} if override else cleaned
        missing = collect_missing_keys(master_data, base_existing, override=override)

        if not missing:
            _backup_if_requested(output_path, backup)
            fmt.dump(cleaned, output_path, lang=lang)
            results.append(
                {
                    "lang": lang,
                    "status": "nothing",
                    "output_path": output_path,
                    "count": 0,
                    "warnings": [],
                    "failures": [],
                    "translated": [],
                }
            )
            continue

        warnings = []
        lang_failures = []
        translations = translate_missing_batched(
            model,
            lang,
            missing,
            BATCH_SIZE,
            warnings,
            failures=lang_failures,
            on_advance=on_advance,
            cancel_check=cancel_check,
        )
        translated_data = apply_translations(master_data, base_existing, translations)
        _backup_if_requested(output_path, backup)
        fmt.dump(translated_data, output_path, lang=lang)

        pairs = [(fk, src, translations[fk]) for fk, src in missing if fk in translations]
        total_failures += len(lang_failures)
        results.append(
            {
                "lang": lang,
                "status": "translated",
                "output_path": output_path,
                "count": len(pairs),
                "warnings": warnings,
                "failures": lang_failures,
                "translated": pairs,
            }
        )
        # Wurde mitten in dieser Sprache abgebrochen? Dann keine weitere starten.
        if cancel_check and cancel_check():
            aborted = "You cancelled the run — everything translated so far was saved."
            break

    return {"languages": results, "total_failures": total_failures, "tokens": dict(TOKEN_USAGE), "aborted": aborted}


def run_local(
    input_path,
    output_dir,
    settings,
    model,
    dry_run=False,
    lang_filter=None,
    single=False,
    chunk_size=BATCH_SIZE,
    override=False,
    backup=False,
):
    global SETTINGS
    SETTINGS = settings

    if not dry_run and not check_server(model):
        return 1

    reset_token_usage()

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

    print(f"Model:   {model}")
    print(f"Server:  {BASE_URL}")
    if dry_run:
        print("Mode:    DRY RUN (no requests, no files)\n")
    else:
        print(f"Mode:    {'single (key by key)' if single else f'batch (chunk size {chunk_size})'}\n")

    total_master_keys = count_string_keys(master_data)
    total_keys = 0
    all_warnings = []
    all_failures = []  # Keys, die das Modell nicht uebersetzen konnte

    for lang in languages:
        output_path = _output_path(output_dir, lang, settings, ext)
        existing_data = {}

        if os.path.exists(output_path):
            try:
                existing_data = fmt.load(output_path)
            except ConfigError as e:
                print(f"  Warning: {output_path}: {e} — ignored.")

        cleaned_existing_data = remove_obsolete_keys(master_data, existing_data)
        # override: bestehende Uebersetzungen ignorieren -> alles neu uebersetzen
        base_existing = {} if override else cleaned_existing_data
        missing = collect_missing_keys(master_data, base_existing)

        if dry_run:
            total_keys += len(missing)
            status = "nothing to do" if not missing else f"{len(missing)}/{total_master_keys} keys"
            print(f"  {lang:6s}  {status}")
            continue

        if not missing:
            print(f"\n{lang}: nothing to do")
            _backup_if_requested(output_path, backup)
            fmt.dump(cleaned_existing_data, output_path, lang=lang)
            continue

        print(f"\n{lang}: {len(missing)} keys to translate...")
        lang_failures = []
        if single:
            progress = {"done": 0, "total": len(missing)}
            translated_data = merge_and_translate_local(master_data, base_existing, lang, model, progress, all_warnings)
            print()
        else:
            translations = translate_missing_batched(
                model, lang, missing, chunk_size, all_warnings, failures=lang_failures
            )
            translated_data = apply_translations(master_data, base_existing, translations)
            all_failures.extend(lang_failures)

        _backup_if_requested(output_path, backup)
        fmt.dump(translated_data, output_path, lang=lang)
        if lang_failures:
            print(f"  Saved: {output_path} ({len(missing) - len(lang_failures)} of {len(missing)} keys)")
        else:
            print(f"  Saved: {output_path}")

    if dry_run:
        print(f"\nMissing keys total: {total_keys} (across {len(languages)} language(s))")
        return 0

    if all_failures:
        console.msg(f"\nFinished with {len(all_failures)} FAILED key(s).", "error")
        console.msg("The affected keys were left unchanged — nothing was overwritten.", "warn")
        for f in all_failures[:20]:
            console.msg(f"  - {f}", "warn")
        if len(all_failures) > 20:
            console.msg(f"  ... and {len(all_failures) - 20} more", "warn")
    else:
        print("\nAll translations done.")
    if all_warnings:
        print(f"\n{len(all_warnings)} warning(s) — check placeholders:")
        for w in all_warnings[:50]:
            print(f"  - {w}")
        if len(all_warnings) > 50:
            print(f"  ... and {len(all_warnings) - 50} more")

    print_token_usage()
    return 1 if all_failures else 0
