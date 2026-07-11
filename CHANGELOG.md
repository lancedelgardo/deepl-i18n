# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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

[Unreleased]: https://github.com/lancedelgardo/deepl-i18n/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/lancedelgardo/deepl-i18n/releases/tag/v0.1.0
