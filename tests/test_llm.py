"""OpenAI-kompatibler LLM-Client — Auth-Header-Logik (offline)."""

import pytest

import deepl_i18n.local as local
from deepl_i18n.errors import ConfigError


def test_validate_base_url_accepts_http():
    assert local.validate_base_url("http://localhost:1234") == "http://localhost:1234"
    assert local.validate_base_url("https://api.example.com")


@pytest.mark.parametrize("bad", ["file:///etc/passwd", "gopher://x", "ftp://x", "localhost:1234", ""])
def test_validate_base_url_rejects_non_http(bad):
    # SSRF-Schutz: nur http/https, sonst koennte urllib file:// o.ae. ansprechen.
    with pytest.raises(ConfigError):
        local.validate_base_url(bad)


def test_set_endpoint_rejects_non_http(monkeypatch):
    monkeypatch.setattr(local, "BASE_URL", "http://localhost:1234")
    with pytest.raises(ConfigError):
        local.set_endpoint("file:///etc/passwd", "")


def test_auth_header_present_with_key(monkeypatch):
    monkeypatch.setattr(local, "API_KEY", "sk-test")
    headers = local._headers()
    assert headers["Authorization"] == "Bearer sk-test"
    assert headers["Content-Type"] == "application/json"


def test_no_auth_header_without_key(monkeypatch):
    monkeypatch.setattr(local, "API_KEY", "")
    headers = local._headers()
    assert "Authorization" not in headers


def test_local_dedup(monkeypatch):
    """Gleiche Quelltexte werden auch im lokalen Pfad nur einmal an den Batch gegeben."""
    sent = []

    def fake_batch(model, lang, items):
        sent.append([src for _, src in items])
        return {full_key: (src, None) for full_key, src in items}  # Identitaet

    monkeypatch.setattr(local, "translate_batch_local", fake_batch)
    missing = [("a", "OK"), ("b", "OK"), ("c", "Cancel")]
    res = local.translate_missing_batched("m", "FR", missing, chunk_size=50)
    assert res == {"a": "OK", "b": "OK", "c": "Cancel"}
    assert sent == [["OK", "Cancel"]]  # "OK" nur einmal
