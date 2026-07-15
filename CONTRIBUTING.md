# Contributing

Thanks for your interest in improving deepl-i18n!

## Development setup

The project is locked with [uv](https://docs.astral.sh/uv/) (`uv.lock` pins exact,
reproducible versions — the same set CI uses). Recommended:

```bash
uv sync --extra dev            # creates .venv with the package + pytest + all backends
```

Prefer plain pip? That still works (it resolves fresh instead of from the lock):

```bash
python -m venv venv
./venv/Scripts/activate        # Windows
# source venv/bin/activate     # macOS/Linux
pip install -e .[dev]
```

## Linting & tests

```bash
uv run --frozen --extra dev ruff check .           # lint  (or: ruff check .)
uv run --frozen --extra dev ruff format .          # auto-format
uv run --frozen --extra dev pytest -q              # tests (or: pytest -q)
```

CI runs `ruff check`, `ruff format --check` and `pytest` (Python 3.10–3.13) through uv
against `uv.lock`. Optionally enable the git hooks with
`pip install pre-commit && pre-commit install`.

When you change dependencies in `pyproject.toml`, refresh the lock with `uv lock` and
commit `uv.lock` in the same PR.

The test suite is **fully offline** — it never calls the DeepL API or a local model, so
it costs no quota and needs no API key. Please keep it that way: put network-dependent
logic behind small functions and test them with fakes (see `tests/test_batch.py` and
`tests/test_mcp_tools.py`).

## Guidelines

- Keep the only hard runtime dependency `deepl`. Extra features go behind optional extras
  (`[yaml]`, `[mcp]`) and lazy imports.
- Add or update tests for any behaviour change; CI runs `pytest` on Python 3.10–3.13.
- Match the existing style (plain `argparse`, small pure functions, clear error messages
  via `ConfigError`).
- Never commit secrets or machine-specific files — `.env`, `apikey.txt`, `config.json`
  and `.claude/` are git-ignored on purpose.
- New file formats implement the `Format` interface in `deepl_i18n/formats.py` and come
  with a round-trip test.

## Reporting bugs / ideas

Open an issue with a minimal example (a small source file + the command you ran + what you
expected). For placeholder or format issues, include a snippet of the input and output.
