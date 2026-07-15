"""Batch-Uebersetzung mit einem Fake-Translator — komplett offline, kein DeepL."""

from deepl_i18n.core import DEEPL_BATCH_SIZE, build_settings, translate_missing_batched


class _FakeResult:
    def __init__(self, text, billed):
        self.text = text
        self.billed_characters = billed
        self.detected_source_lang = "DE"


class IdentityTranslator:
    """Echot den (maskierten) Text zurueck -> Platzhalter bleiben erhalten."""

    def __init__(self):
        self.list_calls = 0
        self.single_calls = 0

    def translate_text(self, text, **kwargs):
        if isinstance(text, list):
            self.list_calls += 1
            return [_FakeResult(t, len(t)) for t in text]
        self.single_calls += 1
        return _FakeResult(text, len(text))


class CorruptOnBatchTranslator:
    """Beschaedigt Platzhalter im Batch (klebt sie an), liefert aber beim
    Einzel-Retry sauberes Ergebnis."""

    def __init__(self):
        self.single_calls = 0

    def translate_text(self, text, **kwargs):
        if isinstance(text, list):
            return [_FakeResult(t.replace("<x>", "x").replace("</x>", "y"), len(t)) for t in text]
        self.single_calls += 1
        return _FakeResult(text, len(text))


def _settings():
    return build_settings({"source_lang": "DE", "output_languages": ["EN-US"]})


def test_identity_preserves_placeholders_and_billing():
    t = IdentityTranslator()
    stats = {"billed": 0}
    missing = [("a", "Hallo {{n}}"), ("b", "Danke")]
    res = translate_missing_batched(t, "EN-US", missing, True, _settings(), stats=stats)
    assert res["a"] == "Hallo {{n}}"
    assert res["b"] == "Danke"
    assert stats["billed"] > 0
    assert t.list_calls == 1  # ein Request fuer beide Keys


def test_chunking_respects_batch_size():
    t = IdentityTranslator()
    missing = [(str(i), f"text {i}") for i in range(DEEPL_BATCH_SIZE * 2 + 5)]
    res = translate_missing_batched(t, "EN-US", missing, True, _settings())
    assert len(res) == len(missing)
    assert t.list_calls == 3  # 50 + 50 + 5


def test_batch_corruption_triggers_single_retry():
    t = CorruptOnBatchTranslator()
    warnings = []
    missing = [("a", "Hallo {{n}}")]
    res = translate_missing_batched(t, "EN-US", missing, True, _settings(), warnings=warnings)
    assert res["a"] == "Hallo {{n}}"  # Einzel-Retry hat repariert
    assert t.single_calls == 1
    assert warnings == []


def test_key_without_placeholder_not_retried():
    t = CorruptOnBatchTranslator()
    missing = [("a", "Danke")]  # kein Platzhalter -> keine Korruption -> kein Retry
    res = translate_missing_batched(t, "EN-US", missing, True, _settings())
    assert res["a"] == "Danke"
    assert t.single_calls == 0


def test_duplicate_source_text_translated_once():
    # Gleiche Quelltexte werden nur einmal uebersetzt (Translation-Memory pro Lauf)
    t = IdentityTranslator()
    stats = {"billed": 0}
    missing = [("a", "OK"), ("b", "OK"), ("c", "Cancel")]
    res = translate_missing_batched(t, "EN-US", missing, True, _settings(), stats=stats)
    assert res == {"a": "OK", "b": "OK", "c": "Cancel"}
    assert t.list_calls == 1
    # "OK" nur EINMAL abgerechnet: len("OK") + len("Cancel"), nicht 3x
    assert stats["billed"] == len("OK") + len("Cancel")


def test_duplicate_corruption_retries_once_for_all_keys():
    # Ein beschaedigter, geteilter Quelltext wird nur EINMAL einzeln nachuebersetzt
    t = CorruptOnBatchTranslator()
    missing = [("a", "Hi {{n}}"), ("b", "Hi {{n}}")]
    res = translate_missing_batched(t, "EN-US", missing, True, _settings())
    assert res == {"a": "Hi {{n}}", "b": "Hi {{n}}"}
    assert t.single_calls == 1
