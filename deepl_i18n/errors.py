"""Gemeinsame Fehlerklassen — separat, damit core und formats sie ohne
Zirkular-Import teilen koennen."""


class ConfigError(Exception):
    """Fehler in Nutzer-Config/-Daten — vom CLI in eine saubere Meldung uebersetzt."""


class ApiError(Exception):
    """Ein API-Problem, bei dem JEDER weitere Request identisch scheitern wuerde:
    Kontingent leer, Key ungueltig, Verbindung weg, Rate-Limit dauerhaft.

    Solche Fehler duerfen nicht wie ein transienter Aussetzer behandelt werden — sonst
    feuert der Einzel-Key-Fallback fuer jeden Batch 50 weitere zum Scheitern verurteilte
    Requests, und das fuer jede Sprache erneut. Wer ihn faengt, bricht ab.

    partial: die bis zum Abbruch bereits uebersetzten Keys (full_key -> Text). Sie sind
    bezahlt und werden vom Aufrufer noch geschrieben, bevor er abbricht.
    """

    def __init__(self, message, partial=None):
        super().__init__(message)
        self.partial = partial or {}
