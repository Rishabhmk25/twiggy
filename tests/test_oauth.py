"""Tests for the optional OAuth 2.1 + PKCE + DCR layer on top of /mcp."""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.auth import router as auth_router
from backend.app.api.oauth import (
    oauth_login_limiter,
    oauth_register_limiter,
    router as oauth_router,
)
from backend.app.config import settings
from backend.app.db import Base, get_db
from backend.app.mcp_server import create_mcp_app, mcp_lifespan
from backend.app.models import ApiToken, OAuthAuthCode
from backend.app.seed import seed_database
from backend.app.services.auth import register_user
from backend.app.services.security import hash_token

PUBLIC_BASE = "https://twiggy.example.com"


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    return verifier, challenge


def _build_test_app(*, oauth_enabled: bool):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with factory() as db:
        seed_database(db, "./twiggy_genie_v1")
        user, _profile, _tok = register_user(
            db,
            email="oauth-user@example.com",
            password="securepassword123",
            city="Bengaluru",
            diet="veg",
            allergens=["peanut"],
        )

    app = FastAPI()
    app.include_router(auth_router)
    if oauth_enabled:
        app.include_router(oauth_router)

    def _override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    return app, engine, factory, user.id


@pytest.fixture()
def oauth_env(monkeypatch):
    monkeypatch.setattr(settings, "oauth_enabled", True)
    monkeypatch.setattr(settings, "public_base_url", PUBLIC_BASE)
    oauth_register_limiter.reset()
    oauth_login_limiter.reset()
    app, engine, factory, user_id = _build_test_app(oauth_enabled=True)
    client = TestClient(app)
    try:
        yield client, factory, user_id
    finally:
        engine.dispose()


def _register_client(
    client: TestClient,
    *,
    redirect_uri: str = "https://claude.ai/api/mcp/auth_callback",
    client_name: str = "Claude Test",
) -> dict:
    resp = client.post(
        "/oauth/register",
        json={"client_name": client_name, "redirect_uris": [redirect_uri]},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _authorize_and_get_code(
    client: TestClient,
    *,
    client_id: str,
    redirect_uri: str,
    challenge: str,
    state: str = "xyz-state",
    resource: str = f"{PUBLIC_BASE}/mcp",
) -> str:
    post = client.post(
        "/oauth/authorize",
        data={
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "resource": resource,
            "email": "oauth-user@example.com",
            "password": "securepassword123",
        },
        follow_redirects=False,
    )
    assert post.status_code == 302, post.text
    assert post.headers.get("cache-control") == "no-store"
    loc = urlsplit(post.headers["location"])
    qs = parse_qs(loc.query)
    assert qs["state"] == [state]
    assert qs["iss"] == [PUBLIC_BASE]
    assert len(qs["code"]) == 1
    return qs["code"][0]


def test_oauth_metadata_and_full_flow_then_mcp_tool(oauth_env):
    client, factory, user_id = oauth_env

    # Protected resource metadata at both paths
    for path in (
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/oauth-protected-resource",
    ):
        r = client.get(path)
        assert r.status_code == 200
        assert r.json() == {
            "resource": f"{PUBLIC_BASE}/mcp",
            "authorization_servers": [PUBLIC_BASE],
        }

    # Authorization server metadata
    as_meta = client.get("/.well-known/oauth-authorization-server")
    assert as_meta.status_code == 200
    body = as_meta.json()
    assert body["issuer"] == PUBLIC_BASE
    assert body["authorization_endpoint"] == f"{PUBLIC_BASE}/oauth/authorize"
    assert body["token_endpoint"] == f"{PUBLIC_BASE}/oauth/token"
    assert body["registration_endpoint"] == f"{PUBLIC_BASE}/oauth/register"
    assert body["response_types_supported"] == ["code"]
    assert body["grant_types_supported"] == ["authorization_code"]
    assert body["code_challenge_methods_supported"] == ["S256"]
    assert body["token_endpoint_auth_methods_supported"] == ["none"]
    assert body["authorization_response_iss_parameter_supported"] is True

    # Register client (also test localhost with arbitrary port allowed)
    reg_local = _register_client(client, redirect_uri="http://127.0.0.1:43210/cb", client_name="Local")
    assert reg_local["client_id"].startswith("twg_")

    redirect_uri = "https://chatgpt.com/connector_platform_oauth_redirect"
    reg = _register_client(client, redirect_uri=redirect_uri, client_name="ChatGPT")
    cid = reg["client_id"]
    assert reg["token_endpoint_auth_method"] == "none"

    verifier, challenge = _pkce_pair()

    # GET authorize page renders clearly with redirect host and no form-action CSP
    get_auth = client.get(
        "/oauth/authorize",
        params={
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "st123",
            "resource": f"{PUBLIC_BASE}/mcp",
        },
    )
    assert get_auth.status_code == 200
    assert "chatgpt.com" in get_auth.text
    assert "form-action" not in (get_auth.headers.get("content-security-policy") or "").lower()

    # POST authorize -> code -> token
    code = _authorize_and_get_code(
        client,
        client_id=cid,
        redirect_uri=redirect_uri,
        challenge=challenge,
        state="st123",
    )

    tok_resp = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )
    assert tok_resp.status_code == 200, tok_resp.text
    assert "no-store" in tok_resp.headers.get("cache-control", "")
    tok_json = tok_resp.json()
    assert tok_json["token_type"] == "Bearer"
    assert tok_json["expires_in"] == 30 * 86400
    assert "refresh_token" not in tok_json
    access_token = tok_json["access_token"]

    # Stored ApiToken uses label="oauth"
    with factory() as db:
        row = db.query(ApiToken).filter(ApiToken.token_hash == hash_token(access_token)).one()
        assert row.user_id == user_id
        assert row.label == "oauth"

    # Use access_token to call a real MCP tool AND verify 401 WWW-Authenticate header
    async def _call_mcp():
        mcp_app = create_mcp_app(
            streamable_http_path="/",
            stateless_http=True,
            json_response=True,
            session_factory=factory,
        )
        async with mcp_lifespan():
            transport = httpx.ASGITransport(app=mcp_app)
            async with httpx.AsyncClient(transport=transport, base_url=PUBLIC_BASE) as ac:
                unauth = await ac.post(
                    "/",
                    headers={"Accept": "application/json, text/event-stream"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                )
                assert unauth.status_code == 401
                assert unauth.headers["www-authenticate"] == (
                    f'Bearer resource_metadata="{PUBLIC_BASE}/.well-known/oauth-protected-resource/mcp"'
                )
                assert unauth.json()["code"] == "UNAUTHORIZED"

                hdrs = {
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json, text/event-stream",
                    "Content-Type": "application/json",
                }
                init = await ac.post(
                    "/",
                    headers=hdrs,
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {},
                            "clientInfo": {"name": "oauth-test", "version": "1.0"},
                        },
                    },
                )
                assert init.status_code == 200
                sid = init.headers.get("mcp-session-id")
                if sid:
                    hdrs["mcp-session-id"] = sid
                call = await ac.post(
                    "/",
                    headers=hdrs,
                    json={
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "search_dishes", "arguments": {"limit": 2}},
                    },
                )
                assert call.status_code == 200
                text = call.text
                if "text/event-stream" in call.headers.get("content-type", ""):
                    data_line = next(ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:"))
                    rpc = json.loads(data_line)
                else:
                    rpc = call.json()
                assert rpc["result"].get("isError", False) is False

    asyncio.run(_call_mcp())


def test_oauth_wrong_verifier_reused_code_and_expired_code(oauth_env):
    client, factory, _uid = oauth_env
    redirect_uri = "https://claude.ai/api/mcp/auth_callback"
    reg = _register_client(client, redirect_uri=redirect_uri)
    cid = reg["client_id"]

    # Wrong PKCE verifier
    verifier, challenge = _pkce_pair()
    code = _authorize_and_get_code(client, client_id=cid, redirect_uri=redirect_uri, challenge=challenge)
    wrong_verifier, _ = _pkce_pair()
    r_bad = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "code_verifier": wrong_verifier,
        },
    )
    assert r_bad.status_code == 400
    assert r_bad.json()["error"] == "invalid_grant"

    # Valid exchange works, then reusing the same code fails
    r_ok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )
    assert r_ok.status_code == 200

    r_reuse = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )
    assert r_reuse.status_code == 400
    assert r_reuse.json()["error"] == "invalid_grant"

    # Expired code rejected
    verifier2, challenge2 = _pkce_pair()
    code2 = _authorize_and_get_code(client, client_id=cid, redirect_uri=redirect_uri, challenge=challenge2)
    with factory() as db:
        row = db.query(OAuthAuthCode).filter(OAuthAuthCode.code_hash == hash_token(code2)).one()
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    r_exp = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code2,
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier2,
        },
    )
    assert r_exp.status_code == 400
    assert r_exp.json()["error"] == "invalid_grant"


@pytest.mark.parametrize(
    "bad_uri",
    [
        "https://claude.ai.evil.com/cb",
        "https://evil-chatgpt.com/cb",
        "https://example.com/cb",
        "http://claude.ai/cb",
        "http://evil.com:8000/cb",
        "https://claude.ai/cb#frag",
        "https://user:pass@claude.ai/cb",
        "javascript:alert(1)",
    ],
)
def test_oauth_register_rejects_bad_redirect_uris(oauth_env, bad_uri):
    client, _factory, _uid = oauth_env
    r = client.post("/oauth/register", json={"redirect_uris": [bad_uri]})
    assert r.status_code == 400
    assert r.json()["error"] == "invalid_redirect_uri"


def test_oauth_authorize_rejects_unregistered_client_and_bad_redirect_without_redirecting(oauth_env):
    client, _factory, _uid = oauth_env
    _v, challenge = _pkce_pair()

    # Unregistered client
    r1 = client.get(
        "/oauth/authorize",
        params={
            "client_id": "twg_does_not_exist",
            "redirect_uri": "https://claude.ai/cb",
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
        follow_redirects=False,
    )
    assert r1.status_code == 400
    assert "location" not in r1.headers

    # Registered client, mismatched redirect_uri
    reg = _register_client(client, redirect_uri="https://claude.ai/api/mcp/auth_callback")
    r2 = client.get(
        "/oauth/authorize",
        params={
            "client_id": reg["client_id"],
            "redirect_uri": "https://claude.ai/other-callback",
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
        follow_redirects=False,
    )
    assert r2.status_code == 400
    assert "location" not in r2.headers


def test_oauth_authorize_html_escapes_untrusted_values(oauth_env):
    client, _factory, _uid = oauth_env
    xss_name = '<script>alert("x")</script>'
    xss_state = '" onmouseover="alert(1)'
    reg = _register_client(
        client,
        redirect_uri="https://claude.ai/api/mcp/auth_callback",
        client_name=xss_name,
    )
    _v, challenge = _pkce_pair()
    r = client.get(
        "/oauth/authorize",
        params={
            "client_id": reg["client_id"],
            "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": xss_state,
        },
    )
    assert r.status_code == 200
    assert "<script>" not in r.text
    assert "&lt;script&gt;" in r.text
    assert "&quot; onmouseover=&quot;alert(1)" in r.text


def test_eval_token_still_works_with_oauth_enabled(oauth_env):
    client, _factory, _uid = oauth_env
    r = client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 500},
    )
    assert r.status_code == 201
    assert r.json()["profile"]["default_budget"] == 500


def test_oauth_disabled_exposes_no_oauth_routes_or_metadata_header(monkeypatch):
    monkeypatch.setattr(settings, "oauth_enabled", False)
    monkeypatch.setattr(settings, "public_base_url", PUBLIC_BASE)
    app, engine, factory, _uid = _build_test_app(oauth_enabled=False)
    try:
        client = TestClient(app)
        for path in (
            "/.well-known/oauth-protected-resource/mcp",
            "/.well-known/oauth-protected-resource",
            "/.well-known/oauth-authorization-server",
            "/oauth/authorize",
        ):
            assert client.get(path).status_code == 404
        assert client.post("/oauth/register", json={"redirect_uris": ["https://claude.ai/cb"]}).status_code == 404
        assert client.post("/oauth/token", data={"grant_type": "authorization_code"}).status_code == 404

        async def _check_401():
            mcp_app = create_mcp_app(
                streamable_http_path="/",
                stateless_http=True,
                json_response=True,
                session_factory=factory,
            )
            async with mcp_lifespan():
                transport = httpx.ASGITransport(app=mcp_app)
                async with httpx.AsyncClient(transport=transport, base_url=PUBLIC_BASE) as ac:
                    unauth = await ac.post(
                        "/",
                        headers={"Accept": "application/json, text/event-stream"},
                        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                    )
                    assert unauth.status_code == 401
                    assert unauth.headers["www-authenticate"] == "Bearer"

        asyncio.run(_check_401())
    finally:
        engine.dispose()
