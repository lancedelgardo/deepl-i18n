import pytest

from deepl_i18n import formats
from deepl_i18n.errors import ConfigError


def _roundtrip(tmp_path, fmt_name, filename, content, expected):
    fmt = formats.get_format_by_name(fmt_name)
    p = tmp_path / filename
    p.write_text(content, encoding="utf-8")
    loaded = fmt.load(str(p))
    assert loaded == expected
    out = tmp_path / ("out_" + filename)
    fmt.dump(loaded, str(out))
    assert fmt.load(str(out)) == loaded


def test_json_roundtrip(tmp_path):
    _roundtrip(
        tmp_path,
        "json",
        "en.json",
        '{"a": "Hi {{name}}", "nested": {"b": "Bye"}, "n": 5, "flag": true}',
        {"a": "Hi {{name}}", "nested": {"b": "Bye"}, "n": 5, "flag": True},
    )


def test_yaml_roundtrip(tmp_path):
    pytest.importorskip("ruamel.yaml")
    _roundtrip(
        tmp_path, "yaml", "en.yaml", "a: Hi {{name}}\nnested:\n  b: Bye\n", {"a": "Hi {{name}}", "nested": {"b": "Bye"}}
    )


def test_yaml_preserves_comments(tmp_path):
    pytest.importorskip("ruamel.yaml")
    fmt = formats.get_format_by_name("yaml")
    p = tmp_path / "de.yaml"
    p.write_text('# Menu\nhome: Startseite  # footer\nabout: ""\n', encoding="utf-8")
    # simuliert einen Uebersetzungslauf: 'about' wird gefuellt, 'home' bleibt
    fmt.dump({"home": "Startseite", "about": "Ueber uns"}, str(p), lang="DE")
    text = p.read_text(encoding="utf-8")
    assert "# Menu" in text  # Kommentar erhalten
    assert "# footer" in text  # Inline-Kommentar erhalten
    assert "Ueber uns" in text  # neue Uebersetzung
    assert fmt.load(str(p)) == {"home": "Startseite", "about": "Ueber uns"}


def test_properties_roundtrip(tmp_path):
    _roundtrip(
        tmp_path,
        "properties",
        "en.properties",
        "# comment\n! also\ngreeting = Hello {{name}}\ncolon : value\nmulti = one \\\n  two\nunicode = caf\\u00e9\n",
        {"greeting": "Hello {{name}}", "colon": "value", "multi": "one two", "unicode": "café"},
    )


def test_strings_roundtrip(tmp_path):
    _roundtrip(
        tmp_path,
        "strings",
        "en.strings",
        '/* header */\n"greeting" = "Hello {{name}}";\n// line comment\n"quote" = "say \\"hi\\"";\n',
        {"greeting": "Hello {{name}}", "quote": 'say "hi"'},
    )


def test_csv_roundtrip(tmp_path):
    # ueber dump->load, um Newline-Uebersetzung von write_text zu vermeiden
    fmt = formats.get_format_by_name("csv")
    data = {"a": "Hi, there", "b": "Line\nbreak", "c": "plain"}
    p = tmp_path / "en.csv"
    fmt.dump(data, str(p))
    assert fmt.load(str(p)) == data


def test_csv_skips_header(tmp_path):
    fmt = formats.get_format_by_name("csv")
    p = tmp_path / "en.csv"
    p.write_text("key,value\ngreeting,Hello\n", encoding="utf-8")
    assert fmt.load(str(p)) == {"greeting": "Hello"}


def test_arb_strips_metadata_on_load(tmp_path):
    arb = formats.get_format_by_name("arb")
    p = tmp_path / "en.arb"
    p.write_text('{"@@locale": "en", "greet": "Hi", "@greet": {"description": "x"}, "bye": "Bye"}', encoding="utf-8")
    assert arb.load(str(p)) == {"greet": "Hi", "bye": "Bye"}


def test_arb_dump_preserves_metadata(tmp_path):
    arb = formats.get_format_by_name("arb")
    p = tmp_path / "de.arb"
    # bestehende Zieldatei mit @@locale
    p.write_text('{"@@locale": "de", "greet": "Hallo"}', encoding="utf-8")
    arb.dump({"greet": "Hallo", "bye": "Tschuess"}, str(p))
    import json

    full = json.loads(p.read_text(encoding="utf-8"))
    assert full["@@locale"] == "de"  # Metadaten erhalten
    assert full["bye"] == "Tschuess"  # neue Uebersetzung
    assert "@greet" not in full  # keine Template-Metadaten geleakt


def test_android_string_and_translatable_false(tmp_path):
    xml = formats.get_format_by_name("android")
    p = tmp_path / "strings.xml"
    p.write_text(
        "<resources>"
        "<string name=\"hi\">Hello %1$s &amp; \\'x\\'</string>"
        '<string name="skip" translatable="false">y</string>'
        "</resources>",
        encoding="utf-8",
    )
    loaded = xml.load(str(p))
    assert loaded == {"hi": "Hello %1$s & 'x'"}  # skip ausgeschlossen, escapes dekodiert
    out = tmp_path / "out.xml"
    xml.dump(loaded, str(out))
    assert xml.load(str(out)) == loaded  # round-trip


def test_android_rejects_dtd_entities(tmp_path):
    # Schutz vor Entity-Expansion-DoS ("billion laughs"): DTD/Entities werden abgelehnt.
    xml = formats.get_format_by_name("android")
    p = tmp_path / "strings.xml"
    p.write_text(
        '<?xml version="1.0"?>'
        '<!DOCTYPE resources [<!ENTITY lol "lol">]>'
        '<resources><string name="a">&lol;</string></resources>',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        xml.load(str(p))


def test_arb_sets_locale_from_lang(tmp_path):
    import json

    arb = formats.get_format_by_name("arb")
    p = tmp_path / "de.arb"
    arb.dump({"greet": "Hallo"}, str(p), lang="DE")
    full = json.loads(p.read_text(encoding="utf-8"))
    assert full["@@locale"] == "de"  # Flutter erwartet @@locale in der Zieldatei
    assert full["greet"] == "Hallo"


def test_arb_locale_regional(tmp_path):
    import json

    arb = formats.get_format_by_name("arb")
    p = tmp_path / "pt.arb"
    # bestehende @@locale wird ueberschrieben, @key-Metadaten bleiben
    p.write_text('{"@@locale": "en", "@greet": {"description": "x"}, "greet": "old"}', encoding="utf-8")
    arb.dump({"greet": "Ola"}, str(p), lang="PT-PT")
    full = json.loads(p.read_text(encoding="utf-8"))
    assert full["@@locale"] == "pt_PT"
    assert full["greet"] == "Ola"
    assert "@greet" in full  # vorhandene Metadaten bleiben


def test_android_arrays_and_plurals(tmp_path):
    xml = formats.get_format_by_name("android")
    p = tmp_path / "strings.xml"
    p.write_text(
        "<resources>"
        '<string name="hi">Hi</string>'
        '<string-array name="days"><item>Mon</item><item>Tue</item></string-array>'
        '<plurals name="n"><item quantity="one">%d cup</item>'
        '<item quantity="other">%d cups</item></plurals>'
        "</resources>",
        encoding="utf-8",
    )
    loaded = xml.load(str(p))
    assert loaded == {"hi": "Hi", "days.0": "Mon", "days.1": "Tue", "n.one": "%d cup", "n.other": "%d cups"}
    out = tmp_path / "out.xml"
    xml.dump(loaded, str(out))
    assert xml.load(str(out)) == loaded


def test_detect_by_extension():
    fmt, ext = formats.detect("path/to/de.yaml")
    assert fmt.name == "yaml" and ext == "yaml"
    fmt, ext = formats.detect("path/to/de.strings")
    assert fmt.name == "strings" and ext == "strings"


def test_detect_override_no_extension():
    fmt, ext = formats.detect("noext", override="properties")
    assert fmt.name == "properties" and ext == "properties"


def test_detect_unknown_extension_raises():
    with pytest.raises(ConfigError):
        formats.detect("de.xyz")


def test_get_format_unknown_raises():
    with pytest.raises(ConfigError):
        formats.get_format_by_name("bogus")


def test_strings_backslash_before_n_roundtrip(tmp_path):
    # Regression F1: ein literaler Backslash direkt vor 'n'/'t' darf beim Zuruecklesen
    # NICHT in einen echten Zeilenumbruch/Tab umschlagen. Frueher zerstoerte das die
    # Werte, die das Tool selbst geschrieben hatte.
    fmt = formats.get_format_by_name("strings")
    data = {"path": r"C:\new\tab", "ok": "plain"}
    p = tmp_path / "en.strings"
    fmt.dump(data, str(p))
    assert fmt.load(str(p)) == data


def test_json_non_dict_root_raises(tmp_path):
    # Regression F2: ein Top-Level-Array/Skalar ist kein gueltiges i18n-Objekt.
    fmt = formats.get_format_by_name("json")
    p = tmp_path / "en.json"
    p.write_text('["a", "b"]', encoding="utf-8")
    with pytest.raises(ConfigError):
        fmt.load(str(p))


def test_arb_non_dict_root_raises(tmp_path):
    # Regression F2: frueher AttributeError statt sauberer ConfigError.
    fmt = formats.get_format_by_name("arb")
    p = tmp_path / "en.arb"
    p.write_text("42", encoding="utf-8")
    with pytest.raises(ConfigError):
        fmt.load(str(p))


def test_json_deeply_nested_raises_configerror(tmp_path):
    # Regression F5: tiefe Verschachtelung -> sauberer ConfigError statt RecursionError-Absturz.
    fmt = formats.get_format_by_name("json")
    p = tmp_path / "en.json"
    p.write_text("[" * 5000 + "]" * 5000, encoding="utf-8")
    with pytest.raises(ConfigError):
        fmt.load(str(p))


def test_properties_key_with_leading_comment_char_roundtrip(tmp_path):
    # Regression F3: ein Key, der mit # oder ! beginnt, darf beim Reload nicht als
    # Kommentar verschwinden — er wird beim Dump escaped.
    fmt = formats.get_format_by_name("properties")
    data = {"#hash": "one", "!bang": "two", "normal": "three"}
    p = tmp_path / "en.properties"
    fmt.dump(data, str(p))
    assert fmt.load(str(p)) == data
