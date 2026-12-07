# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.2] — 2026-12-07

### Changed

- **MCP SDK 2.x support.** The MCP server now works with both `mcp` 1.x (`FastMCP`) and 2.x
  (`MCPServer`); the `mcp` extra allows `>=1.2,<3`. Installing deepl-i18n next to other tools
  that need `mcp` 2.x no longer conflicts. The standalone binaries now ship `mcp` 2.x.

## [1.0.1] — 2026-12-07

### Fixed

- **MCP server works again on fresh installs.** `mcp` 2.x removed `FastMCP`, so
  `pip install deepl-i18n[mcp]` pulled an incompatible SDK and `deepl-i18n mcp` failed with a
  misleading "MCP SDK is missing" error. The `mcp` extra is now limited to `>=1.2,<2`, and an
  incompatible installed version is reported as such.
- Use `deepl.DeepLClient` instead of the deprecated `deepl.Translator` (no more
  `DeprecationWarning`; prepares for the DeepL SDK 2.x). Minimum `deepl` is now `1.21`.

### Security

- Refreshed all locked dependencies (used by the Docker image and the standalone binaries).
  Picks up fixes for advisories in `pyjwt` (→ 2.15), `urllib3` (→ 2.8) and `werkzeug` (→ 3.1.9).
- Docker base image (`python:3.12-slim`) updated to the current digest.

### Changed

- Python 3.14 is now tested in CI and listed as supported.

## [1.0.0] — 2026-07-15

First stable release. Full reference: see the **Documentation** page in the web UI
(`deepl-i18n serve` → Documentation), or [README.md](README.md).

### Highlights

- **Translate only what's missing.** Existing translations are kept, obsolete keys removed.
- **Placeholders stay intact.** `{{ name }}`, `%s`, `{0}` — configurable pattern, with
  integrity checks that catch corruption.
- **8 file formats.** JSON, YAML (comments preserved), Java `.properties`, iOS `.strings`,
  Flutter `.arb` (`@@locale` set), Android `strings.xml` (arrays + plurals), CSV, gettext `.po`.
- **Know the cost first.** `--dry-run` estimates keys, characters and free-tier fit —
  no API key needed.
- **CI gate.** `check` exits non-zero on missing keys or broken placeholders. `--json`
  everywhere. Reusable GitHub Action included.
- **Translation memory.** Repeated source strings ("OK", "Cancel") are translated once
  per run, not once per key.
- **Glossary.** `doNotTranslate` + fixed terms, as JSON or CSV, via native ephemeral
  DeepL glossaries.
- **Tone control.** `context` and `formality` (global or per language).
- **Web UI** (`serve`): dashboard, settings editor, and an upload wizard (no `config.json`
  needed) that translates in the background with a cancellable progress bar, using DeepL or a
  local/OpenAI-compatible engine. Plus an MCP setup page with self-test, docs and changelog.
  Local-only, light/dark.
- **MCP server.** Four tools for Claude Desktop / Claude Code, three of them free.
- **Any OpenAI-compatible LLM** as an alternative engine (LM Studio, Ollama, OpenAI, Groq …),
  plus `compare` to put it side by side with DeepL.
- **Watch mode** with optional auto-commit; `--parallel` for concurrent languages.
- **Ships as** a pip package, a standalone binary (Windows/macOS/Linux, checksummed) and a
  Docker image.

### Added

- Web UI **Documentation** and **Changelog** pages: `README.md` and `CHANGELOG.md` rendered
  in the browser (remote images such as badges are stripped, so the UI stays offline).
- The web UI is now entirely in English.
- Web UI redesign: sidebar navigation, light/dark theme, proper typography and spacing,
  loading states on the buttons that cost quota (no more double-submitting a translation
  run), and a favicon. Templates and assets moved out of the inline strings in `app.py`
  into real `templates/` and `static/` files.
- Web UI **Settings** page: edits `config.json` from the browser — languages, formality
  (global or per language), model type, file format, context, glossary, filename overrides
  and targets, with a live tester for the placeholder regex (evaluated with Python's `re`,
  not the browser's). Validated with the same `build_settings()` the CLI uses, written
  atomically with a `.bak`, unmanaged fields preserved, and a config that is missing or
  broken is handled rather than clobbered. The API key goes to `.env`, never to
  `config.json`, and is only ever displayed masked.
- Web UI **MCP** page: install status, absolute path to the executable, a ready-to-copy
  client snippet, and a self-test that starts the server and performs a real
  `initialize` + `tools/list` handshake over stdio.
- Web UI: `POST` requests from a foreign `Origin` are rejected — the UI can now write files,
  so another tab in the same browser must not be able to drive it.
- Per-run translation memory: identical source strings are translated only once and reused
  across all keys, saving DeepL characters when values repeat (e.g. "OK", "Cancel"). A
  shared corrupted string is also retried only once.
- Ruff linting + formatting, enforced in CI (separate `lint` job); pre-commit config and
  GitHub issue/PR templates.
- Per-language formality: `formality` may be an object `{ "FR": "more", "DE": "less" }`.
- Any OpenAI-compatible LLM (hosted or local): `local`/`llm` command with `--base-url`
  and `--api-key` (env `LLM_BASE_URL`/`LLM_API_KEY`/`LLM_MODEL`) — works with OpenAI, Groq,
  Together, Azure, Ollama, LM Studio, …
- Glossary files may be CSV/TSV (`term,FR,ES,…`), not just JSON.
- `translate --parallel N` translates N target languages concurrently (buffered output,
  one DeepL client per thread).
- Reusable GitHub Action (`uses: lancedelgardo/deepl-i18n@main`) plus a documented
  auto-translate + open-PR workflow.
- `watch --auto-commit` commits the updated translation files after each run.
- The per-run translation memory now also applies to the local/LLM path.
- Local web UI (`deepl-i18n serve`, extra `[ui]`): a config dashboard and an upload wizard
  (preview/check/translate, per-language diff, ZIP download); binds to 127.0.0.1 only.
  Backed by a new structured `translate_target()` core function.
- gettext support (`deepl-i18n po`, extra `[po]`, via polib): fills empty `msgstr` from the
  `msgid` in `.po`/`.pot` files, with plural handling (extra forms marked `fuzzy`); target
  language inferred from the file header/name.
- Pretty terminal output via optional `rich` (extra `[rich]`): colors, tables and progress
  bars (a per-language bar in `--parallel` mode); falls back to plain output when `rich`
  isn't installed or output isn't a terminal (`NO_COLOR` respected).
- `--json` output for `translate` (and `--dry-run`) and `check`, for scripts/CI.
- Flutter `.arb`: the target file's `@@locale` is now set to the target language
  (e.g. `de`, `pt_PT`) so generated files are Flutter-valid.
- Optional shell completion via argcomplete (extra `[completion]`), including completion of
  target names from `config.json`.
- YAML now preserves comments and formatting on write (switched the `[yaml]` extra from
  PyYAML to ruamel.yaml, round-trip mode).
- `python -m deepl_i18n` entry point.
- Distribution: standalone binaries for Windows/macOS/Linux (PyInstaller, built and attached
  to each GitHub release) and a Docker image / `docker-compose.yml` for the web UI.
- The standalone binary launched with no arguments (i.e. double-clicked) now starts the web
  UI and opens the browser, instead of printing an argparse error into a console window that
  flashes and closes. Explicit subcommands and the pip CLI are unchanged.
- The upload progress page has a **Cancel** button. Cancelling stops at the next batch
  boundary, keeps everything translated up to that point, and shows the partial result as
  "Stopped" (with DeepL, the characters already spent are not wasted).
- When a translation fails (e.g. no DeepL key), the error page now offers **"Back to the
  upload"** — which returns to a pre-filled form with the file still loaded — instead of only
  a link to the dashboard that lost everything you had entered.
- The upload wizard now translates in the **background with a real progress bar** instead of
  a single blocking request whose only feedback was a button spinner. Clicking "Translate now"
  goes to a progress page that fills key by key; the run keeps going if you navigate away, and
  a pill in the header shows the progress on every page with a link back. The result stays
  reachable at its own URL, so "Back to the upload" no longer loses it. This matters most for
  slow local-model runs, which previously held an HTTP request open for minutes with no sign
  of life.
- The upload wizard can now translate with a **local / OpenAI-compatible model**, not just
  DeepL — pick the engine on the upload form (DeepL stays the default) and give a server URL
  and model. This makes the wizard usable for languages DeepL doesn't offer. The preview and
  result pages adapt (no DeepL quota talk; token counts instead of billed characters).
- The wizard's **target languages** are now a chip picker with type-to-search suggestions
  from DeepL's list, and you can still enter any code by hand (flagged as custom — it needs a
  local model). The source language gets the same suggestions.
- The wizard **remembers your inputs**: "Back to the upload" returns to a pre-filled form and
  keeps the file you already uploaded, so you can tweak the languages and preview again
  without starting over.
- Released binaries now ship a **SHA-256 checksum** (`.sha256`) alongside each `.zip`/`.tar.gz`
  archive, so downloads can be verified before running.

### Changed

- `translate --dry-run` now runs entirely **without an API key** — it no longer
  instantiates the DeepL client, so you can estimate scope/cost before signing up. (The
  online language-support check and quota display only happen on a real translate run.)
- **`compare` now really calls DeepL.** Its "DeepL" column used to be nothing but the
  contents of the existing target file. Run `local` first (which writes that file) and
  `compare` was silently comparing the local model against its own output — labelled as
  DeepL. It now translates the source live for the comparison (and says up front how many
  characters that costs, and what was billed afterwards), while still showing the target
  file's current contents as a separate line. Nothing is written.
- Reworked the first-run experience. With no `config.json` (the state you land in after
  double-clicking the binary) the dashboard now leads with a plain-language choice — "Just
  try it" (the upload wizard, no setup) vs. "Set up a project" (a `config.json` for repeated
  runs) — instead of a CLI-flavoured "config not found, copy config.example.json, pass
  --config" error. A config with no targets is no longer a blank dead-end but an explicit
  "no targets yet" card that points at Settings and the wizard.
- Dependencies are now pinned via `uv.lock` (exact, universal lock of all runtime + dev
  deps); CI, the Dockerfile and the release build install from it with `uv sync --frozen`
  for reproducible builds. `pyproject.toml` ranges stay open for library consumers.

### Fixed

- **The standalone binary shipped a broken web UI.** Every page died with
  `TemplateNotFound`: PyInstaller does not read `package-data` from `pyproject.toml`, and
  `--collect-submodules` only picks up `.py` files, so no template, stylesheet or script
  made it into the binary — and `README.md`/`CHANGELOG.md`, which the Documentation and
  Changelog pages read at runtime, were missing too. The build is now defined by a checked-in
  `deepl-i18n.spec` (also removes the `--add-data` separator trap: `;` on Windows, `:`
  elsewhere, in a three-platform matrix).
- **The MCP server could not be started from the standalone binary.** It has no separate
  `deepl-i18n-mcp` executable, so the web UI fell back to `sys.executable -m
  deepl_i18n.mcp_server` — which called the binary with a subcommand it does not have
  (`invalid choice: 'deepl_i18n.mcp_server'`). There is now a `deepl-i18n mcp` subcommand
  that runs the stdio server, and the MCP page prints it. It also helps pip installs where
  the scripts directory is not on the MCP client's PATH — the cause of the original
  `Failed to reconnect`.
- **A failed translation no longer overwrites a good one, and no longer reports success.**
  When a key could not be translated (expired key, quota exhausted, network error, DeepL
  outage, invalid `source_lang`), the empty string was written to the target file as if it
  were the translation — with `--override` that replaced the existing, correct translation
  with `""` — and the run still printed "All translations finished." and exited 0. In CI that
  was a green run that committed empty strings. Failed keys are now left untouched, listed
  explicitly, and the run exits non-zero. Applies to `translate`, `po` and the local/LLM path
  alike; `translate_target()` (web UI, MCP) reports them in a new `failures` field.
- The Settings page offered DeepL's **target** languages in the **source** language field.
  DeepL does not accept region variants as a source (`EN-US`, `PT-BR`, `ZH-HANS` are targets
  only), and plain `EN` was missing from the list entirely — so picking from the dropdown
  produced a config that DeepL rejects with "Value for 'source_lang' not supported". The
  field now uses DeepL's source-language list, and saving a target-only code warns.
- Links to `README.md` / `CHANGELOG.md` inside the rendered docs now point at the UI's
  `/docs` and `/changelog` routes instead of 404ing.
- `--config` is now accepted **after** the subcommand too (`deepl-i18n translate app
  --config x.json`), not just before it. The intuitive form used to die with an argparse
  "unrecognized arguments" error and exit code 2.
- Documented two behaviours that surprised people: comments survive round-trips in YAML
  only (`.properties`/`.strings` target files are rewritten from the parsed data), and
  Android `translatable="false"` entries are not written to target files at all.
- The MCP setup snippet in the README used a bare `deepl-i18n-mcp` command, which fails in
  MCP clients because they start the process without the activated venv on `PATH`. It now
  shows the absolute path, and the new MCP page in the web UI prints yours.
- The Docker docs now say what the compose setup actually requires: paths in `config.json`
  must be relative and inside the mounted folder. Absolute or sibling-directory paths (the
  normal case for a real project) are unreachable in the container.
- **Saving a DeepL key in Settings now updates the status immediately** (it used to keep
  saying "not found" until you switched pages), and the header badge updates too.
- **The Settings key status now reflects the `.env` file on disk.** Saving a key used to also
  pin it into the process environment, which then shadowed the file — so editing or deleting
  the `.env` by hand showed a stale key even after a reload. The key still takes effect right
  away (the `.env` is read fresh on each translate), without the staleness.
- On the dashboard, the **override** checkbox (and the language dropdown) had no effect on
  "Preview · Cost" or "Check": those were plain links that never carried the checkbox state,
  and `estimate()` didn't support override at all — so the cost preview always showed only
  the missing keys, even when you meant to re-translate everything. The three actions now
  share one form, the preview reflects override (re-translating all keys, shown as such) and
  the chosen language, and the "Translate now" button on the preview carries override through.
- `.strings` values are now parsed escape-by-escape instead of with a blanket string
  replace, so a literal backslash followed by `n`/`t` in the source no longer decodes into a
  real newline/tab on round-trip.
- JSON/ARB files with a non-object root now raise a clear `ConfigError` instead of an
  `AttributeError` further down; deeply nested JSON raises a clear error instead of hitting
  Python's recursion limit.
- `.properties` keys with a leading `#` or `!` are now escaped on write so they survive a
  reload (those characters start a comment line otherwise).
- A single unparsable `.po` file no longer aborts translation for the whole directory; the
  gettext path also translates on a copy of the settings instead of mutating the caller's.
- The README stated Python 3.13+ was required; the actual minimum (matching
  `requires-python` and CI) is 3.10+.

### Security

- The web UI now rejects cross-host requests on the loopback listener (DNS-rebinding
  protection), and injects settings state into the page via `|tojson` so a config value
  can't break out of the `<script>` tag.
- Rendered Markdown on the Documentation/Changelog pages is sanitized (scripts, event
  handlers and `javascript:` links stripped).
- The local/OpenAI-compatible LLM base URL is restricted to `http(s)` on both the CLI and
  web paths, closing an SSRF vector.
- The MCP server confines config/input/output paths to its working directory, drops the
  misleading unused `config` argument on `deepl_usage`, and keeps partial logs on
  unexpected errors instead of losing them.
- The web UI's upload session store is now bounded, with temp directories cleaned up on
  exit and pruned over time.
- `*config.json` is gitignored and dockerignored so local config variants can't be
  accidentally committed or baked into the Docker image.
- The Docker image now runs as a non-root user with its base image pinned by digest;
  third-party GitHub Actions are pinned to a commit SHA.

## [0.1.0] — 2026-07-11

Initial public release.

### Added

- DeepL-first translation of localization files: fills only missing/empty keys, preserves
  existing translations, removes obsolete keys.
- Placeholder safety: configurable placeholder pattern (`{{ }}`, `%s`, `{0}`, …) with
  integrity checks that catch changed tokens and corruption where a placeholder is glued
  to a word.
- Config-driven (`config.json`): `source_lang`, `output_languages`, `filename_overrides`,
  `formality`, `context`, `placeholder_pattern`, `glossary`, `file_format`, `model_type`.
- File formats: JSON, YAML, Java `.properties`, iOS `.strings`, Flutter `.arb`
  (metadata-preserving), Android `strings.xml` (incl. `<string-array>` / `<plurals>`), CSV.
- Unified CLI (`deepl-i18n`): `translate`, `check` (CI gate), `usage`, `local`, `compare`,
  `watch`, `glossary`. Flags include `--dry-run`, `--override`, `--backup`, `--lang`,
  `--file-format`, `--glossary`, `--model-type`, `--config`.
- Efficient batching: up to 50 texts per DeepL request, with per-key retry for corrupted
  placeholders. Per-run billed-character reporting.
- Glossary support (`doNotTranslate` + `terms`): native ephemeral DeepL glossaries and
  prompt injection for the local model.
- Local LLM translation via LM Studio; `compare` to diff local vs. DeepL.
- MCP server (`deepl-i18n-mcp`): `dry_run_estimate`, `check_integrity`, `deepl_usage`,
  `translate_missing`.
- API key from `DEEPL_API_KEY` env var or a `.env` file.
- Offline test suite (pytest) and CI on Python 3.10–3.13.

[Unreleased]: https://github.com/lancedelgardo/deepl-i18n/compare/v1.0.2...HEAD
[1.0.2]: https://github.com/lancedelgardo/deepl-i18n/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/lancedelgardo/deepl-i18n/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/lancedelgardo/deepl-i18n/compare/v0.1.0...v1.0.0
[0.1.0]: https://github.com/lancedelgardo/deepl-i18n/releases/tag/v0.1.0
