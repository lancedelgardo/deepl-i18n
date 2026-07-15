"""Datei-Format-Abstraktion.

Jedes Format laedt eine Lokalisierungsdatei in ein dict und schreibt es zurueck.
JSON und YAML sind verschachtelt (dict-in-dict, Nicht-String-Werte bleiben erhalten);
`.properties` (Java) und `.strings` (iOS) sind flach (nur String-Werte). Die
uebrige Pipeline arbeitet unveraendert auf diesem dict.
"""

import csv
import json
import os
import re
import xml.etree.ElementTree as ET

from .errors import ConfigError


class Format:
    name = ""
    extensions = ()

    def load(self, path):
        raise NotImplementedError

    def dump(self, data, path, lang=None):
        raise NotImplementedError


class JsonFormat(Format):
    name = "json"
    extensions = ("json",)

    def load(self, path):
        with open(path, encoding="utf-8") as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError as e:
                raise ConfigError(f"Invalid JSON ({path}): {e}")
            except RecursionError:
                # Tief verschachteltes JSON (z.B. [[[[...]]]]) als sauberer Fehler,
                # nicht als ungefangener Absturz — sonst ist es ein DoS-Vektor.
                raise ConfigError(f"JSON is nested too deeply ({path}).")
        if not isinstance(data, dict):
            raise ConfigError(f"JSON file is not an object (key->value): {path}")
        return data

    def dump(self, data, path, lang=None):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)


def _yaml_merge(target, data):
    """Aktualisiert `target` (ruamel CommentedMap) in-place aus `data`, erhaelt dabei
    Kommentare: vorhandene Keys werden aktualisiert (rekursiv bei Mappings), neue
    hinzugefuegt, nicht mehr vorhandene entfernt."""
    for key in [k for k in target if k not in data]:
        del target[key]
    for key, value in data.items():
        if isinstance(value, dict):
            if not isinstance(target.get(key), dict):
                target[key] = {}
            _yaml_merge(target[key], value)
        else:
            target[key] = value


class YamlFormat(Format):
    """YAML — verschachtelt. Nutzt ruamel.yaml im Round-Trip-Modus, damit beim Schreiben
    die Kommentare/Formatierung der Zieldatei erhalten bleiben."""

    name = "yaml"
    extensions = ("yaml", "yml")

    def _yaml(self):
        try:
            from ruamel.yaml import YAML
        except ImportError:
            raise ConfigError(
                "YAML support is missing. Install it with: pip install deepl-i18n[yaml]  (or pip install ruamel.yaml)"
            )
        yaml = YAML()  # Default = Round-Trip (erhaelt Kommentare)
        yaml.preserve_quotes = True
        yaml.width = 4096  # keine automatischen Zeilenumbrueche in langen Werten
        return yaml

    def load(self, path):
        yaml = self._yaml()
        with open(path, encoding="utf-8") as f:
            try:
                data = yaml.load(f)
            except Exception as e:
                raise ConfigError(f"Invalid YAML ({path}): {e}")
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ConfigError(f"YAML file is not a mapping (key->value): {path}")
        return data

    def dump(self, data, path, lang=None):
        yaml = self._yaml()
        # Bestehende Zieldatei neu einlesen und Werte hineinmergen -> Kommentare bleiben
        target = None
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    target = yaml.load(f)
            except Exception:
                target = None
        if isinstance(target, dict):
            _yaml_merge(target, data)
            out = target
        else:
            out = data  # frische Datei -> keine Kommentare zu erhalten
        with open(path, "w", encoding="utf-8") as f:
            yaml.dump(out, f)


# --- Flache Text-Formate -----------------------------------------------------

_PROP_ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "f": "\f"}


def _unescape_properties(text):
    out = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt == "u" and i + 5 < len(text) + 1 and len(text) >= i + 6:
                try:
                    out.append(chr(int(text[i + 2 : i + 6], 16)))
                    i += 6
                    continue
                except ValueError:
                    pass
            out.append(_PROP_ESCAPES.get(nxt, nxt))
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _escape_properties_value(text):
    out = []
    for c in text:
        if c == "\\":
            out.append("\\\\")
        elif c == "\n":
            out.append("\\n")
        elif c == "\r":
            out.append("\\r")
        elif c == "\t":
            out.append("\\t")
        else:
            out.append(c)
    return "".join(out)


def _escape_properties_key(text):
    out = []
    for idx, c in enumerate(text):
        if c in "=: \t\\":
            out.append("\\" + (c if c not in "\t" else "t"))
        elif c == "\n":
            out.append("\\n")
        elif c in "#!" and idx == 0:
            # Fuehrendes # / ! escapen, sonst liest der Loader die Zeile als Kommentar
            # und der Key geht beim Reload verloren.
            out.append("\\" + c)
        else:
            out.append(c)
    return "".join(out)


class PropertiesFormat(Format):
    """Java .properties — flach. Unterstuetzt Kommentare (# !), = : und Whitespace
    als Trenner sowie Zeilenfortsetzung mit abschliessendem Backslash."""

    name = "properties"
    extensions = ("properties",)

    def load(self, path):
        with open(path, encoding="utf-8") as f:
            raw_lines = f.read().split("\n")

        # Logische Zeilen zusammensetzen (Backslash am Zeilenende = Fortsetzung)
        logical = []
        buf = None
        for line in raw_lines:
            if buf is not None:
                buf += line.lstrip()
            else:
                stripped = line.lstrip()
                if not stripped or stripped[0] in "#!":
                    continue
                buf = line
            # Ungerade Anzahl abschliessender Backslashes -> Fortsetzung
            trailing = len(buf) - len(buf.rstrip("\\"))
            if trailing % 2 == 1:
                buf = buf[:-1]
            else:
                logical.append(buf)
                buf = None
        if buf is not None:
            logical.append(buf)

        result = {}
        for entry in logical:
            key, value = self._split_entry(entry)
            if key:
                result[_unescape_properties(key)] = _unescape_properties(value)
        return result

    @staticmethod
    def _split_entry(entry):
        entry = entry.lstrip()
        # ersten UN-escapten Trenner (= oder :) finden; sonst erstes Whitespace
        i = 0
        sep_index = -1
        while i < len(entry):
            c = entry[i]
            if c == "\\":
                i += 2
                continue
            if c in "=:":
                sep_index = i
                break
            if c in " \t" and sep_index == -1:
                # Whitespace-Trenner nur, wenn kein = / : folgt
                j = i
                while j < len(entry) and entry[j] in " \t":
                    j += 1
                if j < len(entry) and entry[j] in "=:":
                    i = j
                    continue
                sep_index = i
                break
            i += 1
        if sep_index == -1:
            return entry.strip(), ""
        key = entry[:sep_index].strip()
        value = entry[sep_index + 1 :].lstrip() if entry[sep_index] in "=:" else entry[sep_index:].lstrip()
        return key, value

    def dump(self, data, path, lang=None):
        lines = [f"{_escape_properties_key(k)}={_escape_properties_value(v)}" for k, v in data.items()]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + ("\n" if lines else ""))


_STRINGS_ENTRY = re.compile(r'"((?:[^"\\]|\\.)*)"\s*=\s*"((?:[^"\\]|\\.)*)"\s*;')
_STRINGS_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)


_STRINGS_UNESCAPE = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}


def _unescape_strings(text):
    # Zeichenweise, NICHT per verketteter .replace(): sonst wird ein escaptes Backslash
    # (`\\`) falsch dekodiert, wenn direkt ein n/t folgt (`\\n` -> Backslash + echter
    # Zeilenumbruch statt Backslash + "n"). Das korrumpierte Werte, die das Tool selbst
    # geschrieben hatte.
    out = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            out.append(_STRINGS_UNESCAPE.get(nxt, nxt))
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _escape_strings(text):
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")


class StringsFormat(Format):
    """iOS .strings — flach. Format: \"key\" = \"value\";  mit /* */ und // Kommentaren."""

    name = "strings"
    extensions = ("strings",)

    def load(self, path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        text = _STRINGS_BLOCK_COMMENT.sub("", text)
        # ganze Zeilen-Kommentare entfernen
        text = "\n".join(ln for ln in text.split("\n") if not ln.lstrip().startswith("//"))
        result = {}
        for key, value in _STRINGS_ENTRY.findall(text):
            result[_unescape_strings(key)] = _unescape_strings(value)
        return result

    def dump(self, data, path, lang=None):
        lines = [f'"{_escape_strings(k)}" = "{_escape_strings(v)}";' for k, v in data.items()]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + ("\n" if lines else ""))


def _arb_locale(lang):
    """Sprachcode -> Flutter-Locale: DE -> 'de', PT-PT -> 'pt_PT', EN-US -> 'en_US'."""
    parts = lang.split("-")
    if len(parts) == 2:
        return f"{parts[0].lower()}_{parts[1].upper()}"
    return lang.lower()


class ArbFormat(Format):
    """Flutter .arb — JSON, aber @-praefixierte Eintraege (@@locale, @key-Metadaten)
    werden NICHT uebersetzt. Beim Schreiben bleiben vorhandene Metadaten der Zieldatei
    erhalten (re-read + merge) und @@locale wird auf die Zielsprache gesetzt."""

    name = "arb"
    extensions = ("arb",)

    def load(self, path):
        with open(path, encoding="utf-8") as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError as e:
                raise ConfigError(f"Invalid ARB/JSON ({path}): {e}")
        if not isinstance(data, dict):
            raise ConfigError(f"ARB file is not an object (key->value): {path}")
        # Nur uebersetzbare Keys (kein @@locale, keine @key-Metadaten)
        return {k: v for k, v in data.items() if not k.startswith("@")}

    def dump(self, data, path, lang=None):
        preserved = {}
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    existing = json.load(f)
                preserved = {k: v for k, v in existing.items() if k.startswith("@")}
            except (json.JSONDecodeError, OSError):
                preserved = {}
        merged = dict(data)  # uebersetzte Keys (obsolete sind bereits raus)
        merged.update(preserved)  # @@locale + @key-Metadaten der Zieldatei erhalten
        # Flutter erwartet @@locale in der Zieldatei -> aus der Zielsprache setzen
        # (z.B. DE -> "de", PT-PT -> "pt_PT"). Vorhandenes @@locale wird ueberschrieben.
        if lang:
            merged["@@locale"] = _arb_locale(lang)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)


class CsvFormat(Format):
    """CSV — flach, Spalten key,value. Optionale Kopfzeile 'key,value' wird erkannt."""

    name = "csv"
    extensions = ("csv",)

    def load(self, path):
        result = {}
        with open(path, encoding="utf-8", newline="") as f:
            for i, row in enumerate(csv.reader(f)):
                if not row:
                    continue
                key = row[0]
                value = row[1] if len(row) > 1 else ""
                if i == 0 and key.lower() == "key" and value.lower() in ("value", "translation", "text"):
                    continue  # Kopfzeile ueberspringen
                result[key] = value
        return result

    def dump(self, data, path, lang=None):
        with open(path, "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["key", "value"])
            for k, v in data.items():
                writer.writerow([k, v])


_ANDROID_UNESCAPE = {"n": "\n", "t": "\t", "'": "'", '"': '"', "\\": "\\", "@": "@", "?": "?"}


def _android_unescape(text):
    # Ganz in Anfuehrungszeichen? -> Whitespace-Schutz, Quotes entfernen
    if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
        text = text[1:-1]
    out = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text):
            out.append(_ANDROID_UNESCAPE.get(text[i + 1], text[i + 1]))
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _android_escape(text):
    out = []
    for c in text:
        if c == "\\":
            out.append("\\\\")
        elif c == "'":
            out.append("\\'")
        elif c == '"':
            out.append('\\"')
        elif c == "\n":
            out.append("\\n")
        elif c == "\t":
            out.append("\\t")
        elif c == "&":
            out.append("&amp;")
        elif c == "<":
            out.append("&lt;")
        elif c == ">":
            out.append("&gt;")
        else:
            out.append(c)
    return "".join(out)


def _xml_attr(text):
    """Escaped einen XML-Attributwert (fuer name="..."). Android-Namen enthalten die
    Zeichen normalerweise nicht, aber bei erzwungenem Format/fremden Keys robust bleiben."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")


_PLURAL_QUANTITIES = ("zero", "one", "two", "few", "many", "other")


class AndroidXmlFormat(Format):
    """Android strings.xml — flach. Unterstuetzt <string>, <string-array> (Items als
    name.0, name.1, ...) und <plurals> (name.one, name.other, ...). Respektiert
    translatable="false". Android-Namen enthalten nie '.', daher kollisionsfrei."""

    name = "android"
    extensions = ("xml",)

    def load(self, path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        # DTD/Entity-Deklarationen ablehnen -> schuetzt vor Entity-Expansion-DoS
        # ("billion laughs"). Android strings.xml braucht keine DTD.
        if "<!DOCTYPE" in text or "<!ENTITY" in text:
            raise ConfigError(f"XML with DTD/entities is rejected for security reasons: {path}")
        try:
            root = ET.fromstring(text)
        except ET.ParseError as e:
            raise ConfigError(f"Invalid XML ({path}): {e}")
        result = {}
        for el in root.findall("string"):
            name = el.get("name")
            if name and el.get("translatable", "true").lower() != "false":
                result[name] = _android_unescape(el.text or "")
        for el in root.findall("string-array"):
            name = el.get("name")
            if not name or el.get("translatable", "true").lower() == "false":
                continue
            for i, item in enumerate(el.findall("item")):
                result[f"{name}.{i}"] = _android_unescape(item.text or "")
        for el in root.findall("plurals"):
            name = el.get("name")
            if not name or el.get("translatable", "true").lower() == "false":
                continue
            for item in el.findall("item"):
                q = item.get("quantity")
                if q:
                    result[f"{name}.{q}"] = _android_unescape(item.text or "")
        return result

    def dump(self, data, path, lang=None):
        arrays = {}  # name -> {index: value}
        plurals = {}  # name -> {quantity: value}
        order = []  # (kind, name) in Reihenfolge des ersten Auftretens
        for k, v in data.items():
            name, _, suffix = k.partition(".")
            if suffix.isdigit():
                if name not in arrays:
                    arrays[name] = {}
                    order.append(("array", name))
                arrays[name][int(suffix)] = v
            elif suffix in _PLURAL_QUANTITIES:
                if name not in plurals:
                    plurals[name] = {}
                    order.append(("plural", name))
                plurals[name][suffix] = v
            else:
                order.append(("string", k))

        lines = ['<?xml version="1.0" encoding="utf-8"?>', "<resources>"]
        for kind, name in order:
            if kind == "string":
                lines.append(f'    <string name="{_xml_attr(name)}">{_android_escape(data[name])}</string>')
            elif kind == "array":
                lines.append(f'    <string-array name="{_xml_attr(name)}">')
                for idx in sorted(arrays[name]):
                    lines.append(f"        <item>{_android_escape(arrays[name][idx])}</item>")
                lines.append("    </string-array>")
            else:  # plural
                lines.append(f'    <plurals name="{_xml_attr(name)}">')
                for q in _PLURAL_QUANTITIES:
                    if q in plurals[name]:
                        lines.append(f'        <item quantity="{q}">{_android_escape(plurals[name][q])}</item>')
                lines.append("    </plurals>")
        lines.append("</resources>")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


_INSTANCES = [
    JsonFormat(),
    YamlFormat(),
    PropertiesFormat(),
    StringsFormat(),
    ArbFormat(),
    CsvFormat(),
    AndroidXmlFormat(),
]
_BY_EXT = {ext: fmt for fmt in _INSTANCES for ext in fmt.extensions}
_BY_NAME = {fmt.name: fmt for fmt in _INSTANCES}


def available_formats():
    return sorted(_BY_NAME)


def get_format_by_name(name):
    name = name.lower().lstrip(".")
    fmt = _BY_NAME.get(name) or _BY_EXT.get(name)
    if not fmt:
        raise ConfigError(f"Unknown format: {name}. Available: {', '.join(available_formats())}")
    return fmt


def detect(path, override=None):
    """Liefert (Format, Dateiendung-ohne-Punkt). override ist ein Format-Name/-Endung
    aus config 'file_format' bzw. --file-format."""
    ext = os.path.splitext(path)[1].lstrip(".").lower()
    if override:
        fmt = get_format_by_name(override)
        return fmt, (ext or fmt.extensions[0])
    fmt = _BY_EXT.get(ext)
    if not fmt:
        raise ConfigError(
            f"Unknown format for '.{ext}'. Use --file-format or a supported extension ({', '.join(sorted(_BY_EXT))})."
        )
    return fmt, ext
