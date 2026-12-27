from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import logging
from pathlib import Path
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.app.api.auth import router as auth_router
from backend.app.api.chat import router as chat_router
from backend.app.api.commerce import router as commerce_router
from backend.app.api.search import router as search_router
from backend.app.config import settings
from backend.app.db import SessionLocal, init_db
from backend.app.mcp_server import mcp_app, mcp_lifespan
from backend.app.models import Restaurant
from backend.app.seed import seed_database
from backend.app.services.audit_log import log_event


def _warn_if_fixed_clock_in_non_test_db() -> None:
    """Log a loud warning if FIXED_CLOCK_ISO is active against a non-test database."""
    fixed = (settings.fixed_clock_iso or "").strip()
    if not fixed:
        return
    url = settings.normalized_database_url.lower()
    is_test_db = (":memory:" in url) or ("test" in url) or ("/tmp/" in url)
    if not is_test_db:
        dialect = "sqlite" if url.startswith("sqlite") else "postgres"
        log_event(
            "fixed_clock_warning",
            level=logging.WARNING,
            message="FIXED_CLOCK_ISO is set against a non-test database; opening hours, preview TTLs, and order status progression are FROZEN.",
            fixed_clock_iso=fixed,
            db_dialect=dialect,
        )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    _warn_if_fixed_clock_in_non_test_db()
    init_db()
    if settings.auto_seed_on_startup:
        with SessionLocal() as session:
            if session.query(Restaurant.id).first() is None:
                seed_database(session, settings.dataset_dir)
    async with mcp_lifespan():
        yield


app = FastAPI(title="Twiggy Genie API", version="0.1.0", lifespan=lifespan)


class _MCPTrailingSlashRewriteMiddleware:
    """Route bare /mcp identically to /mcp/ without issuing HTTP redirects."""

    def __init__(self, asgi_app):
        self._app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and scope.get("path") == "/mcp":
            scope = dict(scope)
            scope["path"] = "/mcp/"
            if scope.get("raw_path") == b"/mcp":
                scope["raw_path"] = b"/mcp/"
        await self._app(scope, receive, send)


app.add_middleware(_MCPTrailingSlashRewriteMiddleware)


class _SecurityHeadersMiddleware:
    """Attach baseline HTTP security headers (nosniff, clickjacking, referrer)."""

    def __init__(self, asgi_app):
        self._app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return

        async def _send_with_headers(message):
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers", []))
                existing = {k.lower() for k, _ in headers}
                extras = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"content-security-policy", b"frame-ancestors 'none'"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                ]
                for key, val in extras:
                    if key not in existing:
                        headers.append((key, val))
                message = {**message, "headers": headers}
            await send(message)

        await self._app(scope, receive, _send_with_headers)


app.add_middleware(_SecurityHeadersMiddleware)

_cors_origins = [
    o.strip().rstrip("/")
    for o in (settings.cors_origins or "").split(",")
    if o.strip()
]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept"],
    )


@app.exception_handler(Exception)
async def _unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    correlation_id = str(uuid.uuid4())
    log_event("unhandled_exception", correlation_id=correlation_id, exc_type=type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content={
            "error": True,
            "code": "INTERNAL_ERROR",
            "message": "An unexpected error occurred.",
            "correlation_id": correlation_id,
        },
    )


@app.api_route("/health", methods=["GET", "HEAD"])
def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(auth_router)
app.include_router(search_router)
app.include_router(commerce_router)
app.include_router(chat_router)
if settings.oauth_enabled:
    if not settings.normalized_public_base_url:
        raise RuntimeError("OAUTH_ENABLED=true requires PUBLIC_BASE_URL to be set.")
    from backend.app.api.oauth import router as oauth_router

    app.include_router(oauth_router)
app.mount("/mcp", mcp_app)

_frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _frontend_dist.is_dir():
    app.mount("/", StaticFiles(directory=str(_frontend_dist), html=True), name="frontend")
