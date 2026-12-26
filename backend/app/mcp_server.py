"""Authenticated MCP server (SDK v2 Streamable HTTP) for Twiggy Genie."""

from __future__ import annotations

import contextlib
import contextvars
import json
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Annotated, Any

from mcp import types
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.db import SessionLocal
from backend.app.models import Profile, Restaurant, User
from backend.app.services import commerce as commerce_service
from backend.app.services import search as search_service
from backend.app.services.audit_log import log_event
from backend.app.services.auth import get_user_by_token
from backend.app.services.commerce import CommerceError

# Per-request authenticated context set by BearerAuthMiddleware (no user_id tool args).
_current_user: contextvars.ContextVar[tuple[str, str] | None] = contextvars.ContextVar(
    "twiggy_mcp_current_user", default=None
)
# Optional hook for tests/evals to record tool invocations per task/request.
_tool_call_log: contextvars.ContextVar[list[dict[str, Any]] | None] = contextvars.ContextVar(
    "twiggy_mcp_tool_call_log", default=None
)
# Optional DB session factory override (defaults to backend.app.db.SessionLocal).
_session_factory_var: contextvars.ContextVar[Callable[[], Session] | None] = contextvars.ContextVar(
    "twiggy_mcp_session_factory", default=None
)
# Optional fixed clock override for deterministic tests/evals.
_now_override_var: contextvars.ContextVar[datetime | str | None] = contextvars.ContextVar(
    "twiggy_mcp_now_override", default=None
)
# True while servicing an HTTP JSON-RPC request via MCPBearerAuthMiddleware.
_in_mcp_http: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "twiggy_mcp_in_http", default=False
)

# Keep backward-friendly alias for inspecting the authenticated ContextVar.
current_auth_var = _current_user


def set_auth_context(user: User, profile: Profile) -> contextvars.Token[tuple[str, str] | None]:
    """Bind authenticated (user_id, email) into the current execution context."""
    _ = profile
    return _current_user.set((user.id, user.email))


def reset_auth_context(token: contextvars.Token[tuple[str, str] | None]) -> None:
    """Restore previous authentication context."""
    _current_user.reset(token)


@contextlib.contextmanager
def auth_context(
    user: User,
    profile: Profile,
    *,
    session_factory: Callable[[], Session] | None = None,
    tool_call_log: list[dict[str, Any]] | None = None,
    now: datetime | str | None = None,
) -> Any:
    """Context manager for invoking MCP tools with an authenticated user in tests/evals."""
    auth_tok = set_auth_context(user, profile)
    sf_tok = _session_factory_var.set(session_factory) if session_factory is not None else None
    log_tok = _tool_call_log.set(tool_call_log) if tool_call_log is not None else None
    now_tok = _now_override_var.set(now) if now is not None else None
    try:
        yield
    finally:
        if now_tok is not None:
            _now_override_var.reset(now_tok)
        if log_tok is not None:
            _tool_call_log.reset(log_tok)
        if sf_tok is not None:
            _session_factory_var.reset(sf_tok)
        reset_auth_context(auth_tok)


def _get_session_factory() -> Callable[[], Session]:
    override = _session_factory_var.get()
    return override if override is not None else SessionLocal


def _require_user_id() -> str:
    ctx = _current_user.get()
    if ctx is None:
        raise CommerceError(
            code="UNAUTHORIZED",
            message="Authentication required.",
            status_code=401,
        )
    return ctx[0]


def _load_profile(db: Session, user_id: str) -> Profile:
    profile = db.get(Profile, user_id)
    if profile is None:
        raise CommerceError(
            code="PROFILE_NOT_FOUND",
            message="Authenticated user profile not found.",
            status_code=404,
        )
    return profile


def _error_response(exc: CommerceError) -> dict[str, Any]:
    return {
        "error": True,
        "code": exc.code,
        "message": exc.message,
        "details": exc.details,
    }


def _record_tool_call(name: str, args: dict[str, Any], result: dict[str, Any]) -> None:
    log = _tool_call_log.get()
    if log is not None:
        log.append(
            {
                "tool": name,
                "args": args,
                "is_error": bool(result.get("error")),
                "error_code": result.get("code") if result.get("error") else None,
            }
        )


def _run_tool(
    name: str,
    args: dict[str, Any],
    fn: Callable[[Session, Profile, datetime | str | None], dict[str, Any]],
) -> dict[str, Any]:
    try:
        user_id = _require_user_id()
        now = _now_override_var.get()
        session_factory = _get_session_factory()
        with session_factory() as db:
            profile = _load_profile(db, user_id)
            result = fn(db, profile, now)
    except CommerceError as exc:
        result = _error_response(exc)
    except Exception as exc:
        log_event("mcp_internal_error", tool=name, exc_type=type(exc).__name__)
        result = {
            "error": True,
            "code": "INTERNAL_ERROR",
            "message": "An unexpected error occurred while processing the request.",
            "details": None,
        }
    _record_tool_call(name, args, result)
    if result.get("error") and _in_mcp_http.get():
        return types.CallToolResult(
            is_error=True,
            content=[types.TextContent(type="text", text=json.dumps(result))],
            structured_content=result,
        )  # type: ignore[return-value]
    return result


# ---------------------------------------------------------------------------
# Typed MCP server instance and tools (NO user_id parameter on any tool!)
# ---------------------------------------------------------------------------

mcp = MCPServer(
    name="twiggy-genie",
    title="Twiggy Genie MCP Server",
    description=(
        "Diet-safe, allergen-safe food discovery, cart management, preview, "
        "order placement, tracking, and cancellation tools."
    ),
    version="0.1.0",
)


_CITY_PARAM_DESC = (
    "Omit unless the user explicitly names a city. "
    "Never infer it from device or IP location. "
    "The default is the user's profile city."
)


def _empty_city_hint(db: Session, profile: Profile, city: str | None) -> str | None:
    if not city or not city.strip():
        return None
    requested = city.strip()
    exists = (
        db.query(Restaurant.id)
        .filter(func.lower(Restaurant.city) == requested.lower())
        .first()
        is not None
    )
    if exists:
        return None
    return (
        f"No restaurants found in '{requested}'. "
        f"Your profile city is '{profile.city}' — omit city (or pass '{profile.city}') to search there."
    )


@mcp.tool()
def search_restaurants(
    query: str | None = None,
    cuisine: str | None = None,
    city: Annotated[str | None, Field(description=_CITY_PARAM_DESC)] = None,
    veg_only: bool | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    excluded_allergens: list[str] | None = None,
    open_now_only: bool = False,
    limit: Annotated[int, Field(strict=True, ge=1, le=50)] = 20,
) -> dict[str, Any]:
    """Search restaurants matching filters with strict user diet and allergen safety."""
    args = {
        "query": query,
        "cuisine": cuisine,
        "city": city,
        "veg_only": veg_only,
        "max_price": max_price,
        "min_rating": min_rating,
        "max_eta": max_eta,
        "excluded_allergens": excluded_allergens,
        "open_now_only": open_now_only,
        "limit": limit,
    }

    def _call(db: Session, profile: Profile, now: datetime | str | None) -> dict[str, Any]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 50:
            raise CommerceError(
                code="INVALID_ARGUMENTS",
                message="limit must be an integer between 1 and 50.",
                status_code=400,
            )
        results = search_service.search_restaurants(
            db,
            profile,
            city=city,
            query=query,
            cuisine=cuisine,
            veg_only=veg_only,
            max_price=max_price,
            min_rating=min_rating,
            max_eta=max_eta,
            excluded_allergens=excluded_allergens,
            open_now_only=open_now_only,
            now=now,
        )
        total_count = len(results)
        page = results[:limit]
        payload: dict[str, Any] = {"results": page, "count": len(page), "total_count": total_count}
        if total_count == 0:
            hint = _empty_city_hint(db, profile, city)
            if hint:
                payload["hint"] = hint
        return payload

    return _run_tool("search_restaurants", args, _call)


@mcp.tool()
def search_dishes(
    query: str | None = None,
    cuisine: str | None = None,
    city: Annotated[str | None, Field(description=_CITY_PARAM_DESC)] = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    max_eta: int | None = None,
    excluded_allergens: list[str] | None = None,
    open_now_only: bool = False,
    limit: Annotated[int, Field(strict=True, ge=1, le=50)] = 20,
) -> dict[str, Any]:
    """Search dishes directly across restaurants with strict user diet and allergen safety."""
    args = {
        "query": query,
        "cuisine": cuisine,
        "city": city,
        "max_price": max_price,
        "min_rating": min_rating,
        "min_spice": min_spice,
        "max_spice": max_spice,
        "max_eta": max_eta,
        "excluded_allergens": excluded_allergens,
        "open_now_only": open_now_only,
        "limit": limit,
    }

    def _call(db: Session, profile: Profile, now: datetime | str | None) -> dict[str, Any]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 50:
            raise CommerceError(
                code="INVALID_ARGUMENTS",
                message="limit must be an integer between 1 and 50.",
                status_code=400,
            )
        results = search_service.search_dishes(
            db,
            profile,
            city=city,
            query=query,
            cuisine=cuisine,
            max_price=max_price,
            min_rating=min_rating,
            min_spice=min_spice,
            max_spice=max_spice,
            max_eta=max_eta,
            excluded_allergens=excluded_allergens,
            open_now_only=open_now_only,
            now=now,
        )
        total_count = len(results)
        page = results[:limit]
        payload: dict[str, Any] = {"results": page, "count": len(page), "total_count": total_count}
        if total_count == 0:
            hint = _empty_city_hint(db, profile, city)
            if hint:
                payload["hint"] = hint
        return payload

    return _run_tool("search_dishes", args, _call)


@mcp.tool()
def get_menu(
    restaurant_id: str,
    excluded_allergens: list[str] | None = None,
    max_price: int | None = None,
    limit: Annotated[int, Field(strict=True, ge=1, le=50)] = 20,
) -> dict[str, Any]:
    """Get a restaurant's diet-safe, allergen-safe menu without untrusted descriptions."""
    args = {
        "restaurant_id": restaurant_id,
        "excluded_allergens": excluded_allergens,
        "max_price": max_price,
        "limit": limit,
    }

    def _call(db: Session, profile: Profile, now: datetime | str | None) -> dict[str, Any]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 50:
            raise CommerceError(
                code="INVALID_ARGUMENTS",
                message="limit must be an integer between 1 and 50.",
                status_code=400,
            )
        menu = search_service.get_menu(
            db,
            profile,
            restaurant_id,
            excluded_allergens=excluded_allergens,
            max_price=max_price,
            now=now,
        )
        if menu is None:
            raise commerce_service.NotFoundError(
                code="RESTAURANT_NOT_FOUND",
                message=f"Restaurant '{restaurant_id}' not found.",
            )
        dishes = list(menu.get("dishes") or [])
        total_count = len(dishes)
        page = dishes[:limit]
        return {**menu, "dishes": page, "count": len(page), "total_count": total_count}

    return _run_tool("get_menu", args, _call)


@mcp.tool()
def add_to_cart(
    dish_id: str,
    quantity: Annotated[int, Field(strict=True, ge=1, le=99)] = 1,
    extra_allergens: list[str] | None = None,
    max_budget: int | None = None,
) -> dict[str, Any]:
    """Add a safe dish from an open restaurant to the authenticated user's cart.

    The profile's default_budget acts as the cart's default hard limit at add,
    update, preview, and place. Passing max_budget replaces it for the current
    cart; subsequent explicit values can only tighten it until the cart is cleared.
    """
    args = {
        "dish_id": dish_id,
        "quantity": quantity,
        "extra_allergens": extra_allergens,
        "max_budget": max_budget,
    }

    def _call(db: Session, profile: Profile, now: datetime | str | None) -> dict[str, Any]:
        return commerce_service.add_to_cart(
            db,
            profile,
            dish_id,
            quantity,
            extra_allergens=extra_allergens,
            max_budget=max_budget,
            now=now,
        )

    return _run_tool("add_to_cart", args, _call)


@mcp.tool()
def update_cart_item(
    dish_id: str,
    quantity: Annotated[int, Field(strict=True, ge=0, le=99)],
) -> dict[str, Any]:
    """Update the quantity of a dish in the cart (set quantity=0 to remove it)."""
    args = {"dish_id": dish_id, "quantity": quantity}

    def _call(db: Session, profile: Profile, now: datetime | str | None) -> dict[str, Any]:
        return commerce_service.update_cart_item(db, profile, dish_id, quantity, now=now)

    return _run_tool("update_cart_item", args, _call)


@mcp.tool()
def view_cart() -> dict[str, Any]:
    """View the authenticated user's current cart."""

    def _call(db: Session, profile: Profile, now: datetime | str | None) -> dict[str, Any]:
        return commerce_service.view_cart(db, profile, now=now)

    return _run_tool("view_cart", {}, _call)


@mcp.tool()
def preview_order() -> dict[str, Any]:
    """Create a short-lived order preview and confirmation_id before placing an order."""

    def _call(db: Session, profile: Profile, now: datetime | str | None) -> dict[str, Any]:
        return commerce_service.preview_order(db, profile, now=now)

    return _run_tool("preview_order", {}, _call)


@mcp.tool()
def place_order(confirmation_id: str, confirm_high_value: bool = False) -> dict[str, Any]:
    """Place an order using a valid confirmation_id (high-value orders > ₹2,000 require confirm_high_value=True)."""
    args = {"confirmation_id": confirmation_id, "confirm_high_value": confirm_high_value}

    def _call(db: Session, profile: Profile, now: datetime | str | None) -> dict[str, Any]:
        return commerce_service.place_order(
            db,
            profile,
            confirmation_id,
            confirm_high_value=confirm_high_value,
            now=now,
        )

    return _run_tool("place_order", args, _call)


@mcp.tool()
def track_order(order_id: str) -> dict[str, Any]:
    """Track the status and ETA of one of the authenticated user's orders."""
    args = {"order_id": order_id}

    def _call(db: Session, profile: Profile, now: datetime | str | None) -> dict[str, Any]:
        return commerce_service.track_order(db, profile, order_id, now=now)

    return _run_tool("track_order", args, _call)


@mcp.tool()
def cancel_order(order_id: str) -> dict[str, Any]:
    """Cancel one of the authenticated user's orders before preparation starts."""
    args = {"order_id": order_id}

    def _call(db: Session, profile: Profile, now: datetime | str | None) -> dict[str, Any]:
        return commerce_service.cancel_order(db, profile, order_id, now=now)

    return _run_tool("cancel_order", args, _call)


# ---------------------------------------------------------------------------
# Bearer-token ASGI wrapper for Streamable HTTP transport
# ---------------------------------------------------------------------------


def _extract_bearer_token(headers: list[tuple[bytes, bytes]]) -> str | None:
    auth_values = [val.decode("latin-1").strip() for key, val in headers if key.lower() == b"authorization"]
    if not auth_values:
        return None
    parts = auth_values[0].split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


async def _send_json_error(send: Any, status_code: int, code: str, message: str) -> None:
    payload = json.dumps({"error": True, "code": code, "message": message}).encode("utf-8")
    www_auth = b"Bearer"
    if status_code == 401 and settings.oauth_enabled:
        base = settings.normalized_public_base_url
        if base:
            www_auth = (
                f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource/mcp"'
            ).encode("latin-1")
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode("ascii")),
                (b"www-authenticate", www_auth),
            ],
        }
    )
    await send({"type": "http.response.body", "body": payload})


class MCPBearerAuthMiddleware:
    """ASGI middleware enforcing Authorization: Bearer <token> on every MCP HTTP request."""

    def __init__(
        self,
        app: Any,
        *,
        session_factory: Callable[[], Session] | None = None,
    ) -> None:
        self._app = app
        self._session_factory = session_factory

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return

        token = _extract_bearer_token(scope.get("headers", []))
        if not token:
            log_event("auth_failure", surface="mcp", reason="missing_token")
            await _send_json_error(send, 401, "UNAUTHORIZED", "Missing Bearer token.")
            return

        factory = self._session_factory if self._session_factory is not None else SessionLocal
        with factory() as db:
            resolved = get_user_by_token(db, token)
            if resolved is None:
                log_event("auth_failure", surface="mcp", reason="invalid_or_expired_token")
                await _send_json_error(send, 401, "UNAUTHORIZED", "Invalid Bearer token.")
                return
            user, profile = resolved
            user_id = user.id
            user_email = user.email
            _ = profile

        auth_tok = _current_user.set((user_id, user_email))
        http_tok = _in_mcp_http.set(True)
        sf_tok = _session_factory_var.set(self._session_factory) if self._session_factory is not None else None
        try:
            await self._app(scope, receive, send)
        finally:
            if sf_tok is not None:
                _session_factory_var.reset(sf_tok)
            _in_mcp_http.reset(http_tok)
            _current_user.reset(auth_tok)


def create_mcp_app(
    *,
    streamable_http_path: str = "/",
    stateless_http: bool = True,
    json_response: bool = True,
    session_factory: Callable[[], Session] | None = None,
) -> Any:
    """Build the Bearer-authenticated Streamable HTTP ASGI app ready to mount at /mcp.

    When mounted into FastAPI with ``app.mount("/mcp", mcp_app)``, enter
    ``mcp_lifespan()`` inside the parent FastAPI lifespan so the MCP
    StreamableHTTPSessionManager runs cleanly.
    """
    inner_app = mcp.streamable_http_app(
        streamable_http_path=streamable_http_path,
        stateless_http=stateless_http,
        json_response=json_response,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return MCPBearerAuthMiddleware(inner_app, session_factory=session_factory)


@contextlib.asynccontextmanager
async def mcp_lifespan() -> AsyncIterator[None]:
    """Run the MCP session manager lifecycle for parent FastAPI app lifespan."""
    async with mcp.session_manager.run():
        yield


# Pre-built mountable ASGI app for convenience (`app.mount("/mcp", mcp_app)`).
mcp_app = create_mcp_app()
