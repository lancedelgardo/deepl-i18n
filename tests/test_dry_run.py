"""Dry-Run muss komplett ohne API-Key funktionieren — offline."""

import json

import deepl_i18n.core as core
from deepl_i18n.core import build_settings, run


def _boom():
    raise AssertionError("load_api_key darf im Dry-Run NICHT aufgerufen werden")


def test_dry_run_needs_no_api_key(tmp_path, monkeypatch, capsys):
    (tmp_path / "en.json").write_text(json.dumps({"a": "Hi", "b": "Bye", "c": "See you"}), encoding="utf-8")
    (tmp_path / "de.json").write_text(json.dumps({"a": "Hallo"}), encoding="utf-8")
    settings = build_settings({"source_lang": "EN", "output_languages": ["DE"]})

    # Wenn der Dry-Run irgendwo den Key/Translator anfasst, schlaegt das hier fehl.
    monkeypatch.setattr(core, "load_api_key", _boom)

    rc = run(str(tmp_path / "en.json"), str(tmp_path), settings, dry_run=True)
    out = capsys.readouterr().out

    assert rc == 0
    assert "DRY RUN" in out
    assert "Missing keys:     2" in out  # b, c fehlen in de.json
    assert "Fits the free tier" in out


def test_dry_run_override_counts_all_keys(tmp_path, monkeypatch, capsys):
    (tmp_path / "en.json").write_text(json.dumps({"a": "Hi", "b": "Bye"}), encoding="utf-8")
    (tmp_path / "de.json").write_text(json.dumps({"a": "Hallo", "b": "Tschuess"}), encoding="utf-8")
    settings = build_settings({"source_lang": "EN", "output_languages": ["DE"]})
    monkeypatch.setattr(core, "load_api_key", _boom)

    # ohne override: nichts zu tun
    rc = run(str(tmp_path / "en.json"), str(tmp_path), settings, dry_run=True)
    assert "Missing keys:     0" in capsys.readouterr().out
    assert rc == 0

    # mit override: alle 2 Keys
    run(str(tmp_path / "en.json"), str(tmp_path), settings, dry_run=True, override=True)
    assert "Missing keys:     2" in capsys.readouterr().out
