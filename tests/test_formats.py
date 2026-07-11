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
    _roundtrip(tmp_path, "json", "en.json",
               '{"a": "Hi {{name}}", "nested": {"b": "Bye"}, "n": 5, "flag": true}',
               {"a": "Hi {{name}}", "nested": {"b": "Bye"}, "n": 5, "flag": True})


def test_yaml_roundtrip(tmp_path):
    pytest.importorskip("yaml")
    _roundtrip(tmp_path, "yaml", "en.yaml",
               "a: Hi {{name}}\nnested:\n  b: Bye\n",
               {"a": "Hi {{name}}", "nested": {"b": "Bye"}})


def test_properties_roundtrip(tmp_path):
    _roundtrip(tmp_path, "properties", "en.properties",
               "# comment\n! also\ngreeting = Hello {{name}}\ncolon : value\n"
               "multi = one \\\n  two\nunicode = caf\\u00e9\n",
               {"greeting": "Hello {{name}}", "colon": "value",
                "multi": "one two", "unicode": "café"})


def test_strings_roundtrip(tmp_path):
    _roundtrip(tmp_path, "strings", "en.strings",
               '/* header */\n"greeting" = "Hello {{name}}";\n'
               '// line comment\n"quote" = "say \\"hi\\"";\n',
               {"greeting": "Hello {{name}}", "quote": 'say "hi"'})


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
    p.write_text('{"@@locale": "en", "greet": "Hi", "@greet": {"description": "x"}, "bye": "Bye"}',
                 encoding="utf-8")
    assert arb.load(str(p)) == {"greet": "Hi", "bye": "Bye"}


def test_arb_dump_preserves_metadata(tmp_path):
    arb = formats.get_format_by_name("arb")
    p = tmp_path / "de.arb"
    # bestehende Zieldatei mit @@locale
    p.write_text('{"@@locale": "de", "greet": "Hallo"}', encoding="utf-8")
    arb.dump({"greet": "Hallo", "bye": "Tschuess"}, str(p))
    import json
    full = json.loads(p.read_text(encoding="utf-8"))
    assert full["@@locale"] == "de"       # Metadaten erhalten
    assert full["bye"] == "Tschuess"      # neue Uebersetzung
    assert "@greet" not in full           # keine Template-Metadaten geleakt


def test_android_string_and_translatable_false(tmp_path):
    xml = formats.get_format_by_name("android")
    p = tmp_path / "strings.xml"
    p.write_text('<resources>'
                 '<string name="hi">Hello %1$s &amp; \\\'x\\\'</string>'
                 '<string name="skip" translatable="false">y</string>'
                 '</resources>', encoding="utf-8")
    loaded = xml.load(str(p))
    assert loaded == {"hi": "Hello %1$s & 'x'"}   # skip ausgeschlossen, escapes dekodiert
    out = tmp_path / "out.xml"
    xml.dump(loaded, str(out))
    assert xml.load(str(out)) == loaded            # round-trip


def test_android_arrays_and_plurals(tmp_path):
    xml = formats.get_format_by_name("android")
    p = tmp_path / "strings.xml"
    p.write_text('<resources>'
                 '<string name="hi">Hi</string>'
                 '<string-array name="days"><item>Mon</item><item>Tue</item></string-array>'
                 '<plurals name="n"><item quantity="one">%d cup</item>'
                 '<item quantity="other">%d cups</item></plurals>'
                 '</resources>', encoding="utf-8")
    loaded = xml.load(str(p))
    assert loaded == {"hi": "Hi", "days.0": "Mon", "days.1": "Tue",
                      "n.one": "%d cup", "n.other": "%d cups"}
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
