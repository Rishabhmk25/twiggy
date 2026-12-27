"""Phase 2 session, token lifecycle & rate-limit tests (TG-005)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from backend.app.api.auth import router as auth_router
from backend.app.db import Base, _migrate_api_tokens, get_db
from backend.app.models import ApiToken
from backend.app.services import auth as auth_service
from backend.app.services.security import hash_token


@pytest.fixture()
def auth_factory(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path}/auth.db",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture()
def auth_client(auth_factory):
    app = FastAPI()
    app.include_router(auth_router)

    def _override_db():
        with auth_factory() as db:
            yield db

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def test_new_tokens_have_30_day_ttl_and_revoke_invalidates_token(auth_client: TestClient, auth_factory):
    reg = auth_client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "veg", "allergens": []},
    )
    assert reg.status_code == 201
    token = reg.json()["token"]

    with auth_factory() as db:
        row = db.query(ApiToken).filter(ApiToken.token_hash == hash_token(token)).one()
        assert row.expires_at is not None
        assert row.revoked_at is None
        created = auth_service._ensure_utc(row.created_at)
        expires = auth_service._ensure_utc(row.expires_at)
        assert timedelta(days=29, hours=23) <= (expires - created) <= timedelta(days=30, minutes=5)

    # Valid before revoke
    ok = auth_client.get("/api/profile", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200

    # Revoke server-side (sign-out)
    rev = auth_client.post("/api/auth/revoke", headers={"Authorization": f"Bearer {token}"})
    assert rev.status_code == 200
    assert rev.json()["revoked"] is True

    # Rejected after revoke
    after = auth_client.get("/api/profile", headers={"Authorization": f"Bearer {token}"})
    assert after.status_code == 401


def test_expired_token_rejected_401(auth_client: TestClient, auth_factory):
    reg = auth_client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "veg", "allergens": []},
    )
    token = reg.json()["token"]

    with auth_factory() as db:
        row = db.query(ApiToken).filter(ApiToken.token_hash == hash_token(token)).one()
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        db.commit()

    resp = auth_client.get("/api/profile", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401


def test_legacy_token_migration_preserves_existing_rows(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path}/legacy_tokens.db", future=True)
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE api_tokens ("
                "id VARCHAR(36) PRIMARY KEY, "
                "token_hash VARCHAR(128) NOT NULL UNIQUE, "
                "user_id VARCHAR(36) NOT NULL, "
                "label VARCHAR(100), "
                "created_at DATETIME NOT NULL, "
                "last_used_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO api_tokens (id, token_hash, user_id, label, created_at) "
                "VALUES ('t1', 'abc', 'u1', 'legacy', '2026-01-01 00:00:00')"
            )
        )

    _migrate_api_tokens(engine)
    # Calling twice must be idempotent
    _migrate_api_tokens(engine)

    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT id, expires_at, revoked_at FROM api_tokens WHERE id = 't1'")
        ).fetchone()
        assert row == ("t1", None, None)
    engine.dispose()


def test_legacy_null_expiry_token_still_works(auth_client: TestClient, auth_factory):
    reg = auth_client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "veg", "allergens": []},
    )
    token = reg.json()["token"]
    with auth_factory() as db:
        row = db.query(ApiToken).filter(ApiToken.token_hash == hash_token(token)).one()
        row.expires_at = None
        db.commit()

    resp = auth_client.get("/api/profile", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200


def test_eval_token_accepts_budget_and_default_budget_alias(auth_client: TestClient):
    r1 = auth_client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 450},
    )
    assert r1.status_code == 201
    assert r1.json()["profile"]["default_budget"] == 450

    r2 = auth_client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "veg", "allergens": [], "default_budget": 600},
    )
    assert r2.status_code == 201
    assert r2.json()["profile"]["default_budget"] == 600


# --- TG-006: X-Forwarded-For trusted-proxy rate limiting ---


def test_eval_token_limit_not_bypassable_by_xff(auth_client: TestClient, monkeypatch):
    from backend.app.config import settings
    from backend.app.services.rate_limit import eval_token_limiter

    monkeypatch.setattr(settings, "trust_proxy_headers", False)
    monkeypatch.setattr(settings, "trusted_proxy_cidrs", "")
    monkeypatch.setattr(eval_token_limiter, "limit", 3)
    eval_token_limiter.reset()
    try:
        for i in range(3):
            r = auth_client.post(
                "/api/eval/token",
                headers={"X-Forwarded-For": f"10.0.0.{i + 1}"},
                json={"city": "Bengaluru", "diet": "veg", "allergens": []},
            )
            assert r.status_code == 201, f"req {i + 1} got {r.status_code}"

        # Rotating XFF must NOT bypass the limiter when proxy headers are untrusted
        blocked = auth_client.post(
            "/api/eval/token",
            headers={"X-Forwarded-For": "203.0.113.99"},
            json={"city": "Bengaluru", "diet": "veg", "allergens": []},
        )
        assert blocked.status_code == 429
    finally:
        eval_token_limiter.reset()


def test_trusted_proxy_cidr_parses_xff_right_to_left(monkeypatch):
    from types import SimpleNamespace

    from backend.app.config import settings
    from backend.app.services.rate_limit import get_client_ip

    monkeypatch.setattr(settings, "trust_proxy_headers", False)
    monkeypatch.setattr(settings, "trusted_proxy_cidrs", "10.0.0.0/8,127.0.0.1/32")

    req = SimpleNamespace(
        client=SimpleNamespace(host="10.0.0.5"),
        headers={"x-forwarded-for": "1.2.3.4, 198.51.100.42, 10.0.0.2"},
    )
    assert get_client_ip(req) == "198.51.100.42"  # type: ignore[arg-type]

    untrusted_req = SimpleNamespace(
        client=SimpleNamespace(host="203.0.113.5"),
        headers={"x-forwarded-for": "1.2.3.4"},
    )
    assert get_client_ip(untrusted_req) == "203.0.113.5"  # type: ignore[arg-type]


def test_last_used_at_throttled_to_five_minutes(auth_client: TestClient, auth_factory, monkeypatch):
    from backend.app.services.auth import get_user_by_token, revoke_token

    reg = auth_client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "veg", "allergens": []},
    )
    token = reg.json()["token"]
    digest = hash_token(token)

    with auth_factory() as db:
        commits = 0
        orig_commit = db.commit

        def counting_commit():
            nonlocal commits
            commits += 1
            return orig_commit()

        monkeypatch.setattr(db, "commit", counting_commit)

        # 1. First lookup (last_used_at is None) -> writes and commits
        assert get_user_by_token(db, token) is not None
        assert commits == 1
        row = db.query(ApiToken).filter(ApiToken.token_hash == digest).one()
        first_ts = row.last_used_at
        assert first_ts is not None

        # 2. Immediate second lookup (< 5 min old) -> no update, no commit
        assert get_user_by_token(db, token) is not None
        assert commits == 1
        row = db.query(ApiToken).filter(ApiToken.token_hash == digest).one()
        assert row.last_used_at == first_ts

        # 3. Stale naive UTC timestamp (> 5 min old, like SQLite) -> updates and commits
        row.last_used_at = (datetime.now(timezone.utc) - timedelta(minutes=6)).replace(tzinfo=None)
        orig_commit()
        assert get_user_by_token(db, token) is not None
        assert commits == 2

        # 4. Revocation is still enforced immediately even when last_used_at is fresh
        revoke_token(db, token)
        assert get_user_by_token(db, token) is None

