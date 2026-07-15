"""Erlaubt `python -m deepl_i18n ...` und dient als Einstieg fuer das Standalone-Binary."""

from deepl_i18n.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
