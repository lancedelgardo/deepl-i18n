"""Tests fuer die MCP-Tool-Funktionen + estimate() — komplett offline.
Importiert deepl_i18n.mcp_server (FastMCP wird erst in build_server() importiert,
daher kein mcp-SDK noetig)."""

import json

from deepl_i18n import mcp_server as M
from deepl_i18n.core import build_settings, estimate


def _setup(tmp_path):
    (tmp_path / "en.json").write_text(
        json.dumps({"a": "Hi", "b": "Bye", "c": "See you"}), encoding="utf-8")
    (tmp_path / "de.json").write_text(json.dumps({"a": "Hallo"}), encoding="utf-8")
    cfg = {
        "source_lang": "EN",
        "output_languages": ["DE"],
        "targets": {"app": {"input_path": str(tmp_path / "en.json"),
                            "output_dir": str(tmp_path)}},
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


def test_mcp_dry_run_estimate(tmp_path):
    cfg = _setup(tmp_path)
    r = M.dry_run_estimate("app", config=cfg)
    assert r["total_missing_keys"] == 2
    assert r["per_language"]["DE"]["chars"] == len("Bye") + len("See you")


def test_mcp_check_integrity(tmp_path):
    cfg = _setup(tmp_path)
    r = M.check_integrity("app", config=cfg)
    assert r["ok"] is False
    assert any("fehlende" in i for i in r["issues"])


def test_mcp_unknown_target_returns_error(tmp_path):
    cfg = _setup(tmp_path)
    r = M.dry_run_estimate("nope", config=cfg)
    assert "error" in r
