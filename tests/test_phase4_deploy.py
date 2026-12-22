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
