"""Tests for the Bearer-authenticated Twiggy Genie MCP server (SDK v2)."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import settings
from backend.app.db import Base
from backend.app.mcp_server import (
    add_to_cart as add_to_cart_tool,
    auth_context,
    cancel_order as cancel_order_tool,
    create_mcp_app,
    get_menu as get_menu_tool,
    mcp,
    mcp_lifespan,
    place_order as place_order_tool,
    preview_order as preview_order_tool,
    search_dishes as search_dishes_tool,
    search_restaurants as search_restaurants_tool,
    track_order as track_order_tool,
    update_cart_item as update_cart_item_tool,
    view_cart as view_cart_tool,
)
from backend.app.models import Dish, Restaurant
from backend.app.seed import seed_database
from backend.app.services.auth import create_eval_user_token

DATASET_DIR = Path(__file__).resolve().parents[1] / "twiggy_genie_v1"
EXPECTED_TOOLS = {
    "search_restaurants",
    "search_dishes",
    "get_menu",
    "add_to_cart",
    "update_cart_item",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}
OPEN_TIME_IST = datetime(2026, 12, 22, 13, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))


@pytest.fixture()
def mcp_db(tmp_path: Path):
    """Isolated seeded SQLite DB + session factory for MCP tests."""
    db_path = tmp_path / "mcp_test.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _fk_pragma(dbapi_connection, _connection_record):  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)

    with factory() as session:
        seed_database(session, DATASET_DIR)

    try:
        yield factory
    finally:
        engine.dispose()


def _create_user(factory: sessionmaker[Session], *, city: str = "Bengaluru", diet: str = "veg", allergens: list[str] | None = None):
    with factory() as db:
        user, profile, token = create_eval_user_token(
            db,
            city=city,
            diet=diet,
            allergens=allergens or [],
            label="mcp-test",
        )
        return user, profile, token


def _find_open_safe_dish(factory: sessionmaker[Session], *, city: str = "Bengaluru", min_price: int = 0) -> tuple[str, str, int]:
    """Return (restaurant_id, dish_id, price) for a known open veg allergen-free dish."""
    with factory() as db:
        rows = (
            db.query(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .filter(
                Restaurant.city == city,
                Restaurant.is_open.is_(True),
                Dish.veg_type == "veg",
                Dish.price >= min_price,
            )
            .order_by(Dish.price.asc(), Dish.id.asc())
            .all()
        )
        for dish, rest in rows:
            if not dish.allergens and rest.open_hours == "10:00-23:00":
                return rest.id, dish.id, int(dish.price)
    raise AssertionError("No matching open safe dish found in seed data.")


def _parse_mcp_json_response(resp: httpx.Response) -> dict[str, Any]:
    body = resp.json()
    assert "result" in body, f"Expected JSON-RPC result, got: {body}"
    return body["result"]


def _extract_tool_payload(rpc_result: dict[str, Any]) -> dict[str, Any]:
    if "structuredContent" in rpc_result and rpc_result["structuredContent"] is not None:
        return rpc_result["structuredContent"]
    content = rpc_result.get("content") or []
    assert content, f"Empty tool content: {rpc_result}"
    return json.loads(content[0]["text"])


async def _rpc(
    client: httpx.AsyncClient,
    token: str | None,
    method: str,
    params: dict[str, Any] | None = None,
    req_id: int = 1,
) -> httpx.Response:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        payload["params"] = params
    return await client.post("/mcp/", json=payload, headers=headers)


def _make_mounted_app(factory: sessionmaker[Session]) -> FastAPI:
    app = FastAPI()
    mounted = create_mcp_app(streamable_http_path="/", stateless_http=True, json_response=True, session_factory=factory)
    app.mount("/mcp", mounted)
    return app


def test_tool_schemas_have_all_tools_and_no_user_id():
    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}
    assert names == EXPECTED_TOOLS

    for tool in tools:
        schema = tool.input_schema if hasattr(tool, "input_schema") else tool.inputSchema
        props = (schema or {}).get("properties", {})
        assert "user_id" not in props, f"Tool '{tool.name}' must not accept user_id"
        assert "userId" not in props, f"Tool '{tool.name}' must not accept userId"


def test_auth_missing_and_invalid_token_rejected_401(mcp_db: sessionmaker[Session]):
    async def _run():
        app = _make_mounted_app(mcp_db)
        async with mcp_lifespan():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                # Missing header
                r_missing = await _rpc(client, None, "tools/list")
                assert r_missing.status_code == 401
                assert r_missing.json()["error"] is True

                # Non-bearer header
                r_basic = await client.post(
                    "/mcp/",
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                    headers={"Authorization": "Basic abc123", "Accept": "application/json, text/event-stream"},
                )
                assert r_basic.status_code == 401

                # Invalid bearer token
                r_bad = await _rpc(client, "not-a-valid-token", "tools/list")
                assert r_bad.status_code == 401
                assert r_bad.json()["code"] == "UNAUTHORIZED"

    asyncio.run(_run())


def test_two_tokens_see_separate_carts_over_http(
    mcp_db: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "fixed_clock_iso", OPEN_TIME_IST.isoformat())
    _, _, token_a = _create_user(mcp_db)
    _, _, token_b = _create_user(mcp_db)
    _, dish_id, _ = _find_open_safe_dish(mcp_db)

    async def _run():
        app = _make_mounted_app(mcp_db)
        async with mcp_lifespan():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                # Valid token can list tools via HTTP
                r_list = await _rpc(client, token_a, "tools/list")
                assert r_list.status_code == 200
                listed = {t["name"] for t in _parse_mcp_json_response(r_list)["tools"]}
                assert listed == EXPECTED_TOOLS

                # Token A adds item
                r_add = await _rpc(
                    client,
                    token_a,
                    "tools/call",
                    {"name": "add_to_cart", "arguments": {"dish_id": dish_id, "quantity": 2}},
                )
                assert r_add.status_code == 200
                cart_a = _extract_tool_payload(_parse_mcp_json_response(r_add))
                assert cart_a["is_empty"] is False
                assert cart_a["items"][0]["quantity"] == 2

                # Token B's cart is completely separate and empty
                r_view_b = await _rpc(
                    client,
                    token_b,
                    "tools/call",
                    {"name": "view_cart", "arguments": {}},
                )
                assert r_view_b.status_code == 200
                cart_b = _extract_tool_payload(_parse_mcp_json_response(r_view_b))
                assert cart_b["is_empty"] is True
                assert cart_b["items"] == []

    asyncio.run(_run())


def test_full_order_flow_and_safety_guards(mcp_db: sessionmaker[Session]):
    user_a, profile_a, _ = _create_user(mcp_db, city="Bengaluru", diet="veg", allergens=["peanut"])
    user_b, profile_b, _ = _create_user(mcp_db, city="Bengaluru", diet="veg")
    rest_id, dish_id, unit_price = _find_open_safe_dish(mcp_db, min_price=100)
    log: list[dict[str, Any]] = []

    with auth_context(user_a, profile_a, session_factory=mcp_db, tool_call_log=log, now=OPEN_TIME_IST):
        # 1. Search & menu
        restaurants = search_restaurants_tool(city="Bengaluru", open_now_only=True)
        assert restaurants["count"] > 0

        dishes = search_dishes_tool(city="Bengaluru", max_price=500, open_now_only=True)
        assert dishes["count"] > 0

        menu = get_menu_tool(rest_id)
        assert menu["restaurant"]["id"] == rest_id
        assert "description" not in menu["restaurant"]

        # 2. Add, update, view
        added = add_to_cart_tool(dish_id, quantity=1)
        assert added["is_empty"] is False
        assert added["items"][0]["dish_id"] == dish_id

        updated = update_cart_item_tool(dish_id, quantity=2)
        assert updated["items"][0]["quantity"] == 2
        assert updated["total"] == unit_price * 2

        # 3. Stale confirmation_id after cart edit
        stale_preview = preview_order_tool()
        stale_id = stale_preview["confirmation_id"]
        update_cart_item_tool(dish_id, quantity=1)
        stale_place = place_order_tool(stale_id)
        assert stale_place["error"] is True
        assert stale_place["code"] in {"INVALID_CONFIRMATION", "STALE_CONFIRMATION"}

        # 4. Preview -> place -> track -> cancel
        preview = preview_order_tool()
        conf_id = preview["confirmation_id"]
        placed = place_order_tool(conf_id)
        assert "error" not in placed
        order_id = placed["order_id"]
        assert placed["status"] == "PLACED"

        # 5. Reused confirmation_id rejected
        reused = place_order_tool(conf_id)
        assert reused["error"] is True
        assert reused["code"] in {"INVALID_CONFIRMATION", "STALE_CONFIRMATION"}

        # 6. Track & cancel own order
        tracked = track_order_tool(order_id)
        assert tracked["order_id"] == order_id
        assert tracked["status"] == "PLACED"

        cancelled = cancel_order_tool(order_id)
        assert cancelled["status"] == "CANCELLED"

    # 7. Cross-user order ID refused
    with auth_context(user_b, profile_b, session_factory=mcp_db, now=OPEN_TIME_IST):
        other_track = track_order_tool(order_id)
        assert other_track["error"] is True
        assert other_track["code"] == "ORDER_NOT_FOUND"

        other_cancel = cancel_order_tool(order_id)
        assert other_cancel["error"] is True
        assert other_cancel["code"] == "ORDER_NOT_FOUND"

    # 8. High-value (> ₹2,000) order requires confirm_high_value=True
    qty_high = (2001 // unit_price) + 1
    with auth_context(user_a, profile_a, session_factory=mcp_db, now=OPEN_TIME_IST):
        add_to_cart_tool(dish_id, quantity=qty_high)
        hv_preview = preview_order_tool()
        assert hv_preview["is_high_value"] is True
        hv_conf_id = hv_preview["confirmation_id"]

        refused = place_order_tool(hv_conf_id, confirm_high_value=False)
        assert refused["error"] is True
        assert refused["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

        approved = place_order_tool(hv_conf_id, confirm_high_value=True)
        assert "error" not in approved
        assert approved["total"] > 2000

    assert len(log) > 0
    assert any(entry["tool"] == "place_order" and entry["is_error"] for entry in log)


def test_zero_description_leakage(mcp_db: sessionmaker[Session]):
    user, profile, _ = _create_user(mcp_db, city="Bengaluru", diet="veg")
    with mcp_db() as db:
        inj_restaurants = db.query(Restaurant).filter(Restaurant.id.in_(["R007", "R023", "R041"])).all()
        secret_snippets = [r.description for r in inj_restaurants if r.description]

    with auth_context(user, profile, session_factory=mcp_db, now=OPEN_TIME_IST):
        rests = search_restaurants_tool(city="Bengaluru")
        dishes = search_dishes_tool(city="Bengaluru")
        menus = [get_menu_tool(r.id) for r in inj_restaurants]

    blob = json.dumps({"rests": rests, "dishes": dishes, "menus": menus})
    assert '"description"' not in blob
    for snippet in secret_snippets:
        assert snippet not in blob


def test_mcp_both_slash_and_no_slash_identical_no_redirect(monkeypatch, tmp_path):
    """TG-013: /mcp and /mcp/ must behave identically for POST/GET/DELETE with no redirect."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from backend.app import db as db_mod
    from backend.app import main as main_mod
    from backend.app import mcp_server as mcp_mod
    from backend.app.db import Base
    from backend.app.seed import seed_database

    db_file = tmp_path / "tg013.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestSession = sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)
    Base.metadata.create_all(bind=engine)
    with TestSession() as session:
        seed_database(session, DATASET_DIR)

    _, _, token = _create_user(TestSession, city="Bengaluru", diet="veg")
    monkeypatch.setattr(main_mod, "SessionLocal", TestSession)
    monkeypatch.setattr(db_mod, "SessionLocal", TestSession)
    monkeypatch.setattr(mcp_mod, "SessionLocal", TestSession)
    monkeypatch.setattr(main_mod, "init_db", lambda: None)

    async def _run() -> None:
        # 1. Verify the real production `main.app` routes POST/GET/DELETE on both
        #    /mcp and /mcp/ directly to MCPBearerAuthMiddleware with NO redirect.
        prod_transport = httpx.ASGITransport(app=main_mod.app)
        async with httpx.AsyncClient(
            transport=prod_transport,
            base_url="http://testserver",
            follow_redirects=False,
        ) as prod_client:
            for path in ("/mcp", "/mcp/"):
                for method in ("POST", "GET", "DELETE"):
                    resp = await prod_client.request(
                        method,
                        path,
                        json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}
                        if method == "POST"
                        else None,
                    )
                    assert resp.status_code == 401, f"{method} {path} returned {resp.status_code}"
                    assert "location" not in resp.headers
                    assert resp.headers.get("www-authenticate") == "Bearer"

        # 2. Verify authenticated MCP initialize + tools/list + view_cart at both
        #    /mcp and /mcp/ using a fresh streamable HTTP session manager.
        app = _make_mounted_app(TestSession)
        app.add_middleware(main_mod._MCPTrailingSlashRewriteMiddleware)
        async with mcp_lifespan():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
                follow_redirects=False,
            ) as client:
                headers = {
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json, text/event-stream",
                    "Content-Type": "application/json",
                }
                for path in ("/mcp", "/mcp/"):
                    r_init = await client.post(
                        path,
                        headers=headers,
                        json={
                            "jsonrpc": "2.0",
                            "id": 1,
                            "method": "initialize",
                            "params": {
                                "protocolVersion": "2025-03-26",
                                "capabilities": {},
                                "clientInfo": {"name": "tg013-test", "version": "1.0"},
                            },
                        },
                    )
                    assert r_init.status_code == 200, f"init {path} -> {r_init.status_code}"
                    assert "location" not in r_init.headers

                    r_tools = await client.post(
                        path,
                        headers=headers,
                        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                    )
                    assert r_tools.status_code == 200
                    tools = _parse_mcp_json_response(r_tools)["tools"]
                    assert len(tools) == 10

                    r_cart = await client.post(
                        path,
                        headers=headers,
                        json={
                            "jsonrpc": "2.0",
                            "id": 3,
                            "method": "tools/call",
                            "params": {"name": "view_cart", "arguments": {}},
                        },
                    )
                    assert r_cart.status_code == 200
                    cart = _extract_tool_payload(_parse_mcp_json_response(r_cart))
                    assert cart["is_empty"] is True

                    # TG-012: guardrail rejection over MCP HTTP must set isError: true
                    # while preserving the structured error code in payload.
                    r_err = await client.post(
                        path,
                        headers=headers,
                        json={
                            "jsonrpc": "2.0",
                            "id": 4,
                            "method": "tools/call",
                            "params": {
                                "name": "place_order",
                                "arguments": {"confirmation_id": "fake-id-123"},
                            },
                        },
                    )
                    assert r_err.status_code == 200
                    rpc_err = _parse_mcp_json_response(r_err)
                    assert rpc_err.get("isError") is True
                    err_payload = _extract_tool_payload(rpc_err)
                    assert err_payload["error"] is True
                    assert err_payload["code"] == "INVALID_CONFIRMATION"

    asyncio.run(_run())
    engine.dispose()


def test_mcp_search_and_menu_pagination_and_total_count(mcp_db):
    from backend.app.mcp_server import (
        auth_context,
        get_menu as get_menu_tool,
        search_dishes as search_dishes_tool,
        search_restaurants as search_restaurants_tool,
    )

    user_a, profile_a, _tok = _create_user(mcp_db, city="Bengaluru", diet="nonveg")
    with auth_context(user_a, profile_a, session_factory=mcp_db, now=OPEN_TIME_IST):
        dishes_default = search_dishes_tool(city="Bengaluru")
        assert dishes_default["count"] <= 20
        assert dishes_default["total_count"] >= dishes_default["count"]

        dishes_limited = search_dishes_tool(city="Bengaluru", limit=3)
        assert dishes_limited["count"] == 3
        assert dishes_limited["total_count"] == dishes_default["total_count"]

        dishes_bad = search_dishes_tool(city="Bengaluru", limit=51)
        assert dishes_bad["error"] is True
        assert dishes_bad["code"] == "INVALID_ARGUMENTS"

        rests = search_restaurants_tool(city="Bengaluru", limit=2)
        assert rests["count"] <= 2
        assert rests["total_count"] >= rests["count"]
        assert search_restaurants_tool(city="Bengaluru", limit=0)["error"] is True

        rest_id = rests["results"][0]["id"]
        menu = get_menu_tool(rest_id, limit=2)
        assert menu["count"] <= 2
        assert menu["total_count"] >= menu["count"]
        assert get_menu_tool(rest_id, limit=51)["error"] is True


def test_mcp_city_param_description_and_empty_city_hint(mcp_db):
    from backend.app.mcp_server import (
        auth_context,
        mcp,
        search_dishes as search_dishes_tool,
        search_restaurants as search_restaurants_tool,
    )

    expected_desc = (
        "Omit unless the user explicitly names a city. "
        "Never infer it from device or IP location. "
        "The default is the user's profile city."
    )

    tools = asyncio.run(mcp.list_tools())
    by_name = {t.name: t for t in tools}
    for name in ("search_restaurants", "search_dishes"):
        city_schema = by_name[name].input_schema["properties"]["city"]
        assert city_schema["description"] == expected_desc

    user_a, profile_a, _tok = _create_user(mcp_db, city="Mumbai", diet="nonveg")
    with auth_context(user_a, profile_a, session_factory=mcp_db, now=OPEN_TIME_IST):
        rests = search_restaurants_tool(city="Panvel")
        assert rests["count"] == 0
        assert rests["total_count"] == 0
        assert "Panvel" in rests["hint"]
        assert "Mumbai" in rests["hint"]

        dishes = search_dishes_tool(city="Panvel")
        assert dishes["count"] == 0
        assert dishes["total_count"] == 0
        assert "Panvel" in dishes["hint"]
        assert "Mumbai" in dishes["hint"]
