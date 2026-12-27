"""Phase 4 deployment & security header tests (TG-009, TG-021)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.main import app


def test_security_headers_present_and_docs_enabled():
    client = TestClient(app)
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.headers.get("x-content-type-options") == "nosniff"
    assert r_health.headers.get("x-frame-options") == "DENY"
    assert "frame-ancestors 'none'" in (r_health.headers.get("content-security-policy") or "")
    assert r_health.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

    r_docs = client.get("/docs")
    assert r_docs.status_code == 200


def test_fixed_clock_logs_loud_warning_for_non_test_db(monkeypatch, caplog):
    import logging

    from backend.app.config import settings
    from backend.app.main import _warn_if_fixed_clock_in_non_test_db

    monkeypatch.setattr(settings, "fixed_clock_iso", "2026-12-22T13:00:00+05:30")
    monkeypatch.setattr(settings, "database_url", "postgresql://user:pass@prod-host/twiggy")

    with caplog.at_level(logging.WARNING, logger="twiggy.audit"):
        _warn_if_fixed_clock_in_non_test_db()

    assert any("fixed_clock_warning" in r.getMessage() for r in caplog.records)
    assert all("user:pass" not in r.getMessage() for r in caplog.records)

    # Should NOT warn for test/temp DBs
    caplog.clear()
    monkeypatch.setattr(settings, "database_url", "sqlite:////tmp/test_twiggy.db")
    with caplog.at_level(logging.WARNING, logger="twiggy.audit"):
        _warn_if_fixed_clock_in_non_test_db()
    assert caplog.records == []


def test_health_accepts_get_and_head():
    client = TestClient(app)
    r_get = client.get("/health")
    assert r_get.status_code == 200
    assert r_get.json() == {"status": "ok"}

    r_head = client.head("/health")
    assert r_head.status_code == 200
    assert r_head.content == b""

