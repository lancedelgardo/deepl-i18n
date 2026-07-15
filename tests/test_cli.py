"""CLI --json-Ausgabe und rich-Ausgabepfade — offline."""

import json
import sys

import deepl_i18n.console as console
from deepl_i18n import cli


def _config(tmp_path):
    (tmp_path / "en.json").write_text('{"a": "Hi", "b": "Bye"}', encoding="utf-8")
    (tmp_path / "de.json").write_text('{"a": "Hallo"}', encoding="utf-8")
    cfg = {
        "source_lang": "EN",
        "output_languages": ["DE"],
        "targets": {"app": {"input_path": str(tmp_path / "en.json"), "output_dir": str(tmp_path)}},
    }
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    return str(p)


def test_double_clicked_binary_starts_the_ui(monkeypatch):
    # Doppelklick = Binary ohne Argumente. Das soll die UI hochfahren, nicht mit einer
    # argparse-Fehlermeldung im kurz aufblitzenden Konsolenfenster sterben.
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    called = {}

    def fake_serve(args):
        called["cmd"] = args.command

    monkeypatch.setitem(cli._COMMANDS, "serve", fake_serve)
    rc = cli.main([])
    assert called.get("cmd") == "serve"
    assert rc == 0


def test_no_args_without_binary_still_shows_usage(monkeypatch, capsys):
    # In der pip-CLI (nicht frozen) bleibt das uebliche Verhalten: ohne Befehl -> Fehler.
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    try:
        cli.main([])
    except SystemExit as e:
        assert e.code == 2  # argparse "required subcommand" fehlt
    else:
        raise AssertionError("expected argparse to exit")


def test_check_json(tmp_path, capsys):
    cfg = _config(tmp_path)
    rc = cli.main(["--config", cfg, "check", "app", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False
    assert any("missing/empty" in i for i in data["issues"])
    assert rc == 1


def test_translate_dryrun_json(tmp_path, capsys):
    cfg = _config(tmp_path)
    rc = cli.main(["--config", cfg, "translate", "app", "--dry-run", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["total_missing_keys"] == 1  # nur 'b' fehlt
    assert data["fits_free_tier"] is True
    assert rc == 0


def test_python_m_entrypoint():
    import subprocess
    import sys

    r = subprocess.run([sys.executable, "-m", "deepl_i18n", "--version"], capture_output=True, text=True)
    assert r.returncode == 0
    assert "deepl-i18n" in r.stdout


def test_target_completer(tmp_path):
    import argparse

    cfg = _config(tmp_path)
    ns = argparse.Namespace(config=cfg)
    assert cli._target_completer("", ns) == ["app"]
    assert cli._target_completer("a", ns) == ["app"]
    assert cli._target_completer("z", ns) == []


def test_rich_output_paths_smoke(monkeypatch):
    # Erzwingt den rich-Pfad (Tests laufen sonst non-tty -> plain) und prueft, dass er nicht crasht.
    monkeypatch.setattr(console, "USE_RICH", True)
    console.msg("hallo", "success")
    console.print_table(["Sprache", "Keys"], [("DE", 2), ("FR", 0)], title="Test")
    with console.Progress("seq") as prog:
        with prog.bar("DE", 2) as bar:
            bar.advance()
            bar.advance()
    with console.Progress("parallel") as prog:
        with prog.bar("FR", 1) as bar:
            bar.advance()
