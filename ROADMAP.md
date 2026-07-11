# Roadmap

Ziel: das Tool von einem BeerpongMe-internen Skript zu einem **generischen,
öffentlichen Open-Source-i18n-Übersetzungstool** machen.

**Positionierung:** *Das DeepL-first i18n-Tool für die Python-Welt — mit MCP-Server.*
Andere Provider (LLMs, Google, Azure) als Ergänzung, nicht als Kern.

**Grundsätze:**
- Komplett **kostenlos**, keine Monetarisierung, **keine Telemetrie** (explizit als Feature).
- DeepL-first: dessen native Stärken (Glossary-API, Formality, Context/Instructions,
  Batch-Array, Free-Tier 500k Zeichen/Monat) voll ausnutzen.
- Alles config-getrieben, nichts hartkodiert.

Legende: `[ ]` offen · `[~]` teilweise vorhanden · `⭐` neu/wichtig · `⚡` von anderen
Tools „geklaut".

---

## Phase 1 — Entkoppeln & Verallgemeinern (Fundament) ✅

- [x] `CONTEXT_TEXT`, `OUTPUT_LANGUAGES`, `FILENAME_OVERRIDES` aus `translate.py` in Config
- [x] ⭐ **Source-Language konfigurierbar** (`source_lang` in config.json)
- [x] ⭐ **Placeholder-Format konfigurierbar** — `placeholder_pattern`-Regex aus Config,
      threaded durch Wrap- & Integritäts-Logik (getestet mit `{{ }}`, printf `%s`, MessageFormat `{0}`)
- [x] Secrets raus: `apikey.txt` → `.gitignore`, Key aus `DEEPL_API_KEY` env-var + `.env`-Support
- [x] `config.example.json` (generisch) + echtes `config.json` in `.gitignore`
- [~] `venv/` in `.gitignore` (physisches Entfernen erst beim `git init`, noch kein Git)
- [x] LICENSE (MIT — Name-Platzhalter noch ersetzen), README auf Englisch
- [x] Config-Validierung mit verständlichen Fehlermeldungen statt Traceback (`_fail`, `build_settings`, `get_target`)

**Neue/geänderte Dateien:** `translate.py` (Settings-Dataclass, `build_settings`,
`get_target`, key-loading, konfigurierbares Pattern), `translate_local.py` & `compare_local.py`
(Settings statt Konstanten), Entry-Skripte, `config.example.json`, `.gitignore`, `LICENSE`,
`apikey.txt.example`, `README.md`.

## Phase 2 — CLI ✅ (Kern)

- [x] Einheitliche CLI (`argparse`) statt der zwei Wrapper-Skripte → `deepl-i18n`
- [x] Subcommands: `translate`, `check`, `usage`, `local`, `compare`
      (`glossary` → Phase 3, `watch` → Querschnitt)
- [x] Dry-Run mit Kontingent-Schätzung in CLI überführt (`translate --dry-run`)
- [x] ⚡ **Non-Zero-Exit** wenn `check` fehlende Keys/Placeholder-Mismatches findet (CI-Gate)
- [x] Code in installierbares Package `deepl_i18n/` umstrukturiert (core/local/compare/cli);
      Nutzer-Dateien (config/apikey/.env) aus dem **Arbeitsverzeichnis** + `--config`-Flag
- [x] ⚡ **`--override`** — erzwungenes Neu-Übersetzen bestehender Keys (DeepL + lokal; getestet)
- [x] ⭐ **Backup**: `.bak` vor Überschreiben (`--backup`; getestet)
- [ ] ⚡ **Directory-Mode** — ganzen Ordner rekursiv übersetzen (passt noch nicht ins Target-Modell)
- [x] ⚡ Besseres UX mit `rich` (Extra `[rich]`, Fallback auf Plain): Farben, Tabellen,
      Fortschrittsbalken (pro Sprache im `--parallel`-Modus) + `--json`-Output (translate/check)
- [x] ⚡ Shell-Completion (via argcomplete, Extra `[completion]`; vervollständigt auch
      Target-Namen aus der config.json)

### 2.1 — pip-installierbar ✅ (lokal)

- [x] `pyproject.toml` mit `[project.scripts]` → globaler Befehl `deepl-i18n`
- [x] `requirements.txt`
- [x] Lokal via `pip install -e .` installier- & lauffähig (verifiziert)
- [ ] Auf **PyPI** veröffentlichen (erst nach `git init` + Repo)
- [ ] Dependency-Gruppen (core, `rich`, provider-extras)

## Phase 3 — Glossar ✅ (Kern)

- [x] ⚡ **DeepL Glossary-API** nativ nutzen — ephemeres Glossar pro Sprache
      (create → use → delete), Basis-Codes (EN-US→EN), Support-Check je Sprachpaar;
      live gegen DeepL verifiziert (erzwungener Term + doNotTranslate greifen)
- [x] ⚡ Glossar-Format mit `doNotTranslate` (verbatim) + `terms` (feste Übersetzungen je
      Sprache) — JSON, validiert via `load_glossary_file`
- [x] ⭐ **Provider-agnostisch**: fürs lokale Modell Glossar als Prompt-Injektion (`_glossary_prompt`)
- [x] `glossary`-Subcommand: `list`, `delete [id|--all]`, `check`; `--glossary`-Override
      auf `translate`/`local`/`compare`
- [x] Glossar-Import aus CSV/TSV (spreadsheet-freundlich)
- [~] Persistente/benannte Glossare — **VERWORFEN**: Aufwand (Unveränderlichkeit, State,
      Staleness-Erkennung) > Nutzen; der ephemere Ansatz ist immer aktuell und einfacher

## Phase 4 — Mehr Provider

- [ ] Provider-Interface: `translate_batch(texts, source, target, opts) -> list[str]`
- [~] DeepL-Provider (Kern vorhanden, hinter Interface ziehen)
- [~] LM-Studio / lokales LLM (vorhanden in `translate_local.py`, integrieren)
- [x] OpenAI-kompatibler Provider (lokal + hosted: OpenAI/Groq/Together/Azure) via einem Client (`--base-url`/`--api-key`). Offen: DeepL-fremde Nicht-OpenAI-APIs (Google/Azure nativ)
- [ ] ⭐ DeepL bleibt Default & bestdokumentiert (DeepL-first)

### DeepL-Native-Features voll ausschöpfen (Kern-Differenzierung)

- [x] ⚡⚡ **Batch-Array-Requests** — bis zu 50 Texte/Request statt 1 Call pro Key
      (`translate_missing_batched` in `core.py`; im Batch beschädigte Keys werden einzeln
      nachübersetzt; live gegen DeepL verifiziert)
- [x] ⚡ **Alle Formality-Level** + **pro-Sprache-Override** (`formality` als String oder `{Code: Level}`)
- [x] ⚡ **Model-Auswahl** (`quality_optimized`/`latency_optimized`/`prefer_quality_optimized`)
      via config `model_type` + `--model-type`; live verifiziert
- [x] ⚡ **Kosten-Transparenz** pro Lauf (billed characters aus TextResult, summiert & ausgegeben)
- [ ] ⚡ **Custom Instructions** — BLOCKIERT: `deepl` 1.22 hat keinen `instructions`-Param
      (braucht neuere Lib/API); zurückgestellt
- [~] Rate-Limit-/Retry-Handling (vorhanden; auf exponential backoff vereinheitlichen)

## Phase 5 — MCP-Server ⭐ (Alleinstellungsmerkmal) ✅

- [x] MCP-Server (FastMCP, `mcp_server.py`), der die Kern-Logik als Tools exponiert:
  - [x] `translate_missing` — fehlende Keys übersetzen (stdout abgefangen wg. stdio-Transport)
  - [x] `dry_run_estimate` — Kosten/Umfang schätzen (rein, keine API)
  - [x] `check_integrity` — Placeholder-/Vollständigkeitsprüfung
  - [x] `deepl_usage` — DeepL-Kontingent abfragen
- [x] Console-Script `deepl-i18n-mcp`, optionales Extra `[mcp]`, Tests (offline)
- [x] Doku: Einbindung in Claude Desktop / Claude Code (README)
- [ ] Optional: Tool zum Verwalten von Glossaren über MCP

## Phase 6 — UI ✅ (lokal, Flask)

- [x] Lokale Flask-App (`deepl-i18n serve`, Extra `[ui]`, nur 127.0.0.1):
  - [x] **A) Config-Dashboard** — Targets aus config.json, Vorschau/Check/Übersetzen + Diff
  - [x] **B) Upload-Wizard** — Datei hoch → Sprachen → Kostenvorschau → übersetzen → ZIP-Download
- [x] Strukturierte Kern-Funktion `translate_target()` (Basis für UI); Web-Tests (offline)
- [ ] Optional später: SSE-Fortschritt bei großen Dateien, als Desktop-App (PyWebView) bündeln

## Phase 7 — Distribution ✅

- [x] pip / pipx (primär, für Entwickler) — auf PyPI (0.1.0)
- [x] ⚡ ⭐ **Standalone-Binary** (PyInstaller, onefile, alle Backends + UI gebündelt) —
      Release-Workflow baut Win/macOS/Linux; lokal auf Windows verifiziert (25 MB)
- [x] Docker: `Dockerfile` + `docker-compose.yml` für die Web-UI (127.0.0.1); lokal gebaut &
      verifiziert (UI liefert HTTP 200)
- [x] `python -m deepl_i18n`-Einstieg

---

## Querschnitt — parallel ab Phase 1 mitlaufen lassen

### Formate ⭐ (größter Reichweiten-Hebel) — Interface steht

`Format`-Interface (load/dump ⇄ dict) in `formats.py`; Pipeline (run/check/local/compare)
läuft formatunabhängig. Round-Trip-getestet (offline).

- [x] i18next-style JSON (nested)
- [x] ⚡ YAML (nested; via `ruamel.yaml`, Round-Trip) — **Kommentar-Erhalt** beim Schreiben
- [x] ⚡ Java `.properties` (Kommentare, `=`/`:`, Fortsetzungszeilen, Unicode-Escapes)
- [x] ⚡ iOS `.strings` (`/* */` + `//` Kommentare, escaped Quotes)
- [x] Auto-Erkennung per Dateiendung + `--file-format`-Override + `file_format` in config
- [x] ⚡ Flutter `.arb` (JSON + `@`-Metadaten überspringen; `@@locale`/`@key` beim Schreiben erhalten)
- [x] ⚡ Android `strings.xml` — `<string>`, `<string-array>` (name.0/1…), `<plurals>`
      (name.one/other…); respektiert `translatable="false"` (getestet)
- [x] ⚡ CSV (`key,value`, optionale Kopfzeile)
- [x] ⚡ gettext `.po`/`.pot` — eigener `po`-Subcommand (via polib, Extra `[po]`): füllt leere
      `msgstr` aus `msgid`, Plurale (Zusatzformen `fuzzy`), Zielsprache aus Header/Name;
      live gegen DeepL verifiziert
- [x] ARB-`@@locale`-Regeneration (Zielsprache in die Zieldatei schreiben, Flutter-valide)
- [x] YAML-Kommentar-Erhalt (ruamel.yaml)

### Qualität & Korrektheit

- [~] ⭐ **Placeholder-Integritätsprüfung** — inkl. „verklebter" Tokens
      (`d{{value1}}ových`); bereits vorhanden & besser als übliche Tools, generisch machen
- [ ] **Konsistenz-/Vollständigkeits-Check** über alle Sprachen (fehlende Keys,
      Placeholder-Mismatches) — als `check`-Command & CI-Gate
- [x] ⚡ **Translation-Memory (pro Lauf)** — identische Quelltexte nur einmal übersetzen
      (Dedup in `translate_missing_batched`, DeepL-Pfad; getestet). Offen: persistenter
      Cache über Läufe hinweg (SQLite) + Dedup auch im lokalen-Modell-Pfad
- [x] ⚡ **Parallelisierung** über Sprachen (`translate --parallel N`, gepufferte Ausgabe, Translator pro Thread; getestet)

### Tests & CI ✅ (Kern)

- [x] Unit-Tests (40, offline): Placeholder-Logik, Config-Validierung, `collect_missing_keys`,
      `remove_obsolete_keys`, alle 4 Formate + detect, Glossar, `check`, Batch (Fake-Translator
      inkl. Chunking + Korruptions-Retry) — in `tests/`, kein DeepL-Verbrauch
- [x] GitHub Actions: `pip install -e .[dev]` + `pytest` über Python 3.10–3.13 (`.github/workflows/ci.yml`)
- [x] Lint (ruff check + format) in CI (eigener `lint`-Job) + Ruff-Badge in README; pre-commit-Config

### CI/CD als Produkt-Feature

- [x] ⚡ **Watch-Mode** — `watch`-Subcommand, pollt Quelldatei-mtime, übersetzt bei Änderung
      (`--interval`, `--override`, `--backup`); noch offen: git-staged/`--auto-commit`
- [x] ⚡ **GitHub Action** (`action.yml`, wiederverwendbar) + dokumentierter Auto-Translate+PR-Workflow; `watch --auto-commit`
- [ ] Pre-commit-Hook

### Community / Repo-Hygiene

- [x] `CONTRIBUTING.md`, Issue-/PR-Templates
- [ ] `CHANGELOG.md`, SemVer, Badges
- [ ] ⚡ „No telemetry"/„100% free" prominent in README

---

## Empfohlene Reihenfolge

1. **Phase 1** (Fundament) + Tests/CI-Grundgerüst parallel
2. **Formate**-Interface früh (spätestens mit Phase 2), da es die Kern-Architektur prägt
3. **Phase 2 + 2.1** (CLI + pip) → erste veröffentlichbare Version
4. **DeepL-Native-Features** (Batch-Array zuerst — Effizienz) + **Phase 3** (Glossar)
5. **Phase 4** (weitere Provider) + **Phase 5** (MCP) — die Differenzierung
6. **Phase 6/7** (UI, Binary, Docker) nach Bedarf
