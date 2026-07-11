import re

from deepl_i18n.core import (
    check_placeholder_integrity,
    unmask_translated_placeholders,
    wrap_placeholders_with_tags,
)


def test_wrap_and_unmask_roundtrip():
    src = "Du hast {{count}} Cups & mehr"
    wrapped = wrap_placeholders_with_tags(src)
    assert "<x>{{count}}</x>" in wrapped
    assert "&amp;" in wrapped  # rohes & wurde XML-escaped
    assert unmask_translated_placeholders(wrapped) == src


def test_integrity_ok():
    assert check_placeholder_integrity("min {{v}} x", "min {{v}} y") is None


def test_integrity_changed_token():
    assert check_placeholder_integrity("a {{v1}} b", "a {{v2}} b") is not None


def test_integrity_missing_token():
    assert check_placeholder_integrity("a {{v}} b", "a b") is not None


def test_integrity_glued_token():
    # Platzhalter an Wort-Zeichen geklebt -> Korruption
    assert check_placeholder_integrity("a {{v}} b", "ax{{v}}yb") is not None


def test_integrity_source_already_glued_is_ok():
    # War die Quelle schon "geklebt", ist es kein neuer Fehler
    assert check_placeholder_integrity("x{{v}}y", "x{{v}}y") is None


def test_custom_pattern_printf():
    p = re.compile(r"%\d*\$?[sd@]")
    assert check_placeholder_integrity("%s cups", "%d cups", p) is not None
    assert check_placeholder_integrity("%s cups", "%s Becher", p) is None


def test_custom_pattern_messageformat():
    p = re.compile(r"\{\d+\}")
    assert check_placeholder_integrity("{0} cups", "{1} cups", p) is not None
    assert check_placeholder_integrity("{0} cups", "{0} Becher", p) is None
