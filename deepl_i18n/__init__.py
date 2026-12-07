"""deepl-i18n — DeepL-first translation of JSON localization files."""

__version__ = "1.0.1"

from .core import (
    ConfigError,
    Settings,
    build_glossary_entries,
    build_settings,
    check_translations,
    estimate,
    get_target,
    get_usage_info,
    load_config,
    load_glossary_file,
    run,
    translate_target,
)

__all__ = [
    "ConfigError",
    "Settings",
    "build_glossary_entries",
    "build_settings",
    "check_translations",
    "estimate",
    "get_target",
    "get_usage_info",
    "load_config",
    "load_glossary_file",
    "run",
    "translate_target",
    "__version__",
]
