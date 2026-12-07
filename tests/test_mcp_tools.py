"""Tests fuer die MCP-Tool-Funktionen + estimate() — komplett offline.
Importiert deepl_i18n.mcp_server (FastMCP wird erst in build_server() importiert,
daher kein mcp-SDK noetig)."""

import asyncio
import json

import pytest

from deepl_i18n import mcp_server as M
from deepl_i18n.core import build_settings, estimate


def _setup(tmp_path):
    (tmp_path / "en.json").write_text(json.dumps({"a": "Hi", "b": "Bye", "c": "See you"}), encoding="utf-8")
    (tmp_path / "de.json").write_text(json.dumps({"a": "Hallo"}), encoding="utf-8")
    cfg = {
        "source_lang": "EN",
        "output_languages": ["DE"],
        "targets": {"app": {"input_path": str(tmp_path / "en.json"), "output_dir": str(tmp_path)}},
    }
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    return str(p)


def test_estimate_pure(tmp_path):
    _setup(tmp_path)
    s = build_settings({"source_lang": "EN", "output_languages": ["DE"]})
    r = estimate(str(tmp_path / "en.json"), str(tmp_path), s)
    assert r["master_keys"] == 3
    assert r["total_missing_keys"] == 2  # b, c fehlen
    assert r["fits_free_tier"] is True
    assert r["per_language"]["DE"]["missing_keys"] == 2


def test_estimate_override_counts_all_keys(tmp_path):
    # Die Vorschau/Cost-Schaetzung muss override beachten — sonst zeigt sie die Kosten
    # eines "nur fehlende"-Laufs, obwohl der Nutzer alles neu uebersetzen will. (Genau das
    # war der Bug: der override-Haken im Dashboard blieb ohne Wirkung auf Preview.)
    _setup(tmp_path)  # a ist in de.json vorhanden, b/c fehlen
    s = build_settings({"source_lang": "EN", "output_languages": ["DE"]})

    without = estimate(str(tmp_path / "en.json"), str(tmp_path), s)
    with_override = estimate(str(tmp_path / "en.json"), str(tmp_path), s, override=True)

    assert without["total_missing_keys"] == 2  # nur b, c
    assert with_override["total_missing_keys"] == 3  # a, b, c
    assert with_override["total_chars"] > without["total_chars"]


def test_estimate_lang_filter(tmp_path):
    _setup(tmp_path)
    s = build_settings({"source_lang": "EN", "output_languages": ["DE", "FR"]})
    r = estimate(str(tmp_path / "en.json"), str(tmp_path), s, lang_filter="FR")
    assert r["languages"] == ["FR"]
    assert set(r["per_language"]) == {"FR"}


def test_mcp_dry_run_estimate(tmp_path, monkeypatch):
    cfg = _setup(tmp_path)
    monkeypatch.chdir(tmp_path)  # tmp_path = Arbeitsverzeichnis des Servers (Containment-Root)
    r = M.dry_run_estimate("app", config=cfg)
    assert r["total_missing_keys"] == 2
    assert r["per_language"]["DE"]["chars"] == len("Bye") + len("See you")


def test_mcp_check_integrity(tmp_path, monkeypatch):
    cfg = _setup(tmp_path)
    monkeypatch.chdir(tmp_path)
    r = M.check_integrity("app", config=cfg)
    assert r["ok"] is False
    assert any("missing/empty" in i for i in r["issues"])


def test_mcp_unknown_target_returns_error(tmp_path, monkeypatch):
    cfg = _setup(tmp_path)
    monkeypatch.chdir(tmp_path)
    r = M.dry_run_estimate("nope", config=cfg)
    assert "error" in r


def test_mcp_rejects_output_dir_outside_root(tmp_path, monkeypatch):
    # Containment: ein output_dir ausserhalb des Arbeitsverzeichnisses wird abgelehnt —
    # so kann ein prompt-injizierter Agent "uebersetzen" nicht in ein fremdes Verzeichnis
    # (z.B. einen Autostart-Ordner) umbiegen.
    outside = tmp_path / "outside"
    outside.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    (project / "en.json").write_text(json.dumps({"a": "Hi"}), encoding="utf-8")
    cfg = {
        "source_lang": "EN",
        "output_languages": ["DE"],
        "targets": {"app": {"input_path": str(project / "en.json"), "output_dir": str(outside)}},
    }
    (project / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.chdir(project)
    r = M.dry_run_estimate("app", config=str(project / "config.json"))
    assert "error" in r
    assert "outside" in r["error"].lower()


def test_build_server_registers_all_tools():
    """Baut den echten Server mit dem installierten mcp-SDK — faengt API-Brueche
    (z.B. mcp 2.x ohne FastMCP) ab, die die reinen Tool-Funktionstests nicht sehen."""
    pytest.importorskip("mcp")
    server = M.build_server()
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {t.__name__ for t in M._TOOLS}


def test_server_class_matches_installed_sdk():
    """mcp 2.x -> MCPServer, mcp 1.x -> FastMCP (CI testet beide Majors)."""
    from importlib.metadata import version

    pytest.importorskip("mcp")
    major = int(version("mcp").split(".")[0])
    expected = "MCPServer" if major >= 2 else "FastMCP"
    assert M._server_class().__name__ == expected
