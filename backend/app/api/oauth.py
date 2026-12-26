"""Lightweight OAuth 2.1 + PKCE + Dynamic Client Registration layer for remote MCP clients."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import html
import re
import secrets
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl
import uuid

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import update
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.db import get_db
from backend.app.models import OAuthAuthCode, OAuthClient
from backend.app.services.auth import (
    TOKEN_TTL_DAYS,
    InvalidCredentialsError,
    ProfileNotFoundError,
    _issue_token,
    authenticate_user,
    revoke_token,
)
from backend.app.services.rate_limit import SlidingWindowRateLimiter, get_client_ip
from backend.app.services.security import hash_token

router = APIRouter(tags=["oauth"])

ALLOWED_HTTPS_HOSTS: frozenset[str] = frozenset({"claude.ai", "claude.com", "chatgpt.com"})
ALLOWED_HTTP_LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1"})
AUTH_CODE_TTL_MINUTES = 5
MAX_CLIENT_NAME_LEN = 120
MAX_REDIRECT_URIS = 10
MAX_REDIRECT_URI_LEN = 500
MAX_STATE_LEN = 512
MAX_EMAIL_LEN = 254
MAX_PASSWORD_LEN = 256
_PKCE_VERIFIER_RE = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
_PKCE_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9\-_]{43,128}$")

oauth_register_limiter = SlidingWindowRateLimiter(
    limit=settings.oauth_rate_limit_per_minute,
    window_seconds=60,
)
oauth_login_limiter = SlidingWindowRateLimiter(
    limit=settings.oauth_login_rate_limit_per_minute,
    window_seconds=60,
)


def _public_base_url() -> str:
    base = settings.normalized_public_base_url
    if not base:
        raise RuntimeError("OAUTH_ENABLED=true requires PUBLIC_BASE_URL to be set.")
    return base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _oauth_error(
    error: str,
    description: str,
    *,
    status_code: int = 400,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": error, "error_description": description},
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


def _validate_redirect_uri(uri: Any) -> str | None:
    """Validate an OAuth redirect URI using strict parsed URL host checks."""
    if not isinstance(uri, str):
        return None
    cleaned = uri.strip()
    if not cleaned or len(cleaned) > MAX_REDIRECT_URI_LEN:
        return None
    if any(ch.isspace() or ord(ch) < 0x20 for ch in cleaned):
        return None

    parsed = urlsplit(cleaned)
    if parsed.fragment or parsed.username is not None or parsed.password is not None:
        return None

    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if not host:
        return None

    if scheme == "https":
        if host not in ALLOWED_HTTPS_HOSTS:
            return None
        try:
            _ = parsed.port
        except ValueError:
            return None
        return cleaned

    if scheme == "http":
        if host not in ALLOWED_HTTP_LOOPBACK_HOSTS:
            return None
        try:
            _ = parsed.port
        except ValueError:
            return None
        return cleaned

    return None


def _pkce_s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _append_query_params(uri: str, params: dict[str, str]) -> str:
    parsed = urlsplit(uri)
    existing = parse_qsl(parsed.query, keep_blank_values=True)
    existing.extend(params.items())
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urlencode(existing), "")
    )


def _render_error_page(title: str, message: str, *, status_code: int = 400) -> HTMLResponse:
    safe_title = html.escape(title, quote=True)
    safe_msg = html.escape(message, quote=True)
    body = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{safe_title} — Twiggy Genie</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; background: #f8fafc; color: #0f172a; display: flex; justify-content: center; padding: 48px 16px; margin: 0; }}
    .card {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; max-width: 420px; width: 100%; padding: 24px; box-shadow: 0 1px 3px rgba(15,23,42,.06); }}
    h1 {{ font-size: 1.2rem; margin: 0 0 8px; color: #b91c1c; }}
    p {{ margin: 0; font-size: 0.95rem; line-height: 1.5; color: #334155; }}
  </style>
</head>
<body>
  <main class="card">
    <h1>{safe_title}</h1>
    <p>{safe_msg}</p>
  </main>
</body>
</html>"""
    return HTMLResponse(content=body, status_code=status_code, headers={"Cache-Control": "no-store"})


def _render_authorize_page(
    *,
    client_id: str,
    client_name: str,
    redirect_uri: str,
    redirect_host: str,
    code_challenge: str,
    code_challenge_method: str,
    state: str,
    resource: str,
    email: str = "",
    error_message: str | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    safe_client_id = html.escape(client_id, quote=True)
    safe_client_name = html.escape(client_name, quote=True)
    safe_redirect_uri = html.escape(redirect_uri, quote=True)
    safe_redirect_host = html.escape(redirect_host, quote=True)
    safe_challenge = html.escape(code_challenge, quote=True)
    safe_method = html.escape(code_challenge_method, quote=True)
    safe_state = html.escape(state, quote=True)
    safe_resource = html.escape(resource, quote=True)
    safe_email = html.escape(email, quote=True)
    error_html = (
        f'<div class="error" role="alert">{html.escape(error_message, quote=True)}</div>'
        if error_message
        else ""
    )

    body = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Authorize {safe_client_name} — Twiggy Genie</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; background: #f8fafc; color: #0f172a; display: flex; justify-content: center; padding: 48px 16px; margin: 0; }}
    .card {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; max-width: 440px; width: 100%; padding: 24px; box-shadow: 0 1px 3px rgba(15,23,42,.06); }}
    h1 {{ font-size: 1.25rem; margin: 0 0 8px; }}
    p {{ margin: 0 0 16px; font-size: 0.92rem; line-height: 1.5; color: #475569; }}
    .host-box {{ background: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 8px; padding: 10px 12px; font-size: 0.88rem; margin-bottom: 16px; }}
    .host-box strong {{ color: #0f172a; }}
    label {{ display: block; font-size: 0.85rem; font-weight: 600; margin-bottom: 4px; color: #1e293b; }}
    input[type="email"], input[type="password"] {{ width: 100%; box-sizing: border-box; padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 8px; margin-bottom: 14px; font-size: 0.95rem; }}
    button {{ width: 100%; padding: 10px 14px; background: #0f172a; color: #ffffff; border: none; border-radius: 8px; font-size: 0.95rem; font-weight: 600; cursor: pointer; }}
    button:hover {{ background: #1e293b; }}
    .error {{ background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; border-radius: 8px; padding: 10px 12px; font-size: 0.88rem; margin-bottom: 14px; }}
    .note {{ font-size: 0.78rem; color: #64748b; margin-top: 14px; margin-bottom: 0; }}
  </style>
</head>
<body>
  <main class="card">
    <h1>Connect {safe_client_name}</h1>
    <p>Sign in with your Twiggy Genie account to authorize MCP access for your profile, cart, and orders.</p>
    <div class="host-box">You will be redirected back to: <strong>{safe_redirect_host}</strong></div>
    {error_html}
    <form method="post" action="/oauth/authorize">
      <input type="hidden" name="client_id" value="{safe_client_id}" />
      <input type="hidden" name="redirect_uri" value="{safe_redirect_uri}" />
      <input type="hidden" name="response_type" value="code" />
      <input type="hidden" name="code_challenge" value="{safe_challenge}" />
      <input type="hidden" name="code_challenge_method" value="{safe_method}" />
      <input type="hidden" name="state" value="{safe_state}" />
      <input type="hidden" name="resource" value="{safe_resource}" />
      <label for="email">Email</label>
      <input id="email" name="email" type="email" value="{safe_email}" autocomplete="email" required maxlength="{MAX_EMAIL_LEN}" />
      <label for="password">Password</label>
      <input id="password" name="password" type="password" autocomplete="current-password" required maxlength="{MAX_PASSWORD_LEN}" />
      <button type="submit">Sign in and Approve</button>
    </form>
    <p class="note">Issues a 30-day Bearer token with no refresh token. You can revoke it anytime via Sign Out or <code>/api/auth/revoke</code>.</p>
  </main>
</body>
</html>"""
    return HTMLResponse(content=body, status_code=status_code, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------
# Metadata endpoints (RFC 9728 & RFC 8414)
# ---------------------------------------------------------------------------


@router.get("/.well-known/oauth-protected-resource/mcp")
@router.get("/.well-known/oauth-protected-resource")
def protected_resource_metadata() -> dict[str, Any]:
    base = _public_base_url()
    return {
        "resource": f"{base}/mcp",
        "authorization_servers": [base],
    }


@router.get("/.well-known/oauth-authorization-server")
def authorization_server_metadata() -> dict[str, Any]:
    base = _public_base_url()
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "authorization_response_iss_parameter_supported": True,
    }


# ---------------------------------------------------------------------------
# Dynamic Client Registration (RFC 7591, public clients only)
# ---------------------------------------------------------------------------


@router.post("/oauth/register")
async def oauth_register(request: Request, db: Session = Depends(get_db)) -> JSONResponse:
    client_ip = get_client_ip(request)
    oauth_register_limiter.enforce(f"oauth_reg:{client_ip}")

    try:
        payload = await request.json()
    except Exception:
        return _oauth_error("invalid_client_metadata", "Request body must be valid JSON.")

    if not isinstance(payload, dict):
        return _oauth_error("invalid_client_metadata", "Request body must be a JSON object.")

    auth_method = payload.get("token_endpoint_auth_method", "none")
    if auth_method != "none":
        return _oauth_error(
            "invalid_client_metadata",
            "Only public clients (token_endpoint_auth_method='none') are supported.",
        )

    raw_name = payload.get("client_name")
    client_name: str | None = None
    if raw_name is not None:
        if not isinstance(raw_name, str):
            return _oauth_error("invalid_client_metadata", "client_name must be a string.")
        client_name = raw_name.strip()[:MAX_CLIENT_NAME_LEN] or None

    raw_redirects = payload.get("redirect_uris")
    if not isinstance(raw_redirects, list) or not (1 <= len(raw_redirects) <= MAX_REDIRECT_URIS):
        return _oauth_error(
            "invalid_redirect_uri",
            f"redirect_uris must be a list of 1 to {MAX_REDIRECT_URIS} allowed URIs.",
        )

    validated_uris: list[str] = []
    for uri in raw_redirects:
        valid = _validate_redirect_uri(uri)
        if valid is None:
            return _oauth_error(
                "invalid_redirect_uri",
                "Redirect URI is not allowed.",
            )
        if valid not in validated_uris:
            validated_uris.append(valid)

    client_id = f"twg_{secrets.token_urlsafe(18)}"
    client = OAuthClient(
        client_id=client_id,
        client_name=client_name,
        redirect_uris=validated_uris,
    )
    db.add(client)
    db.commit()

    return JSONResponse(
        status_code=201,
        content={
            "client_id": client.client_id,
            "client_name": client.client_name,
            "redirect_uris": list(client.redirect_uris),
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code"],
            "response_types": ["code"],
        },
        headers={"Cache-Control": "no-store"},
    )


# ---------------------------------------------------------------------------
# Authorization endpoint (GET/POST, PKCE S256 required)
# ---------------------------------------------------------------------------


def _validate_authorize_params(
    db: Session,
    *,
    client_id: str,
    redirect_uri: str,
    response_type: str,
    code_challenge: str,
    code_challenge_method: str,
    resource: str,
    state: str,
) -> tuple[OAuthClient | None, str | None, str | None]:
    """Validate client_id & redirect_uri FIRST, then PKCE/resource/response_type.

    Returns (client, redirect_host, error_message). Never triggers a redirect on error.
    """
    client = db.query(OAuthClient).filter(OAuthClient.client_id == client_id).first()
    if client is None:
        return None, None, "Unregistered or invalid client_id."

    if not redirect_uri or redirect_uri not in (client.redirect_uris or []):
        return None, None, "Invalid redirect_uri for this client."

    if _validate_redirect_uri(redirect_uri) is None:
        return None, None, "redirect_uri is not allowed."

    redirect_host = (urlsplit(redirect_uri).hostname or "").lower()

    if response_type != "code":
        return None, None, "Unsupported response_type; only 'code' is supported."

    if code_challenge_method != "S256" or not _PKCE_CHALLENGE_RE.match(code_challenge or ""):
        return None, None, "PKCE with code_challenge_method='S256' is required."

    if len(state) > MAX_STATE_LEN:
        return None, None, "state parameter exceeds maximum allowed length."

    base = _public_base_url()
    if resource and resource != f"{base}/mcp":
        return None, None, "Invalid resource parameter."

    return client, redirect_host, None


@router.get("/oauth/authorize")
def oauth_authorize_get(
    client_id: str = Query(default="", max_length=64),
    redirect_uri: str = Query(default="", max_length=MAX_REDIRECT_URI_LEN),
    response_type: str = Query(default="", max_length=32),
    code_challenge: str = Query(default="", max_length=128),
    code_challenge_method: str = Query(default="", max_length=16),
    state: str = Query(default="", max_length=MAX_STATE_LEN),
    resource: str = Query(default="", max_length=MAX_REDIRECT_URI_LEN),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    client, redirect_host, err = _validate_authorize_params(
        db,
        client_id=client_id,
        redirect_uri=redirect_uri,
        response_type=response_type,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        resource=resource,
        state=state,
    )
    if err or client is None or redirect_host is None:
        return _render_error_page("Authorization Error", err or "Invalid authorization request.", status_code=400)

    return _render_authorize_page(
        client_id=client.client_id,
        client_name=client.client_name or "MCP Client",
        redirect_uri=redirect_uri,
        redirect_host=redirect_host,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        state=state,
        resource=resource,
    )


@router.post("/oauth/authorize", response_model=None)
def oauth_authorize_post(
    request: Request,
    client_id: str = Form(default=""),
    redirect_uri: str = Form(default=""),
    response_type: str = Form(default=""),
    code_challenge: str = Form(default=""),
    code_challenge_method: str = Form(default=""),
    state: str = Form(default=""),
    resource: str = Form(default=""),
    email: str = Form(default=""),
    password: str = Form(default=""),
    db: Session = Depends(get_db),
) -> HTMLResponse | RedirectResponse:
    client_ip = get_client_ip(request)
    oauth_login_limiter.enforce(f"oauth_login:{client_ip}")

    client, redirect_host, err = _validate_authorize_params(
        db,
        client_id=client_id,
        redirect_uri=redirect_uri,
        response_type=response_type,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        resource=resource,
        state=state,
    )
    if err or client is None or redirect_host is None:
        return _render_error_page("Authorization Error", err or "Invalid authorization request.", status_code=400)

    if len(email) > MAX_EMAIL_LEN or len(password) > MAX_PASSWORD_LEN:
        return _render_authorize_page(
            client_id=client.client_id,
            client_name=client.client_name or "MCP Client",
            redirect_uri=redirect_uri,
            redirect_host=redirect_host,
            code_challenge=code_challenge,
            code_challenge_method=code_challenge_method,
            state=state,
            resource=resource,
            email=email[:MAX_EMAIL_LEN],
            error_message="Invalid email or password.",
            status_code=401,
        )

    try:
        user, _profile, unused_token = authenticate_user(db, email, password)
        revoke_token(db, unused_token)
    except (InvalidCredentialsError, ProfileNotFoundError):
        return _render_authorize_page(
            client_id=client.client_id,
            client_name=client.client_name or "MCP Client",
            redirect_uri=redirect_uri,
            redirect_host=redirect_host,
            code_challenge=code_challenge,
            code_challenge_method=code_challenge_method,
            state=state,
            resource=resource,
            email=email,
            error_message="Invalid email or password.",
            status_code=401,
        )

    now = _utcnow()
    raw_code = secrets.token_urlsafe(32)
    auth_code = OAuthAuthCode(
        id=str(uuid.uuid4()),
        code_hash=hash_token(raw_code),
        client_id=client.client_id,
        user_id=user.id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        code_challenge_method="S256",
        resource=resource or None,
        expires_at=now + timedelta(minutes=AUTH_CODE_TTL_MINUTES),
        used=False,
        created_at=now,
    )
    db.add(auth_code)
    db.commit()

    base = _public_base_url()
    params: dict[str, str] = {"code": raw_code, "iss": base}
    if state:
        params["state"] = state
    target = _append_query_params(redirect_uri, params)
    return RedirectResponse(url=target, status_code=302, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------
# Token endpoint (application/x-www-form-urlencoded, no refresh tokens)
# ---------------------------------------------------------------------------


@router.post("/oauth/token")
def oauth_token(
    grant_type: str = Form(default=""),
    code: str = Form(default=""),
    client_id: str = Form(default=""),
    redirect_uri: str = Form(default=""),
    code_verifier: str = Form(default=""),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if grant_type != "authorization_code":
        return _oauth_error("unsupported_grant_type", "Only authorization_code is supported.")

    if not code or not client_id or not redirect_uri or not code_verifier:
        return _oauth_error("invalid_request", "Missing required token request parameters.")

    if not _PKCE_VERIFIER_RE.match(code_verifier):
        return _oauth_error("invalid_grant", "Invalid code_verifier format.")

    now_utc = _utcnow()
    code_row = (
        db.query(OAuthAuthCode)
        .filter(OAuthAuthCode.code_hash == hash_token(code))
        .first()
    )
    if code_row is None:
        return _oauth_error("invalid_grant", "Invalid authorization code.")

    if code_row.client_id != client_id:
        return _oauth_error("invalid_grant", "client_id does not match authorization code.")

    if code_row.redirect_uri != redirect_uri:
        return _oauth_error("invalid_grant", "redirect_uri does not match authorization code.")

    if code_row.used or _ensure_utc(code_row.expires_at) <= now_utc:
        return _oauth_error("invalid_grant", "Authorization code has expired or already been used.")

    expected_challenge = _pkce_s256(code_verifier)
    if not hmac.compare_digest(expected_challenge, code_row.code_challenge):
        return _oauth_error("invalid_grant", "PKCE verification failed.")

    # Consume the code atomically (single-use + expiry check in UPDATE).
    result = db.execute(
        update(OAuthAuthCode)
        .where(
            OAuthAuthCode.id == code_row.id,
            OAuthAuthCode.used.is_(False),
            OAuthAuthCode.expires_at > now_utc,
        )
        .values(used=True)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        return _oauth_error("invalid_grant", "Authorization code has expired or already been used.")

    raw_token = _issue_token(db, code_row.user_id, label="oauth")
    db.commit()

    return JSONResponse(
        status_code=200,
        content={
            "access_token": raw_token,
            "token_type": "Bearer",
            "expires_in": TOKEN_TTL_DAYS * 86400,
        },
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )
