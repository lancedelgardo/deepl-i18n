"""Gemeinsame Fehlerklasse — separat, damit core und formats sie ohne
Zirkular-Import teilen koennen."""


class ConfigError(Exception):
    """Fehler in Nutzer-Config/-Daten — vom CLI in eine saubere Meldung uebersetzt."""
